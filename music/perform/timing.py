"""Score time -> clock time: the TempoMap and MetreMap (core.timemap) of one unit, from the score and the
interpretation.

Tempo     the interpretation's list (metronome marks by printed bar; an entry may ramp to the next one). Every
          tempo TEXT of the score ("Adagio", "più moto", "Tempo I.") must be answered by an entry at its bar that
          names it, or by a rule (Tempo I: back to the opening tempo; a tempo: back to the tempo before the
          ritardando; rit. / rall. / accel., "poco" or not: a ramp over the word's dashes, or to the next
          entry). Anything else is reported as unhandled, never guessed.
Fermatas  held by every part, because the hold is in the time map: the held note lasts `factor` times its written
          length, then `pause_s` of air (a caesura) before the next note. When parts carry the sign on values of
          different length (I, bar 21: violin I holds a half note, everyone else has a quarter rest under the
          sign), only the span they share is stretched, by as much as makes the longest held value last
          factor x its length: the short chord before it stays short.
Skips     spans no voice notates (the source's padding after the oboe cadenza) take no time.
"""
from __future__ import annotations

from fractions import Fraction

from core.timemap import MetreMap, TempoMap, default_beat_qn

from .score import Score

UNITS = {"whole": 4.0, "half": 2.0, "dotted half": 3.0, "quarter": 1.0, "dotted quarter": 1.5, "eighth": 0.5,
         "dotted eighth": 0.75, "sixteenth": 0.25}
RAMP_TEXTS = ("rit", "rall", "accel", "string")
SKIP_FACTOR = 1e-6           # a skipped span is stretched to (almost) nothing, so score positions stay valid


def unit_qn(u) -> float:
    return UNITS[u] if isinstance(u, str) else float(u)


def positions(score: Score, entry: dict) -> list[Fraction]:
    """Where an entry {bar, [movement], [pass], [offset_qn]} applies: every bar of the unit that plays that printed
    bar (of that movement, when the unit has several)."""
    bars = score.bars_of_source(int(entry["bar"]), entry.get("pass"), entry.get("movement"))
    if not bars:
        raise ValueError(f"the interpretation names a bar the unit does not have: {entry}")
    return [b.start + Fraction(str(entry.get("offset_qn", 0))) for b in bars]


def metre_map(score: Score) -> MetreMap:
    """The score's bar map as a MetreMap; a bar of irregular length (a cadenza) becomes its own signature."""
    bars = score.bars
    pickup = float(bars[0].length) if bars[0].pickup else 0.0
    changes: list[tuple[int, int, int]] = []
    beat: dict[int, float] = {}
    last = None
    nominal_beat = 1.0
    for i, b in enumerate(bars):
        if b.pickup:
            continue
        num, den = (int(x) for x in b.time.split("/"))
        if b.length != Fraction(num * 4, den) and i < len(bars) - 1:
            d = den
            while (b.length * d / 4).denominator != 1:
                d *= 2
            sig = (int(b.length * d / 4), d)
            beat[b.number] = nominal_beat                  # still counted in the surrounding metre's beats
            beat[b.number + 1] = nominal_beat
        else:
            sig = (num, den)
            nominal_beat = default_beat_qn(num, den)
        if sig != last:
            changes.append((b.number, sig[0], sig[1]))
            last = sig
    m = MetreMap(changes or [(1, 4, 4)], pickup, beat)
    made = m.bars(float(score.length))
    for a, b in zip(made, bars):
        if a.n != b.number or abs(a.qn - float(b.start)) > 1e-9:
            raise ValueError(f"metre map does not reproduce the score's bars at bar {b.number}")
    return m


