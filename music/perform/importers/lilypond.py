"""LilyPond importer: an engraved LilyPond score -> perform.score.Score.

LilyPond itself is the parser. We compile the source (upgraded by convert-ly, never edited) with a Scheme listener
(ly/vo-listener.ly) that logs every event with exact moments, written and sounding pitch, and LilyPond's OWN
resolution of ties, slurs and hairpins; this module reads that log. Proven in spike S2 (a prototype on Beethoven 5/I and II).

    python music/perform/importers/lilypond.py beethoven-5              # every unit of the piece
    python music/perform/importers/lilypond.py beethoven-5 --unit mvt2 --lilypond PATH/TO/lilypond.exe

reads   music/pieces/<piece>/import.json    (source files, staff -> part map, repeats)
writes  music/pieces/<piece>/units/<unit>/score.json          the score (committed: nothing else needs LilyPond)
        music/pieces/<piece>/units/<unit>/import_report.json  note match against LilyPond's MIDI of the same
                                                              compile and against the edition's published MIDI
        music/out/<piece>/import/<unit>/                      converted sources, drivers, event logs (git-ignored)

LilyPond is an external tool (GPL, about 110 MB unpacked) and is needed ONLY here. It is looked for in: --lilypond,
the environment variable VO_LILYPOND, music/vendor/lilypond-*/bin/, then the PATH. Pinned version: 2.24.4.

The drivers are the source's own main file with exact substitutions (each must match once):
  1. after \\include "struktur.ly": include our helpers, log each part's \\repeat volta, define strukturUnfolded
  2. Voice "text" plays strukturUnfolded (Mutopia keeps marks, tempo text and the cadenza switch in a voice with no
     repeat of its own; see ly/vo-unfold.ly)
  3. \\unfoldRepeats in front of the score's StaffGroup
  4. a "meta unfolded" record
The folded driver (no unfold) is the score exactly as the edition wrote it; it exists to be compared with the
edition's own MIDI.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

MUSIC = Path(__file__).resolve().parents[2]
if str(MUSIC) not in sys.path:
    sys.path.insert(0, str(MUSIC))

from perform.score import (STEPS, Bar, Fermata, Key, Mark, Note, Part, Pitch, Score, Spanner, Voice)  # noqa: E402

LYDIR = Path(__file__).resolve().parent / "ly"
PINNED_VERSION = "2.24.4"
PINNED_URL = "https://gitlab.com/lilypond/lilypond/-/releases/v2.24.4/downloads/lilypond-2.24.4-mingw-x86_64.zip"
PINNED_SHA256 = "e238f5a33ebde7466fe03d0fbcaa155a44536ca582951972482e0b00ceb0fbf1"
Q = 4                      # LilyPond counts in whole notes; the score counts in quarter notes

DYNAMIC_WORDS = {"ppp", "pp", "p", "mp", "mf", "f", "ff", "fff", "sf", "sfz", "fz", "rfz", "sfp", "fp"}
TEXT_CLASSES = [
    ("tempo", re.compile(r"^(allegro|adagio|andante|presto|largo|lento|moderato|vivace|a tempo|tempo i|"
                         r"più moto|piu moto|più mosso|piu mosso|meno mosso|"
                         r"rit\.?|ritard\.?|rall\.?|accel\.?)", re.I)),
    ("cresc", re.compile(r"\bcresc(\.|endo)?\b", re.I)),
    ("dim", re.compile(r"\b(diminuendo|dimin\.?|dim\.?|decrescendo|decresc\.?)(?!\w)", re.I)),
    ("technique", re.compile(r"^(pizz\.?|arco|ten\.?|con sord\.?|senza sord\.?|div\.?|unis\.?|a ?2|[12]\.|solo|"
                             r"tutti|sul \w+)$", re.I)),
]


class LilyPondMissing(RuntimeError):
    """LilyPond is not installed where we look for it."""


class ImportFailed(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------- the tool
def find_lilypond(explicit: str | Path | None = None) -> Path:
    """The lilypond executable, or LilyPondMissing with what was tried and how to get it."""
    exe = "lilypond.exe" if os.name == "nt" else "lilypond"
    tried: list[str] = []
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    if os.environ.get("VO_LILYPOND"):
        candidates.append(Path(os.environ["VO_LILYPOND"]))
    candidates += [d / "bin" / exe for d in sorted((MUSIC / "vendor").glob("lilypond-*"), reverse=True)]
    which = shutil.which("lilypond")
    if which:
        candidates.append(Path(which))
    for c in candidates:
        tried.append(str(c))
        if c.is_file():
            return c
    raise LilyPondMissing(
        "LilyPond was not found. It is needed only to import (or re-import) a score from LilyPond sources; a piece\n"
        "whose units/<unit>/score.json is committed builds without it.\n"
        f"  tried: {tried or ['(nothing: no --lilypond, no VO_LILYPOND, no music/vendor/lilypond-*, not on PATH)']}\n"
        f"  get it: LilyPond {PINNED_VERSION} (the version this importer was verified with), e.g. the portable build\n"
        f"    {PINNED_URL}\n"
        f"    sha256 {PINNED_SHA256}\n"
        "  unzip it into music/vendor/ (git-ignored), or point VO_LILYPOND (or --lilypond) at the lilypond executable.")


def lilypond_version(lp: Path) -> str:
    r = subprocess.run([str(lp), "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.search(r"GNU LilyPond (\S+)", r.stdout)
    return m.group(1) if m else "?"


def _convert_ly_cmd(lp: Path) -> list[str]:
    bindir = lp.parent
    script = next((p for p in (bindir / "convert-ly.py", bindir / "convert-ly") if p.exists()), None)
    if script is None:
        w = shutil.which("convert-ly")
        if not w:
            raise LilyPondMissing(f"convert-ly was not found next to {lp} or on the PATH (it ships with LilyPond)")
        return [w]
    py = bindir / ("python.exe" if os.name == "nt" else "python")
    return [str(py if py.exists() else sys.executable), str(script)]


def sub_once(text: str, old: str, new: str, where: str) -> str:
    n = text.count(old)
    if n != 1:
        raise ImportFailed(f"driver: expected exactly one {old!r} in {where}, found {n}")
    return text.replace(old, new)


def convert(lp: Path, source: Path, converted: Path) -> list[str]:
    """Copy the source, run convert-ly on the copies, normalise to LF. Returns convert-ly's warnings."""
    if converted.exists():
        shutil.rmtree(converted)
    converted.mkdir(parents=True)
    for f in sorted(source.glob("*.ly")):
        shutil.copy2(f, converted / f.name)
    cmd = _convert_ly_cmd(lp)
    warnings = []
    for f in sorted(converted.glob("*.ly")):
        r = subprocess.run([*cmd, "-e", f.name], cwd=converted, capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        if r.returncode != 0:
            raise ImportFailed(f"convert-ly failed on {f.name}:\n{r.stderr}")
        for line in r.stderr.splitlines():
            if line.strip() and not line.startswith(("convert-ly", "Applying")):
                warnings.append(f"{f.name}: {line.strip()}")
    for f in converted.iterdir():
        if f.name.endswith("~"):
            f.unlink()
        elif f.suffix == ".ly":
            f.write_text(f.read_text(encoding="utf-8").replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    return warnings


def make_drivers(unit: dict, converted: Path) -> None:
    where = unit["main"]
    main = (converted / where).read_text(encoding="utf-8")
    struct = unit.get("structure_variable", "struktur")
    ref = unit.get("repeat_reference") or unit["part_variables"][0]
    struct_def = (f'{struct}Unfolded = #(let ((v (s2-first-volta {ref})))\n'
                  f'                      (if v (s2-unfold-like {struct} v) {struct}))\n')
    head = (f'\\include "{struct}.ly"\n'
            '\\include "vo-unfold.ly"\n'
            '\\include "vo-listener.ly"\n'
            '#(for-each (lambda (r) (apply s2-write "volta" r)) (s2-volta-report \'('
            + " ".join(unit["part_variables"]) + ')))\n' + struct_def)
    include = f'\\include "{struct}.ly"\n'
    unfold_voice = (f'\\context Voice = "text"\\{struct}', f'\\context Voice = "text"\\{struct}Unfolded')
    unfold_score = ("\\score {\n  \\new StaffGroup", "\\score {\n  \\unfoldRepeats\n  \\new StaffGroup")

    unfolded = sub_once(main, include, head + '#(s2-write "meta" "unfolded" "1")\n', where)
    unfolded = sub_once(unfolded, *unfold_voice, where)
    unfolded = sub_once(unfolded, *unfold_score, where)
    folded = sub_once(main, include, head + '#(s2-write "meta" "unfolded" "0")\n', where)
    for name, text in (("vo_unfolded.ly", unfolded), ("vo_folded.ly", folded)):
        (converted / name).write_text(text, encoding="utf-8", newline="\n")


def compile_one(lp: Path, converted: Path, out: Path, driver: str, say=print) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    stem = Path(driver).stem
    for old in out.glob(stem + "*"):
        old.unlink()
    t0 = time.time()
    cmd = [str(lp), "-I", str(LYDIR), "-dno-print-pages", "-dmidi-extension=midi", "-o", str(out / stem), driver]
    env = dict(os.environ, LANG="C", LC_ALL="C", LANGUAGE="C")          # English messages
    r = subprocess.run(cmd, cwd=converted, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=env)
    dt = time.time() - t0
    (out / f"{stem}.log").write_text(r.stderr, encoding="utf-8", newline="\n")
    warnings = [ln for ln in r.stderr.splitlines() if "warning" in ln.lower() or "error" in ln.lower()]
    say(f"  {driver}: exit {r.returncode}, {dt:.1f} s, {len(warnings)} warning/error lines")
    if r.returncode != 0:
        raise ImportFailed(f"lilypond failed on {driver}; see {out / (stem + '.log')}\n" + "\n".join(warnings[:20]))
    return {"driver": driver, "seconds": round(dt, 1), "warnings": warnings}


def build(unit: dict, piece_dir: Path, work: Path, lilypond: str | Path | None = None, say=print) -> dict:
    """convert-ly + the two drivers + two compiles. Returns the paths of the event logs and LilyPond's MIDIs."""
    lp = find_lilypond(lilypond)
    version = lilypond_version(lp)
    if not version.startswith("2.24"):
        say(f"  WARNING: LilyPond {version}; the listener was verified with {PINNED_VERSION}")
    converted, out = work / "converted", work / "out"
    conv_warnings = convert(lp, piece_dir / unit["source"], converted)
    make_drivers(unit, converted)
    logs = [compile_one(lp, converted, out, d, say) for d in ("vo_unfolded.ly", "vo_folded.ly")]
    return {"lilypond": version, "convert_ly_warnings": conv_warnings, "compiles": logs,
            "unfolded": {"log": out / "vo_unfolded.events.tsv", "midi": out / "vo_unfolded.midi"},
            "folded": {"log": out / "vo_folded.events.tsv", "midi": out / "vo_folded.midi"}}


# ---------------------------------------------------------------------------------------------- the event log
def frac(s: str) -> Fraction:
    return Fraction(s) * Q if s not in ("", "?") else Fraction(0)


def moment(s: str) -> tuple[Fraction, Fraction]:
    """'main' or 'main|grace' (whole notes) -> (main, grace) in quarter notes."""
    main, _, grace = s.partition("|")
    return Fraction(main) * Q, (Fraction(grace) * Q if grace else Fraction(0))


def when(s: str) -> Fraction | None:
    return None if s in ("?", "") else moment(s)[0]


def pitch(s: str) -> Pitch | None:
    """'octave:notename:alteration:midi' (LilyPond: octave 0 = c') -> Pitch."""
    if s == "-":
        return None
    octv, step, alt, midi = s.split(":")
    alter = Fraction(alt) * 2                      # LilyPond's alteration is in whole tones
    if alter.denominator != 1:
        raise ImportFailed(f"microtonal alteration {alt} is not supported")
    return Pitch(STEPS[int(step)], int(alter), int(octv) + 4, int(midi))


def classify_text(text: str) -> tuple[list[str], list[str]]:
    """A text mark -> (coarse kinds, dynamic words in it). The raw text is always kept."""
    words = text.replace(",", " ").split()
    dyn = [w for w in words if w in DYNAMIC_WORDS]
    kinds = [k for k, rx in TEXT_CLASSES if rx.search(text.strip())]
    if dyn:
        kinds.append("dynamic")
    if re.search(r"\b(sempre|più|piu|poco|molto|meno)\b", text, re.I):
        kinds.append("qualifier")
    if not kinds:
        kinds.append("expression")
    return kinds, dyn


def read_tsv(path: Path) -> dict:
    raw = defaultdict(list)
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        f = line.split("\t")
        raw[f[0]].append(f[1:])
    return raw


def build_bar_map(ticks: list[list[str]], end: Fraction) -> list[dict]:
    """Bars from Timing's per-timestep state: start = moment - measurePosition; gaps filled by measureLength."""
    seen: dict[int, dict] = {}
    for t in ticks:
        m, _ = moment(t[0])
        bar, pos, length, ts, timing = int(t[1]), moment(t[2])[0], frac(t[3]), t[4], t[5] == "1"
        if pos < 0:
            # \partial: LilyPond counts the pickup as a negative position before bar `bar`. Keep it as bar - 1,
            # starting where the music starts (qn 0), as long as what is written
            first = m - pos
            seen.setdefault(bar - 1, {"number": bar - 1, "start": m, "length": first - m, "time": ts,
                                      "cadenza": False, "pickup": True})
            continue
        start = m - pos
        b = seen.get(bar)
        if b is None or start < b["start"]:
            seen[bar] = b = {"number": bar, "start": start, "length": length, "time": ts,
                             "cadenza": b["cadenza"] if b else False, "pickup": False}
        if not timing:
            b["cadenza"] = True
    numbers = sorted(seen)
    bars = []
    for n in range(numbers[0], numbers[-1] + 1):
        if n in seen:
            bars.append(dict(seen[n]))
        else:
            prev = bars[-1]
            bars.append({"number": n, "start": prev["start"] + prev["length"], "length": prev["length"],
                         "time": prev["time"], "cadenza": False, "pickup": False})
    bars = [b for b in bars if b["start"] < end]     # a bar that starts at the end of the music is not a bar
    for a, b in zip(bars, bars[1:]):
        a["length"] = b["start"] - a["start"]
        if a["length"] <= 0:
            raise ImportFailed(f"bar map not increasing at bar {a['number']}")
    bars[-1]["length"] = end - bars[-1]["start"]
    return bars


MAJOR_FIFTHS = {("C", 0): 0, ("G", 0): 1, ("D", 0): 2, ("A", 0): 3, ("E", 0): 4, ("B", 0): 5, ("F", 1): 6,
                ("C", 1): 7, ("F", 0): -1, ("B", -1): -2, ("E", -1): -3, ("A", -1): -4, ("D", -1): -5,
                ("G", -1): -6, ("C", -1): -7}


def _key(at: Fraction, tonic: Pitch, alist: str) -> Key:
    """LilyPond's key event has a tonic and a scale, not a mode name: derive major/minor from the signature."""
    alts = [Fraction(x.split(":")[1]) for x in alist.split(",") if x]
    fifths = sum(1 for a in alts if a > 0) - sum(1 for a in alts if a < 0)
    major = MAJOR_FIFTHS.get((tonic.step, tonic.alter))
    mode = "major" if major == fifths else "minor" if major is not None and major - 3 == fifths else "other"
    return Key(at, fifths, tonic.step + {-1: "b", 0: "", 1: "#"}.get(tonic.alter, "?"), mode)


def _gaps(intervals: list, end: Fraction) -> list:
    out, t = [], Fraction(0)
    for a, b in sorted(intervals):
        if a > t:
            out.append((t, a))
        t = max(t, b)
    if t < end:
        out.append((t, end))
    return out


def read_log(tsv: Path, parts_cfg: dict, structure_voices: tuple = ("text",)) -> Score:
    """The listener's event log -> Score. parts_cfg: Staff id -> {id, name, players, octave_shift}."""
    raw = read_tsv(tsv)
    voices = {}
    for v in raw["voice"]:
        vid, staff, ctx, created, iname, trans = v
        voices[vid] = {"vid": vid, "staff": staff, "context": ctx, "created": moment(created)[0],
                       "instrumentName": iname, "transposition": pitch(trans)}
    struct_vids = {v for v, x in voices.items() if x["context"] in structure_voices}

    # ---- notes
    notes, by_nid = [], {}
    at_voice = defaultdict(list)                     # (vid, moment string) -> notes
    for r in raw["note"]:
        mom, vid, nid, written, sounding, durstr, durlen, origin, inchord = r
        on, grace = moment(mom)
        n = {"nid": nid, "voice": vid, "mom": mom, "onset": on, "grace": grace, "duration": frac(durlen),
             "written": pitch(written), "sounding": pitch(sounding), "notated": durstr, "origin": origin,
             "articulations": [], "tremolo": None, "dynamic": None, "texts": [], "tie_from": None, "tie_to": None}
        for item in filter(None, inchord.split(",")):     # articulations written inside a chord, on one note
            cls, _, val = item.partition("=")
            if "rticulation" in cls and val:
                n["articulations"].append(val)
        notes.append(n)
        by_nid[nid] = n
        at_voice[(vid, mom)].append(n)
    rests = defaultdict(list)
    for r in raw["rest"]:
        mom, vid, eid, durstr, durlen, kind = r
        rests[(vid, mom)].append({"eid": eid, "duration": frac(durlen), "kind": kind})

    # ---- voice-level events: on the notes (a chord) struck at that moment in that voice, else on a rest or skip
    events = {}
    marks = defaultdict(list)                        # staff -> marks (dicts until the note ids are final)
    key_events = defaultdict(list)
    fermata_hits = []
    for r in raw["ev"]:
        mom, vid, eid, cls, *vals = r
        events[eid] = {"moment": mom, "voice": vid, "class": cls, "values": vals}
        targets = at_voice.get((vid, mom), [])
        staff = voices[vid]["staff"]
        at, grace = moment(mom)
        on_kind = "note" if targets else ("rest" if (vid, mom) in rests else "skip")
        base = {"at": at, "grace": grace, "voice": vid, "on": on_kind, "nids": [n["nid"] for n in targets]}
        if cls in ("articulation-event", "multi-measure-articulation-event"):
            art = vals[0]
            for n in targets:
                n["articulations"].append(art)
            if art == "fermata":
                carrier = targets[0]["duration"] if targets else (
                    rests[(vid, mom)][0]["duration"] if (vid, mom) in rests else Fraction(0))
                fermata_hits.append((at, staff, vid, on_kind, carrier))
            if not targets:
                marks[staff].append({**base, "kind": "articulation", "value": art})
        elif cls == "tremolo-event":
            for n in targets:
                n["tremolo"] = int(vals[0])
            if not targets:
                marks[staff].append({**base, "kind": "tremolo", "value": vals[0]})
        elif cls == "absolute-dynamic-event":
            for n in targets:
                n["dynamic"] = vals[0]
            marks[staff].append({**base, "kind": "dynamic", "value": vals[0]})
        elif cls in ("text-script-event", "multi-measure-text-event"):
            text = " ".join(vals[0].split())             # markup->string keeps the source's padding spaces
            kinds, dyn = classify_text(text)
            for n in targets:
                n["texts"].append(text)
            marks[staff].append({**base, "kind": "text", "value": text, "kinds": kinds, "dynamics": dyn})
        elif cls == "key-change-event":
            key_events[staff].append((at, pitch(vals[0]), vals[1]))
        # slur / tie / hairpin / trill events: resolved below from LilyPond's own grobs

    # ---- spanners, from the grobs LilyPond built (its tie, slur and hairpin rules, not ours)
    spanners = defaultdict(list)
    grob_counts = Counter()
    dangling_tie_events = set()
    seen_spanners, duplicate_spanners = set(), 0
    for g in raw["grob"]:
        name, cause, left_when, right_when, left_notes, right_notes, live = g[:7]
        text = g[7] if len(g) > 7 else ""
        grob_counts[name] += 1
        ln = [x for x in left_notes.split(",") if x]
        rn = [x for x in right_notes.split(",") if x]
        if name == "Tie":
            if len(ln) == 1 and len(rn) == 1:
                a, b = by_nid[ln[0]], by_nid[rn[0]]
                a["tie_to"], b["tie_from"] = b["nid"], a["nid"]
            elif not ln and not rn and cause in events:
                # a tie sign LilyPond found no continuation for; the notes are marked once all ties are known
                # (a chord tie may continue in only some of its notes)
                dangling_tie_events.add(cause)
            else:
                raise ImportFailed(f"tie with unexpected bounds: {g}")
            continue
        ev = events.get(cause)
        vid = ev["voice"] if ev else (by_nid[ln[0]]["voice"] if ln else None)
        staff = voices[vid]["staff"] if vid else None
        kind = {"Slur": "slur", "PhrasingSlur": "phrasing_slur", "TrillSpanner": "trill", "Glissando": "glissando",
                "TextSpanner": "text_span", "Hairpin": "hairpin", "DynamicTextSpanner": "text_hairpin"}.get(name, name)
        sp = {"kind": kind, "voice": vid, "start": when(left_when), "end": when(right_when), "from": ln, "to": rn,
              "direction": "", "text": "", "killed": live != "1"}
        if kind in ("hairpin", "text_hairpin"):
            sp["direction"] = "cresc" if ev and ev["class"] == "crescendo-event" else "dim"
            sp["text"] = text if kind == "text_hairpin" else ""
        ident = (cause, name, left_when, right_when, left_notes, right_notes)
        if ident in seen_spanners:
            # LilyPond 2.24 builds two identical Slur grobs for one slur event on some two-note chords
            duplicate_spanners += 1
            continue
        seen_spanners.add(ident)
        spanners[staff].append(sp)

    dangling = []
    for cause in sorted(dangling_tie_events):
        ev = events[cause]
        for n in at_voice.get((ev["voice"], ev["moment"]), []):
            if not n["tie_to"]:
                n["tie_dangling"] = True
                dangling.append(n)

    # ---- global data
    end = max(moment(t[0])[0] for t in raw["tick"])
    bars = build_bar_map(raw["tick"], end)
    starts = [b["start"] for b in bars]

    def bar_of(m: Fraction) -> dict:
        import bisect
        return bars[max(0, bisect.bisect_right(starts, m) - 1)]

    voltas = [{"part": v[0], "start": v[1], "length": v[2]} for v in raw["volta"]]
    rep = None
    vset = {(v["start"], v["length"]) for v in voltas if v["start"] != "-"}
    if len(vset) > 1:
        raise ImportFailed(f"parts disagree on the repeat: {sorted(vset)}")
    if vset:
        s, ln = vset.pop()
        rep = {"kind": "volta", "start": Fraction(s) * Q, "length": Fraction(ln) * Q, "times": 2}
    meta = {m[0]: m[1] for m in raw["meta"]}
    unfolded = meta.get("unfolded") == "1"
    shifted = unfolded and rep is not None      # bar numbers and moments after the repeat differ from the print
    rep_bars = sum(1 for b in bars if rep and rep["start"] <= b["start"] < rep["start"] + rep["length"])

    def source_pass(m: Fraction) -> int | None:
        """Which pass of the repeat an (unfolded) moment belongs to; None outside the repeat."""
        if not shifted:
            return None
        a, ln = rep["start"], rep["length"]
        return 1 if a <= m < a + ln else 2 if a + ln <= m < a + 2 * ln else None

    for b in bars:                               # bar number in the printed (folded) score, and which pass
        later = shifted and b["start"] >= rep["start"] + rep["length"]
        b["source_bar"] = b["number"] - rep_bars if later else b["number"]
        b["rep"] = source_pass(b["start"])

    tempo_marks = [{"at": moment(g[0])[0], "unit": frac(g[2]), "per_minute": int(g[3]) if g[3] else None,
                    "text": g[4]} for g in raw["global"] if g[1] == "tempo"]
    rehearsal = []
    for g in raw["global"]:
        if g[1] in ("rehearsal-mark-event", "ad-hoc-mark-event", "mark-event"):
            # g = at, class, explicit label (\mark #11 or text), rehearsalMark counter (\mark \default)
            num = int(g[2]) if g[2].isdigit() else (int(g[3]) if g[2] == "" and g[3].isdigit() else None)
            label = chr(64 + num) if num else g[2]       # format-mark-box-alphabet: A..Z, I and J included
            m = moment(g[0])[0]
            rehearsal.append({"at": m, "label": label, "bar": bar_of(m)["number"],
                              "source_bar": bar_of(m)["source_bar"]})

    def part_id(staff: str, vid: str = "") -> str:
        if vid in struct_vids:
            return "(structure)"
        return parts_cfg.get(staff, {}).get("id", staff)

    # one fermata = all fermata signs whose note or rest ENDS at the same moment (I, bar 21: violin I's half note
    # and everyone else's quarter rest on beat 2 are one hold)
    by_end = defaultdict(list)
    for m, staff, vid, on_kind, carrier in sorted(fermata_hits):
        by_end[m + carrier].append((m, staff, vid, on_kind, carrier))
    fermatas = []
    for e in sorted(by_end):
        hits = by_end[e]
        first = min(h[0] for h in hits)
        b = bar_of(first)
        fermatas.append(Fermata(
            start=first, end=e, bar=b["number"], source_bar=b["source_bar"], rep=b["rep"],
            parts=sorted({part_id(h[1], h[2]) for h in hits}),
            signs=[{"at": h[0], "part": part_id(h[1], h[2]), "voice": h[2], "on": h[3], "length": h[4]}
                   for h in hits]))

    # ---- parts, with stable ids
    notes.sort(key=lambda n: (n["onset"], n["grace"], int(n["voice"][1:]), n["sounding"].midi, int(n["nid"][1:])))
    origin_count = Counter()
    staff_notes = defaultdict(list)
    for n in notes:
        staff_notes[voices[n["voice"]]["staff"]].append(n)
    sid = {}                                     # compile id -> stable id
    for staff, cfg in parts_cfg.items():
        for n in staff_notes.get(staff, []):
            pas = source_pass(n["onset"])
            key = f"{cfg['id']}:{n['origin'].rsplit('/', 1)[-1]}" + (f"/p{pas}" if pas else "")
            origin_count[key] += 1
            sid[n["nid"]] = key + (f"#{origin_count[key]}" if origin_count[key] > 1 else "")
    dup = sorted(k for k, c in origin_count.items() if c > 1)

    parts = []
    for staff, cfg in parts_cfg.items():
        pn = staff_notes.get(staff, [])
        vids = sorted({n["voice"] for n in pn}, key=lambda x: int(x[1:]))
        trans = sorted({voices[x]["transposition"].midi - 60 for x in vids if voices[x]["transposition"]} or {0})
        if len(trans) > 1:
            raise ImportFailed(f"staff {staff} changes its transposition ({trans}): not supported yet")
        shift = int(cfg.get("octave_shift", 0))
        out_notes = []
        for n in pn:
            b = bar_of(n["onset"])
            out_notes.append(Note(
                id=sid[n["nid"]], voice=n["voice"], onset=n["onset"], duration=n["duration"], written=n["written"],
                sounding=n["sounding"].midi + shift, grace=n["grace"], bar=b["number"], source_bar=b["source_bar"],
                rep=source_pass(n["onset"]), notated=n["notated"],
                tie_to=sid.get(n["tie_to"]), tie_from=sid.get(n["tie_from"]),
                articulations=n["articulations"], tremolo=n["tremolo"], dynamic=n["dynamic"], texts=n["texts"],
                chord=[sid[x["nid"]] for x in at_voice[(n["voice"], n["mom"])] if x is not n],
                tie_dangling=bool(n.get("tie_dangling"))))
        keys = []
        for at, tonic, alist in sorted(key_events.get(staff, []), key=lambda k: k[0]):
            k = _key(at, tonic, alist)
            if not keys or keys[-1].fifths != k.fifths or keys[-1].tonic != k.tonic:
                keys.append(k)
        pmarks = [Mark(at=m["at"], kind=m["kind"], value=m["value"], voice=m["voice"], on=m["on"],
                       notes=[sid[x] for x in m["nids"]], kinds=m.get("kinds", []), dynamics=m.get("dynamics", []),
                       grace=m["grace"])
                  for m in sorted(marks.get(staff, []), key=lambda m: (m["at"], m["grace"]))
                  if m["voice"] not in struct_vids]
        pspans = [Spanner(kind=s["kind"], voice=s["voice"], start=s["start"], end=s["end"],
                          from_notes=[sid[x] for x in s["from"] if x in sid],
                          to_notes=[sid[x] for x in s["to"] if x in sid], direction=s["direction"], text=s["text"],
                          killed=s["killed"])
                  for s in sorted(spanners.get(staff, []), key=lambda s: (s["start"] is None, s["start"] or 0))]
        parts.append(Part(
            id=cfg["id"], staff=staff, name=cfg["name"], players=cfg.get("players"), transposition=trans[0],
            octave_shift=shift, source_names=sorted({voices[x]["instrumentName"] for x in vids}), keys=keys,
            voices=[Voice(x, voices[x]["context"], voices[x]["created"]) for x in vids],
            notes=out_notes, marks=pmarks, spanners=pspans))

    # tempo texts: in the structure voice (global) or in one part (the oboe's "Adagio")
    tempo_texts = []
    for staff, ms in marks.items():
        for m in ms:
            if m["kind"] == "text" and "tempo" in m["kinds"]:
                b = bar_of(m["at"])
                tempo_texts.append({"at": m["at"], "bar": b["number"], "source_bar": b["source_bar"],
                                    "rep": b["rep"], "text": m["value"],
                                    "scope": "global" if m["voice"] in struct_vids else part_id(staff)})
    tempo_texts.sort(key=lambda t: (t["at"], t["scope"]))
    structure_marks = [{"at": str(m["at"]), "kind": m["kind"], "value": m["value"]}
                       for ms in marks.values() for m in ms
                       if m["voice"] in struct_vids and not (m["kind"] == "text" and "tempo" in m["kinds"])]

    # spans that no voice notates (neither note nor rest) and spans where no note sounds
    cover, sound = [], []
    for n in notes:
        if voices[n["voice"]]["staff"] in parts_cfg:
            cover.append((n["onset"], n["onset"] + n["duration"]))
            sound.append((n["onset"], n["onset"] + n["duration"]))
    for (vid, mom), rs in rests.items():
        if vid not in struct_vids:
            for r in rs:
                m = moment(mom)[0]
                cover.append((m, m + r["duration"]))

    def spans(gaps: list) -> list[dict]:
        return [{"start": a, "end": b, "bar": bar_of(a)["number"], "source_bar": bar_of(a)["source_bar"]}
                for a, b in gaps]

    return Score(
        length=end, unfolded=unfolded,
        bars=[Bar(number=b["number"], start=b["start"], length=b["length"], time=b["time"], cadenza=b["cadenza"],
                  source_bar=b["source_bar"], rep=b["rep"], pickup=b["pickup"]) for b in bars],
        parts=parts, tempo_marks=tempo_marks, tempo_texts=tempo_texts, rehearsal_marks=rehearsal,
        fermatas=fermatas,
        repeats=[{"kind": rep["kind"], "start": rep["start"], "length": rep["length"], "bars": rep_bars,
                  "times": rep["times"], "unfolded": unfolded}] if rep else [],
        unnotated=spans(_gaps(cover, end)), silences=spans(_gaps(sound, end)),
        diagnostics={
            "unhandled_event_classes": [{"at": str(moment(o[0])[0]), "staff": voices[o[1]]["staff"], "class": o[2]}
                                        for o in raw["other"]],
            "grob_counts": dict(sorted(grob_counts.items())),
            "identical_spanner_grobs_dropped": duplicate_spanners,
            "duplicate_origin_ids": dup,
            "dangling_ties": [{"at": str(n["onset"]), "note": sid.get(n["nid"], n["nid"]),
                               "pitch": n["written"].name} for n in dangling],
            "notes_outside_parts": sum(1 for n in notes if voices[n["voice"]]["staff"] not in parts_cfg),
            "structure_marks": structure_marks,
            "repeat_per_part": voltas,
        })


# ---------------------------------------------------------------------------------------------- a piece's units
def load_import_config(piece_dir: Path) -> dict:
    f = piece_dir / "import.json"
    if not f.exists():
        raise ImportFailed(f"{f} is missing: it names the source files and maps staves to parts")
    return json.loads(f.read_text(encoding="utf-8"))


def parts_config(cfg: dict, unit_id: str) -> dict:
    """Staff id -> part settings for one unit (the piece's part map with the unit's overrides)."""
    out = {}
    over = cfg["units"][unit_id].get("parts", {})
    for staff, p in cfg["parts"].items():
        out[staff] = {**p, **over.get(staff, {})}
    return out


def sha256_tree(folder: Path, pattern: str = "*.ly") -> str:
    h = hashlib.sha256()
    for f in sorted(folder.glob(pattern)):
        h.update(f.name.encode() + b"\0" + f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def import_unit(piece: str, unit_id: str, lilypond: str | Path | None = None, say=print) -> dict:
    from core.paths import OUT, PIECES
    from perform import verify
    piece_dir = PIECES / piece
    cfg = load_import_config(piece_dir)
    unit = cfg["units"][unit_id]
    pcfg = parts_config(cfg, unit_id)
    work = OUT / piece / "import" / unit_id
    say(f"import {piece}/{unit_id}: {unit['source']}")
    built = build(unit, piece_dir, work, lilypond, say)
    structure = tuple(cfg.get("structure_voices", ["text"]))
    unf = read_log(built["unfolded"]["log"], pcfg, structure)
    fold = read_log(built["folded"]["log"], pcfg, structure)
    use = unf if unit.get("repeats", "unfold") == "unfold" else fold
    use.source = {"importer": "lilypond", "lilypond": built["lilypond"], "piece": piece, "unit": unit_id,
                  "files": unit["source"], "main": unit["main"], "sha256": sha256_tree(piece_dir / unit["source"]),
                  "repeats": unit.get("repeats", "unfold")}
    out_dir = piece_dir / "units" / unit_id
    out_dir.mkdir(parents=True, exist_ok=True)
    use.save(out_dir / "score.json")
    report = verify.import_report(unf, fold, built, piece_dir / unit["midi"] if unit.get("midi") else None)
    report["source"] = use.source
    report["convert_ly_warnings"] = built["convert_ly_warnings"]
    report["compile_warnings"] = [w for c in built["compiles"] for w in c["warnings"]]
    (out_dir / "import_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str) + "\n",
                                                encoding="utf-8", newline="\n")
    s = report["summary"]
    say(f"  {use.note_count()} notes in {len(use.parts)} parts, {len(use.bars)} bars, {use.length} qn; "
        f"match vs LilyPond MIDI {s['lilypond_midi_unfolded']['matched']}/{s['lilypond_midi_unfolded']['midi_notes']}, "
        f"vs the edition's MIDI {s.get('edition_midi', {}).get('matched', '-')}/"
        f"{s.get('edition_midi', {}).get('midi_notes', '-')}; ok={report['ok']}")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("piece")
    ap.add_argument("--unit", action="append", help="only this unit (may be given more than once)")
    ap.add_argument("--lilypond", help="path to the lilypond executable")
    a = ap.parse_args(argv)
    from core.paths import PIECES
    try:
        cfg = load_import_config(PIECES / a.piece)
        find_lilypond(a.lilypond)                # fail before any work, with the full explanation
        ok = True
        mine = [u for u, c in cfg["units"].items() if c.get("importer", cfg.get("importer", "lilypond")) == "lilypond"]
        for uid in a.unit or mine:
            ok &= bool(import_unit(a.piece, uid, a.lilypond)["ok"])
    except (LilyPondMissing, ImportFailed) as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
