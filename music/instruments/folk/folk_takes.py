"""The samples of the folk folder: inventory, preprocessing (rumble, onset, pitch glide, tail) and measurements.

Sources (CC0, VCSL; see README): five lamellophones, a dan tranh, a bowed psaltery, a folk harp, a strumstick and
a balafon. EVERY file sounds ONE OCTAVE ABOVE ITS NAME (measured on all 446 files; the mallets folder found the same
for VCSL's xylophone, marimba and vibraphone), so the nominal pitch of a take is its file name + 12.

  set               files                                                         sources ("strings")
  kalimba_tz        MBira3_pluck_Main_<note>_k<n>_50_100_rr2.wav                  27 tines, one dynamic
  kalimba_ke        Mbira6_Normal_MainSpirit_<note>_k<n>_vl3_rr2.wav              15 tines, one dynamic
  mbira_nyamaropa   MBira4_pluck_Main_<note>_<n>_50_100_rr<k>.wav                 24 tines, one dynamic
  mbira_mavembe     Mbira5_Normal_MainSpirit_<note>_k<n>_vl2_rr1.wav              24 tines, one dynamic
  mbira_nyunga      Mbira2_Normal_MainSpirit_<note>_k<n>_vl3_rr<k>.wav            19 tines, one dynamic
  dan_tranh         Normal/<note>_<mf|f|ff>_1.wav                                 16 strings x 3 dynamics
                    (Vibrato/, Tremolo/: measured for the vibrato and tremolo defaults, not played; Gliss/, FX/: unused)
  psaltery          <Pluck|LongBow|Spiccato>/BowedPsaltery_<note>_Main_<art>_rr<k> 11 strings x 3 ways of playing
  folk_harp         EWHarp_Normal_<note>_v<2|3>_RR1.wav                           29 strings x 2 dynamics
  strumstick        Finger/Strumstick_Finger_Str<s>_Main_<note>_vl<1|2|3>_rr<k>    19 frets x 3 dynamics
  balafon           <Hard|Soft|Traditional> Mallet/EthnicXylo_<m>M_<note>_vl<n>_rr<k>_Mid   6 bars x 3 mallets x 3 dynamics

trimmed(take): zero-phase high-pass at HP_RATIO x the nominal fundamental (rumble, the box, lower tines ringing
in sympathy), leading silence cut to 1.5 ms before the onset (bowed: 20 ms), the tail cut where the decay meets the
recording's noise floor. processed(take, glide): the same with the take's own pitch glide removed (a hard pluck
starts sharp and settles: up to +150 cents on the dan tranh's low strings; the Kenyan kalimba starts 15-20 cents
flat), so that the take has ONE pitch that can be tuned; the player puts a bounded glide back (params.twang).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy import signal

from core import SR
from core.analysis import lufs_momentary_max, measure_f0, peak_db, spectral_centroid
from core.paths import library
from core.samples import load_sample
from core.theory import midi_to_hz, name_to_midi

from folk_common import resample_var, rise, safety_limiter

OCTAVE = 12                 # sounding = file name + 12 (measured on every file)
HP_RATIO = 0.6              # high-pass corner / nominal fundamental
CREST_MAX = 14.5            # dB: the largest crest factor a take keeps (see tame_click)
PROC_VERSION = "f2"         # bump when trimmed()/processed() change (recorded in calibration.json)

SETS = {
    "kalimba_tz": ("Idiophones", "Plucked Idiophones", "Kalimba, Tanzania"),
    "kalimba_ke": ("Idiophones", "Plucked Idiophones", "Kalimba, Kenya"),
    "mbira_nyamaropa": ("Idiophones", "Plucked Idiophones", "Mbira dzaVadzimu Nyamaropa, Zimbabwe, Low B"),
    "mbira_mavembe": ("Idiophones", "Plucked Idiophones", "Mbira Mavembe (Gandanga), Zimbabwe, Low G"),
    "mbira_nyunga": ("Idiophones", "Plucked Idiophones", "Nyunga Nyunga, Mozambique, Low F"),
    "dan_tranh": ("Chordophones", "Zithers", "Dan Tranh"),
    "psaltery": ("Chordophones", "Zithers", "Psaltery, Bowed and Plucked"),
    "folk_harp": ("Chordophones", "Composite Chordophones", "Folk Harp"),
    "strumstick": ("Chordophones", "Composite Chordophones", "Strumstick"),
    "balafon": ("Idiophones", "Struck Idiophones", "Balafon"),
}
# dynamic position of each recorded layer on the d = velocity/127 axis
LAYER_POS = {"one": 0.72, "mf": 0.45, "f": 0.68, "ff": 0.90, "v2": 0.50, "v3": 0.86,
             "vl1": 0.32, "vl2": 0.60, "vl3": 0.88}
HARMONIC_SETS = ("dan_tranh", "psaltery", "folk_harp", "strumstick")     # strings: pitch from partials 1-4
TINE_SETS = ("kalimba_tz", "kalimba_ke", "mbira_nyamaropa", "mbira_mavembe", "mbira_nyunga")
GLIDE_SETS = ("dan_tranh", "folk_harp", "strumstick", "kalimba_ke", "kalimba_tz", "mbira_nyunga", "mbira_nyamaropa",
              "mbira_mavembe")

# Takes left out, with the measurement that excluded them (folk_calibrate.py prints the numbers again).
# "steadiness" = pitch over 0.03-0.6 s minus pitch over 0.12-2 s after preprocessing (the two windows the tests use).
_TZ, _KE, _MV, _DT, _FH = ("kalimba_tz/pluck/MBira3_pluck_Main_", "kalimba_ke/pluck/Mbira6_Normal_MainSpirit_",
                           "mbira_mavembe/pluck/Mbira5_Normal_MainSpirit_", "dan_tranh/pluck/", "folk_harp/pluck/EWHarp_Normal_")
EXCLUDE: dict[str, str] = {
    _TZ + "D4_k19_50_100_rr2": "three partials within 3 dB (D5-2, D5-47, D#5+45): no single pitch",
    _TZ + "F4_k21_50_100_rr2": "two partials 42 cents apart (F5+50, F5+8 at -7 dB); steadiness +5.8 cents",
    _TZ + "G4_k22_50_100_rr2": "pitch jumps 34 cents after 0.5 s (a neighbouring tine takes over)",
    _TZ + "A#4_k2_50_100_rr2": "steadiness -4.4 cents, crest 19.7 dB (a tick over the box's ring)",
    _TZ + "G#5_k26_50_100_rr2": "pitch wanders 24 cents in the first 0.6 s; rings 0.12 s",
    _TZ + "C#6_k27_50_100_rr2": "rings 0.08 s (-20 dB); after it the lower tines are as loud as the note",
    _KE + "B4_k15_vl3_rr2": "the note (B5) is 3 dB UNDER two lower tines ringing in sympathy; steadiness +10 cents",
    _KE + "F#3_k5_vl3_rr2": "steadiness -6.5 cents (its twin k10: +0.3)",
    _MV + "F4_k22_vl2_rr1": "pitch moves 34 cents; crest 26 dB (recorded 12 dB under the others)",
    _MV + "A4_k24_vl2_rr1": "the note (A5) is 3 dB under a neighbour ringing in sympathy; rings 0.12 s",
    _DT + "C#2_ff_1": "the hard pluck starts 145 cents sharp and never settles (fundamental 49 dB under its partials)",
    _DT + "C#2_f_1": "fundamental 30 dB under its partials (where a pitch meter changes from one to the other) and 7 cents flat of them",
    _DT + "C#2_mf_1": "fundamental 30 dB under its partials and 7 cents flat of them: reads -6 or +7 cents with the dynamic",
    _DT + "F#2_ff_1": "glides 130 cents over 1.4 s; steadiness +8 cents after de-gliding",
    _DT + "F#4_f_1": "steadiness +9.9 cents",
    _FH + "C1_v3_RR1": "lowest string, hard pluck: falls 36 cents over 1.4 s; steadiness -7.2 cents after de-gliding",
}


@dataclass(frozen=True)
class Take:
    key: str          # "<set>/<art>/<file stem>"
    path: str
    set: str
    art: str          # pluck | bow | spic | trem | vib | hard | soft | trad (how the source was played)
    layer: str        # one | mf f ff | v2 v3 | vl1 vl2 vl3
    nominal: int      # sounding MIDI note by the file name (+ 12)
    string: str       # the physical tine / string / bar ("k8", "C#3", "Str2-B2")

    @property
    def pos(self) -> float:
        return LAYER_POS[self.layer]

    @property
    def bowed(self) -> bool:
        return self.art == "bow"


def _note(stem: str) -> int:
    m = re.search(r"(?:^|_)([A-Ga-g]#?\d)(?:_|$)", stem)
    return name_to_midi(m.group(1).upper()) + OCTAVE


@lru_cache(maxsize=1)
def all_takes() -> tuple[Take, ...]:
    root = library("vcsl")
    out: list[Take] = []

    def add(s, art, layer, p, string=None):
        nom = _note(p.stem)
        out.append(Take(f"{s}/{art}/{p.stem}", str(p), s, art, layer, nom, string or p.stem))

    for s in ("kalimba_tz", "kalimba_ke", "mbira_nyamaropa", "mbira_mavembe", "mbira_nyunga"):
        for p in sorted(root.joinpath(*SETS[s]).glob("*.wav")):
            k = re.search(r"_[A-G]#?\d_(k?\d+(?:alt)?)_", p.stem).group(1)
            add(s, "pluck", "one", p, k if k.startswith("k") else "k" + k)
    d = root.joinpath(*SETS["dan_tranh"])
    for p in sorted((d / "Normal").glob("*.wav")):
        note, layer = p.stem.split("_")[0].upper(), p.stem.split("_")[1]
        add("dan_tranh", "pluck", layer, p, note)
    for p in sorted((d / "Tremolo").glob("*.wav")):
        add("dan_tranh", "trem", "one", p, p.stem.split("_")[0])
    for p in sorted((d / "Vibrato").glob("*.wav")):
        add("dan_tranh", "vib", p.stem.split("_")[2], p, p.stem.split("_")[0])
    d = root.joinpath(*SETS["psaltery"])
    for sub, art in (("Pluck", "pluck"), ("LongBow", "bow"), ("Spiccato", "spic")):
        for p in sorted((d / sub).glob("*.wav")):
            add("psaltery", art, "one", p, p.stem.split("_")[1])
    for p in sorted(root.joinpath(*SETS["folk_harp"]).glob("*.wav")):
        add("folk_harp", "pluck", p.stem.split("_")[3], p, p.stem.split("_")[2])
    for p in sorted((root.joinpath(*SETS["strumstick"]) / "Finger").glob("*.wav")):
        f = p.stem.split("_")
        add("strumstick", "pluck", f[5], p, f"{f[2]}-{f[4]}")
    d = root.joinpath(*SETS["balafon"])
    for sub, art in (("Hard Mallet", "hard"), ("Soft Mallet", "soft"), ("Traditional Mallet", "trad")):
        for p in sorted((d / sub).glob("*.wav")):
            f = p.stem.split("_")
            add("balafon", art, f[3], p, f[2])
    return tuple(out)


@lru_cache(maxsize=1)
def inventory() -> tuple[Take, ...]:
    """The takes the instruments may use (EXCLUDE removed)."""
    return tuple(t for t in all_takes() if t.key not in EXCLUDE)


# ------------------------------------------------------------------------------------------ preprocessing
def envelope_db(m: np.ndarray, win: float = 0.05, hop: float = 0.01) -> np.ndarray:
    w, h = int(win * SR), int(hop * SR)
    c = np.concatenate([[0.0], np.cumsum(m.astype(np.float64) ** 2)])
    starts = np.arange(0, max(1, len(m) - w), h)
    return 10 * np.log10((c[np.minimum(starts + w, len(m))] - c[starts]) / w + 1e-30)


def _tail_end(m: np.ndarray) -> int:
    """End sample: the first point after the peak where the 50 ms envelope comes within 6 dB of the recording's
    noise floor (3rd percentile of the envelope after the peak, never under -110 dBFS), + 50 ms."""
    e = envelope_db(m)
    ip = int(np.argmax(e))
    floor = max(float(np.percentile(e[ip:], 3)), -110.0) if len(e) > ip + 10 else float(e[-1])
    below = np.nonzero(e[ip:] < floor + 6.0)[0]
    return len(m) if not len(below) else min(len(m), int((ip + below[0]) * 0.01 * SR + 0.05 * SR))


def _tine_end(m: np.ndarray, nominal: int) -> int:
    """A tine's recording goes on after the tine has died: the box and the other tines ring in sympathy, at
    THEIR pitches (the Tanzanian kalimba's top tines last 0.1-0.3 s and are followed by a second of that).
    End sample: where the note's own band (the strongest partial within 160 cents of the nominal pitch in the
    first 0.3 s, +-68 cents) has fallen 35 dB under its maximum, + 50 ms; never before 0.25 s."""
    f, S = _spec(m, 0.0, min(0.3, len(m) / SR))
    if f is None:
        return len(m)
    fc, _ = _peak(f, S, midi_to_hz(nominal), 160.0)
    sos = signal.butter(3, [fc / 1.04, min(fc * 1.04, 0.45 * SR)], "band", fs=SR, output="sos")
    e = envelope_db(signal.sosfiltfilt(sos, m))
    ip = int(np.argmax(e))
    below = np.nonzero(e[ip:] < e[ip] - 35.0)[0]
    return len(m) if not len(below) else min(len(m), max(int(0.25 * SR), int((ip + below[0]) * 0.01 * SR + 0.05 * SR)))


@lru_cache(maxsize=256)
def trimmed(path: str, nominal: int, bowed: bool = False, tine: bool = False) -> tuple[np.ndarray, float]:
    """(high-passed audio from just before the onset to the noise floor - for a tine: to the end of the tine's
    own ring -, float64 (n, 2); signal-to-noise ratio of the file in dB: loudest 100 ms against the 2nd
    percentile of all non-silent 100 ms windows)."""
    x = np.asarray(load_sample(path), dtype=np.float64)
    sos = signal.butter(4, HP_RATIO * midi_to_hz(nominal), "high", fs=SR, output="sos")
    x = signal.sosfiltfilt(sos, x, axis=0)
    e = envelope_db(x.mean(axis=1), 0.1, 0.02)
    live = e[e > -140]
    snr = float(e.max() - np.percentile(live, 2)) if len(live) else 0.0
    a = np.abs(x).max(axis=1)
    thr, pre = (0.01, 0.02) if bowed else (0.05, 0.0015)
    on = int(np.argmax(a > thr * a.max()))
    x = x[max(0, on - int(pre * SR)):]
    x = x[:_tail_end(x.mean(axis=1))].copy()
    if tine:
        x = x[:_tine_end(x.mean(axis=1), nominal)]
    # mono-safe image: where the two microphones are out of phase (the psaltery's spaced pair: L/R correlation
    # down to -0.5) the side signal is scaled down until it is no louder than the mid signal
    mid, side = 0.5 * (x[:, 0] + x[:, 1]), 0.5 * (x[:, 0] - x[:, 1])
    em, es = float(np.dot(mid, mid)), float(np.dot(side, side))
    if es > em > 0:
        side *= np.sqrt(em / es)
        x = np.stack([mid + side, mid - side], axis=1)
    return x, snr


def curve_cents(curve: tuple, n: int, time_scale: float = 1.0) -> np.ndarray:
    """A pitch curve ((t, cents), ...) sampled over n samples (flat before the first and after the last
    point); time_scale stretches its time axis (a take played slower lasts longer)."""
    t = np.arange(n) / SR
    return np.interp(t, [a * time_scale for a, _ in curve], [c for _, c in curve])


def deglide(x: np.ndarray, curve: tuple) -> np.ndarray:
    """Remove the pitch curve ((t, cents above the settled pitch), ...) of a take by reading it at a varying
    rate: the result has the take's settled pitch throughout."""
    n = len(x)
    g = curve_cents(curve, n)
    u = np.concatenate([[0.0], np.cumsum(np.exp2(g / 1200.0))[:-1]])      # output time of each input sample
    pos = np.interp(np.arange(int(u[-1]) + 1), u, np.arange(n, dtype=np.float64))
    return resample_var(x, pos).astype(np.float64)


