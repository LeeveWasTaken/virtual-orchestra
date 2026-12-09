"""MusicXML importer: a partwise MusicXML score (.mxl or .musicxml) -> perform.score.Score.

    python music/perform/importers/musicxml.py beethoven-5 --unit mvt3-4

reads   music/pieces/<piece>/import.json    (per unit: importer "musicxml", source file, measure range, movements,
                                             the source parts that make each part of the score)
writes  music/pieces/<piece>/units/<unit>/score.json          the score
        music/pieces/<piece>/units/<unit>/import_report.json  what was read: measure lengths, play order, ranges,
                                                              transposition changes, what was not understood

Standard library only (zipfile, xml.etree). The file is DATA: it is parsed, never executed; a document type with
its own entity declarations is refused (expat does not fetch the external DTD), and the archive member is read into
memory, never unpacked to disk.

What is read: notes, rests, chords, voices (backup / forward), ties, slurs, articulations, stem tremolo, trills and
their wavy lines, grace notes, fermatas (on notes and on rests), dynamics, hairpins, words with their dashes (cresc.,
poco ritard.), metronome marks and <sound tempo>, key, time and clef changes, transposition (also where it changes
inside a part), repeat barlines and their endings.

Repeats are unfolded here (a MusicXML file is folded): measures are laid out in the order they are played, and a
measure played twice gives every note twice (`/p1`, `/p2` in its id). Jumps (D.S., D.C.) are NOT taken; they are
listed in the diagnostics. Ties, slurs, hairpins and dashes are followed in playing order, so they work across a
repeat sign.

Two source parts can make ONE part of the score ("Flute 1" + "Flute 2" -> "flutes", players 2): each becomes a
voice ("1", "2"), which is how the interpreter recognises the two players of a wind staff.

MuseScore quirks handled (seen in MuseScore Studio 4.7.3 exports):
  * At every section start the <attributes> block restates the part's FIRST transposition, whatever instrument is
    playing. Such a restatement (it comes with <divisions>) is ignored after the first measure; a transposition
    changes only with an <attributes> holding nothing but <transpose> or with an instrument change.
  * An instrument change to an instrument in C writes no <transpose> at all (clarinet in B flat -> in C).
  * Dynamic letters inside words are SMuFL glyphs ("più" + U+E522 = più f).
  * A stem tremolo under a hidden tuplet (a half note with time-modification 6:4 and one stroke) means six strokes
    to the half note: the stroke value is scaled by the tuplet.
  * Measure numbers restart with every movement; `movements` in import.json names them, and a bar is located by
    movement and printed number.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import zipfile
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree as ET

MUSIC = Path(__file__).resolve().parents[2]
if str(MUSIC) not in sys.path:
    sys.path.insert(0, str(MUSIC))

from perform.importers.lilypond import DYNAMIC_WORDS, classify_text  # noqa: E402
from perform.score import (Bar, Fermata, Key, Mark, Note, Part, Pitch, Score, Spanner, Voice)  # noqa: E402

MAX_XML_BYTES = 400 * 1024 * 1024
TYPE_QN = {"breve": Fraction(8), "whole": Fraction(4), "half": Fraction(2), "quarter": Fraction(1),
           "eighth": Fraction(1, 2), "16th": Fraction(1, 4), "32nd": Fraction(1, 8), "64th": Fraction(1, 16),
           "128th": Fraction(1, 32)}
TYPE_NAME = {"breve": "\\breve", "whole": "1", "half": "2", "quarter": "4", "eighth": "8", "16th": "16",
             "32nd": "32", "64th": "64", "128th": "128"}
FLAGS = {"breve": 0, "whole": 0, "half": 0, "quarter": 0, "eighth": 1, "16th": 2, "32nd": 3, "64th": 4}
ARTICULATIONS = {"staccato": "staccato", "staccatissimo": "staccatissimo", "spiccato": "staccato",
                 "accent": "accent", "strong-accent": "marcato", "tenuto": "tenuto",
                 "detached-legato": "portato", "stress": "accent"}
# SMuFL dynamics range (U+E520 ...): MuseScore writes dynamic letters inside text as these glyphs
SMUFL_DYNAMICS = {0xE520: "p", 0xE521: "m", 0xE522: "f", 0xE523: "r", 0xE524: "s", 0xE525: "z", 0xE526: "n",
                  0xE527: "pppppp", 0xE528: "ppppp", 0xE529: "pppp", 0xE52A: "ppp", 0xE52B: "pp", 0xE52C: "mp",
                  0xE52D: "mf", 0xE52E: "pf", 0xE52F: "ff", 0xE530: "fff", 0xE531: "ffff", 0xE532: "fffff",
                  0xE533: "ffffff", 0xE534: "fp", 0xE535: "fz", 0xE536: "sf", 0xE537: "sfp", 0xE538: "sfpp",
                  0xE539: "sfz", 0xE53A: "sfzp", 0xE53B: "sffz", 0xE53C: "rf", 0xE53D: "rfz"}
TEMPO_WORDS = ("rit", "rall", "accel", "string", "a tempo", "tempo i", "tempo primo", "allegro", "allegretto",
               "andante", "adagio", "presto", "largo", "lento", "moderato", "vivace", "più moto", "piu moto",
               "più mosso", "meno mosso", "meno moto")
JUMP_WORDS = ("d.s.", "d.c.", "dal segno", "da capo", "al fine", "al coda")
MAJOR_TONIC = {-7: "Cb", -6: "Gb", -5: "Db", -4: "Ab", -3: "Eb", -2: "Bb", -1: "F", 0: "C", 1: "G", 2: "D",
               3: "A", 4: "E", 5: "B", 6: "F#", 7: "C#"}
MINOR_TONIC = {-7: "Ab", -6: "Eb", -5: "Bb", -4: "F", -3: "C", -2: "G", -1: "D", 0: "A", 1: "E", 2: "B",
               3: "F#", 4: "C#", 5: "G#", 6: "D#", 7: "A#"}


class MusicXMLError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------- reading the file
def load_xml(path: Path) -> tuple[ET.Element, str]:
    """(root element, sha256 of the file). .mxl: the rootfile named by META-INF/container.xml, read in memory."""
    path = Path(path)
    blob = path.read_bytes()
    sha = hashlib.sha256(blob).hexdigest()
    if blob[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            names = z.namelist()
            root_name = None
            if "META-INF/container.xml" in names:
                c = ET.fromstring(z.read("META-INF/container.xml"))
                rf = c.find(".//rootfile")
                root_name = rf.get("full-path") if rf is not None else None
            if root_name is None:
                root_name = next((n for n in names if not n.startswith("META-INF") and n.endswith(".xml")), None)
            if root_name not in names:
                raise MusicXMLError(f"{path.name}: no score inside the archive")
            info = z.getinfo(root_name)
            if info.file_size > MAX_XML_BYTES:
                raise MusicXMLError(f"{path.name}: {root_name} is {info.file_size} bytes unpacked; refused")
            blob = z.read(root_name)
    head = blob[:4096]
    if b"<!ENTITY" in blob[:65536] or (b"<!DOCTYPE" in head and b"[" in head[head.index(b"<!DOCTYPE"):].split(b">")[0]):
        raise MusicXMLError(f"{path.name}: the document declares its own entities; refused")
    root = ET.fromstring(blob)
    if root.tag != "score-partwise":
        raise MusicXMLError(f"{path.name}: <{root.tag}>; only score-partwise is read")
    return root, sha


def smufl_text(s: str) -> str:
    """Text with SMuFL dynamic glyphs replaced by their letters; other private-use glyphs (a metronome note) dropped."""
    out = []
    for ch in s:
        o = ord(ch)
        if o in SMUFL_DYNAMICS:
            out.append(SMUFL_DYNAMICS[o])
        elif 0xE000 <= o <= 0xF8FF:
            continue
        else:
            out.append(ch)
    return "".join(out)


def is_tempo_text(text: str) -> bool:
    low = text.lower()
    return any(w in low for w in TEMPO_WORDS)


# ---------------------------------------------------------------------------------------------- playing order
def repeat_structure(measures: dict[str, list[ET.Element]]) -> dict:
    """Repeat signs and endings by measure index (0-based), from every part (MuseScore writes the endings in the
    top part only): {forward: set, backward: {index: times}, endings: {index: set of pass numbers}}."""
    forward: set[int] = set()
    backward: dict[int, int] = {}
    endings: dict[int, set[int]] = {}
    for ms in measures.values():
        open_end: set[int] | None = None
        for i, m in enumerate(ms):
            closes = False
            for bl in m.findall("barline"):
                rep = bl.find("repeat")
                if rep is not None:
                    if rep.get("direction") == "forward":
                        forward.add(i)
                    else:
                        backward[i] = max(backward.get(i, 2), int(rep.get("times") or 2))
                e = bl.find("ending")
                if e is not None:
                    nums = {int(x) for x in (e.get("number") or "1").replace(",", " ").split() if x.isdigit()}
                    if e.get("type") == "start":
                        open_end = nums
                    else:                               # stop | discontinue: this measure is the ending's last
                        open_end = open_end or nums
                        closes = True
            if open_end is not None:
                endings.setdefault(i, set()).update(open_end)
            if closes:
                open_end = None
    return {"forward": forward, "backward": backward, "endings": endings}


def play_order(struct: dict, first: int, last: int) -> tuple[list[tuple[int, int]], list[dict]]:
    """The measures first..last (1-based file indices) in the order they are played: [(file index, pass)], and
    the repeats taken. Repeat signs and their endings only; no nesting, no jumps."""
    forward, backward, endings = struct["forward"], struct["backward"], struct["endings"]
    n0, n1 = first - 1, last
    order: list[tuple[int, int]] = []
    repeats: list[dict] = []
    i, start, cur = n0, n0, 1
    taken: Counter = Counter()
    guard = 0
    while i < n1:
        guard += 1
        if guard > 50 * (n1 - n0) + 100:
            raise MusicXMLError("the repeat structure does not terminate")
        if i in forward and start != i:
            start, cur = i, 1
        if i in endings and cur not in endings[i]:
            if cur > max(endings[i]) and not any(cur in endings.get(j, ()) for j in range(i, min(i + 64, n1))):
                pass                                    # more passes than endings: the last ending serves
            else:
                i += 1
                continue
        order.append((i + 1, cur))
        if i in backward and taken[i] < backward[i] - 1:
            taken[i] += 1
            repeats.append({"from_measure": start + 1, "to_measure": i + 1, "times": backward[i]})
            cur += 1
            i = start
            continue
        last_pass = (i in backward) or (i in endings and (i + 1) not in endings and cur >= max(endings[i]) and cur > 1)
        i += 1
        if last_pass:                                   # the repeated section is over
            start, cur = i, 1
    return order, repeats


# ---------------------------------------------------------------------------------------------- one source part
class _Src:
    """Reading state of one source part, kept across measures in playing order."""

    def __init__(self, pid: str, name: str):
        self.pid, self.name = pid, name
        self.divisions = 1
        self.transpose = 0                  # semitones, written -> sounding
        self.first_measure = True
        self.fifths: int | None = None
        self.mode = ""
        self.open_ties: dict[tuple[str, int], dict] = {}
        self.open_slurs: dict[tuple[str, str], dict] = {}
        self.open_wedges: dict[str, dict] = {}
        self.open_dashes: dict[str, dict] = {}
        self.open_wavy: dict[tuple[str, str], dict] = {}
        self.transpositions: list[dict] = []
        self.time = "4/4"


def _transpose_value(t: ET.Element) -> int:
    return int(t.findtext("chromatic") or 0) + 12 * int(t.findtext("octave-change") or 0)


def read_score(path: Path, parts_cfg: list[dict], first: int = 1, last: int | None = None,
               movements: list[dict] | None = None, name: str = "") -> Score:
    """parts_cfg: [{id, name, players, from: [source part ids], octave_shift}], in score order.
    movements: [{id, first}] (file measure where each begins); bars are then located by movement + printed number."""
    root, sha = load_xml(path)
    src_parts = {p.get("id"): p for p in root.findall("part")}
    src_names = {sp.get("id"): (sp.findtext("part-name") or "") for sp in root.find("part-list").findall("score-part")}
    for cfg in parts_cfg:
        for s in cfg["from"]:
            if s not in src_parts:
                raise MusicXMLError(f"part {cfg['id']}: the file has no part {s} (it has {sorted(src_parts)})")
    used = [s for cfg in parts_cfg for s in cfg["from"]]
    unused = [f"{k} {src_names.get(k, '')}" for k in src_parts if k not in used]
    measures = {pid: p.findall("measure") for pid, p in src_parts.items()}
    counts = {len(v) for v in measures.values()}
    if len(counts) != 1:
        raise MusicXMLError(f"the parts have different measure counts: {sorted(counts)}")
    total = counts.pop()
    last = last or total
    movements = sorted(movements or [], key=lambda m: m["first"])

    def movement_of(file_index: int) -> str:
        cur = ""
        for m in movements:
            if m["first"] <= file_index:
                cur = m["id"]
        return cur

    order, repeats = play_order(repeat_structure(measures), first, last)
    played = Counter(i for i, _ in order)

    # ---- pass 1: every source part, measure by measure in playing order
    notes_by_src: dict[str, list[dict]] = defaultdict(list)
    marks_by_src: dict[str, list[dict]] = defaultdict(list)
    spans_by_src: dict[str, list[dict]] = defaultdict(list)
    keys_by_src: dict[str, list[Key]] = defaultdict(list)
    fermata_hits: list[tuple] = []
    lengths: dict[int, dict[str, Fraction]] = defaultdict(dict)      # play index -> src -> measure length (qn)
    nominal: dict[int, tuple[str, Fraction]] = {}
    tempo_marks: list[dict] = []
    system_texts: list[dict] = []
    jumps: list[dict] = []
    diag: Counter = Counter()
    odd: list[str] = []
    top = next(iter(src_parts))          # tempo marks, system texts and jump signs live in the file's top part
    reading = used if top in used else [top, *used]
    states = {pid: _Src(pid, src_names.get(pid, "")) for pid in reading}
    # the state a part has on entering the range (divisions, key, time, transposition) comes from what precedes it
    if first > 1:
        for pid in reading:
            st = states[pid]
            for i in range(0, first - 1):
                _scan_attributes(measures[pid][i], st, i == 0)
            if st.transpose:
                st.transpositions.append({"at": Fraction(0), "semitones": st.transpose, "file_measure": first,
                                          "why": "in force where the range begins"})
            if st.fifths is not None:
                tonic = (MINOR_TONIC if st.mode == "minor" else MAJOR_TONIC).get(st.fifths, "?")
                keys_by_src[pid].append(Key(Fraction(0), st.fifths, tonic, st.mode if st.mode in ("major", "minor") else ""))
    starts: list[Fraction] = []
    t = Fraction(0)
    for k, (fi, rep) in enumerate(order):
        starts.append(t)
        seen_len = {}
        for pid in reading:
            st = states[pid]
            seen_len[pid] = _read_measure(
                measures[pid][fi - 1], st, fi, rep if played[fi] > 1 else None, t, pid == top,
                notes_by_src[pid], marks_by_src[pid], spans_by_src[pid], keys_by_src[pid], fermata_hits,
                tempo_marks, system_texts, jumps, diag, odd, first_in_file=(fi == 1))
            if pid == top or k not in nominal:
                num, den = (int(x) for x in st.time.split("/"))
                nominal[k] = (st.time, Fraction(4 * num, den))
        if top not in used:
            seen_len.pop(top, None)
        lengths[k] = seen_len
        ls = set(seen_len.values())
        if len(ls) != 1:
            c = Counter(seen_len.values()).most_common()
            odd.append(f"measure {fi}: parts disagree on its length: "
                       + ", ".join(f"{float(v):g} qn x{n}" for v, n in c))
        t += Counter(seen_len.values()).most_common(1)[0][0]
    end = t

    # ---- bars
    bars = []
    pickup = bool(order) and lengths[0] and Counter(lengths[0].values()).most_common(1)[0][0] < nominal[0][1]
    number = 0 if pickup else 1
    irregular = []
    for k, (fi, rep) in enumerate(order):
        length = Counter(lengths[k].values()).most_common(1)[0][0]
        time, nom = nominal[k]
        printed = measures[top][fi - 1].get("number") or str(fi)
        try:
            source_bar = int(printed)
        except ValueError:
            source_bar = fi
        mv = movement_of(fi)
        bars.append(Bar(number=number, start=starts[k], length=length, time=time, cadenza=length > nom,
                        source_bar=source_bar, rep=rep if played[fi] > 1 else None, pickup=(k == 0 and pickup),
                        movement=mv))
        if length != nom:
            irregular.append({"file_measure": fi, "movement": mv, "printed_bar": source_bar, "pass": rep,
                              "time": time, "length_qn": str(length), "nominal_qn": str(nom)})
        number += 1
    bar_starts = [b.start for b in bars]

    def bar_at(q) -> Bar:
        import bisect
        return bars[max(0, bisect.bisect_right(bar_starts, q) - 1)]

    # ---- parts
    parts: list[Part] = []
    part_of_src = {}
    for cfg in parts_cfg:
        for s in cfg["from"]:
            part_of_src[s] = cfg["id"]
    for cfg in parts_cfg:
        shift = int(cfg.get("octave_shift", 0))
        two = len(cfg["from"]) > 1
        voices: dict[str, Voice] = {}
        out_notes: list[Note] = []
        out_marks: list[Mark] = []
        out_spans: list[Spanner] = []
        changes: list[dict] = []
        for si, s in enumerate(cfg["from"]):
            def vid(v: str, s=s) -> str:
                return f"{s}.{v}"
            for n in notes_by_src[s]:
                v = vid(n["voice"])
                if v not in voices:
                    ctx = str(si + 1) if two else ("" if n["voice"] == "1" else n["voice"])
                    voices[v] = Voice(v, ctx, n["onset"])
                b = bar_at(n["onset"])
                out_notes.append(Note(
                    id=f"{cfg['id']}:{n['id']}", voice=v, onset=n["onset"], duration=n["duration"],
                    written=n["written"], sounding=n["sounding"] + shift, grace=n["grace"], bar=b.number,
                    source_bar=b.source_bar, rep=b.rep, notated=n["notated"],
                    tie_to=f"{cfg['id']}:{n['tie_to']}" if n.get("tie_to") else None,
                    tie_from=f"{cfg['id']}:{n['tie_from']}" if n.get("tie_from") else None,
                    articulations=n["articulations"], tremolo=n["tremolo"], dynamic=None, texts=[],
                    chord=[f"{cfg['id']}:{x}" for x in n["chord"]], tie_dangling=bool(n.get("tie_dangling"))))
            for sp in spans_by_src[s]:
                out_spans.append(Spanner(kind=sp["kind"], voice=vid(sp.get("voice", "1")), start=sp["start"],
                                         end=sp["end"], from_notes=[f"{cfg['id']}:{x}" for x in sp.get("from", [])],
                                         to_notes=[f"{cfg['id']}:{x}" for x in sp.get("to", [])],
                                         direction=sp.get("direction", ""), text=sp.get("text", "")))
            for m in marks_by_src[s]:
                out_marks.append(Mark(at=m["at"], kind=m["kind"], value=m["value"], voice=vid(m.get("voice", "1")),
                                      on=m.get("on", "note"), notes=[f"{cfg['id']}:{x}" for x in m.get("notes", [])],
                                      kinds=m.get("kinds", []), dynamics=m.get("dynamics", [])))
            mine: dict = {}
            for c in states[s].transpositions:              # at one moment the last statement holds
                mine[c["at"]] = {**c, "source_part": s}
            changes += [mine[k_] for k_ in sorted(mine)]
        out_notes.sort(key=lambda n: (n.onset, n.grace, n.voice, n.sounding, n.id))
        by = {n.id: n for n in out_notes}
        for m in out_marks:                                   # the dynamic sign and texts on the notes themselves
            for i in m.notes:
                if m.kind == "dynamic":
                    by[i].dynamic = m.value
                elif m.kind == "text" and m.value not in by[i].texts:
                    by[i].texts.append(m.value)
        out_marks.sort(key=lambda m: (m.at, m.voice, m.kind, m.value))
        out_spans.sort(key=lambda s: (s.start, s.voice, s.kind))
        trans = [c["semitones"] for c in changes]
        changing = len(set(trans)) > 1
        parts.append(Part(
            id=cfg["id"], staff=",".join(cfg["from"]), name=cfg.get("name", cfg["id"]), players=cfg.get("players"),
            transposition=trans[0] if trans else 0, octave_shift=shift,
            source_names=[src_names.get(s, s) for s in cfg["from"]],
            keys=_named_keys(list({k_.at: k_ for k_ in keys_by_src[cfg["from"][0]]}.values()), movements, order,
                             starts),
            voices=sorted(voices.values(), key=lambda v: v.id), notes=out_notes, marks=out_marks, spanners=out_spans,
            transposition_changes=[{"at": str(c["at"]), "semitones": c["semitones"], "source_part": c["source_part"],
                                    "file_measure": c["file_measure"], "why": c["why"]}
                                   for c in changes] if changing else []))

    # ---- fermatas: signs that overlap in time are ONE hold. It ends where the first of them ends: in III bar 8
    # the basses hold a half note and then play the upbeat while the winds' dotted half sounds on.
    hits = sorted(((at, at + length, part_of_src[s], f"{s}.{voice}", on_kind, length)
                   for at, s, voice, on_kind, length in fermata_hits if s in part_of_src), key=lambda h: h[:4])
    clusters: list[list] = []
    for h in hits:
        if clusters and h[0] < min(x[1] for x in clusters[-1]):
            clusters[-1].append(h)
        else:
            clusters.append([h])
    fermatas = []
    for cl in clusters:
        first_at, e = min(h[0] for h in cl), min(h[1] for h in cl)
        b = bar_at(first_at)
        fermatas.append(Fermata(start=first_at, end=e, bar=b.number, source_bar=b.source_bar, rep=b.rep,
                                parts=sorted({h[2] for h in cl}),
                                signs=[{"at": h[0], "part": h[2], "voice": h[3], "on": h[4], "length": h[5]}
                                       for h in cl]))
    tempo_texts = []
    for x in system_texts:
        if x["tempo"]:
            b = bar_at(x["at"])
            tempo_texts.append({"at": x["at"], "bar": b.number, "source_bar": b.source_bar, "rep": b.rep,
                                "text": x["text"], "scope": "global", "movement": b.movement,
                                **({"until": x["until"]} if x.get("until") is not None else {})})
    sound = []
    for p in parts:
        sound += [(n.onset, n.onset + n.duration) for n in p.notes if not n.grace]
    silences, tcur = [], Fraction(0)
    for a, b_ in sorted(sound):
        if a > tcur:
            silences.append({"start": tcur, "end": a, "bar": bar_at(tcur).number, "source_bar": bar_at(tcur).source_bar})
        tcur = max(tcur, b_)
    rep_out = []
    for r in repeats:
        ks = [k for k, (fi, rep) in enumerate(order) if r["from_measure"] <= fi <= r["to_measure"] and rep == 1]
        if ks:
            length = sum((bars[k].length for k in ks), Fraction(0))
            rep_out.append({"kind": "volta", "start": bars[ks[0]].start, "length": length, "bars": len(ks),
                            "times": r["times"], "unfolded": True, "from_measure": r["from_measure"],
                            "to_measure": r["to_measure"]})
    software = root.findtext("identification/encoding/software") or ""

    def printed(fi: int) -> str:
        return f"{movement_of(fi)} bar {measures[top][fi - 1].get('number') or fi}".strip()

    return Score(
        length=end, unfolded=True, bars=bars, parts=parts,
        tempo_marks=sorted(tempo_marks, key=lambda t_: t_["at"]),
        tempo_texts=sorted(tempo_texts, key=lambda t_: t_["at"]), rehearsal_marks=[], fermatas=fermatas,
        repeats=rep_out, unnotated=[], silences=silences,
        movements=[{"id": m["id"], "title": m.get("title", ""), "key": m.get("key", ""),
                    "start": next((bars[k].start for k, (fi, _) in enumerate(order) if fi >= m["first"]), end)}
                   for m in movements if first <= m["first"] <= last],
        source={"importer": "musicxml", "file": name or Path(path).name, "sha256": sha, "software": software,
                "measures": [first, last], "repeats": "unfold"},
        diagnostics={
            "file_measures": total, "measures_read": last - first + 1, "measures_played": len(order),
            "irregular_measures": irregular,
            "jumps_not_taken": [{**j, "where": printed(j["file_measure"])} for j in jumps],
            "system_texts_not_tempo": [{"at": str(x["at"]), "text": x["text"], "file_measure": x["file_measure"],
                                        "where": printed(x["file_measure"])}
                                       for x in system_texts if not x["tempo"]],
            "source_parts_not_used": unused, "not_understood": dict(sorted(diag.items())), "notes": odd[:60],
        })


def _named_keys(keys: list[Key], movements: list[dict], order: list, starts: list) -> list[Key]:
    """MuseScore seldom writes a key's mode. A movement's declared key ("C minor") names the signature it opens
    with when the two agree; any other signature without a mode keeps its major name and an empty mode."""
    opens = {}
    for m in movements:
        k = next((kk for kk, (fi, _) in enumerate(order) if fi >= m["first"]), None)
        if k is not None and m.get("key"):
            opens[starts[k]] = m["key"]
    for key in keys:
        want = opens.get(key.at)
        if want and not key.mode:
            tonic, _, mode = want.replace("-flat", "b").replace("-sharp", "#").partition(" ")
            table = MINOR_TONIC if mode == "minor" else MAJOR_TONIC
            if table.get(key.fifths) == tonic:        # (a transposing staff's written signature will not agree)
                key.tonic, key.mode = tonic, mode
    return keys


def _scan_attributes(m: ET.Element, st: _Src, first_in_file: bool) -> None:
    """What a skipped measure changes in a part's state (divisions, key, time, transposition)."""
    pending = None
    for el in m:
        if el.tag == "attributes":
            pending = _attributes(el, st, first_in_file, None, None, None, None, None)
        elif el.tag == "sound" and el.find("instrument-change") is not None:
            if pending is None:
                st.transpose = 0
            pending = None
        elif el.tag == "direction":
            s = el.find("sound")
            if s is not None and s.find("instrument-change") is not None:
                if pending is None:
                    st.transpose = 0
                pending = None


