"""A piece's score step: every unit's imported score + the piece's interpretation -> that unit's events.

    from perform.piece import write_units
    write_units(Path(__file__).parent)            # what music/pieces/<id>/score.py does

reads   piece.toml ([[units]]), interpretation.json, units/<unit>/score.json, the unit's source MIDI (import.json)
writes  units/<unit>/events.json        NoteEvents in seconds + Contract-v2 meta (tempo map, metre, timeline)
        units/<unit>/performance.json   one row per event: the score notes it sounds, nominal span, role
        units/<unit>/score_report.json  every decision, the playability list, the checks (committed)
Needs neither LilyPond nor the sample libraries.
"""
from __future__ import annotations

import hashlib
import json
import tomllib
from fractions import Fraction
from pathlib import Path

from core.events import save_events
from core.timemap import timeline

from . import checks, settings as settings_mod, verify
from .interpret import Performance, interpret
from .score import Score

ROW_COLUMNS = ["key", "src", "part", "track", "role", "q0", "q1", "score_pitch", "pitch", "bar", "source_bar",
               "pass", "level_db", "mark_db", "n"]


def sections_from_marks(score: Score, tm) -> list[dict]:
    """Rehearsal letters as sections (the opening before A is its own); a repeated letter says so."""
    if score.movements and not score.rehearsal_marks:       # a unit of several movements: one section each
        out = []
        for i, m in enumerate(score.movements):
            q0 = m["start"]
            q1 = score.movements[i + 1]["start"] if i + 1 < len(score.movements) else score.length
            out.append({"name": m.get("title") or m["id"], "letter": m["id"], "title": m.get("title", ""),
                        "start_bar": score.bar_at(q0).number, "end_bar": score.bar_at(q1 - Fraction(1, 64)).number,
                        "role": None, "start_s": round(tm.seconds(float(q0)), 4),
                        "end_s": round(tm.seconds(float(q1), "end"), 4)})
        return out
    marks = sorted(score.rehearsal_marks, key=lambda m: m["at"])
    cuts = [(score.bars[0].start, "", score.bars[0])]
    for m in marks:
        if m["at"] > cuts[-1][0]:
            cuts.append((m["at"], m["label"], score.bar_at(m["at"])))
    out, seen = [], set()
    for i, (q, label, bar) in enumerate(cuts):
        q1 = cuts[i + 1][0] if i + 1 < len(cuts) else score.length
        last_bar = score.bar_at(q1 - 1 if q1 > q else q)
        again = label in seen
        seen.add(label)
        title = ("Opening" if not label else f"Letter {label}") + (" (repeat)" if again or bar.rep == 2 else "")
        out.append({"name": (label + " " + title).strip(), "letter": label, "title": title,
                    "start_bar": bar.number, "end_bar": last_bar.number, "role": None,
                    "start_s": round(tm.seconds(float(q)), 4), "end_s": round(tm.seconds(float(q1), "end"), 4)})
    return out


def _bar_of(score: Score, item: dict, what: str):
    """The played bar an interpretation entry names: {"bar": printed bar, "movement": "IV", "pass": 2}."""
    bars = score.bars_of_source(int(item["bar"]), None, item.get("movement"))
    k = int(item.get("pass", 1)) - 1
    if not 0 <= k < len(bars):
        raise ValueError(f"{what}: no {item.get('movement', '')} bar {item['bar']} pass {k + 1} in this unit "
                         f"({len(bars)} bars play it)")
    return bars[k]


def sections_from_config(score: Score, tm, items: list[dict]) -> list[dict]:
    """Sections the interpretation names (units.<id>.sections: movement, bar, pass, letter, title, role), each
    lasting to the next. For a source without rehearsal letters, or where the form says more than letters do."""
    cuts = sorted(((_bar_of(score, it, "section"), it) for it in items), key=lambda c: c[0].start)
    out = []
    for i, (bar, it) in enumerate(cuts):
        q1 = cuts[i + 1][0].start if i + 1 < len(cuts) else score.length
        out.append({"name": it["title"], "letter": it.get("letter", ""), "title": it["title"],
                    "start_bar": bar.number, "end_bar": score.bar_at(q1 - Fraction(1, 64)).number,
                    "role": it.get("role"), "start_s": round(tm.seconds(float(bar.start)), 4),
                    "end_s": round(tm.seconds(float(q1), "end"), 4)})
    if out and out[0]["start_s"] > round(tm.seconds(0.0), 4) + 1e-6:
        raise ValueError("sections: the first one must start at the unit's first bar")
    return out


