"""Survey of the five VCSL harpsichords (CC0): what was recorded, and how well. "Listening" by measurement.

    python music/instruments/harpsichord/harpsichord_survey.py          # writes survey.json (about 1 min)

Per recording: the pitch that actually sounds (free estimate, then a partial fit), its distance from the file
name and from equal temperament at A4 = 440, the noise before the pluck and at the end of the file, the decay,
loudness, brightness and the stereo image. Per instrument and register: the range covered, the spacing of the
recorded keys, the instrument's own pitch standard and temperament spread, the evenness from key to key, and what
the release recordings contain. The choice of instrument in README.md is argued from this file's numbers.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))

from core.paths import library  # noqa: E402
from core.theory import midi_to_name, name_to_midi  # noqa: E402

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from harpsichord_lib import partial_fit  # noqa: E402

ZITHERS = ("Chordophones", "Zithers")
# instrument key -> (folder, [(register, sustain sub-folder, release sub-folder, file-name pattern)])
SOURCES = {
    "english": ("Harpsichord, English", [("normal", "Sustains/Normal", "Releases/Normal"),
                                         ("lute", "Sustains/Lute", "Releases/Lute")]),
    "flemish": ("Harpsichord, Flemish", [("low", "Sustains/Low", "Releases/Low"),
                                         ("high", "Sustains/High", "Releases/High")]),
    "french": ("Harpsichord, French", [("normal", "Sustains", "Releases")]),
    "italian": ("Harpsichord, Italian", [("stop1", "Sustains/stop1", "Releases/stop1")]),
    "unk": ("Harpsichord, Unk", [("main", "Sustains", "Releases")]),
}
_NOTE = re.compile(r"_([A-G]#?-?\d)_")
_RR = re.compile(r"_rr(\d)|_(\d)\.wav$")


def parse(name: str) -> tuple[int, int]:
    """(key named by the file, round-robin number)."""
    m = _NOTE.search(name)
    r = _RR.search(name)
    return name_to_midi(m.group(1)), int(next(g for g in r.groups() if g))


# ------------------------------------------------------------------------------------------------ pitch
def yin_f0(m: np.ndarray, sr: int, fmin: float = 22.0, fmax: float = 2800.0) -> float:
    """Free fundamental estimate (YIN, first dip under 0.15 of the cumulative-mean-normalised difference)."""
    tau_hi = int(sr / fmin)
    W = min(len(m) - tau_hi - 1, max(int(0.25 * sr), 6 * tau_hi))
    if W < 4 * 64:
        return float("nan")
    fr = m[: W + tau_hi + 1]
    a = fr[:W]
    n = 1 << int(np.ceil(np.log2(2 * W + tau_hi + 1)))
    corr = np.fft.irfft(np.fft.rfft(fr, n) * np.conj(np.fft.rfft(a, n)), n)[: tau_hi + 1]
    e = np.concatenate([[0.0], np.cumsum(fr ** 2)])
    taus = np.arange(tau_hi + 1)
    d = (e[W] - e[0]) + (e[taus + W] - e[taus]) - 2 * corr
    d[0] = 0.0
    cm = np.concatenate([[1.0], d[1:] * np.arange(1, tau_hi + 1) / np.maximum(np.cumsum(d[1:]), 1e-20)])
    lo = max(2, int(sr / fmax))
    under = np.nonzero(cm[lo:tau_hi] < 0.15)[0]
    if len(under):
        i = lo + int(under[0])
        while i + 1 < tau_hi and cm[i + 1] < cm[i]:
            i += 1
    else:
        i = lo + int(np.argmin(cm[lo:tau_hi]))
    y0, y1, y2 = cm[i - 1], cm[i], cm[min(i + 1, tau_hi)]
    den = y0 - 2 * y1 + y2
    p = 0.5 * (y0 - y2) / den if den != 0 else 0.0
    return float(sr / (i + p))


# ------------------------------------------------------------------------------------------------ one file
def _kweight(x, sr):
    def bq(kind, f0, q, g):
        A = 10 ** (g / 40.0)
        w0 = 2 * np.pi * f0 / sr
        cw, sw = np.cos(w0), np.sin(w0)
        al = sw / (2 * q)
        if kind == "hp":
            b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]
            a = [1 + al, -2 * cw, 1 - al]
        else:
            sq = 2 * np.sqrt(A) * al
            b = [A * ((A + 1) + (A - 1) * cw + sq), -2 * A * ((A - 1) + (A + 1) * cw), A * ((A + 1) + (A - 1) * cw - sq)]
            a = [(A + 1) - (A - 1) * cw + sq, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - sq]
        return np.concatenate([np.array(b) / a[0], np.array(a) / a[0]])[None, :]
    return signal.sosfilt(np.concatenate([bq("hs", 1500.0, 1 / np.sqrt(2), 4.0), bq("hp", 38.0, 0.5, 0.0)]), x, axis=0)


def lufs_m_max(x, sr):
    z = (_kweight(x, sr) ** 2).sum(axis=1)
    w = int(0.4 * sr)
    if len(z) < w:
        z = np.concatenate([z, np.zeros(w - len(z))])
    c = np.concatenate([[0.0], np.cumsum(z)])
    st = np.arange(0, len(z) - w + 1, int(0.05 * sr))
    return float(-0.691 + 10 * np.log10(np.maximum((c[st + w] - c[st]) / w, 1e-20)).max())


def env_db(m, sr, win=0.03, hop=0.01):
    w, h = int(win * sr), int(hop * sr)
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    st = np.arange(0, max(1, len(m) - w + 1), h)
    return st / sr, 10 * np.log10((c[np.minimum(st + w, len(m))] - c[st]) / w + 1e-20)


def lr_lag_ms(seg: np.ndarray, sr: int, max_ms: float = 4.0) -> tuple[float, float]:
    """(lag of the right channel behind the left in ms, the correlation at that lag): the peak of the normalised
    cross-correlation within +-max_ms. A spaced microphone pair shows up as a lag that changes from key to key."""
    l, r = seg[:, 0] - seg[:, 0].mean(), seg[:, 1] - seg[:, 1].mean()
    n = 1 << int(np.ceil(np.log2(2 * len(l))))
    c = np.fft.irfft(np.fft.rfft(l, n) * np.conj(np.fft.rfft(r, n)), n)
    k = int(max_ms * 1e-3 * sr)
    cc = np.concatenate([c[-k:], c[: k + 1]]) / (np.sqrt(np.dot(l, l) * np.dot(r, r)) + 1e-20)
    i = int(np.argmax(cc))
    return float(-(i - k) * 1000.0 / sr), float(cc[i])


def analyse(path: Path, named_key: int, release: bool = False, expect_midi: float | None = None) -> dict:
    x, sr = sf.read(str(path), dtype="float64", always_2d=True)
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    x = x[:, :2]
    m = x.mean(axis=1)
    info = sf.info(str(path))
    pk = float(np.abs(x).max())
    on = int(np.argmax(np.abs(m) > 0.05 * np.abs(m).max()))
    out = {"file": path.name, "named": named_key, "sr": sr, "subtype": info.subtype, "seconds": round(len(x) / sr, 3),
           "peak_dbfs": round(20 * np.log10(pk + 1e-12), 2), "onset_s": round(on / sr, 4),
           "lufs_m_max": round(lufs_m_max(x, sr), 2), "dc": round(float(np.abs(x.mean(axis=0)).max()), 6)}
    pre = m[: max(0, on - int(0.004 * sr))]
    out["pre_noise_dbfs"] = round(10 * np.log10(np.mean(pre ** 2) + 1e-20), 1) if len(pre) > int(0.01 * sr) else None
    tail = m[-int(0.1 * sr):]
    out["end_dbfs"] = round(10 * np.log10(np.mean(tail ** 2) + 1e-20), 1)
    w = int(0.1 * sr)
    nw = len(m) // w
    blocks = 10 * np.log10((m[: nw * w].reshape(nw, w) ** 2).mean(axis=1) + 1e-20) if nw else np.array([-200.0])
    out["floor_dbfs"] = round(float(blocks[: max(1, int(0.85 * nw))].min()), 1)     # before the editor's final fade
    out["range_db"] = round(float(blocks.max() - out["floor_dbfs"]), 1)
    seg = x[on: on + int(0.4 * sr)]
    f, P = signal.welch(seg.mean(axis=1), sr, nperseg=min(8192, len(seg)))
    out["centroid_hz"] = round(float((f * P).sum() / (P.sum() + 1e-30)), 0)
    l, r = seg[:, 0], seg[:, 1]
    out["lr_db"] = round(10 * np.log10((np.mean(l ** 2) + 1e-20) / (np.mean(r ** 2) + 1e-20)), 2)
    out["lr_corr"] = round(float(np.dot(l, r) / np.sqrt(np.dot(l, l) * np.dot(r, r) + 1e-20)), 3)
    lag, cmax = lr_lag_ms(seg, sr)
    out["lr_lag_ms"], out["lr_corr_at_lag"] = round(lag, 3), round(cmax, 3)
    out["bright_db"] = round(float(10 * np.log10(P[f >= 3000.0].sum() / (P.sum() + 1e-30) + 1e-30)), 1)
    if release:
        t, e = env_db(m, sr)
        ipk = int(np.argmax(e))
        out["rel_peak_rms_dbfs"] = round(float(e.max()), 1)
        below = np.nonzero(e[ipk:] < e.max() - 30)[0]
        out["rel_len_30db_s"] = round(float(t[ipk + below[0]] - t[ipk]), 3) if len(below) else None
        return out
    # pitch: free estimate just after the pluck, then the partial series
    a0 = on + int(0.06 * sr)
    fy = yin_f0(m[a0:], sr)
    nominal = 440.0 * 2 ** ((named_key - 69) / 12)
    near = fy if np.isfinite(fy) else nominal
    if expect_midi is not None:             # second pass: the register's octave is known, search around the key
        near = 440.0 * 2 ** ((expect_midi - 69) / 12)
    pfit = partial_fit(m, sr, near, (on / sr) + 0.08, (on / sr) + 1.6, search_cents=70.0 if expect_midi is None else 95.0)
    f0 = pfit["f0"]
    sounding = 69 + 12 * np.log2(f0 / 440.0)
    out.update({"yin_hz": round(fy, 3), "f0_hz": round(f0, 4), "B": pfit["B"], "partials": pfit["n"],
                "h1_rel_db": round(pfit["h1_rel_db"], 1), "sounding_midi": round(float(sounding), 4),
                "name_minus_sound_semitones": round(float(named_key - sounding), 3)})
    # decay: slope of the 30 ms envelope between 3 and 33 dB under its maximum
    t, e = env_db(m[on:], sr)
    ipk = int(np.argmax(e[: int(0.3 / 0.01)]))
    emax = e[ipk]
    lo = np.nonzero(e[ipk:] < emax - 33)[0]
    hi = np.nonzero(e[ipk:] < emax - 3)[0]
    if len(lo) and len(hi) and lo[0] > hi[0] + 5:
        sl = np.polyfit(t[ipk + hi[0]: ipk + lo[0]], e[ipk + hi[0]: ipk + lo[0]], 1)[0]
        out["t60_s"] = round(float(-60.0 / sl), 2)
    else:
        out["t60_s"] = None
    out["snr_db"] = round(float(emax - out["end_dbfs"]), 1)
    d40 = np.nonzero(e[ipk:] < emax - 40)[0]
    out["len_40db_s"] = round(float(t[ipk + d40[0]] - t[ipk]), 2) if len(d40) else None
    return out


# ------------------------------------------------------------------------------------------------ all
def survey() -> dict:
    root = library("vcsl").joinpath(*ZITHERS)
    res = {}
    for key, (folder, regs) in SOURCES.items():
        inst = {"folder": folder, "registers": {}}
        for reg, sus_dir, rel_dir in regs:
            files = sorted((root / folder / sus_dir).glob("*.wav"))
            free = [analyse(f, parse(f.name)[0]) for f in files]
            octv = int(np.round(np.median([s["name_minus_sound_semitones"] for s in free]) / 12.0))
            # second pass: every file measured around the key its name gives in this register's octave (the free
            # estimate takes the wrong octave on a few bass notes with a weak fundamental)
            sus = [analyse(f, parse(f.name)[0], expect_midi=parse(f.name)[0] - 12 * octv) | {"rr": parse(f.name)[1]} for f in files]
            wrong = [s["file"] for s, a in zip(sus, free) if abs(s["sounding_midi"] - a["sounding_midi"]) > 0.6]
            rel = [analyse(f, parse(f.name)[0], release=True) for f in sorted((root / folder / rel_dir).glob("*.wav"))]
            sus.sort(key=lambda s: (s["named"], s["rr"]))
            rel.sort(key=lambda s: s["named"])
            # tuning: cents of each recording from equal temperament at A4 = 440, for the key it sounds
            cents = np.array([100 * (s["sounding_midi"] - np.round(s["sounding_midi"])) for s in sus])
            # the instrument's own pitch standard: the whole-semitone transposition plus the median offset
            semis = np.array([s["named"] - 12 * octv - np.round(s["sounding_midi"]) for s in sus])
            keys = sorted({s["named"] - 12 * octv for s in sus})
            lv = np.array([s["lufs_m_max"] for s in sus])
            step = np.diff(keys)
            summ = {
                "sustains": len(sus), "releases": len(rel), "takes_per_key_max": int(max(np.bincount([s["named"] for s in sus]))),
                "extra_takes": [f"{midi_to_name(s['named'])} rr{s['rr']}" for s in sus if s["rr"] != 1],
                "name_octave_offset": octv, "free_estimate_wrong_octave": wrong,
                "sounding_range": [int(round(min(s["sounding_midi"] for s in sus))), int(round(max(s["sounding_midi"] for s in sus)))],
                "sounding_range_names": [midi_to_name(int(round(min(s["sounding_midi"] for s in sus)))),
                                         midi_to_name(int(round(max(s["sounding_midi"] for s in sus))))],
                "key_step_semitones": {"median": float(np.median(step)), "max": int(step.max())},
                "semitones_below_name": float(np.median(semis)),
                "cents_from_et440": {"median": round(float(np.median(cents)), 1), "min": round(float(cents.min()), 1),
                                     "max": round(float(cents.max()), 1), "std": round(float(cents.std()), 1)},
                "a4_hz_implied": round(float(440.0 * 2 ** ((np.median(cents) - 100 * np.median(semis)) / 1200)), 1),
                "lufs_m_max": {"median": round(float(np.median(lv)), 1), "min": round(float(lv.min()), 1),
                               "max": round(float(lv.max()), 1), "std": round(float(lv.std()), 2),
                               "neighbour_step_std": round(float(np.diff(lv).std()), 2)},
                "peak_dbfs_max": max(s["peak_dbfs"] for s in sus),
                "pre_noise_dbfs_median": (round(float(np.median([s["pre_noise_dbfs"] for s in sus if s["pre_noise_dbfs"] is not None])), 1)
                                          if any(s["pre_noise_dbfs"] is not None for s in sus) else None),
                "end_dbfs_median": round(float(np.median([s["end_dbfs"] for s in sus])), 1),
                "floor_dbfs_median": round(float(np.median([s["floor_dbfs"] for s in sus])), 1),
                "range_db_median": round(float(np.median([s["range_db"] for s in sus])), 1),
                "snr_db_median": round(float(np.median([s["snr_db"] for s in sus])), 1),
                "snr_db_min": round(float(min(s["snr_db"] for s in sus)), 1),
                "seconds": {"min": min(s["seconds"] for s in sus), "median": float(np.median([s["seconds"] for s in sus])),
                            "max": max(s["seconds"] for s in sus)},
                "onset_s_max": max(s["onset_s"] for s in sus),
                "t60_s": {"low_third": None, "mid_third": None, "top_third": None},
                "centroid_hz_median": float(np.median([s["centroid_hz"] for s in sus])),
                "bright_db": {"median": float(np.median([s["bright_db"] for s in sus])),
                              "neighbour_step_std": round(float(np.diff([s["bright_db"] for s in sus if s["rr"] == min(x["rr"] for x in sus if x["named"] == s["named"])]).std()), 2)},
                "lr_lag_ms": {"median": float(np.median([s["lr_lag_ms"] for s in sus])), "min": min(s["lr_lag_ms"] for s in sus),
                              "max": max(s["lr_lag_ms"] for s in sus)},
                "lr_corr_min": min(s["lr_corr"] for s in sus), "lr_corr_at_lag_median": float(np.median([s["lr_corr_at_lag"] for s in sus])),
                "lr_db_median": round(float(np.median([s["lr_db"] for s in sus])), 2),
                "lr_db_spread": round(float(np.ptp([s["lr_db"] for s in sus])), 2),
                "lr_corr_median": round(float(np.median([s["lr_corr"] for s in sus])), 3),
                "sr": sorted({s["sr"] for s in sus}), "subtype": sorted({s["subtype"] for s in sus}),
                "release_peak_rms_dbfs_median": round(float(np.median([r["rel_peak_rms_dbfs"] for r in rel])), 1) if rel else None,
                "release_seconds_median": float(np.median([r["seconds"] for r in rel])) if rel else None,
            }
            t60 = [(s["sounding_midi"], s["t60_s"]) for s in sus if s["t60_s"]]
            if t60:
                ks = np.array([a for a, _ in t60])
                ts = np.array([b for _, b in t60])
                q = np.quantile(ks, [1 / 3, 2 / 3])
                summ["t60_s"] = {"low_third": round(float(np.median(ts[ks <= q[0]])), 2),
                                 "mid_third": round(float(np.median(ts[(ks > q[0]) & (ks <= q[1])])), 2),
                                 "top_third": round(float(np.median(ts[ks > q[1]])), 2)}
            inst["registers"][reg] = {"summary": summ, "sustains": sus, "releases": rel}
        res[key] = inst
    return res


def main() -> None:
    res = survey()
    (HERE / "survey.json").write_text(json.dumps(res, indent=1), encoding="utf-8", newline="\n")
    for key, inst in res.items():
        for reg, d in inst["registers"].items():
            s = d["summary"]
            print(f"\n== {key}/{reg}: {s['sustains']} sustains, {s['releases']} releases, takes/key max {s['takes_per_key_max']} {s['extra_takes']}")
            print(f"   sounds {s['sounding_range_names']} ({s['sounding_range']}), names {s['name_octave_offset']:+d} oct, "
                  f"key step median {s['key_step_semitones']['median']} max {s['key_step_semitones']['max']}")
            print(f"   tuning: {s['semitones_below_name']:+.0f} semitone(s) below the name, cents from ET440 median {s['cents_from_et440']['median']:+.1f} "
                  f"[{s['cents_from_et440']['min']:+.1f}..{s['cents_from_et440']['max']:+.1f}] std {s['cents_from_et440']['std']}, A4 = {s['a4_hz_implied']} Hz")
            print(f"   level: M-max median {s['lufs_m_max']['median']} [{s['lufs_m_max']['min']}..{s['lufs_m_max']['max']}] std {s['lufs_m_max']['std']}, "
                  f"neighbour steps std {s['lufs_m_max']['neighbour_step_std']} dB, peak max {s['peak_dbfs_max']} dBFS")
            print(f"   quietest 100 ms inside the file {s['floor_dbfs_median']} dBFS, {s['range_db_median']} dB under the loudest (medians)")
            print(f"   noise: before pluck {s['pre_noise_dbfs_median']} dBFS, file end {s['end_dbfs_median']} dBFS, SNR median {s['snr_db_median']} min {s['snr_db_min']} dB")
            print(f"   length {s['seconds']}, onset max {s['onset_s_max']} s, T60 {s['t60_s']}")
            print(f"   brightness (>3 kHz share) {s['bright_db']}, L-R lag {s['lr_lag_ms']}, corr min {s['lr_corr_min']}, at best lag {s['lr_corr_at_lag_median']}; free pitch estimate wrong: {len(s['free_estimate_wrong_octave'])}")
            print(f"   centroid {s['centroid_hz_median']:.0f} Hz, L-R {s['lr_db_median']:+.2f} dB (spread {s['lr_db_spread']}), corr {s['lr_corr_median']}, "
                  f"{s['sr']} {s['subtype']}; releases peak-rms {s['release_peak_rms_dbfs_median']} dBFS, {s['release_seconds_median']} s")


if __name__ == "__main__":
    main()