@lru_cache(maxsize=384)
def processed(path: str, nominal: int, bowed: bool = False, curve: tuple = (), tine: bool = False) -> np.ndarray:
    """trimmed() with the take's pitch curve removed (empty = none) and soft edges: (n, 2) float32."""
    x = trimmed(path, nominal, bowed, tine)[0]
    x = deglide(x, curve) if curve else x.copy()
    if bowed:
        x = flatten_bow(x)
    fi = int((0.02 if bowed else 0.0008) * SR)
    x[:fi] *= rise(fi)[:, None]
    fo = int(np.clip(0.3 * len(x), 0.04 * SR, 0.8 * SR))
    x[len(x) - fo:] *= rise(fo)[::-1][:, None]
    x, _ = tame_click(x)
    return np.ascontiguousarray(x, dtype=np.float32)


def tame_click(x: np.ndarray) -> tuple[np.ndarray, float]:
    """A tine's or bar's click can stand 20 dB over the note's momentary loudness; at the reference level
    (-20 LUFS) such a note would peak over full scale. Where the crest (sample peak minus momentary-max
    loudness) exceeds CREST_MAX, a look-ahead limiter (1.5 ms ahead, 10 ms release, 1 dB knee) holds the click at
    loudness + CREST_MAX; the rest of the take is untouched. Returns (audio, gain reduction dB)."""
    crest = peak_db(x) - lufs_momentary_max(x)
    if crest <= CREST_MAX:
        return x, 0.0
    return safety_limiter(x, threshold_db=peak_db(x) - (crest - CREST_MAX), knee_db=1.0, lookahead=0.0015, release=0.010)


