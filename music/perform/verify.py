"""Note match of a Score against MIDI files: the importer's proof that it read every note.

    score_vs_midi(score, "Symphony5_1.mid")   every part of the score against the MIDI track of its staff

Compared exactly, in score time (384 MIDI ticks per quarter note): onset tick and sounding pitch of every note
(ties merged), then the note-off tick. A MIDI channel cannot hold everything a score says, so every difference is
put in a named class, and `unexplained` must be 0:
  unison_collapsed    two voices of one staff strike the same pitch at the same tick (the two players of a wind
                      staff): the score keeps both notes, a MIDI channel holds one
  unison_ended_by_shorter_voice    ... and when their lengths differ, the first note-off ends the shared pitch
  grace_retimed       a grace note: LilyPond's MIDI squeezes a grace group into the end of the previous note, so
                      its onset lies between the notated grace onset and the beat. Paired by pitch in that window
  shortened_before_grace           the note before such a group, shortened by the same amount
  principal_after_grace_shortened  older LilyPond (the edition's published MIDI) also ends the main note early
  staccato_halved     LilyPond 2.20+ plays staccato as min(length / 2, 0.5 s) in its MIDI; older versions (the
                      edition's MIDI) play the written length
The pitch compared is the one the engraving plays: the staff's transposition, without `Part.octave_shift` (the
double bass's octave is instrument knowledge that neither LilyPond nor the MIDI files carry).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

from .importers.smf import read_notes
from .score import Score

TPQ = 384                      # LilyPond's MIDI: ticks per quarter note
SECTIONS = ("lilypond_midi_unfolded", "lilypond_midi_folded", "edition_midi_folded", "edition_midi")


def ticks(q: Fraction) -> int:
    t = q * TPQ
    if t.denominator != 1:
        raise ValueError(f"position {q} qn is not on the MIDI tick grid")
    return int(t)


def midi_by_staff(path: Path, staffs) -> dict[str, list[tuple]]:
    m = read_notes(path)
    if m["division"] != TPQ:
        raise ValueError(f"{path}: {m['division']} ticks per quarter, expected {TPQ}")
    out = {}
    for tr in m["tracks"]:
        staff = tr["name"].split(":")[0]           # "one:" or "one:text" (named after the staff's first voice)
        if staff in staffs:
            out[staff] = sorted((a, b, p) for a, b, _ch, p, _v in tr["notes"])
    return out


def unfold_midi(notes: list[tuple], start: int, length: int) -> list[tuple]:
    """Play [start, start + length) twice, shifting everything after it; notes crossing the end are cut there."""
    out = []
    for a, b, p in notes:
        if a < start:
            out.append((a, b, p))
        elif a < start + length:
            out.append((a, min(b, start + length), p))
            out.append((a + length, b + length, p))
        else:
            out.append((a + length, b + length, p))
    return sorted(out)


def sounding_notes(score: Score) -> dict[str, list[tuple]]:
    """Per staff: (onset tick, end tick, pitch as engraved, articulations of the first note, tick of its beat),
    ties merged. A grace note's onset is its notated one (before the beat)."""
    out = {}
    for p in score.parts:
        res = []
        for chain in p.chains():
            n, last = chain[0], chain[-1]
            res.append((ticks(n.start), ticks(last.end), n.sounding - p.octave_shift, frozenset(n.articulations),
                        ticks(n.onset)))
        out[p.staff] = sorted(res)
    return out