def _attributes(el: ET.Element, st: _Src, first_in_file: bool, q, fi, keys, marks, voice) -> bool | None:
    """Apply an <attributes> block. Returns True when it was a transposition of its own (an instrument change's
    companion), else None."""
    restated = el.find("divisions") is not None
    if el.find("divisions") is not None:
        st.divisions = int(el.findtext("divisions"))
    k = el.find("key")
    if k is not None and k.find("fifths") is not None:
        fifths = int(k.findtext("fifths"))
        mode = (k.findtext("mode") or "").strip()
        if keys is not None and (st.fifths != fifths or not keys):
            tonic = (MINOR_TONIC if mode == "minor" else MAJOR_TONIC).get(fifths, "?")
            keys.append(Key(q, fifths, tonic, mode if mode in ("major", "minor") else ""))
        st.fifths, st.mode = fifths, mode
    tm = el.find("time")
    if tm is not None:
        st.time = f"{tm.findtext('beats')}/{tm.findtext('beat-type')}"
    c = el.find("clef")
    if c is not None and marks is not None:
        marks.append({"at": q, "kind": "clef", "value": f"{c.findtext('sign')}{c.findtext('line') or ''}",
                      "voice": voice or "1", "on": "skip"})
    tr = el.find("transpose")
    if tr is not None:
        if restated and not first_in_file:
            return None                       # MuseScore's section-start restatement of the part's first value
        new = _transpose_value(tr)
        if new != st.transpose or first_in_file:
            st.transpose = new
            if q is not None:
                st.transpositions.append({"at": q, "semitones": new, "file_measure": fi,
                                          "why": "the part's transposition" if first_in_file else "<transpose>"})
        return True if not restated else None
    return None


