"""Beethoven 5, the check step. Exits 1 on any failure; writes check_report.json next to this file.

    python music/pieces/beethoven-5/check.py                (or: python music/vo.py check beethoven-5)
    python music/pieces/beethoven-5/check.py --loudness     also render excerpts and write loudness_report.json

Checks, per unit (run the score step first):
  1. the score report's own verdicts: the note match (source MIDI == score, score == events), 0 playability
     errors, the tempo measured from the onsets within 2 % of every mark, every fermata's duration, no tempo text
     left unanswered;
  2. events.json is the one the report describes (sha256);
  3. every track's events pass the instrument's OWN problems() (ranges, articulations, polyphony). This needs the
     sample libraries; without them it is reported as not run (the engine's check against the instrument snapshot,
     item 1, has already passed). A track whose instrument does not exist yet (interpretation.json:
     until_available) is listed as "not available yet" and fails nothing; the day its id is registered it is
     checked like the others.
  4. loudness_report.json (from --loudness: rendered excerpts, loudness against the marked dynamics) exists, passes
     and was made from these events. --loudness takes a few minutes and needs the sample libraries. It is measured
     for the units named in LOUDNESS_UNITS (movements I and II); a unit outside it is said to be not measured.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))                      # music/

import tomllib  # noqa: E402

from core.events import load_events  # noqa: E402
from perform import settings as settings_mod  # noqa: E402


LOUDNESS_UNITS = ("mvt1", "mvt2")      # measured so far; III-IV wait for their four missing instruments


def own_problems(events) -> tuple[dict, dict]:
    """Every track against its instrument's own rules: ({track: [problems]} or {"not_run": reason},
    {track: instrument id} for the tracks whose instrument is not registered yet)."""
    from core.registry import available, create
    have = available()
    by = defaultdict(list)
    for e in events:
        by[(e.track, e.instrument)].append(e)
    missing = {track: inst for (track, inst) in sorted(by) if inst not in have}
    out = {}
    try:
        for (track, inst), evs in sorted(by.items()):
            if inst not in have:
                continue
            found = create(inst).problems(sorted(evs, key=lambda e: (e.start, e.pitch)))
            if found:
                out[track] = found[:10]
    except FileNotFoundError as e:
        return {"not_run": f"the sample libraries are missing ({str(e)[:80]}...)"}, missing
    return out, missing


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--loudness", action="store_true", help="render excerpts, write loudness_report.json")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    piece = tomllib.loads((HERE / "piece.toml").read_text(encoding="utf-8"))
    units = [u["id"] for u in piece["units"]]
    settings = settings_mod.load(HERE / "interpretation.json")
    report = {"units": {}, "problems": []}
    bad = report["problems"]
    for u in units:
        folder = HERE / "units" / u
        ev_file, rep_file = folder / "events.json", folder / "score_report.json"
        if not ev_file.exists() or not rep_file.exists():
            bad.append(f"{u}: no events; run python music/vo.py score {piece['id']}")
            continue
        r = json.loads(rep_file.read_text(encoding="utf-8"))
        c = r["checks"]
        sha = hashlib.sha256(ev_file.read_bytes()).hexdigest()
        events, _meta = load_events(ev_file)
        own, missing = own_problems(events)
        expected = r.get("not_available_yet", {})
        m = c.get("score_vs_source_midi") or {}
        row = {
            "events": r["events"], "length_seconds": r["length_seconds"],
            "source_midi_notes": m.get("midi_notes"), "source_midi_matched": m.get("matched"),
            "source_midi_durations": m.get("durations"),
            "sounding_notes": c["events_vs_score"]["sounding_notes"],
            "sounding_notes_in_events": c["events_vs_score"]["matched"],
            "omitted_on_purpose": c["events_vs_score"]["omitted_on_purpose"],
            "playability_errors": r["playability_errors"],
            "instruments_own_problems": own,
            "instruments_not_available_yet": missing,
            "tempo_worst_error": c["tempo"]["worst_error"],
            "tempo_marks": [{k: x.get(k) for k in ("at", "mark_qpm", "measured_qpm", "error")}
                            for x in c["tempo"]["marks"]],
            "fermatas": c["fermatas"]["count"], "fermatas_ok": sum(1 for f in c["fermatas"]["fermatas"] if f["ok"]),
            "fermata_worst_hold_error_s": c["fermatas"]["worst_hold_error_s"],
            "events_sha256": sha,
        }
        report["units"][u] = row
        if not r["ok"]:
            bad.append(f"{u}: the score report is not ok (see units/{u}/score_report.json)")
        if sha != r["events_sha256"]:
            bad.append(f"{u}: events.json is not the one score_report.json describes; run the score step")
        if own and "not_run" not in own:
            bad.append(f"{u}: instruments reject events: {own}")
        if set(missing) != set(expected):                   # an id nobody announced, or one that has arrived
            bad.append(f"{u}: instruments missing {missing}, but interpretation.json expects {expected} to be "
                       "missing: correct the part's instrument, or drop its until_available and run the score step")
        src = (f"MIDI {row['source_midi_matched']}/{row['source_midi_notes']}" if m else "no source MIDI "
               "(source_comparison.json is this importer's proof)")
        print(f"{u}: {src}, events hold "
              f"{row['sounding_notes_in_events']}+{row['omitted_on_purpose']} of {row['sounding_notes']} sounding "
              f"notes, playability errors {row['playability_errors']}, instruments' own check "
              f"{'not run' if 'not_run' in own else ('clean' if not own else 'FAILED')}, tempo worst "
              f"{row['tempo_worst_error'] * 100:.2f} %, fermatas {row['fermatas_ok']}/{row['fermatas']}"
              + (f"; not available yet: {', '.join(sorted(set(missing.values())))}" if missing else ""))

    cmp_file = HERE / "source_comparison.json"              # compare_sources.py: the MusicXML importer's proof
    if any(not report["units"].get(u, {}).get("source_midi_notes") for u in units):
        if cmp_file.exists():
            sc = json.loads(cmp_file.read_text(encoding="utf-8"))
            vt = sc["vector_truth"]
            report["source_comparison"] = {
                "movements_1_2_against_mutopia": {
                    u: {k: v[k] for k in ("sounding_notes_compared", "identical", "identical_share", "differences",
                                          "who_is_right", "importer_not_understood")}
                    for u, v in sc["movements_1_2_against_mutopia"].items()},
                "vector_truth": {k: vt[k] for k in ("truth", "movement", "bars", "staves", "staff_bars", "note_heads",
                                                    "staff_bars_that_differ", "ok")},
                "bars_to_proofread": {u: v["count"] for u, v in sc["bars_to_proofread"].items()}}
            print(f"MusicXML source: III bars {vt['bars'][0]}-{vt['bars'][1]} against the engraving's vector data: "
                  f"{vt['staff_bars_that_differ']} of {vt['staff_bars']} staff-bars differ ({vt['note_heads']} note "
                  "heads); I-II against the Mutopia import: "
                  + ", ".join(f"{u} {v['identical']}/{v['sounding_notes_compared']} identical"
                              for u, v in sc["movements_1_2_against_mutopia"].items()))
            if not vt["ok"]:
                bad.append("the MusicXML import differs from the engraving's vector data (source_comparison.json)")
        else:
            bad.append("no source_comparison.json; run python music/pieces/beethoven-5/compare_sources.py")

    lfile = HERE / "loudness_report.json"
    if a.loudness and not bad:
        from perform.loudness import excerpt_loudness
        lr = excerpt_loudness(HERE, [u for u in units if u in LOUDNESS_UNITS], settings, workers=a.workers)
        lfile.write_text(json.dumps(lr, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    if lfile.exists():
        lr = json.loads(lfile.read_text(encoding="utf-8"))
        measured = [u for u in units if u in lr["events_sha256"]]
        current = all(lr["events_sha256"].get(u) == report["units"].get(u, {}).get("events_sha256") for u in measured)
        report["loudness"] = {"excerpts": lr["excerpts"], "spearman_all_parts": lr["spearman_all_parts"],
                              "spearman_by_part": {k: v["spearman"] for k, v in lr["parts"].items()},
                              "ok": lr["ok"], "made_from_these_events": current, "units": measured,
                              "units_not_measured": [u for u in units if u not in measured]}
        print(f"loudness vs marked dynamics: Spearman {lr['spearman_all_parts']} over {lr['excerpts']} rendered "
              f"excerpts; lowest part {min((v['spearman'] or 0) for v in lr['parts'].values())}; "
              f"{'ok' if lr['ok'] else 'NOT OK'}" + ("" if current else "  (STALE: made from other events; "
                                                     "re-run with --loudness)")
              + (f"; measured for {', '.join(measured)} only" if len(measured) < len(units) else ""))
        if not lr["ok"]:
            bad.append("loudness does not follow the marked dynamics (loudness_report.json)")
    else:
        report["loudness"] = None
        print("loudness vs marked dynamics: not measured yet (run with --loudness)")
    report["ok"] = not bad
    (HERE / "check_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n",
                                            encoding="utf-8", newline="\n")
    for b in bad:
        print("FAILED:", b)
    print("check: ok" if not bad else f"check: {len(bad)} problems")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
