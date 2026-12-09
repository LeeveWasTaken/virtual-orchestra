"""Solo strings: what the two sources really hold (measured, file by file).

    python music/instruments/solo_strings/solo_strings_inventory.py            # ~6 min, 2 processes
    python music/instruments/solo_strings/solo_strings_inventory.py --summary  # tables from the stored result
    python music/instruments/solo_strings/solo_strings_inventory.py --hnr      # re-measure only the noise (~2 min)

Reads every WAV of the bigcat cello (sustain, staccato, pizzicato) and of TinySOL's Violoncello and Viola at its
own sample rate and writes `inventory.json`: per file the sounding pitch (cents against equal temperament), the
pitch movement inside the note (drift, vibrato rate and depth), level, attack, usable length, noise floor and
colour; and a summary per source and dynamic. calibration.json (solo_strings_calib.py) is built from it.
"""
from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal
from scipy.ndimage import uniform_filter1d

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from core.analysis import loudness_curve, pitch_track_yin  # noqa: E402
from core.paths import library  # noqa: E402

NAMES = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8,
         "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}
OUT = HERE / "inventory.json"


def midi_of(name: str, octave_shift: int = 0) -> int:
    m = re.fullmatch(r"([A-G][#b]?)(-?\d)", name)
    return 12 * (int(m.group(2)) + 1 + octave_shift) + NAMES[m.group(1)]


def files() -> list[dict]:
    """Every file with what its name says: source, articulation, key (MIDI), dynamic, take."""
    out = []
    big = library("bigcat_cello") / "Karoryfer_Bigcat_cello" / "Samples"
    for p in sorted((big / "sus").glob("*.wav")):
        n, dyn, bow = p.stem.split("_")
        # the library names the cello's open C string "C1": one octave under scientific pitch (measured)
        out.append({"src": "bigcat", "art": "sus", "file": f"sus/{p.name}", "key": midi_of(n, 1), "dyn": dyn,
                    "take": bow, "path": str(p)})
    for p in sorted((big / "staccato").glob("*.wav")):
        m = re.fullmatch(r"([A-G]b?\d)_(p|mp|mf|f)_?(\d)", p.stem)
        out.append({"src": "bigcat", "art": "stac", "file": f"staccato/{p.name}", "key": midi_of(m.group(1), 1),
                    "dyn": m.group(2), "take": m.group(3), "path": str(p)})
    for p in sorted((big / "pizzcato").glob("*.wav")):
        n, take = p.stem.split("_")
        out.append({"src": "bigcat", "art": "pizz", "file": f"pizzcato/{p.name}", "key": midi_of(n, 1), "dyn": "",
                    "take": take, "path": str(p)})
    tiny = library("tinysol") / "Strings"
    for inst, tag in (("Violoncello", "tinysol_vc"), ("Viola", "tinysol_va")):
        for p in sorted((tiny / inst / "ordinario").glob("*.wav")):
            _, _, n, dyn, string, fix = p.stem.split("-", 5)
            out.append({"src": tag, "art": "sus", "file": f"{inst}/ordinario/{p.name}", "key": midi_of(n), "dyn": dyn,
                        "take": string, "fix": fix, "path": str(p)})
    return out


def _env_db(x: np.ndarray, sr: int, win: float, hop: float = 0.005) -> tuple[np.ndarray, np.ndarray]:
    h, w = int(hop * sr), int(win * sr)
    c = np.concatenate([[0.0], np.cumsum(x.astype(np.float64) ** 2)])
    idx = np.arange(0, max(1, len(x) - w), h)
    return (idx + w / 2) / sr, 10 * np.log10((c[idx + w] - c[idx]) / w + 1e-14)


def harmonics(seg: np.ndarray, sr: int, f0: float, k: int = 24) -> np.ndarray:
    """Level (dB) of harmonics 1..k of a steady segment (Hann, peak within +-3 % of k f0)."""
    n = 1 << int(np.ceil(np.log2(len(seg))))
    S = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), n)) / (len(seg) / 4)
    fq = np.fft.rfftfreq(n, 1 / sr)
    out = np.full(k, -140.0)
    for j in range(1, k + 1):
        if j * f0 * 1.03 > sr / 2:
            break
        a, b = np.searchsorted(fq, [j * f0 * 0.97, j * f0 * 1.03])
        if b > a:
            out[j - 1] = 20 * np.log10(S[a:b].max() + 1e-9)
    return out