def compare(ours: list[tuple], theirs: list[tuple], where) -> dict:
    """ours: (on, off, pitch, articulations, beat tick); theirs: (on, off, pitch). See the module text."""
    groups = defaultdict(list)
    grace_main = {}
    for on, off, p, arts, main in ours:
        groups[(on, p)].append((off, arts))
        if main != on:
            grace_main[(on, p)] = main
    grace_mains = set(grace_main.values())
    collapsed = {k: (max(o for o, _ in v), frozenset().union(*(a for _, a in v)), min(o for o, _ in v))
                 for k, v in groups.items()}
    unison = sum(len(v) - 1 for v in groups.values())
    th = defaultdict(list)
    for on, off, p in theirs:
        th[(on, p)].append(off)
    only_ours = sorted(k for k in collapsed if k not in th)
    only_theirs = sorted(k for k in th if k not in collapsed)
    grace_retimed = 0
    pool = defaultdict(list)
    for k in only_theirs:
        pool[k[1]].append(k[0])
    still_ours = []
    for k in only_ours:
        main = grace_main.get(k)
        cand = [t for t in pool[k[1]] if main is not None and k[0] <= t < main]
        if cand:
            pool[k[1]].remove(cand[0])
            grace_retimed += 1
        else:
            still_ours.append(k)
    only_ours = still_ours
    only_theirs = sorted((t, p) for p, ts in pool.items() for t in ts)
    dur = Counter()
    unexplained = []
    for k, offs in th.items():
        if k not in collapsed:
            continue
        off, arts, shortest = collapsed[k]
        o = offs[0]
        if o == off:
            dur["equal"] += 1
        elif "staccato" in arts and (o - k[0]) * 2 == (off - k[0]):
            dur["staccato_halved"] += 1
        elif len(groups[k]) > 1 and o == shortest:
            dur["unison_ended_by_shorter_voice"] += 1
        elif o < off and off in grace_mains:
            dur["shortened_before_grace"] += 1
        elif o < off and k[0] in grace_mains:
            dur["principal_after_grace_shortened"] += 1
        else:
            dur["unexplained"] += 1
            unexplained.append({"at": where(Fraction(k[0], TPQ)), "pitch": k[1], "ours_ticks": off - k[0],
                                "midi_ticks": o - k[0], "articulations": sorted(arts)})

    def fmt(lst):
        return [{"at": where(Fraction(t[0], TPQ)), "pitch": t[1]} for t in lst[:12]]

    matched = sum(1 for k in th if k in collapsed) + grace_retimed
    return {"score_notes": len(ours), "midi_notes": len(theirs), "unison_collapsed": unison,
            "midi_same_onset_duplicates": sum(len(v) - 1 for v in th.values()),
            "matched": matched, "grace_retimed": grace_retimed,
            "only_score": len(only_ours), "only_midi": len(only_theirs),
            "only_score_first": fmt(only_ours), "only_midi_first": fmt(only_theirs),
            "durations": dict(dur), "unexplained_durations_first": unexplained[:12]}


def total(rows: dict) -> dict:
    out = {k: sum(r[k] for r in rows.values()) for k in
           ("score_notes", "midi_notes", "unison_collapsed", "midi_same_onset_duplicates", "matched",
            "grace_retimed", "only_score", "only_midi")}
    dur = Counter()
    for r in rows.values():
        dur.update(r["durations"])
    out["durations"] = dict(dur)
    out["unexplained"] = dur.get("unexplained", 0)
    # every MIDI note has a score note and the reverse (unisons aside), and no duration is unexplained
    out["ok"] = (out["only_score"] == 0 and out["only_midi"] == 0 and out["unexplained"] == 0
                 and out["matched"] == out["midi_notes"] and out["score_notes"] - out["unison_collapsed"] == out["matched"])
    return out


def score_vs_midi(score: Score, midi: Path, unfold: bool | None = None) -> dict:
    """Every part against the MIDI track of its staff. unfold: play the MIDI's repeat twice first (default: when
    the score is unfolded and has a repeat, i.e. the MIDI is the printed, folded form)."""
    staffs = [p.staff for p in score.parts]
    theirs = midi_by_staff(Path(midi), staffs)
    ours = sounding_notes(score)
    rep = score.repeats[0] if score.repeats else None
    if unfold is None:
        unfold = bool(score.unfolded and rep)
    rows = {}
    for p in score.parts:
        t = theirs.get(p.staff, [])
        if unfold and rep:
            t = unfold_midi(t, ticks(rep["start"]), ticks(rep["length"]))
        rows[p.id] = compare(ours[p.staff], t, score.where)
    return {"midi": Path(midi).name, "midi_unfolded_here": bool(unfold and rep), "parts": rows, "total": total(rows)}


