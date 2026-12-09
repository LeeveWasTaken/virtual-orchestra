"""The interpreter: a Score plus an interpretation -> the engine's NoteEvents, and a report of every decision.

    perf = interpret(score, settings, unit_id)      # settings: perform.settings.load(piece's interpretation.json)
    perf.events        NoteEvents in seconds (CONTRACT section 4), ready for core.registry.create(id).render
    perf.rows          one row per event: which score notes it sounds, its nominal span in score time, its role
    perf.tempo, perf.metre, perf.report

What it does, in order, for every part:
  marks        pizz./arco, "ten.", the dynamic line (perform.dynamics), sf / fp accents, slurs, trill spans
  chains       tied notes merged; a stem tremolo slower than `tremolo.measured_max_hz` is written out as strokes
  players      a two-player wind staff: voice "1" / "2" of a split are the two players, a chord is one note each,
               a single line outside a split is a2. Woodwinds play a2 as two events, brass as params.players = 2
  chords       a string chord beyond the section's polyphony is broken: the low notes just before the beat
  sounding     seconds through the TempoMap; slurs joined (legato), other notes gated; staccato, tenuto
  ornaments    trills written out on the key's upper neighbour; grace notes before the beat
  dynamics     the level at each onset -> velocity by loudness; a hairpin on a held note -> its expression curve
  humanize     seeded, per part: onsets and levels wander a little; chords and slurs stay together
  playability  every event against the instrument's ranges and polyphony; nothing is changed silently

Nothing is dropped or moved without a rule in the settings and a line in the report.
"""
from __future__ import annotations

import bisect
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from fractions import Fraction

import numpy as np

from core.events import NoteEvent

from . import response, timing
from .dynamics import ABSOLUTE_MARKS, ACCENT_MARKS, LoudnessModel, build_line
from .instruments import describe
from .score import Note, Part, Pitch, Score, upper_neighbour

SHORT_ARTS = ("staccato", "staccatissimo", "spiccato")
FALLBACK = {"staccato": ["sustain"], "marcato": ["sustain"], "tremolo": ["sustain"], "legato": ["sustain"],
            "pizzicato": ["staccato", "sustain"], "roll": ["hit"], "sustain": [], "hit": []}
SOFT = ("ppp", "pp", "p", "mp")
EPS_Q = Fraction(1, 256)


@dataclass
class PNote:
    """One performed note. q0..q1 is what the score says (ties merged); on..off is when it sounds."""
    key: str
    src: list[str]
    part: str
    voice: str
    pitch: int
    score_pitch: int
    q0: Fraction
    q1: Fraction
    role: str = "note"            # note | stroke | trill | grace | chord_low
    art: str = "sustain"
    on: float = 0.0               # seconds, before humanize
    off: float = 0.0
    group: Fraction = Fraction(0)     # the onset its timing wanders with (its beat for grace notes)
    join: Fraction | None = None      # set: it ends exactly where the note at this qn begins (slur)
    early: bool = False           # sounds before `group`'s beat: takes its time from the note before
    level: float = 0.0            # dB relative to the reference, at its onset (accent, humanize, boost included)
    mark: float = 0.0             # the marked dynamic alone at its onset: the part's dynamic line
    accent: str | None = None
    hold: bool = False            # long enough to carry an expression curve
    velocity: float = 64.0
    expr: list | None = None
    params: dict = field(default_factory=dict)
    clamp: float = 0.0
    n: int = 1                    # trill / stroke: how many notes its source became
    head: Note | None = None


@dataclass
class Performance:
    unit: str
    events: list[NoteEvent]
    rows: list[dict]
    tempo: object
    metre: object
    length_qn: Fraction
    length_seconds: float
    report: dict


class Problem(Exception):
    pass


# ---------------------------------------------------------------------------------------------- errata
def apply_errata(score: Score, errata: list[dict]) -> list[dict]:
    """Corrections of the SOURCE (typos of the encoding), each with its reason. The score file is not touched;
    they are applied to the loaded score and listed in the report."""
    done = []
    for e in errata:
        entry = {k: v for k, v in e.items()}
        if "tie" in e:
            a_id, b_id = e["tie"]
            part = score.part(a_id.split(":")[0])
            by = part.by_id()
            a, b = by[a_id], by[b_id]
            if a.sounding != b.sounding or a.end != b.start:
                raise Problem(f"erratum tie {a_id} -> {b_id}: not two adjacent notes of one pitch")
            a.tie_to, b.tie_from = b.id, a.id
            a.tie_dangling = False
            entry["at"] = score.where(a.onset)
        elif "pitch" in e:
            part = score.part(e["note"].split(":")[0])
            n = part.by_id()[e["note"]]
            new = Pitch.from_json(e["pitch"])
            entry["was"] = n.written.to_json()
            n.sounding += new.midi - n.written.midi
            n.written = new
            entry["at"] = score.where(n.onset)
        elif "ignore_mark" in e:
            m = e["ignore_mark"]
            part = score.part(m["part"])
            hits = [x for x in part.marks if x.value == m["value"]
                    and score.bar_at(x.at).source_bar == int(m["bar"])]
            if not hits:
                raise Problem(f"erratum ignore_mark {m}: no such mark")
            for x in hits:
                part.marks.remove(x)
                for n in part.notes:
                    if n.id in x.notes and x.value in n.texts:
                        n.texts.remove(x.value)
            entry["at"] = score.where(hits[0].at)
            entry["removed"] = len(hits)
        else:
            raise Problem(f"unknown erratum {e}")
        done.append(entry)
    return done


