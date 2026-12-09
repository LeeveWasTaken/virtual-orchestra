"""Measurements of a Performance against its score: does what was written out say what the score says?

note_match      every sounding note of the score is accounted for by events with the same pitch, onset and
                duration in score time (the events' nominal spans, before gate and humanize). Together with the
                score's own match against the source MIDI (perform.verify) this is the chain
                source MIDI == score  and  score (after errata, minus listed omissions) == events.
tempo_check     the tempo MEASURED from the events' onsets (seconds against score position), per tempo mark
fermata_check   every fermata: how long the held notes really sound, and the silence after them
"""
from __future__ import annotations

from collections import defaultdict
from fractions import Fraction

import numpy as np

from .interpret import Performance
from .score import Score


def note_match(score: Score, perf: Performance) -> dict:
    """score: the score the performance was made from (errata applied)."""
    by_head = defaultdict(list)
    for row, ev in zip(perf.rows, perf.events):
        by_head[(row["part"], row["key"].split("~")[0].split("@")[0])].append((row, ev))
    heads_in_src = defaultdict(list)                # chains merged into another event (a unison): head -> rows
    for row, ev in zip(perf.rows, perf.events):
        heads_in_src[row["part"]].append(row)
    omitted = {(pid, o["note"]) for pid, p in perf.report["parts"].items() for o in p.get("omitted", [])}
    problems = []
    total = matched = merged = 0
    per_part = {}
    for part in score.parts:
        src_index = defaultdict(list)
        for row in heads_in_src[part.id]:
            for i in row["src"]:
                src_index[i].append(row)
        n_part = ok_part = 0
        for chain in part.chains():
            head = chain[0]
            total += 1
            n_part += 1
            if (part.id, head.id) in omitted:
                continue
            q0, q1 = head.start, chain[-1].end
            rows = [r for r, _ in by_head.get((part.id, head.id), [])]
            if not rows:
                rows = [r for r in src_index.get(head.id, [])]       # merged into its unison partner
                if rows:
                    merged += 1
            if not rows:
                problems.append(f"{head.id} {score.where(q0)}: no event")
                continue
            if any(r["score_pitch"] != head.sounding for r in rows):
                problems.append(f"{head.id} {score.where(q0)}: pitch {rows[0]['score_pitch']} != {head.sounding}")
                continue
            copies = defaultdict(list)
            for r in rows:
                copies["@" in r["key"]].append(r)
            good = True
            for rs in copies.values():
                if rs[0]["role"] in ("trill", "grace", "chord_low"):
                    spans_ok = all(Fraction(r["q0"]) == q0 and Fraction(r["q1"]) == q1 for r in rs)
                else:                                                # a note, or strokes that tile the span
                    rs = sorted(rs, key=lambda r: Fraction(r["q0"]))
                    spans_ok = (Fraction(rs[0]["q0"]) == q0 and Fraction(rs[-1]["q1"]) == q1 and
                                all(Fraction(a["q1"]) == Fraction(b["q0"]) for a, b in zip(rs, rs[1:])))
                good &= spans_ok
            if not good:
                problems.append(f"{head.id} {score.where(q0)}: events do not cover {q0}..{q1} exactly")
                continue
            matched += 1
            ok_part += 1
        per_part[part.id] = {"sounding_notes": n_part, "matched": ok_part}
    n_omitted = len(omitted)
    return {"sounding_notes": total, "matched": matched, "of_which_merged_unisons": merged,
            "omitted_on_purpose": n_omitted, "unaccounted": total - matched - n_omitted,
            "ok": total - matched - n_omitted == 0 and not problems, "problems": problems[:40], "parts": per_part}


def _onsets(perf: Performance) -> tuple[np.ndarray, np.ndarray]:
    """(score position, mean onset seconds) of every distinct on-the-beat onset, all parts together."""
    acc = defaultdict(list)
    for row, ev in zip(perf.rows, perf.events):
        if row["role"] in ("note", "stroke"):
            acc[Fraction(row["q0"])].append(ev.start)
    qs = sorted(acc)
    return np.asarray([float(q) for q in qs]), np.asarray([float(np.mean(acc[q])) for q in qs])


def tempo_check(score: Score, perf: Performance, tolerance: float = 0.02) -> dict:
    """Tempo from the onsets. A tempo mark's region is cut at every fermata, pause and skipped span; inside each
    undisturbed stretch the slope of onset time against score position is the tempo."""
    tm = perf.tempo
    q, t = _onsets(perf)
    marks = sorted(tm.events)
    end = float(score.length)
    cuts = sorted({s[0] for s in tm.stretches} | {s[1] for s in tm.stretches} | {p[0] for p in tm.pauses})
    disturbed = [(a, b) for a, b, _ in tm.stretches]
    out = []
    for i, (q0, qpm, ramp) in enumerate(marks):
        q1 = marks[i + 1][0] if i + 1 < len(marks) else end
        if ramp or q1 - q0 < 0.5:                 # a ramp, or the sliver that ends one
            continue
        edges = [q0, *[c for c in cuts if q0 < c < q1], q1]
        seg_rows, num, den = [], 0.0, 0.0
        for a, b in zip(edges, edges[1:]):
            if any(x <= a + 1e-9 and b <= y + 1e-9 for x, y in disturbed):
                continue
            m = (q >= a - 1e-9) & (q < b - 1e-9)
            if m.sum() < 3 or q[m][-1] - q[m][0] < 1.0:
                continue
            slope = float(np.polyfit(q[m], t[m], 1)[0])
            span = float(q[m][-1] - q[m][0])
            num += slope * span
            den += span
            seg_rows.append({"from_qn": round(float(q[m][0]), 3), "span_qn": round(span, 3),
                             "qpm": round(60.0 / slope, 3), "error": round(60.0 / slope / qpm - 1.0, 5)})
        if den == 0:
            out.append({"at": score.where(Fraction(q0).limit_denominator(64)), "mark_qpm": round(qpm, 3),
                        "measured_qpm": None, "note": "no undisturbed stretch with three onsets"})
            continue
        measured = 60.0 / (num / den)
        worst = max(seg_rows, key=lambda r: abs(r["error"]))
        out.append({"at": score.where(Fraction(q0).limit_denominator(64)), "mark_qpm": round(qpm, 3),
                    "measured_qpm": round(measured, 3), "error": round(measured / qpm - 1.0, 5),
                    "measured_over_qn": round(den, 2), "stretches": len(seg_rows), "worst_stretch": worst,
                    "ok": abs(measured / qpm - 1.0) <= tolerance})
    judged = [r for r in out if r.get("measured_qpm") is not None]
    return {"tolerance": tolerance, "marks": out,
            "worst_error": round(max((abs(r["error"]) for r in judged), default=0.0), 5),
            "ok": bool(judged) and all(r["ok"] for r in judged)}


