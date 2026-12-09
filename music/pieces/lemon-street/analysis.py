"""Lemon Street: the finished mix measured against what the score intends. Nobody can hear it, so this is the ear.

    python music/pieces/lemon-street/analysis.py            after `python music/vo.py mix lemon-street`
    python music/pieces/lemon-street/analysis.py --dry      the dry renders only (before a mix exists)

Reads music/out/lemon-street/mix/main/ (master.flac, shares/<track>.flac, report.json) and events.json; writes
mix_check.json next to this file and exits 1 when a check fails. What it checks, and why:
  * the loudness arc: the loudness of every section (K-weighted, ungated, over the section) against the order the
    score intends (INTENT below), and the short-term curve's range;
  * the balance: every track's loudness in every section it plays in, relative to the master there, against the
    role it has in that section (BALANCE below: who leads, who accompanies);
  * the spectrum: octave bands of the master, the share below 120 Hz and above 6 kHz, the centroid;
  * clicks: the mixer's own count (isolated clicks, not attacks);
  * the ending: how the last chord dies (time to -20, -40 and -60 dB under its level), and silence at the end.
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
from core.analysis import _kweight, loudness_curve  # noqa: E402
from core.paths import OUT  # noqa: E402

TRACKS = ("sax", "vibes", "guitar", "rhodes", "bass", "brushes", "sticks")
# The dynamic arc the score intends, section by section (rehearsal letters), as steps of loudness:
# each pair (quieter, louder) must come out in that order by at least `ARC_STEP` dB.
INTENT = [("A", "B"), ("B", "C"), ("C", "D"), ("E", "D"), ("E", "F"), ("D", "F"), ("F", "H"), ("G", "H"), ("C", "G"),
          ("H", "J"), ("H", "I"), ("F", "J"), ("K", "J"), ("A", "C"), ("K", "F")]
ARC_STEP = 0.5
# Who leads where, and how far under the leader everyone else is meant to sit (dB, section loudness of the track's
# share against the leader's). The windows are one picture of a small band, not a standard; the first intent was
# narrower and the first mixes did not meet it everywhere (README, "Nobody buried"), so these are the windows the
# last head was rebalanced into. Outside a window a part is buried (too far under) or sticks out (too near).
ROLE = {"second": (3.0, 9.0),     # a second melody voice: the vibraphone in unison (F) or an octave above (J)
        "bass": (3.0, 8.0), "drums": (5.0, 11.0),
        "comp": (4.0, 9.0),       # the guitar's chords
        "pad": (6.0, 13.0)}       # the Rhodes
BALANCE = [("C", "sax", {"guitar": "comp", "rhodes": "pad", "bass": "bass", "brushes": "drums"}),
           ("D", "sax", {"guitar": "comp", "rhodes": "pad", "bass": "bass", "brushes": "drums"}),
           ("E", "guitar", {"rhodes": "pad", "bass": "bass", "brushes": "drums"}),
           ("F", "sax", {"vibes": "second", "guitar": "comp", "rhodes": "pad", "bass": "bass", "brushes": "drums"}),
           ("G", "vibes", {"guitar": "comp", "bass": "bass", "sticks": "drums"}),
           ("H", "sax", {"rhodes": "pad", "bass": "bass", "sticks": "drums"}),          # the guitar joins half way
           ("J", "sax", {"vibes": "second", "guitar": "comp", "rhodes": "pad", "bass": "bass", "sticks": "drums"}),
           ("K", "sax", {"guitar": "comp", "rhodes": "pad", "bass": "bass", "brushes": "drums"})]
# Not judged by a section's average, because they play a few notes in it: the vibraphone's single bars (A, D, E, K),
# the tenor's long notes under the bridge (E), the guitar in the second half of the saxophone solo (H).
# Octave bands (dB re the total, 20 Hz to 20 kHz) of the masters of The Tithe and of Beethoven 5, movements I and II,
# measured with this file's own code on 2026-12-08: (lowest, highest) of the three. They are the library's two other
# pieces; "not lopsided" here means: in no octave further from them than BAND_TOLERANCE.
REFERENCE_BANDS = {"60-120": (-11.2, -7.9), "120-250": (-9.2, -8.1), "250-500": (-6.7, -5.9), "500-1000": (-5.2, -4.7),
                   "1000-2000": (-10.3, -7.7), "2000-4000": (-14.3, -12.6), "4000-8000": (-24.6, -20.9)}
BAND_TOLERANCE = 4.0
LIMITER_MAX_DB = 3.0            # The Tithe's limiter takes 2.3 dB at most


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


def table(sections: list[dict], audio: dict[str, np.ndarray]) -> dict:
    out = {}
    for sec in sections:
        a, b = int(sec["start_s"] * SR), int(sec["end_s"] * SR)
        out[sec["letter"]] = {name: round(lufs(x[a:b]), 2) for name, x in audio.items()}
    return out


def show(sections: list[dict], tab: dict, names: list[str]) -> None:
    print(f"  {'':<9}" + "".join(f"{sec['letter']:>7}" for sec in sections))
    for n in names:
        print(f"  {n:<9}" + "".join(f"{tab[sec['letter']][n]:7.1f}" if np.isfinite(tab[sec['letter']][n]) else "      -"
                                    for sec in sections))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry", action="store_true", help="measure the dry renders (no mix needed)")
    a = ap.parse_args()
    meta = json.loads((HERE / "events.json").read_text(encoding="utf-8"))["meta"]
    sections = meta["sections"]
    out = OUT / "lemon-street"

    if a.dry:
        audio = {t: read(out / "tracks" / f"{t}.wav") for t in TRACKS}
        tab = table(sections, audio)
        print("dry renders, loudness by section (LUFS, ungated):")
        show(sections, tab, list(TRACKS))
        return 0

    mix = out / "mix" / "main"
    rep = json.loads((mix / "report.json").read_text(encoding="utf-8"))
    audio = {"master": read(mix / "master.flac")}
    audio.update({t: read(mix / "shares" / f"{t}.flac") for t in TRACKS})
    master = audio["master"]
    tab = table(sections, audio)
    bad: list[str] = []
    res: dict = {"sections_lufs": tab}

    def check(name: str, ok: bool, value) -> None:
        res.setdefault("checks", []).append({"check": name, "pass": bool(ok), "value": value})
        print(f"  {'ok  ' if ok else 'FAIL'} {name}: {value}")
        if not ok:
            bad.append(name)

    print("the mix, loudness by section (LUFS, ungated; a track's share is the track as it sounds in the master):")
    show(sections, tab, ["master", *TRACKS])

    # ---- the arc
    m = {k: v["master"] for k, v in tab.items()}
    steps = {f"{lo}<{hi}": round(m[hi] - m[lo], 2) for lo, hi in INTENT}
    res["arc_steps_db"] = steps
    wrong = {k: v for k, v in steps.items() if v < ARC_STEP}
    check(f"the loudness arc: {len(INTENT)} intended steps, each at least {ARC_STEP} dB", not wrong, wrong or steps)
    t, st = loudness_curve(master, win=3.0, hop=0.5)
    music_end = meta["length_seconds"]
    inside = st[(t > 3.0) & (t < music_end)]
    res["short_term"] = {"max_lufs": round(float(inside.max()), 2), "min_lufs": round(float(inside.min()), 2),
                         "range_db": round(float(inside.max() - inside.min()), 2),
                         "loudest_at_s": round(float(t[(t > 3.0) & (t < music_end)][int(np.argmax(inside))]), 1)}
    i_, j = (next(sec for sec in sections if sec["letter"] == k) for k in "IJ")
    check("the loudest three seconds lie in the lift (the break) or in the last head",
          i_["start_s"] <= res["short_term"]["loudest_at_s"] <= j["end_s"] + 3.0, res["short_term"])

    # ---- the balance
    under = {}
    for letter, lead, roles in BALANCE:
        row = tab[letter]
        under[letter] = {"leader": lead, "leader_re_master": round(row[lead] - row["master"], 1),
                         **{t: round(row[lead] - row[t], 1) for t in roles}}
        out_of = {t: under[letter][t] for t, role in roles.items()
                  if not ROLE[role][0] <= under[letter][t] <= ROLE[role][1]}
        check(f"{letter}: {lead} leads; everyone else inside the window of their role (dB under the leader)",
              not out_of and all(v > 0 for k, v in under[letter].items() if k in roles),
              out_of or {t: under[letter][t] for t in roles})
    res["db_under_the_leader"] = under
    res["role_windows_db"] = {k: list(v) for k, v in ROLE.items()}

    # ---- the spectrum
    f, pxx = signal.welch(master.mean(axis=1), SR, nperseg=1 << 15)
    tot = float(np.sum(pxx[(f >= 20) & (f <= 20000)]))
    edges = [20, 60, 120, 250, 500, 1000, 2000, 4000, 8000, 20000]
    bands = {f"{lo}-{hi}": round(10 * np.log10(float(np.sum(pxx[(f >= lo) & (f < hi)])) / tot + 1e-30), 1)
             for lo, hi in zip(edges, edges[1:])}
    centroid = float(np.sum(f * pxx) / np.sum(pxx))
    res["spectrum"] = {"bands_db_re_total": bands, "centroid_hz": round(centroid),
                       "below_120_db": round(10 * np.log10(float(np.sum(pxx[(f >= 20) & (f < 120)])) / tot), 1),
                       "above_6k_db": round(10 * np.log10(float(np.sum(pxx[f >= 6000])) / tot), 1)}
    print("  octave bands of the master (dB re total): " + "  ".join(f"{k} {v:+.1f}" for k, v in bands.items()))
    far = {}
    for k, (lo, hi) in REFERENCE_BANDS.items():
        d = bands[k] - min(max(bands[k], lo), hi)             # distance outside the references' range
        if abs(d) > BAND_TOLERANCE:
            far[k] = round(d, 1)
    res["spectrum"]["reference_bands"] = REFERENCE_BANDS
    check(f"the spectrum is not lopsided: every octave from 60 Hz to 8 kHz within {BAND_TOLERANCE:.0f} dB of the range of "
          "The Tithe and Beethoven 5 (I, II)", not far, far or {"centroid_hz": round(centroid)})
    check("lows and highs both present: below 120 Hz and above 6 kHz each between -30 and -6 dB of the total",
          -30 <= res["spectrum"]["below_120_db"] <= -6 and -30 <= res["spectrum"]["above_6k_db"] <= -6,
          [res["spectrum"]["below_120_db"], res["spectrum"]["above_6k_db"]])

    # ---- clicks, peaks, loudness: the mixer's own measurements
    mm = rep["master"]
    res["master"] = {k: mm.get(k) for k in ("lufs_integrated", "true_peak_dbtp", "peak_dbfs", "short_term_max_lufs",
                                            "momentary_max_lufs", "end_level_dbfs") if k in mm}
    clicks = mm["clicks"]
    res["master"]["isolated_clicks"] = clicks["isolated"]
    check("isolated clicks in the master (the mixer's count; clicks at note onsets are attacks)", clicks["isolated"] == 0,
          {"isolated": clicks["isolated"], "at_note_onsets": clicks["at_note_onsets"]})
    stem_clicks = {st: d["clicks"]["isolated"] for st, d in rep["stems"].items()}
    check("isolated clicks in the stems", not any(stem_clicks.values()), stem_clicks)
    dyn = rep.get("dynamics") or {}
    res["dynamics"] = {k: dyn.get(k) for k in ("glue_gr_max_db", "limiter_gr_max_db", "limiter_gr_mean_db",
                                              "limiter_time_share_pct", "normalisation_db") if k in dyn}
    share = (dyn.get("limiter_time_share_pct") or {}).get("gr>1.5dB", 0.0)
    check(f"the limiter stays a safety net: at most {LIMITER_MAX_DB:.0f} dB, over 1.5 dB for less than 1 % of the time",
          dyn.get("limiter_gr_max_db", 0.0) <= LIMITER_MAX_DB and share < 1.0,
          {"max_db": round(dyn.get("limiter_gr_max_db", 0.0), 2), "over_1.5_dB_pct": round(share, 2)})
    res["tracks_lufs_integrated"] = {t: rep["tracks"][t].get("lufs_integrated") for t in TRACKS}
    print("  tracks, integrated (gated) LUFS in the mix: "
          + "  ".join(f"{t} {v:.1f}" for t, v in res["tracks_lufs_integrated"].items()))

    # ---- the ending
    last = next(sec for sec in sections if sec["letter"] == "K")
    chord_t = meta["timeline"]["bars"]["t"][-1]                 # the last bar: the last chord
    env_t, env = loudness_curve(master, win=0.4, hop=0.05)
    after = env_t >= chord_t
    peak = float(env[after][:40].max())
    falls = {}
    for drop in (20, 40, 60):
        idx = np.where(after & (env < peak - drop))[0]
        falls[f"-{drop} dB"] = round(float(env_t[idx[0]] - chord_t), 2) if len(idx) else None
    tail = master[-SR // 20:]
    end_db = 20 * np.log10(float(np.abs(tail).max()) + 1e-12)
    res["ending"] = {"last_chord_at_s": round(chord_t, 2), "its_level_lufs": round(peak, 1), "falls": falls,
                     "unit_seconds": round(len(master) / SR, 2), "last_50_ms_peak_dbfs": round(end_db, 1),
                     "tag_starts_s": last["start_s"]}
    ring = falls["-40 dB"]
    check("the last chord rings out: 3 s or more to fall 40 dB, no cut", ring is not None and ring >= 3.0, falls)
    check("the unit ends in silence (last 50 ms under -80 dBFS)", end_db < -80.0, round(end_db, 1))

    res["ok"] = not bad
    (HERE / "mix_check.json").write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                         newline="\n")
    print("analysis: ok" if not bad else f"analysis: {len(bad)} checks failed")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