# ---------------------------------------------------------------------------------------------- one part
class PartPerformer:
    def __init__(self, score: Score, part: Part, cast: dict, settings: dict, tm, loud: LoudnessModel, seed: int):
        self.score, self.part, self.cast, self.s, self.tm, self.loud = score, part, cast, settings, tm, loud
        self.inst = cast["instrument"]
        self.track = cast.get("track", part.id)
        self.available, self.desc = True, cast["_describe"]
        self.table_inst = self.inst             # whose loudness and response tables place the dynamics
        if cast.get("_stand_in"):               # the instrument does not exist yet: a stand-in's tables and rules
            self.available, self.table_inst = False, cast["_stand_in"]
        self.family = self.desc["family"]
        self.ranges = self.desc["ranges"]
        self.maxpoly = int(self.desc["max_polyphony"])
        self.by = part.by_id()
        self.context = {v.id: v.context for v in part.voices}
        self.rng = np.random.default_rng([seed & 0xFFFFFFFF, zlib.crc32(part.id.encode())])
        self.rep: dict = {"instrument": self.inst, "track": self.track, "available": self.available,
                          **({} if self.available else {"not_available_yet":
                              f"no instrument '{self.inst}' exists yet: the events are written for that id; "
                              f"articulations, loudness tables and polyphony are borrowed from '{self.table_inst}', "
                              "the range is the provisional one in the interpretation"}),
                          "family": self.family, "score_notes": len(part.notes),
                          "substitutions": Counter(), "listed": defaultdict(list), "errors": [],
                          "texts_not_interpreted": Counter(), "counts": Counter()}
        self._sec: dict = {}

    # ---- helpers
    def sec(self, q, side: str = "start") -> float:
        k = (q, side)
        v = self._sec.get(k)
        if v is None:
            v = self._sec[k] = self.tm.seconds(float(q), side)
        return v

    def note_list(self, kind: str, text: str, limit: int = 40) -> None:
        lst = self.rep["listed"][kind]
        self.rep["counts"][kind] += 1
        if len(lst) < limit:
            lst.append(text)

    def where(self, q) -> str:
        return self.score.where(q)

    # ---- marks
    def read_marks(self) -> None:
        s, part, L = self.s, self.part, self.s["levels_db"]
        d = s["dynamics"]
        self.tech: list[tuple[Fraction, str]] = []
        self.tenuto: set[str] = set()
        self.accents: dict[str, str] = {}
        absolute, ramps, relative = [], [], []
        for m in part.marks:
            if m.kind == "dynamic":
                v = m.value
                if v in ABSOLUTE_MARKS:
                    absolute.append((m.at, L[v]))
                elif v in ACCENT_MARKS:
                    if not m.notes:
                        self.note_list("accent_on_a_rest", f"{v} {self.where(m.at)}")
                    for i in m.notes:
                        self.accents[i] = v
                    if v in ("fp", "sfp"):
                        absolute.append((m.at, L[d["fp_after"]]))
                else:
                    self.rep["texts_not_interpreted"][f"dynamic {v}"] += 1
            elif m.kind == "text":
                low = m.value.lower().strip()
                bare = low.rstrip(".")
                used = False
                if bare in ("pizz", "pizzicato"):
                    self.tech.append((m.at, "pizzicato"))
                    used = True
                elif bare == "arco":
                    self.tech.append((m.at, "arco"))
                    used = True
                elif bare in ("ten", "tenuto"):
                    self.tenuto.update(m.notes)
                    used = True
                piu = "più" in low or "piu" in low
                sempre = "sempre" in low
                for w in m.dynamics:
                    if w not in ABSOLUTE_MARKS:
                        continue
                    used = True
                    direction = -1 if w in SOFT else 1
                    if piu and sempre:                       # "sempre più p": getting softer all the time
                        ramps.append({"start": m.at, "end": None, "direction": direction, "kind": "text"})
                    elif piu:                                # "più f": a step from where we are
                        relative.append((m.at, direction * d["piu_step_db"]))
                    else:                                    # "p dolce", "ff sempre", "p cresc."
                        absolute.append((m.at, L[w]))
                if "cresc" in m.kinds:
                    ramps.append({"start": m.at, "end": None, "direction": 1, "kind": "text"})
                    used = True
                if "dim" in m.kinds:
                    ramps.append({"start": m.at, "end": None, "direction": -1, "kind": "text"})
                    used = True
                if not used and not {"tempo", "spanned", "instrument"} & set(m.kinds):
                    self.rep["texts_not_interpreted"][m.value] += 1
        for sp in part.spanners:
            if sp.kind in ("hairpin", "text_hairpin") and not sp.killed:
                if sp.start is None or sp.end is None or sp.end <= sp.start:
                    self.note_list("hairpin_without_length", self.where(sp.start or 0))
                    continue
                ramps.append({"start": sp.start, "end": sp.end, "direction": 1 if sp.direction == "cresc" else -1,
                              "kind": "hairpin" if sp.kind == "hairpin" else "text"})
        self.tech.sort()
        self._marks = (absolute, ramps, relative)
        self.build_dynamic_line([])

        # slurs: which notes are slurred INTO (no new attack) and which connect to the next note
        self.slur_in: set[str] = set()
        self.slur_out: set[str] = set()
        voice_notes = defaultdict(list)
        for n in part.notes:
            voice_notes[n.voice].append(n)
        for sp in part.spanners:
            if sp.kind not in ("slur", "phrasing_slur") or sp.killed or sp.start is None or sp.end is None:
                continue
            lo = min((self.by[i].start for i in sp.from_notes), default=sp.start)
            hi = max((self.by[i].start for i in sp.to_notes), default=sp.end)
            members = [n for n in voice_notes[sp.voice] if lo <= n.start <= hi]
            if len({n.start for n in members}) < 2:
                continue
            for n in members:
                if n.start > lo:
                    self.slur_in.add(n.id)
                if n.start < hi:
                    self.slur_out.add(n.id)
        # trills: the sign on a note, or a trill line over it
        self.trilled: set[str] = {n.id for n in part.notes if "trill" in n.articulations}
        for sp in part.spanners:
            if sp.kind == "trill" and not sp.killed and sp.start is not None:
                end = sp.end if sp.end is not None else sp.start + EPS_Q
                for n in voice_notes[sp.voice]:
                    if sp.start <= n.onset < max(end, sp.start + EPS_Q):
                        self.trilled.add(n.id)

    def build_dynamic_line(self, adopted: list[tuple[Fraction, float]]) -> None:
        """The part's level over time from its own marks, plus the levels it took from the ensemble at entries
        that carry no mark (see `ensemble_entries`)."""
        d, L = self.s["dynamics"], self.s["levels_db"]
        absolute, ramps, relative = self._marks
        cfg = {"default_level_db": L[d["default_level"]], "hairpin_step_db": d["hairpin_step_db"],
               "text_step_db": d["text_step_db"], "lookahead_qn": Fraction(str(d["lookahead_qn"])),
               "open_max_qn": Fraction(str(d["open_max_qn"])), "open_default_qn": Fraction(str(d["open_default_qn"]))}
        self.own_marks = sorted({q for q, _ in absolute})
        self.line = build_line(absolute + adopted, ramps, self.score.length, cfg, self.where, relative)
        self.rep["dynamic_marks"] = len(absolute)
        self.rep["ramps"] = len(ramps)
        self.rep["ramp_targets"] = self.line.notes

    def sounding_spans(self) -> list[list[Fraction]]:
        out: list[list[Fraction]] = []
        for a, b in sorted((c[0].start, c[-1].end) for c in self.part.chains()):
            if out and a <= out[-1][1]:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        return out

    def technique(self, q) -> str:
        cur = "arco"
        for at, t in self.tech:
            if at <= q:
                cur = t
            else:
                break
        return cur

    # ---- chains, players, chords
    def build_chains(self) -> list[dict]:
        part = self.part
        cfg_t = self.s["tremolo"]
        chains = []
        for notes in part.chains():
            head = notes[0]
            c = {"notes": notes, "head": head, "ids": [n.id for n in notes], "voice": head.voice,
                 "q0": head.start, "q1": notes[-1].end, "beat": head.onset, "grace": head.grace != 0,
                 "pitch": head.sounding, "score_pitch": head.sounding, "player": None, "players_param": None,
                 "role": "note", "omit": False, "low": False}
            arts = {a for n in notes for a in n.articulations}
            c["staccato"] = bool(arts & set(SHORT_ARTS))
            c["staccatissimo"] = "staccatissimo" in arts
            c["tenuto"] = "tenuto" in arts or any(n.id in self.tenuto for n in notes)
            c["accent_art"] = "marcato" if "marcato" in arts else "accent" if "accent" in arts else None
            # held under a fermata: the sign on the note, or (the second player of a staff, whose voice does not
            # repeat the sign) any note that sounds through the hold to its end
            c["fermata"] = "fermata" in arts or any(c["q1"] == f.end and c["q0"] <= f.start
                                                    for f in self.score.fermatas)
            c["trill"] = any(n.id in self.trilled for n in notes)
            c["slur_in"] = head.id in self.slur_in
            c["slur_out"] = any(n.id in self.slur_out for n in notes)
            c["accent"] = self.accents.get(head.id)
            # stem tremolo: measured strokes, or one unmeasured tremolo
            segs: list[tuple[Fraction, Fraction, bool]] = []
            c["tremolo_art"] = False
            for n in notes:
                strokes = [(n.onset if n is not head else n.start, n.end, False)]
                if n.tremolo and not c["trill"]:
                    sq = Fraction(4, n.tremolo)
                    k = n.duration / sq
                    hz = self.tm.qpm_at(float(n.onset)) / 60.0 / float(sq)
                    slow = hz <= cfg_t["measured_max_hz"]
                    if k.denominator != 1 or k < 2:
                        self.note_list("tremolo_not_divisible", f"{n.id} {self.where(n.onset)}")
                    elif slow or self.family not in ("strings", "percussion"):
                        if not slow:
                            self.note_list("fast_measured_tremolo", f"{n.id} {hz:.1f}/s {self.where(n.onset)}")
                        strokes = [(n.onset + i * sq, n.onset + (i + 1) * sq, True) for i in range(int(k))]
                    else:
                        c["tremolo_art"] = True
                if segs and not (segs[-1][2] and strokes[0][2]):     # a tie into or out of the strokes
                    a = segs.pop()
                    strokes[0] = (a[0], strokes[0][1], False)
                segs += strokes
            c["segments"] = [(a, b) for a, b, _ in segs]
            chains.append(c)
        return chains

    def assign_players(self, chains: list[dict]) -> None:
        """Two players on one staff: who plays what, from the notation alone."""
        mode = self.cast.get("a2")
        if self.part.players != 2 or not mode:
            return
        chords = defaultdict(list)
        for c in chains:
            chords[(c["voice"], c["q0"])].append(c)
        for (voice, _q), group in chords.items():
            group.sort(key=lambda c: -c["pitch"])
            ctx = self.context.get(voice, "")
            if len(group) == 2:
                group[0]["player"], group[1]["player"] = 1, 2
            elif len(group) == 1:
                group[0]["player"] = 1 if ctx == "1" else 2 if ctx == "2" else "a2"
            else:
                for c in group:
                    c["player"] = 1
                self.rep["errors"].append(f"{len(group)} notes in one voice of a two-player staff "
                                          f"{self.where(group[0]['q0'])}")
        n_a2 = sum(1 for c in chains if c["player"] == "a2")
        self.rep["counts"]["a2_notes"] = n_a2
        if mode == "players":
            # the section model: one event per pitch with the number of players on it
            same = defaultdict(list)
            for c in chains:
                same[(c["q0"], c["pitch"])].append(c)
            for group in same.values():
                if len(group) == 2 and {group[0]["player"], group[1]["player"]} == {1, 2} \
                        and group[0]["q1"] == group[1]["q1"] and group[0]["segments"] == group[1]["segments"]:
                    a, b = group
                    a["ids"] = a["ids"] + b["ids"]
                    a["player"] = "a2"
                    a["slur_out"] = a["slur_out"] or b["slur_out"]
                    b["omit"] = "merged"
                    self.rep["counts"]["unison_merged"] += 1
                elif len(group) > 1:
                    self.note_list("staggered_unison", self.where(group[0]["q0"]))
            for c in chains:
                c["players_param"] = 2 if c["player"] == "a2" else 1

    def handle_chords(self, chains: list[dict]) -> None:
        """Chords beyond what the section can sound at once."""
        policy = self.cast.get("chords")
        overflow = self.cast.get("overflow")
        live = [c for c in chains if not c["omit"] and not c["grace"]]
        keep = int(self.s["chords"]["keep_top"])
        onsets = defaultdict(list)                      # everything that starts together, in every voice
        for c in live:
            onsets[c["q0"]].append(c)
        for q, group in sorted(onsets.items()):
            if len(group) <= self.maxpoly:
                continue
            group.sort(key=lambda c: c["pitch"])
            plain = all(len(c["segments"]) == 1 and not c["tremolo_art"] and not c["trill"] for c in group)
            if policy == "break" and plain and keep <= self.maxpoly:
                for c in group[:len(group) - keep]:
                    c["low"] = True
                self.note_list("chord_broken", f"{len(group)} notes {self.where(q)}: "
                                               f"{[c['pitch'] for c in group]}, the low {len(group) - keep} "
                                               "just before the beat")
                continue
            while len(group) > self.maxpoly and overflow == "drop_octave_double":
                dbl = next((c for c in group if any(o is not c and o["pitch"] > c["pitch"]
                                                    and (o["pitch"] - c["pitch"]) % 12 == 0 for o in group)), None)
                if dbl is None:
                    break
                dbl["omit"] = "octave_double"
                group.remove(dbl)
                self.note_list("omitted_octave_double",
                               f"{dbl['head'].id} {dbl['head'].written.name} {self.where(q)}: {len(group) + 1} notes "
                               f"at once, the section plays {self.maxpoly}; its upper octave sounds")

    # ---- articulation and pitch
    def fit(self, art: str, pitch: int, what: str, q) -> tuple[str, int]:
        """The articulation and pitch the instrument can play; every change is listed."""
        ranges = self.ranges
        cands = [art] + FALLBACK.get(art, ["sustain"])
        first = next((a for a in cands if a in ranges), None)
        if first is None:
            first = next(iter(ranges))
        if first != art:
            self.rep["substitutions"][f"{art} -> {first} (the instrument has no {art})"] += 1
        art0 = first
        lo, hi = ranges[art0]
        if lo <= pitch <= hi:
            return art0, pitch
        for alt in FALLBACK.get(art0, []):                    # the same note with another articulation
            if alt in ranges and ranges[alt][0] <= pitch <= ranges[alt][1]:
                self.rep["substitutions"][f"{art0} -> {alt} (outside the {art0} range {lo}..{hi})"] += 1
                return alt, pitch
        base = "sustain" if "sustain" in ranges else art0
        lo, hi = ranges[base]
        p = pitch
        if pitch < lo and self.cast.get("below_range") == "octave_up":
            while p < lo:
                p += 12
        elif pitch > hi and self.cast.get("above_range") == "octave_down":
            while p > hi:
                p -= 12
        if p != pitch and lo <= p <= hi:
            self.note_list("octave_moved", f"{what} {pitch} -> {p} {self.where(q)}")
            a = art0 if ranges[art0][0] <= p <= ranges[art0][1] else base
            return a, p
        self.rep["errors"].append(f"{what}: pitch {pitch} outside {art0} range {ranges[art0][0]}..{ranges[art0][1]} "
                                  f"{self.where(q)}")
        return art0, pitch

    def base_art(self, c: dict) -> str:
        if self.family == "percussion":
            return "roll" if (c["trill"] or c["tremolo_art"]) else "hit"
        if self.technique(c["q0"]) == "pizzicato":
            return "pizzicato"
        if c["tremolo_art"]:
            return "tremolo"
        if c["staccato"] and not c["slur_in"]:
            return "staccato"
        if c["slur_in"]:
            return "legato"
        if c["accent_art"] == "marcato" and "marcato" in self.ranges:
            return "marcato"
        return "sustain"

    def gate(self, on: float, end: float, c: dict, art: str, last: bool) -> float:
        """When the note stops sounding (seconds), from its written end."""
        a = self.s["articulation"]
        written = end - on
        if art in ("pizzicato", "hit", "roll", "tremolo") and not c["staccato"]:
            return end
        if c["staccato"]:
            return on + written * (a["portato_gate"] if c["slur_in"] else a["staccato_gate"])
        if c["tenuto"] or c["fermata"]:
            return on + written * a["tenuto_gate"]
        return end - min(written * (1.0 - a["gate"]), a["max_gap_s"])

    # ---- notes
    def make_notes(self, chains: list[dict]) -> list[PNote]:
        out: list[PNote] = []
        s = self.s
        graces = defaultdict(list)
        for c in chains:
            if c["grace"] and not c["omit"]:
                graces[(c["voice"], c["beat"])].append(c)

        for c in chains:
            if c["omit"] or c["grace"]:
                continue
            head: Note = c["head"]
            q0, q1 = c["q0"], c["q1"]
            art = self.base_art(c)
            art, pitch = self.fit(art, c["pitch"], head.id, q0)
            params = {}
            if c["players_param"]:
                params["players"] = c["players_param"]
            copies = [""]
            if c["player"] == "a2" and self.cast.get("a2") == "double":
                copies = ["", "@2"]
            # grace notes in front of this note
            gs = sorted(graces.get((c["voice"], q0), []), key=lambda g: g["head"].grace) if q0 == c["beat"] else []
            if gs and not c.get("_graces_done"):
                for other in chains:
                    if other["voice"] == c["voice"] and other["q0"] == q0 and not other["grace"]:
                        other["_graces_done"] = True
                out += self.grace_notes(gs, c, copies)
                if s["grace"]["slur_to_main"] and art == "sustain":
                    art = "legato"
            segs = c["segments"]
            if c["trill"] and self.family != "percussion":
                out += self.trill_notes(c, art, pitch, params, copies)
                continue
            if c["low"]:                                   # the low notes of a broken chord: just before the beat
                t = self.sec(q0)
                b = s["chords"]["break_s"]
                a = "marcato" if "marcato" in self.ranges and art in ("sustain", "legato") else art
                for cp in copies:
                    out.append(PNote(key=head.id + cp, src=c["ids"], part=self.part.id, voice=c["voice"],
                                     pitch=pitch, score_pitch=c["score_pitch"], q0=q0, q1=q1, role="chord_low",
                                     art=a, on=t - b, off=t, group=q0, early=True, accent=c["accent"],
                                     params=dict(params), head=head))
                continue
            for i, (a_q, b_q) in enumerate(segs):
                first, last = i == 0, i == len(segs) - 1
                on, end = self.sec(a_q), self.sec(b_q, "end")
                seg_art = art
                if not first and art == "legato":
                    seg_art = "sustain"                     # repeated strokes are re-attacked
                joined = last and c["slur_out"] and not c["staccato"]
                off = end if joined else self.gate(on, end, c, seg_art, last)
                if seg_art == "sustain" and not (joined or c["tenuto"] or c["fermata"])                         and "staccato" in self.ranges:
                    # too short for the sustain samples to speak: the short stroke (perform.response). Not the
                    # first note of a slur: the next note needs a sounding note to be slurred from
                    lo, hi = self.ranges["staccato"]
                    limit = min(response.short_below(self.table_inst), self.s["articulation"]["short_max_s"])
                    if off - on < limit and lo <= pitch <= hi:
                        seg_art = "staccato"
                        self.rep["substitutions"][f"sustain -> staccato (sounds for less than {limit:g} s: "
                                                  "the sustain samples do not speak in time)"] += len(copies)
                for cp in copies:
                    key = head.id + (f"~{i + 1}" if len(segs) > 1 else "") + cp
                    out.append(PNote(key=key, src=c["ids"], part=self.part.id, voice=c["voice"], pitch=pitch,
                                     score_pitch=c["score_pitch"], q0=a_q, q1=b_q,
                                     role="stroke" if len(segs) > 1 else "note", art=seg_art, on=on, off=off,
                                     group=a_q, join=b_q if joined else None,
                                     accent=(c["accent"] or c["accent_art"]) if first else None,
                                     params=dict(params), n=len(segs), head=head))
        return out

    def grace_notes(self, gs: list[dict], main: dict, copies: list[str]) -> list[PNote]:
        g = self.s["grace"]
        q = main["q0"]
        t = self.sec(q)
        qpm = self.tm.qpm_at(float(q))
        m = len({c["head"].grace for c in gs})
        # the time they may take: their written value, a ceiling, and a share of the note before
        written = min(float(c["head"].duration) for c in gs) * 60.0 / qpm
        each = min(written, g["max_s"])
        prev = max((n.onset for n in self.part.notes if n.voice == main["voice"] and n.onset < q and not n.grace),
                   default=None)
        if prev is not None:
            room = (t - self.sec(prev)) * g["share_of_previous"]
            each = min(each, room / m)
        slots = sorted({c["head"].grace for c in gs})        # most negative first
        out = []
        for c in gs:
            k = slots.index(c["head"].grace)
            on = t - (m - k) * each
            art, pitch = self.fit("pizzicato" if self.technique(q) == "pizzicato" else
                                  ("sustain" if k == 0 else "legato"), c["pitch"], c["head"].id, q)
            for cp in copies:
                out.append(PNote(key=c["head"].id + cp, src=c["ids"], part=self.part.id, voice=c["voice"],
                                 pitch=pitch, score_pitch=c["score_pitch"], q0=c["q0"], q1=c["q1"], role="grace",
                                 art=art, on=on, off=on + each, group=q, early=True,
                                 params={"players": main["players_param"]} if main["players_param"] else {},
                                 head=c["head"]))
        self.rep["counts"]["grace_notes"] += len(gs)
        return out

    def trill_notes(self, c: dict, art: str, pitch: int, params: dict, copies: list[str]) -> list[PNote]:
        """A trill written out: the main note and the next step of the key above it, starting and ending on the
        main note (or starting on the upper note when the settings say so)."""
        t = self.s["trill"]
        head: Note = c["head"]
        q0, q1 = c["q0"], c["q1"]
        on, end = self.sec(q0), self.sec(q1, "end")
        override = next((x for x in self.s.get("_unit", {}).get("trills", []) if x.get("note") == head.id), {})
        key = self.part.key_at(q0)
        if "interval" in override:
            upper_pitch = pitch + int(override["interval"])
        else:
            up = upper_neighbour(head.written, key.fifths if key else 0)
            upper_pitch = pitch + (up.midi - head.written.midi)
        start_upper = override.get("start", t["start"]) == "upper"
        n = max(int(t["min_notes"]), int(round((end - on) * t["rate_hz"])))
        if (n % 2 == 0) != start_upper:                      # end on the main note
            n += 1
        off_last = self.gate(on, end, c, "legato", True) if not c["slur_out"] else end
        _, upper_pitch = self.fit("legato", upper_pitch, head.id + " (trill auxiliary)", q0)
        out = []
        step = (end - on) / n
        for i in range(n):
            is_upper = (i % 2 == 0) == start_upper
            a, b = on + i * step, on + (i + 1) * step
            for cp in copies:
                out.append(PNote(key=f"{head.id}~t{i + 1}{cp}", src=c["ids"], part=self.part.id, voice=c["voice"],
                                 pitch=upper_pitch if is_upper else pitch, score_pitch=c["score_pitch"], q0=q0,
                                 q1=q1, role="trill", art=art if i == 0 else "legato", on=a,
                                 off=off_last if i == n - 1 else b, group=q0,
                                 join=q1 if (i == n - 1 and c["slur_out"]) else None,
                                 accent=c["accent"] if i == 0 else None, params=dict(params), n=n, head=head))
        self.rep["counts"]["trills_written_out"] += 1
        self.note_list("trill", f"{head.id} {head.written.name} {self.where(q0)}: {n} notes, auxiliary "
                                f"+{upper_pitch - pitch} semitones")
        return out

    # ---- time: humanize, borrowed time, slurs
    def humanize(self, notes: list[PNote]) -> None:
        h = dict(self.s["humanize"])
        h.update(h.get("by_family", {}).get(self.family, {}))
        h.update(self.cast.get("humanize", {}))
        sd_t, sd_l, share = h["timing_ms"] / 1000.0, h["level_db"], h["share_of_gap"]
        groups = sorted({n.group for n in notes})
        times = [self.sec(q) for q in groups]
        self.dt: dict[Fraction, float] = {}
        self.dl: dict[Fraction, float] = {}
        prev_t = None
        for q, t in zip(groups, times):
            sd = sd_t if prev_t is None else min(sd_t, share * max(t - prev_t, 0.0))
            z = float(np.clip(self.rng.normal(0.0, 1.0), -2.0, 2.0))
            zl = float(np.clip(self.rng.normal(0.0, 1.0), -2.0, 2.0))
            self.dt[q] = z * sd
            self.dl[q] = zl * sd_l
            prev_t = t
        moved = np.asarray([t + self.dt[q] for q, t in zip(groups, times)])
        next_onset = np.minimum.accumulate(moved[::-1])[::-1]        # the earliest onset from each group on
        for n in notes:
            d = self.dt[n.group]
            off = n.off
            n.on += d
            if n.join is not None and n.join in self.dt:
                n.off = off + self.dt[n.join]                         # a slur: it ends where the next note begins
            elif n.early:
                n.off = off + d
            else:                                                     # it ended before that onset: it still does
                j = bisect.bisect_left(times, off - 1e-6)
                n.off = min(off + d, next_onset[j] - 0.002) if j < len(times) else off + d
        # early notes (grace notes, the low half of a broken chord) take their time from the note before
        earliest: dict[tuple, float] = {}
        for n in notes:
            if n.early:
                k = (n.voice if n.role == "grace" else "*", n.group)
                earliest[k] = min(earliest.get(k, n.on), n.on)
        if earliest:
            for (voice, q), t in earliest.items():
                for n in notes:
                    if n.group < q and n.on < t < n.off and (voice == "*" or n.voice == voice):
                        n.off = t
                        n.join = None
                        self.rep["counts"]["shortened_for_an_early_note"] += 1
        for n in notes:
            n.on = max(0.0, n.on)
            if n.off - n.on < 0.005:
                n.off = n.on + 0.005

    # ---- dynamics -> velocity and expression
    def level_points(self, n: PNote, adj: float, dur: float) -> list[tuple[float, float]]:
        """The level of a held note over its length, as (seconds from its onset, dB): the dynamic line under it.
        A ramp gets a point every `expr_step_qn`; a subito mark becomes a quick step. A new mark in the note's last
        moments is not played (a tied note cannot re-attack): the note ends at the level it had."""
        d = self.s["dynamics"]
        t0, t_end = self.sec(n.q0), self.sec(n.q1, "end")
        pieces = self.line.pieces(n.q0, n.q1)
        keep = [pieces[0]] + [pc for pc in pieces[1:] if t_end - self.sec(pc[0]) >= d["expr_min_s"]]
        if len(keep) < len(pieces):                           # stay at the level reached, to the end
            _qa, qb, _la, lb = keep[-1]
            keep.append((qb, n.q1, lb, lb))
        step = Fraction(str(d["expr_step_qn"]))
        pts: list[tuple[float, float]] = []
        for qa, qb, la, lb in keep:
            k = 1 if la == lb else max(1, int((qb - qa) / step))
            for i in range(k + 1):
                x = qa + (qb - qa) * Fraction(i, k)
                lv = la + (lb - la) * i / k
                tt = min(max(self.sec(x, "end") - t0, 0.0), dur)
                if pts and abs(tt - pts[-1][0]) < 1e-4:
                    if abs(lv - pts[-1][1]) < 0.05:
                        continue
                    tt = min(pts[-1][0] + 0.03, dur)          # a subito change: 30 ms, not a click
                    if tt <= pts[-1][0]:
                        continue
                pts.append((tt, lv + adj))
        if len(pts) > d["expr_max_points"]:
            idx = sorted(set(np.linspace(0, len(pts) - 1, d["expr_max_points"]).round().astype(int)))
            pts = [pts[i] for i in idx]
        if pts and pts[-1][0] < dur - 1e-3:
            pts.append((dur, pts[-1][1]))
        return pts

    def dynamics(self, notes: list[PNote]) -> None:
        d = self.s["dynamics"]
        L = self.s["levels_db"]
        offset = float(self.cast.get("level_db", 0.0))
        clamps = []
        boosts: list[float] = []
        marcato_strokes = 0
        short_strokes = sum(1 for n in notes if n.art == "staccato" and n.role in ("note", "stroke"))
        for n in notes:
            q = n.q0 if n.role not in ("grace",) else n.group
            adj = offset + self.dl.get(n.group, 0.0)          # what this note adds to the line's level
            if n.role == "grace":
                adj += d["grace_db"]
            if n.art in ("sustain", "marcato") and n.role in ("note", "stroke"):
                # a short sustained note is raised by what its sample still lacks at that length (measured)
                up = response.sustain_boost(self.table_inst, n.off - n.on, self.line.level(q) + adj,
                                            self.s["articulation"]["short_boost_max_db"])
                if up > 0.05:
                    adj += up
                    boosts.append(up)
            base = self.line.level(q) + adj
            attack = base
            if n.accent in ("fp", "sfp"):
                before = self.line.level(q - EPS_Q) + adj
                attack = max(L[d["fp_attack"]] + adj, before) + d["accent_db"][n.accent]
            elif n.accent:
                attack = base + d["accent_db"].get(n.accent, 0.0)
            if n.head is not None and "staccatissimo" in n.head.articulations:
                attack += d["accent_db"]["staccatissimo"]
            dur = n.off - n.on
            v_att, clamp = self.loud.velocity(self.table_inst, n.art, n.pitch, attack)
            if n.art == "staccato" and clamp > d["marcato_above_db"] and n.role in ("note", "stroke") \
                    and "marcato" in self.ranges and self.ranges["marcato"][0] <= n.pitch <= self.ranges["marcato"][1]:
                # a short stroke the short samples cannot bring to its level (the violins' spiccato ends about
                # 3.5 dB under ff) is played marcato, on the string, as a player would at that dynamic. A run of
                # short marcato notes lands a little under the sustain table that places marcato: added back
                v2, c2 = self.loud.velocity(self.table_inst, "marcato", n.pitch,
                                            attack - response.marcato_offset(self.table_inst))
                if c2 < clamp - d["marcato_gain_min_db"]:
                    n.art, v_att, clamp = "marcato", v2, c2
                    marcato_strokes += 1
            held = n.art in ("sustain", "legato", "marcato", "tremolo", "roll") and n.role in ("note", "stroke")
            n.level, n.clamp, n.mark = attack, clamp, self.line.level(q)
            points: list[tuple[float, float]] = []            # (seconds from the onset, level)
            if held and dur >= d["expr_min_s"]:
                points = self.level_points(n, adj, dur)
            if n.accent and held and dur >= d["accent_long_s"] and attack - base > 0.25:
                hold, fall = d["accent_hold_s"], d["accent_fall_s"]
                back = min(hold + fall, dur)
                ts, ls = [x[0] for x in points] or [0.0], [x[1] for x in points] or [base]
                points = [(0.0, attack), (hold, attack), (back, float(np.interp(back, ts, ls))),
                          *[(x, lv) for x, lv in points if x > back + 1e-3]]
                if points[-1][0] < dur - 1e-3:
                    points.append((dur, points[-1][1]))
            if len(points) >= 2 and max(lv for _, lv in points) - min(lv for _, lv in points) > 0.4:
                vs = [self.loud.velocity(self.table_inst, n.art, n.pitch, lv)[0] for _, lv in points]
                vmax = max(vs)
                n.velocity = vmax
                n.expr = [[round(x, 4), round(v / vmax, 4)] for (x, _), v in zip(points, vs)]
                n.hold = True
            else:
                n.velocity = v_att
            if abs(clamp) > 1.0:
                clamps.append((n, clamp))
        self.rep["short_sustained_notes_raised"] = {
            "events": len(boosts), "mean_db": round(float(np.mean(boosts)), 2) if boosts else 0.0,
            "max_db": round(max(boosts, default=0.0), 2)}
        self.rep["loud_short_strokes_played_marcato"] = {"events": marcato_strokes, "of_short_strokes": short_strokes}
        too_loud = [c for _, c in clamps if c > 0]
        too_soft = [c for _, c in clamps if c < 0]
        self.rep["dynamics_clamped"] = {
            "events": len(clamps), "of": len(notes),
            "louder_than_the_instrument": {"events": len(too_loud), "worst_db": round(max(too_loud, default=0.0), 1)},
            "softer_than_the_instrument": {"events": len(too_soft), "worst_db": round(min(too_soft, default=0.0), 1)},
            "by_accent": dict(Counter((n.accent or "none") for n, _ in clamps)),
            "first": [f"{n.key} {self.where(n.q0)} level {n.level:+.1f} dB, short by {c:+.1f} dB"
                      for n, c in clamps[:8]]}

    # ---- checks against the instrument
    def playability(self, notes: list[PNote]) -> None:
        errs = self.rep["errors"]
        for n in notes:
            if n.art not in self.ranges:
                errs.append(f"{n.key}: articulation {n.art} not supported {self.where(n.q0)}")
        pts = sorted([(n.on, 1, n) for n in notes] + [(n.off - 1e-4, -1, n) for n in notes],
                     key=lambda p: (p[0], p[1]))
        cur = peak = 0
        over: list[PNote] = []
        for _t, dlt, n in pts:
            cur += dlt
            if cur > peak:
                peak = cur
            if dlt > 0 and cur > self.maxpoly:
                over.append(n)
        self.rep["max_simultaneous"] = peak
        self.rep["polyphony"] = self.maxpoly
        if notes:                                           # what is asked of the instrument, against what it has
            written = [n.score_pitch for n in notes if n.role in ("note", "chord_low", "grace", "stroke")]
            played = [n.pitch for n in notes]
            self.rep["pitch_range"] = {
                "score": [min(written), max(written)] if written else None,
                "events": [min(played), max(played)],
                "instrument": [min(r[0] for r in self.ranges.values()), max(r[1] for r in self.ranges.values())],
                "instrument_is_provisional": not self.available}
        seen = set()
        for n in over:
            w = self.where(n.q0)
            if w not in seen:
                seen.add(w)
                errs.append(f"more than {self.maxpoly} notes at once {w} ({n.key})")

    def run(self) -> list[PNote]:
        chains = self.build_chains()
        self.rep["sounding_notes"] = len(chains)
        self.assign_players(chains)
        self.handle_chords(chains)
        notes = self.make_notes(chains)
        self.humanize(notes)
        self.dynamics(notes)
        self.playability(notes)
        c = self.rep["counts"]
        c["events"] = len(notes)
        c["strokes_written_out"] = sum(1 for n in notes if n.role == "stroke")
        c["pizzicato"] = sum(1 for n in notes if n.art == "pizzicato")
        c["legato"] = sum(1 for n in notes if n.art == "legato")
        c["staccato"] = sum(1 for n in notes if n.art == "staccato")
        c["expression_curves"] = sum(1 for n in notes if n.expr)
        c["accents"] = sum(1 for n in notes if n.accent)
        self.rep["velocity"] = {"min": round(min((n.velocity for n in notes), default=0), 1),
                                "max": round(max((n.velocity for n in notes), default=0), 1)}
        self.rep["counts"] = dict(sorted(c.items()))
        self.rep["substitutions"] = dict(self.rep["substitutions"])
        self.rep["listed"] = {k: v for k, v in self.rep["listed"].items()}
        self.rep["texts_not_interpreted"] = dict(self.rep["texts_not_interpreted"])
        self.chains = chains
        return notes