def repeat_consistency(score: Score) -> dict | str:
    """Pass 2 of an unfolded repeat must be pass 1 shifted, in every part."""
    if not score.repeats:
        return "no repeat in this unit"
    shift = score.repeats[0]["length"]
    bad = {}
    for p in score.parts:
        p1 = Counter((n.onset, n.sounding, n.duration, bool(n.tie_to)) for n in p.notes if n.rep == 1)
        p2 = Counter((n.onset - shift, n.sounding, n.duration, bool(n.tie_to)) for n in p.notes if n.rep == 2)
        if p1 != p2:
            bad[p.id] = {"pass1_only": sum((p1 - p2).values()), "pass2_only": sum((p2 - p1).values())}
    return bad or "pass 2 == pass 1 shifted, every part"


def import_report(unf: Score, fold: Score, built: dict, edition_midi: Path | None) -> dict:
    """Everything the importer can check at import time (LilyPond's MIDIs exist only then)."""
    rep = (unf.repeats or [{"bars": 0}])[0]
    report = {
        "lilypond": built["lilypond"],
        "parts": [{"id": p.id, "staff": p.staff, "source_names": p.source_names, "transposition": p.transposition,
                   "octave_shift": p.octave_shift, "notes": len(p.notes),
                   "notes_folded": len(fold.part(p.id).notes), "voice_contexts": len(p.voices),
                   "sounding_range": [min(n.sounding for n in p.notes), max(n.sounding for n in p.notes)]}
                  for p in unf.parts],
        "bars": {"folded": len(fold.bars), "unfolded": len(unf.bars), "repeat_bars": rep["bars"],
                 "unfolded_eq_folded_plus_repeat": len(unf.bars) == len(fold.bars) + rep["bars"],
                 "length_qn": {"folded": str(fold.length), "unfolded": str(unf.length)},
                 "cadenza_bars": [b.number for b in unf.bars if b.cadenza]},
        "repeat_pass_consistency": repeat_consistency(unf),
        "lilypond_midi_unfolded": score_vs_midi(unf, built["unfolded"]["midi"], unfold=False),
        "lilypond_midi_folded": score_vs_midi(fold, built["folded"]["midi"], unfold=False),
    }
    if edition_midi:
        report["edition_midi_folded"] = score_vs_midi(fold, edition_midi, unfold=False)
        report["edition_midi"] = score_vs_midi(unf, edition_midi)
    report["summary"] = {k: report[k]["total"] for k in SECTIONS if k in report}
    report["diagnostics"] = unf.diagnostics
    report["ok"] = (all(s["ok"] for s in report["summary"].values())
                    and report["bars"]["unfolded_eq_folded_plus_repeat"]
                    and isinstance(report["repeat_pass_consistency"], str))
    return report


# ---------------------------------------------------------------------------------------------- score against score
def player_lines(part) -> dict[int, list]:
    """A part's sounding notes (ties merged) per player: {0: all} for a section or a single player; {1: [...],
    2: [...]} for a two-player staff, by the interpreter's own rule: the voices "1" and "2" are the two players, a
    chord is one note each (the upper to player 1), a single line outside a split is both (a2)."""
    chains = part.chains()
    if part.players != 2:
        return {0: chains}
    ctx = {v.id: v.context for v in part.voices}
    groups = defaultdict(list)
    for c in chains:
        groups[(c[0].voice, c[0].start)].append(c)
    out = {1: [], 2: []}
    for (voice, _q), g in groups.items():
        g.sort(key=lambda c: -c[0].sounding)
        if len(g) >= 2:
            out[1].append(g[0])
            for c in g[1:]:
                out[2].append(c)
        elif ctx.get(voice) == "1":
            out[1].append(g[0])
        elif ctx.get(voice) == "2":
            out[2].append(g[0])
        else:
            out[1].append(g[0])
            out[2].append(g[0])
    return out


def _keyed(score: Score, chains: list, bar_shift: int) -> Counter:
    """(printed bar, pass, offset in the bar, sounding pitch, length, grace?) of every sounding note."""
    out = Counter()
    for c in chains:
        n = c[0]
        b = score.bar_at(n.onset)
        out[(b.source_bar + bar_shift, b.rep, n.onset - b.start, n.sounding, c[-1].end - n.start if not n.grace
             else Fraction(0), bool(n.grace))] += 1
    return out