# ------------------------------------------------------------------------------------------ pitch
def _spec(m: np.ndarray, t0: float, t1: float):
    seg = m[int(t0 * SR):int(t1 * SR)]
    if len(seg) < 1024:
        return None, None
    seg = seg - seg.mean()
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 16)))
    return np.fft.rfftfreq(nfft, 1 / SR), np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft))


def _peak(f, S, fc: float, cents: float) -> tuple[float, float]:
    i0, i1 = np.searchsorted(f, fc * 2 ** (-cents / 1200)), np.searchsorted(f, fc * 2 ** (cents / 1200))
    if i1 - i0 < 3:
        return fc, 0.0
    i = i0 + int(np.argmax(S[i0:i1]))
    a, b, c = (np.log(S[j] + 1e-20) for j in (i - 1, i, i + 1))
    p = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    return (i + p) * (f[1] - f[0]), float(S[i])


def pitch_cents(m: np.ndarray, t0: float, t1: float, f_exp: float, harmonics: int = 1, search: float = 160.0):
    """Pitch in [t0, t1] in cents re f_exp. harmonics = 1: the fundamental's spectral peak within +-search.
    Strings: a comb over partials 1..harmonics, each searched around its place and divided by its number, the
    amplitude-weighted mean taken twice (+-search, then +-25 cents around the first result), so a fundamental
    40 dB under its partials (strumstick, low harp) cannot mislead it. None if the window is too short."""
    f, S = _spec(m, t0, t1)
    if f is None:
        return None
    if harmonics <= 1:
        return float(1200 * np.log2(_peak(f, S, f_exp, search)[0] / f_exp))
    fc = f_exp
    for width in (search, 25.0):
        est = [_peak(f, S, fc * k, width) for k in range(1, harmonics + 1)]
        w = sum(a for _, a in est)
        if w <= 0:
            return None
        fc = sum(fk / k * a for k, (fk, a) in enumerate(est, start=1)) / w
    return float(1200 * np.log2(fc / f_exp))


