"""Measures every saxophone recording the instruments use and writes calibration.json.

    python music/instruments/saxophones/saxophones_calib.py [instrument ...] [--out FILE] [--growl]

No argument: all five (tenor saxello alto baritone soprano; needs the four libraries). With names: those are
measured and merged into calibration.json, the others stay as they are (the tenor's and the saxello's entries have
not been touched since their first commit). `mtg_alto`, `mtg_tenor`, `mtg_baritone` measure the MTG library's other three saxophones
as a reference (give `--out`: they are not instruments). `--growl` prints where the baritone's growl takes sound.

Sources (SOURCES, catalogue()):
    tenor, saxello   VCSL (described below)
    alto             Karoryfer Weresax: 256 WAV, 44.1 kHz mono; the condenser microphone's 128 are used: 32 keys
                     Db3-Ab5, sustains at p and f (layers 1 and 2), two takes each (`rr`). No short notes: the
                     tongued attack of every sustain is catalogued a second time as a staccato (`#attack` after
                     the name; its body ends ATTACK_BODY after the onset)
    baritone         Karoryfer Bear Sax: 755 files, 44.1 kHz mono; 32 keys Db2-Ab4: looped sustains at p and f
                     (64), short notes in four dynamics with three or four takes each (448), a subtone for
                     Eb2-E3 (28, two takes), a growl (28, measured and left out). Its other 187 files (key
                     noises, single cycles, breath loops) are not read
    soprano          MTG Solo Saxophones: 66 FLAC of the soprano, 48 kHz mono, 33 keys Ab3-E6, "p" and "f"
                     (0.6 dB and no colour apart: two takes of one dynamic); keys from the archive's own tables;
                     staccato derived like the alto's
A name in calibration.json is the file's path in its library; outside VCSL it is prefixed "<library>:".

VCSL `Aerophones/Reed Aerophones`: "Tenor Saxophone" (105 files) and "Saxello" (39), one player (Brett), a spaced
stereo pair ("Main"), 48 kHz 24 bit. File names carry a note name one octave BELOW the sounding pitch (measured on
every file, with a check that nothing sounds at half the measured frequency); the key stored here is the sounding
MIDI note. Styles: Non-Vibrato sustains (dynamics vl2 and vl3, one take each), Staccato (vl1 and vl2, one take
each), Vibrato sustains (one dynamic; used only as the measured model of the engine's vibrato, never played).

Per take: sounding pitch (energy-weighted YIN track; `cents_f1`: of the fundamental alone), the pitch curve of its
first 0.4 s (attack scoop; `pslow`: a sustain's slow drift after that), onset and
steady window, loudness, the level of every harmonic and how far it stands above the noise next to it, the channel
balance and the correlation of the channels. The pair is so widely spaced that the two channels of a note are
anything from in phase to in antiphase (correlation -0.89 .. +0.97) and up to 10 dB apart in level, so nothing here
ever sums them: levels are the POWER of both channels (`harm_db`), and `ch` names the channel with the stronger
harmonics, the one the instrument plays (`harm_ch`, `hsnr_ch`, `k_ch`: that channel alone).
Sustains also: `flip_db`, how far the strongest harmonic's share of the tone moves over the note (a cracking note).
Vibrato takes: rate, depth, bloom, level and brightness modulation and their phase against the pitch.
Per instrument (`tilt`): how the spectrum changes between the two recorded dynamics of the sustains, as a robust fit
over every harmonic of every key: a rise of `amp_db` over `width_oct` octaves above `pivot_hz`, flat above that.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
from scipy import signal

_HERE = Path(__file__).resolve().parent
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))

from core import SR  # noqa: E402
from core.analysis import _kweight, loudness_curve  # noqa: E402
from core.paths import library  # noqa: E402
from core.samples import load_sample  # noqa: E402

CAL = _HERE / "calibration.json"
SUB = ("Aerophones", "Reed Aerophones")
FOLDERS = {"tenor": "Tenor Saxophone", "saxello": "Saxello"}
STYLES = {"Non-Vibrato": "nv", "Staccato": "stac", "Vibrato": "vib"}
_NOTE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
NAME_OCTAVE = 12          # the files sound this many semitones above the note in their name (measured, see main)
MAXH = 64                 # harmonics measured per take


def hz(p: float) -> float:
    return 440.0 * 2.0 ** ((p - 69.0) / 12.0)


def name_midi(tok: str) -> int:
    m = re.fullmatch(r"([A-G])(#?)(-?\d)", tok)
    return _NOTE[m.group(1)] + (1 if m.group(2) else 0) + 12 * (int(m.group(3)) + 1)


def parse(path: Path) -> dict:
    parts = path.stem.split("_")
    note = next(p for p in parts if re.fullmatch(r"[A-G]#?-?\d", p))
    return {"style": STYLES[path.parent.name], "key": name_midi(note) + NAME_OCTAVE,
            "layer": next((int(p[2:]) for p in parts if re.fullmatch(r"vl\d", p)), 0),
            "rr": next((int(p[2:]) for p in parts if re.fullmatch(r"rr\d", p)), 0),
            "var": next((int(p[3:]) for p in parts if re.fullmatch(r"var\d", p)), 0)}


def files(inst: str) -> list[Path]:
    return sorted((library("vcsl").joinpath(*SUB) / FOLDERS[inst]).rglob("*.wav"))


def rel(path: Path) -> str:
    return path.relative_to(library("vcsl").joinpath(*SUB)).as_posix()


# ------------------------------------------------------------------------------------------ the other libraries
# A take's name in calibration.json: for the two VCSL instruments its path under `Aerophones/Reed Aerophones`
# (as committed with the tenor); for every other library "<library>:<path under the library's folder>", and
# "...#attack" for a staccato that is DERIVED from a sustain (its tongued attack, cut short by the engine).
SOURCES = {"tenor": "vcsl", "saxello": "vcsl", "alto": "weresax", "baritone": "bear_sax", "soprano": "mtg_solo_sax",
           "mtg_alto": "mtg_solo_sax", "mtg_tenor": "mtg_solo_sax", "mtg_baritone": "mtg_solo_sax"}
SUSTAINED = ("nv", "sub", "growl")        # held styles: drift, stability and the long pitch curve are measured
ATTACK_BODY = 0.16                        # s: the stretch of a sustain that is measured as its derived staccato
_FLAT = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_MTG = {"soprano": "sop", "mtg_alto": "alt", "mtg_tenor": "ten", "mtg_baritone": "bar"}


def note_midi(tok: str) -> int:
    """'ab2', 'db3', 'g4' (Karoryfer's names: lower case, flats) -> MIDI by the name (octave as written)."""
    m = re.fullmatch(r"([a-g])(b?)(\d)", tok)
    return _FLAT[m.group(1)] - (1 if m.group(2) else 0) + 12 * (int(m.group(3)) + 1)


def resolve(name: str) -> Path:
    """The file of a take's name (see above)."""
    name = name[:-len("#attack")] if name.endswith("#attack") else name       # (VCSL's own names hold a '#': G#1)
    if ":" in name:
        lib, sub = name.split(":", 1)
        p = library(lib) / sub
        return p if p.exists() else next(library(lib).glob("*/" + sub), p)     # an archive's own top folder
    return library("vcsl").joinpath(*SUB) / name


def _mtg_root() -> Path:
    return next(library("mtg_solo_sax").glob("*/MTG Solo Saxophones"))


def catalogue(inst: str, growl: bool = False) -> list[tuple[str, Path, dict]]:
    """Every recording of an instrument: (name, file, {style, key, layer, rr, var[, derived]}). `key` is the
    SOUNDING MIDI note the file is expected at; measure() checks it without assuming the octave. growl: the
    baritone's growl takes too (they are measured by growl_report() and not played: README)."""
    out = []
    lib = SOURCES[inst]
    if lib == "vcsl":
        return [(rel(p), p, parse(p)) for p in files(inst)]
    root = library(lib)

    if lib == "mtg_solo_sax":
        root = _mtg_root().parent            # the archive unpacks into a folder named after its commit: left out

    def add(p, **info):
        name = f"{lib}:{p.relative_to(root).as_posix()}"
        info = {"style": "nv", "layer": 0, "rr": 1, "var": 0, **info}
        out.append((name, p, info))
        return name, info
    if lib == "weresax":
        # an alto, 32 chromatic notes, p and f, two takes each, two microphones: the condenser is the clean one
        # (the dynamic microphone is "overdriven", says the library, and is not used)
        for p in sorted((root / "Weresax" / "Samples" / "alto").glob("*_cnd.wav")):
            note, dyn, rr, _ = p.stem.split("_")
            name, info = add(p, key=note_midi(note) + 12, layer={"p": 1, "f": 2}[dyn], rr=int(rr[2:]))
            out.append((name + "#attack", p, {**info, "style": "stac", "derived": True}))
    elif lib == "bear_sax":
        # a 1926 Conn baritone: 32 chromatic notes. Sustains: one looped take at p and one at f. Short notes
        # (`vl1`-`vl4`): four dynamics, three or four takes each. Subtone and growl: 14 low notes, two takes each.
        d = root / "Bear_Sax" / "Samples"
        for p in sorted(d.glob("*.wav")):
            s = p.stem
            if m := re.fullmatch(r"([a-g]b?\d)_looped_([pf])", s):
                add(p, key=note_midi(m.group(1)) + 12, layer={"p": 1, "f": 2}[m.group(2)])
            elif m := re.fullmatch(r"([a-g]b?\d)_vl(\d)_rr(\d)", s):
                add(p, style="stac", key=note_midi(m.group(1)) + 12, layer=int(m.group(2)), rr=int(m.group(3)))
            elif m := re.fullmatch(r"subtone_([a-g]b?\d)_rr(\d)", s):
                add(p, style="sub", key=note_midi(m.group(1)) + 12, layer=1, rr=int(m.group(2)))
            elif (m := re.fullmatch(r"growl(\d+)_rr(\d)", s)) and growl:
                add(p, style="growl", key=36 + int(m.group(1)), layer=1, rr=int(m.group(2)))    # the SFZ's key
    elif lib == "mtg_solo_sax":
        # single notes of four saxophones (Music Technology Group, freesound.org), trimmed and looped by kinwie:
        # 33 chromatic notes, p and f (baritone: p, m, f), one take each, mono
        mroot = _mtg_root()
        pre = _MTG[inst]
        for li, dyn in enumerate(d for d in "pmf" if (mroot / "Data" / f"{pre}_{d}_rr1.txt").exists()):
            for line in (mroot / "Data" / f"{pre}_{dyn}_rr1.txt").read_text(encoding="utf-8").splitlines():
                m = re.search(r"key=(\d+)\s+sample=(\w+)\.\$EXT", line)
                if not m:
                    continue
                p = mroot / "Samples" / f"{m.group(2)}.flac"
                name, info = add(p, key=int(m.group(1)) + (1 if "pitch_keycenter" in line else 0), layer=li + 1)
                if inst == "soprano":
                    out.append((name + "#attack", p, {**info, "style": "stac", "derived": True}))
    return out


# ------------------------------------------------------------------------------------------ measures
def power_env_db(x: np.ndarray, hop: float = 0.01, win: float = 0.02) -> np.ndarray:
    """Level per `hop` (dB): power of both channels in windows of `win` s (never the sum of the channels)."""
    p = (np.asarray(x, dtype=np.float64) ** 2).sum(axis=1)
    c = np.concatenate([[0.0], np.cumsum(p)])
    h, w = int(hop * SR), int(win * SR)
    idx = np.arange(0, max(1, len(p) - w), h)
    return 10 * np.log10((c[idx + w] - c[idx]) / w + 1e-20)


def yin_track(x: np.ndarray, f_exp: float, t0: float, t1: float, hop: float = 0.005, search: float = 150.0,
              min_w: float = 0.012):
    """Pitch track of a stereo signal, YIN on EACH channel with the difference functions added (the channels are
    not summed: they can cancel). Returns (times, cents vs f_exp, aperiodicity, frame power)."""
    x = np.asarray(x, dtype=np.float64)
    tau_lo = max(2, int(np.floor(SR / (f_exp * 2 ** (search / 1200)))))
    tau_hi = int(np.ceil(SR / (f_exp * 2 ** (-search / 1200)))) + 1
    W = max(2 * tau_hi, int(min_w * SR))
    starts = np.arange(int(t0 * SR), int(t1 * SR) - W - tau_hi - 1, int(hop * SR))
    ts, cs, aps, pw = [], [], [], []
    taus = np.arange(tau_hi + 1)
    n = 1 << int(np.ceil(np.log2(2 * W + tau_hi + 1)))
    for s0 in starts:
        d = np.zeros(tau_hi + 1)
        en = 0.0
        for ch in range(x.shape[1]):
            fr = x[s0: s0 + W + tau_hi + 1, ch]
            a = fr[:W]
            en += float(np.mean(a ** 2))
            corr = np.fft.irfft(np.fft.rfft(fr, n) * np.conj(np.fft.rfft(a, n)), n)[: tau_hi + 1]
            e = np.concatenate([[0.0], np.cumsum(fr ** 2)])
            d += (e[W] - e[0]) + (e[taus + W] - e[taus]) - 2 * corr
        d[0] = 0.0
        cm = np.concatenate([[1.0], d[1:] * np.arange(1, tau_hi + 1) / np.maximum(np.cumsum(d[1:]), 1e-20)])
        i = tau_lo + int(np.argmin(cm[tau_lo:tau_hi]))
        y0, y1, y2 = cm[i - 1], cm[i], cm[min(i + 1, tau_hi)]
        den = y0 - 2 * y1 + y2
        p = 0.5 * (y0 - y2) / den if den != 0 else 0.0
        ts.append((s0 + W / 2) / SR)
        cs.append(1200 * np.log2(SR / (i + p) / f_exp))
        aps.append(float(cm[i]))
        pw.append(en)
    return np.array(ts), np.array(cs), np.array(aps), np.array(pw)


def pitch_mean(x: np.ndarray, pitch: float, t0: float, t1: float, min_w: float = 0.012) -> float:
    """Energy-weighted mean pitch (cents vs equal temperament) of the periodic frames in [t0, t1]."""
    t, c, ap, pw = yin_track(x, hz(pitch), t0, t1, min_w=min_w)
    if not len(c):
        return float("nan")
    ok = (ap < 0.35) & (pw > pw.max() * 0.01)
    if ok.sum() < 2:
        ok = pw > pw.max() * 0.01
    return float((c[ok] * pw[ok]).sum() / pw[ok].sum())


def broad_f0(x: np.ndarray, lo: float = 60.0, hi: float = 2600.0) -> float:
    """Pitch with no prior, for the octave check: autocorrelation of each channel, added."""
    ac = None
    for ch in range(x.shape[1]):
        seg = x[:, ch] - x[:, ch].mean()
        n = 1 << int(np.ceil(np.log2(2 * len(seg))))
        a = np.fft.irfft(np.abs(np.fft.rfft(seg * np.hanning(len(seg)), n)) ** 2)
        ac = a if ac is None else ac + a
    a, b = int(SR / hi), int(SR / lo)
    seg = ac[a:b] / (ac[0] + 1e-20)
    pk, _ = signal.find_peaks(seg)
    pk = pk[seg[pk] > 0.9 * seg.max()] if len(pk) else pk
    i = a + (int(pk[0]) if len(pk) else int(np.argmax(seg)))
    y0, y1, y2 = ac[i - 1], ac[i], ac[i + 1]
    return SR / (i + 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2))