def compare_scores(a: Score, b: Score, pairs: list[tuple[str, str]] | None = None, bar_shift_b: int = 0,
                   names=("a", "b")) -> dict:
    """Two scores of the same music, part by part and player by player: pitch, onset (bar + offset) and sounding
    length of every note. `pairs`: [(part id in a, part id in b)]; default: the ids both have.
    bar_shift_b is added to b's printed bar numbers (an edition that counts the pickup as bar 1: -1).
    Differences are classed: `length` (same bar, offset and pitch), `pitch` (same bar, offset and length), else a
    note only one of them has. On a two-player staff a difference that disappears when the two players are taken
    together is `players` (the same notes on the staff, given to the other player)."""
    pairs = pairs or [(p.id, p.id) for p in a.parts if any(q.id == p.id for q in b.parts)]
    rows, listing = {}, []

    def note(k) -> dict:
        return {"bar": k[0], "pass": k[1], "offset_qn": str(k[2]), "pitch": k[3], "length_qn": str(k[4]),
                "grace": k[5]}

    for ia, ib in pairs:
        pa, pb = a.part(ia), b.part(ib)
        la, lb = player_lines(pa), player_lines(pb)
        if set(la) != set(lb):                          # one side is a section, the other two players: compare whole
            la = {0: [c for v in la.values() for c in v]}
            lb = {0: [c for v in lb.values() for c in v]}
        staff_a = _keyed(a, [c for v in la.values() for c in v], 0)
        staff_b = _keyed(b, [c for v in lb.values() for c in v], bar_shift_b)
        staff_only_a, staff_only_b = staff_a - staff_b, staff_b - staff_a
        total = same = 0
        kinds = Counter()
        for player in sorted(la):
            ka, kb = _keyed(a, la[player], 0), _keyed(b, lb[player], bar_shift_b)
            total += sum((ka | kb).values())
            same += sum((ka & kb).values())
            only_a, only_b = ka - kb, kb - ka
            used_b = Counter()
            for k in sorted(only_a.elements(), key=lambda k: (k[0], k[1] or 0, k[2], k[3])):
                rest = only_b - used_b
                m_len = next((x for x in rest if x[:4] == k[:4] and x[5] == k[5]), None)
                m_pitch = next((x for x in rest if x[:3] == k[:3] and x[4:] == k[4:]), None)
                if staff_only_a[k] <= 0 and all(staff_only_b[x] <= 0 for x in (m_len, m_pitch) if x):
                    kind, other = "players", (m_pitch or m_len)
                    if other:
                        used_b[other] += 1
                elif m_len is not None:
                    kind, other = "length", m_len
                    used_b[m_len] += 1
                elif m_pitch is not None:
                    kind, other = "pitch", m_pitch
                    used_b[m_pitch] += 1
                else:
                    kind, other = f"only_{names[0]}", None
                kinds[kind] += 1
                listing.append({"part": ia, "player": player, "kind": kind, names[0]: note(k),
                                names[1]: note(other) if other else None})
            for k in sorted((only_b - used_b).elements(), key=lambda k: (k[0], k[1] or 0, k[2], k[3])):
                kind = "players" if staff_only_b[k] <= 0 else f"only_{names[1]}"
                kinds[kind] += 1
                listing.append({"part": ia, "player": player, "kind": kind, names[0]: None, names[1]: note(k)})
        rows[ia] = {"with": ib, "players": sorted(la), "notes_compared": total, "identical": same,
                    "differences": dict(sorted(kinds.items()))}
    tot = Counter()
    for r in rows.values():
        tot.update(r["differences"])
    return {"parts": rows, "notes_compared": sum(r["notes_compared"] for r in rows.values()),
            "identical": sum(r["identical"] for r in rows.values()), "differences": dict(sorted(tot.items())),
            "listing": listing}


# ---------------------------------------------------------------------------------------------- which one is right?
def _bar_index(score: Score, shift: int = 0) -> dict:
    return {(b.source_bar + shift, b.rep): b for b in score.bars}


