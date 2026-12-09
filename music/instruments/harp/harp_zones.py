"""Harp sample zones and per-sample preprocessing (shared by instrument.py and harp_calib.py).

Sources (CC0): VCSL `Chordophones/Composite Chordophones/Concert Harp/KSHarp_<note>_<dyn><n>.wav` and two
alternative takes that only exist in VSCO 2 CE `Strings/Harp/` (KSHarp_E1_f.wav, KSHarp_D7_f.wav; used as round
robins). 20 of the other 21 VSCO harp files are byte-identical copies of VCSL files (checked by md5), so VCSL is
the master; the 21st, VSCO KSHarp_C3_mf, is a different take but its attack is cut off (excluded).
Harp file names are standard MIDI names (A2 = 45 = 110 Hz; the VSCO SFZ maps "A2" to key 45 and the measured
f0 agrees) - no octave offset for this instrument.

Excluded after inspection: KSHarp_G1_mp1 (no pluck: starts mid-ring at -60 dBFS), KSHarp_C3_mf3 and VSCO
KSHarp_C3_mf (the pluck attack is cut off: the file starts at full oscillation).

Preprocessing of one sample (all measured once by harp_calib.py, stored in calibration.json):
  1. onset = the MAIN rise of the pluck (1 ms envelope within 15 dB of its maximum over the first 150 ms);
     a quiet finger-contact precursor before it is kept (max 40 ms) but never defines the timing;
     `lead` = seconds from buffer start to that onset (the timing reference); 1 ms fade-in at the start
  2. rumble high-pass (2nd-order Butterworth) at half the lowest fundamental the zone serves
  3. mono-compatibility fix (spaced pair + soundboard radiation put some notes' fundamental 120..180 degrees
     out of phase between the mics, so the mixer's placement (pan -0.65, width 0.5) would lose 2..5 dB on
     them). Candidates, judged by the loudness after that placement and kept only if they gain >= 0.5 dB:
     a 2nd-order all-pass at the measured f0 (Q 3) on the right channel (rotates just the fundamental by 180
     degrees), or a fractional delay of the right channel within +-1 ms and +-half a period (a mic time
     alignment; the attack smears by < 1 ms)
  4. centring (CONTRACT 6: instruments output a centred image, the mixer pans): the takes lean 2..7 dB to the
     left; a static, energy-preserving L/R gain pair (from the first second after the pluck) centres each one
  5. peak control, only for takes whose peak exceeds their 400 ms loudness by more than 12.5 dB (a few takes
     have a 0.2 ms transient spike or an unusually violent attack bloom): a look-ahead peak limiter (1.5 ms
     look-ahead, 3 ms smoothing; the gain never exceeds the needed reduction) - a few dB for a few ms
  7. tail splice (soft takes only): the mf/p recordings reach their noise floor long before the string stops
     ringing (D2 mf: 5 s vs D2 f: 12.7 s), so a soft note left to ring would vanish early. A string's late ring
     does not depend on how hard it was plucked, so where the soft take has decayed 20 dB its sibling f take's
     tail takes over: retuned to the soft take's measured pitch, phase-aligned (cross-correlation within one
     period), level-matched, 0.5 s crossfade.
  6. end: cut where the ring has sunk into the noise floor or before a late extraneous noise (re-swell near
     the floor), then a raised-cosine fade over the last 12 % (0.3..2.5 s) so every buffer ends at exactly 0
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import signal

from core import SR
from core.dsp import raised_cosine
from core.paths import library
from core.resample import resample
from core.samples import load_sample
from core.theory import name_to_midi

HERE = Path(__file__).resolve().parent
CALIB_PATH = HERE / "calibration.json"
VCSL_DIR = ("Chordophones", "Composite Chordophones", "Concert Harp")
VSCO_DIR = ("Strings", "Harp")

LAYER_POS = {"p": 0.30, "mf": 0.55, "f": 0.85}   # dynamic position of each recorded layer (0 = ppp, 1 = fff)
SERVE = 2.6                                       # a zone serves pitches within +-SERVE semitones of its root

# (id, library, file, layer, rr)
ZONE_FILES = [
    ("E1_f", "vcsl", "KSHarp_E1_f1.wav", "f", 0), ("E1_f_vs", "vsco2ce", "KSHarp_E1_f.wav", "f", 1),
    ("G1_f", "vcsl", "KSHarp_G1_f1.wav", "f", 0),
    ("B1_f", "vcsl", "KSHarp_B1_f1.wav", "f", 0), ("B1_mf", "vcsl", "KSHarp_B1_mf1.wav", "mf", 0),
    ("D2_f", "vcsl", "KSHarp_D2_f1.wav", "f", 0), ("D2_mf", "vcsl", "KSHarp_D2_mf1.wav", "mf", 0),
    ("F2_f", "vcsl", "KSHarp_F2_f1.wav", "f", 0), ("F2_mf", "vcsl", "KSHarp_F2_mf1.wav", "mf", 0),
    ("A2_f", "vcsl", "KSHarp_A2_f1.wav", "f", 0), ("A2_mf", "vcsl", "KSHarp_A2_mf1.wav", "mf", 0),
    ("C3_f", "vcsl", "KSHarp_C3_f2.wav", "f", 0),
    ("E3_f", "vcsl", "KSHarp_E3_f1.wav", "f", 0), ("E3_mf", "vcsl", "KSHarp_E3_mf1.wav", "mf", 0),
    ("G3_f", "vcsl", "KSHarp_G3_f1.wav", "f", 0), ("G3_mf", "vcsl", "KSHarp_G3_mf1.wav", "mf", 0),
    ("B3_f", "vcsl", "KSHarp_B3_f1.wav", "f", 0), ("B3_mf", "vcsl", "KSHarp_B3_mf1.wav", "mf", 0),
    ("D4_f", "vcsl", "KSHarp_D4_f1.wav", "f", 0), ("D4_mf", "vcsl", "KSHarp_D4_mf1.wav", "mf", 0),
    ("F4_f", "vcsl", "KSHarp_F4_f1.wav", "f", 0), ("F4_mf", "vcsl", "KSHarp_F4_mf1.wav", "mf", 0),
    ("A4_f", "vcsl", "KSHarp_A4_f1.wav", "f", 0), ("A4_mf", "vcsl", "KSHarp_A4_mf1.wav", "mf", 0),
    ("C5_f", "vcsl", "KSHarp_C5_f1.wav", "f", 0), ("C5_mf", "vcsl", "KSHarp_C5_mf1.wav", "mf", 0),
    ("E5_f", "vcsl", "KSHarp_E5_f1.wav", "f", 0), ("E5_mf", "vcsl", "KSHarp_E5_mf1.wav", "mf", 0),
    ("G5_f", "vcsl", "KSHarp_G5_f1.wav", "f", 0), ("G5_mf", "vcsl", "KSHarp_G5_mf1.wav", "mf", 0),
    ("B5_f", "vcsl", "KSHarp_B5_f1.wav", "f", 0), ("B5_mf", "vcsl", "KSHarp_B5_mf1.wav", "mf", 0),
    ("D6_f", "vcsl", "KSHarp_D6_f1.wav", "f", 0), ("D6_mf", "vcsl", "KSHarp_D6_mf1.wav", "mf", 0),
    ("F6_f", "vcsl", "KSHarp_F6_f1.wav", "f", 0), ("F6_mf", "vcsl", "KSHarp_F6_mf1.wav", "mf", 0),
    ("A6_f", "vcsl", "KSHarp_A6_f1.wav", "f", 0), ("A6_mf", "vcsl", "KSHarp_A6_mf1.wav", "mf", 0),
    ("B6_f", "vcsl", "KSHarp_B6_f1.wav", "f", 0), ("B6_mf", "vcsl", "KSHarp_B6_mf1.wav", "mf", 0),
    ("D7_f", "vcsl", "KSHarp_D7_f1.wav", "f", 0), ("D7_f_vs", "vsco2ce", "KSHarp_D7_f.wav", "f", 1),
    ("D7_p", "vcsl", "KSHarp_D7_p1.wav", "p", 0),
    ("F7_f", "vcsl", "KSHarp_F7_f1.wav", "f", 0), ("F7_p", "vcsl", "KSHarp_F7_p1.wav", "p", 0),
]


@dataclass(frozen=True)
class HarpZone:
    zid: str
    path: str
    nominal: int            # MIDI note of the file name
    layer: str              # "p" | "mf" | "f"
    rr: int
    root: float             # measured sounding pitch (fractional MIDI) after preprocessing
    gain_db: float          # loudness normalisation (all zones to the same momentary-max loudness)
    lead: float             # s from buffer start to the pluck onset
    trim: int               # first sample kept (48 kHz frames of the cached sample)
    end: int                # last sample kept (exclusive)
    fade: int               # fade-out length (samples) ending at `end`
    et_cents: float         # etouffe: pitch offset of the attack portion (subtracted for staccato)
    et_db: float            # etouffe: level correction for this take
    hp_hz: float            # rumble high-pass
    ap_hz: float            # all-pass frequency for the mono fix (0 = none)
    rdelay: float           # s, fractional delay of the right channel for the mono fix (0 = none)
    gl: float               # static channel gains that centre the take's image (energy preserving)
    gr: float
    peak_thr: float         # peak limiter threshold (raw scale; 0 = off)
    splice: tuple = ()      # (sibling zid, splice sample, sibling read start, step, gain, xfade) or ()

    @property
    def pos(self) -> float:
        return LAYER_POS[self.layer]


def zone_path(lib: str, fname: str) -> Path:
    parts = VCSL_DIR if lib == "vcsl" else VSCO_DIR
    return library(lib).joinpath(*parts, fname)


def nominal_midi(fname: str) -> int:
    return name_to_midi(fname.split("_")[1])


# ------------------------------------------------------------------------------------------- DSP pieces
def allpass_sos(f0: float, q: float = 3.0) -> np.ndarray:
    w0 = 2 * np.pi * f0 / SR
    al = np.sin(w0) / (2 * q)
    c = np.cos(w0)
    b = np.array([1 - al, -2 * c, 1 + al])
    a = np.array([1 + al, -2 * c, 1 - al])
    return np.concatenate([b / a[0], a / a[0]])[None, :]


def find_onset(x: np.ndarray) -> tuple[int, int]:
    """(i_start, i_onset). The onset is the MAIN rise of the pluck: the first time the 1 ms RMS envelope comes
    within 15 dB of its maximum over the first 150 ms. Many takes have a quiet finger-contact precursor
    (-60..-70 dB) 5..25 ms before the pluck; it stays in the buffer (it sounds just before the beat, like a
    real finger) but never defines the timing. Start = where the signal last sat below 1 % of the peak
    before the precursor, minus 2 ms, but at most 40 ms before the onset."""
    a = np.abs(x).max(axis=1)
    pk = a.max()
    i5 = int(np.argmax(a > 0.05 * pk))
    w = 48
    ms = np.convolve((x.astype(np.float64) ** 2).mean(axis=1), np.ones(w) / w, mode="same")
    env = np.sqrt(ms)
    j0 = int(np.argmax(a > 0.003 * pk))
    seg = env[j0: j0 + int(0.15 * SR)]
    emax = seg.max()
    i_on = j0 + int(np.argmax(seg >= emax * 10 ** (-15 / 20)))
    env1 = np.convolve(a, np.ones(w) / w, mode="same")
    j = min(i5, i_on)
    while j > 0 and env1[j] > 0.01 * pk:
        j -= 1
    i_start = max(0, j - int(0.002 * SR), i_on - int(0.040 * SR))
    return i_start, i_on


def find_end(x: np.ndarray) -> int:
    """Index where the ring has sunk into the noise floor, or just before a late extraneous noise."""
    m = np.sqrt((x.astype(np.float64) ** 2).mean(axis=1))
    w = int(0.02 * SR)
    nf = len(m) // w
    env = 20 * np.log10(np.sqrt((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1)) + 1e-12)
    k = 5
    sm = np.convolve(env, np.ones(k) / k, mode="same")
    ipk = int(np.argmax(sm))
    tail = sm[int(nf * 0.75):]
    floor = float(np.percentile(tail, 10)) if len(tail) > 4 else float(sm.min())
    end_f = nf
    # first frame after the peak that is within 3 dB of the floor (signal gone)
    below = np.nonzero(sm[ipk:] <= floor + 3.0)[0]
    if len(below):
        end_f = ipk + int(below[0])
    # a re-swell: after the ring got within 8 dB of the floor, something rises > 10 dB above the running minimum
    runmin = np.minimum.accumulate(sm[ipk:])
    near = runmin <= floor + 8.0
    swell = np.nonzero(near & (sm[ipk:] > runmin + 10.0))[0]
    if len(swell):
        end_f = min(end_f, ipk + int(swell[0]) - 3)
    return int(min(len(x), max(end_f, ipk + 10) * w))


def fundamental_phase(x: np.ndarray, f0: float, i_on: int) -> float:
    """L/R phase difference (degrees) of the partial near f0 in the steady part 50..800 ms after the onset."""
    seg = x[i_on + int(0.05 * SR): i_on + int(0.8 * SR)].astype(np.float64)
    if len(seg) < 4096:
        return 0.0
    win = np.hanning(len(seg))[:, None]
    nfft = 1 << 19
    S = np.fft.rfft(seg * win, nfft, axis=0)
    fr = np.fft.rfftfreq(nfft, 1 / SR)
    lo, hi = np.searchsorted(fr, f0 * 0.97), np.searchsorted(fr, f0 * 1.03)
    i = lo + int(np.argmax(np.abs(S[lo:hi, 0]) + np.abs(S[lo:hi, 1])))
    return float(np.degrees(np.angle(S[i, 0] * np.conj(S[i, 1]))))


def centring_gains(x: np.ndarray, i_on: int) -> tuple[float, float]:
    """(gl, gr) that equalise the channel energies of the first second after the onset, total kept."""
    seg = x[i_on:i_on + SR].astype(np.float64)
    el, er = float(np.sum(seg[:, 0] ** 2)), float(np.sum(seg[:, 1] ** 2))
    em = 0.5 * (el + er)
    return float(np.sqrt(em / el)), float(np.sqrt(em / er))


def peak_limit(x: np.ndarray, thr: float, look: float = 0.0015) -> np.ndarray:
    """Look-ahead peak limiter: gain = smoothed sliding minimum of min(1, thr/|x|). The Hann smoothing
    window is no longer than the minimum window, so the gain never exceeds what each peak needs."""
    from scipy.ndimage import minimum_filter1d
    pk = np.abs(x).max(axis=1)
    r = np.minimum(1.0, thr / np.maximum(pk, 1e-12))
    if r.min() >= 1.0:
        return x
    w = int(look * SR)
    rm = minimum_filter1d(r, size=2 * w + 1, mode="nearest")
    win = np.hanning(2 * w + 1)
    win /= win.sum()
    g = np.minimum(np.convolve(rm, win, mode="same"), 1.0)
    return x * g[:, None]


def preprocess(raw: np.ndarray, trim: int, end: int, fade: int, hp_hz: float, ap_hz: float,
               rdelay: float = 0.0, gl: float = 1.0, gr: float = 1.0, peak_thr: float = 0.0) -> np.ndarray:
    """Apply the (measured) preprocessing to a raw 48 kHz stereo sample. Returns float32 (n, 2)."""
    x = raw[trim:end].astype(np.float64)
    if rdelay != 0.0:
        x[:, 1] = resample(np.ascontiguousarray(x[:, 1], dtype=np.float32), 1.0, out_len=len(x), start=-rdelay * SR)
    fi = min(len(x), int(0.002 * SR))
    x[:fi] *= raised_cosine(fi, True)[:, None]
    if hp_hz > 0:
        sos = signal.butter(2, hp_hz, "high", fs=SR, output="sos")
        x = signal.sosfilt(sos, x, axis=0)
    if ap_hz > 0:
        x[:, 1] = signal.sosfilt(allpass_sos(ap_hz), x[:, 1])
    if gl != 1.0 or gr != 1.0:
        x[:, 0] *= gl
        x[:, 1] *= gr
    if peak_thr > 0:
        x = peak_limit(x, peak_thr)
    fade = min(fade, len(x))
    if fade > 0:
        x[len(x) - fade:] *= raised_cosine(fade, False)[:, None]
    return np.ascontiguousarray(x, dtype=np.float32)


# ------------------------------------------------------------------------------------------- loading
@lru_cache(maxsize=1)
def load_calibration() -> dict:
    if not CALIB_PATH.exists():
        raise FileNotFoundError(f"{CALIB_PATH} missing: run python music/instruments/harp/harp_calib.py")
    return json.loads(CALIB_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def zones() -> tuple[HarpZone, ...]:
    cal = load_calibration()["zones"]
    out = []
    for zid, lib, fname, layer, rr in ZONE_FILES:
        c = cal[zid]
        out.append(HarpZone(zid=zid, path=str(zone_path(lib, fname)), nominal=nominal_midi(fname), layer=layer,
                            rr=rr, root=c["root"], gain_db=c["gain_db"], lead=c["lead"], trim=c["trim"],
                            et_cents=c.get("et_cents", 0.0), et_db=c.get("et_db", 0.0),
                            end=c["end"], fade=c["fade"], hp_hz=c["hp_hz"], ap_hz=c["ap_hz"],
                            rdelay=c.get("rdelay", 0.0), gl=c.get("gl", 1.0), gr=c.get("gr", 1.0),
                            peak_thr=c.get("peak_thr", 0.0), splice=tuple(c.get("splice", ()))))
    return tuple(out)


def splice_tail(x: np.ndarray, xs: np.ndarray, ns: int, fstart: float, step: float, gain: float, nx: int,
                rho: float = 1.0) -> np.ndarray:
    """x[:ns] then a crossfade (nx samples) into the sibling take xs read from input position `fstart` at
    `step` (retuned), scaled by `gain`. The crossfade gains are normalised for the measured correlation rho
    of the two (phase-aligned) signals, so the energy stays constant through the splice."""
    n_tail = int((len(xs) - 1 - fstart) / step)
    if n_tail <= nx:
        return x
    t = resample(np.ascontiguousarray(xs, dtype=np.float32), step, out_len=n_tail, start=fstart).astype(np.float64) * gain
    a = x[ns:ns + nx].astype(np.float64)
    nx = len(a)
    c = raised_cosine(nx, True)
    norm = 1.0 / np.sqrt((1 - c) ** 2 + c ** 2 + 2 * rho * c * (1 - c))
    cin, cout = (c * norm)[:, None], ((1 - c) * norm)[:, None]
    out = np.concatenate([x[:ns].astype(np.float64), a * cout + t[:nx] * cin, t[nx:]])
    return np.ascontiguousarray(out, dtype=np.float32)


@lru_cache(maxsize=64)
def zone_audio(z: HarpZone) -> np.ndarray:
    """Preprocessed (n, 2) float32 audio of a zone, read-only, cached per process."""
    if z.splice:
        sib_id, ns, fstart, step, gain, nx, rho = z.splice
        sib = next(q for q in zones() if q.zid == sib_id)
        y = preprocess(load_sample(z.path), z.trim, z.trim + int(ns) + int(nx) + 16, 0, z.hp_hz, z.ap_hz, z.rdelay, z.gl, z.gr, z.peak_thr)
        y = splice_tail(y, zone_audio(sib), int(ns), float(fstart), float(step), float(gain), int(nx), float(rho))
    else:
        y = preprocess(load_sample(z.path), z.trim, z.end, z.fade, z.hp_hz, z.ap_hz, z.rdelay, z.gl, z.gr, z.peak_thr)
    y.flags.writeable = False
    return y


@lru_cache(maxsize=64)
def zone_spectrum(z: HarpZone) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(band centre Hz, power over the first 400 ms, power over the first 100 ms) after the pluck, channels
    summed in power, 1/12-octave bands 20 Hz..20 kHz. Used to make the brightness shelf loudness-neutral
    with the same 400 ms / 100 ms weighting as the zone normalisation."""
    x = zone_audio(z).astype(np.float64)
    i0 = int(z.lead * SR)
    edges = 20.0 * 2.0 ** (np.arange(0, 121) / 12.0)
    centres = np.sqrt(edges[:-1] * edges[1:])
    out = []
    for dur in (0.4, 0.1):
        seg = x[i0:i0 + int(dur * SR)]
        n = len(seg)
        P = (np.abs(np.fft.rfft(seg * np.hanning(n)[:, None], 8 * 4096 if n < 8 * 4096 else n, axis=0)) ** 2).sum(axis=1)
        fr = np.fft.rfftfreq(8 * 4096 if n < 8 * 4096 else n, 1 / SR)
        idx = np.searchsorted(edges, fr) - 1
        ok = (idx >= 0) & (idx < len(edges) - 1)
        out.append(np.bincount(idx[ok], weights=P[ok], minlength=len(edges) - 1))
    keep = (out[0] > out[0].max() * 1e-9) | (out[1] > out[1].max() * 1e-9)
    return centres[keep], out[0][keep] + 1e-30, out[1][keep] + 1e-30