def _read_measure(m: ET.Element, st: _Src, fi: int, rep: int | None, t0: Fraction, is_top: bool,
                  notes: list, marks: list, spans: list, keys: list, fermata_hits: list, tempo_marks: list,
                  system_texts: list, jumps: list, diag: Counter, odd: list, first_in_file: bool) -> Fraction:
    """One measure of one source part, starting at t0 (qn). Returns its length in qn."""
    suffix = f"/p{rep}" if rep else ""
    cursor = Fraction(0)            # in divisions
    reach = Fraction(0)
    prev_onset = Fraction(0)
    idx = 0
    pending_grace: list[dict] = []
    own_transpose = None            # an <attributes> with only <transpose> seen in this measure
    here: list[dict] = []           # this measure's notes, for chords and for attaching directions
    waiting: list[dict] = []        # directions waiting for the notes at their position

    def qn(divs) -> Fraction:
        return Fraction(divs) / st.divisions

    for el in m:
        tag = el.tag
        if tag == "attributes":
            r = _attributes(el, st, first_in_file, t0 + qn(cursor), fi, keys, marks, "1")
            if r:
                own_transpose = True
        elif tag == "backup":
            cursor -= int(el.findtext("duration"))
        elif tag == "forward":
            cursor += int(el.findtext("duration"))
            reach = max(reach, cursor)
        elif tag in ("sound", "direction"):
            s = el if tag == "sound" else el.find("sound")
            if s is not None and s.find("instrument-change") is not None:
                if not own_transpose and st.transpose != 0:
                    st.transpose = 0          # an instrument in C: MuseScore writes no <transpose> for it
                    st.transpositions.append({"at": t0 + qn(cursor), "semitones": 0, "file_measure": fi,
                                              "why": "instrument change with no <transpose>: an instrument in C"})
                elif st.transpositions and st.transpositions[-1]["file_measure"] == fi:
                    st.transpositions[-1]["why"] = "instrument change"
                own_transpose = None
            if tag == "sound":
                if s.get("tempo") and is_top:
                    tempo_marks.append({"at": t0 + qn(cursor), "unit": Fraction(1),
                                        "per_minute": float(s.get("tempo")), "text": "", "from": "sound"})
            else:
                _direction(el, st, fi, t0, cursor, is_top, marks, spans, tempo_marks, system_texts, jumps, diag,
                           waiting)
        elif tag == "barline":
            pass
        elif tag == "note":
            voice = el.findtext("voice") or "1"
            is_chord = el.find("chord") is not None
            is_rest = el.find("rest") is not None
            grace = el.find("grace")
            dur = int(el.findtext("duration") or 0)
            onset = prev_onset if is_chord else cursor
            typ = el.findtext("type")
            dots = len(el.findall("dot"))
            tmod = el.find("time-modification")
            ratio = (Fraction(int(tmod.findtext("normal-notes")), int(tmod.findtext("actual-notes")))
                     if tmod is not None else Fraction(1))
            notations = el.findall("notations")
            has_fermata = any(n.find("fermata") is not None for n in notations)
            if is_rest:
                if has_fermata:
                    fermata_hits.append((t0 + qn(onset), st.pid, voice, "rest", qn(dur)))
                    marks.append({"at": t0 + qn(onset), "kind": "articulation", "value": "fermata", "voice": voice,
                                  "on": "rest"})
                cursor = onset + dur
                reach = max(reach, cursor)
                prev_onset = onset
                continue
            p = el.find("pitch")
            if p is None:
                diag["unpitched or unknown note"] += 1
                if grace is None and not is_chord:
                    cursor = onset + dur
                    reach = max(reach, cursor)
                continue
            written = Pitch.spelled(p.findtext("step"), int(round(float(p.findtext("alter") or 0))),
                                    int(p.findtext("octave")))
            idx += 1
            nid = f"{st.pid}:{fi}:{idx}{suffix}"
            notated = TYPE_NAME.get(typ, typ or "?") + "." * dots
            if ratio != 1:
                notated += f"*{ratio.numerator}/{ratio.denominator}"
            arts, tremolo = [], None
            n = {"id": nid, "voice": voice, "onset": t0 + qn(onset), "duration": qn(dur), "grace": Fraction(0),
                 "written": written, "sounding": written.midi + st.transpose, "notated": notated,
                 "articulations": arts, "tremolo": None, "chord": [], "pos": onset}
            if grace is not None:
                gq = TYPE_QN.get(typ, Fraction(1, 4)) * (Fraction(3, 2) if dots == 1 else 1)
                n["duration"] = gq
                n["slash"] = grace.get("slash") == "yes"
                if is_chord and pending_grace:
                    n["group"] = pending_grace[-1]["group"]
                else:
                    n["group"] = len({g["group"] for g in pending_grace})
                pending_grace.append(n)
            for nt in notations:
                for c in nt:
                    if c.tag == "tied":
                        key = (voice, written.midi)
                        if c.get("type") == "stop":
                            a = st.open_ties.pop(key, None)
                            if a is None:       # the tie may come from another voice of this part
                                other = [kk for kk in st.open_ties if kk[1] == written.midi]
                                a = st.open_ties.pop(other[0]) if other else None
                            if a is not None:
                                a["tie_to"], n["tie_from"] = nid, a["id"]
                                a.pop("tie_dangling", None)
                            else:
                                diag["tie stop without a start"] += 1
                        elif c.get("type") == "start":
                            n["tie_dangling"] = True        # until its stop is found
                            n["_open_tie"] = key
                    elif c.tag == "slur":
                        key = (voice, c.get("number") or "1")
                        if c.get("type") == "start":
                            st.open_slurs[key] = {"start": n, "voice": voice}
                        elif c.get("type") == "stop":
                            a = st.open_slurs.pop(key, None)
                            if a is None:
                                other = [kk for kk in st.open_slurs if kk[1] == key[1]]
                                a = st.open_slurs.pop(other[0]) if other else None
                            if a is None:
                                diag["slur stop without a start"] += 1
                            else:
                                spans.append({"kind": "slur", "voice": a["voice"], "start": a["start"]["onset"],
                                              "end": n["onset"], "_from": a["start"], "_to": n})
                    elif c.tag == "articulations":
                        for a in c:
                            name = ARTICULATIONS.get(a.tag)
                            if name is None:
                                diag[f"articulation <{a.tag}>"] += 1
                            elif name not in arts:
                                arts.append(name)
                    elif c.tag == "ornaments":
                        for a in c:
                            if a.tag == "tremolo":
                                if (a.get("type") or "single") == "single":
                                    strokes = int(a.text or 1)
                                    value = Fraction(4 * 2 ** (FLAGS.get(typ, 0) + strokes)) / ratio
                                    tremolo = int(value) if value.denominator == 1 else None
                                    if tremolo is None:
                                        diag["tremolo with an odd stroke value"] += 1
                                else:
                                    diag[f"tremolo type {a.get('type')}"] += 1
                            elif a.tag == "trill-mark":
                                if "trill" not in arts:
                                    arts.append("trill")
                            elif a.tag == "wavy-line":
                                key = (voice, a.get("number") or "1")
                                if a.get("type") == "start":
                                    st.open_wavy[key] = {"start": n["onset"], "voice": voice, "from": n}
                                elif a.get("type") == "stop":
                                    w = st.open_wavy.pop(key, None)
                                    if w is not None:
                                        spans.append({"kind": "trill", "voice": w["voice"], "start": w["start"],
                                                      "end": n["onset"] + n["duration"], "_from": w["from"], "_to": n})
                            elif a.tag in ("turn", "mordent", "inverted-mordent", "inverted-turn"):
                                diag[f"ornament <{a.tag}> (not played)"] += 1
                            else:
                                diag[f"ornament <{a.tag}>"] += 1
                    elif c.tag == "fermata":
                        if "fermata" not in arts:
                            arts.append("fermata")
                        if grace is None:
                            fermata_hits.append((n["onset"], st.pid, voice, "note", n["duration"]))
                    elif c.tag in ("tuplet", "technical", "dynamics"):
                        pass
                    else:
                        diag[f"notation <{c.tag}>"] += 1
            n["tremolo"] = tremolo
            if grace is None:
                # grace notes before this note belong to its beat
                groups = sorted({g["group"] for g in pending_grace})
                if pending_grace and not is_chord:
                    # offsets: the last group ends on the beat
                    off = Fraction(0)
                    for gidx in reversed(groups):
                        members = [g for g in pending_grace if g["group"] == gidx]
                        off -= members[0]["duration"]
                        for g in members:
                            g["onset"] = n["onset"]
                            g["grace"] = off
                    pending_grace = []
                if "_open_tie" in n:
                    st.open_ties[n.pop("_open_tie")] = n
                if not is_chord:
                    cursor = onset + dur
                    reach = max(reach, cursor)
                    prev_onset = onset
            else:
                if "_open_tie" in n:
                    st.open_ties[n.pop("_open_tie")] = n
            here.append(n)
            notes.append(n)
        elif tag in ("print", "harmony", "figured-bass", "bookmark", "link", "grouping", "listening"):
            pass
        else:
            diag[f"measure element <{tag}>"] += 1
    if pending_grace:                       # grace notes at the end of a measure: they belong to the next downbeat
        off = Fraction(0)
        for gidx in reversed(sorted({g["group"] for g in pending_grace})):
            members = [g for g in pending_grace if g["group"] == gidx]
            off -= members[0]["duration"]
            for g in members:
                g["onset"] = t0 + qn(reach)
                g["grace"] = off
        diag["grace notes at the end of a measure"] += len(pending_grace)
    # chords: the other notes struck with a note in its voice
    by_pos = defaultdict(list)
    for n in here:
        by_pos[(n["voice"], n["onset"], n["grace"])].append(n)
    for group in by_pos.values():
        for n in group:
            n["chord"] = [x["id"] for x in group if x is not n]
    # directions belong to the notes at their position
    for d in waiting:
        hit = [n for n in here if n["onset"] == d["at"] and not n["grace"]]
        d["notes"] = [n["id"] for n in hit]
        d["on"] = "note" if hit else "rest"
        if hit:
            d["voice"] = hit[0]["voice"]
    # slur and trill ends: note ids, the whole chord at each end (chords are known now)
    for sp in spans:
        if "_from" in sp:
            a, b = sp.pop("_from"), sp.pop("_to")
            sp["from"], sp["to"] = [a["id"], *a["chord"]], [b["id"], *b["chord"]]
            if a.get("grace"):
                sp["start"] = a["onset"]
    return qn(reach)