def comb_cents(x: np.ndarray, f_exp: float, span: float = 80.0, nh: int = 12) -> float:
    """Pitch (cents from f_exp) of a ROUGH tone, where a period detector fails (a growl: the player hums into
    the horn, and the tone carries the hum's sidebands): the fundamental within +-span cents whose first nh
    harmonics hold the most power in a long spectrum (amplitude-weighted, so no single partial decides)."""
    m = np.asarray(x, dtype=np.float64)
    m = m[:, 0] if m.ndim == 2 else m
    nfft = 1 << int(np.ceil(np.log2(len(m) * 4)))
    sp = np.abs(np.fft.rfft(m * np.hanning(len(m)), nfft))
    df = SR / nfft
    best, bc = -1.0, 0.0
    for c in np.arange(-span, span + 0.25, 0.5):
        f = f_exp * 2 ** (c / 1200) * np.arange(1, nh + 1)
        f = f[f < 0.45 * SR]
        v = float(np.interp(f / df, np.arange(len(sp)), sp).sum())
        if v > best:
            best, bc = v, float(c)
    return bc


def harmonics(x: np.ndarray, f0: float, maxh: int = MAXH) -> tuple[np.ndarray, np.ndarray]:
    """(level dB, dB above the noise next to it) of harmonics 1..maxh of a steady segment, per channel: arrays of
    shape (harmonics, channels). The power within +-0.2 f0 of each harmonic (a Hann-windowed spectrum; wide enough
    for a few cents of wander at any harmonic) less the noise there, the noise from the median power density between
    0.3 and 0.7 f0 away on both sides. A mono input (n,) gives one column."""
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    n = len(x)
    w = np.hanning(n)
    nfft = 1 << int(np.ceil(np.log2(n * 2)))
    sp = np.abs(np.fft.rfft(x * w[:, None], nfft, axis=0)) ** 2 / (w ** 2).sum() / nfft * 2
    df = SR / nfft
    lv, snr = [], []
    for k in range(1, maxh + 1):
        f = k * f0
        if f + 0.7 * f0 > 0.47 * SR:
            break
        i0, i1 = int((f - 0.2 * f0) / df), int((f + 0.2 * f0) / df) + 1
        pk = sp[i0:i1].sum(axis=0)
        nz = np.concatenate([sp[int((f - 0.7 * f0) / df): int((f - 0.3 * f0) / df)],
                             sp[int((f + 0.3 * f0) / df): int((f + 0.7 * f0) / df)]])
        nd = np.median(nz, axis=0) * (i1 - i0)
        lv.append(10 * np.log10(np.maximum(pk - nd, 1e-20)))
        snr.append(10 * np.log10(np.maximum(pk - nd, 1e-20) / (nd + 1e-22)))
    return np.array(lv), np.array(snr)