# ---------------------------------------------------------------------------------------------- the ensemble
def ensemble_entries(performers: dict[str, "PartPerformer"], settings: dict) -> None:
    """An entry after a long rest that carries no dynamic of its own takes the level the others are playing.

    Old editions do not repeat the dynamic for a part that comes back in: its last mark may be an ff from fifty
    bars ago while everyone else is at p. Players read the level from the ensemble; so do we: the median level of
    the other parts sounding at that moment, when it is further than `tolerance_db` from the part's own stale
    level. Every case is listed in the report."""
    cfg = settings["dynamics"].get("entry")
    if not cfg:
        return
    rest_min = Fraction(str(cfg["rest_qn"]))
    spans = {pid: pp.sounding_spans() for pid, pp in performers.items()}

    def sounding(pid: str, q) -> bool:
        return any(a - 2 <= q < b + 2 for a, b in spans[pid])

    for pid, pp in performers.items():
        adopted = []
        prev_end = Fraction(0)
        for a, b in spans[pid]:
            marked = any(prev_end - 1 < m <= a + 1 for m in pp.own_marks)
            if a - prev_end >= rest_min and not marked:
                own = pp.line.level(a)
                others = [o.line.level(a) for k, o in performers.items() if k != pid and sounding(k, a)]
                if len(others) >= int(cfg["min_parts"]):
                    med = float(np.median(others))
                    if abs(med - own) > cfg["tolerance_db"]:
                        adopted.append((a, med))
                        pp.note_list("level_from_the_ensemble",
                                     f"{pp.where(a)}: no dynamic at this entry after {float(a - prev_end):g} qn of "
                                     f"rest; its last mark gives {own:+.1f} dB, {len(others)} other parts play "
                                     f"{med:+.1f} dB", limit=200)
            prev_end = b
        if adopted:
            pp.build_dynamic_line(adopted)


