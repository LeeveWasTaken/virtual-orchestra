"""What are the strings made of? Stiffness and damping of the recorded strings, measured.

    python music/instruments/guitars/guitars_strings.py        # prints the tables quoted in README.md

The University of Iowa page does not say what kind of guitar was recorded. Three things tell nylon from steel
in a recording:

  1. Which strings are wound. A stiff string's partials run sharp: f_k = k f_1 sqrt(1 + B k^2). A plain (solid)
     string has a far larger B than a wound string at the same pitch. A classical set has three wound strings
     (6, 5, 4) and three plain ones (3, 2, 1); a steel-string acoustic set has four wound (6-3) and two plain.
     So: play the same note on string 4 and on string 3 and compare B.
  2. How fast the upper partials die. Nylon damps them several times faster than steel.
  3. How many frets there are: a classical guitar has 19 (12 clear of the body).

`inharmonicity(x, f0)` finds the partials (strongest peak near each multiple, two passes) and returns the median
of B_k = ((f_k / (k f_1))^2 - 1) / k^2 over the partials k >= 4 within 40 dB of the strongest; `decay_rates`
fits a line to each partial's level over the first 1.2 s (dB per second).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np
from scipy import signal

from core import SR
from core.theory import midi_to_hz, midi_to_name

import guitars_takes as gt
from guitars_common import load_calibration


def partials(x: np.ndarray, f0: float, kmax: int = 24, fmax: float = 9000.0) -> list[tuple[int, float, float]]:
    """[(k, frequency Hz, level dB)] of the partials in 0.03..0.8 s, two passes (the second follows the stiffness)."""
    seg = np.asarray(x[int(0.03 * SR): int(0.8 * SR)], dtype=np.float64)
    nfft = 1 << 19
    S = 20 * np.log10(np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft)) + 1e-12)
    fr = np.fft.rfftfreq(nfft, 1 / SR)

    def peak(f, half):
        a, b = np.searchsorted(fr, [f - half, f + half])
        i = a + int(np.argmax(S[a:b]))
        y0, y1, y2 = S[i - 1], S[i], S[i + 1]
        den = y0 - 2 * y1 + y2
        return (i + (0.5 * (y0 - y2) / den if den else 0.0)) * SR / nfft, float(S[i])

    low = [peak(k * f0, 0.04 * k * f0) for k in (1, 2, 3)]
    f1 = float(np.median([f / k for k, (f, _l) in zip((1, 2, 3), low)]))
    B = 0.0
    out: list = []
    for _ in range(2):
        out = []
        for k in range(1, kmax + 1):
            pred = k * f1 * np.sqrt(1 + B * k * k)
            if pred > fmax:
                break
            f, lv = peak(pred, min(0.45 * f1, (0.03 if not B else 0.012) * pred + 2.0))
            out.append((k, f, lv))
        top = max(lv for _k, _f, lv in out)
        bs = [((f / (k * f1)) ** 2 - 1) / k ** 2 for k, f, lv in out if k >= 4 and lv > top - 40]
        B = float(np.median(bs)) if bs else 0.0
    return out


def inharmonicity(x: np.ndarray, f0: float) -> tuple[float, int]:
    """(B, number of partials it rests on)."""
    pl = partials(x, f0)
    f1 = float(np.median([f / k for k, f, _l in pl[:3]]))
    top = max(lv for _k, _f, lv in pl)
    bs = [((f / (k * f1)) ** 2 - 1) / k ** 2 for k, f, lv in pl if k >= 4 and lv > top - 40]
    return (float(np.median(bs)) if bs else float("nan")), len(bs)


def decay_rates(x: np.ndarray, f0: float, t1: float = 1.2) -> dict[int, tuple[float, float]]:
    """{k: (frequency, dB per second)} of the partials over the first t1 seconds (STFT 4096/512)."""
    pl = partials(x, f0)
    f, t, Z = signal.stft(np.asarray(x[: int((t1 + 0.2) * SR)], dtype=np.float64), SR, nperseg=4096, noverlap=4096 - 512)
    L = 20 * np.log10(np.abs(Z) + 1e-12)
    out = {}
    for k, fk, _lv in pl:
        b = int(round(fk / (SR / 4096)))
        tr = L[max(0, b - 1): b + 2].max(axis=0)
        sel = (t > 0.06) & (t < t1) & (tr > tr.max() - 35)
        if sel.sum() > 8:
            out[k] = (fk, float(np.polyfit(t[sel], tr[sel], 1)[0]))
    return out


def rate_near(rates: dict, hz: float) -> float:
    c = [(abs(np.log2(f / hz)), r) for f, r in rates.values() if abs(np.log2(f / hz)) < 0.3]
    return min(c)[1] if c else float("nan")


def _take(takes, key):
    return next(t for t in takes if t.key == key)


def main():
    cal = load_calibration()
    cl = gt.classical_takes(cal["iowa"])
    ac = gt.acoustic_takes()
    el = gt.electric_takes()
    T = cal["takes"]

    def root(t):
        return midi_to_hz(t.midi + T[t.src][t.key.split("/", 1)[1]]["cents"] / 100.0)

    print("1. Stiffness B (x 1e-5) of the Iowa guitar, ff, frets 0-4 of each string (median), and how many frets it has")
    for s in (6, 5, 4, 3, 2, 1):
        bs = []
        for f in range(0, 5):
            t = next((t for t in cl if t.string == s and t.layer == "ff" and t.midi == gt.OPEN_STRINGS[s] + f), None)
            if t is not None:
                b, n = inharmonicity(gt.load(t), root(t))
                if n >= 4:
                    bs.append(b)
        top = max(t.midi - gt.OPEN_STRINGS[s] for t in cl if t.string == s)
        print(f"   string {s} ({midi_to_name(gt.OPEN_STRINGS[s])}): B {np.median(bs) * 1e5:6.1f}   highest recorded fret {top}")
    print("   the same note on string 4 and on string 3 (ff):")
    for midi in (55, 56, 57, 58, 59):
        row = []
        for s in (4, 3):
            t = next(t for t in cl if t.string == s and t.layer == "ff" and t.midi == midi)
            b, _n = inharmonicity(gt.load(t), root(t))
            row.append(f"string {s} fret {midi - gt.OPEN_STRINGS[s]}: B {b * 1e5:6.1f}")
        print(f"      {midi_to_name(midi)}: " + "   ".join(row))
    print("   for comparison (B x 1e-5): archtop, steel (Shinyguitar vl3) / electric, steel (green, f)")
    for name, midi in (("e2", 40), ("a2", 45), ("eb3", 51), ("gb3", 54), ("a3", 57), ("c4", 60), ("eb4", 63), ("a4", 69)):
        t = _take(ac, f"acoustic/ord/{name}_vl3_rr1")
        b, n = inharmonicity(gt.load(t), root(t))
        print(f"      archtop {midi_to_name(midi):4s}: B {b * 1e5:6.1f}")
    for name, midi in (("e3", 40), ("a3", 45), ("d4", 50), ("g4", 55), ("b4", 59), ("e5", 64)):
        t = _take(el, f"electric/ord/{name}_f_rr1")
        b, n = inharmonicity(gt.load(t), root(t))
        print(f"      electric {midi_to_name(midi):4s} (open string): B {b * 1e5:6.1f}")

    print("2. Decay of the partials near 1, 2 and 4 kHz (dB per second, first 1.2 s) and of the fundamental")
    rows = []
    for label, t in ([(f"Iowa string {s} open ({midi_to_name(gt.OPEN_STRINGS[s])})",
                       next(t for t in cl if t.string == s and t.layer == "ff" and t.midi == gt.OPEN_STRINGS[s])) for s in (3, 2, 1)]
                     + [("Iowa string 1 fret 5 (A4)", next(t for t in cl if t.string == 1 and t.layer == "ff" and t.midi == 69))]
                     + [(f"archtop {n} (steel)", _take(ac, f"acoustic/ord/{n}_vl3_rr1")) for n in ("gb3", "c4", "eb4", "a4")]
                     + [(f"electric {n} (steel)", _take(el, f"electric/ord/{n}_f_rr1")) for n in ("g4", "b4", "e5", "a5")]):
        r = decay_rates(gt.load(t), root(t))
        rows.append((label, r[1][1] if 1 in r else float("nan"), rate_near(r, 1000), rate_near(r, 2000), rate_near(r, 4000)))
        print(f"   {label:30s} fundamental {rows[-1][1]:7.1f}   1 kHz {rows[-1][2]:7.1f}   2 kHz {rows[-1][3]:7.1f}   4 kHz {rows[-1][4]:7.1f}")
    for name in ("Iowa", "archtop", "electric"):
        sel = [r for r in rows if r[0].startswith(name)]
        print(f"   median {name:9s}: fundamental {np.nanmedian([r[1] for r in sel]):6.1f}  1 kHz {np.nanmedian([r[2] for r in sel]):6.1f}"
              f"  2 kHz {np.nanmedian([r[3] for r in sel]):6.1f}  4 kHz {np.nanmedian([r[4] for r in sel]):6.1f} dB/s")


if __name__ == "__main__":
    main()
