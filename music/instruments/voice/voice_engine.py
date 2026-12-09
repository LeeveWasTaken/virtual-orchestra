"""The engine of the sung voices built from VocalSet: one singer, one line.

A note is a recorded note of that singer on that vowel (voice_prep.py: cut, on pitch, levelled, looped), chosen
for its pitch, its length and its dynamic:
  * pitch: the take on the note itself if there is a good one, else a neighbour read faster or slower (at most
    two semitones; `Line.report` counts them),
  * length: a short note takes a take that is long enough without its loop (notes cut from scales, which carry
    little vibrato); a long note takes the longest loop (long tones, then arpeggio notes),
  * dynamic: the piano takes below velocity 72, the forte takes above; within a layer velocity is gain and a tilt
    above 1.5 kHz that leads one layer's colour into the other's; `tone: straight` takes the straight-tone takes.
A slur (legato) has no new onset: the old note glides towards the new one while it fades, the new one arrives from
the old one's side (up to two semitones each, 80 ms, equal power).
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from core import SR
from core.events import NoteEvent
from voice_dsp import positions, raised, shelf_split, varispeed
from voice_prep import PRE_ONSET, SHELF_HZ, prepared, table

VOWELS = "aeiou"
ALIASES = {"aah": "a", "ah": "a", "eh": "e", "ee": "i", "oh": "o", "ooh": "u", "oo": "u"}
SPLIT_V = 72.0             # velocity at which the piano takes hand over to the forte takes
XF_SLUR = 0.080            # s
STAC_BODY = 0.16           # s: the longest a staccato note sounds before its release
LEAD = PRE_ONSET - 0.02    # s: a recorded onset starts this long before the note (its voiced part 20 ms after)
PITCH_COST = {0: 0.0, 1: 0.6, 2: 1.6, 3: 3.2, 4: 5.0}
SRC_SR = 44100.0


def gain_db(d, ff_db: float = 1.5):
    """Dynamic (velocity / 127 x expression) to gain: 26 dB per decade below velocity 96, `ff_db` more at 127
    (above 96 the colour of the forte takes carries most of what ff is). The choir uses the same law: the notes
    one of its parts sings at once share that part's power (voice_choir.py), so its eight notes at ff stay under
    full scale without the top being held down."""
    v = np.maximum(np.asarray(d, dtype=float) * 127.0, 1.0)
    return np.where(v <= 96.0, 26.0 * np.log10(v / 96.0), ff_db * (v - 96.0) / 31.0)


@lru_cache(maxsize=None)
def singer_takes(singer: str) -> dict:
    by: dict = {}
    for t in table()["takes"]:
        if t["singer"] == singer:
            by.setdefault((t["vowel"], t["layer"]), []).append(t)
    return by


@lru_cache(maxsize=None)
def tilt_db(singer: str) -> float:
    """What the singer's forte has more than the piano between 2 and 4 kHz (median over the notes sung in both)."""
    by = singer_takes(singer)
    d = []
    for v in VOWELS:
        f = [t for t in by.get((v, "f"), []) if t["ctx"] != "long"]
        p = [t for t in by.get((v, "p"), []) if t["ctx"] != "long"]
        for m in {t["midi"] for t in f} & {t["midi"] for t in p}:
            d.append(np.mean([t["bands"][3] for t in f if t["midi"] == m])
                     - np.mean([t["bands"][3] for t in p if t["midi"] == m]))
    return float(np.clip(np.median(d), 2.0, 8.0)) if d else 4.0


@lru_cache(maxsize=None)
def brightness(singer: str, vowel: str, key: int) -> dict:
    """How bright the singer's takes of that vowel are around that note (share of the energy between 2 and 4 kHz,
    dB; mean over the takes within two semitones, else within five, else of the vowel), per layer; `centre` is
    the middle between piano and forte."""
    by = singer_takes(singer)
    out = {}
    for lay in "fps":
        T = by.get((vowel, lay), [])
        for r in (2, 5, 99):
            b = [t["bands"][3] for t in T if abs(t["midi"] - key) <= r]
            if b:
                out[lay] = float(np.mean(b))
                break
    have = [out[k] for k in "pf" if k in out]
    out["centre"] = float(np.mean(have)) if have else out.get("s", -20.0)
    out.setdefault("s", out["centre"])
    return out