def both(lv: np.ndarray) -> np.ndarray:
    """Per-channel levels (harmonics, channels) -> the level of the power of all channels."""
    return 10 * np.log10((10 ** (np.asarray(lv) / 10)).sum(axis=1))


def kweight_harm_db(lv: np.ndarray, f0: float) -> float:
    """K-weighted level (dB) of a set of harmonic levels: what a loudness meter makes of them."""
    f = f0 * np.arange(1, len(lv) + 1)
    return float(10 * np.log10((10 ** (lv / 10) * kw_gain(f)).sum() + 1e-30))


def kw_gain(f: np.ndarray) -> np.ndarray:
    """Power gain of the K-weighting (core.analysis._kweight) at frequencies f."""
    from core.dsp import biquad
    sos = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, SR), biquad("highpass", 38.0, 0.5, 0.0, SR)])
    _, h = signal.sosfreqz(sos, worN=np.asarray(f, dtype=float), fs=SR)
    return np.abs(h) ** 2


def flip(x: np.ndarray, f0: float, t0: float, t1: float) -> float:
    """How far the strongest harmonic's share of a held tone's power moves over the note (dB, 3rd to 97th
    percentile of 100 ms windows): a steady tone stays within 1-4 dB; a note that cracks between two partials
    (an unsettled altissimo fingering) swings by 10 dB and more."""
    N, hop, nfft = 4800, 1200, 8192
    idx = np.arange(int(t0 * SR), int(t1 * SR) - N, hop)
    if len(idx) < 8:
        return 0.0
    w = np.hanning(N)
    fr = np.lib.stride_tricks.sliding_window_view(np.asarray(x, dtype=np.float64), N)[idx] * w
    sp = np.abs(np.fft.rfft(fr, nfft, axis=1)) ** 2
    cs = np.concatenate([np.zeros((len(idx), 1)), np.cumsum(sp, axis=1)], axis=1)
    df = SR / nfft
    k = np.arange(1, int(min(MAXH, 0.47 * SR / f0 - 0.7)) + 1)
    i0 = np.clip(((k - 0.3) * f0 / df).astype(int), 0, sp.shape[1])
    i1 = np.clip(((k + 0.3) * f0 / df).astype(int) + 1, 0, sp.shape[1])
    P = cs[:, i1] - cs[:, i0]
    top = int(np.argmax(P.mean(axis=0)))
    share = 10 * np.log10(P[:, top] / P.sum(axis=1) + 1e-12)
    return round(float(np.percentile(share, 97) - np.percentile(share, 3)), 1)


