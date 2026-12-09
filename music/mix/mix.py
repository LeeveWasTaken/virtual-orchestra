"""Mix and master a looping piece (the theme: loop, six stems) and its stingers, then verify everything.

FROZEN: this is the LOOP mixer, built for the first piece, a game loop. The streaming mixer (stream_mix.py, every
piece that does not loop) uses its config helpers and mix_dsp.py, so it stays as it is: change it only on purpose.
A looping piece (loop = true, mixer = "loop" in piece.toml) passes its own config (steps.mix_config, with its
paths, sections and stingers); the default is music/mix/loop_config.json (test material in music/mix/_work/loop/).

    python music/mix/mix.py --config music/pieces/<id>/mix_config.json      # a looping piece (vo mix <id> does this)
    python music/mix/mix.py --tracks music/mix/_work/theme/tracks --stingers-in music/mix/_work/stingers \
        --out music/mix/_work/theme/mix --stingers-out music/mix/_work/stingers --work-report   # test material
    python music/mix/mix.py --theme-only --dump-tracks DIR ...   # + every track's share of the master (visualizer;
                                                                  #   music/export/app_export.py runs this for you)

Theme chain (all loop-aware, see mix_dsp.py):
  dry track (loop + tail) -> fold tail onto the start -> high-pass + EQ -> gain -> seat (pan/width)
     -> stem bus dry;  send -> stem hall bus;  stage send -> stem stage bus
  stem bus = dry + circular(hall, IR) with return EQ + circular(stage ER) -> bus EQ -> slow bus compressor
     -> mono lows below 120 Hz (zero-phase, side only) -> master EQ
  master = sum of stems -> gain curve [glue compressor x normalisation x true-peak limiter] computed on the
     master and applied identically to every stem (so the stems still sum to the master)
Outputs: master + stems (48 kHz 24-bit, exactly the loop length), report.json, spectrogram and loudness plots.
Stingers: the same seating/EQ/hall/bus chain, not looped, natural tail with a fade to digital silence, matched
to the momentary-max loudness of the placeholder each replaces, true peak <= -3 dBTP.
Exit status 1 if any verification target is missed.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
import time
from pathlib import Path

MIX = Path(__file__).resolve().parent
MUSIC = MIX.parent
ROOT = MUSIC.parent
sys.path.insert(0, str(MUSIC))
sys.path.insert(0, str(MIX))

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
from scipy import signal  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import (band_balance, click_score, find_clicks, loudness_curve, lufs_integrated,  # noqa: E402
                           lufs_momentary_max, spectral_centroid, spectrogram_png, true_peak_db)
from core.dsp import db_to_amp, pan_stereo, raised_cosine  # noqa: E402
from core.reverb import hall_ir  # noqa: E402
import mix_dsp as D  # noqa: E402

ATTACK_ARTS = {"hit", "staccato", "pizzicato", "marcato", "choke", "roll", "arp"}
STRUCK = {"piano_concert", "piano_felt", "harp", "celesta", "glockenspiel", "music_box", "coins", "timpani", "taiko",
          "bass_drum", "snare", "cymbals", "fx", "synth_arp"}


def log(*a):
    print(*a, flush=True)


def db(x, floor=1e-20):
    return float(10 * np.log10(max(float(x), floor)))


def rp(p) -> Path:
    p = Path(p)
    return p if p.is_absolute() else ROOT / p


def repo_paths(x):
    """The report names files by their place in the repository, not by this machine's folders."""
    if isinstance(x, dict):
        return {k: repo_paths(v) for k, v in x.items()}
    if isinstance(x, list):
        return [repo_paths(v) for v in x]
    if isinstance(x, str) and Path(x).is_absolute() and Path(x).is_relative_to(ROOT):
        return Path(x).relative_to(ROOT).as_posix()
    return x


