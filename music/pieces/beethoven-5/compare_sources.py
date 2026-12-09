"""Beethoven 5: the two sources against each other, and the MusicXML source against itself.

    python music/pieces/beethoven-5/compare_sources.py          writes source_comparison.json next to this file

1. The MusicXML importer's proof. The MuseScore file also holds movements I and II; they are imported with the
   MusicXML importer and compared, note by note, with the Mutopia import (which is verified against two MIDI
   files): pitch, onset and sounding length per part and per player. Mutopia's two-player staves are split into
   their players by the interpreter's own rule, so the comparison also tests that rule against an edition that
   writes every player on a staff of his own. Every difference is listed with what can be said about it.
2. Movement III, bars 1-65, against the vector truth of spike S6 (written pitches and note heads read from the
   glyphs of the edition's own PDF): that the file is read as it is printed.
3. Bars of III and IV that look wrong: where two lines move in unison or octaves except for a note a step apart,
   and what the importer could not place. For a later proofreading against a public-domain edition.

Nothing here changes a score or an event; the built events of I and II stay Mutopia's.
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))                      # music/

from perform import verify  # noqa: E402
from perform.importers import musicxml  # noqa: E402
from perform.score import Score  # noqa: E402

NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
HEAD = {"1": "whole", "2": "half"}
STEP = {"C": "c", "D": "d", "E": "e", "F": "f", "G": "g", "A": "a", "B": "b"}


def name(p: int) -> str:
    return f"{NAMES[p % 12]}{p // 12 - 1}"


def known_errata(interp: dict, unit: str) -> list[dict]:
    """Differences the Mutopia errata already explain: MuseScore agrees with the correction."""
    out = []
    for e in interp["units"].get(unit, {}).get("errata", []):
        if "tie" in e:
            part, _f, line, _c = e["tie"][0].split(":")[:4]
            out.append({"part": part, "erratum": e, "kinds": ("length", "only_mutopia")})
        elif "pitch" in e:
            out.append({"part": e["note"].split(":")[0], "erratum": e, "kinds": ("pitch",)})
    return out


def compare_unit(unit: str, cfg: dict, interp: dict, parts_cfg: list[dict]) -> dict:
    mut = Score.load(HERE / "units" / unit / "score.json")
    ids = {p.id for p in mut.parts}
    spec = cfg["units"][unit]
    ms = musicxml.read_score(HERE / cfg["file"], [c for c in parts_cfg if c["id"] in ids], *spec["measures"])
    cmp_ = verify.compare_scores(mut, ms, bar_shift_b=spec["bar_shift"], names=("mutopia", "musescore"))
    verify.judge(mut, ms, cmp_, bar_shift_b=spec["bar_shift"], names=("mutopia", "musescore"))
    # the errata of interpretation.json: located by the bar of the note they name
    by = {n.id: (p.id, n) for p in mut.parts for n in p.notes}
    for e in interp["units"].get(unit, {}).get("errata", []):
        nid = e["tie"][0] if "tie" in e else e.get("note")
        if nid not in by:
            continue
        part, n = by[nid]
        bars = {n.source_bar, n.source_bar + 1} if "tie" in e else {n.source_bar}
        for d in cmp_["listing"]:
            ref = d["mutopia"] or d["musescore"]
            if d["part"] == part and ref["bar"] in bars and d["kind"] != "players":
                d["right"] = "musescore"
                d["evidence"] = "a Mutopia erratum already corrected in interpretation.json: " + e["why"]
    for d in cmp_["listing"]:
        for k in ("mutopia", "musescore"):
            if d[k]:
                d[k]["name"] = name(d[k]["pitch"])
    verdicts = Counter(d["right"] for d in cmp_["listing"])
    by_kind = defaultdict(Counter)
    for d in cmp_["listing"]:
        by_kind[d["kind"]][d["right"]] += 1
    return {
        "measures": spec["measures"], "notes": {"mutopia": mut.note_count(), "musescore": ms.note_count()},
        "bars_played": {"mutopia": len(mut.bars), "musescore": len(ms.bars)},
        "length_qn": {"mutopia": str(mut.length), "musescore": str(ms.length)},
        "importer_not_understood": ms.diagnostics["not_understood"],
        "sounding_notes_compared": cmp_["notes_compared"], "identical": cmp_["identical"],
        "identical_share": round(cmp_["identical"] / cmp_["notes_compared"], 4),
        "differences": cmp_["differences"], "who_is_right": dict(verdicts),
        "who_is_right_by_kind": {k: dict(v) for k, v in sorted(by_kind.items())},
        "a2_rule": verify.a2_rule_check(mut, ms, spec["bar_shift"]),
        "parts": cmp_["parts"], "listing": cmp_["listing"],
    }


def truth_check(cfg: dict, parts_cfg: list[dict]) -> dict:
    """The file as read against the glyphs of its own PDF (spike S6): chords of written pitches and note heads per
    staff and bar, in order."""
    tr = cfg["truth"]
    truth = json.loads((HERE / tr["file"]).resolve().read_text(encoding="utf-8"))
    first = tr["first_measure"]
    last = first + max(b["bar"] for b in truth["bars"]) - 1
    score = musicxml.read_score(HERE / cfg["file"], parts_cfg, first, last)
    by_src = defaultdict(lambda: defaultdict(list))        # source part -> file measure -> notes
    for p in score.parts:
        for n in p.notes:
            _part, src, fi, _k = n.id.split("/")[0].split(":")
            by_src[src][int(fi)].append(n)
    staff_bars = heads = wrong_heads = 0
    bad = []
    for b in truth["bars"]:
        fi = first + b["bar"] - 1
        for label, want in b["parts"].items():
            src = tr["parts"][label]
            staff_bars += 1
            notes = [n for n in by_src[src].get(fi, []) if not n.grace]
            chords = defaultdict(list)
            for n in notes:
                chords[n.onset].append(n)
            got_midi = [sorted(n.written.midi for n in chords[q]) for q in sorted(chords)]
            got_heads = [sorted(HEAD.get(n.notated.rstrip(".").split("*")[0], "black")
                                + "." * (len(n.notated.split("*")[0]) - len(n.notated.split("*")[0].rstrip(".")))
                                for n in chords[q]) for q in sorted(chords)]
            want_midi = [sorted(c) for c in want["midi"]]
            want_heads = [sorted(c) for c in want["heads"]]
            n_heads = sum(len(c) for c in want_midi)
            heads += n_heads
            graces = sum(1 for n in by_src[src].get(fi, []) if n.grace)
            if got_midi != want_midi or got_heads != want_heads or graces != want.get("graces", 0):
                wrong = sum(1 for x, y in zip(sum(got_midi, []), sum(want_midi, [])) if x != y) \
                    + abs(sum(len(c) for c in got_midi) - n_heads)
                wrong_heads += max(wrong, 1)
                bad.append({"bar": b["bar"], "staff": label, "page": b["page"], "file_measure": fi,
                            "truth": {"midi": want_midi, "heads": want_heads, "graces": want.get("graces", 0)},
                            "read": {"midi": got_midi, "heads": got_heads, "graces": graces}})
    return {"truth": Path(tr["file"]).name, "movement": "III", "bars": [truth["bars"][0]["bar"], truth["bars"][-1]["bar"]],
            "staves": len(tr["parts"]), "staff_bars": staff_bars, "note_heads": heads,
            "staff_bars_that_differ": len(bad), "differences": bad, "ok": not bad}


def suspects(unit: str, interp: dict) -> dict:
    """Places to proofread in a unit that has no second source. They are found in the score as the file has it;
    `corrected_by_erratum` says which of them interpretation.json corrects when the unit is played."""
    score = Score.load(HERE / "units" / unit / "score.json")
    corrected = {e["note"] for e in interp.get("units", {}).get(unit, {}).get("errata", []) if "note" in e}
    rep = json.loads((HERE / "units" / unit / "import_report.json").read_text(encoding="utf-8"))
    out = verify.doubling_outliers(score)
    for d in out:
        d["pitch_by_line"] = {k: name(v) for k, v in d["pitch_by_line"].items()}
    first_pass = [d for d in out if ", pass 2" not in d["where"]]
    spelled = [d for d in verify.odd_spellings(score) if ", pass 2" not in d["where"]]
    for d in spelled:
        d["corrected_by_erratum"] = d["note"] in corrected
    alone = verify.alone_without(score, "cellos", "basses")
    alone["runs"] = [r for r in alone["runs"] if ", pass 2" not in r["from"]]
    return {
        "about": "places to look at, not verdicts",
        "a_spelling_no_other_line_confirms": spelled,
        "a_note_a_step_from_the_line_it_doubles": first_pass,
        "count": len(first_pass) + len(spelled),
        "cellos_play_and_basses_rest": alone["runs"],
        "cello_notes_the_basses_double": {k: alone[k] for k in ("notes", "doubled", "doubled_share")},
        "measures_not_as_long_as_their_time_signature": rep["measures"]["irregular"],
        "importer_not_understood": rep["not_understood"],
        "jump_signs": rep["jumps_not_taken"],
        "key_signatures": [{"at": score.where(k.at), "fifths": k.fifths} for k in score.part("flutes").keys],
    }


def main() -> int:
    icfg = json.loads((HERE / "import.json").read_text(encoding="utf-8"))
    interp = json.loads((HERE / "interpretation.json").read_text(encoding="utf-8"))
    cfg = icfg["source_check"]
    parts_cfg = icfg["units"][cfg["parts_from"]]["parts"]
    out = {"about": __doc__.strip().split("\n")[0], "file": cfg["file"], "movements_1_2_against_mutopia": {}}
    for unit in cfg["units"]:
        r = compare_unit(unit, cfg, interp, parts_cfg)
        out["movements_1_2_against_mutopia"][unit] = r
        print(f"{unit}: {r['identical']} of {r['sounding_notes_compared']} sounding notes identical "
              f"({100 * r['identical_share']:.1f} %); differences {r['differences']}; right: {r['who_is_right']}")
        print(f"   a2 rule (a single line on a two-player staff = both players): {r['a2_rule']}")
    out["vector_truth"] = truth_check(cfg, parts_cfg)
    t = out["vector_truth"]
    print(f"vector truth (III bars {t['bars'][0]}-{t['bars'][1]}, {t['staves']} staves): {t['staff_bars']} staff-bars, "
          f"{t['note_heads']} note heads, {t['staff_bars_that_differ']} staff-bars differ")
    out["bars_to_proofread"] = {"mvt3-4": suspects("mvt3-4", interp)}
    print(f"suspect places in III-IV: {out['bars_to_proofread']['mvt3-4']['count']}")

    def one(x) -> str:
        return json.dumps(x, ensure_ascii=False, separators=(", ", ": "))

    # a readable file: one difference per line
    lines = ["{", f' "about": {one(out["about"])},', f' "file": {one(out["file"])},',
             ' "movements_1_2_against_mutopia": {']
    units = list(out["movements_1_2_against_mutopia"].items())
    for ui, (u, r) in enumerate(units):
        lines.append(f'  {one(u)}: {{')
        for k, v in r.items():
            if k == "listing":
                lines.append('   "listing": [')
                lines += [f'    {one(d)}' + ("," if i < len(v) - 1 else "") for i, d in enumerate(v)]
                lines.append("   ]")
            elif k == "parts":
                lines.append('   "parts": {')
                items = list(v.items())
                lines += [f'    {one(a)}: {one(b)}' + ("," if i < len(items) - 1 else "") for i, (a, b) in enumerate(items)]
                lines.append("   },")
            else:
                lines.append(f'   {one(k)}: {one(v)},')
        lines.append("  }" + ("," if ui < len(units) - 1 else ""))
    lines.append(" },")
    t = out["vector_truth"]
    lines.append(' "vector_truth": {')
    for k, v in t.items():
        if k == "differences":
            lines.append('  "differences": [' + ("" if v else "],"))
            if v:
                lines += [f'   {one(d)}' + ("," if i < len(v) - 1 else "") for i, d in enumerate(v)]
                lines.append("  ],")
        else:
            lines.append(f'  {one(k)}: {one(v)}' + ("," if k != "ok" else ""))
    lines.append(" },")
    s = out["bars_to_proofread"]["mvt3-4"]
    lines.append(' "bars_to_proofread": {"mvt3-4": {')
    keys = list(s)
    for ki, k in enumerate(keys):
        v = s[k]
        tail = "," if ki < len(keys) - 1 else ""
        if isinstance(v, list) and v and isinstance(v[0], dict):
            lines.append(f'  {one(k)}: [')
            lines += [f'   {one(d)}' + ("," if i < len(v) - 1 else "") for i, d in enumerate(v)]
            lines.append("  ]" + tail)
        else:
            lines.append(f'  {one(k)}: {one(v)}' + tail)
    lines.append(" }}")
    lines.append("}")
    text = "\n".join(lines) + "\n"
    json.loads(text)
    (HERE / "source_comparison.json").write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