def channel_stats(x: np.ndarray) -> dict:
    """Balance (L - R, dB), correlation as recorded, and the delay of R against L that correlates best (+-2.5 ms)."""
    L, R = np.asarray(x[:, 0], dtype=np.float64), np.asarray(x[:, 1], dtype=np.float64)
    out = {"lr_db": round(float(10 * np.log10((L ** 2).mean() / ((R ** 2).mean() + 1e-20))), 2),
           "corr": round(float(np.dot(L, R) / (np.linalg.norm(L) * np.linalg.norm(R) + 1e-20)), 3)}
    n = 1 << int(np.ceil(np.log2(2 * len(L))))
    xc = np.fft.irfft(np.fft.rfft(L, n) * np.conj(np.fft.rfft(R, n)), n)
    m = int(0.0025 * SR)
    lags = np.concatenate([np.arange(0, m + 1), np.arange(-m, 0)])
    v = np.concatenate([xc[: m + 1], xc[-m:]]) / (np.linalg.norm(L) * np.linalg.norm(R) + 1e-20)
    i = int(np.argmax(v))
    out["lag"] = int(lags[i])            # R must be read `lag` samples EARLIER... (L[t] ~ R[t - lag])
    out["corr_lag"] = round(float(v[i]), 3)
    return out


def measure(path: Path, info: dict | None = None) -> dict:
    """Everything the instruments need to know about one recording (see the module text). info: from catalogue();
    for a VCSL file it is read from the path. A `derived` staccato is the first ATTACK_BODY seconds of a sustain."""
    info = dict(info or parse(path))
    x = load_sample(path).astype(np.float64)
    n = len(x)
    key = info["key"]
    e = power_env_db(x)                                   # 10 ms hop, 20 ms windows
    pk = float(e.max())
    top = e[e > pk - 12]
    steady = float(np.percentile(top, 60)) if len(top) > 3 else pk
    t20 = float(np.nonzero(e > steady - 20)[0][0] * 0.01)
    t3 = float(np.nonzero(e > steady - 3)[0][0] * 0.01)
    in6 = np.nonzero(e > steady - 6)[0]
    sus_end = float(in6[-1] * 0.01) + 0.02
    # the longest run within 6 dB of steady starting at t3 (a staccato's body; a sustain's whole tone)
    i = int(t3 / 0.01)
    while i < len(e) and e[i] > steady - 6:
        i += 1
    body_end = float(i * 0.01) + 0.01
    if info.get("derived"):
        body_end = min(body_end, t20 + ATTACK_BODY)
    out = {**info, "len_s": round(n / SR, 3), "peak_db": round(float(20 * np.log10(np.abs(x).max() + 1e-12)), 2),
           "t20_s": round(t20, 3), "t3_s": round(t3, 3), "sus_end_s": round(sus_end, 3),
           "body_end_s": round(body_end, 3), "steady_db": round(steady, 2),
           "noise_end_db": round(float(np.median(e[-15:])), 1)}
    sus = info["style"] != "stac"
    # the stretch that is measured: the first second of a sustain's steady tone (most notes are shorter than that,
    # and a take's colour moves on over its 5-10 s), the body of a staccato
    a = t3 + (0.1 if sus else 0.0)
    b = min(sus_end - 0.15, a + 1.0) if sus else body_end
    if b - a < 0.06:
        a, b = t20, max(body_end, t20 + 0.08)
    seg = x[int(a * SR):int(b * SR)]
    # octave: the pitch with no prior, and what sounds at half the named frequency
    f_free = broad_f0(seg)
    out["free_midi"] = round(float(69 + 12 * np.log2(f_free / 440.0)), 2)
    # pitch: the whole tone for a sustain, the body for a staccato. First of both channels (to find the harmonics
    # and the channel to play), then of the played channel alone, which is what the instrument is tuned by
    t1 = min(n / SR, (sus_end if sus else body_end) + 0.03)

    def track(sig):
        t, c, ap, pw = yin_track(sig, hz(key), max(0.0, t20 - 0.01), t1)
        ok = (ap < 0.35) & (pw > pw.max() * 0.01)
        sel = ok & (t >= a) & (t <= b)
        if sel.sum() < 3:
            sel = ok
        if sel.sum() < 3:        # a growl is rough enough to fail the periodicity test: every loud frame then
            ok = np.isfinite(c) & (pw > pw.max() * 0.01)
            sel = ok & (t >= a) & (t <= b) if (ok & (t >= a) & (t <= b)).sum() >= 3 else ok
        return t, c, ok, sel, float((c[sel] * pw[sel]).sum() / pw[sel].sum())
    f0 = hz(key) * 2 ** (track(x)[4] / 1200)
    lvc, snrc = harmonics(seg, f0)
    lv = both(lvc)
    ch = int(np.argmax([kweight_harm_db(lvc[:, c], f0) for c in range(lvc.shape[1])]))
    t, c, ok, sel, cents = track(x[:, [ch]])
    rough = info["style"] == "growl"
    if rough:        # the period detector does not hold on a growl: the comb's pitch, and no pitch curve
        cents = comb_cents(seg[:, ch], hz(key))
        f0 = hz(key) * 2 ** (cents / 1200)
        lvc, snrc = harmonics(seg, f0)
        lv = both(lvc)
        ok = ok & False
    out["cents"] = round(cents, 2)
    out["cents_std"] = round(float(np.std(c[sel])), 2)
    out["periodic"] = round(float(ok[(t >= a) & (t <= b)].mean()) if ((t >= a) & (t <= b)).any() else 0.0, 3)
    # the fundamental alone (zero-phase band-pass 0.6-1.5 f0): where the room has smeared a gliding note, the
    # partials no longer move together, and a note darkened to its fundamental is heard at THIS pitch
    sos = signal.butter(4, [0.6 * f0, 1.5 * f0], "band", fs=SR, output="sos")
    out["cents_f1"] = round(cents if rough else track(signal.sosfiltfilt(sos, x[:, [ch]], axis=0))[4], 2)
    # pitch curve of the first 0.4 s after the onset (cents vs the take's own mean), 10 ms steps: the tongue's scoop
    grid = np.arange(0.0, 0.4001, 0.01)
    tk = t[ok] - t20
    if ok.sum() >= 3:
        pc = np.interp(grid, tk, c[ok] - cents, left=float(c[ok][0] - cents), right=np.nan)
        pc = pc[np.isfinite(pc) & (grid <= (tk.max() if len(tk) else 0.0) + 1e-9)]
        out["pcurve"] = [round(float(v), 1) for v in pc]
    if sus and info["style"] in SUSTAINED and ok.sum() >= 40:
        # a sustain's slow drift after that (median over 0.3 s, every 50 ms, to the end of the steady tone): the
        # tenor's takes hold their pitch within a cent, the saxello's wander by up to 4
        g2 = np.arange(0.4, sus_end - t20 + 1e-9, 0.05)
        med = [float(np.median(c[ok][np.abs(tk - u) <= 0.15])) if (np.abs(tk - u) <= 0.15).any() else np.nan for u in g2]
        med = np.asarray(med) - cents
        if np.isfinite(med).sum() >= 4:
            med = np.interp(g2, g2[np.isfinite(med)], med[np.isfinite(med)])
            out["pslow"] = [round(float(v), 1) for v in med]
    out["harm_db"] = [round(float(v), 1) for v in lv]
    out["ch"] = ch
    out["harm_ch"] = [round(float(v), 1) for v in lvc[:, ch]]
    out["hsnr_ch"] = [round(float(v), 1) for v in snrc[:, ch]]
    out["k_ch"] = round(kweight_harm_db(lvc[:, ch], f0), 2)
    # the sub-octave: energy at 0.5 f0 and 1.5 f0 against the fundamental (an octave error would show here)
    lv2 = both(harmonics(seg, f0 / 2, 4)[0])
    out["sub_db"] = round(float(max(lv2[0], lv2[2]) - max(lv[:3])), 1)
    out["hcen"] = round(float((np.arange(1, len(lv) + 1) * 10 ** (lv / 10)).sum() / (10 ** (lv / 10)).sum()), 3)
    # loudness (BS.1770 momentary, both channels)
    tl, lk = loudness_curve(x, 0.4, 0.05)
    out["lufs_mmax"] = round(float(lk.max()), 2)
    if sus:
        s2 = (tl >= t3 + 0.25) & (tl <= min(sus_end - 0.25, t3 + 1.75))
        if s2.sum() >= 2:
            out["lufs_early"] = round(float(np.median(lk[s2])), 2)
        s3 = (tl >= t3 + 0.25) & (tl <= sus_end - 0.25)
        if s3.sum() >= 2:
            out["lufs_range"] = round(float(lk[s3].max() - lk[s3].min()), 2)
    # K-weighted level of the measured segment: of everything, and of the harmonics alone (the rest is breath)
    kseg = _kweight(seg)
    out["k_seg_db"] = round(float(10 * np.log10((kseg ** 2).sum(axis=1).mean() + 1e-20)), 2)
    out["k_harm_db"] = round(kweight_harm_db(lv, f0), 2)
    out["k_seg_ch"] = round(float(10 * np.log10((kseg[:, ch] ** 2).mean() + 1e-20)), 2)
    out.update(channel_stats(seg))
    if info["style"] in SUSTAINED:
        out["flip_db"] = flip(x[:, ch], f0, t3 + 0.12, sus_end - 0.3)
    if info["style"] == "vib":
        out.update(vibrato_of(x, key, cents, t3, sus_end, t, c, ok))
    return out