# ---------------------------------------------------------------------------------------------- one unit
def cast_for(part: Part, settings: dict) -> dict:
    """The part's settings: its instrument, its family's defaults, and what the engine knows about the instrument.
    An instrument that does not exist yet is played by rule of a stand-in (`until_available: {like, ranges, ...}`)."""
    c = settings["parts"].get(part.id)
    if not c or "instrument" not in c:
        raise Problem(f"the interpretation casts no instrument for part '{part.id}' (settings.parts)")
    stand_in = None
    try:
        desc = describe(c["instrument"])
    except KeyError:
        alt = c.get("until_available")
        if not alt or "like" not in alt:
            raise Problem(f"part '{part.id}': no instrument '{c['instrument']}' exists, and the interpretation "
                          "names no stand-in (until_available.like)") from None
        stand_in = alt["like"]
        base = describe(stand_in)
        ranges = {a: list(alt["range"]) for a in base["ranges"]} if "range" in alt else base["ranges"]
        desc = {**base, "id": c["instrument"], "ranges": ranges,
                "max_polyphony": alt.get("max_polyphony", base["max_polyphony"])}
    return {**settings["families"].get(desc["family"], {}), **c, "_describe": desc, "_stand_in": stand_in}


def interpret(score: Score, settings: dict, unit_id: str, tables=None) -> Performance:
    """Score -> Performance. The score is modified by the unit's errata (pass a freshly loaded one)."""
    unit = settings["units"].get(unit_id, {})
    settings = {**settings, "_unit": unit}
    errata = apply_errata(score, unit.get("errata", []))
    tm, time_report = timing.tempo_map(score, unit, settings)
    lead = float(unit.get("lead_in_s", settings.get("lead_in_s", 0.0)))
    if lead > 0:
        tm.pause(0.0, lead)
    metre = timing.metre_map(score)
    loud = LoudnessModel(tables, settings["reference_lufs"]) if tables else LoudnessModel(
        reference_lufs=settings["reference_lufs"])
    seed = int(settings.get("seed", 0)) * 1000003 + zlib.crc32(unit_id.encode())
    events: list[NoteEvent] = []
    rows: list[dict] = []
    parts_report = {}
    performers = {}
    for part in score.parts:
        pp = PartPerformer(score, part, cast_for(part, settings), settings, tm, loud, seed)
        pp.read_marks()
        performers[part.id] = pp
    ensemble_entries(performers, settings)
    for part in score.parts:
        pp = performers[part.id]
        notes = pp.run()
        pp.rep["omitted"] = [{"note": c["head"].id, "why": c["omit"], "at": score.where(c["q0"])}
                             for c in pp.chains if c["omit"] and c["omit"] != "merged"]
        parts_report[part.id] = pp.rep
        for n in notes:
            ev = NoteEvent(pitch=float(n.pitch), start=round(n.on, 6), duration=round(n.off - n.on, 6),
                           velocity=round(float(np.clip(n.velocity, 1, 127)), 1), articulation=n.art,
                           expr=n.expr, params=n.params, track=pp.track, instrument=pp.inst)
            events.append(ev)
            b = score.bar_at(n.q0)
            rows.append({"key": n.key, "src": n.src, "part": part.id, "track": pp.track, "role": n.role,
                         "q0": str(n.q0), "q1": str(n.q1), "score_pitch": n.score_pitch, "pitch": n.pitch,
                         "bar": b.number, "source_bar": b.source_bar, "pass": b.rep,
                         "level_db": round(n.level, 2), "mark_db": round(n.mark, 2), "n": n.n})
    order = sorted(range(len(events)), key=lambda i: (events[i].start, events[i].track, events[i].pitch,
                                                      rows[i]["key"]))
    events = [events[i] for i in order]
    rows = [rows[i] for i in order]
    length_s = tm.seconds(float(score.length), "end")
    missing = {pid: p["instrument"] for pid, p in parts_report.items() if not p["available"]}
    report = {"unit": unit_id, "score_notes": score.note_count(), "events": len(events),
              "length_qn": str(score.length), "length_seconds": round(length_s, 3), "lead_in_s": lead,
              "errata": errata, "time": time_report, "parts": parts_report,
              # an instrument that does not exist yet cannot fail the unit: its list is kept apart
              "playability_errors": sum(len(p["errors"]) for p in parts_report.values() if p["available"]),
              **({"not_available_yet": missing,
                  "playability_errors_of_missing_instruments":
                      sum(len(p["errors"]) for p in parts_report.values() if not p["available"])} if missing else {})}
    return Performance(unit_id, events, rows, tm, metre, score.length, length_s, report)