def _harmony(score: Score) -> dict:
    """bar number -> [(start, end, pitch, part id)] of every sounding note that overlaps the bar."""
    out = defaultdict(list)
    starts = [b.start for b in score.bars]
    import bisect
    for p in score.parts:
        for c in p.chains():
            if c[0].grace:
                continue
            a, e = c[0].start, c[-1].end
            i = max(0, bisect.bisect_right(starts, a) - 1)
            while i < len(score.bars) and score.bars[i].start < e:
                out[score.bars[i].number].append((a, e, c[0].sounding, p.id))
                i += 1
    return out


def judge(a: Score, b: Score, comparison: dict, bar_shift_b: int = 0, names=("a", "b"),
          known: list[dict] | None = None) -> None:
    """Adds `evidence` and `right` (names[0] | names[1] | "cannot tell") to every difference of a comparison.

    The only witness two sources have is the rest of the music: for a note that differs in pitch, the pitch classes
    the OTHER parts sound at that moment in BOTH sources. A note whose pitch class is among them fits; one whose
    pitch class is not is foreign to the harmony both editions agree on. When exactly one of the two fits, that
    source is taken to be right. Octaves, lengths and notes only one source has cannot be settled this way.
    known: [{part, bar, right, why}] decisions made elsewhere (errata already found)."""
    ia, ib = _bar_index(a), _bar_index(b, bar_shift_b)
    ha, hb = _harmony(a), _harmony(b)

    def pcs(harm: dict, bar, q, part: str) -> set[int]:
        return {x[2] % 12 for x in harm.get(bar.number, []) if x[3] != part and x[0] <= q < x[1]}

    for d in comparison["listing"]:
        na, nb = d[names[0]], d[names[1]]
        ref = na or nb
        k = next((x for x in (known or []) if x["part"] == d["part"] and x["bar"] == ref["bar"]
                  and x.get("kind", d["kind"]) == d["kind"]), None)
        if k:
            d["right"], d["evidence"] = k["right"], k["why"]
            continue
        d["right"] = "cannot tell"
        if d["kind"] == "players":
            d["evidence"] = "the same notes on the staff; the editions give them to different players"
            continue
        key = (ref["bar"], ref["pass"])
        ba, bb = ia.get(key), ib.get(key)
        if ba is None or bb is None:
            d["evidence"] = "the bar could not be located in both sources"
            continue
        off = Fraction(ref["offset_qn"])
        common = pcs(ha, ba, ba.start + off, d["part"]) & pcs(hb, bb, bb.start + off, d["part"])
        if d["kind"] == "pitch":
            pa, pb = na["pitch"], nb["pitch"]
            if (pa - pb) % 12 == 0:
                d["evidence"] = "the same note an octave apart: the harmony cannot settle it"
            elif not common:
                d["evidence"] = "no other part sounds at that moment in both sources"
            else:
                fa, fb = pa % 12 in common, pb % 12 in common
                if fa != fb:
                    d["right"] = names[0] if fa else names[1]
                    d["evidence"] = (f"the other parts sound {sorted(common)} (pitch classes) there in both sources: "
                                     f"{names[0] if fa else names[1]}'s note is among them, the other is not")
                else:
                    d["evidence"] = ("both notes fit what the other parts sound" if fa else
                                     "neither note is among what the other parts sound") + f" ({sorted(common)})"
        elif d["kind"] == "length":
            d["evidence"] = "the same note, a different length (a tie, a dot or a rest): needs the printed edition"
        else:
            p = (na or nb)["pitch"]
            # the source that lacks the note: is its whole part silent in that bar while nearly everyone plays?
            has, lacks = (names[0], names[1]) if na else (names[1], names[0])
            harm, bar = (hb, bb) if na else (ha, ba)
            playing = {x[3] for x in harm.get(bar.number, [])}
            n_parts = len((b if na else a).parts)
            if d["part"] not in playing and len(playing) >= 0.75 * (n_parts - 1) and p % 12 in common:
                d["right"] = has
                d["evidence"] = (f"in {lacks} this part is silent for the whole bar while {len(playing)} of the "
                                 f"other {n_parts - 1} parts play (a tutti), and the note doubles them: "
                                 f"{lacks}'s part is incomplete there")
            else:
                d["evidence"] = ("only one source has this note; " +
                                 ("its pitch class is sounding in other parts" if p % 12 in common
                                  else "no other part has its pitch class") + ": needs the printed edition")