def vibrato_of(x, key, cents, t3, sus_end, t, c, ok) -> dict:
    """The recorded vibrato: rate (Hz), depth (cents, sine amplitude), how it grows after the onset, its level
    modulation (dB) and brightness modulation (dB of the upper harmonics against the fundamental), and where the
    level's maximum falls in the pitch cycle (degrees: 0 = at the top of the pitch, 180 = at the bottom)."""
    out = {}
    g = np.arange(t3 + 0.05, sus_end - 0.1, 0.005)
    if len(g) < 200 or ok.sum() < 50:
        return out
    cg = np.interp(g, t[ok], c[ok]) - cents
    sos = signal.butter(2, [3.0, 9.0], "band", fs=200.0, output="sos")
    v = signal.sosfiltfilt(sos, cg)
    an = signal.hilbert(v)
    dep = np.abs(an)
    ph = np.unwrap(np.angle(an))
    rate = np.gradient(ph, 0.005) / (2 * np.pi)
    core = slice(len(g) // 4, len(g) - 20)
    out["vib_hz"] = round(float(np.median(rate[core])), 2)
    out["vib_cents"] = round(float(np.median(dep[core])), 2)
    out["vib_cents_max"] = round(float(np.percentile(dep[20:-20], 90)), 2)
    # bloom: time after the onset at which the depth first reaches half and 90 % of its later median
    full = float(np.median(dep[core]))
    for name, frac in (("vib_half_s", 0.5), ("vib_full_s", 0.9)):
        k = np.nonzero(dep[10:] >= frac * full)[0]
        out[name] = round(float(g[10 + k[0]] - t3), 2) if len(k) else None
    # the mean pitch under vibrato against the straight pitch centre: slow curve (below 2 Hz)
    slow = signal.sosfiltfilt(signal.butter(2, 2.0, "low", fs=200.0, output="sos"), cg)
    out["vib_centre_cents"] = round(float(np.median(slow[core])), 2)
    # level and brightness per 5 ms (30 ms windows), band-passed like the pitch
    xx = np.asarray(x, dtype=np.float64)
    f0 = hz(key) * 2 ** (cents / 1200)
    lo = signal.sosfiltfilt(signal.butter(4, 1.5 * f0, "low", fs=SR, output="sos"), xx, axis=0)
    hi = xx - lo

    def env(sig):
        p = (sig ** 2).sum(axis=1)
        cc = np.concatenate([[0.0], np.cumsum(p)])
        w = int(0.03 * SR)
        i0 = np.clip((g * SR).astype(int) - w // 2, 0, len(p) - w - 1)
        return 10 * np.log10((cc[i0 + w] - cc[i0]) / w + 1e-20)
    lev, br = env(xx), env(hi) - env(lo)
    for name, s in (("vib_am_db", lev), ("vib_bright_db", br)):
        b = signal.sosfiltfilt(sos, s - s.mean())
        ab = signal.hilbert(b)
        out[name] = round(float(np.median(np.abs(ab)[core])), 2)
        dphi = np.angle(np.mean(ab[core] * np.conj(an[core])))
        out[name.replace("_db", "_phase_deg")] = round(float(np.degrees(dphi)), 0)
    return out


def fit_tilt(samples: dict, inst: str) -> dict:
    """How the sustain's spectrum changes from the soft to the loud recorded dynamic (vl2 -> vl3), pooled over every
    key: per harmonic the difference of the loudness-normalised levels (both channels' power; harmonics that stand
    8 dB or more above the noise in both takes), then the fit of a rise over `width` octaves above a pivot to a
    plateau:
        delta(f) = c + amp * clip(log2(f / max(pivot, f0)) / width, 0, 1)        (dB per layer step)
    by least absolute deviation, every harmonic weighted by its amplitude (the mean of its two normalised levels):
    the harmonics that carry the tone decide, not the many faint ones at the top (unweighted, the same data put
    the pivot at 800 Hz and left the strong harmonics between 400 and 1700 Hz without their rise)."""
    F, P0, D, W = [], [], [], []
    keys = sorted({r["key"] for r in samples.values() if r["inst"] == inst and r["style"] == "nv"})
    lvl = []
    for k in keys:
        rs = {r["layer"]: r for r in samples.values() if r["inst"] == inst and r["style"] == "nv" and r["key"] == k}
        if len(rs) < 2:
            continue
        a, b = rs[min(rs)], rs[max(rs)]
        ha, hb = np.array(a["harm_db"]), np.array(b["harm_db"])
        n = min(len(ha), len(hb))
        f0 = hz(k)
        na, nb = ha - kweight_harm_db(ha, f0), hb - kweight_harm_db(hb, f0)
        ok = np.minimum(np.array(a["hsnr_ch"])[:n], np.array(b["hsnr_ch"])[:n]) > 8
        for h in np.nonzero(ok)[0]:
            F.append((h + 1) * f0), P0.append(f0), D.append(nb[h] - na[h]), W.append(10 ** (0.5 * (na[h] + nb[h]) / 20))
        lvl.append(b["lufs_early"] - a["lufs_early"])
    F, P0, D, W = np.array(F), np.array(P0), np.array(D), np.array(W)
    if not len(D):          # one recorded dynamic: nothing to fit (the instrument says whose tilt it uses)
        return {"harmonics": 0}

    def wmed(v):
        i = np.argsort(v)
        c = np.cumsum(W[i])
        return float(v[i][np.searchsorted(c, 0.5 * c[-1])])
    best = (1e18, 0.0, 0.0, 0.0, 0.0)
    for piv in np.arange(300.0, 1201.0, 50.0):
        o = np.log2(F / np.maximum(piv, P0))
        for width in np.arange(1.0, 3.51, 0.5):
            x = np.clip(o / width, 0.0, 1.0)
            for amp in np.arange(1.0, 20.01, 0.5):
                c = wmed(D - amp * x)
                e = float((W * np.abs(D - amp * x - c)).sum())
                if e < best[0]:
                    best = (e, piv, width, amp, c)
    _, piv, width, amp, c = best
    x = np.clip(np.log2(F / np.maximum(piv, P0)) / width, 0.0, 1.0)
    return {"pivot_hz": float(piv), "width_oct": float(width), "amp_db": float(amp), "offset_db": round(c, 2),
            "harmonics": int(len(D)), "mad_db": round(float(np.median(np.abs(D - amp * x - c))), 2),
            "layer_level_step_db": round(float(np.median(lvl)), 2)}


def dump(doc: dict, *tables: str) -> str:
    """JSON text of doc with every entry of the named tables (dicts of takes) on a line of its own."""
    c = dict(separators=(",", ":"))
    parts = []
    for k, v in doc.items():
        if k in tables:
            rows = ",\n".join(f"{json.dumps(a)}:{json.dumps(b, **c)}" for a, b in v.items())
            parts.append(f"{json.dumps(k)}:{{\n{rows}\n}}")
        else:
            parts.append(f"{json.dumps(k)}:{json.dumps(v, **c)}")
    return "{\n" + ",\n".join(parts) + "\n}\n"


def growl_report() -> list[dict]:
    """Where the baritone's 28 growl takes really sound (python saxophones_calib.py --growl). The library maps
    growl N to key 36 + N (Db2-D3) with no transposition. Measured, with no assumption about the octave: the
    pitch, the nearest semitone and the distance from it (comb_cents), the same for each third of the take, and
    how long the take holds."""
    rows = []
    for name, path, info in catalogue("baritone", growl=True):
        if info["style"] != "growl":
            continue
        x = load_sample(path).astype(np.float64)
        e = power_env_db(x)
        steady = float(np.percentile(e[e > e.max() - 12], 60))
        on = np.nonzero(e > steady - 6)[0]
        a, b = int((on[0] * 0.01 + 0.1) * SR), int((on[-1] * 0.01 - 0.15) * SR)
        free = 69 + 12 * np.log2(broad_f0(x[a:b]) / 440.0)
        k = int(round(free))
        n3 = (b - a) // 3
        rows.append({"take": path.stem, "sfz_key": info["key"], "sounds_at": round(float(free), 2), "nearest": k,
                     "cents": comb_cents(x[a:b, 0], hz(k), 70.0),
                     "cents_thirds": [comb_cents(x[a + i * n3:a + (i + 1) * n3, 0], hz(k), 90.0) for i in range(3)],
                     "holds_s": round(float(on[-1] * 0.01), 2)})
    return rows


def main(argv=None) -> int:
    """python saxophones_calib.py [instrument ...] [--out FILE]: measure the named instruments (default: the five
    that are played) and put them into calibration.json, leaving every other instrument's entries as they are."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--growl" in argv:
        for r in growl_report():
            print(f'{r["take"]:13s} mapped to {r["sfz_key"]}, sounds at {r["sounds_at"]:5.2f}: {r["cents"]:+5.1f} cents from '
                  f'{r["nearest"]}; thirds of the take {r["cents_thirds"]}; holds {r["holds_s"]} s')
        return 0
    out = CAL
    if "--out" in argv:
        out = Path(argv.pop(argv.index("--out") + 1))
        argv.remove("--out")
    insts = argv or ["tenor", "saxello", "alto", "baritone", "soprano"]
    unknown = [a for a in insts if a not in SOURCES]
    if unknown:
        print(f"unknown instrument {unknown}: one of {sorted(SOURCES)}")
        return 2
    empty = {"library": "vcsl", "folder": "/".join(SUB), "name_octave": NAME_OCTAVE, "tilt": {}, "samples": {}}
    doc = json.loads(CAL.read_text(encoding="utf-8")) if CAL.exists() else empty
    bad = []
    for inst in insts:
        fresh = {}
        for name, p, info in catalogue(inst):
            r = measure(p, info)
            r["inst"] = inst
            fresh[name] = r
            if abs(r["free_midi"] - r["key"]) > 0.6 or r["sub_db"] > -15:
                bad.append((name, r["free_midi"], r["key"], r["sub_db"]))
            print(f'{inst:9s}{r["style"]:6s}{r["key"]:3d} vl{r["layer"]} rr{r["rr"]} cents {r["cents"]:+6.1f} sd {r["cents_std"]:5.1f} '
                  f't20 {r["t20_s"]:.2f} t3 {r["t3_s"]:.2f} body {r["body_end_s"]:5.2f} len {r["len_s"]:5.2f} L {r["lufs_mmax"]:6.1f} '
                  f'hcen {r["hcen"]:5.2f} sub {r["sub_db"]:6.1f} lr {r["lr_db"]:+5.1f} corr {r["corr"]:+.2f} ch {r["ch"]} free {r["free_midi"]:6.2f}'
                  + (f'  vib {r.get("vib_cents")}c {r.get("vib_hz")}Hz' if r["style"] == "vib" else ""), flush=True)
        doc["samples"] = {k: v for k, v in doc["samples"].items() if v["inst"] != inst}
        doc["samples"].update(fresh)
        doc["tilt"][inst] = fit_tilt(doc["samples"], inst)
        print(inst, "tilt:", doc["tilt"][inst])
    out.write_text(dump(doc, "samples"), encoding="utf-8", newline="\n")
    print(f"\n{len(doc['samples'])} recordings in {out.name}; octave or sub-octave doubts: {bad or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