TRACK_T = (0.022, 0.032, 0.045, 0.07, 0.10, 0.14, 0.20, 0.28, 0.40, 0.55, 0.75, 1.0, 1.4, 1.9)     # strings
TRACK_T_TINES = (0.07, 0.12, 0.19, 0.28, 0.40, 0.55, 0.75, 1.0, 1.4, 1.9)            # tines: windows >= 100 ms


def pitch_track(m: np.ndarray, f_exp: float, harmonics: int, t_on: float = 0.0015):
    """[(time, cents re f_exp)] after the onset, following the note: each window searches +-100 cents (first)
    or +-45 cents around the previous window's pitch, never further than 250 cents from f_exp. Strings: partials
    1-4 in windows of +-max(30 ms, 0.35 t). Tines (harmonics = 1): the fundamental alone in windows of at least
    100 ms (a tine's neighbours ring in sympathy a few Hz away; shorter windows gave single-window outliers of
    40 cents). Windows holding fewer than 6 periods are skipped."""
    out = []
    prev, search = 0.0, 100.0
    for tc in (TRACK_T if harmonics > 1 else TRACK_T_TINES):
        hw = max(0.03 if harmonics > 1 else 0.05, 0.35 * tc)
        if harmonics > 1 and tc < 0.04:
            hw = 0.02                       # the first 40 ms of a pluck, where the glide is steepest
        if (t_on + tc + hw) * SR > len(m):
            break
        if 2 * hw * f_exp < 6.0:
            continue
        c = pitch_cents(m, max(0.0, t_on + tc - hw), t_on + tc + hw, f_exp * 2 ** (prev / 1200), harmonics, search)
        if c is not None:
            prev, search = float(np.clip(prev + c, -250.0, 250.0)), 45.0
            out.append((tc, prev))
    return out