def _direction(el: ET.Element, st: _Src, fi: int, t0: Fraction, cursor, is_top: bool, marks: list, spans: list,
               tempo_marks: list, system_texts: list, jumps: list, diag: Counter, waiting: list) -> None:
    off = int(el.findtext("offset") or 0)
    at = t0 + Fraction(cursor + off) / st.divisions
    if at < t0:
        at = t0
    words: list[str] = []
    metro = None
    dash_start, dash_stop = [], []
    system = el.get("system") is not None
    for dt in el.findall("direction-type"):
        for c in dt:
            if c.tag == "words":
                words.append(smufl_text(c.text or ""))
            elif c.tag == "dynamics":
                kids = list(c)
                other = "".join((k.text or "") for k in kids if k.tag == "other-dynamics").strip()
                real = [k.tag for k in kids if k.tag != "other-dynamics"]
                for r in real:
                    if other:
                        text = f"{other} {r}"
                        kinds, dyn = classify_text(text)
                        d = {"at": at, "kind": "text", "value": text, "kinds": kinds, "dynamics": dyn, "voice": "1"}
                    else:
                        d = {"at": at, "kind": "dynamic", "value": r, "voice": "1"}
                    marks.append(d)
                    waiting.append(d)
                if other and not real:
                    words.append(other)
            elif c.tag == "wedge":
                num = c.get("number") or "1"
                typ = c.get("type")
                if typ in ("crescendo", "diminuendo"):
                    st.open_wedges[num] = {"start": at, "direction": "cresc" if typ == "crescendo" else "dim"}
                elif typ == "stop":
                    w = st.open_wedges.pop(num, None)
                    if w is None:
                        diag["wedge stop without a start"] += 1
                    elif at > w["start"]:
                        spans.append({"kind": "hairpin", "voice": "1", "start": w["start"], "end": at,
                                      "direction": w["direction"]})
                    else:
                        diag["wedge of no length"] += 1
            elif c.tag == "dashes":
                (dash_start if c.get("type") == "start" else dash_stop).append(c.get("number") or "1")
            elif c.tag == "metronome":
                unit = TYPE_QN.get(c.findtext("beat-unit") or "quarter", Fraction(1))
                if c.find("beat-unit-dot") is not None:
                    unit = unit * Fraction(3, 2)
                try:
                    metro = (unit, float(c.findtext("per-minute")))
                except (TypeError, ValueError):
                    diag["metronome mark without a number"] += 1
            elif c.tag in ("symbol", "segno", "coda"):
                if is_top:
                    jumps.append({"file_measure": fi, "sign": (c.text or c.tag).strip()})
            elif c.tag in ("bracket", "pedal", "octave-shift", "rehearsal", "other-direction"):
                diag[f"direction <{c.tag}>"] += 1
            else:
                diag[f"direction <{c.tag}>"] += 1
    for num in dash_stop:
        d = st.open_dashes.pop(num, None)
        if d is None:
            diag["dashes stop without a start"] += 1
        elif d.get("span") is not None:
            d["span"]["end"] = at
            if at > d["span"]["start"]:
                spans.append(d["span"])
                # the span is the ramp now; the word itself must not start a second, open one
                d["mark"]["kinds"] = [k for k in d["mark"]["kinds"] if k not in ("cresc", "dim")] + ["spanned"]
        elif d.get("system") is not None:
            d["system"]["until"] = at
    text = " ".join(" ".join(w.split()) for w in words if w.strip()).strip()
    text = text.replace("( ", "(").replace(" )", ")")
    sound = el.find("sound")
    if metro is not None and is_top:
        tempo_marks.append({"at": at, "unit": metro[0], "per_minute": metro[1], "text": text, "from": "metronome"})
    elif sound is not None and sound.get("tempo") and is_top:
        tempo_marks.append({"at": at, "unit": Fraction(1), "per_minute": float(sound.get("tempo")), "text": text,
                            "from": "sound"})
    if sound is not None and is_top:
        for k in ("dalsegno", "dacapo", "tocoda", "fine", "coda", "segno"):
            if sound.get(k):
                jumps.append({"file_measure": fi, "sound": f"{k}={sound.get(k)}", "text": text})
    if not text:
        for num in dash_start:
            st.open_dashes[num] = {}
        return
    low = text.lower()
    if text in DYNAMIC_WORDS:                       # a dynamic written as text (a glyph inside words)
        d = {"at": at, "kind": "dynamic", "value": text, "voice": "1"}
        marks.append(d)
        waiting.append(d)
        return
    jump = any(w in low for w in JUMP_WORDS)
    tempo = is_tempo_text(text) or metro is not None or (sound is not None and sound.get("tempo") is not None)
    if is_top and (system or tempo or jump):
        entry = {"at": at, "text": text, "tempo": tempo and not jump, "file_measure": fi}
        system_texts.append(entry)
        for num in dash_start:
            st.open_dashes[num] = {"system": entry}
        return
    kinds, dyn = classify_text(text)
    if low.startswith("to ") and " in " in low:
        kinds = ["instrument"]
    d = {"at": at, "kind": "text", "value": text, "kinds": kinds, "dynamics": dyn, "voice": "1"}
    marks.append(d)
    waiting.append(d)
    for num in dash_start:
        if "cresc" in kinds or "dim" in kinds:      # the word's dashes: a ramp with an end, once the dashes stop
            st.open_dashes[num] = {"mark": d, "span": {"kind": "text_hairpin", "voice": "1", "start": at, "end": None,
                                                       "direction": "cresc" if "cresc" in kinds else "dim",
                                                       "text": text}}
        else:
            st.open_dashes[num] = {}