def unit_meta(piece: dict, unit: dict, score: Score, perf: Performance, settings: dict) -> dict:
    tm, metre, L = perf.tempo, perf.metre, float(score.length)
    ucfg = settings.get("units", {}).get(unit["id"], {})
    concert = next((p for p in score.parts if p.transposition == 0 and p.keys), None)
    keys = [{"bar": score.bar_at(k.at).number, "key": f"{k.tonic} {k.mode or 'major'}",
             "start_s": round(tm.seconds(float(k.at)), 4)} for k in (concert.keys if concert else [])]
    # keys the notation does not show (a signature that is not restored, a new movement in the same signature)
    for it in ucfg.get("keys", []):
        bar = _bar_of(score, it, "key")
        keys.append({"bar": bar.number, "key": it["key"], "start_s": round(tm.seconds(float(bar.start)), 4)})
    keys.sort(key=lambda k: k["start_s"])
    keys = [k for i, k in enumerate(keys) if i == 0 or k["key"] != keys[i - 1]["key"]]
    sections = (sections_from_config(score, tm, ucfg["sections"]) if ucfg.get("sections")
                else sections_from_marks(score, tm))
    tracks = {}
    stems = {}
    for p in score.parts:
        c = settings["parts"][p.id]
        tracks[c.get("track", p.id)] = c["instrument"]
        stems[c.get("track", p.id)] = perf.report["parts"][p.id].get("family", "")
    return {
        "title": f"{piece['title']}: {unit.get('title', unit['id'])}", "version": piece.get("version", "v1"),
        "format": "contract-v2", "loop": False, "piece": piece["id"], "unit": unit["id"],
        "key": unit.get("key", piece.get("key", "")), "length_qn": L,
        "length_seconds": round(perf.length_seconds, 4),
        "tempo_map": tm.to_dict(),
        "metre": {"changes": [list(c) for c in metre.changes], "pickup_qn": metre.pickup_qn,
                  "beat_qn": {str(k): v for k, v in metre.beat_qn.items()}},
        "bars": len([b for b in score.bars if not b.pickup]),
        "sections": sections, "harmony": [], "key_changes": keys, "leitmotif": [],
        "stems": stems, "instruments": tracks,
        "source": unit.get("source", piece.get("source", "")),
        "timeline": timeline(tm, metre, L),
    }


def write_unit(piece_dir: Path, piece: dict, unit: dict, settings: dict, import_cfg: dict | None) -> dict:
    uid = unit["id"]
    folder = piece_dir / "units" / uid
    score_file = folder / "score.json"
    if not score_file.exists():
        how = ((import_cfg or {}).get("units", {}).get(uid, {}).get("importer")
               or (import_cfg or {}).get("importer", "lilypond"))
        raise FileNotFoundError(f"{score_file} is missing: import the unit first "
                                f"(python music/perform/importers/{how}.py {piece['id']} --unit {uid})")
    raw = Score.load(score_file)                 # as imported, for the match against the source MIDI
    score = Score.load(score_file)               # this copy takes the errata
    perf = interpret(score, settings, uid)
    meta = unit_meta(piece, unit, score, perf, settings)
    save_events(folder / "events.json", perf.events, meta)
    rows = [[r[c] for c in ROW_COLUMNS] for r in perf.rows]
    text = ('{\n "unit": ' + json.dumps(uid) + ',\n "about": "one row per event of events.json, in the same order",\n'
            ' "columns": ' + json.dumps(ROW_COLUMNS) + ',\n "rows": [\n'
            + ",\n".join("  " + json.dumps(r, separators=(",", ":")) for r in rows) + "\n ]\n}\n")
    (folder / "performance.json").write_text(text, encoding="utf-8", newline="\n")

    report = perf.report
    midi = (import_cfg or {}).get("units", {}).get(uid, {}).get("midi")
    chk = {"events_vs_score": checks.note_match(score, perf),
           "tempo": checks.tempo_check(score, perf), "fermatas": checks.fermata_check(score, perf)}
    if midi and (piece_dir / midi).exists():
        v = verify.score_vs_midi(raw, piece_dir / midi)
        chk["score_vs_source_midi"] = {"midi": v["midi"], **v["total"]}
    report["checks"] = chk
    report["events_sha256"] = hashlib.sha256((folder / "events.json").read_bytes()).hexdigest()
    report["ok"] = bool(report["playability_errors"] == 0 and all(c.get("ok", True) for c in chk.values())
                        and not report["time"]["unhandled_tempo_texts"])
    (folder / "score_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n",
                                              encoding="utf-8", newline="\n")
    return report


def summary_line(r: dict) -> str:
    c = r["checks"]
    m = c.get("score_vs_source_midi", {})
    e = c["events_vs_score"]
    return (f"{r['unit']}: {r['events']} events from {r['score_notes']} notes, {r['length_seconds']:.1f} s; "
            f"MIDI match {m.get('matched', '-')}/{m.get('midi_notes', '-')}; events account for "
            f"{e['matched']}+{e['omitted_on_purpose']} omitted of {e['sounding_notes']} sounding notes; "
            f"playability errors {r['playability_errors']}; tempo worst {c['tempo']['worst_error'] * 100:.2f} %; "
            f"fermatas {sum(1 for f in c['fermatas']['fermatas'] if f['ok'])}/{c['fermatas']['count']} ok; "
            f"{'OK' if r['ok'] else 'NOT OK'}")


def write_units(piece_dir: Path | str, only: list[str] | None = None, say=print) -> dict:
    piece_dir = Path(piece_dir)
    piece = tomllib.loads((piece_dir / "piece.toml").read_text(encoding="utf-8"))
    settings = settings_mod.load(piece_dir / "interpretation.json")
    icfg = json.loads((piece_dir / "import.json").read_text(encoding="utf-8")) \
        if (piece_dir / "import.json").exists() else None
    out = {}
    for unit in piece.get("units", []):
        if only and unit["id"] not in only:
            continue
        r = write_unit(piece_dir, piece, unit, settings, icfg)
        out[unit["id"]] = r
        say(summary_line(r))
    return out