def a2_rule_check(a: Score, b: Score, bar_shift_b: int = 0) -> dict:
    """The interpreter reads a single line outside a voice split on a two-player staff as a2 (both players).
    `a` is written that way; `b` writes every player on his own staff. For every such note of `a`: does `b` give it
    to both players, to the first only, to the second only, or to neither?"""
    out = {}
    for pa in a.parts:
        if pa.players != 2 or not any(q.id == pa.id for q in b.parts):
            continue
        pb = b.part(pa.id)
        lb = player_lines(pb)
        if set(lb) != {1, 2}:
            continue
        k1, k2 = _keyed(b, lb[1], bar_shift_b), _keyed(b, lb[2], bar_shift_b)
        ctx = {v.id: v.context for v in pa.voices}
        groups = defaultdict(list)
        for c in pa.chains():
            groups[(c[0].voice, c[0].start)].append(c)
        tally = Counter()
        solo_bars = Counter()
        for (voice, _q), g in groups.items():
            if len(g) != 1 or ctx.get(voice) in ("1", "2") or g[0][0].grace:
                continue
            key = next(iter(_keyed(a, g, 0)))
            in1, in2 = k1[key] > 0, k2[key] > 0
            kind = "both players" if in1 and in2 else "first player only" if in1 else "second player only" if in2                 else "neither (the note differs)"
            tally[kind] += 1
            if kind in ("first player only", "second player only"):
                solo_bars[key[0]] += 1
        if tally:
            bars = sorted(solo_bars)
            runs = []
            for x in bars:
                if runs and x == runs[-1][1] + 1:
                    runs[-1][1] = x
                else:
                    runs.append([x, x])
            out[pa.id] = {"a2_notes": sum(tally.values()), **dict(sorted(tally.items())),
                          "bars_one_player_in_b": runs}
    return out


# ---------------------------------------------------------------------------------------------- suspect bars
def doubling_outliers(score: Score, min_notes: int = 3, share: float = 0.7) -> list[dict]:
    """Bars where two lines move together in unison or octaves except for one or two notes a step apart: the
    commonest kind of typo in an engraving (a wrong line or space, a missing accidental). Each is a place to look,
    not a verdict: the outlier may be the composer's."""
    lines = []
    for p in score.parts:
        for player, chains in player_lines(p).items():
            per_bar = defaultdict(dict)
            groups = defaultdict(list)
            for c in chains:
                if not c[0].grace:
                    groups[(c[0].start, c[-1].end)].append(c[0].sounding)
            for (st, en), ps in groups.items():
                if len(ps) == 1:                               # single notes only: chords are not a "line"
                    per_bar[score.bar_at(st).number][(st, en)] = ps[0]
            lines.append((f"{p.id}" + (f" {player}" if player else ""), per_bar))
    out = []
    seen = set()
    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            na, la = lines[i]
            nb, lb = lines[j]
            for bar in la.keys() & lb.keys():
                xa, xb = la[bar], lb[bar]
                if xa.keys() != xb.keys() or len(xa) < min_notes:
                    continue
                iv = {k: (xa[k] - xb[k]) % 12 for k in xa}
                unison = [k for k, v in iv.items() if v == 0]
                off = [k for k, v in iv.items() if v in (1, 2, 10, 11)]
                if len(unison) >= share * len(iv) and 1 <= len(off) <= 2 and len(unison) + len(off) == len(iv):
                    for k in off:
                        key = (bar, k[0], frozenset((na, nb)))
                        if key in seen:
                            continue
                        seen.add(key)
                        out.append({"where": score.where(k[0]), "bar": bar, "lines": [na, nb],
                                    "pitches": [xa[k], xb[k]], "notes_in_unison_in_this_bar": len(unison)})
    out.sort(key=lambda d: (d["bar"], d["where"]))
    # an outlier shared by several pairs is one place: who disagrees with whom
    merged: dict = {}
    for d in out:
        m = merged.setdefault(d["where"], {"where": d["where"], "bar": d["bar"], "pitch_by_line": {}, "pairs": 0})
        m["pitch_by_line"][d["lines"][0]] = d["pitches"][0]
        m["pitch_by_line"][d["lines"][1]] = d["pitches"][1]
        m["pairs"] += 1
    res = []
    for m in merged.values():
        votes = Counter(v % 12 for v in m["pitch_by_line"].values())
        top, n = votes.most_common(1)[0]
        m["odd_lines"] = sorted(k for k, v in m["pitch_by_line"].items() if v % 12 != top) if n > len(m["pitch_by_line"]) / 2 else []
        res.append(m)
    return res