def glide_curve(track: list, limit: float) -> tuple[tuple, float, float, float]:
    """(curve, settled, g0, tau). The track is median-smoothed over 3 points; `settled` is the pitch the note
    settles on (the median of the last third of the track); the curve is ((t, cents above settled), ...), empty
    when the track is short or moves less than 4 cents or more than `limit`. (g0, tau) describe a curve that
    starts sharp and falls back (a hard pluck): its first value and the time it takes to fall to 1/e of it;
    (0, 0.1) otherwise. The player puts that shape back as `twang`."""
    if len(track) < 6:
        return (), (float(np.median([c for _, c in track])) if track else 0.0), 0.0, 0.1
    t = np.array([a for a, _ in track])
    c = np.array([b for _, b in track])
    n = len(c)
    sm = np.array([np.median(c[max(0, min(i - 1, n - 3)):max(3, min(i + 2, n))]) for i in range(n)])
    settled = float(np.median(sm[-max(3, n // 3):]))
    d = sm - settled
    if np.max(np.abs(d)) < 4.0 or np.max(np.abs(d)) > limit:
        return (), settled, 0.0, 0.1
    g0, tau = 0.0, 0.1
    if d[0] >= 4.0:
        g0 = float(d[0])
        under = np.nonzero(d <= g0 / np.e)[0]
        tau = float(np.clip(t[under[0]] - t[0], 0.04, 0.5)) if len(under) else 0.5
    return tuple((round(float(a), 4), round(float(v), 2)) for a, v in zip(t, d)), settled, round(g0, 1), tau


def bow_region(x: np.ndarray) -> tuple[float, float, float]:
    """Bowed take: (loop start s, loop end s, bow end s). Every recorded stroke is ONE crescendo of 1.7-3.2 s,
    then the bow leaves and the string rings on. The bow end is the last time the 200 ms envelope is within
    5 dB of its maximum; the loop is the stroke from max(0.3 s, 35 % of it) to 0.12 s before the bow end."""
    e = envelope_db(x.mean(axis=1), win=0.2, hop=0.01)
    last = float(np.nonzero(e >= e.max() - 5.0)[0][-1] * 0.01 + 0.1)
    return max(0.3, 0.35 * last), last - 0.12, last


def flatten_bow(x: np.ndarray) -> np.ndarray:
    """The recorded stroke swells by 8-15 dB from its start to the bow end; a held note needs a steady one. The
    stroke is levelled to its loudest 150 ms (gain = that level / the 150 ms envelope, at most +12 dB, smoothed
    over 100 ms); after the bow end the gain stays what it was there, so the ring keeps its natural shape."""
    from scipy.ndimage import uniform_filter1d
    _, _, bow_end = bow_region(x)
    be = min(len(x) - 1, int(bow_end * SR))
    env = np.sqrt(uniform_filter1d(x.mean(axis=1) ** 2, int(0.15 * SR), mode="nearest") + 1e-20)
    target = env[:be].max()
    g = np.clip(target / env, 0.5, 4.0)
    g[be:] = g[be]
    g = uniform_filter1d(g, int(0.1 * SR), mode="nearest")
    return x * g[:, None]


# ------------------------------------------------------------------------------------------ measurement
def measure_take(t: Take) -> dict:
    """Everything calibration.json records about one take (see README: pitch and tuning, loudness, noise)."""
    f_nom = midi_to_hz(t.nominal)
    harm = 4 if t.set in HARMONIC_SETS else 1
    tine = t.set in TINE_SETS
    raw, snr = trimmed(t.path, t.nominal, t.bowed, tine)
    m = raw.mean(axis=1)
    dur0 = len(m) / SR
    # the note itself: the strongest partial near the nominal pitch while the pluck / stroke is fresh
    if t.bowed:
        a, b, bow_end = bow_region(raw)
        c0 = pitch_cents(m, min(1.0, a), min(3.0, max(b, a + 0.5)), f_nom, harm) or 0.0
    else:
        c0 = pitch_cents(m, 0.02, min(0.32, dur0), f_nom, harm) or 0.0
    f0 = f_nom * 2 ** (c0 / 1200)
    def windows(xx, fref):
        """(pitch 0.03-0.6 s, pitch 0.12-2 s, method) of a processed take, cents re fref: the two windows the
        tests measure (struck / plucked-and-left, and held notes)."""
        d = len(xx) / SR
        r = measure_f0(xx, fref, t0=0.03, t1=min(0.6, d), search_cents=60)
        late = measure_f0(xx, fref, t0=0.12, t1=min(2.0, d), search_cents=60)["cents"] if d > 0.5 else r["cents"]
        return r["cents"], late, r["method"]

    def short(xx, fref):
        """Pitch over 0.03-0.2 s: what is left of a note that is stopped right after the stroke."""
        return measure_f0(xx, fref, t0=0.03, t1=min(0.2, len(xx) / SR), search_cents=60)["cents"]

    curve, g0, tau, track = (), 0.0, 0.1, []
    if t.bowed:
        x = processed(t.path, t.nominal, True)
        ce = cl = measure_f0(x, f0, t0=min(1.0, a), t1=min(3.0, max(b, a + 0.5)), search_cents=60)["cents"]
        meth = "bowed"
    else:
        x = processed(t.path, t.nominal, False, (), tine)
        ce, cl, meth = windows(x, f0)
        if t.art not in ("trem", "vib"):
            track = pitch_track(m, f0, harm)
        if track and t.set in GLIDE_SETS:
            cand, settled, cg0, ctau = glide_curve(track, 300.0 if t.set in HARMONIC_SETS else 40.0)
            if cand:                        # keep the de-glided take only if it is at least as steady
                f1 = f_nom * 2 ** ((c0 + settled) / 1200)
                x1 = processed(t.path, t.nominal, False, cand, tine)
                ce1, cl1, meth1 = windows(x1, f1)
                if abs(ce1 - cl1) <= abs(ce - cl) + 1.0:
                    curve, g0, tau, x, ce, cl, meth = cand, cg0, ctau, x1, ce1, cl1, meth1
                    c0 += settled
    xm = x.mean(axis=1).astype(np.float64)
    dur = len(x) / SR
    cents = c0 + 0.5 * (ce + cl)
    cs = ce if t.bowed else short(x, f_nom * 2 ** (c0 / 1200))
    # how much the note stands out: its fundamental against the strongest peak between 0.02 and 0.32 s
    f, S = _spec(xm, 0.02, min(0.32, dur))
    fund_rel = 0.0
    if f is not None:
        _, a1 = _peak(f, S, f_nom * 2 ** (cents / 1200), 30.0)
        fund_rel = float(20 * np.log10((a1 + 1e-20) / (S[f > 0.5 * f_nom].max() + 1e-20)))
    e = envelope_db(xm)
    ip = int(np.argmax(e))

    def drop(db):
        below = np.nonzero(e[ip:] < e[ip] - db)[0]
        return round(float(below[0]) * 0.01, 2) if len(below) else None

    out = {"set": t.set, "art": t.art, "layer": t.layer, "nominal": t.nominal, "string": t.string,
           "c0": round(c0, 2), "c_early": round(ce, 2), "c_late": round(cl, 2), "c_short": round(cs, 2),
           "cents": round(cents, 2), "root": round(t.nominal + cents / 100.0, 4),
           "early_late": round(ce - cl, 2), "f0_method": meth, "fund_rel_db": round(fund_rel, 1),
           "curve": [list(p) for p in curve], "glide_g0": g0, "glide_tau": tau,
           "lufs_mmax": round(lufs_momentary_max(x), 2), "peak_db": round(peak_db(x), 2),
           "centroid_hz": round(spectral_centroid(x[: int(0.25 * SR)]), 1), "seconds": round(dur, 2),
           "snr_db": round(snr, 1), "t20_s": drop(20), "t40_s": drop(40)}
    if t.bowed:
        out.update({"loop_a": round(a, 3), "loop_b": round(b, 3), "bow_end": round(bow_end, 3)})
    # a stiff string's partials run sharp of its fundamental: where the fundamental is weak, a pitch meter may
    # follow either (core.analysis.measure_f0 switches at -30 dB). Both readings, on the processed take:
    if t.set in HARMONIC_SETS and not t.bowed:
        fr = f_nom * 2 ** (c0 / 1200)
        r2 = measure_f0(x, fr, t0=0.12, t1=min(2.0, dur), search_cents=60)
        fa, Sa = _spec(xm, 0.12, min(2.0, dur))
        if fa is not None and np.isfinite(r2["cents_harmonic"]):
            out["fund_cents"] = round(float(1200 * np.log2(_peak(fa, Sa, fr, 60.0)[0] / fr)) - cl, 2)
            out["harm_cents"] = round(r2["cents_harmonic"] - cl, 2)
            out["fund_weak_db"] = round(r2["fundamental_rel_db"], 1)
    xr = trimmed(t.path, t.nominal, t.bowed, tine)[0]
    if tine:
        out["cut_s"] = round(len(trimmed(t.path, t.nominal, False, False)[0]) / SR - len(xr) / SR, 2)
    out["crest_raw_db"] = round(peak_db(xr) - lufs_momentary_max(xr), 1)
    out["click_gr_db"] = round(tame_click(deglide(xr, curve) if curve else xr)[1], 1)
    return out
