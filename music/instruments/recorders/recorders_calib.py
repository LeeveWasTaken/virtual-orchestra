"""Measures every VCSL recorder recording and writes calibration.json (committed; the instrument reads it).

    python music/instruments/recorders/recorders_calib.py            # about 1 min

Per take that is played (Sustain, Staccato):
  pitch       nominal sounding MIDI note (file name + 12)
  ch          the channel used (a sustain: the channel of its steadiest window, `win`, see steady_window(); a short
              note: the louder one), with lr_db (L minus R), corr (correlation of the two channels) and
              mono_loss_db (what a plain L+R sum would lose against the channel powers)
  win         s (sustains): the stretch that is looped, with win_level_range_db, win_cents_range (how far level and
              pitch move inside it) and win_colour_step_db (how differently harmonics 2 and 3 stand in it than just
              after the attack)
  exclude     (only on takes that are not played) the measurement that rules the take out
  t20, t3     s: where the tone reaches 20 dB / 3 dB under its steady level (the onset and the end of the rise)
  last        s: the last moment within 6 dB of the steady level (after it the player stops)
  level_db    steady level of the used channel, dBFS (10 ms RMS; a sustain: median over its window, a short note:
              median of the frames within 6 dB of the loudest)
  cents       mean pitch of that part against equal temperament at A = 440 (cents); cents_whole_note: mean and sd
              over the whole held note
  curve       the pitch against the same reference every 10 ms from 0 s, in tenths of a cent: what the engine
              removes so the note stands still (heterodyne phase track of the strongest of harmonics 1-3,
              30 ms window; frames where that harmonic is more than 25 dB under its steady level hold the
              nearest valid value)
  harm_db     harmonics 1-8 against the strongest, steady part
  noise_db    what lies between the harmonics while the note sounds, against the tone: [0.65 f0 - 2 kHz, 2-8 kHz]
  tail_db     the same bands in the last 150 ms of the file (room and microphone noise after the note)
Per SusVib take (not played): the vibrato (rate Hz, depth cents peak, level modulation dB peak) and how level and the
upper harmonics follow the pitch inside it. "summary" holds the statistics the README quotes.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import measure_f0_yin  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402
from recorders_takes import CAL, all_takes  # noqa: E402

VERSION = "c1"
HOP = 0.005                  # s, analysis hop of the tracks
CURVE_HOP = 0.01             # s, hop of the stored pitch curve


def rms_env(m: np.ndarray, win: float, hop: float = 0.0025) -> tuple[np.ndarray, np.ndarray]:
    """(window centres s, level dB) of m."""
    w, h = max(8, int(win * SR)), max(1, int(hop * SR))
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    idx = np.arange(0, max(1, len(m) - w), h)
    return (idx + w / 2) / SR, 10 * np.log10((c[idx + w] - c[idx]) / w + 1e-20)


def het(m: np.ndarray, f: float, win: float = 0.03) -> tuple[np.ndarray, np.ndarray]:
    """Heterodyne track of one partial near f: (level dB, frequency deviation Hz) every HOP."""
    n = len(m)
    w = int(win * SR)
    k = np.hanning(w)
    k /= k.sum()
    z = signal.fftconvolve(m * np.exp(-2j * np.pi * f * np.arange(n) / SR), k, mode="same")[:: int(HOP * SR)]
    ph = np.unwrap(np.angle(z))
    return 20 * np.log10(2 * np.abs(z) + 1e-12), np.gradient(ph, HOP) / (2 * np.pi)


def pitch_track(m: np.ndarray, f0: float, body) -> tuple:
    """Pitch of m against f0 (cents) every HOP: heterodyne phase tracks of harmonics 1-3, centred on the note's own
    mean (two passes); at every frame the pitch is read from the harmonic that is strongest THERE (a short note of
    the low register starts on its octave or twelfth and ends on its fundamental, and the two can disagree by 20
    cents). body(th) selects the frames the mean is taken over.
    Returns (times, smoothed curve, raw cents, valid frames, the harmonic that is strongest over the body, mean
    cents, the three level tracks)."""
    centre = f0
    for _ in range(2):
        tr = [het(m, k * centre) for k in (1, 2, 3)]
        th = np.arange(len(tr[0][0])) * HOP
        bsel = body(th)
        amps = np.stack([a_ for a_, _ in tr])
        lv = [float(np.median(a_[bsel])) for a_ in amps]
        k = int(np.argmax(lv))
        top = np.argmax(amps, axis=0)
        amp = amps.max(axis=0)
        dev = np.stack([d_ / (j + 1) for j, (_, d_) in enumerate(tr)])[top, np.arange(len(top))]
        valid = amp > lv[k] - 25.0
        cents = 1200 * np.log2(np.maximum(1 + dev / centre, 1e-3)) + 1200 * np.log2(centre / f0)
        w = 10 ** (amp / 10) * (valid & bsel)
        mean_c = float((cents * w).sum() / (w.sum() + 1e-30))
        centre = f0 * 2 ** (mean_c / 1200)
    vi = np.nonzero(valid)[0]
    cv = np.interp(np.arange(len(cents)), vi, cents[vi])               # holds the nearest valid value outside
    cv = signal.medfilt(cv, 5)
    if len(cv) >= 9:
        cv = signal.savgol_filter(cv, 9, 2)
    return th, cv, cents, valid, k + 1, mean_c, [a_ for a_ in amps]


def onset_markers(t: np.ndarray, e: np.ndarray, ref: float) -> tuple[float, float, float]:
    """(t20, t3, floor dB re ref): where the level stays above ref - 20 dB (or 6 dB over the noise before the
    note, whichever is higher) and where it first comes within 3 dB of ref."""
    pre = e[t < 0.012]
    floor = float(np.median(pre)) if len(pre) else -120.0
    thr = max(ref - 20.0, floor + 6.0)
    hold = max(1, int(0.03 / 0.0025))
    above = e > thr
    i20 = next((i for i in range(len(e) - hold) if above[i:i + hold].all()), 0)
    over = np.nonzero(e[i20:] > ref - 3.0)[0]
    i3 = i20 + int(over[0]) if len(over) else i20
    return float(t[i20]), float(t[i3]), floor - ref


WINDOWS = (3.0, 2.0, 1.5)        # s: lengths tried for the steady window of a sustain (longest that is steady)
WIN_LEVEL, WIN_CENTS = 3.0, 15.0  # a window counts as steady within this level range (dB) and pitch range (cents)
WIN_COLOUR = 0.25                 # score per dB that harmonics 2 and 3 (mean; those within 30 dB of the fundamental)
                                  # stand differently in the window than just after the attack


def steady_window(xh: np.ndarray, f0: float) -> dict:
    """Channel and stretch of a held note to play and loop. At one microphone the level of these nearly pure tones
    swings by up to 26 dB while the note is held (the pitch drifts a few cents and the room's nodes move with it),
    and differently in the two channels: so both channels are searched for the window whose level (50 ms RMS) and
    pitch move least; a quieter channel pays 0.25 dB per dB (noise), and a window whose harmonics 2 and 3 stand
    differently against the fundamental than they do just after the attack pays WIN_COLOUR per dB."""
    cands = []
    med = []
    per_ch = []
    for ch in (0, 1):
        m = xh[:, ch]
        t, e = rms_env(m, 0.05, 0.01)
        sounding = e > e.max() - 20.0
        ref0 = float(np.median(e[sounding]))
        ts = t[e > ref0 - 6.0]
        lo, hi = float(ts[0]) + 0.25, float(ts[-1]) - 0.15
        th, cv, _, _, _, _, amps = pitch_track(m, f0, lambda q, lo=lo, hi=hi: (q > lo) & (q < hi))
        c10 = np.interp(t, th, cv)
        # harmonics 2 and 3 against the fundamental, and what they are just after the attack (the colour the note
        # starts with: a window of another colour would change the note a quarter second in)
        rel = [np.interp(t, th, amps[k] - amps[0]) for k in (1, 2)]
        early = (t >= float(ts[0]) + 0.05) & (t <= float(ts[0]) + 0.30)
        rel0 = [float(np.median(r[early])) for r in rel]
        med.append(ref0)
        per_ch.append((t, e, c10, lo, hi, rel, rel0))
    for ch in (0, 1):
        t, e, c10, lo, hi, rel, rel0 = per_ch[ch]
        for W in WINDOWS:
            n = int(round(W / 0.01))
            i0, i1 = int(np.searchsorted(t, lo)), int(np.searchsorted(t, hi)) - n
            for i in range(i0, max(i0, i1) + 1, 5):
                if i + n > len(e):
                    break
                ee, cc = e[i:i + n], c10[i:i + n]
                lr, cr, lm = float(ee.max() - ee.min()), float(cc.max() - cc.min()), float(np.median(ee))
                col = 0.0
                for k in (0, 1):
                    rw = float(np.median(rel[k][i:i + n]))
                    col += float(np.clip((max(rw, rel0[k]) + 30.0) / 15.0, 0.0, 1.0)) * abs(rw - rel0[k]) / 2
                cands.append((lr + 0.3 * cr + 0.25 * max(0.0, max(med) - lm) + WIN_COLOUR * col, W, ch, float(t[i]), lr, cr, lm, col))
    best = None
    for W in WINDOWS:
        cw = [c for c in cands if c[1] == W]
        if not cw:
            continue
        c = min(cw)
        if best is None:
            best = c                                   # the longest length there is, unless a shorter one is steady
        if c[4] <= WIN_LEVEL and c[5] <= WIN_CENTS:
            best = c
            break
        if c[0] < best[0]:
            best = c
    _, W, ch, a, lr, cr, lm, col = best
    return {"ch": ch, "win": [round(a, 3), round(a + W, 3)], "win_level_range_db": round(lr, 1),
            "win_cents_range": round(cr, 1), "win_level_db": round(lm, 1), "win_colour_step_db": round(col, 1)}


def measure(take) -> dict:
    p = take.pitch
    f0 = midi_to_hz(p)
    x = np.asarray(load_sample(take.path), dtype=np.float64)
    sos = signal.butter(3, 0.65 * f0, "high", fs=SR, output="sos")
    xh = signal.sosfiltfilt(sos, x, axis=0)
    per = 1.0 / f0
    # ---- the two channels over the loud part of the note
    t, e2 = rms_env(np.sqrt(0.5 * (xh[:, 0] ** 2 + xh[:, 1] ** 2)), max(0.01, 3 * per))
    loud = e2 > e2.max() - 6
    a, b = int(t[loud][0] * SR), int(t[loud][-1] * SR)
    la, rb = xh[a:b, 0], xh[a:b, 1]
    lr = 10 * np.log10((la ** 2).mean() / ((rb ** 2).mean() + 1e-20))
    corr = float(np.dot(la, rb) / (np.linalg.norm(la) * np.linalg.norm(rb) + 1e-20))
    mono_loss = 10 * np.log10(((0.5 * (la + rb)) ** 2).mean() / (0.5 * ((la ** 2).mean() + (rb ** 2).mean())) + 1e-20)
    out = {"pitch": p}
    if take.art == "stac":
        ch = 0 if lr >= 0 else 1                       # a short note: the louder channel
    else:
        out.update(steady_window(xh, f0))
        ch = out["ch"]
    m = xh[:, ch]
    # ---- level and markers
    t, e = rms_env(m, max(0.01, 3 * per))
    if take.art == "stac":
        steady = float(np.median(e[e > e.max() - 6]))
    else:
        wa, wb = out["win"]
        steady = float(np.median(e[(t >= wa) & (t <= wb)]))
    t20, t3, floor = onset_markers(t, e, steady)
    last = float(t[np.nonzero(e > steady - 6.0)[0][-1]])
    end20 = float(t[np.nonzero(e > steady - 20.0)[0][-1]])
    out.update({"ch": ch, "lr_db": round(float(lr), 1), "corr": round(corr, 2), "mono_loss_db": round(float(mono_loss), 1),
                "len": round(len(m) / SR, 3), "t20": round(t20, 4), "t3": round(t3, 4), "last": round(last, 3),
                "end20": round(end20, 3), "level_db": round(steady, 1), "floor_db": round(floor, 1)})
    # ---- pitch
    if take.art == "stac":
        def body(q):
            return (q > t3 + 0.02) & (q < last - 0.02) if last - t3 > 0.08 else (q > t20) & (q < last)
    else:
        def body(q):
            return (q >= wa) & (q <= wb)
    th, cv, cents, valid, k, mean_c, tr = pitch_track(m, f0, body)
    centre = f0 * 2 ** (mean_c / 1200)
    curve = np.interp(np.arange(0, len(m) / SR, CURVE_HOP), th, cv)
    sel = body(th) & valid
    out.update({"cents": round(mean_c, 2), "cents_sd": round(float(np.std(cents[sel])), 2), "track_h": k,
                "cents_onset": round(float(np.mean(cv[(th >= t20) & (th <= t20 + 0.04)])), 1),
                "curve": [int(round(10 * v)) for v in curve]})
    if take.art != "stac":
        whole = (th > t3 + 0.15) & (th < last - 0.15) & valid
        out["cents_whole_note"] = [round(float(np.mean(cents[whole])), 2), round(float(np.std(cents[whole])), 2)]
        y = measure_f0_yin(m, f0, t0=wa, t1=wb)
        out["cents_yin"] = round(y["cents"], 2)
    # ---- harmonics and noise over the steady part
    if take.art == "stac":
        s0, s1 = int((t3 + 0.03) * SR), int(max(t3 + 0.08, last - 0.03) * SR)
    else:
        s0, s1 = int(wa * SR), int(wb * SR)
    seg = x[s0:s1, ch]
    nfft = 1 << 17
    seg = seg[:nfft]
    S = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft)) ** 2
    fq = np.fft.rfftfreq(nfft, 1 / SR)
    fc = centre
    mask = np.zeros(len(fq), bool)
    hl = []
    for h in range(1, 40):
        if h * fc > 20000:
            break
        s_ = np.abs(fq - h * fc) < max(0.04 * h * fc, 4 * SR / len(seg))
        mask |= s_
        if h <= 8:
            hl.append(10 * np.log10(S[s_].sum() + 1e-30))
    tone = S[mask].sum()
    out["harm_db"] = [round(v - max(hl), 1) for v in hl]

    def between(lo, hi):
        s_ = (fq >= lo) & (fq < hi)
        frac = (s_ & ~mask).sum() / max(1, s_.sum())
        return round(float(10 * np.log10(S[s_ & ~mask].sum() / max(frac, 1e-3) / tone + 1e-30)), 1)
    out["noise_db"] = [between(0.65 * fc, 2000.0), between(2000.0, 8000.0)]
    tail = x[-int(0.15 * SR):, ch]
    St = np.abs(np.fft.rfft(tail * np.hanning(len(tail)), nfft)) ** 2 * (len(seg) / len(tail))
    out["tail_db"] = [round(float(10 * np.log10(St[(fq >= lo) & (fq < hi)].sum() / tone + 1e-30)), 1)
                      for lo, hi in ((0.65 * fc, 2000.0), (2000.0, 8000.0))]
    # ---- how far the level at this microphone moves while the note is held (50 ms windows)
    if take.art != "stac":
        t5, e5 = rms_env(m, 0.05, 0.01)
        s_ = (t5 > t3 + 0.15) & (t5 < last - 0.15)
        out["drift_db"] = round(float(e5[s_].max() - e5[s_].min()), 1) if s_.sum() > 2 else 0.0
    # ---- takes that are not played, with the measurement that excludes them
    if take.art == "stac" and out["harm_db"][0] < -20.0:
        out["exclude"] = f"overblown: the fundamental is {-out['harm_db'][0]:.0f} dB under the octave (it sounds an octave up)"
    elif take.art == "stac" and floor > -15.0:
        out["exclude"] = f"the noise before the note is only {-floor:.0f} dB under the tone"
    elif take.art == "sus" and out["win_cents_range"] > 25.0:
        out["exclude"] = f"unstable: the pitch moves {out['win_cents_range']:.0f} cents inside its steadiest {wb - wa:.1f} s"
    elif take.art == "sus" and out["noise_db"][0] > -27.0:
        out["exclude"] = (f"noisy: what lies between the harmonics (0.65 f0 - 2 kHz) is only {-out['noise_db'][0]:.0f} dB "
                          f"under the tone in its steadiest {wb - wa:.1f} s")
    if take.art == "vib":
        out.pop("curve")
        fsr = 1.0 / HOP
        bp = signal.butter(2, [3.0, 9.0], "band", fs=fsr, output="sos")
        s_ = (th > t3 + 0.3) & (th < last - 0.3)
        if s_.sum() > 100:
            c_bp = signal.sosfiltfilt(bp, cents[s_])
            a_bp = [signal.sosfiltfilt(bp, tr[j][s_]) for j in range(3)]
            Sp = np.abs(np.fft.rfft(c_bp * np.hanning(len(c_bp)), 16384))
            fr = np.fft.rfftfreq(16384, HOP)
            bd = (fr > 3) & (fr < 9)

            def slope(u, v):
                return float(np.dot(u, v) / (np.dot(u, u) + 1e-12)), float(np.corrcoef(u, v)[0, 1])
            sc = slope(a_bp[k - 1], c_bp)
            out["vib"] = {"rate_hz": round(float(fr[bd][np.argmax(Sp[bd])]), 2),
                          "depth_cents": round(float(np.sqrt(2) * np.std(c_bp)), 1),
                          "am_db": round(float(np.sqrt(2) * np.std(a_bp[k - 1])), 2),
                          "cents_per_db": round(sc[0], 2), "r": round(sc[1], 2),
                          # dB of each upper harmonic per dB of the tracked one, with the correlation
                          "harm_slope": [[round(v, 2) for v in slope(a_bp[k - 1], a_bp[j])] for j in range(3) if j != k - 1]}
    return out


def summarise(takes: dict) -> dict:
    out: dict = {}
    for size in ("soprano", "alto", "tenor", "bass"):
        row: dict = {}
        for art in ("sus", "stac", "vib"):
            ts = [v for k, v in takes.items() if k.startswith(f"{size}/{art}/")]
            if not ts:
                continue
            c = np.array([v["cents"] for v in ts])
            r = {"takes": len(ts), "pitches": [v["pitch"] for v in ts],
                 "cents_min_median_max": [round(float(c.min()), 1), round(float(np.median(c)), 1), round(float(c.max()), 1)],
                 "cents_at_415_median": round(float(np.median(c)) + 1200 * np.log2(440 / 415), 1),
                 "level_db_min_max": [min(v["level_db"] for v in ts), max(v["level_db"] for v in ts)],
                 "corr_min_max": [min(v["corr"] for v in ts), max(v["corr"] for v in ts)],
                 "lr_db_min_max": [min(v["lr_db"] for v in ts), max(v["lr_db"] for v in ts)],
                 "mono_loss_db_worst": min(v["mono_loss_db"] for v in ts),
                 "cents_onset_min_max": [min(v["cents_onset"] for v in ts), max(v["cents_onset"] for v in ts)],
                 "cents_sd_median_max": [round(float(np.median([v["cents_sd"] for v in ts])), 1), max(v["cents_sd"] for v in ts)],
                 "noise_db_median": [round(float(np.median([v["noise_db"][j] for v in ts])), 1) for j in (0, 1)],
                 "rise_s_median_max": [round(float(np.median([v["t3"] - v["t20"] for v in ts])), 3),
                                       round(max(v["t3"] - v["t20"] for v in ts), 3)]}
            r["excluded"] = {k.split("/")[-1]: v["exclude"] for k, v in takes.items()
                             if k.startswith(f"{size}/{art}/") and "exclude" in v}
            if art != "stac":
                r["window_s"] = sorted({round(v["win"][1] - v["win"][0], 1) for v in ts})
                r["win_level_range_db_median_max"] = [round(float(np.median([v["win_level_range_db"] for v in ts])), 1),
                                                      max(v["win_level_range_db"] for v in ts)]
                r["win_cents_range_median_max"] = [round(float(np.median([v["win_cents_range"] for v in ts])), 1),
                                                   max(v["win_cents_range"] for v in ts)]
                r["win_colour_step_db_median_max"] = [round(float(np.median([v["win_colour_step_db"] for v in ts])), 1),
                                                      max(v["win_colour_step_db"] for v in ts)]
                r["drift_db_median_max"] = [round(float(np.median([v["drift_db"] for v in ts])), 1), max(v["drift_db"] for v in ts)]
            if art == "vib":
                vs = [v["vib"] for v in ts if "vib" in v]
                good = [v for v in vs if v["r"] >= 0.6]
                r["vibrato"] = {"rate_hz_median": round(float(np.median([v["rate_hz"] for v in vs])), 2),
                                "depth_cents_median": round(float(np.median([v["depth_cents"] for v in vs])), 1),
                                "am_db_median": round(float(np.median([v["am_db"] for v in vs])), 2),
                                "cents_per_db_median_where_r_ge_0.6": round(float(np.median([v["cents_per_db"] for v in good])), 2) if good else None,
                                "takes_r_ge_0.6": len(good), "takes": len(vs)}
            row[art] = r
        out[size] = row
    vs = [v["vib"] for v in takes.values() if "vib" in v]
    good = [v for v in vs if v["r"] >= 0.6]
    hs = [h for v in vs for h in v["harm_slope"] if abs(h[1]) >= 0.6]
    out["breath"] = {
        "vibrato_rate_hz_median": round(float(np.median([v["rate_hz"] for v in vs])), 2),
        "vibrato_depth_cents_median": round(float(np.median([v["depth_cents"] for v in vs])), 1),
        "vibrato_am_db_median": round(float(np.median([v["am_db"] for v in vs])), 2),
        "cents_per_db": {"median": round(float(np.median([v["cents_per_db"] for v in good])), 2),
                         "quartiles": [round(float(q), 2) for q in np.percentile([v["cents_per_db"] for v in good], [25, 75])],
                         "takes": len(good), "of": len(vs), "rule": "takes whose level follows their pitch with r >= 0.6"},
        "upper_harmonic_db_per_db": {"median": round(float(np.median([h[0] for h in hs])), 2) if hs else None,
                                     "quartiles": [round(float(q), 2) for q in np.percentile([h[0] for h in hs], [25, 75])] if hs else None,
                                     "pairs": len(hs), "of": sum(len(v["harm_slope"]) for v in vs),
                                     "rule": "harmonic pairs with |r| >= 0.6 inside the vibrato"}}
    return out


def main() -> None:
    takes = {}
    for tk in all_takes():
        takes[tk.key] = measure(tk)
        v = takes[tk.key]
        print(f"{tk.key:44s} p {v['pitch']:3d} ch {v['ch']} corr {v['corr']:+.2f} t20 {v['t20']:.3f} rise {v['t3'] - v['t20']:.3f} "
              f"last {v['last']:6.2f} lvl {v['level_db']:6.1f} cents {v['cents']:+6.2f} sd {v['cents_sd']:5.2f} onset {v['cents_onset']:+6.1f} "
              f"h{v['track_h']} noise {v['noise_db']} " + (f"win {v['win']} {v['win_level_range_db']} dB {v['win_cents_range']} c colour {v['win_colour_step_db']} drift {v['drift_db']} " if "win" in v else "")
              + (("EXCLUDED: " + v["exclude"]) if "exclude" in v else ""), flush=True)
    doc = {"version": VERSION, "reference": "equal temperament, A4 = 440 Hz; sounding pitch = file name + 12",
           "summary": summarise(takes)}
    head = json.dumps(doc, indent=1)
    body = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v, separators=(',', ':'))}" for k, v in takes.items())
    CAL.write_text(head[:-2] + ',\n "takes": {\n' + body + "\n }\n}\n", encoding="utf-8", newline="\n")
    print(json.dumps(doc["summary"], indent=1))


if __name__ == "__main__":
    main()
