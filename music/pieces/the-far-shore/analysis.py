"""The Far Shore: the finished mix measured against what the score intends. Nobody can hear it, so this is the ear.

    python music/pieces/the-far-shore/analysis.py            after `python music/vo.py mix the-far-shore`
    python music/pieces/the-far-shore/analysis.py --table    only print the table of loudness by passage and track

Reads music/out/the-far-shore/mix/main/ (master.flac, shares/<track>.flac, report.json) and events.json; writes
mix_check.json next to this file and exits 1 when a check fails. The piece's eight sections are too long to judge
as wholes (Landfall alone is five different textures), so everything here is measured by PASSAGE: 23 stretches of
4 to 16 bars, cut at the bar lines of the score's own time table. What it checks, and why:
  * the loudness arc: the loudness of every passage (K-weighted, ungated) against the order the score intends
    (INTENT), where the loudest three seconds lie, and how far the softest passage lies under the loudest;
  * who leads: in every passage the voice that carries the idea (LEAD: one track, or several in unison or
    octaves, measured together) against everything else that sounds there: nothing that accompanies may be louder
    than it by more than `OVER` dB, and what the score marks as a mere background stays under it;
  * the weight of the families in the tutti passages: brass, strings, woodwinds, choir against each other;
  * the spectrum: octave bands of the master against the library's other orchestral piece;
  * the notes: the pitch of every single held note of the theme's carriers in the DRY renders against the note the
    score writes there (the tune that sounds is the tune that was written);
  * clicks and peaks: the mixer's own measurements; the limiter's depth if the profile has one;
  * the ending: how the last note dies, and silence at the end of the unit.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MUSIC = HERE.parents[1]
sys.path.insert(0, str(MUSIC))

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
from scipy import signal  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import _kweight, loudness_curve, measure_f0_yin  # noqa: E402
from core.events import load_events  # noqa: E402
from core.paths import OUT  # noqa: E402

PIECE = "the-far-shore"
FAMILIES = {
    "strings": ("violins1", "violins2", "violas", "cellos", "basses"),
    "soloists": ("solo_violin", "solo_cello"),
    "woodwinds": ("flutes", "oboes", "clarinets", "bassoons"),
    "brass": ("horns", "trumpets", "trombones", "tuba"),
    "percussion": ("timpani", "cymbals", "bass_drum"),
    "colour": ("harp", "celesta", "glockenspiel", "bells"),
    "choir": ("choir",),
}
TRACKS = tuple(t for fam in FAMILIES.values() for t in fam)
# the passages: (id, what, first bar, last bar)
PASSAGES = [
    ("A", "Dawn: the call", 1, 8),
    ("B", "First Light: the solo cello", 9, 16),
    ("C1", "Setting Out: violins, a a'", 17, 24), ("C2", "... b", 25, 28), ("C3", "... a''", 29, 32),
    ("D1", "Under Sail: casting off", 33, 40), ("D2", "the gigue in D", 41, 48), ("D3", "... in F", 49, 56),
    ("D4", "... in A-flat, the brass", 57, 60), ("D5", "the wind drops", 61, 64),
    ("E1", "The Storm: the theme in D minor", 65, 72), ("E2", "... torn apart", 73, 80),
    ("E3", "... the hammer blows", 81, 88), ("X", "the collapse", 89, 92),
    ("F1", "Stillness: the solo violin", 93, 98), ("F2", "... the solo cello answers", 99, 102),
    ("T", "the turn", 103, 106),
    ("G1", "Landfall: a", 107, 110), ("G2", "... a', trumpets and choir", 111, 114), ("G3", "... b, horns and cellos", 115, 118),
    ("G4", "... the summit", 119, 122), ("G5", "... B-flat, C, D", 123, 126),
    ("H", "The Far Shore", 127, 134),
]
# the dynamic arc the score intends: each pair (softer, louder) must come out in that order by `ARC_STEP` dB
INTENT = [("A", "B"), ("B", "C1"), ("C1", "C2"), ("C2", "C3"), ("D1", "D2"), ("D2", "D3"), ("D3", "D4"), ("D5", "D4"),
          ("D4", "E1"), ("C3", "E1"), ("X", "E3"), ("F1", "X"), ("F1", "C1"), ("F2", "T"), ("T", "G1"), ("G3", "G2"),
          ("G3", "G4"), ("G1", "G4"), ("E3", "G4"), ("H", "F2"), ("H", "G5"), ("A", "D1")]
ARC_STEP = 0.5
# who carries the idea in each passage (measured together when they double each other), and the background that
# must stay under them: {track: at least this many dB under the lead}
LEAD = {
    "A": (("horns", "flutes", "harp"), {}),
    "B": (("solo_cello",), {"harp": 3.0, "violas": 5.0, "cellos": 5.0, "violins1": 6.0, "basses": 3.0}),
    "C1": (("violins1", "flutes"), {"violins2": 3.0, "violas": 3.0, "harp": 3.0, "basses": 2.0}),
    "C2": (("violins1", "oboes"), {"horns": 2.0, "violins2": 3.0, "violas": 3.0}),
    "C3": (("violins1", "violins2", "flutes", "oboes", "clarinets"), {"horns": 2.0, "violas": 3.0, "timpani": 2.0}),
    "D2": (("flutes", "clarinets"), {"violas": 2.0, "cellos": 2.0, "horns": 3.0, "violins2": 2.0, "harp": 3.0}),
    "D3": (("violins1", "violins2", "oboes", "flutes", "clarinets"), {"horns": 2.0, "violas": 3.0, "timpani": 2.0}),
    "D4": (("trumpets", "horns", "flutes", "oboes", "clarinets"), {"violins1": 2.0, "violins2": 2.0, "trombones": 2.0}),
    "E1": (("trombones", "horns"), {"trumpets": 1.0, "violins1": 2.0, "flutes": 3.0, "cellos": 2.0}),
    "E2": (("trumpets", "horns", "flutes", "oboes", "clarinets"), {"trombones": 0.0, "violins1": 2.0}),
    "F1": (("solo_violin",), {"choir": 2.0, "harp": 3.0, "violas": 5.0, "cellos": 5.0, "celesta": 4.0}),
    "F2": (("solo_cello",), {"choir": 2.0, "harp": 3.0, "violas": 5.0, "cellos": 5.0, "solo_violin": 2.0}),
    "G1": (("violins1", "violins2", "flutes", "oboes", "clarinets"), {"trombones": 0.0, "horns": 0.0, "timpani": 0.0}),
    "G2": (("violins1", "violins2", "trumpets", "flutes", "oboes", "clarinets"), {"choir": 2.0, "trombones": 1.0, "horns": 1.0}),
    "G3": (("horns", "cellos", "clarinets"), {"violins1": 0.0, "choir": 1.0, "trombones": 2.0, "trumpets": 3.0}),
    "G4": (("violins1", "violins2", "trumpets", "flutes", "oboes", "horns", "violas", "clarinets", "glockenspiel"),
           {"choir": 3.0, "trombones": 3.0, "timpani": 3.0, "cymbals": 3.0}),
    "H": (("solo_cello", "horns", "solo_violin"), {"violins1": 4.0, "violins2": 4.0, "violas": 4.0, "choir": 2.0}),
}
OVER = 1.0                      # nothing that is not the lead may be louder than the lead by more than this
# octave bands (dB re the total) of Beethoven 5, movements I and II (the library's other orchestral piece, its
# range over the two), measured with Lemon Street's analysis.py on 2026-12-08
REFERENCE_BANDS = {"60-120": (-11.2, -7.9), "120-250": (-9.2, -8.1), "250-500": (-6.7, -5.9), "500-1000": (-5.2, -4.7),
                   "1000-2000": (-10.3, -7.7), "2000-4000": (-14.3, -12.6), "4000-8000": (-24.6, -20.9)}
BAND_TOLERANCE = 4.0
LIMITER_MAX_DB = 3.0
CARRIERS = ("solo_cello", "solo_violin", "violins1", "flutes", "oboes", "horns", "trumpets")   # who plays the theme
PITCH_TOLERANCE = 10.0          # cents: a held note's mean pitch against the written one


def lufs(x: np.ndarray) -> float:
    """K-weighted loudness of a stretch, ungated (LUFS)."""
    if len(x) < SR // 10:
        return float("-inf")
    k = _kweight(x)
    ms = float(np.sum(np.mean(k.astype(np.float64) ** 2, axis=0)))
    return -0.691 + 10 * np.log10(ms) if ms > 1e-12 else float("-inf")


def read(path: Path) -> np.ndarray:
    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    assert sr == SR, (path, sr)
    return x


def spans(meta: dict) -> dict[str, tuple[float, float]]:
    """Each passage's start and end in seconds, from the score's bar table."""
    bars = meta["timeline"]["bars"]
    t = dict(zip(bars["n"], bars["t"]))
    last = max(t)
    out = {}
    for pid, _, b0, b1 in PASSAGES:
        out[pid] = (t[b0], t[b1 + 1] if b1 < last else meta["length_seconds"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--table", action="store_true", help="print the table and stop")
    a = ap.parse_args()
    meta = json.loads((HERE / "events.json").read_text(encoding="utf-8"))["meta"]
    mix = OUT / PIECE / "mix" / "main"
    rep = json.loads((mix / "report.json").read_text(encoding="utf-8"))
    master = read(mix / "master.flac")
    share = {t: read(mix / "shares" / f"{t}.flac") for t in TRACKS}
    where = spans(meta)

    def cut(x, pid):
        s0, s1 = where[pid]
        return x[int(s0 * SR):int(s1 * SR)]

    def together(tracks, pid) -> float:
        return lufs(sum(cut(share[t], pid) for t in tracks))

    def r2(v) -> float:
        return round(float(v), 2) if np.isfinite(v) else -120.0

    tab = {pid: {"master": r2(lufs(cut(master, pid))), **{t: r2(lufs(cut(share[t], pid))) for t in TRACKS}}
           for pid, *_ in PASSAGES}
    fam = {pid: {f: r2(together(ts, pid)) for f, ts in FAMILIES.items()} for pid, *_ in PASSAGES}
    ids = [p[0] for p in PASSAGES]
    print("loudness by passage (LUFS, ungated; a track's share is the track as it sounds in the master):")
    print(f"  {'':<13}" + "".join(f"{pid:>6}" for pid in ids))
    for row in ("master", *TRACKS):
        print(f"  {row:<13}" + "".join(f"{tab[pid][row]:6.1f}" if tab[pid][row] > -70 else "     ." for pid in ids))
    print("  families:")
    for f in FAMILIES:
        print(f"  {f:<13}" + "".join(f"{fam[pid][f]:6.1f}" if fam[pid][f] > -70 else "     ." for pid in ids))
    if a.table:
        return 0

    bad: list[str] = []
    res: dict = {"passages": [{"id": p[0], "what": p[1], "bars": [p[2], p[3]],
                               "seconds": [round(where[p[0]][0], 1), round(where[p[0]][1], 1)]} for p in PASSAGES],
                 "lufs": tab, "families_lufs": fam}

    def check(name: str, ok: bool, value) -> None:
        res.setdefault("checks", []).append({"check": name, "pass": bool(ok), "value": value})
        print(f"  {'ok  ' if ok else 'FAIL'} {name}: {value}")
        if not ok:
            bad.append(name)

    # ---- the arc
    m = {pid: tab[pid]["master"] for pid in ids}
    steps = {f"{lo}<{hi}": round(float(m[hi] - m[lo]), 2) for lo, hi in INTENT}
    res["arc_steps_db"] = steps
    wrong = {k: v for k, v in steps.items() if v < ARC_STEP}
    check(f"the loudness arc: {len(INTENT)} intended steps, each at least {ARC_STEP} dB", not wrong, wrong or steps)
    t, st = loudness_curve(master, win=3.0, hop=0.5)
    music = (t > 3.0) & (t < meta["length_seconds"])
    loudest_at = float(t[music][int(np.argmax(st[music]))])
    res["short_term"] = {"max_lufs": round(float(st[music].max()), 2), "loudest_at_s": round(loudest_at, 1)}
    check("the loudest three seconds lie at the summit or in the last chord (bars 119-126)",
          where["G4"][0] <= loudest_at <= where["G5"][1] + 3.0, res["short_term"])
    span = round(float(max(m.values()) - min(m.values())), 1)
    res["softest_to_loudest_db"] = {"softest": min(m, key=m.get), "loudest": max(m, key=m.get), "db": span}
    check("the softest passage lies 12 to 20 dB under the loudest (soft, and still there on small speakers)",
          12.0 <= span <= 20.0, res["softest_to_loudest_db"])
    check("the storm does not outweigh the landfall: its loudest passage under the summit",
          max(m["E1"], m["E2"], m["E3"]) < m["G4"] - 0.5, {k: m[k] for k in ("E1", "E2", "E3", "G4")})

    # ---- who leads
    lead_tab = {}
    for pid, (lead, under) in LEAD.items():
        lv = float(together(lead, pid))
        others = {t: round(float(tab[pid][t] - lv), 1) for t in TRACKS if t not in lead and tab[pid][t] > -70}
        over = {t: v for t, v in others.items() if v > OVER}
        near = {t: round(-others[t], 1) for t, need in under.items() if t in others and -others[t] < need}
        lead_tab[pid] = {"lead": list(lead), "lead_lufs": round(lv, 1), "lead_re_master": round(lv - m[pid], 1),
                         "others_re_lead": dict(sorted(others.items(), key=lambda kv: -kv[1]))}
        check(f"{pid}: {' + '.join(lead)} lead (nothing else more than {OVER:g} dB over them; the background under them)",
              not over and not near, {"over": over, "too_near": near} if (over or near)
              else {"lead_re_master": lead_tab[pid]["lead_re_master"],
                    "next": dict(list(lead_tab[pid]["others_re_lead"].items())[:3])})
    res["leads"] = lead_tab

    # ---- the families in the tutti
    for pid in ("E3", "G1", "G4", "G5"):
        f = fam[pid]
        check(f"{pid}: brass, strings and woodwinds share the tutti (strings and woodwinds together within 6 dB of the brass)",
              abs(float(together(FAMILIES["strings"] + FAMILIES["woodwinds"], pid)) - f["brass"]) <= 6.0,
              {k: f[k] for k in ("brass", "strings", "woodwinds", "choir", "percussion")})

    # ---- the spectrum
    fr, pxx = signal.welch(master.mean(axis=1), SR, nperseg=1 << 15)
    tot = float(np.sum(pxx[(fr >= 20) & (fr <= 20000)]))
    edges = [20, 60, 120, 250, 500, 1000, 2000, 4000, 8000, 20000]
    bands = {f"{lo}-{hi}": round(10 * np.log10(float(np.sum(pxx[(fr >= lo) & (fr < hi)])) / tot + 1e-30), 1)
             for lo, hi in zip(edges, edges[1:])}
    res["spectrum"] = {"bands_db_re_total": bands, "centroid_hz": round(float(np.sum(fr * pxx) / np.sum(pxx))),
                       "reference_bands": REFERENCE_BANDS}
    print("  octave bands of the master (dB re total): " + "  ".join(f"{k} {v:+.1f}" for k, v in bands.items()))
    far = {k: round(bands[k] - min(max(bands[k], lo), hi), 1) for k, (lo, hi) in REFERENCE_BANDS.items()
           if abs(bands[k] - min(max(bands[k], lo), hi)) > BAND_TOLERANCE}
    check(f"the spectrum is not lopsided: every octave from 60 Hz to 8 kHz within {BAND_TOLERANCE:.0f} dB of Beethoven 5's range",
          not far, far or res["spectrum"]["centroid_hz"])

    # ---- the notes that sound are the notes that were written (the dry renders of the theme's carriers)
    events, _ = load_events(HERE / "events.json")
    pitch = {}
    for track in CARRIERS:
        dry = read(OUT / PIECE / "tracks" / f"{track}.wav")
        line = sorted((e for e in events if e.track == track), key=lambda e: e.start)
        cents = []
        for e in line:
            alone = not any(o is not e and o.start < e.end - 0.05 and o.end > e.start + 0.05 for o in line)
            if not alone or e.duration < 0.45 or e.articulation not in ("sustain", "legato", "marcato"):
                continue
            got = measure_f0_yin(dry[int(e.start * SR):int(e.end * SR)], 440.0 * 2 ** ((e.pitch - 69) / 12),
                                 t0=min(0.15, e.duration * 0.3), t1=e.duration * 0.9)
            if got["frames"]:
                cents.append(got["cents"])
        c = np.abs(np.array(cents))
        pitch[track] = {"notes": len(c), "median_cents": round(float(np.median(cents)), 1),
                        "worst_cents": round(float(c.max()), 1)}
    res["pitch_of_the_carriers"] = pitch
    check(f"the notes that sound are the notes written: every single held note of the theme's carriers within "
          f"{PITCH_TOLERANCE:g} cents", all(v["worst_cents"] <= PITCH_TOLERANCE for v in pitch.values()),
          {k: [v["notes"], v["worst_cents"]] for k, v in pitch.items()})

    # ---- clicks, peaks, dynamics: the mixer's own measurements
    mm = rep["master"]
    res["master"] = {k: mm.get(k) for k in ("lufs_integrated", "true_peak_dbtp", "peak_dbfs", "short_term_max_lufs",
                                            "momentary_max_lufs", "end_level_dbfs") if k in mm}
    check("isolated clicks in the master (the mixer's count; clicks at note onsets are attacks)",
          mm["clicks"]["isolated"] == 0, {"isolated": mm["clicks"]["isolated"], "at_note_onsets": mm["clicks"]["at_note_onsets"]})
    stem_clicks = {st_: d["clicks"]["isolated"] for st_, d in rep["stems"].items()}
    check("isolated clicks in the stems", not any(stem_clicks.values()), stem_clicks)
    dyn = rep.get("dynamics") or {}
    if dyn.get("limiter_gr_max_db") is not None:
        over15 = (dyn.get("limiter_time_share_pct") or {}).get("gr>1.5dB", 0.0)
        res["dynamics"] = {k: dyn.get(k) for k in ("glue_gr_max_db", "limiter_gr_max_db", "limiter_time_share_pct",
                                                  "normalisation_db") if k in dyn}
        check(f"the limiter stays a safety net: at most {LIMITER_MAX_DB:.0f} dB, over 1.5 dB for less than 1 % of the time",
              dyn["limiter_gr_max_db"] <= LIMITER_MAX_DB and over15 < 1.0,
              {"max_db": round(dyn["limiter_gr_max_db"], 2), "over_1.5_dB_pct": round(over15, 2)})
    res["tracks_lufs_integrated"] = {t: rep["tracks"][t].get("lufs_integrated") for t in TRACKS}

    # ---- the ending
    last_t = dict(zip(meta["timeline"]["bars"]["n"], meta["timeline"]["bars"]["t"]))[134]
    env_t, env = loudness_curve(master, win=0.4, hop=0.05)
    after = env_t >= last_t
    peak = float(env[after][:60].max())
    falls = {}
    for drop in (20, 40):
        idx = np.where(after & (env_t > last_t + 2.0) & (env < peak - drop))[0]
        falls[f"-{drop} dB"] = round(float(env_t[idx[0]] - last_t), 2) if len(idx) else None
    end_db = 20 * np.log10(float(np.abs(master[-SR // 20:]).max()) + 1e-12)
    res["ending"] = {"last_bar_at_s": round(last_t, 2), "its_level_lufs": round(peak, 1), "falls": falls,
                     "unit_seconds": round(len(master) / SR, 2), "last_50_ms_peak_dbfs": round(end_db, 1)}
    check("the last bar dies away: 4 s or more to fall 20 dB, no cut", falls["-20 dB"] is not None and falls["-20 dB"] >= 4.0, falls)
    check("the unit ends in silence (last 50 ms under -80 dBFS)", end_db < -80.0, round(end_db, 1))

    res["ok"] = not bad
    (HERE / "mix_check.json").write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                         newline="\n")
    print("analysis: ok" if not bad else f"analysis: {len(bad)} checks failed")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