def reach(singer: str, layers: tuple, pitch: int, vowel: str) -> int | None:
    """Semitones to the nearest take of these layers on that vowel (None: nothing within four)."""
    by = singer_takes(singer)
    ds = [abs(t["midi"] - pitch) for lay in layers for t in by.get((vowel, lay), [])]
    return min(ds) if ds and min(ds) <= 4 else None


def covered(singer: str, layers: tuple, max_reach: int = 2) -> tuple[int, int]:
    """The longest run of semitones every vowel reaches within `max_reach` semitones of a take."""
    by = singer_takes(singer)
    ok = []
    for p in range(24, 100):
        ok.append(all(any(abs(t["midi"] - p) <= max_reach for lay in layers for t in by.get((v, lay), []))
                      for v in VOWELS))
    best, cur, lo = (0, 0), 0, 0
    for i, v in enumerate(ok + [False]):
        if v:
            if cur == 0:
                lo = i
            cur += 1
        else:
            if cur > best[1] - best[0]:
                best = (lo, i)
            cur = 0
    return 24 + best[0], 24 + best[1] - 1


class Line:
    """One singer singing one line. `render(notes, n, rng)` returns mono audio; `report` says what was played."""

    def __init__(self, singer: str, gain_db_offset: float = 0.0, detune_cents: float = 0.0, ff_db: float = 1.5):
        self.singer = singer
        self.ff_db = ff_db
        self.by = singer_takes(singer)
        self.delta = tilt_db(singer)
        self.offset = gain_db_offset
        self.detune = detune_cents
        self.report: list[dict] = []

    # ---- which recorded note ---------------------------------------------------------------------------
    def choose(self, pitch: float, vowel: str, layer: str, need: float, slurred: bool, counter: dict,
               force_core: bool = False, short: float = 0.0) -> tuple[dict, float | None]:
        """The take for a note, and for a short note (`short` seconds) where in the take it is cut."""
        key = int(round(pitch))
        if short:                                                # any layer: the stillest pitch decides
            order = {"f": {"f": 0.0, "p": 0.6, "s": 0.3}, "p": {"p": 0.0, "f": 0.6, "s": 0.3}, "s": {"s": 0.0}}[layer]
        else:
            order = {"f": {"f": 0.0, "p": 1.2, "s": 2.0}, "p": {"p": 0.0, "f": 1.2, "s": 2.0}, "s": {"s": 0.0}}[layer]
        best: list[tuple[float, dict]] = []
        for far in (2, 4):                                       # farther than two semitones only if nothing is nearer
            for lay, pen in order.items():
                for t in self.by.get((vowel, lay), []):
                    dp = abs(t["midi"] - key)
                    if dp > far:
                        continue
                    c = PITCH_COST[dp] + pen
                    first = t["c0"] if (slurred or force_core or short or not t["onset"]) else t["n0"] - PRE_ONSET * SRC_SR
                    avail = (t["le"] - first) / SRC_SR
                    loop = (t["le"] - t["ls"]) / SRC_SR
                    if need > avail:                           # the loop will be heard: a long one, a clean one
                        c += 2.5 * max(0.0, (0.6 - loop) / 0.6) + 4.0 * max(0.0, 0.9 - t["lcorr"])
                    if short or need < 0.45:                   # a short note: little vibrato in it
                        c += min(t["vib_cents"], 120.0) / 60.0
                    c += max(0.0, 32.0 - (t["raw"] - t["floor"])) / 6.0
                    if t["onset"] and not slurred and not force_core and not short and need >= 0.35:
                        c -= 0.4
                    best.append((c, t))
            if best:
                break
        if not best:
            raise LookupError(f"{self.singer}: no take near pitch {key} on '{vowel}' ({layer})")
        if short:
            # of the six likeliest, the one whose pitch stands stillest for the note's length (30 cents of
            # movement weigh as much as a semitone of distance)
            best.sort(key=lambda ct: (ct[0], ct[1]["id"]))
            scored = []
            for c, t in best[:6]:
                o, mean, rng_ = prepared(t).still(short * 2.0 ** ((key - t["midi"]) / 12.0))
                scored.append((c + min(rng_, 300.0) / 50.0, t, o))
            lo = min(x[0] for x in scored)
            pool = sorted((x for x in scored if x[0] <= lo + 0.3), key=lambda x: x[1]["id"])
            k = counter.get((key, vowel, layer, "short"), counter["start"])
            counter[(key, vowel, layer, "short")] = k + 1
            _, t, o = pool[k % len(pool)]
            return t, o
        lo = min(c for c, _ in best)
        pool = sorted((t for c, t in best if c <= lo + 0.5), key=lambda t: t["id"])
        k = counter.get((key, vowel, layer), counter["start"])
        counter[(key, vowel, layer)] = k + 1
        counter["again"] = k - counter["start"]                 # how often this note has been sung in this render
        return pool[k % len(pool)], None

    # ---- one line --------------------------------------------------------------------------------------
    def render(self, notes: list[NoteEvent], n: int, rng: np.random.Generator, force_core: bool = False) -> np.ndarray:
        out = np.zeros(n)
        notes = sorted(notes, key=lambda e: (e.start, e.pitch))
        counter = {"start": int(rng.integers(0, 1000))}
        slur_in = [False] * len(notes)
        for i in range(1, len(notes)):
            e, pr = notes[i], notes[i - 1]
            if ((e.articulation == "legato" or e.params.get("legato")) and pr.articulation != "staccato"
                    and e.start - pr.end <= 0.040 + 1e-9 and e.start > pr.start + 0.03):
                slur_in[i] = True
        for i, e in enumerate(notes):
            s_in = slur_in[i]
            s_out = i + 1 < len(notes) and slur_in[i + 1]
            stac = e.articulation == "staccato"
            vowel = norm_vowel(e.params.get("vowel"), e.articulation)
            sound = min(e.duration, STAC_BODY) if stac else e.duration
            if s_out:
                sound = notes[i + 1].start - e.start
            d_mean = float(np.mean(e.dynamic_at(np.linspace(0.0, sound, 9))))
            straight = str(e.params.get("tone", "vibrato")).lower() in ("straight", "senza", "none") \
                or e.params.get("vibrato") in (False, 0, "none", "off")
            layer = "s" if straight else ("f" if d_mean * 127.0 >= SPLIT_V else "p")
            d0 = float(e.dynamic_at(0.0))
            att = 0.025 if stac else float(np.interp(d0, [0.25, 0.6, 1.0], [0.09, 0.06, 0.04]))
            rel = XF_SLUR if s_out else (0.06 if stac else float(np.interp(d_mean, [0.25, 1.0], [0.16, 0.10])))
            need = sound + rel
            # a short note (under 0.35 s, and every staccato) is cut where a take's pitch stands still
            short = need if (stac or sound < 0.35) else 0.0
            take, cut = self.choose(e.pitch, vowel, layer, need, s_in, counter, force_core, short)
            p = prepared(take)
            real_onset = p.onset and not s_in and not force_core and cut is None
            lead = LEAD if real_onset else 0.0
            N = int(round((need + lead) * SR))
            offset = int(round(cut * SR)) if cut is not None else 0
            if cut is None and not real_onset and not s_in:
                # the same note again from the same take (there was no other): it begins 70 or 140 ms further
                # into the take's core, so that no two of three repeats are the same samples
                offset = int(0.07 * SR) * (counter.get("again", 0) % 3)
            # pitch: the take's distance to the note, the note's own mean put on pitch, glides of a slur.
            # The note's own mean is taken from 120 ms after its start if it is longer than a third of a
            # second (an onset's scoop is not the note's pitch, and CONTRACT 5 measures from there). A take
            # read faster or slower passes through its own time faster or slower: `speed`.
            speed = 2.0 ** ((e.pitch - take["midi"]) / 12.0)
            if cut is not None:
                head = p.still(short * speed, cut)[1]
            else:
                head = p.head_cents((sound + lead) * speed + offset / SR, from_core=not real_onset,
                                    skip=(lead + 0.12) * speed + offset / SR if sound >= 0.35 else offset / SR)
            semis = np.full(N, (e.pitch - take["midi"]) + (self.detune - head) / 100.0)
            if cut is not None:
                # a short note is read against its own pitch curve: what the take's vibrato moves the pitch
                # within these few tenths of a second comes out, and the note stands on its pitch
                dev = p.curve(cut, short * speed + 0.05) - head
                semis -= np.interp(np.arange(N) / SR * speed, (np.arange(len(dev)) + 0.5) * 0.005, dev) / 100.0
            xf = int(XF_SLUR * SR)
            if s_in:
                dp = float(np.clip(notes[i - 1].pitch - e.pitch, -2.0, 2.0))
                k = min(xf, N)
                semis[:k] += dp * (1.0 - raised(xf, True)[:k])
            i_f0 = int(round((sound + lead) * SR))
            if s_out:
                dp = float(np.clip(notes[i + 1].pitch - e.pitch, -2.0, 2.0))
                k = min(xf, N - i_f0)
                semis[i_f0:i_f0 + k] += dp * raised(xf, True)[:k]
                semis[i_f0 + k:] += dp
            moving = bool(np.any(np.abs(semis) > 1e-6))
            if moving:
                pos = positions(2.0 ** (semis / 12.0))
                u = p.stream(int(pos[-1]) + 80, from_core=not real_onset, offset=offset)
                y = varispeed(u, pos)
            else:
                y = p.stream(N, from_core=not real_onset, offset=offset)
            # envelope: onset (a recorded one keeps its own), release or the crossfade of a slur
            env = np.ones(N)
            if s_in:
                k = min(xf, N)
                env[:k] = np.sin(0.5 * np.pi * (np.arange(k) + 0.5) / xf)
            elif not real_onset:
                k = min(int(att * SR), N)
                env[:k] = raised(int(att * SR), True)[:k]
            k = N - i_f0
            if k > 0:
                ramp = (np.arange(k) + 0.5) / k
                env[i_f0:] *= np.cos(0.5 * np.pi * ramp) if s_out else raised(k, False)
            # dynamics: gain and the tilt that leads the layers into each other
            t_rel = np.maximum(np.arange(N) / SR - lead, 0.0)
            d = np.asarray(e.dynamic_at(t_rel), dtype=float) if e.expr else np.full(N, e.velocity / 127.0)
            v = d * 127.0
            # colour: every take is led to the brightness the singer has at that dynamic on that vowel around that
            # note (piano at velocity 45, forte at 105, a line between; the straight tone around its own). So the
            # layers meet where they hand over, and a take that is brighter or duller than its neighbours is evened
            ref = brightness(self.singer, vowel, int(round(e.pitch)))
            if layer == "s":
                want = ref["s"] + self.delta * np.clip((v - 75.0) / 60.0, -0.5, 0.5)
            else:
                want = ref["centre"] + self.delta * (np.clip((v - 45.0) / 60.0, 0.0, 1.0) - 0.5)
            G = np.clip(want - take["bands"][3], -9.0, 9.0)
            comp = np.where(G > 0, p.kc_up, p.kc_dn) * G
            amp = 10 ** ((gain_db(d, self.ff_db) - comp + self.offset) / 20.0)
            y = y + (10 ** (G / 20.0) - 1.0) * shelf_split(y, SHELF_HZ)
            y = y * env * amp
            a = int(round((e.start - lead) * SR))
            if a < 0:
                y, a = y[-a:], 0
            m = min(len(y), n - a)
            if m > 0:
                out[a:a + m] += y[:m]
            self.report.append({"pitch": float(e.pitch), "start": float(e.start), "take": take["id"],
                                "take_midi": take["midi"], "shift": float(e.pitch - take["midi"]),
                                "layer": take["layer"], "wanted": layer, "ctx": take["ctx"], "vowel": vowel,
                                "looped": bool(need + lead + offset / SR > (len(p.pre) - (0 if real_onset else p.core_off)
                                                                            + len(p.body)) / SR),
                                "real_onset": bool(real_onset), "slur": bool(s_in), "head_cents": round(head, 1),
                                "cut": cut, "tilt_db": round(float(np.mean(G)), 1)})
        return out


def norm_vowel(v, articulation: str = "") -> str:
    if v is None:
        v = {"aah": "a", "ooh": "u"}.get(articulation, "a")
    v = str(v).strip().lower()
    v = ALIASES.get(v, v)
    if v not in VOWELS:
        raise ValueError(f"vowel '{v}' not one of a e i o u")
    return v