def measure(rec: dict) -> dict:
    x, sr = sf.read(rec["path"], dtype="float64", always_2d=True)
    x = x.mean(axis=1)
    f0 = 440.0 * 2 ** ((rec["key"] - 69) / 12)
    r = {k: v for k, v in rec.items() if k != "path"}
    r["sr"], r["seconds"] = sr, round(len(x) / sr, 3)
    r["peak_db"] = round(float(20 * np.log10(np.abs(x).max() + 1e-12)), 2)
    t, e = _env_db(x, sr, 0.02)
    pk = float(e.max())
    above = np.nonzero(e > pk - 40.0)[0]
    onset = float(t[above[0]] - 0.01) if len(above) else 0.0
    r["onset_s"] = round(max(0.0, onset), 4)
    # noise floor: what precedes the note if the file has it, else the quietest 50 ms of the file's end
    pre = x[: int(max(0.0, onset - 0.03) * sr)]
    tail = x[-int(0.05 * sr):]
    r["noise_db"] = round(float(10 * np.log10(np.mean((pre if len(pre) > 0.03 * sr else tail) ** 2) + 1e-14)), 1)
    r["noise_from"] = "pre-roll" if len(pre) > 0.03 * sr else "file end"
    tl, lk = loudness_curve(x[:, None].repeat(2, axis=1), 0.4, 0.05, sr)
    r["lufs_max"] = round(float(lk.max()), 2)
    if rec["art"] == "sus":
        ts, es = _env_db(x, sr, 0.1)
        sel = (ts > onset + 0.4) & (ts < onset + 2.0)
        med = float(np.median(es[sel])) if sel.any() else pk
        ok = np.nonzero(es > med - 6.0)[0]
        end = float(ts[ok[-1]]) if len(ok) else len(x) / sr
        r["usable_end_s"] = round(end, 3)
        up = np.nonzero(e > med - 3.0)[0]
        r["attack_s"] = round(float(t[up[0]] - onset), 3) if len(up) else None
        a, b = onset + 0.3, end - 0.15
        if b - a < 0.6:
            a, b = onset + 0.15, max(end - 0.05, onset + 0.6)
        seg_e = es[(ts >= a) & (ts <= b)]
        slow = uniform_filter1d(seg_e, max(1, int(1.0 / 0.005)), mode="nearest")
        r["level_drift_db"] = round(float(slow.max() - slow.min()), 2)
        r["steady_rms_db"] = round(med, 2)
        r["snr_db"] = round(med - r["noise_db"], 1)
        fs, ap = pitch_track_yin(x, f0, a, b, 150.0, hop=0.01, sr=sr)
        good = ap < 0.35
        if good.sum() >= 20:
            c = 1200 * np.log2(fs[good] / f0)
            tt = np.arange(len(fs))[good] * 0.01
            r["cents"] = round(float(np.mean(c)), 2)
            r["cents_std"] = round(float(np.std(c)), 2)
            r["drift_cents_per_s"] = round(float(np.polyfit(tt, c, 1)[0]), 2)
            # the pitch movement at vibrato rates: what is left after a 0.4 s moving mean, 3.5-9 Hz
            cc = np.interp(np.arange(len(fs)) * 0.01, tt, c)
            res = cc - uniform_filter1d(cc, 41, mode="nearest")
            n = 1 << int(np.ceil(np.log2(len(res) * 4)))
            S = np.abs(np.fft.rfft(res * np.hanning(len(res)), n)) / (len(res) / 4)
            fq = np.fft.rfftfreq(n, 0.01)
            band = (fq >= 3.5) & (fq <= 9.0)
            i = int(np.argmax(S[band]))
            r["vib_rate_hz"] = round(float(fq[band][i]), 2)
            r["vib_cents"] = round(float(S[band][i]), 2)               # amplitude of the strongest sine in the band
            sos = signal.butter(2, [3.5, 9.0], "band", fs=100.0, output="sos")
            r["vib_band_rms_cents"] = round(float(np.std(signal.sosfiltfilt(sos, cc))), 2)
            r["periodic_share"] = round(float(good.mean()), 3)
        else:
            r["cents"] = None
        mid = x[int((a + 0.2) * sr): int(min(b, a + 1.5) * sr)]
        if len(mid) > 4096:
            fm = f0 * 2 ** ((r.get("cents") or 0.0) / 1200)
            hd = harmonics(mid, sr, fm)
            lin = 10 ** (hd / 10)
            r["harm_centroid"] = round(float((np.arange(1, 25) * lin).sum() / lin.sum()), 3)   # in harmonic numbers
            f, p = signal.welch(mid, sr, nperseg=8192)
            r["centroid_hz"] = round(float((f * p).sum() / p.sum()), 1)
    else:
        i_pk = int(np.argmax(e))
        r["peak_s"] = round(float(t[i_pk] - onset), 4)
        low = np.nonzero(e[i_pk:] < pk - 40.0)[0]
        r["end_s"] = round(float(t[i_pk + low[0]]) if len(low) else len(x) / sr, 3)
        d20 = np.nonzero(e[i_pk:] < pk - 20.0)[0]
        r["t20_s"] = round(float(t[i_pk + d20[0]] - t[i_pk]), 3) if len(d20) else None
        r["snr_db"] = round(pk - r["noise_db"], 1)
        a = onset + (0.04 if rec["art"] == "stac" else 0.03)
        b = min(len(x) / sr - 0.02, onset + (0.30 if rec["art"] == "stac" else 0.6))
        fs, ap = pitch_track_yin(x, f0, a, b, 150.0, hop=0.005, sr=sr)
        good = ap < 0.35
        if good.sum() >= 5:
            c = 1200 * np.log2(fs[good] / f0)
            r["cents"] = round(float(np.mean(c)), 2)
            r["cents_std"] = round(float(np.std(c)), 2)
            h = max(1, good.sum() // 2)
            r["cents_first_half"] = round(float(np.mean(c[:h])), 2)
            r["cents_second_half"] = round(float(np.mean(c[h:])), 2)
        else:
            r["cents"] = None
        mid = x[int(a * sr): int(b * sr)]
        if len(mid) > 2048:
            f, p = signal.welch(mid, sr, nperseg=2048)
            r["centroid_hz"] = round(float((f * p).sum() / p.sum()), 1)
    return r


def hnr(rec: dict) -> dict:
    """Harmonics against what lies between them, for a sustained file: the power within 3 % of each harmonic
    (at least 8 Hz either side) over the median noise density between harmonics times the band 0.5 .. 16 f0
    (at most 12 kHz), dB. The file-end noise measure above says nothing for files cut while the note sounds."""
    x, sr = sf.read(rec["path"], dtype="float64", always_2d=True)
    x = x.mean(axis=1)
    f0 = 440.0 * 2 ** ((rec["key"] - 69 + (rec.get("cents") or 0.0) / 100) / 12)
    a = rec["onset_s"] + 0.5
    b = min(rec["usable_end_s"] - 0.2, a + 2.5)
    seg = x[int(a * sr): int(b * sr)]
    n = 32768 if len(seg) >= 32768 else 16384
    if len(seg) < n:
        return {"file": rec["file"], "hnr_db": None}
    f, p = signal.welch(seg, sr, nperseg=n, noverlap=n // 2, window="blackmanharris")
    k = np.round(f / f0)
    dev = np.abs(f - k * f0)
    half = np.maximum(0.03 * k * f0, 8.0)
    band = (f > 0.5 * f0) & (f < min(16 * f0, 12000.0))
    harm = band & (k >= 1) & (dev <= half)
    between = band & (dev > half)
    if between.sum() < 10:
        return {"file": rec["file"], "hnr_db": None}
    return {"file": rec["file"], "hnr_db": round(float(10 * np.log10(p[harm].sum() / (np.median(p[between]) * band.sum()))), 1)}


def summary(rows: list[dict]) -> dict:
    out = {}
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r["src"], r["art"], r["dyn"]), []).append(r)
    for (src, art, dyn), g in sorted(groups.items()):
        def stat(k, f=np.median):
            v = [r[k] for r in g if r.get(k) is not None]
            return round(float(f(v)), 2) if v else None
        c = np.array([r["cents"] for r in g if r.get("cents") is not None])
        s = {"files": len(g), "keys": len({r["key"] for r in g}), "key_lo": min(r["key"] for r in g),
             "key_hi": max(r["key"] for r in g), "seconds_median": stat("seconds"),
             "lufs_max_median": stat("lufs_max"), "lufs_max_min": stat("lufs_max", np.min),
             "lufs_max_max": stat("lufs_max", np.max), "noise_db_median": stat("noise_db"),
             "snr_db_median": stat("snr_db"), "snr_db_min": stat("snr_db", np.min),
             "cents_mean": round(float(c.mean()), 2) if len(c) else None,
             "cents_abs_mean": round(float(np.abs(c).mean()), 2) if len(c) else None,
             "cents_abs_max": round(float(np.abs(c).max()), 2) if len(c) else None,
             "share_over_5_cents": round(float((np.abs(c) > 5).mean()), 3) if len(c) else None,
             "pitch_unmeasured": sum(1 for r in g if r.get("cents") is None)}
        if art == "sus":
            s.update({"hnr_db_median": stat("hnr_db"), "hnr_db_p10": stat("hnr_db", lambda v: np.percentile(v, 10)),
                      "usable_s_median": stat("usable_end_s"), "usable_s_min": stat("usable_end_s", np.min),
                      "attack_s_median": stat("attack_s"), "level_drift_db_median": stat("level_drift_db"),
                      "cents_std_median": stat("cents_std"), "vib_cents_median": stat("vib_cents"),
                      "vib_cents_p90": stat("vib_cents", lambda v: np.percentile(v, 90)),
                      "vib_cents_max": stat("vib_cents", np.max), "vib_rate_hz_median": stat("vib_rate_hz"),
                      "vib_band_rms_cents_median": stat("vib_band_rms_cents"),
                      "harm_centroid_median": stat("harm_centroid")})
        else:
            s.update({"peak_s_median": stat("peak_s"), "end_s_median": stat("end_s"), "t20_s_median": stat("t20_s")})
        out[f"{src}/{art}/{dyn or '-'}"] = s
    return out