def fermata_check(score: Score, perf: Performance, tol_s: float = 0.035, tol_rel: float = 0.03) -> dict:
    """Each fermata: the held notes (those ending at its end and sounding since before or at the held value's
    start) last factor x the written length from where that value begins; the next onset comes pause_s later.
    "Written length" is taken at the tempo in force, a ritardando included (the tempo map without its holds).
    A hold over silence is measured from the onset before it to the onset after it."""
    from core.timemap import TempoMap
    tm = perf.tempo
    plain = TempoMap(events=list(tm.events))        # the same tempi and ramps, no holds, no pauses

    def written(q0, q1) -> float:
        return plain.seconds(float(q1)) - plain.seconds(float(q0))

    ends = defaultdict(list)                        # end qn -> (start qn, sounding start s, sounding end s)
    trills: dict[tuple, list] = {}
    for row, ev in zip(perf.rows, perf.events):
        if row["role"] in ("note", "stroke"):
            ends[Fraction(row["q1"])].append((Fraction(row["q0"]), ev.start, ev.end))
        elif row["role"] == "trill":                # a written-out trill is ONE held note: its first to its last
            k = (row["part"], row["src"][0], "@" in row["key"])
            a = trills.setdefault(k, [Fraction(row["q0"]), Fraction(row["q1"]), ev.start, ev.end])
            a[2], a[3] = min(a[2], ev.start), max(a[3], ev.end)
    for q0, q1, start, end in trills.values():
        ends[q1].append((q0, start, end))
    starts = sorted((ev.start, Fraction(row["q0"])) for row, ev in zip(perf.rows, perf.events)
                    if row["role"] in ("note", "stroke"))
    by_q = defaultdict(list)
    for t_, q in starts:
        by_q[q].append(t_)
    onset_qs = sorted(by_q)
    out = []
    for f in perf.report["time"]["fermatas"]:
        held_from = Fraction(f["held_from_qn"]).limit_denominator(1024)
        end_q = Fraction(f["end_qn"]).limit_denominator(1024)
        expected = f["factor"] * written(held_from, end_q)
        held = [x for x in ends.get(end_q, []) if x[0] <= held_from]
        row = {"at": f["at"], "written_qn": f["written_qn"], "factor": f["factor"],
               "expected_hold_s": round(expected, 4), "expected_pause_s": f["pause_s"], "held_notes": len(held)}
        if not held:                                # a hold over silence: onset before it -> onset after it
            before = [q for q in onset_qs if q < held_from]
            after = [q for q in onset_qs if q >= end_q]
            if not before or not after:
                row.update({"ok": True, "note": "a hold over silence at the edge of the unit: nothing to measure"})
                out.append(row)
                continue
            qa, qb = before[-1], after[0]
            want = written(qa, held_from) + expected + f["pause_s"] + written(end_q, qb)
            got = float(np.mean(by_q[qb])) - float(np.mean(by_q[qa]))
            row.update({"silent": True, "measured_from": score.where(qa), "measured_to": score.where(qb),
                        "expected_span_s": round(want, 4), "measured_span_s": round(got, 4),
                        "hold_error_s": round(got - want, 4), "ok": bool(abs(got - want) <= max(tol_s, tol_rel * want))})
            out.append(row)
            continue
        holds, last_end = [], 0.0
        for q0, start, end in held:
            holds.append(end - start - written(q0, held_from))       # less the tied part before the held value
            last_end = max(last_end, end)
        measured = float(np.mean(holds))
        nxt = next((t_ for t_, q in starts if q >= end_q), None)
        gap = None if nxt is None else nxt - last_end
        row.update({"measured_hold_s": round(measured, 4), "hold_error_s": round(measured - expected, 4),
                    "measured_gap_s": None if gap is None else round(gap, 4)})
        ok = abs(measured - expected) <= max(tol_s, tol_rel * expected)
        if gap is not None:
            ok &= gap >= f["pause_s"] - tol_s
        row["ok"] = bool(ok)
        out.append(row)
    return {"fermatas": out, "count": len(out), "ok": all(r["ok"] for r in out),
            "worst_hold_error_s": round(max((abs(r.get("hold_error_s", 0.0)) for r in out), default=0.0), 4)}
