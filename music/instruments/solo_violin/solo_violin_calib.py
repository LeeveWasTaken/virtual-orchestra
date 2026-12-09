"""Solo violin: measures every recording and the rendered instrument, writes calibration.json.

    python music/instruments/solo_violin/solo_violin_calib.py            # everything (4 to 5 min)
    python music/instruments/solo_violin/solo_violin_calib.py --takes    # passes 1 and 2 only (1 min)
    python music/instruments/solo_violin/solo_violin_calib.py --trims    # pass 3 only (keeps the takes)

Pass 1, the recording: balance and correlation of its two channels, onset, end of the sustained part or of
        the one-shot.
Pass 2, the prepared take (solo_violin_takes): loudness, the pitch curve (slow part = the player's tuning and
        drift, fast part = the vibrato), vibrato rate and depth, when the tone is established, the level of
        the band above the 8th harmonic (the colour), the pitch of the one-shots; then the colour law.
Pass 3, the rendered instrument: level trims per semitone, take and bow direction, so that every semitone
        lands on the loudness law; the one-shots' trims against a run of notes.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.ndimage import uniform_filter1d

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import _kweight, loudness_curve, lufs_momentary_max, measure_f0  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402
from solo_violin_engine import env_db, hi_share, yin_track  # noqa: E402
import solo_violin_takes as T  # noqa: E402

SLOW_RATE, VIB_RATE = 10.0, 50.0        # points per second of the stored pitch curves
FRAME = 0.005                           # s, pitch track hop
SLOW_HZ = 2.0                           # below: tuning and drift (removed); above: vibrato (shaped)
VIB_HZ = 12.0


def dump(obj) -> str:
    """JSON with indent 1, lists of numbers on one line."""
    s = json.dumps(obj, indent=1)
    return re.sub(r"\[\s+((?:-?[\d.eE+]+,\s+)*-?[\d.eE+]+)\s+\]",
                  lambda m: "[" + re.sub(r"\s+", " ", m.group(1)) + "]", s)


def onset_time(m: np.ndarray) -> float:
    e = env_db(m, 0.001)
    return max(0.0, int(np.nonzero(e > e.max() - 40.0)[0][0]) * 0.001)


# ---------------------------------------------------------------------------------------------- pass 1
def pass1(items: list[dict]) -> None:
    for d in items:
        x = T.raw(d["file"]).astype(np.float64)
        m = x.mean(axis=1)
        d["seconds"] = round(len(x) / SR, 3)
        if d["art"] in T.SUSTAINED:
            on = onset_time(m)
            tt, lk = loudness_curve(x, 0.4, 0.05)
            st = (tt >= on + 0.6) & (tt <= on + 4.0)
            steady = float(np.median(lk[st]))
            ok = np.nonzero(lk >= steady - 4.0)[0]
            d["onset_s"] = round(on, 4)
            d["end_s"] = round(min(len(x) / SR, float(tt[ok[-1]])) - 0.25, 3)
            seg = _kweight(x[int((on + 0.6) * SR): int(min(d["end_s"], on + 4.0) * SR)])
        else:
            seg = _kweight(x[: int(0.4 * SR)])
        pw = (seg ** 2).mean(axis=0)
        d["raw_lr_db"] = round(float(10 * np.log10(pw[0] / pw[1])), 2)
        d["raw_corr"] = round(float(np.corrcoef(x[:, 0], x[:, 1])[0, 1]), 2)
        d["raw_peak_db"] = round(float(20 * np.log10(np.abs(x).max())), 1)
    for d in items:
        d["ch"] = T.CHANNEL
        if d["art"] not in T.SUSTAINED:
            x = T.raw(d["file"]).astype(np.float64)
            st, e, pk = T.oneshot_window(x[:, d["ch"]])
            d["start_s"], d["end_s"], d["raw_peak_s"] = round(st, 4), round(e, 3), round(pk, 3)


# ---------------------------------------------------------------------------------------------- pass 2
def pitch_curves(mid: np.ndarray, key: int) -> dict:
    """Slow and fast part of the pitch of a prepared sustained take (cents against its key)."""
    ts, cs, ap, en = yin_track(mid, midi_to_hz(key), 0.0, len(mid) / SR, 150.0, FRAME)
    edb = 10 * np.log10(en + 1e-30)
    ok = (ap < 0.35) & (edb > np.median(edb) - 20.0)
    grid = np.arange(0.0, len(mid) / SR, FRAME)
    c = np.interp(grid, ts[ok], cs[ok])
    fr = 1.0 / FRAME
    # the first 0.12 s (the bow catching the string) do not steer the tuning
    k0 = int(0.12 * fr)
    c_s = c.copy()
    c_s[:k0] = np.median(c[k0: k0 + int(0.3 * fr)])
    slow = signal.sosfiltfilt(signal.butter(4, SLOW_HZ, "low", fs=fr, output="sos"), c_s, padlen=min(len(c) - 1, 600))
    vib = signal.sosfiltfilt(signal.butter(4, VIB_HZ, "low", fs=fr, output="sos"), c - slow, padlen=min(len(c) - 1, 600))
    vib[: int(0.03 * fr)] *= np.linspace(0, 1, int(0.03 * fr))
    return {"grid": grid, "cents": c, "slow": slow, "vib": vib, "periodic": float(ok.mean())}


def vib_stats(vib: np.ndarray, t0: float, t1: float) -> tuple[float, float]:
    """(rate Hz, amplitude cents = half the peak-to-peak width) of the vibrato between t0 and t1."""
    fr = 1.0 / FRAME
    seg = vib[int(t0 * fr): int(t1 * fr)]
    if len(seg) < 100:
        return 0.0, 0.0
    bp = signal.sosfiltfilt(signal.butter(2, [3.5, 9.0], "band", fs=fr, output="sos"), seg)
    zc = np.sum(np.diff(np.sign(bp)) != 0) / 2.0 / (len(bp) / fr)
    return float(zc), float(np.sqrt(2.0) * np.std(bp))


def pass2(items: list[dict]) -> None:
    for d in items:
        if d["excluded"]:
            continue
        x = T.raw(d["file"])
        key = d["key"]
        if d["art"] in T.SUSTAINED:
            t_att, acc, mx = T.FLATTEN[(d["art"], d["layer"])]
            y = T.prepare_sustained(x, d["ch"], d["onset_s"], d["end_s"], t_att, acc, mx, key)
            mid = y.mean(axis=1)
            dur = len(y) / SR
            tt, lk = loudness_curve(y, 0.4, 0.05)
            sel = (tt >= 0.9) & (tt <= min(dur - 0.3, 6.0))
            d["lufs"] = round(float(np.median(lk[sel])), 2)
            # the tone is established: the 50 ms K-weighted level stays within 2.5 dB of the steady level
            e = env_db(_kweight(mid), 0.01)
            e = uniform_filter1d(e, 5, mode="nearest")
            ref = float(np.median(e[90: int(min(dur - 0.3, 6.0) * 100)]))
            good = e >= ref - 2.5
            run = np.convolve(good.astype(float), np.ones(8), mode="full")[7: 7 + len(good)]     # next 80 ms all good
            idx = np.nonzero(run >= 8)[0]
            d["t_body"] = round(float(idx[0] * 0.01) if len(idx) else 0.5, 3)
            # where the attack has come within 14 dB / 6 dB of the steady level (a note starts there: every
            # take then speaks at once; marcato starts at the later point, on the string)
            e3 = uniform_filter1d(env_db(_kweight(mid), 0.005), 3, mode="nearest")
            for name, below in (("t_m14", 14.0), ("t_m6", 6.0)):
                i0 = np.nonzero(e3[: int(d["t_body"] / 0.005) + 40] >= ref - below)[0]
                d[name] = round(float(i0[0] * 0.005) if len(i0) else d["t_body"], 3)
            pc = pitch_curves(mid, key)
            body = (pc["grid"] >= d["t_body"] + 0.2) & (pc["grid"] <= dur - 0.2)
            d["cents"] = round(float(np.mean(pc["cents"][body])), 2)
            d["drift_pp"] = round(float(np.ptp(pc["slow"][body])), 1)
            d["periodic"] = round(pc["periodic"], 3)
            rate, amp = vib_stats(pc["vib"], d["t_body"] + 0.2, dur - 0.2)
            d["vib_rate"], d["vib_amp"] = round(rate, 2), round(amp, 2)
            _, amp0 = vib_stats(pc["vib"], d["t_body"], d["t_body"] + 0.6)
            d["vib_amp_first"] = round(amp0, 2)
            step = int(round(1.0 / FRAME / SLOW_RATE))
            d["slow"] = [int(round(v * 10)) for v in pc["slow"][::step]]
            if d["art"] == "sus":
                step = int(round(1.0 / FRAME / VIB_RATE))
                d["vib"] = [int(round(v * 10)) for v in pc["vib"][::step]]
            a, b = int((d["t_body"] + 0.2) * SR), int(min(dur - 0.2, d["t_body"] + 5.0) * SR)
        else:
            y = T.prepare_oneshot(x, d["ch"], d["start_s"], d["end_s"], key)
            mid = y.mean(axis=1)
            d["lufs"] = round(float(lufs_momentary_max(y)), 2)
            ts, cs, ap, en = yin_track(mid, midi_to_hz(key), 0.03, min(len(mid) / SR, 0.45))
            edb = 10 * np.log10(en + 1e-30)
            loud = edb > edb.max() - 30.0
            d["periodic"] = round(float((ap[loud] < 0.35).mean()) if loud.any() else 0.0, 3)
            if d["periodic"] >= 0.5:
                d["cents"] = round(float(np.mean(cs[loud & (ap < 0.35)])), 2)
            else:
                d["cents"] = round(float(measure_f0(y, midi_to_hz(key), 0.02, 0.3)["cents"]), 2)
            e = env_db(mid, 0.005)
            d["peak_s"] = round(float(np.argmax(e[:80]) * 0.005), 3)
            d["len_s"] = round(len(y) / SR, 3)
            d["peak_db"] = round(float(20 * np.log10(np.abs(y).max() + 1e-12)), 2)
            a, b = 0, int(min(len(y) / SR, 0.3) * SR)
        d["hi_db"] = round(float(10 * np.log10(hi_share(y[a:b], key) + 1e-12)), 2)
        d["k_hi"] = round(float(hi_share(y[a:b], key, _kweight)), 4)


EVEN = 0.7            # share of a pitch's colour deviation from the line over the range that is removed
OFF_MAX = 8.0         # dB, largest static colour correction of a take
SLOPE = 10.0          # dB of the upper band per unit dynamic (the sustain takes show 6.9, README)


def colour_law(items: list[dict]) -> dict:
    """The colour (level of the band above the 8th harmonic against the whole, dB) as a law of the dynamic:
    colour(pitch, d) = line(pitch) + SLOPE x (d - D_SWITCH). Per articulation: what the recordings show
    (`slope_measured`: median over the pitches of loud take - soft take, over D_F - D_P), the line through what the takes would have at D_SWITCH; and per take `off_db`, the static gain of its
    upper band that puts it on the law (EVEN of its pitch's deviation from the line is removed). Both takes of
    a pitch then have the same colour at the same dynamic, so the change of take is not a change of colour.
    Also the vibrato depth of the soft and loud sustain takes as a line over the pitch."""
    out = {}
    for art in T.SOURCES:
        sel = [d for d in items if d["art"] == art and not d["excluded"]]
        keys = sorted({d["key"] for d in sel})
        dl = []
        for k in keys:
            hp = [d["hi_db"] for d in sel if d["key"] == k and d["layer"] == "p"]
            hf = [d["hi_db"] for d in sel if d["key"] == k and d["layer"] == "f"]
            if hp and hf:
                dl.append(float(np.mean(hf) - np.mean(hp)))
        measured = float(np.median(dl)) / (T.D_F - T.D_P) if dl else 0.0
        slope = SLOPE
        nat = {id(d): d["hi_db"] + slope * (T.D_SWITCH - (T.D_P if d["layer"] == "p" else T.D_F)) for d in sel}
        mean_k = np.array([np.mean([nat[id(d)] for d in sel if d["key"] == k]) for k in keys])
        fit = np.polyfit(keys, mean_k, 1)
        for d in sel:
            line = float(np.polyval(fit, d["key"]))
            target = line + (1 - EVEN) * (float(mean_k[keys.index(d["key"])]) - line)
            d["off_db"] = round(float(np.clip(target - nat[id(d)], -OFF_MAX, OFF_MAX)), 2)
        out[art] = {"slope_db_per_d": round(slope, 2), "slope_measured": round(measured, 2),
                    "loud_minus_soft_db": [round(v, 2) for v in dl],
                    "line": [round(float(c), 4) for c in fit]}
        if art == "sus":
            for lay in ("p", "f"):
                ks = np.array([d["key"] for d in sel if d["layer"] == lay and d["key"] > 55], dtype=float)
                am = np.array([d["vib_amp"] for d in sel if d["layer"] == lay and d["key"] > 55])
                out[art][f"vib_fit_{lay}"] = [round(float(c), 5) for c in np.polyfit(ks, np.log(am), 1)]
    return out


def takes_main() -> dict:
    items = T.inventory()
    pass1(items)
    pass2(items)
    cal = {"library": "vsco2ce", "sr": SR, "slow_rate": SLOW_RATE, "vib_rate": VIB_RATE, "samples": items,
           "colour": colour_law(items)}
    for d in items:
        if d["excluded"]:
            print(f"{d['art']:4s} {midi_to_name(d['key']):4s} {d['layer']} rr{d['rr']}  EXCLUDED: {d['excluded'][:60]}")
            continue
        line = (f"{d['art']:4s} {midi_to_name(d['key']):4s} {d['layer']} rr{d['rr']} ch {'LR'[d['ch']]} LR {d['raw_lr_db']:+5.1f} "
                f"lufs {d['lufs']:6.1f} c {d['cents']:+6.1f} per {d['periodic']:.2f} hi {d['hi_db']:6.1f} off {d['off_db']:+5.1f} k_hi {d['k_hi']:.3f}")
        if d["art"] in T.SUSTAINED:
            line += f" t-14 {d['t_m14']:.3f} t-6 {d['t_m6']:.3f} body {d['t_body']:.2f} end {d['end_s']:5.2f} drift {d['drift_pp']:4.1f} vib {d['vib_rate']:.1f} Hz {d['vib_amp']:4.1f} c (first {d['vib_amp_first']:.1f})"
        else:
            line += f" start {d['start_s']:.3f} pk {d['peak_s']:.3f} len {d['len_s']:.2f} peak {d['peak_db']:.1f}"
        print(line)
    for art, c in cal["colour"].items():
        print(art, {k: v for k, v in c.items()})
    return cal


def main() -> None:
    t0 = time.time()
    args = sys.argv[1:]
    old = json.loads(T.CAL_PATH.read_text(encoding="utf-8")) if T.CAL_PATH.exists() else {}
    if "--trims" in args:
        cal = old
    else:
        cal = takes_main()
        cal["trims"] = old.get("trims", {})
        T.CAL_PATH.write_text(dump(cal), encoding="utf-8", newline="\n")
        print(f"takes: {time.time() - t0:.0f} s")
    if "--takes" not in args:
        import solo_violin_trims
        cal["trims"] = solo_violin_trims.measure()
        T.CAL_PATH.write_text(dump(cal), encoding="utf-8", newline="\n")
    print("wrote", T.CAL_PATH, f"{time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