def odd_spellings(score: Score) -> list[dict]:
    """Two traces a slip of the hand leaves in a notation program. A note spelled B sharp, E sharp, C flat, F flat
    or with a double accidental whose pitch no other line sounds at that moment (in a key that has such a note the
    other lines have it too); and a chord, or a group of grace notes, that holds one sounding pitch twice under two
    spellings. Places to look, not verdicts."""
    rare = {("B", 1), ("E", 1), ("C", -1), ("F", -1)}
    sounding = []                                           # (start, end, pitch class, part, voice, name)
    for p in score.parts:
        for n in p.notes:
            if not n.grace:
                sounding.append((n.onset, n.onset + n.duration, n.sounding % 12, p.id, n.voice, n))
    out = []
    for p in score.parts:
        chords = defaultdict(list)
        for n in p.notes:
            chords[(n.voice, n.onset, bool(n.grace))].append(n)
        for n in p.notes:
            w = n.written
            if n.tie_from or not ((w.step.upper(), w.alter) in rare or abs(w.alter) >= 2):
                continue
            mates = [m for m in chords[(n.voice, n.onset, bool(n.grace))] if m is not n]
            twice = [m.written.name for m in mates if m.sounding == n.sounding]
            confirmed = any(a <= n.onset < b and pc == n.sounding % 12 and (pid, v) != (p.id, n.voice)
                            for a, b, pc, pid, v, _m in sounding)
            if confirmed and not twice:
                continue
            others = {}
            for a, _b, _pc, pid, v, m in sounding:
                if a == n.onset and (pid, v) != (p.id, n.voice):
                    others.setdefault(pid, []).append(m.written.name if not score.part(pid).transposition
                                                      else f"{m.written.name} (sounds {m.sounding})")
            out.append({"where": score.where(n.onset), "bar": n.bar, "part": p.id, "note": n.id,
                        "written": w.name, "sounds": n.sounding,
                        "why": ("its voice has this pitch twice at this moment: also written " + ", ".join(twice))
                        if twice else "no other line sounds this pitch here",
                        "grace": bool(n.grace), "with_it_in_its_voice": [m.written.name for m in mates],
                        "the_others_at_this_moment": {k: sorted(set(v)) for k, v in others.items()}})
    out.sort(key=lambda d: (d["bar"], d["part"]))
    return out


def alone_without(score: Score, a: str = "cellos", b: str = "basses", min_bars: int = 3) -> dict:
    """Where part `a` plays for `min_bars` bars or more while `b` has nothing at all: a gap in `b` if the two share
    a line there (one edition of this symphony leaves the double basses out of a tutti), or the composer's
    scoring. Also the share of a's notes that b doubles at the same moment, for comparing editions."""
    pa, pb = score.part(a), score.part(b)
    at = defaultdict(set)
    for n in pb.notes:
        if not n.grace:
            at[n.onset].add(n.sounding % 12)
    mine = [n for n in pa.notes if not n.grace and not n.tie_from]
    doubled = sum(1 for n in mine if n.sounding % 12 in at.get(n.onset, ()))
    bars_b = {n.bar for n in pb.notes}
    only = sorted({n.bar for n in pa.notes} - bars_b)
    runs: list[list[int]] = []
    for x in only:
        if runs and x == runs[-1][1] + 1:
            runs[-1][1] = x
        else:
            runs.append([x, x])
    by_number = {x.number: x for x in score.bars}
    out = []
    for lo, hi in runs:
        if hi - lo + 1 >= min_bars:
            out.append({"from": score.where(by_number[lo].start), "to": score.where(by_number[hi].start),
                        "bars": hi - lo + 1})
    return {"part": a, "without": b, "notes": len(mine), "doubled": doubled,
            "doubled_share": round(doubled / max(1, len(mine)), 3), "bars_alone": len(only), "runs": out}
