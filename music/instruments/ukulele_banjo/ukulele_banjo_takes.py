"""The recordings behind `ukulele` and `banjo`: inventory, preparation and per-take measurements.

Sources (both CC0, pinned in music/libraries.json, see README):
  freepats_ukulele   FreePats Ukulele 2026-08-11: a tenor ukulele (Flight Fireball), 13 notes C4..C6 (one take,
                     one dynamic, mono, 48 kHz 24-bit, high-passed at 190 Hz by its maker) + body-tap + chuck.
  ganjo              "ganjo" by itsclipping: a six-string guitar-banjo (SX), 61 stereo WAV, 44.1 kHz float.
                     NOT a five-string banjo. Every file sounds ONE OCTAVE BELOW ITS NAME ("A#4" is A#3, as the
                     maker's own SFZ maps it), 4..50 cents sharp of A = 440 and differently so take by take.

prepared(take) returns the take ready to play: (n, 2) float64 at 48 kHz, the pluck exactly LEAD samples in,
  * banjo: both channels brought to the same energy (the recordings lean 0.3..3.4 dB to the right),
  * a causal high-pass against sub-sonic bumps (the banjo files carry 4..15 Hz at -25..-40 dB),
  * the pitch made steady: the take's pitch is followed through time (the instantaneous frequency of its
    strongest partials) and the take is read a little faster or slower so that every moment has the pitch of
    the ringing part. Plucked strings start sharp and settle; several banjo takes start 15..40 cents OFF,
  * from 60 ms after the pluck a zero-phase high-pass at HP_RATIO x the fundamental is faded in: the pluck keeps
    its body knock, the ringing part loses the hum and the sympathetic strings BELOW the note,
  * the end faded where the recording stops (ukulele: 60..70 dB under the peak) or, banjo, where the note has
    fallen 42 dB under its peak (what follows in those files is other strings ringing, not the note).
Nothing is cached on disk: preparing all takes costs about a second.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy import signal

from core import SR
from core.analysis import _kweight, lufs_momentary_max, measure_f0, peak_db, spectral_centroid
from core.paths import library
from core.samples import load_sample
from core.theory import hz_to_midi, midi_to_hz, name_to_midi

LEAD = 96                   # samples before the pluck in every prepared take (2 ms)
ONSET_HP_HZ = 1500.0        # the pluck is found in what lies above this ...
ONSET_FRAC = 0.25           # ... where its envelope first reaches this share of its maximum
HP_RATIO = 0.70             # ringing part: zero-phase high-pass at this x the fundamental ...
HP_FADE = (0.060, 0.120)    # ... faded in between these times after the pluck (s)
SUBSONIC_HZ = {"ukulele": 150.0, "banjo": 45.0}   # causal 2nd-order high-pass on the whole take
ATT_WIN = 0.120             # s: the "attack loudness" window (what a fast roll lets you hear of each note)
# banjo: a take ends where its envelope has fallen this far under its maximum (+3 dB). What the files hold after
# that is not the note any more but the other strings ringing along, tens of cents away from the note (take
# "G4": the open G#3 string, read 20 cents off the note by the contract's held-note window)
RING_FLOOR_DB = {"banjo": 45.0}

# ganjo files left out, with the measurement that excluded them (ukulele_banjo_calibrate.py prints them again)
EXCLUDE = {
    "banjo/F#4_4": "a natural harmonic (558 Hz = C#5 on the F#3 string), not a plucked F#3; unused by the maker's SFZ too",
    "banjo/F#3_2": "the same recording as F#3 (waveform correlation 0.998)",
    "banjo/C#4_2": "the same recording as C#4 (0.999)",
    "banjo/G#4_6": "the same recording as G#4_5 (0.999)",
    "banjo/A#4_8": "the same recording as A#4_7 (0.9995)",
    "banjo/B4_5": "the same recording as B4_4 (0.999)",
    "banjo/A#4_11": "cut off 21 dB under its peak after 0.5 s",
    "banjo/G#5": "starts 140 cents flat (388 Hz for 80 ms, then 420 Hz): a slide into the note; G#5_2 plays G#4",
    # pitch not steady even after the flattening: the contract's two windows (0.12 s .. end, 0.03 .. 0.6 s)
    # read more than 5 cents apart (numbers: as recorded)
    "ukulele/F#4": "two components 12 cents apart (a loud early one, a soft tail): the two windows read 14.9 cents "
                   "apart as recorded and 9.5 after the flattening; G4 plays F#4",
    "banjo/G#3_2": "pitch drifts 7.6 cents; other strings ring 11.5 dB under the note",
    "banjo/G4_2": "pitch drifts 19.5 cents inside 0.4 s",
    "banjo/G4": "63 cents sharp of its name and drifting: the two windows read 11.3 cents apart; the F#3 takes play G3",
    "banjo/D#5": "pitch drifts 15.1 cents; unused by the maker's SFZ too",
    # other strings ring along: energy off the note's partials above -12 dB of the whole (50..500 ms)
    "banjo/A3": "other strings ring 9.2 dB under the note (A3_2: 23.8 dB)",
    "banjo/B3": "other strings ring 10.5 dB under the note (the F#3 string's octave at -9 dB); A#3 plays B3",
    "banjo/F#4_5": "other strings ring 10.1 dB under the note",
    "banjo/F#4_6": "a second note in the take (393 Hz, louder than the F#3 it is named for): 5.5 dB off the partials",
    "banjo/A#4_5": "other strings ring 6.9 dB under the note",
    "banjo/B4_2": "other strings ring 10.0 dB under the note",
    # the ringing note swells again: a beat with a string a few Hz away (50 ms envelope, down to -30 dB)
    "banjo/G#5_2": "beats: the envelope rises again by 3, 4 and 7 dB while it decays (period 0.3 s); G5 and A#5 play G#4 and A4",
    "banjo/B5": "dips 18 dB under its peak 150 ms after the pluck and comes back by 7 dB; A#5 plays B4 and above",
    # another stroke altogether
    "banjo/F#4": "a much harder stroke than every other take (centroid 1197 Hz against 468..532); unused by the maker's SFZ too",
}


@dataclass(frozen=True)
class Take:
    key: str            # "ukulele/C4", "banjo/A#4_3", "ukulele/chuck"
    path: str
    inst: str           # ukulele | banjo
    nominal: int        # sounding MIDI note the take is named for (banjo: file name - 12); 0 for chuck and tap
    perc: bool = False


def _banjo_nominal(stem: str) -> int:
    m = re.search(r"- ([A-G]#?\d)(?:_\d+)?$", stem)
    return name_to_midi(m.group(1)) - 12


@lru_cache(maxsize=1)
def all_takes() -> tuple[Take, ...]:
    out: list[Take] = []
    root = library("freepats_ukulele")
    for p in sorted(root.rglob("samples/*.flac")) + sorted(root.rglob("samples/*.wav")):
        if p.stem in ("body-tap", "chuck"):
            out.append(Take(f"ukulele/{'tap' if p.stem == 'body-tap' else 'chuck'}", str(p), "ukulele", 0, True))
        else:
            out.append(Take(f"ukulele/{p.stem}", str(p), "ukulele", name_to_midi(p.stem)))
    for p in sorted(library("ganjo").rglob("Common/*.wav")):
        out.append(Take("banjo/" + p.stem.split("- ")[-1], str(p), "banjo", _banjo_nominal(p.stem)))
    return tuple(out)


@lru_cache(maxsize=1)
def inventory() -> tuple[Take, ...]:
    """The takes the instruments play (EXCLUDE removed)."""
    return tuple(t for t in all_takes() if t.key not in EXCLUDE)


def by_key() -> dict[str, Take]:
    return {t.key: t for t in all_takes()}


# ------------------------------------------------------------------------------------------ preparation
def rise(n: int) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)


def envelope_db(m: np.ndarray, win: float = 0.03, hop: float = 0.005) -> np.ndarray:
    w, h = int(win * SR), int(hop * SR)
    c = np.concatenate([[0.0], np.cumsum(np.asarray(m, dtype=np.float64) ** 2)])
    starts = np.arange(0, max(1, len(m) - w), h)
    return 10 * np.log10((c[np.minimum(starts + w, len(m))] - c[starts]) / w + 1e-30)


def find_onset(m: np.ndarray) -> int:
    """The pluck: the first sample where what lies above ONSET_HP_HZ (the click of finger or pick), smoothed over
    0.5 ms, reaches ONSET_FRAC of its maximum in the 60 ms after the sound begins. (The whole signal's rise would
    not do: two banjo takes, "G5" and "G#5_2", begin with a low thump 2.2 and 4.6 ms before the pick leaves the
    string, and a roll made of takes aligned on the thump limps by that much.)"""
    k = max(1, int(0.0005 * SR))
    a = np.convolve(np.abs(m), np.ones(k) / k, mode="same")
    first = int(np.argmax(a >= 0.10 * a.max()))
    h = np.abs(signal.sosfilt(signal.butter(2, ONSET_HP_HZ, "high", fs=SR, output="sos"), m))
    hs = np.convolve(h, np.ones(k) / k, mode="same")
    a0, a1 = max(0, first - int(0.005 * SR)), min(len(m), first + int(0.060 * SR))
    seg = hs[a0:a1]
    return a0 + int(np.argmax(seg >= ONSET_FRAC * seg.max()))


def _raw(t: Take) -> np.ndarray:
    x = np.array(load_sample(t.path), dtype=np.float64)
    if t.inst == "banjo":
        # centre the image: the same energy in both channels (total energy kept)
        m = x.mean(axis=1)
        on = find_onset(m)
        seg = x[on: on + int(0.3 * SR)]
        el, er = float(np.sum(seg[:, 0] ** 2)), float(np.sum(seg[:, 1] ** 2))
        if el > 0 and er > 0:
            mid = np.sqrt(0.5 * (el + er))
            x[:, 0] *= mid / np.sqrt(el)
            x[:, 1] *= mid / np.sqrt(er)
    return x


@lru_cache(maxsize=256)
def prepared(key: str, f0_hz: float = 0.0, stiff: float = 0.0, flat: bool = True) -> np.ndarray:
    """The take ready to play (see the module text). f0_hz = its measured fundamental and stiff = its measured
    stiffness B (f0_hz = 0: neither pitch flattening nor the high-pass of the ringing part: used once, to
    measure the fundamental). flat=False leaves the pitch as recorded (measurements, tests)."""
    t = by_key()[key]
    x = _raw(t)
    hz = SUBSONIC_HZ[t.inst] if not t.perc else (45.0 if t.key.endswith("chuck") else 80.0)
    x = signal.sosfilt(signal.butter(2, hz, "high", fs=SR, output="sos"), x, axis=0)
    on = find_onset(x.mean(axis=1))
    if on < LEAD:
        x = np.concatenate([np.zeros((LEAD - on, 2)), x])
        on = LEAD
    x = x[on - LEAD:]
    # end: where the 30 ms envelope first comes within 3 dB of the level the file ends on, or the file's end
    e = envelope_db(x.mean(axis=1))
    ip = int(np.argmax(e))
    if len(e) > ip + 8:
        floor = max(float(np.min(e[ip:])), float(e[ip]) - RING_FLOOR_DB.get(t.inst, 80.0))
        below = np.nonzero(e[ip:] <= floor + 3.0)[0]
        end = min(len(x), int((ip + below[0]) * 0.005 * SR + 0.03 * SR)) if len(below) else len(x)
        x = x[:max(end, int(0.08 * SR))]
    if f0_hz > 0 and not t.perc and flat:
        for _ in range(FLAT_PASSES):          # the 30 ms smoothing under-reads a fast glide: follow it again
            x = warp(x, flatten_curve(x.mean(axis=1), f0_hz, stiff))
    if f0_hz > 0 and not t.perc:
        fc = HP_RATIO * f0_hz
        if fc > 1.3 * hz:
            hp = signal.sosfiltfilt(signal.butter(4, fc, "high", fs=SR, output="sos"), x, axis=0)
            a, b = LEAD + int(HP_FADE[0] * SR), LEAD + int(HP_FADE[1] * SR)
            w = np.zeros(len(x))
            if a < len(x):
                k = min(b, len(x)) - a
                w[a:a + k] = rise(b - a)[:k]
                w[a + k:] = 1.0
            x = x * (1.0 - w)[:, None] + hp * w[:, None]
    fi = int(0.001 * SR)
    x[:fi] *= rise(fi)[:, None]
    fo = int(np.clip(0.15 * len(x), 0.012 * SR, 0.20 * SR))
    x[len(x) - fo:] *= rise(fo)[::-1][:, None]
    x.flags.writeable = False
    return x


# ------------------------------------------------------------------------------------------ pitch flattening
FLAT_BAND_CENTS = 70.0      # each partial is followed inside +-70 cents of where the take's pitch puts it
FLAT_SMOOTH = 0.030         # s: the track is smoothed over 30 ms (weighted by the partials' energy)
FLAT_MAX_CENTS = 60.0       # no correction beyond this
FLAT_HOLD = 0.012           # s: the pluck itself has no pitch; the track's value at 12 ms is used before it
FLAT_OVERSAMPLE = 4
FLAT_PASSES = 3


def pitch_track(m: np.ndarray, f0_hz: float, B: float = 0.0, kmax: int = 8) -> tuple:
    """Pitch of a take over time: (cents re f0 at every sample, weight = summed energy of the partials followed).
    Partials 1..kmax that stand within 25 dB of the strongest are band-passed (+-FLAT_BAND_CENTS, zero phase),
    their instantaneous frequency (analytic signal) is averaged with their energy as weight, then smoothed."""
    m = np.asarray(m, dtype=np.float64)
    n = len(m)
    seg = m[LEAD: LEAD + int(0.35 * SR)]
    nfft = 1 << 16
    S = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft))
    df = SR / nfft
    cand = []
    for k in range(1, kmax + 1):
        fk = k * f0_hz * np.sqrt(1.0 + B * k * k)
        if fk * 1.05 > 0.2 * SR:
            break
        i0, i1 = int(fk * 0.97 / df), int(fk * 1.03 / df) + 1
        cand.append((k, fk, float(S[i0:i1].max())))
    top = max(c[2] for c in cand)
    num = np.zeros(n)
    den = np.zeros(n)
    w = 2.0 ** (FLAT_BAND_CENTS / 1200.0)
    for k, fk, a in cand:
        if a < top * 10 ** (-25 / 20):
            continue
        sos = signal.butter(2, [fk / w, fk * w], "band", fs=SR, output="sos")
        z = signal.hilbert(signal.sosfiltfilt(sos, m))
        ph = np.unwrap(np.angle(z))
        inst = np.gradient(ph) * SR / (2 * np.pi)
        e = np.abs(z) ** 2
        c = 1200.0 * np.log2(np.clip(inst, fk / (w * w), fk * w * w) / fk)
        num += e * c
        den += e
    k = max(3, int(FLAT_SMOOTH * SR)) | 1
    win = np.hanning(k + 2)[1:-1]
    num_s = np.convolve(num, win, mode="same")
    den_s = np.convolve(den, win, mode="same")
    return num_s / np.maximum(den_s, 1e-30), den_s


def flatten_curve(m: np.ndarray, f0_hz: float, B: float = 0.0) -> np.ndarray:
    """Cents by which the take's pitch differs, at every sample, from the pitch of its ringing part (the energy-
    weighted mean from 0.1 s after the pluck on). Held before FLAT_HOLD and once the partials have fallen 35 dB
    under their maximum; limited to +-FLAT_MAX_CENTS."""
    c, wgt = pitch_track(m, f0_hz, B)
    n = len(c)
    a = min(n - 1, LEAD + int(0.10 * SR))
    b = min(n, LEAD + int(0.60 * SR))
    ref = float(np.sum(c[a:b] * wgt[a:b]) / max(np.sum(wgt[a:b]), 1e-30)) if b > a else 0.0
    d = c - ref
    h = min(n - 1, LEAD + int(FLAT_HOLD * SR))
    d[:h] = d[h]
    ok = wgt > wgt.max() * 10 ** (-35 / 10)
    last = int(np.nonzero(ok)[0][-1]) if ok.any() else n - 1
    last = max(last, h)
    d[last:] = d[last]
    return np.clip(d, -FLAT_MAX_CENTS, FLAT_MAX_CENTS)


def warp(x: np.ndarray, cents: np.ndarray) -> np.ndarray:
    """Read x so that a pitch `cents` above the reference comes out at the reference: the local reading speed
    is 2 ** (-cents / 1200). 4x oversampled, cubic (Catmull-Rom) interpolation: images below -70 dB up to
    12 kHz. The pluck (sample LEAD) stays where it is."""
    n = len(x)
    speed = 2.0 ** (-np.asarray(cents, dtype=np.float64) / 1200.0)
    # position read at output sample i: integrate the speed found at the position itself (two passes suffice,
    # the speed changes slowly)
    pos = np.arange(n, dtype=np.float64)
    for _ in range(3):
        sp = np.interp(pos, np.arange(n), speed)
        pos = np.concatenate([[0.0], np.cumsum(sp[:-1])])
        pos += LEAD - np.interp(LEAD, np.arange(n), pos)
    keep = (pos >= 0) & (pos <= n - 1)
    pos = pos[keep]
    up = signal.resample_poly(x, FLAT_OVERSAMPLE, 1, axis=0)
    q = pos * FLAT_OVERSAMPLE
    i = np.clip(np.floor(q).astype(np.int64), 1, len(up) - 3)
    t = (q - i)[:, None]
    p0, p1, p2, p3 = up[i - 1], up[i], up[i + 1], up[i + 2]
    y = p1 + 0.5 * t * (p2 - p0 + t * (2 * p0 - 5 * p1 + 4 * p2 - p3 + t * (3 * (p1 - p2) + p3 - p0)))
    if not keep[0]:                                    # (cannot happen for a take that starts LEAD before the pluck)
        y = np.concatenate([np.zeros((int(np.argmax(keep)), x.shape[1])), y])
    return y


# ------------------------------------------------------------------------------------------ measurement
def series_f0(m: np.ndarray, guess_hz: float, t0: float, t1: float, kmax: int = 12, span: float = 80.0) -> dict:
    """Fundamental from the partial series, safe against weak fundamentals (the banjo's low strings: -30 dB) and
    against the other strings ringing along: (1) the f within +-span cents of the guess that maximises the summed
    log-magnitude at its first partials, (2) each partial's peak within +-20 cents of k f (with the stiffness B
    refined once), (3) weighted fit of f_k = k f0 sqrt(1 + B k^2). Returns f0, B, the partials used and the
    share of energy that is NOT on a partial (dB re total, 40 Hz up)."""
    seg = np.asarray(m[int(t0 * SR): int(t1 * SR)], dtype=np.float64)
    seg = (seg - seg.mean()) * np.hanning(len(seg))
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 8)))
    mag = np.abs(np.fft.rfft(seg, nfft))
    S = 20 * np.log10(mag + 1e-12)
    df = SR / nfft
    ks = [k for k in range(1, kmax + 1) if k * guess_hz * 1.06 < 0.45 * SR]
    grid = guess_hz * 2.0 ** (np.linspace(-span, span, 321) / 1200.0)
    top = S.max()
    score = np.zeros(len(grid))
    for k in ks:
        idx = np.clip(np.round(k * grid / df).astype(int), 0, len(S) - 1)
        score += np.maximum(S[idx], top - 50.0)
    f = float(grid[int(np.argmax(score))])
    B = 0.0
    pk: list = []
    for _ in range(2):
        pk = []
        for k in ks:
            fk = k * f * np.sqrt(1.0 + B * k * k)
            i0, i1 = int(fk * 2 ** (-20 / 1200) / df), int(fk * 2 ** (20 / 1200) / df) + 2
            i = i0 + int(np.argmax(S[i0:i1]))
            a, b, c = S[i - 1], S[i], S[i + 1]
            p = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
            pk.append((k, (i + p) * df, float(b)))
        strongest = max(p[2] for p in pk)
        use = [p for p in pk if p[2] > strongest - 30.0]
        kk = np.array([p[0] for p in use], dtype=float)
        ff = np.array([p[1] for p in use])
        w = 10 ** (np.array([p[2] for p in use]) / 20.0)
        y = (ff / kk) ** 2
        f0sq, slope = float(np.sum(w * y) / np.sum(w)), 0.0
        if len(use) >= 4:
            A = np.stack([np.ones_like(kk), kk ** 2], axis=1) * w[:, None]
            sol, *_ = np.linalg.lstsq(A, y * w, rcond=None)
            if sol[0] > 0 and 0.0 <= sol[1] / sol[0] < 3e-3:
                f0sq, slope = float(sol[0]), float(sol[1])
        f, B = float(np.sqrt(f0sq)), slope / f0sq
    fr = np.fft.rfftfreq(nfft, 1 / SR)
    P = mag ** 2
    on_partial = np.zeros(len(fr), dtype=bool)
    k = 1
    while k * f < 0.45 * SR and k < 200:
        fk = k * f * np.sqrt(1.0 + B * k * k)
        on_partial |= (fr > fk * 2 ** (-30 / 1200) - 5.0) & (fr < fk * 2 ** (30 / 1200) + 5.0)
        k += 1
    tot = P[fr > 40].sum() + 1e-30
    return {"hz": f, "B": B, "partials": pk, "fund_rel_db": pk[0][2] - max(p[2] for p in pk),
            "off_partial_db": float(10 * np.log10(P[(fr > 40) & ~on_partial].sum() / tot + 1e-30))}


def attack_lufs(x: np.ndarray, win: float = ATT_WIN) -> float:
    """K-weighted loudness of the first `win` seconds after the pluck (the take starts LEAD samples before it)."""
    seg = _kweight(np.asarray(x[: LEAD + int(win * SR)], dtype=np.float64))
    return float(-0.691 + 10 * np.log10(np.sum(seg ** 2) / (int(win * SR)) + 1e-20))


def decay_times(x: np.ndarray) -> tuple:
    e = envelope_db(x.mean(axis=1), 0.02, 0.005)
    ip = int(np.argmax(e))
    out = []
    for d in (20.0, 40.0):
        below = np.nonzero(e[ip:] < e[ip] - d)[0]
        out.append(round(float(below[0]) * 0.005, 3) if len(below) else None)
    return tuple(out)


def measure_take(t: Take) -> dict:
    if t.perc:
        x = prepared(t.key)
        return {"perc": True, "seconds": round(len(x) / SR, 3), "peak_db": round(peak_db(x), 2),
                "lufs_mmax": round(lufs_momentary_max(x), 2), "centroid_hz": round(spectral_centroid(x), 0)}
    x0 = prepared(t.key)
    m0 = x0.mean(axis=1)
    dur = len(m0) / SR
    s = series_f0(m0, midi_to_hz(t.nominal), LEAD / SR + 0.03, min(dur, LEAD / SR + 0.45))
    hz, B = round(s["hz"], 3), round(s["B"], 6)
    raw_curve = flatten_curve(prepared(t.key, hz, B, flat=False).mean(axis=1), hz, B)
    k0, k1 = LEAD + int(0.012 * SR), LEAD + int(0.09 * SR)
    x = prepared(t.key, hz, B)
    m = x.mean(axis=1)
    left = flatten_curve(m, hz, B)
    # the pitch a listener (and the contract's test) gets: fundamental, or partials 2..4 when it is weak
    f_test = measure_f0(x, s["hz"], t0=0.12, t1=dur, search_cents=40)
    f_short = measure_f0(x, s["hz"], t0=0.03, t1=min(0.6, dur), search_cents=40)
    early = series_f0(m, s["hz"], LEAD / SR + 0.01, LEAD / SR + 0.09, span=30)["hz"]
    late_t0 = LEAD / SR + min(0.3, 0.45 * dur)
    late = series_f0(m, s["hz"], late_t0, min(dur, late_t0 + 0.4), span=30)["hz"]
    ring = series_f0(m, s["hz"], LEAD / SR + 0.05, LEAD / SR + min(0.5, 0.9 * dur), span=30)
    t20, t40 = decay_times(x)
    raw = np.asarray(load_sample(t.path), dtype=np.float64)
    seg = raw[find_onset(raw.mean(axis=1)):][: int(0.3 * SR)]
    el, er = float(np.sum(seg[:, 0] ** 2)), float(np.sum(seg[:, 1] ** 2))
    e = envelope_db(m)
    return {"nominal": t.nominal, "hz": round(s["hz"], 3), "root": round(hz_to_midi(s["hz"]), 4),
            "cents_vs_name": round(100 * (hz_to_midi(s["hz"]) - t.nominal), 1), "B": round(s["B"], 6),
            "fund_rel_db": round(s["fund_rel_db"], 1),
            "root_test": round(hz_to_midi(f_test["hz"]), 4), "root_short": round(hz_to_midi(f_short["hz"]), 4),
            "f0_method": f_test["method"],
            "glide_cents": round(1200 * np.log2(early / late), 1),
            # the first 12..90 ms against the ringing part, as recorded and as played (after the flattening)
            "attack_cents_recorded": round(float(np.mean(raw_curve[k0:k1])), 1),
            "attack_extreme_recorded": round(float(raw_curve[k0:k1][np.argmax(np.abs(raw_curve[k0:k1]))]), 1),
            "attack_cents": round(float(np.mean(left[k0:k1])), 1),
            "attack_extreme": round(float(left[k0:k1][np.argmax(np.abs(left[k0:k1]))]), 1),
            "off_partial_db": round(ring["off_partial_db"], 1),
            "seconds": round(dur, 3), "t20_s": t20, "t40_s": t40,
            "end_db_re_peak": round(float(e[-1] - e.max()), 1),
            "peak_db": round(peak_db(x), 2), "lufs_mmax": round(lufs_momentary_max(x), 2),
            "lufs_attack": round(attack_lufs(x), 2),
            "centroid_hz": round(spectral_centroid(x[: LEAD + int(0.25 * SR)]), 0),
            "lr_db": round(10 * np.log10((el + 1e-30) / (er + 1e-30)), 2),
            "lr_corr": round(float(np.dot(seg[:, 0], seg[:, 1]) / np.sqrt(el * er + 1e-30)), 3)}


def measure_all() -> dict:
    out = {}
    for t in all_takes():
        d = measure_take(t)
        if t.key in EXCLUDE:
            d["excluded"] = EXCLUDE[t.key]
        out[t.key] = d
    return out