def r2(x, nd=2):
    if isinstance(x, dict):
        return {k: r2(v, nd) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [r2(v, nd) for v in x]
    if isinstance(x, (float, np.floating)):
        return round(float(x), nd)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


# ------------------------------------------------------------------------------------------ config / meta
def track_settings(cfg: dict, track: str, inst: str) -> dict:
    s = dict(cfg["default_instrument"])
    s.update(cfg["instruments"].get(inst, {}))
    for rule in cfg.get("track_rules", []):
        if re.search(rule["match"], track, re.IGNORECASE):
            s.update(rule["set"])
    return s


def stem_for(cfg: dict, track: str, inst: str, meta_stems: dict) -> str:
    if track in meta_stems:
        return meta_stems[track]
    for pat, stem in cfg["stem_of"]:
        if fnmatch.fnmatch(inst, pat):
            return stem
    raise SystemExit(f"no stem for track {track} ({inst}): add it to stem_of in mix_config.json")


def parse_stems(meta: dict) -> dict:
    st = meta.get("stems") or {}
    out = {}
    if isinstance(st, dict):
        for k, v in st.items():
            if isinstance(v, (list, tuple)):          # stem -> [tracks]
                for t in v:
                    out[t] = k
            elif isinstance(v, str):                  # track -> stem
                out[k] = v
    return out


def parse_sections(meta: dict, loop_s: float) -> list[dict]:
    from core import SEC_PER_BAR, SEC_PER_BEAT
    raw = meta.get("sections")
    items = []
    if isinstance(raw, dict):
        raw = [dict(v, name=k) if isinstance(v, dict) else {"name": k, "range": v} for k, v in raw.items()]
    for k, s in enumerate(raw or []):
        if isinstance(s, (list, tuple)):                       # [name, start_s, end_s]
            s = {"name": s[0], "start": s[1], "end": s[2] if len(s) > 2 else None}
        name = str(s.get("name", f"section{k + 1}"))
        a = b = None
        for ka, kb, mul, off in (("start", "end", 1.0, 0.0), ("start_s", "end_s", 1.0, 0.0),
                                 ("start_seconds", "end_seconds", 1.0, 0.0),
                                 ("start_beat", "end_beat", SEC_PER_BEAT, 0.0)):
            if s.get(ka) is not None:
                a = float(s[ka]) * mul
                b = float(s[kb]) * mul if s.get(kb) is not None else None
                break
        if a is None and s.get("start_bar") is not None:     # bars are 1-based, end_bar inclusive
            a = (float(s["start_bar"]) - 1) * SEC_PER_BAR
            b = float(s["end_bar"]) * SEC_PER_BAR if s.get("end_bar") is not None else None
        if a is None and s.get("bars") is not None:
            a = (float(s["bars"][0]) - 1) * SEC_PER_BAR
            b = float(s["bars"][1]) * SEC_PER_BAR
        if a is None and s.get("range") is not None:
            a, b = float(s["range"][0]), float(s["range"][1])
        if a is None:
            continue
        items.append({"name": name, "start": a, "end": b, "role": s.get("role")})
    items.sort(key=lambda d: d["start"])
    for i, d in enumerate(items):
        if d["end"] is None:
            d["end"] = items[i + 1]["start"] if i + 1 < len(items) else loop_s
        d["end"] = min(d["end"], loop_s)
    if not items:
        items = [{"name": "whole", "start": 0.0, "end": loop_s}]
    for d in items:
        d["role"] = d.get("role") or role_of(d["name"])
    return items


def role_of(name: str) -> str | None:
    n = name.lower()
    for role, keys in (("intro", ("intro", "opening", "prelude")),
                       ("build", ("build", "rise", "rising", "tension", "crescendo", "development", "verse")),
                       ("climax", ("climax", "peak", "tutti", "chorus", "drop", "apex", "triumph")),
                       ("resolution", ("resolution", "outro", "coda", "release", "fall", "return", "afterglow", "ending"))):
        if any(k in n for k in keys):
            return role
    return None


def load_onsets(events_path: Path, track_stem: dict) -> list[tuple[float, str, str, str]]:
    """(start s, track, instrument, articulation) of every event, for telling note attacks from clicks."""
    if not events_path or not events_path.exists():
        return []
    data = json.loads(events_path.read_text(encoding="utf-8"))
    return [(float(e["start"]), e.get("track", ""), e.get("instrument", ""), e.get("articulation", "sustain"))
            for e in data.get("events", [])]


# ------------------------------------------------------------------------------------------ per-track processing
def read_track(path: Path, icfg: dict, sr: int = SR) -> tuple[np.ndarray, dict]:
    x, fsr = sf.read(str(path), dtype="float64", always_2d=True)
    if fsr != sr:
        raise SystemExit(f"{path}: sample rate {fsr} != {sr}")
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    w = int(0.05 * sr)
    end_db = db(np.mean(x[-w:] ** 2)) if len(x) >= w else -200.0
    info = {"peak_dbfs": db(np.max(x ** 2)) if len(x) else -200.0, "dc": [float(v) for v in x.mean(axis=0)],
            "end_level_dbfs": end_db, "tail_cut": bool(end_db > icfg["tail_cut_level_dbfs"])}
    if info["tail_cut"]:                       # the render's tail was cut: fade the last bit instead of a step
        k = min(len(x), int(icfg["tail_cut_fade"] * sr))
        x[len(x) - k:] *= raised_cosine(k, False)[:, None]
    return x, info


def ride_gain(n: int, points: list, sr: int = SR) -> np.ndarray:
    """Fader ride: [[t_s, gain_db], ...] on the track's own (unfolded) timeline, raised-cosine between points,
    held before the first and after the last point. Applied before the fold, so a ride at the loop end also
    scales the release tails that fold onto bar 1: no step anywhere."""
    pts = sorted((float(t), float(g)) for t, g in points)
    g = np.full(n, pts[0][1])
    for (t0, g0), (t1, g1) in zip(pts, pts[1:]):
        a, b = int(t0 * sr), int(t1 * sr)
        if b > a:
            seg = g0 + (g1 - g0) * raised_cosine(b - a, True)
            g[max(0, a):min(n, b)] = seg[max(0, -a):max(0, -a) + min(n, b) - max(0, a)]
        g[min(n, b):] = g1
    return db_to_amp(g)


def section_weight(n: int, sections: list, which: list, xfade: float, sr: int = SR) -> np.ndarray:
    """Periodic 0..1 weight over the loop: 1 inside the sections named in `which` (by role or name), 0 elsewhere,
    raised-cosine crossfades of `xfade` s centred on each change; wraps around the loop seam."""
    on = np.zeros(n)
    for sec in sections:
        if sec.get("role") in which or sec["name"] in which:
            on[int(sec["start"] * sr):int(sec["end"] * sr)] = 1.0
    k = max(1, int(xfade * sr))
    if k > 1:                                   # moving average with a raised-cosine kernel, circular
        ker = raised_cosine(k, True) * raised_cosine(k, False)
        ker /= ker.sum()
        F = np.fft.rfft(on)
        kk = np.zeros(n)
        kk[:k] = ker
        kk = np.roll(kk, -(k // 2))
        on = np.clip(np.fft.irfft(F * np.fft.rfft(kk), n), 0.0, 1.0)
    return on


def place_track(x: np.ndarray, s: dict, strips: list, sections: list, xfade: float, eq_on: bool = True) -> tuple:
    """Main channel strip, crossfaded into alternative strips (`section_strips`) in the sections they name. Each
    strip is linear in x, so the stems still sum exactly; sends follow the active strip's send level."""
    y = place(x, s, True, eq_on)
    hs = y * db_to_amp(s["send"]) if s.get("send") is not None else np.zeros_like(y)
    ss = y * db_to_amp(s["stage"]) if s.get("stage") is not None else np.zeros_like(y)
    used = []
    for st in strips:
        alt = dict(s)
        alt.update({k: v for k, v in st.items() if k not in ("sections", "_doc")})
        w = section_weight(len(x), sections, st["sections"], xfade)[:, None]
        if not np.any(w):
            continue
        ya = place(x, alt, True, eq_on)
        y = y * (1 - w) + ya * w
        hs = hs * (1 - w) + (ya * db_to_amp(alt["send"]) if alt.get("send") is not None else 0.0) * w
        ss = ss * (1 - w) + (ya * db_to_amp(alt["stage"]) if alt.get("stage") is not None else 0.0) * w
        used.append(st)
    return y, hs, ss, used


def place(x: np.ndarray, s: dict, periodic: bool, eq_on: bool = True) -> np.ndarray:
    if eq_on:
        sos = D.make_sos(s.get("hpf"), s.get("eq"), s.get("lpf"))
        x = D.sosfilt_periodic(sos, x, periodic)
    x = x * db_to_amp(s.get("gain", 0.0))
    return pan_stereo(x, s.get("pan", 0.0), s.get("width", 1.0))


def bus_process(dry, hall_send, stage_send, bcfg, hcfg, hall_conv, stage_conv, periodic, master_cfg, flat=False,
                record: dict | None = None, replay: dict | None = None):
    """stem bus: dry + hall return + stage ER -> bus EQ -> bus compressor -> mono lows -> master EQ (all linear
    except the compressor, so the stems still add up to the master).
    record: if given, receives the compressor's gain curve ("comp_gain_db", None when the compressor is off).
    replay: a record from this stem's own pass; its gain curve is applied instead of running the compressor. Used to
    push ONE track's share of the stem through the identical chain (--dump-tracks): every other stage is linear,
    so the shares of all the stem's tracks add up to the stem."""
    x = dry.copy()
    if hall_send is not None and np.any(hall_send):
        wet = hall_conv(hall_send)
        if not flat:
            wet = D.sosfilt_periodic(D.make_sos(hcfg.get("return_hpf"), hcfg.get("return_eq")), wet, periodic)
        x[: len(wet)] += wet[: len(x)]
    if stage_send is not None and np.any(stage_send):
        er = stage_conv(stage_send)
        x[: len(er)] += er[: len(x)]
    info = {}
    if flat:
        return x * db_to_amp(bcfg.get("gain", 0.0)), info
    x = D.sosfilt_periodic(D.make_sos(None, bcfg.get("eq")), x, periodic)
    c = bcfg.get("comp")
    if replay is not None:
        if replay.get("comp_gain_db") is not None:
            x = x * db_to_amp(replay["comp_gain_db"])[:, None]
    elif c and np.any(x):
        lu = lufs_integrated(x)
        thr = lu + c["threshold_rel"]
        gdb = D.compressor_gain_db(x, thr, c["ratio"], c.get("knee", 6.0), c["attack"], c["release"], c.get("rms_time", 0.05), periodic)
        x = x * db_to_amp(gdb)[:, None]
        info = {"threshold_lufs": thr, "gr_max_db": float(-gdb.min()), "gr_mean_db": float(-gdb.mean()),
                "gr_p95_db": float(-np.percentile(gdb, 5))}
        if record is not None:
            record["comp_gain_db"] = gdb
    if record is not None:
        record.setdefault("comp_gain_db", None)
    x = x * db_to_amp(bcfg.get("gain", 0.0))
    x = D.zero_phase_side_highpass(x, master_cfg.get("mono_bass_hz", 0), periodic)
    x = D.sosfilt_periodic(D.make_sos(None, master_cfg.get("eq")), x, periodic)
    return x, info


# ------------------------------------------------------------------------------------------ measurements
def periodic_pad(x: np.ndarray, pad: int) -> np.ndarray:
    n = len(x)
    pad = min(pad, n)
    return np.concatenate([x[n - pad:], x, x[:pad]], axis=0)


def st_curve(x: np.ndarray, win: float, hop: float, periodic: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """loudness curve with window centres covering [0, len) of a loop (windows wrap around the seam)."""
    n = len(x)
    if not periodic:
        return loudness_curve(x, win, hop)
    pad = int((win / 2 + 3.0) * SR)
    t, l = loudness_curve(periodic_pad(x, pad), win, hop)
    t = t - min(pad, n) / SR
    keep = (t >= 0) & (t < n / SR)
    return t[keep], l[keep]


def section_mask(t, sec):
    return (t >= sec["start"]) & (t < sec["end"])


def energy_lufs(z: np.ndarray) -> float:
    return -0.691 + db(np.mean(z)) if len(z) else -120.0


def band_share(x: np.ndarray, lo: float, hi: float) -> float:
    m = x.mean(axis=1) if x.ndim == 2 else x
    if not np.any(m):
        return -120.0
    f, p = signal.welch(m, SR, nperseg=8192)
    return db(p[(f >= lo) & (f < hi)].sum() / (p.sum() + 1e-30))


def darkness(x: np.ndarray) -> dict:
    """How dark: spectral centroid (Hz) and the share of energy above 2 and 4 kHz (%)."""
    return {"centroid_hz": spectral_centroid(x), "above_2k_pct": 100 * 10 ** (band_share(x, 2000, 24000) / 10),
            "above_4k_pct": 100 * 10 ** (band_share(x, 4000, 24000) / 10)}


def seam_checks(x: np.ndarray, onsets_near: list, sr: int = SR) -> dict:
    n = len(x)
    pad = int(0.5 * sr)
    z = np.concatenate([x[n - pad:], x[:pad]], axis=0)
    cs = click_score(z, pad / sr)
    zp = D.kweight_power(x, periodic=True)
    w = int(0.4 * sr)
    m_last = energy_lufs(zp[n - w:])
    m_first = energy_lufs(zp[:w])
    nb = int(0.05 * sr)
    zz = np.concatenate([x[n - nb:], x[:nb]], axis=0)
    d = np.abs(np.diff(zz, axis=0)).max(axis=1)
    seam_jump = float(d[nb - 1])
    neigh = np.delete(d, nb - 1)
    ratio = seam_jump / (float(neigh.max()) + 1e-12)
    return {"click_score_db": cs, "momentary_last_400ms": m_last, "momentary_first_400ms": m_first,
            "momentary_diff_db": abs(m_last - m_first), "seam_jump": seam_jump, "max_neighbour_jump": float(neigh.max()),
            "jump_ratio": ratio, "onsets_at_seam": onsets_near}


def clicks_periodic(x: np.ndarray, onsets: list, periodic: bool = True, tol: float = 0.015) -> dict:
    n = len(x)
    if periodic:
        pad = int(1.0 * SR)
        hits = find_clicks(periodic_pad(x, pad))
        hits = [((t - pad / SR) % (n / SR), d) for t, d in hits if pad / SR <= t < pad / SR + n / SR]
    else:
        hits = find_clicks(x)
    L = n / SR
    attack, isolated = [], []
    for t, d in hits:
        near = [o for o in onsets if min(abs(o[0] - t), L - abs(o[0] - t)) <= tol] if periodic else \
            [o for o in onsets if abs(o[0] - t) <= tol]
        (attack if near else isolated).append({"t": round(t, 3), "db": round(d, 1),
                                               "near": sorted({f"{o[1]}:{o[3]}" for o in near})[:4]})
    return {"isolated": len(isolated), "at_note_onsets": len(attack), "isolated_list": isolated[:20],
            "onset_list": attack[:20]}


def write_wav(path: Path, x: np.ndarray):
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.asarray(x, dtype=np.float64), SR, subtype="PCM_24")


def read_wav(path: Path) -> np.ndarray:
    return sf.read(str(path), dtype="float64", always_2d=True)[0]


def loudness_plot(path: Path, curves: dict, sections: list, title: str):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(14, 5))
    colors = {"master": "#1f1f1f", "synth": "#8e44ad", "keys": "#2e86c1", "choir": "#17a589", "high": "#d4ac0d",
              "low": "#ca6f1e", "perc": "#c0392b"}
    top = -100
    for name, (t, l) in curves.items():
        ax.plot(t, l, lw=2.2 if name == "master" else 1.1, color=colors.get(name), label=name,
                alpha=1.0 if name == "master" else 0.85)
        top = max(top, float(np.max(l)))
    for s in sections:
        ax.axvline(s["start"], color="#888", lw=0.8, ls="--")
        ax.text(s["start"] + 0.3, top + 1.5, s["name"], fontsize=9, color="#444")
    ax.set_ylim(top - 40, top + 4)
    ax.set_xlabel("s")
    ax.set_ylabel("short-term loudness, LUFS (3 s)")
    ax.set_title(title)
    ax.grid(alpha=0.3)
    ax.legend(loc="lower right", ncol=7, fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)


# ------------------------------------------------------------------------------------------ dynamics: master gain curve
def master_gain_curve(master_lin: np.ndarray, mcfg: dict, periodic: bool, target: float, target_kind: str = "integrated",
                      ceiling: float | None = None, glue_cfg: dict | None = None) -> tuple[np.ndarray, dict]:
    """Gain curve (dB per sample) = glue + normalisation + true-peak limiter, computed on the full mix."""
    lim = mcfg["limiter"]
    ceiling = lim["ceiling_dbtp"] if ceiling is None else ceiling
    gc = glue_cfg if glue_cfg is not None else mcfg.get("glue")
    info = {}
    if gc:
        lu = lufs_integrated(master_lin)
        g_glue = D.compressor_gain_db(master_lin, lu + gc["threshold_rel"], gc["ratio"], gc.get("knee", 6.0),
                                      gc["attack"], gc["release"], gc.get("rms_time", 0.1), periodic)
    else:
        g_glue = np.zeros(len(master_lin))
    info["glue_gr_max_db"] = float(-g_glue.min())
    info["glue_gr_mean_db"] = float(-g_glue.mean())
    x1 = master_lin * db_to_amp(g_glue)[:, None]
    env = D.true_peak_envelope(x1, periodic)
    meas = (lambda y: lufs_integrated(y)) if target_kind == "integrated" else (lambda y: lufs_momentary_max(y))
    G = target - meas(x1)
    eff_ceiling = ceiling - 0.05
    for it in range(8):
        g_lim = D.limiter_gain_db(env * db_to_amp(G), eff_ceiling, lim["lookahead"], lim["release"], periodic)
        y = x1 * db_to_amp(G + g_lim)[:, None]
        lu = meas(y)
        tp = true_peak_db(y)
        err = target - lu
        if tp > ceiling:
            eff_ceiling -= (tp - ceiling) + 0.02
        if abs(err) < 0.02 and tp <= ceiling:
            break
        G += err
    worst, gl = [], g_lim.copy()
    for _ in range(6):                          # where the limiter works hardest (for tuning the perc bus / balance)
        i = int(np.argmin(gl))
        if gl[i] > -0.5:
            break
        worst.append({"t": round(i / SR, 3), "gr_db": round(float(-gl[i]), 2)})
        gl[max(0, i - SR // 2): i + SR // 2] = 0.0
    info["limiter_worst"] = worst
    info.update({"normalisation_db": float(G), "limiter_gr_max_db": float(-g_lim.min()),
                 "limiter_gr_mean_db": float(-g_lim.mean()),
                 "limiter_active_share": float(np.mean(g_lim < -0.5)),
                 "limiter_time_share_pct": {"gr>0.1dB": float(100 * np.mean(g_lim < -0.1)), "gr>0.5dB": float(100 * np.mean(g_lim < -0.5)),
                                            "gr>1.5dB": float(100 * np.mean(g_lim < -1.5)), "gr>3dB": float(100 * np.mean(g_lim < -3.0))},
                 "iterations": it + 1,
                 "limiter_ceiling_dbtp": float(eff_ceiling)})
    return g_glue + G + g_lim, info


# ------------------------------------------------------------------------------------------ theme
def mix_theme(cfg: dict, a) -> tuple[dict, list]:
    t_start = time.time()
    tracks_dir = rp(a.tracks or cfg["paths"]["tracks"])
    out_dir = rp(a.out or cfg["paths"]["out"])
    if not (tracks_dir / "tracks.json").exists():
        raise SystemExit(f"no rendered theme at {tracks_dir} (tracks.json missing): run "
                         f"`python music/vo.py render <piece>`")
    tj = json.loads((tracks_dir / "tracks.json").read_text(encoding="utf-8"))
    meta = dict(tj.get("meta") or {})
    ev_path = rp(a.events) if a.events else rp(cfg["paths"]["events"])
    if ev_path.exists():
        em = json.loads(ev_path.read_text(encoding="utf-8")).get("meta", {})
        for k, v in em.items():
            meta.setdefault(k, v)
    lp = meta.get("loop") if isinstance(meta.get("loop"), dict) else {}
    loop_s = float(meta.get("loop_end_seconds") or meta.get("loop_end") or lp.get("end_s") or tj["length_seconds"])
    if float(lp.get("start_s", 0.0) or 0.0) != 0.0:
        raise SystemExit(f"loop start {lp['start_s']} s: the mixer expects loops that start at 0 (CONTRACT section 8)")
    N = int(round(loop_s * SR))
    sections = parse_sections(meta, loop_s)
    meta_stems = parse_stems(meta)
    stems = cfg["stems"]
    log(f"theme: {len(tj['tracks'])} tracks from {tracks_dir.relative_to(ROOT) if tracks_dir.is_relative_to(ROOT) else tracks_dir}, "
        f"loop {loop_s:.3f} s = {N} samples, sections: " + ", ".join(f"{s['name']} {s['start']:.1f}-{s['end']:.1f}" for s in sections))

    # ---- shared rooms
    hc = cfg["hall"]
    hir = hall_ir(hc["rt60"], hc["predelay"], None, hc["seed"], True, hc["brightness"])
    hall = D.CircularConvolver(hir, N)
    sc = cfg["stage"]
    stage = D.CircularConvolver(D.stage_ir(sc["length"], sc["seed"], sc["taps"]), N)

    # ---- tracks -> stem buses
    track_stem = {}
    by_stem: dict[str, list] = {s: [] for s in stems}
    for tr, info in sorted(tj["tracks"].items()):
        st = stem_for(cfg, tr, info["instrument"], meta_stems)
        if st not in by_stem:
            raise SystemExit(f"track {tr}: unknown stem {st}")
        by_stem[st].append(tr)
        track_stem[tr] = st
    onsets = load_onsets(ev_path, track_stem)
    lo, hi = cfg["checks"]["low_mid_band_hz"]
    bp = signal.butter(4, [lo, hi], "band", fs=SR, output="sos")
    sec_bounds = [(int(s["start"] * SR), int(s["end"] * SR)) for s in sections]
    track_rep = {}
    owners = {}
    own_sos = {f"{a}-{b} Hz": signal.butter(4, [a, b], "band", fs=SR, output="sos") for a, b in cfg["checks"]["ownership_bands_hz"]}
    stem_bus, stem_info, comp_rec = {}, {}, {}
    flat_dry = np.zeros((N, 2))
    flat_send = np.zeros((N, 2))
    for st in stems:
        dry = np.zeros((N, 2))
        hsend = np.zeros((N, 2))
        ssend = np.zeros((N, 2))
        for tr in by_stem[st]:
            inst = tj["tracks"][tr]["instrument"]
            raw, rinfo = read_track(tracks_dir / tj["tracks"][tr]["file"], cfg["input"])
            if tr in cfg.get("rides", {}) and not tr.startswith("_"):
                raw *= ride_gain(len(raw), cfg["rides"][tr])[:, None]
                rinfo["ride"] = cfg["rides"][tr]
            folded_energy = float(np.sum(raw[N:] ** 2))
            x = D.fold(raw, N)
            del raw
            s = track_settings(cfg, tr, inst)
            strips = [v for k, v in cfg.get("section_strips", {}).items() if k == tr and not k.startswith("_")]
            strips = strips[0] if strips else []
            y, hs_t, ss_t, used = place_track(x, s, strips, sections, cfg.get("section_xfade", 1.0), True)
            yf, hs_f, _, _ = place_track(x, s, strips, sections, cfg.get("section_xfade", 1.0), False)
            dry += y
            flat_dry += yf
            hsend += hs_t
            flat_send += hs_f
            ssend += ss_t
            del hs_t, ss_t, hs_f
            # low-mid band energy per section, before/after EQ (dry, after gain/seat)
            bm_a = signal.sosfilt(bp, y.mean(axis=1))
            bm_b = signal.sosfilt(bp, yf.mean(axis=1))
            lm = {}
            for sec, (s0, s1) in zip(sections, sec_bounds):
                lm[sec["name"]] = {"after": db(np.mean(bm_a[s0:s1] ** 2)), "before": db(np.mean(bm_b[s0:s1] ** 2))}
            own = {}
            for bname, sos_o in own_sos.items():
                e = signal.sosfilt(sos_o, y.mean(axis=1)) ** 2
                own[bname] = [float(np.mean(e[s0:s1])) for s0, s1 in sec_bounds]
            owners[tr] = own
            rinfo.update({"instrument": inst, "stem": st, "settings": {k: s.get(k) for k in ("gain", "pan", "width", "send", "stage", "hpf", "lpf")},
                          "section_strips": used,
                          "lufs_folded_dry": lufs_integrated(x), "folded_tail_db": db(folded_energy / (np.sum(x ** 2) + 1e-30)),
                          "seam_click_score_dry": click_score(np.concatenate([x[-SR // 2:], x[:SR // 2]]), 0.5),
                          "lufs_placed": lufs_integrated(y), "low_mid_db_by_section": lm})
            track_rep[tr] = rinfo
            flags = []
            if rinfo["tail_cut"]:
                flags.append(f"tail cut (end {rinfo['end_level_dbfs']:.0f} dBFS)")
            if max(abs(v) for v in rinfo["dc"]) > 1e-3:
                flags.append(f"DC {max(abs(v) for v in rinfo['dc']):.4f}")
            log(f"  {tr:<16} {inst:<14} -> {st:<5} peak {rinfo['peak_dbfs']:6.1f} dBFS  dry {rinfo['lufs_folded_dry']:6.1f} LUFS  "
                f"placed {rinfo['lufs_placed']:6.1f}  {'  '.join(flags)}")
        comp_rec[st] = {}
        y, binfo = bus_process(dry, hsend, ssend, cfg["stem_bus"][st], hc, hall, stage, True, cfg["master"], record=comp_rec[st])
        stem_bus[st] = y
        stem_info[st] = {"tracks": by_stem[st], "bus_comp": binfo}
        del dry, hsend, ssend
    master_lin = sum(stem_bus[s] for s in stems)

    # ---- flat reference (no HPF/EQ anywhere, plain hall return): for the before/after spectral comparison
    flat = flat_dry + hall(flat_send)
    del flat_dry, flat_send

    # ---- master dynamics: one gain curve for master and stems
    gdb, dyn = master_gain_curve(master_lin, cfg["master"], True, cfg["master"]["target_lufs"])
    g = db_to_amp(gdb)[:, None]
    master = master_lin * g
    stems_out = {s: stem_bus[s] * g for s in stems}
    flat *= db_to_amp(cfg["master"]["target_lufs"] - lufs_integrated(flat))
    log(f"master: glue GR max {dyn['glue_gr_max_db']:.1f} dB, normalisation {dyn['normalisation_db']:+.1f} dB, "
        f"limiter GR max {dyn['limiter_gr_max_db']:.1f} dB (active {100 * dyn['limiter_active_share']:.1f} % of the time)")

    # ---- optional: every track's share of the master (for the visualizer's mute/solo); changes nothing above
    dump = None
    if getattr(a, "dump_tracks", None):
        dump = dump_track_shares(cfg, rp(a.dump_tracks), tracks_dir, tj, by_stem, sections, comp_rec, hall, stage,
                                 g, master, stems_out, N)
    # ---- write
    out_dir.mkdir(parents=True, exist_ok=True)
    mpath = out_dir / "music_theme.wav"
    write_wav(mpath, master)
    spaths = {s: out_dir / "stems" / f"music_theme_{s}.wav" for s in stems}
    for s in stems:
        write_wav(spaths[s], stems_out[s])
    # ---- verify on the files as written (24-bit)
    M = read_wav(mpath)
    S = {s: read_wav(spaths[s]) for s in stems}
    rep, checks = verify_theme(cfg, M, S, flat, sections, onsets, track_stem, N, stem_info)
    rep["tracks"] = track_rep
    rep["dynamics"] = dyn
    # low-mid crowding: how many tracks put energy into 200-500 Hz within 10 dB of the strongest one, per section
    for sec in sections:
        for when in ("before", "after"):
            lv = {t: d["low_mid_db_by_section"][sec["name"]][when] for t, d in track_rep.items()}
            top = max(lv.values()) if lv else -200
            crowd = sorted([t for t, v in lv.items() if v > top - 10 and v > -100], key=lambda t: -lv[t])
            rep["sections"][sec["name"]][f"low_mid_crowding_{when}"] = {"count_within_10db": len(crowd), "tracks": crowd[:8]}
    # who owns each low band in each section (share of the band's dry energy, after EQ/gain/seat)
    for j, sec in enumerate(sections):
        d = {}
        for bname in own_sos:
            tot = sum(owners[t][bname][j] for t in owners) + 1e-30
            top = sorted(owners, key=lambda t: -owners[t][bname][j])[:4]
            d[bname] = {t: round(100 * owners[t][bname][j] / tot, 1) for t in top if owners[t][bname][j] / tot > 0.02}
        rep["sections"][sec["name"]]["band_owners_pct"] = d
    rep["material"] = {"tracks_dir": str(tracks_dir), "events": str(ev_path) if ev_path.exists() else None,
                       "loop_seconds": loop_s, "loop_samples": N, "sections": sections, "stems": by_stem,
                       "files": {"master": str(mpath), **{s: str(p) for s, p in spaths.items()}}}
    # ---- pictures
    spec_path = rp(a.spectrogram or cfg["paths"]["spectrogram"])
    spectrogram_png(M, spec_path, title=f"music_theme master ({loop_s:.1f} s loop, {rep['master']['lufs_integrated']:.1f} LUFS)",
                    marks=[(s["start"], s["name"]) for s in sections])
    curves = {"master": st_curve(M, 3.0, 0.25)}
    for s in stems:
        if np.any(S[s]):
            curves[s] = st_curve(S[s], 3.0, 0.25)
    lp = rp(a.loudness_plot or cfg["paths"]["loudness_plot"])
    loudness_plot(lp, curves, sections, "short-term loudness: master and stems")
    rep["pictures"] = {"spectrogram": str(spec_path), "loudness": str(lp)}
    if dump is not None:
        rep["track_dump"] = dump
        checks.append({"check": "track shares sum to master (residual re master RMS)",
                       "pass": dump["sum_residual_db"] < cfg["checks"]["stem_residual_db"], "value": r2(dump["sum_residual_db"]),
                       "target": f"< {cfg['checks']['stem_residual_db']} dB"})
    rep["seconds"] = time.time() - t_start
    return rep, checks


def dump_track_shares(cfg, dump_dir: Path, tracks_dir: Path, tj: dict, by_stem: dict, sections: list, comp_rec: dict,
                      hall, stage, g: np.ndarray, master: np.ndarray, stems_out: dict, N: int) -> dict:
    """Write each theme track's share of the master as float32 WAV (loop length): the track's channel strip and seat,
    its hall and stage sends, its stem bus (EQ, the stem compressor's gain curve as recorded on the whole stem, mono
    lows, master EQ) and the master gain curve. Every stage is linear given those two recorded gain curves, so the
    shares add up to their stem and to the master (up to float rounding). Nothing written by the normal mix changes."""
    dump_dir.mkdir(parents=True, exist_ok=True)
    hc = cfg["hall"]
    total = np.zeros((N, 2))
    files, stem_res = {}, {}
    for st, trs in by_stem.items():
        stem_sum = np.zeros((N, 2))
        for tr in trs:
            inst = tj["tracks"][tr]["instrument"]
            raw, _ = read_track(tracks_dir / tj["tracks"][tr]["file"], cfg["input"])
            if tr in cfg.get("rides", {}) and not tr.startswith("_"):
                raw *= ride_gain(len(raw), cfg["rides"][tr])[:, None]
            x = D.fold(raw, N)
            del raw
            s = track_settings(cfg, tr, inst)
            strips = [v for k, v in cfg.get("section_strips", {}).items() if k == tr and not k.startswith("_")]
            strips = strips[0] if strips else []
            y, hs, ss, _ = place_track(x, s, strips, sections, cfg.get("section_xfade", 1.0), True)
            z, _ = bus_process(y, hs, ss, cfg["stem_bus"][st], hc, hall, stage, True, cfg["master"], replay=comp_rec[st])
            z *= g
            stem_sum += z
            path = dump_dir / f"{tr}.wav"
            sf.write(str(path), z.astype(np.float32), SR, subtype="FLOAT")
            peak = float(np.max(np.abs(z)))
            files[tr] = {"file": path.name, "stem": st, "instrument": inst,
                         "pan": s.get("pan"), "width": s.get("width"), "send": s.get("send"), "stage": s.get("stage"),
                         "lufs_integrated": lufs_integrated(z) if peak > 0 else -120.0, "peak_dbfs": db(peak ** 2)}
            log(f"  dump {tr:<16} -> {st:<5} {files[tr]['lufs_integrated']:6.1f} LUFS  peak {files[tr]['peak_dbfs']:6.1f} dBFS")
            del x, y, hs, ss, z
        ref = stems_out[st]
        stem_res[st] = db(np.mean((stem_sum - ref) ** 2) / (np.mean(ref ** 2) + 1e-30)) if np.any(ref) else -200.0
        total += stem_sum
    res = db(np.mean((total - master) ** 2) / (np.mean(master ** 2) + 1e-30))
    info = {"dir": str(dump_dir), "tracks": files, "stem_sum_residual_db": stem_res, "sum_residual_db": res,
            "sum_residual_peak_dbfs": db(np.max((total - master) ** 2)), "loop_samples": N, "sample_rate": SR}
    (dump_dir / "dump.json").write_text(json.dumps(r2(info, 4), indent=1), encoding="utf-8", newline="\n")
    log(f"track shares: {len(files)} tracks -> {dump_dir}, sum residual re master {res:.1f} dB "
        f"(per stem: " + ", ".join(f"{k} {v:.0f}" for k, v in stem_res.items()) + ")")
    return info


def verify_theme(cfg, M, S, flat, sections, onsets, track_stem, N, stem_info):
    ck = cfg["checks"]
    checks = []

    def check(name, ok, value, target):
        checks.append({"check": name, "pass": bool(ok), "value": r2(value), "target": target})

    rep = {"master": {}, "stems": {}, "sections": {}}
    m = rep["master"]
    m["lufs_integrated"] = lufs_integrated(M)
    m["true_peak_dbtp"] = true_peak_db(M)
    m["sample_peak_dbfs"] = db(np.max(M ** 2))
    tgt = cfg["master"]["target_lufs"]
    check("master integrated loudness", abs(m["lufs_integrated"] - tgt) <= ck["lufs_tolerance"], m["lufs_integrated"], f"{tgt} +-{ck['lufs_tolerance']} LUFS")
    check("master true peak", m["true_peak_dbtp"] <= ck["max_true_peak_dbtp"], m["true_peak_dbtp"], f"<= {ck['max_true_peak_dbtp']} dBTP")
    check("master no sample >= 0 dBFS", m["sample_peak_dbfs"] < 0, m["sample_peak_dbfs"], "< 0 dBFS")
    # spectrum, before (flat) / after
    lo, hi = ck["low_mid_band_hz"]
    m["band_balance"] = band_balance(M)
    m["band_balance_flat_mix"] = band_balance(flat)
    m["low_mid_share_db"] = band_share(M, lo, hi)
    m["low_mid_share_flat_db"] = band_share(flat, lo, hi)
    m["darkness"] = darkness(M)
    bl = cfg["paths"].get("darkness_baseline")
    if bl and rp(bl).exists():
        m["darkness_baseline"] = json.loads(rp(bl).read_text(encoding="utf-8"))
    # small speakers: the master through a high-pass (laptop / phone), loudness lost per section
    hp_sos = signal.butter(4, ck["small_speaker_hpf_hz"], "high", fs=SR, output="sos")
    MH = D.sosfilt_periodic(hp_sos, M, True)
    zH = D.kweight_power(MH, True)
    eM, eH = (M ** 2).sum(axis=1), (MH ** 2).sum(axis=1)
    zP = D.kweight_power(D.sosfilt_periodic(signal.butter(4, 300, "high", fs=SR, output="sos"), M, True), True)
    del MH
    # short-term curve and sections
    t3, l3 = st_curve(M, 3.0, 0.5)
    m["short_term_curve"] = {"t": r2(t3.tolist(), 1), "lufs": r2(l3.tolist(), 1)}
    zM = D.kweight_power(M, True)
    zF = D.kweight_power(flat, True)
    secrep = {}
    for sec in sections:
        s0, s1 = int(sec["start"] * SR), int(sec["end"] * SR)
        mk = section_mask(t3, sec)
        sl = l3[mk]
        d = {"start": sec["start"], "end": sec["end"], "role": sec["role"],
             "loudness_lufs": energy_lufs(zM[s0:s1]),
             "short_term_mean": float(np.mean(sl)) if len(sl) else None,
             "short_term_median": float(np.median(sl)) if len(sl) else None,
             "short_term_max": float(np.max(sl)) if len(sl) else None,
             "short_term_min": float(np.min(sl)) if len(sl) else None,
             "short_term_slope_db_per_bar": float(np.polyfit(t3[mk], sl, 1)[0] * 2.5) if len(sl) > 2 else None,
             "band_balance": band_balance(M[s0:s1]),
             "band_balance_flat_mix": band_balance(flat[s0:s1]),
             "low_mid_share_db": band_share(M[s0:s1], lo, hi),
             "below_500_pct": 100 * 10 ** (band_share(M[s0:s1], 0, 500) / 10),
             "below_500_pct_flat_mix": 100 * 10 ** (band_share(flat[s0:s1], 0, 500) / 10),
             "above_4k_pct": 100 * 10 ** (band_share(M[s0:s1], 4000, 24000) / 10),
             "low_mid_share_flat_db": band_share(flat[s0:s1], lo, hi),
             "flat_loudness_lufs": energy_lufs(zF[s0:s1]),
             "darkness": darkness(M[s0:s1]),
             "small_speaker_lufs": energy_lufs(zH[s0:s1]),
             "small_speaker_loss_db": energy_lufs(zM[s0:s1]) - energy_lufs(zH[s0:s1]),
             "small_speaker_energy_loss_db": db(np.mean(eM[s0:s1])) - db(np.mean(eH[s0:s1])),
             "phone_300hz_loss_db": energy_lufs(zM[s0:s1]) - energy_lufs(zP[s0:s1])}
        secrep[sec["name"]] = d
        check(f"small speakers ({ck['small_speaker_hpf_hz']} Hz high-pass): {sec['name']}", d["small_speaker_loss_db"] <= ck["small_speaker_max_loss_db"],
              d["small_speaker_loss_db"], f"loses <= {ck['small_speaker_max_loss_db']} dB")
    rep["sections"] = secrep
    # arc
    roles = {}
    for name, d in secrep.items():
        if d["role"]:
            roles.setdefault(d["role"], []).append(d["loudness_lufs"])
    rl = {k: float(10 * np.log10(np.mean(10 ** (np.array(v) / 10)))) for k, v in roles.items()}
    louds = [d["loudness_lufs"] for d in secrep.values()]
    arc = {"by_role": rl, "range_db": float(max(louds) - min(louds)) if louds else 0.0}
    flags = []
    if arc["range_db"] < ck["arc_min_range_db"]:
        flags.append(f"flat arc: sections span only {arc['range_db']:.1f} dB")
    if "climax" in rl and any(rl["climax"] < v for k, v in rl.items() if k != "climax"):
        flags.append("climax is not the loudest section")
    if "intro" in rl and "climax" in rl and rl["intro"] > rl["climax"] - ck["arc_min_range_db"]:
        flags.append("intro not clearly quieter than the climax")
    if "resolution" in rl and "climax" in rl and rl["resolution"] > rl["climax"] - 1.0:
        flags.append("resolution does not fall back from the climax")
    builds = [d for d in secrep.values() if d["role"] == "build"]
    if builds and any((d["short_term_slope_db_per_bar"] or 0) <= 0 for d in builds):
        flags.append("build does not rise")
    if "build" in rl and "intro" in rl and rl["build"] <= rl["intro"]:
        flags.append("build not louder than the intro")
    arc["flags"] = flags
    arc["roles_known"] = sorted(rl)
    rep["arc"] = arc
    check("loudness arc (intro < build < climax > resolution)", not flags, arc["by_role"] or arc["range_db"], "follows the arc, range >= 3 dB")
    # seam
    L = N / SR
    near = sorted({f"{tr}:{art}@{t:.3f}" for (t, tr, inst, art) in onsets
                   if (min(t, L - t) < 0.010 or abs(t - L) < 0.010) and (art in ATTACK_ARTS or inst in STRUCK)})
    sm = seam_checks(M, near)
    from core import SEC_PER_BAR
    w4, bar = int(0.4 * SR), int(round(SEC_PER_BAR * SR))
    steps = [abs(energy_lufs(zM[t:t + w4]) - energy_lufs(np.take(zM, range(t - w4, t), mode="wrap"))) for t in range(0, N, bar)]
    sm["bar_line_steps_db"] = {"median": float(np.median(steps)), "p75": float(np.percentile(steps, 75)), "max": float(np.max(steps)),
                               "seam_rank": int(np.sum(np.array(steps) < sm["momentary_diff_db"])), "bar_lines": len(steps)}
    m["seam"] = sm
    click_ok = sm["click_score_db"] < ck["seam_click_db"] or bool(near)
    check("seam click score (master)", click_ok, sm["click_score_db"],
          f"< {ck['seam_click_db']} dB" + (" (n/a: note attack at the seam)" if near else ""))
    check("seam momentary loudness last vs first 400 ms", sm["momentary_diff_db"] < ck["seam_momentary_diff_db"], sm["momentary_diff_db"], f"< {ck['seam_momentary_diff_db']} dB")
    check("seam sample jump vs neighbours (master)", sm["jump_ratio"] <= ck["seam_jump_ratio"], sm["jump_ratio"], f"<= {ck['seam_jump_ratio']} x max neighbour jump")
    # clicks
    m["clicks"] = clicks_periodic(M, onsets)
    check("master isolated clicks", m["clicks"]["isolated"] == 0, m["clicks"]["isolated"], "0")
    # stems
    tot = np.zeros_like(M)
    for s, x in S.items():
        tot += x
        on_s = [o for o in onsets if track_stem.get(o[1]) == s]
        d = {"tracks": stem_info[s]["tracks"], "bus_comp": stem_info[s]["bus_comp"]}
        if np.any(x):
            d.update({"lufs_integrated": lufs_integrated(x), "true_peak_dbtp": true_peak_db(x),
                      "sample_peak_dbfs": db(np.max(x ** 2)), "band_balance": band_balance(x)})
            z = D.kweight_power(x, True)
            tm, lm = st_curve(x, 0.4, 0.1)
            per = {}
            for sec in sections:
                s0, s1 = int(sec["start"] * SR), int(sec["end"] * SR)
                mk = section_mask(tm, sec)
                lsec = energy_lufs(z[s0:s1])
                per[sec["name"]] = {"loudness_lufs": lsec, "re_master_db": lsec - secrep[sec["name"]]["loudness_lufs"],
                                    "activity": float(np.mean(lm[mk] > -50.0)) if mk.any() else 0.0}
            d["sections"] = per
            near_s = [n_ for n_ in near if track_stem.get(n_.split(":")[0]) == s]
            sms = seam_checks(x, near_s)
            d["seam"] = sms
            d["clicks"] = clicks_periodic(x, on_s)
            check(f"stem {s}: no sample >= 0 dBFS", d["sample_peak_dbfs"] < 0, d["sample_peak_dbfs"], "< 0 dBFS")
            check(f"stem {s}: true peak", d["true_peak_dbtp"] <= ck["max_true_peak_dbtp"], d["true_peak_dbtp"], f"<= {ck['max_true_peak_dbtp']} dBTP")
            check(f"stem {s}: seam click score", sms["click_score_db"] < ck["seam_click_db"] or bool(near_s), sms["click_score_db"],
                  f"< {ck['seam_click_db']} dB" + (" (n/a: note attack at the seam)" if near_s else ""))
            check(f"stem {s}: seam sample jump", sms["jump_ratio"] <= ck["seam_jump_ratio"], sms["jump_ratio"], f"<= {ck['seam_jump_ratio']}")
            check(f"stem {s}: isolated clicks", d["clicks"]["isolated"] == 0, d["clicks"]["isolated"], "0")
        else:
            d["empty"] = True
        rep["stems"][s] = d
    res = tot - M
    rms_m = np.sqrt(np.mean(M ** 2))
    rep["stems_sum_residual_db"] = db(np.mean(res ** 2) / (rms_m ** 2 + 1e-30))
    rep["stems_sum_residual_peak_dbfs"] = db(np.max(res ** 2))
    check("stems sum to master (residual re master RMS)", rep["stems_sum_residual_db"] < ck["stem_residual_db"], rep["stems_sum_residual_db"], f"< {ck['stem_residual_db']} dB")
    check("stems sample-aligned, same length as master", all(len(x) == len(M) == N for x in S.values()), len(M), f"{N} samples")
    return rep, checks


# ------------------------------------------------------------------------------------------ stingers
def mix_stinger(cfg: dict, name: str, tracks_dir: Path, out_path: Path, events_path: Path | None) -> tuple[dict, list]:
    tj = json.loads((tracks_dir / "tracks.json").read_text(encoding="utf-8"))
    hc = cfg["hall"]
    hir = hall_ir(hc["rt60"], hc["predelay"], None, hc["seed"], True, hc["brightness"])
    sir = D.stage_ir(cfg["stage"]["length"], cfg["stage"]["seed"], cfg["stage"]["taps"])
    stems = cfg["stems"]
    meta_stems = parse_stems(tj.get("meta") or {})
    total = int(round(tj["total_seconds"] * SR))
    n = total + len(hir) + SR // 2
    buses = {s: [np.zeros((n, 2)), np.zeros((n, 2)), np.zeros((n, 2))] for s in stems}
    trep = {}
    for tr, info in sorted(tj["tracks"].items()):
        inst = info["instrument"]
        st = stem_for(cfg, tr, inst, meta_stems)
        raw, rinfo = read_track(tracks_dir / info["file"], cfg["input"])
        s = track_settings(cfg, tr, inst)
        y = place(raw, s, False)
        k = min(n, len(y))
        buses[st][0][:k] += y[:k]
        if s.get("send") is not None:
            buses[st][1][:k] += y[:k] * db_to_amp(s["send"])
        if s.get("stage") is not None:
            buses[st][2][:k] += y[:k] * db_to_amp(s["stage"])
        rinfo["stem"] = st
        trep[tr] = rinfo
    hall = lambda x: D.convolve_linear(x, hir)
    stage = lambda x: D.convolve_linear(x, sir)
    mix = np.zeros((n, 2))
    for st in stems:
        dry, hs, ss = buses[st]
        if not (np.any(dry) or np.any(hs)):
            continue
        y, _ = bus_process(dry, hs, ss, cfg["stem_bus"][st], hc, hall, stage, False, cfg["master"])
        mix += y
    scfg = cfg["stingers"]
    target = scfg["targets_mmax_lufs"][name]
    ph = rp(scfg.get("placeholders", {}).get(name, "")) if scfg.get("placeholders", {}).get(name) else None
    ph_mmax = None
    if ph and ph.exists():                      # cross-check the configured target against the placeholder file
        px, psr = sf.read(str(ph), dtype="float64", always_2d=True)
        ph_mmax = float(loudness_curve(np.repeat(px, 2, axis=1) if px.shape[1] == 1 else px, 0.4, 0.05, psr)[1].max())
    mcfg = dict(cfg["master"], limiter=scfg["limiter"])
    gdb, dyn = master_gain_curve(mix, mcfg, False, target, "momentary_max", glue_cfg=scfg.get("glue"))
    y = mix * db_to_amp(gdb)[:, None]
    # natural tail until it is end_rel_db under the loudest 50 ms, but no longer than max_seconds; then a fade
    # (cos^2: smooth, zero slope at both ends) into 10 ms of digital silence. A capped ending (gong / tam-tam
    # still ringing) gets the longer fade, which never starts before the last note has ended.
    w = int(0.05 * SR)
    p = np.concatenate([[0.0], np.cumsum((y ** 2).sum(axis=1))])
    hop = w // 2
    starts = np.arange(0, len(y) - w, hop)
    env = 10 * np.log10((p[starts + w] - p[starts]) / (2 * w) + 1e-30)
    pk = float(env.max())
    loud = np.nonzero(env > pk + scfg["end_rel_db"])[0]
    t_nat = int(starts[loud[-1]] + w) if len(loud) else len(y)
    cap = int(scfg["max_seconds"] * SR) - int(0.01 * SR)
    end = min(len(y), t_nat, cap)
    capped = t_nat > cap
    fo = int((scfg["fade_out_capped"] if capped else scfg["fade_out"]) * SR)
    if events_path:
        last_note = max(e["start"] + e["duration"] for e in json.loads(events_path.read_text(encoding="utf-8"))["events"])
        fo = min(fo, max(int(0.3 * SR), end - int(last_note * SR)))
    end = max(end, fo + 1)
    y = y[:end].copy()
    y[end - fo:] *= (raised_cosine(fo, False) ** 2)[:, None]
    y = np.concatenate([y, np.zeros((int(0.01 * SR), 2))])
    fade_start_re_peak = float(env[min(len(env) - 1, (end - fo) // hop)] - pk)
    write_wav(out_path, y)
    Y = read_wav(out_path)
    onsets = load_onsets(events_path, {}) if events_path else []
    first = np.nonzero(np.abs(Y).max(axis=1) > 10 ** (-60 / 20))[0]
    rep = {"tracks": trep, "file": str(out_path), "seconds": len(Y) / SR, "mmax_lufs": lufs_momentary_max(Y),
           "target_mmax_lufs": target, "placeholder": str(ph) if ph else None, "placeholder_mmax_lufs": ph_mmax,
           "true_peak_dbtp": true_peak_db(Y), "sample_peak_dbfs": db(np.max(Y ** 2)),
           "lufs_integrated": lufs_integrated(Y), "band_balance": band_balance(Y),
           "leading_silence_ms": float(first[0] / SR * 1000) if len(first) else None,
           "level_before_fade_dbfs": float(env[min(len(env) - 1, max(0, (end - fo) // hop))]),
           "fade_start_re_peak_db": fade_start_re_peak, "fade_seconds": fo / SR,
           "end_reason": f"capped at {scfg['max_seconds']} s" if capped else f"natural ({scfg['end_rel_db']} dB re peak)",
           "ends_in_digital_silence": bool(np.all(Y[-int(0.005 * SR):] == 0)),
           "dynamics": dyn, "clicks": clicks_periodic(Y, onsets, periodic=False)}
    ck = cfg["checks"]
    checks = [
        {"check": f"stinger {name}: momentary-max loudness", "pass": abs(rep["mmax_lufs"] - target) <= ck["stinger_tolerance_db"],
         "value": r2(rep["mmax_lufs"]), "target": f"{target} +-{ck['stinger_tolerance_db']} LUFS"},
        {"check": f"stinger {name}: true peak", "pass": rep["true_peak_dbtp"] <= ck["stinger_max_true_peak_dbtp"],
         "value": r2(rep["true_peak_dbtp"]), "target": f"<= {ck['stinger_max_true_peak_dbtp']} dBTP"},
        {"check": f"stinger {name}: no sample >= 0 dBFS", "pass": rep["sample_peak_dbfs"] < 0, "value": r2(rep["sample_peak_dbfs"]), "target": "< 0 dBFS"},
        {"check": f"stinger {name}: ends in digital silence", "pass": rep["ends_in_digital_silence"], "value": rep["ends_in_digital_silence"], "target": True},
        {"check": f"stinger {name}: isolated clicks", "pass": rep["clicks"]["isolated"] == 0, "value": rep["clicks"]["isolated"], "target": "0"},
        {"check": f"stinger {name}: length", "pass": rep["seconds"] <= ck["stinger_max_seconds"] + 1e-6, "value": r2(rep["seconds"]), "target": f"<= {ck['stinger_max_seconds']} s"},
    ]
    log(f"stinger {name}: {rep['seconds']:.2f} s, M max {rep['mmax_lufs']:.2f} LUFS (target {target}), TP {rep['true_peak_dbtp']:.2f} dBTP, "
        f"limiter GR max {dyn['limiter_gr_max_db']:.1f} dB, {rep['end_reason']}, {rep['fade_seconds']:.1f} s fade from {rep['fade_start_re_peak_db']:.0f} dB re peak")
    return rep, checks


# ------------------------------------------------------------------------------------------ main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(MIX / "loop_config.json"))
    ap.add_argument("--tracks")
    ap.add_argument("--events")
    ap.add_argument("--out")
    ap.add_argument("--stingers-in")
    ap.add_argument("--stingers-out")
    ap.add_argument("--report")
    ap.add_argument("--spectrogram")
    ap.add_argument("--loudness-plot")
    ap.add_argument("--work-report", action="store_true", help="write report and pictures into music/mix/_work/ (test runs)")
    ap.add_argument("--theme-only", action="store_true")
    ap.add_argument("--dump-tracks", metavar="DIR",
                    help="also write every theme track's share of the master (seat, hall, stem bus and master gain curve "
                         "applied; float32 WAV, the shares sum to the master) into DIR. The master and stems are unchanged.")
    ap.add_argument("--stingers-only", action="store_true")
    a = ap.parse_args(argv)
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    if a.work_report:
        w = MIX / "_work"
        a.report = a.report or str(w / "report.json")
        a.spectrogram = a.spectrogram or str(w / "theme_spectrogram.png")
        a.loudness_plot = a.loudness_plot or str(w / "theme_loudness.png")
    t0 = time.time()
    report = {"config": str(Path(a.config).resolve()), "pass": True}
    checks = []
    if not a.stingers_only:
        rep, ck = mix_theme(cfg, a)
        report["theme"] = rep
        checks += ck
    if not a.theme_only:
        sin = rp(a.stingers_in or cfg["paths"]["stingers_in"])
        sout = rp(a.stingers_out or cfg["paths"]["stingers_out"])
        report["stingers"] = {}
        for name in cfg["stingers"]["names"]:
            td = sin / name / "tracks"
            if not (td / "tracks.json").exists():
                checks.append({"check": f"stinger {name}: rendered tracks present", "pass": False, "value": str(td), "target": "tracks.json"})
                log(f"stinger {name}: MISSING {td}")
                continue
            ev = None
            ev_dirs = ([rp(cfg["paths"]["stinger_events"])] if cfg["paths"].get("stinger_events") else []) + [sin.parent / "score" / "stingers"]
            for cand in [d / f"{name}_events.json" for d in ev_dirs]:
                if cand.exists():
                    ev = cand
                    break
            rep, ck = mix_stinger(cfg, name, td, sout / f"{name}.wav", ev)
            report["stingers"][name] = rep
            checks += ck
    report["checks"] = checks
    report["pass"] = all(c["pass"] for c in checks)
    report["seconds"] = time.time() - t0
    rpath = rp(a.report or cfg["paths"]["report"])
    rpath.parent.mkdir(parents=True, exist_ok=True)
    rpath.write_text(json.dumps(repo_paths(r2(report)), indent=1), encoding="utf-8", newline="\n")
    log("")
    if "theme" in report:
        th = report["theme"]
        mm = th["master"]
        log(f"master: {mm['lufs_integrated']:.2f} LUFS, TP {mm['true_peak_dbtp']:.2f} dBTP, peak {mm['sample_peak_dbfs']:.2f} dBFS, "
            f"low-mid ({cfg['checks']['low_mid_band_hz'][0]}-{cfg['checks']['low_mid_band_hz'][1]} Hz) share {mm['low_mid_share_db']:.1f} dB "
            f"(flat mix {mm['low_mid_share_flat_db']:.1f} dB)")
        log("band balance (dB share): " + "  ".join(f"{k} {v:.1f}" for k, v in mm["band_balance"].items()) +
            "   | flat mix: " + "  ".join(f"{k} {v:.1f}" for k, v in mm["band_balance_flat_mix"].items()))
        for nm, d in th["sections"].items():
            log(f"  {nm[:24]:<24} {d['start']:6.1f}-{d['end']:6.1f} s  loudness {d['loudness_lufs']:6.1f} LUFS  ST mean {d['short_term_mean']:6.1f} "
                f"max {d['short_term_max']:6.1f}  slope {d['short_term_slope_db_per_bar']:+.2f} dB/bar  low-mid {d['low_mid_share_db']:.1f} (flat {d['low_mid_share_flat_db']:.1f}) dB  "
                f"centroid {d['darkness']['centroid_hz']:.0f} Hz  >150 Hz {d['small_speaker_loss_db']:+.1f} dB lost")
        log("stems: " + "  ".join(f"{s} {d.get('lufs_integrated', float('nan')):.1f}" for s, d in th["stems"].items()) +
            f"   sum residual {th['stems_sum_residual_db']:.1f} dB")
        dy = th["dynamics"]
        log(f"limiter: max {dy['limiter_gr_max_db']:.2f} dB; time with GR > 0.5 / 1.5 / 3 dB: " + " / ".join(
            f"{dy['limiter_time_share_pct'][k]:.2f} %" for k in ("gr>0.5dB", "gr>1.5dB", "gr>3dB")) +
            "; worst: " + ", ".join(f"{w['gr_db']:.1f} dB @ {w['t']:.1f} s" for w in dy["limiter_worst"][:4]))
        sm = mm["seam"]
        log(f"seam: click {sm['click_score_db']:.1f} dB, momentary last/first {sm['momentary_last_400ms']:.1f}/{sm['momentary_first_400ms']:.1f} LUFS, "
            f"jump ratio {sm['jump_ratio']:.2f}; clicks isolated {mm['clicks']['isolated']}, at note onsets {mm['clicks']['at_note_onsets']}")
    bad = [c for c in checks if not c["pass"]]
    log(f"\nchecks: {len(checks) - len(bad)}/{len(checks)} pass" + ("" if not bad else ":"))
    for c in bad:
        log(f"  FAIL {c['check']}: {c['value']} (target {c['target']})")
    log(f"report: {rpath}  ({time.time() - t0:.0f} s)")
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
