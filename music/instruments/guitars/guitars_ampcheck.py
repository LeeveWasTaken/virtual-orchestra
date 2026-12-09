"""Measurements for the amplifier of guitar_overdrive (used by test_guitars.py, make_audition.py and the README).

  alias_floor(y, f0, ...)        strongest component of a held periodic tone that is NOT one of its harmonics,
                                 dB re the fundamental: what folded back from above the sampling rate
  harmonics(y, f0)               level of harmonics 2..n re the fundamental, and their sum (THD), dB
  drive(amp, x)                  how hard a signal drives an amplifier: compression (dB) and the share of the
                                 output that is not the linearly amplified input (dB)
  hold_time(y, t0, drop)         seconds a note holds its level (until it has fallen `drop` dB)
  intermodulation(y, pitches)    share of a chord's energy between 50 Hz and 1.5 kHz that belongs to none of
                                 its notes' harmonics (dB), and the share below the lowest note
  noise_floor(y, t0, t1)         level in a stretch that should be silent, dBFS

alias_floor and its helper are copied from music/instruments/synth/synth_analysis.py (folders never import each
other), so the amplifier's aliasing is measured exactly as the synthesizers' is.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from scipy import signal

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE.parents[1]), str(_HERE)):          # so that the report runs as a script too
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import SR
from core.theory import midi_to_hz

LINEAR_DB = -60.0              # an amplifier driven this much lower is linear (lead: harmonics below -65 dB)


def _mono(y: np.ndarray) -> np.ndarray:
    y = np.asarray(y, dtype=np.float64)
    return y.mean(axis=1) if y.ndim == 2 else y


def _spectrum(x: np.ndarray, beta: float = 20.0, pad: int = 4):
    w = np.kaiser(len(x), beta)
    nfft = 1 << int(np.ceil(np.log2(len(x) * pad)))
    S = np.abs(np.fft.rfft((x - x.mean()) * w, nfft))
    f = np.fft.rfftfreq(nfft, 1.0 / SR)
    return f, S


def _partial_windows(f: np.ndarray, fb: float, fixed: float, rel: float) -> np.ndarray:
    """True where a frequency lies within fixed + k fb rel of a partial k fb (k = 1, 2, ...)."""
    kmax = int(np.ceil((SR / 2 + fb) / fb)) - 1
    while (kmax + 1) * fb < SR / 2 + fb:
        kmax += 1
    while kmax * fb >= SR / 2 + fb:
        kmax -= 1
    k0 = np.floor(f / fb)
    out = np.zeros(len(f), dtype=bool)
    for k in (k0, k0 + 1.0):
        ok = (k >= 1) & (k <= kmax)
        out |= ok & (np.abs(f - k * fb) < fixed + k * fb * rel)
    wide = fixed + np.arange(1, kmax + 1) * fb * rel >= fb
    for k in (np.nonzero(wide)[0] + 1):
        out |= np.abs(f - k * fb) < fixed + k * fb * rel
    return out


def alias_floor(y: np.ndarray, f0: float, t0: float, t1: float, spread_cents: float = 12.0, fmin: float = 25.0,
                beta: float = 20.0) -> dict:
    """Strongest spectral component that is not within a harmonic window of f0, relative to the fundamental
    peak. Kaiser window (beta 20: side lobes far below -140 dB), so leakage cannot mask or fake anything. For a
    periodic input a static non-linearity with filters can only make harmonics: whatever else is there has
    folded back from above the (oversampled) sampling rate."""
    seg = _mono(y)[int(t0 * SR):int(t1 * SR)]
    lobe = 7.0 * SR / len(seg)
    f, S = _spectrum(seg, beta)
    sel = (f > f0 * 2 ** (-0.6 / 12)) & (f < f0 * 2 ** (0.6 / 12))
    ref = S[sel].max()
    mask = (f < fmin) | (f > SR / 2 - 50) | _partial_windows(f, f0, lobe, 2 ** (spread_cents / 1200) - 1)
    resid = np.where(mask, 0.0, S)
    i = int(np.argmax(resid))
    return {"floor_db": float(20 * np.log10(max(resid[i], 1e-300) / ref)), "at_hz": float(f[i])}


def harmonics(y: np.ndarray, f0: float, t0: float = 0.5, t1: float | None = None, n: int = 8) -> dict:
    """Harmonics 2..n of a steady tone re its fundamental (dB), all harmonics up to 20 kHz together (thd_db) and
    the even ones alone (even_db: what an asymmetric clipper adds and a symmetric one cannot)."""
    m = _mono(y)
    seg = m[int(t0 * SR):int(t1 * SR) if t1 else len(m)]
    f, S = _spectrum(seg, 20.0)
    lobe = 7.0 * SR / len(seg)

    def pk(fr):
        sel = (f > fr - lobe) & (f < fr + lobe)
        return float((S[sel] ** 2).sum())
    h = [pk(k * f0) for k in range(1, int(20000.0 / f0) + 1)]
    db = [10 * np.log10(v / h[0] + 1e-30) for v in h]
    return {"h": [round(float(v), 1) for v in db[1:n]], "thd_db": float(10 * np.log10(sum(h[1:]) / h[0] + 1e-30)),
            "even_db": float(10 * np.log10(sum(h[1::2]) / h[0] + 1e-30))}


def _kweighted(x: np.ndarray) -> np.ndarray:
    from core.dsp import biquad
    sos = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0), biquad("highpass", 38.0, 0.5, 0.0)])
    return signal.sosfilt(sos, x)


def drive(amp, x: np.ndarray, t0: float = 0.02, t1: float = 0.42) -> dict:
    """How hard the signal x (mono, what goes into the amplifier) drives `amp` between t0 and t1.
    compression_db: loudness the amplifier would give x if it stayed linear, minus the loudness it gives (the
    amplifier's output for x turned down by 60 dB, turned up again, is the linear answer).
    distortion_db: the share of the output's energy that is not the linear answer (after the best scaling of the
    linear answer): -40 dB is clean, -10 dB is clearly distorted, above -3 dB most of what sounds is new."""
    x = np.asarray(x, dtype=np.float64)
    y = amp.process(x)
    k = 10 ** (LINEAR_DB / 20.0)
    lin = amp.process(x * k) / k
    a, b = int(t0 * SR), int(t1 * SR)
    ya, la = _kweighted(y)[a:b], _kweighted(lin)[a:b]
    comp = 10 * np.log10((np.mean(la ** 2) + 1e-30) / (np.mean(ya ** 2) + 1e-30))
    ys, ls = y[a:b], lin[a:b]
    alpha = float(np.dot(ys, ls) / (np.dot(ls, ls) + 1e-30))
    res = ys - alpha * ls
    return {"compression_db": float(comp), "distortion_db": float(10 * np.log10((np.dot(res, res) + 1e-30) / (np.dot(ys, ys) + 1e-30))),
            "crest_db": float(20 * np.log10(np.abs(ys).max() / (np.sqrt(np.mean(ys ** 2)) + 1e-30)))}


def level_curve(y: np.ndarray, win: float = 0.05, hop: float = 0.01) -> tuple[np.ndarray, np.ndarray]:
    m = _mono(y)
    w, h = int(win * SR), int(hop * SR)
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    st = np.arange(0, max(1, len(m) - w), h)
    return st / SR, 10 * np.log10((c[st + w] - c[st]) / w + 1e-30)


def hold_time(y: np.ndarray, t0: float = 0.1, drop: float = 6.0) -> float | None:
    """Seconds after t0 until the 50 ms level has fallen `drop` dB below its level at t0 (None: it never does)."""
    t, e = level_curve(y)
    i0 = int(np.searchsorted(t, t0))
    below = np.nonzero(e[i0:] < e[i0] - drop)[0]
    return float(t[i0 + below[0]] - t0) if len(below) else None


def intermodulation(y: np.ndarray, pitches, t0: float = 0.25, t1: float = 1.25, lo: float = 50.0, hi: float = 1500.0,
                    cents: float = 45.0) -> dict:
    """Of a chord's energy between `lo` and `hi`: the share (dB) that lies outside every window of +-`cents`
    around a harmonic of one of its notes. One amplifier for the whole chord puts sum and difference tones
    there; one amplifier per note cannot. below_root_db: the share under 0.8 x the lowest note (difference
    tones). off_series_db: the share that lies on no harmonic of HALF the lowest note's frequency. Root, fifth
    and octave are harmonics 2, 3 and 4 of that frequency, and so is every sum and difference of their
    partials: a power chord's intermodulation lands on one harmonic series and is heard as one note; a chord
    with a third puts it between."""
    seg = _mono(y)[int(t0 * SR):int(t1 * SR)]
    f, S = _spectrum(seg, 12.0, pad=2)
    P = S ** 2
    band = (f >= lo) & (f <= hi)
    lobe = 4.5 * SR / len(seg)
    own = np.zeros(len(f), dtype=bool)
    for p in pitches:
        own |= _partial_windows(f, midi_to_hz(p), lobe, 2 ** (cents / 1200) - 1)
    tot = P[band].sum() + 1e-30
    root = midi_to_hz(min(pitches))
    series = _partial_windows(f, root / 2.0, lobe, 2 ** (cents / 1200) - 1)
    return {"between_db": float(10 * np.log10(P[band & ~own].sum() / tot + 1e-30)),
            "below_root_db": float(10 * np.log10(P[band & (f < 0.8 * root)].sum() / tot + 1e-30)),
            "off_series_db": float(10 * np.log10(P[band & ~series].sum() / tot + 1e-30))}


def component_db(y: np.ndarray, hz: float, ref_hz: float, t0: float = 0.25, t1: float = 1.25, cents: float = 30.0) -> float:
    """Level of the component at `hz` re the one at `ref_hz` (dB), each the strongest line within +-cents."""
    seg = _mono(y)[int(t0 * SR):int(t1 * SR)]
    f, S = _spectrum(seg, 12.0, pad=2)

    def pk(fr):
        sel = (f > fr * 2 ** (-cents / 1200)) & (f < fr * 2 ** (cents / 1200))
        return float(S[sel].max())
    return float(20 * np.log10(pk(hz) / (pk(ref_hz) + 1e-30) + 1e-30))


def noise_floor(y: np.ndarray, t0: float, t1: float) -> float:
    seg = _mono(y)[int(t0 * SR):int(t1 * SR)]
    return float(10 * np.log10(np.mean(seg ** 2) + 1e-30))


def between_partials(y: np.ndarray, pitch: float, t0: float, t1: float, lo: float = 1500.0, hi: float = 5000.0,
                     cents: float = 45.0) -> float:
    """Level (dBFS) of what lies between the partials of a single note in lo..hi: late in a ringing note the
    string has left that band, and what is there is noise."""
    seg = _mono(y)[int(t0 * SR):int(t1 * SR)]
    f, S = _spectrum(seg, 12.0, pad=2)
    P = S ** 2
    own = _partial_windows(f, midi_to_hz(pitch), 4.5 * SR / len(seg), 2 ** (cents / 1200) - 1)
    band = (f >= lo) & (f <= hi)
    return float(10 * np.log10(P[band & ~own].sum() * np.mean(seg ** 2) / (P.sum() + 1e-30) + 1e-30))


def probe(f0: float, secs: float = 2.0, peak: float = 0.7, string: bool = False) -> np.ndarray:
    """A periodic test tone for the amplifier at the level of the hardest pluck (the green guitar's loudest
    note peaks at 0.66): a sine, or `string`: harmonics falling as 1 / k up to 8 kHz."""
    t = np.arange(int(secs * SR)) / SR
    if not string:
        return peak * np.sin(2 * np.pi * f0 * t)
    x = sum(np.sin(2 * np.pi * k * f0 * t + 0.3 * k) / k for k in range(1, int(8000.0 / f0) + 1))
    return x * peak / np.abs(x).max()


# ------------------------------------------------------------------------------------------ the README's numbers
def report() -> None:
    """Prints the measurements the README quotes that the test suite does not print (about 2 minutes)."""
    import sys
    from dataclasses import replace
    from pathlib import Path
    here = Path(__file__).resolve().parent
    for q in (str(here.parents[1]), str(here)):
        if q not in sys.path:
            sys.path.insert(0, q)
    import guitars_amp as GA
    import guitars_overdrive as GO
    import guitars_takes as gt
    import instrument as guitars
    from core.events import NoteEvent as N
    from guitars_player import mmax_lufs

    print("cabinet, dB re 800 Hz:", GA.cabinet_response())
    f = np.array([82.0, 110.0, 220.0, 440.0, 880.0, 1760.0, 3520.0, 5000.0])
    for name in GA.SOUNDS:
        print(f"{name}: small-signal gain (dB) " + " ".join(f"{int(x)}:{g:.1f}" for x, g in zip(f, GA.Amp(name).response(f))))
    print()
    print("alias floor (dB re f0) by oversampling: sine D6 / sine 4.7 kHz / string-like D6, peak 0.7")
    for name in GA.SOUNDS:
        row = []
        for L in (1, 2, 4, 8, 16):
            a = GA.Amp(name, oversample=L)
            v = [alias_floor(a.process(probe(f0, 2.0, string=st)), f0, 0.8, 1.95)["floor_db"] for f0, st in ((1174.66, False), (4698.64, False), (1174.66, True))]
            row.append(f"{L}x " + " / ".join(f"{x:.0f}" for x in v))
        print(f"  {name:7s} " + "   ".join(row))
    old = replace(GA.SOUNDS["lead"], stages=(GA.Stage(21.0, 1.0, 1.6, 40.0, 9000.0), GA.Stage(17.0, 1.0, 1.5, 130.0, 6500.0), GA.Stage(11.0, 1.0, 1.4, 130.0, 6000.0)))
    v = [alias_floor(GA.Amp("lead", sound=old).process(probe(f0, 2.0, string=st)), f0, 0.8, 1.95)["floor_db"] for f0, st in ((1174.66, False), (4698.64, False), (1174.66, True))]
    print("  lead with the gain spread 21 / 17 / 11 dB and low-passes at 9 / 6.5 / 6 kHz, 8x: " + " / ".join(f"{x:.0f}" for x in v))
    for name in GA.SOUNDS:
        sym = replace(GA.SOUNDS[name], stages=tuple(replace(st, neg=st.pos) for st in GA.SOUNDS[name].stages))
        x = probe(220.0, 2.0, peak=10 ** (-34 / 20.0) * np.sqrt(2))
        keep = GA.BIAS
        h1 = harmonics(GA.Amp(name).process(x), 220.0, 0.8, 1.95)
        GA.BIAS = 0.0
        tri = GA.triode.__defaults__
        GA.triode.__defaults__ = (0.0,)
        h0 = harmonics(GA.Amp(name, sound=sym).process(x), 220.0, 0.8, 1.95)
        GA.triode.__defaults__ = tri
        GA.BIAS = keep
        print(f"  {name}: 2nd harmonic of a -34 dBFS sine: both half-waves at one limit, at rest where they meet {h0['h'][0]:.0f} dB; as built {h1['h'][0]:.0f} dB")

    plain = guitars.INSTRUMENTS["guitar_overdrive"](humanize=False, limiter=False)

    def di(ps, vel=100):
        return plain.render_di([N(q, 0.0, 2.0, vel, "sustain", params={"_take": 0}) for q in ps])
    print()
    print("chords, rhythm: the bass cut in front (tight) and the coupling high-pass between the stages")
    base = GA.SOUNDS["rhythm"]
    for label, snd in (("no bass cut, coupling 20 Hz", replace(base, tight=(260.0, 0.0), stages=tuple(replace(st, hp=20.0 if k else st.hp) for k, st in enumerate(base.stages)))),
                       ("as built (260 Hz -9 dB, 120 Hz)", base)):
        amp = GA.Amp("rhythm", sound=snd)
        for name, ps in (("A5", (45, 52, 57)), ("D5", (50, 57, 62)), ("G5", (55, 62, 67)), ("E major", (40, 47, 52, 56, 59, 64))):
            im = intermodulation(amp.process(di(ps)), ps)
            print(f"  {label:32s} {name:8s} between {im['between_db']:6.1f}  off the series {im['off_series_db']:6.1f}  below the root {im['below_root_db']:6.1f}")
    print("chord against one string (LUFS, the amplifier alone, velocity 100):")
    for name in GA.SOUNDS:
        amp = GA.Amp(name)
        one = mmax_lufs(amp.process(di([45])))
        print(f"  {name}: A5 {mmax_lufs(amp.process(di((45, 52, 57)))) - one:+.1f} dB, A minor five strings {mmax_lufs(amp.process(di((45, 52, 57, 60, 64)))) - one:+.1f} dB")

    print()
    print("hiss late in a ringing note (1.5-5 kHz between the partials, 2.5-3.5 s in), dBFS: median / worst of 10 notes")
    notes = ((40, 96), (45, 40), (50, 64), (57, 96), (57, 40), (62, 64), (64, 96), (64, 40), (69, 64), (76, 96), (76, 40))
    for name in ("crunch", "rhythm", "lead"):
        for dn in (False, True):
            keep = GO.denoised
            if not dn:
                GO.denoised = lambda take: gt.load(take)
            inst = guitars.INSTRUMENTS["guitar_overdrive"](sound=name, humanize=False, limiter=False)
            v = [between_partials(inst.render([N(q, 0.0, 1.0, vel, "sustain", params={"_take": 0, "ring": True}), N(q, 5.0, 0.1, 1, "sustain")]), q, 2.5, 3.5)
                 for q, vel in notes if q < 76 or vel > 40]
            GO.denoised = keep
            print(f"  {name:7s} denoise {'on ' if dn else 'off'}: {np.median(v):6.1f} / {max(v):6.1f}")


if __name__ == "__main__":
    report()