def print_summary(data: dict) -> None:
    for k, s in data["summary"].items():
        print(k)
        print("   " + ", ".join(f"{a}={b}" for a, b in s.items()))


def main() -> None:
    if "--summary" in sys.argv:
        print_summary(json.loads(OUT.read_text(encoding="utf-8")))
        return
    recs = files()
    if "--hnr" in sys.argv:                            # add the harmonics-to-noise measure to the stored result
        data = json.loads(OUT.read_text(encoding="utf-8"))
        by = {r["file"]: r for r in data["files"]}
        todo = [{**by[r["file"]], "path": r["path"]} for r in recs if r["art"] == "sus"]
        with ProcessPoolExecutor(max_workers=2) as ex:
            for h in ex.map(hnr, todo, chunksize=16):
                by[h["file"]]["hnr_db"] = h["hnr_db"]
        rows = data["files"]
    else:
        with ProcessPoolExecutor(max_workers=2) as ex:
            rows = list(ex.map(measure, recs, chunksize=16))
            by = {r["file"]: r for r in rows}
            for h in ex.map(hnr, [{**by[r["file"]], "path": r["path"]} for r in recs if r["art"] == "sus"], chunksize=16):
                by[h["file"]]["hnr_db"] = h["hnr_db"]
    data = {"what": "measured by solo_strings_inventory.py; pitch in cents against equal temperament at A4 = 440 Hz",
            "summary": summary(rows), "files": rows}
    OUT.write_text(json.dumps(data, indent=None, separators=(",", ":")).replace('},{"src"', '},\n{"src"'),
                   encoding="utf-8", newline="\n")
    print_summary(data)


if __name__ == "__main__":
    main()