# ---------------------------------------------------------------------------------------------- a piece's unit
def import_unit(piece: str, unit_id: str, say=print) -> dict:
    from core.paths import PIECES
    piece_dir = PIECES / piece
    cfg = json.loads((piece_dir / "import.json").read_text(encoding="utf-8"))
    unit = cfg["units"][unit_id]
    if unit.get("importer", cfg.get("importer")) != "musicxml":
        raise MusicXMLError(f"{piece}/{unit_id} is not a MusicXML unit")
    first, last = unit["measures"]
    say(f"import {piece}/{unit_id}: {unit['source']} measures {first}-{last}")
    score = read_score(piece_dir / unit["source"], unit["parts"], first, last, unit.get("movements"),
                       name=unit["source"])
    score.source.update({"piece": piece, "unit": unit_id})
    out_dir = piece_dir / "units" / unit_id
    out_dir.mkdir(parents=True, exist_ok=True)
    score.save(out_dir / "score.json")
    report = import_report(score)
    (out_dir / "import_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n",
                                                encoding="utf-8", newline="\n")
    say(f"  {score.note_count()} notes in {len(score.parts)} parts, {len(score.bars)} bars played "
        f"({report['measures']['read']} read), {score.length} qn; {len(report['measures']['irregular'])} measures "
        f"are not as long as their time signature; not understood: {report['not_understood'] or 'nothing'}")
    return report