def tempo_map(score: Score, unit: dict, settings: dict) -> tuple[TempoMap, dict]:
    """(TempoMap, report). unit: the interpretation's section for this unit; settings: the merged interpretation."""
    report = {"tempo": [], "tempo_texts": [], "unhandled_tempo_texts": [], "ritardandi": [], "fermatas": [],
              "skipped": []}
    entries = []
    for e in unit.get("tempo", []):
        for q in positions(score, e):
            entries.append((q, e))
    entries.sort(key=lambda x: x[0])
    if not entries or entries[0][0] != 0:
        raise ValueError("the interpretation needs a tempo at the first bar of the unit")
    tm = TempoMap()
    opening = entries[0][1]
    opening_qpm = float(opening["bpm"]) * unit_qn(opening.get("unit", "quarter"))

    # tempo texts: each must be named by an entry at its bar, or be a rule
    events: dict[Fraction, tuple] = {}                     # qn -> (qpm | "ramp" | "a tempo", ramp?, why, until)
    named = {(q, e.get("text", "").lower()) for q, e in entries if e.get("text")}
    for q, e in entries:
        qpm = float(e["bpm"]) * unit_qn(e.get("unit", "quarter"))
        events[q] = (qpm, bool(e.get("ramp")), e.get("why", e.get("text", "")), None)
    rit = settings["tempo_rules"]

    def ramp_factor(low: str) -> float:
        if any(w in low for w in ("accel", "string")):
            return rit["accel_to"]
        return rit["poco_rit_to"] if "poco" in low else rit["rit_to"]

    for t in score.tempo_texts:
        q, text = t["at"], t["text"]
        low = text.lower().rstrip(".").strip()
        bar_start = score.bar_at(q).start
        hit = [k for k in named if k[1] == text.lower() and score.bar_at(k[0]).start == bar_start]
        if hit:
            how = "interpretation entry"
        elif q == 0 or (t["rep"] and t["rep"] > 1 and q == score.repeats[0]["start"] + score.repeats[0]["length"]
                        and text == score.tempo_texts[0]["text"]):
            how = "the opening tempo"
            events.setdefault(q, (opening_qpm, False, text, None))
        elif low.startswith(("tempo i", "tempo primo")):
            how = "rule: back to the opening tempo"
            events[q] = (opening_qpm, False, text, None)
        elif low.startswith("a tempo"):
            how = "rule: back to the tempo before the ritardando"
            events[q] = ("a tempo", False, text, None)
        elif any(w in low for w in RAMP_TEXTS):
            how = f"rule: ramp to x{ramp_factor(low)} " + ("over its dashes" if t.get("until") is not None
                                                           else "by the next tempo entry")
            events[q] = ("ramp", True, text, t.get("until"))
        else:
            how = "UNHANDLED"
            report["unhandled_tempo_texts"].append({"text": text, "at": score.where(q), "scope": t["scope"]})
        report["tempo_texts"].append({"text": text, "at": score.where(q), "scope": t["scope"], "handled_by": how})

    qs = sorted(events)
    cur = opening_qpm
    for i, q in enumerate(qs):
        qpm, ramp, why, until = events[q]
        if qpm == "ramp":                                     # a rit./accel. text: ramp from the current tempo
            factor = ramp_factor(why.lower())
            nxt = qs[i + 1] if i + 1 < len(qs) else min(score.length, q + rit["ramp_default_qn"])
            if until is not None and q < until < nxt:
                nxt = until
            tm.tempo(float(q), cur, 1.0, ramp=True)
            eps = Fraction(1, 64)
            tm.tempo(float(nxt - eps), cur * factor, 1.0, ramp=False)
            report["tempo"].append({"at": score.where(q), "qn": float(q), "qpm": round(cur, 3),
                                    "ramp_to_qpm": round(cur * factor, 3), "until": score.where(nxt),
                                    "until_qn": float(nxt), "why": why})
            report["ritardandi"].append({"text": why, "from": score.where(q), "to": score.where(nxt),
                                         "qn": float(nxt - q), "qpm_from": round(cur, 3),
                                         "qpm_to": round(cur * factor, 3)})
            if nxt not in events:
                tm.tempo(float(nxt), cur, 1.0)
            continue
        if qpm == "a tempo":
            qpm = cur
        tm.tempo(float(q), qpm, 1.0, ramp=ramp)
        report["tempo"].append({"at": score.where(q), "qn": float(q), "qpm": round(qpm, 3), "ramp": ramp, "why": why})
        if ramp:
            nxt_q = qs[i + 1] if i + 1 < len(qs) else None
            report["ritardandi"].append({"text": why, "from": score.where(q),
                                         "to": score.where(nxt_q) if nxt_q is not None else "the end",
                                         "qpm_from": round(qpm, 3),
                                         "qpm_to": round(events[nxt_q][0], 3) if nxt_q is not None
                                         and isinstance(events[nxt_q][0], float) else None})
        cur = qpm

    # fermatas
    fcfg = settings["fermata"]
    overrides = unit.get("fermatas", [])
    for f in score.fermatas:
        o = next((x for x in overrides if int(x["bar"]) == f.source_bar and x.get("pass") in (None, f.rep)
                  and x.get("movement") in (None, score.bar_at(f.start).movement)
                  and (x.get("part") is None or x["part"] in f.parts)
                  and (x.get("parts_max") is None or len(f.parts) <= x["parts_max"])), {})
        factor = float(o.get("factor", fcfg["factor"]))
        pause = float(o.get("pause_s", fcfg["pause_s"]))
        notes = [s for s in f.signs if s["on"] == "note"] or f.signs
        # (a sign whose note sounds on past the hold counts up to the hold's end)
        longest = max(min(s["at"] + s["length"], f.end) - s["at"] for s in notes)
        held_from = f.end - longest                           # where the longest held value begins
        shared_from = max(s["at"] for s in f.signs)           # from here on every sign is in force
        shared = f.end - shared_from
        if not any(s["on"] == "note" for s in f.signs):
            longest = shared                                  # a hold over silence: the rest every part shares
            held_from = shared_from
        k = float((factor * longest - (longest - shared)) / shared)
        tm.stretch(float(shared_from), float(f.end), k)
        if pause > 0:
            tm.pause(float(f.end), pause)
        report["fermatas"].append({
            "at": score.where(held_from), "bar": f.bar, "source_bar": f.source_bar, "pass": f.rep,
            "parts": len(f.parts), "held_from_qn": float(held_from), "end_qn": float(f.end),
            "written_qn": float(longest), "factor": factor, "pause_s": pause,
            "stretched_from_qn": float(shared_from), "stretch": round(k, 6),
            "override": {k_: v for k_, v in o.items() if k_ in ("why",)} or None})

    # spans nobody notates take no time
    if settings.get("unnotated", "skip") == "skip":
        for u in score.unnotated:
            tm.stretch(float(u["start"]), float(u["end"]), SKIP_FACTOR)
            report["skipped"].append({"at": score.where(u["start"]), "qn": float(u["end"] - u["start"])})
    return tm, report


def seconds(tm: TempoMap, q, side: str = "start") -> float:
    return tm.seconds(float(q), side)