def import_report(score: Score) -> dict:
    d = score.diagnostics
    parts = []
    for p in score.parts:
        if not p.notes:
            parts.append({"id": p.id, "source_parts": p.source_names, "notes": 0})
            continue
        chains = p.chains()
        parts.append({
            "id": p.id, "source_parts": p.source_names, "players": p.players, "notes": len(p.notes),
            "sounding_notes": len(chains),
            "written_range": [min(p.notes, key=lambda n: n.written.midi).written.name,
                              max(p.notes, key=lambda n: n.written.midi).written.name],
            "sounding_range": [min(n.sounding for n in p.notes), max(n.sounding for n in p.notes)],
            "transposition": p.transposition, "octave_shift": p.octave_shift,
            "transposition_changes": p.transposition_changes,
            "ties": sum(1 for n in p.notes if n.tie_to), "dangling_ties": sum(1 for n in p.notes if n.tie_dangling),
            "slurs": sum(1 for s in p.spanners if s.kind == "slur"),
            "hairpins": sum(1 for s in p.spanners if s.kind == "hairpin"),
            "text_ramps": sum(1 for s in p.spanners if s.kind == "text_hairpin"),
            "grace_notes": sum(1 for n in p.notes if n.grace), "tremolo_notes": sum(1 for n in p.notes if n.tremolo),
            "articulations": dict(Counter(a for n in p.notes for a in n.articulations)),
            "dynamics": dict(Counter(m.value for m in p.marks if m.kind == "dynamic")),
            "texts": dict(Counter(m.value for m in p.marks if m.kind == "text")),
        })
    return {
        "source": score.source,
        "measures": {"in_file": d["file_measures"], "read": d["measures_read"], "played": d["measures_played"],
                     "irregular": d["irregular_measures"]},
        "length_qn": str(score.length),
        "movements": [{**m, "start": str(m["start"])} for m in score.movements],
        "repeats": [{**r, "start": str(r["start"]), "length": str(r["length"])} for r in score.repeats],
        "jumps_not_taken": d["jumps_not_taken"],
        "tempo_marks": [{**t, "at": str(t["at"]), "unit": str(t["unit"]), "where": score.where(t["at"])}
                        for t in score.tempo_marks],
        "tempo_texts": [{**t, "at": str(t["at"]), "where": score.where(t["at"]),
                         **({"until": str(t["until"])} if "until" in t else {})} for t in score.tempo_texts],
        "system_texts_not_tempo": d["system_texts_not_tempo"],
        "fermatas": [{"where": score.where(f.start), "start": str(f.start), "end": str(f.end),
                      "parts": len(f.parts), "on_notes": sum(1 for s in f.signs if s["on"] == "note"),
                      "on_rests": sum(1 for s in f.signs if s["on"] != "note")} for f in score.fermatas],
        "parts": parts, "source_parts_not_used": d["source_parts_not_used"],
        "not_understood": d["not_understood"], "notes": d["notes"],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("piece")
    ap.add_argument("--unit", action="append")
    a = ap.parse_args(argv)
    from core.paths import PIECES
    cfg = json.loads((PIECES / a.piece / "import.json").read_text(encoding="utf-8"))
    units = a.unit or [u for u, c in cfg["units"].items() if c.get("importer", cfg.get("importer")) == "musicxml"]
    try:
        for u in units:
            import_unit(a.piece, u)
    except MusicXMLError as e:
        print(f"MusicXMLError: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
