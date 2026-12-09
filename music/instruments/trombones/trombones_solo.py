"""The three trombones of a classical orchestra, one player each (Beethoven 5, finale):

    trombone_alto     alto trombone in E flat     A2..F5   (45..77)
    trombone_tenor    tenor trombone in B flat    E2..D5   (40..74)
    trombone_bass     bass trombone               Bb1..G4  (34..67)

All three are built from the recordings of ONE tenor trombone (VSCO 2 CE, Brass/OldTrombone, CC0: a 1950s Olds
Super, the same files the section id `trombones` uses) plus our own DSP. `trombones` itself is not touched: this
module only adds ids (instrument.py registers them).

What makes an alto or a bass out of a tenor (README.md has the numbers):

  scale model     A note of the alto is the tenor recording made 3 semitones LOWER, played 18.9 % faster: pitch,
                  formants (the whole spectral envelope) and every time constant move up a minor third together,
                  as they do in a smaller horn. The bass reads the recording 3 semitones HIGHER, 15.9 % slower.
                  `Spec.shift` is that formant shift in semitones (+3 alto, 0 tenor, -3 bass).
  formant EQ      Where the recordings end (they span F2..F4) the nearest one is transposed further than the
                  shift. A plain transposition would move the formants along ("a sped-up tenor"), so an EQ puts
                  them back: gain(f) = M(f / 2^(shift/12)) - M(f / 2^(n/12)), n = the transposition actually
                  used, M = the tenor's spectral envelope pooled over all recordings of one dynamic layer
                  (solo_calibration.json "model"; a brass envelope hardly depends on the pitch played).
  shock partials  The sustained recordings above C4 are only an f. A real ff has shock waves: the same horn's ff
                  short notes carry harmonics that fall about 2 dB per harmonic up to 6 kHz. Above d = 0.80 the
                  missing upper partials are synthesised phase-locked to the recording (the phase and the level
                  of one strong harmonic are tracked, so they share its pitch drift and its envelope) at the
                  level and with the amplitude coupling measured on those ff short notes.
  tongue          An unslurred note from mf up starts with the same horn's tongued short note, cross-faded into
                  the sustain: a fanfare speaks at once whatever the sustain recording's own attack is.
  level takes     Every sustain recording is played with its slow swell or sag taken out (flat_sample), so a
                  note's loudness does not depend on its length or on which round robin it got.
  one player      One note at a time, no section spread, +-0.8 cents of intonation per note; every recording is
                  balanced to the centre (the horn was recorded 2.8 dB to the right).

Articulations: sustain, legato, marcato, staccato. params: legato (bool), detune (cents), players (must be 1).
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))

from core import SR  # noqa: E402
from core.dsp import mix_into, raised_cosine, release_curve, smooth_noise  # noqa: E402
from core.instrument import Instrument  # noqa: E402
from core.resample import resample  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

from trombones_dsp import (_SOS_K, apply_fir, envelope_eq, extend_loop, phase_rotate, smoothstep,  # noqa: E402
                           tilt_shelf)

SOLO_CAL_PATH = HERE / "solo_calibration.json"
CTRL = 64


@dataclass(frozen=True)
class Spec:
    id: str
    name: str
    shift: float        # formant shift in semitones relative to the recorded tenor (the scale of the horn)
    lo: int
    hi: int


SPECS = {
    "trombone_alto": Spec("trombone_alto", "Alto trombone (one player)", 3.0, 45, 77),
    "trombone_tenor": Spec("trombone_tenor", "Tenor trombone (one player)", 0.0, 40, 74),
    "trombone_bass": Spec("trombone_bass", "Bass trombone (one player)", -3.0, 34, 67),
}

# ------------------------------------------------------------------------------------------ tuning knobs
TOP_ROOT = 65                     # recordings used: F2..F4 (every root has all five sustain layers and shorts)
TOP_LAYER = 5                     # the loudest sustain layer: the one the shock partials grow out of
FORMANT_LIFT_DB = 9.0             # limits of the formant EQ (cutting is safe, lifting lifts breath noise too)
FORMANT_CUT_DB = 30.0
SHOCK_FROM = 0.80                 # dynamic where the shock partials begin (the top layer has just taken over) ...
SHOCK_FULL = 0.95                 # ... and where they reach the measured ff level (velocity 121: a marked ff)
SHOCK_FMAX = 10000.0              # no synthesised partial above this
GAMMA_0, GAMMA_SLOPE, GAMMA_MAX = 0.5, 0.6, 2.6   # partial k follows the blowing level as level^gamma(k),
                                  # gamma = min(2.6, 0.5 + 0.6 log2 k): measured on the ff short notes (README)
SHOCK_R_MAX = 1.25                # the tracked level, relative to its steady value, is capped here
SHOCK_WOBBLE_DB = 2.0             # slow shared wander of the upper partials (a steady ff is never static)
SHOCK_WOBBLE_HZ = 4.0
TONGUE_FROM, TONGUE_FULL = 0.45, 0.80    # dynamics between which the tongued start of a plain note fades in
TONGUE_DB = -3.0                  # its level against the sustain at TONGUE_FULL
TONGUE_HOLD, TONGUE_FADE = 0.05, 0.14    # s
TONGUE_SUSTAIN_ATTACK = 0.10      # s: under a full tongue a sustain recording that speaks slower than this is
                                  # entered later, so that it has arrived when the tongue has faded
MARCATO_TONGUE_DB = 1.0           # marcato: the tongued note's loudest 25 ms against the sustain (added, not
                                  # cross-faded: this is the accent)

_SOLO_CAL: dict | None = None


def solo_cal() -> dict:
    global _SOLO_CAL
    if _SOLO_CAL is None:
        _SOLO_CAL = json.loads(SOLO_CAL_PATH.read_text(encoding="utf-8")) if SOLO_CAL_PATH.exists() else {}
    return _SOLO_CAL


def set_solo_cal(cal: dict) -> None:
    """Used by the calibration script: work with a calibration that is not on disk yet."""
    global _SOLO_CAL
    _SOLO_CAL = cal
    _FORMANT_CACHE.clear()


# ------------------------------------------------------------------------------------------ envelope model
def model_db(freq_hz, d: float) -> np.ndarray:
    """The tenor's pooled spectral envelope M(f) at dynamic d (dB, a shape: only differences are used)."""
    m = solo_cal()["model"]
    F, pos, DB = np.asarray(m["f"]), np.asarray(m["pos"]), np.asarray(m["db"])
    dc = float(np.clip(d, pos[0], pos[-1]))
    i = int(np.clip(np.searchsorted(pos, dc, side="right") - 1, 0, len(pos) - 2))
    w = (dc - pos[i]) / (pos[i + 1] - pos[i])
    curve = (1.0 - w) * DB[i] + w * DB[i + 1]
    return np.interp(np.log(np.maximum(np.asarray(freq_hz, dtype=float), 1.0)), np.log(F), curve)


def formant_gain_db(freq_hz, n_st: float, shift_st: float, d: float) -> np.ndarray:
    """EQ (dB) for a recording played n_st semitones from its root so that its formants sit where a horn
    scaled by shift_st semitones has them: M(f / 2^(shift/12)) - M(f / 2^(n/12)). Zero when n = shift."""
    f = np.asarray(freq_hz, dtype=float)
    g = model_db(f / 2.0 ** (shift_st / 12.0), d) - model_db(f / 2.0 ** (n_st / 12.0), d)
    return np.clip(g, -FORMANT_CUT_DB, FORMANT_LIFT_DB)


_FORMANT_CACHE: dict = {}


def formant_fir(n_st: float, shift_st: float, d: float):
    """Minimum-phase FIR of formant_gain_db (None when the transposition equals the shift)."""
    if abs(n_st - shift_st) < 0.05 or "model" not in solo_cal():
        return None
    key = (round(n_st, 2), round(shift_st, 2), round(d * 20) / 20)
    if key in _FORMANT_CACHE:
        return _FORMANT_CACHE[key]
    grid = np.concatenate([[0.0], np.geomspace(20.0, SR / 2 - 1, 400), [SR / 2]])
    g = formant_gain_db(grid, key[0], key[1], key[2])
    h_lin = signal.firwin2(1025, grid, 10.0 ** (2.0 * g / 20.0), fs=SR)
    h = signal.minimum_phase(h_lin, method="homomorphic", n_fft=16384)
    if len(_FORMANT_CACHE) > 4096:
        _FORMANT_CACHE.clear()
    _FORMANT_CACHE[key] = h
    return h


# ------------------------------------------------------------------------------------------ shock partials
_LP_CACHE: dict = {}


def _lp(bw: float) -> np.ndarray:
    key = round(bw, 2)
    if key not in _LP_CACHE:
        _LP_CACHE[key] = signal.butter(4, key, "low", fs=SR, output="sos")
    return _LP_CACHE[key]


def track_harmonic(x: np.ndarray, f0: float, h: int) -> tuple[np.ndarray, np.ndarray]:
    """Lock-in on harmonic h of a tone at f0. x mono (n,). Returns (a, phi): the harmonic's amplitude and the
    phase of the FUNDAMENTAL, both per sample: x's harmonic h is a(t) cos(h phi(t)). The band (40 Hz, less for
    low notes) follows the player's pitch drift and the note's envelope and rejects the neighbouring harmonics.
    Zero-phase, so phi does not lag."""
    n = len(x)
    t = np.arange(n) / SR
    z = signal.sosfiltfilt(_lp(min(0.35 * f0, 40.0)), x * np.exp(-2j * np.pi * h * f0 * t))
    return 2.0 * np.abs(z), 2.0 * np.pi * f0 * t + np.unwrap(np.angle(z)) / h


def gamma_of(k) -> np.ndarray:
    return np.minimum(GAMMA_MAX, GAMMA_0 + GAMMA_SLOPE * np.log2(np.asarray(k, dtype=float)))


def shock_gain(d: np.ndarray) -> np.ndarray:
    return smoothstep((np.asarray(d) - SHOCK_FROM) / (SHOCK_FULL - SHOCK_FROM)) ** 1.5


def shock_partials(y: np.ndarray, f0: float, zc: dict | None, w_ctrl: np.ndarray, rng) -> np.ndarray | None:
    """The upper partials a real ff adds to the top sustain layer. y (n, 2): that recording as it is played
    (resampled, unscaled); f0: the note's frequency; zc: the recording's entry in solo_calibration.json
    "shock" (per channel: the steady amplitude of the tracked harmonic, and for every partial k the missing
    amplitude relative to it and its phase); w_ctrl (nb,): gain per control block.

    Each channel is tracked on its own harmonic h (amplitude a, fundamental phase phi) and gets

        sum_k  beta_k * abar * (a / abar)^(gamma_k / gamma_h) * wobble_k(t) * cos(k phi + theta_k)

    so the partials are exactly harmonic, follow the recording's pitch drift, bloom after the attack and move
    more than the fundamental does, as measured on the ff short notes. Where the recording has a partial of its
    own, theta_k is that partial's phase and beta_k the amplitude that is missing, so the two add up to the
    target. Nothing is generated above SHOCK_FMAX."""
    if not zc or not zc.get("k"):
        return None
    ks = np.asarray(zc["k"], dtype=int)
    keep = ks * f0 < SHOCK_FMAX
    n = len(y)
    if not keep.any() or n < 4096:
        return None
    h = int(zc["h"])
    nb = len(w_ctrl)
    ts = np.minimum(np.arange(nb) * CTRL, n - 1)
    tt = np.arange(n)
    gam = gamma_of(ks) / float(gamma_of(h))
    depth = np.minimum(1.0, np.log2(ks) / 3.5)
    wob = smooth_noise(nb, SHOCK_WOBBLE_HZ, rng, sr=SR / CTRL)
    out = np.zeros((n, 2))
    kmax = int(ks[keep].max())
    for ch in (0, 1):
        c = zc["ch"][ch]
        x = y[:, ch].astype(np.float64)
        a, phi = track_harmonic(x, f0, h)
        if h > 1:
            # phi is known up to a multiple of 2 pi / h: take the branch the calibration used (the phase of
            # the fundamental against phi tells which)
            c1 = np.sum(x * np.exp(-1j * phi) * a)
            j = np.round(-(np.angle(c1) - c["th1"]) * h / (2.0 * np.pi))
            phi = phi - 2.0 * np.pi * j / h
        r = np.clip(a[ts] / c["abar"], 0.0, SHOCK_R_MAX)
        beta = 10.0 ** (np.asarray(c["beta_db"]) / 20.0) * c["abar"]
        theta = np.asarray(c["theta"])
        E = np.exp(1j * phi)
        Ek = np.ones(n, dtype=np.complex128)
        idx = {int(k): i for i, k in enumerate(ks)}
        acc = np.zeros(n)
        logr = np.log(np.maximum(r, 1e-6))
        for k in range(1, kmax + 1):
            Ek *= E
            i = idx.get(k)
            if i is None or not keep[i] or beta[i] <= 0.0:
                continue
            amp = beta[i] * np.exp(gam[i] * logr) * 10.0 ** (SHOCK_WOBBLE_DB * depth[i] * wob / 20.0) * w_ctrl
            acc += np.interp(tt, ts, amp) * (Ek.real * np.cos(theta[i]) - Ek.imag * np.sin(theta[i]))
        out[:, ch] = acc
    return out


# ------------------------------------------------------------------------------------------ loudness
LOUD_BLK = 2400            # 50 ms


def k_power(x: np.ndarray, nb: int) -> np.ndarray:
    """K-weighted (BS.1770) power of x in nb blocks of 50 ms, channels summed."""
    k = signal.sosfilt(_SOS_K, x[: nb * LOUD_BLK], axis=0)
    return (k ** 2).sum(axis=1).reshape(nb, LOUD_BLK).mean(axis=1)


def loudness_follow(y: np.ndarray, ref_power: np.ndarray) -> np.ndarray:
    """Scale y so that its K-weighted power follows ref_power block by block (50 ms blocks, smoothed): the
    timbre stages change colour, not loudness. (trombones_dsp.loudness_match with the reference given as a
    power curve: for a note that morphs between two recordings the reference is the weighted mean of the two
    recordings' own powers, so a morph cannot dip where their waveforms happen to cancel.)"""
    n = len(y)
    nb = len(ref_power)
    py = k_power(y, nb)
    eps = 1e-4 * max(float(ref_power.max()), 1e-20)
    g = np.clip(np.sqrt((ref_power + eps) / (py + eps)), 0.2, 5.0)
    for _ in range(2):
        g = np.convolve(np.pad(g, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")
    return y * np.interp(np.arange(n), (np.arange(nb) + 0.5) * LOUD_BLK, g)[:, None]


_HP_CACHE: dict = {}


def _sub_hp(f0: float) -> np.ndarray:
    """4th-order high-pass at 0.55 f0 (-0.04 dB at the fundamental, -21 dB at 0.3 f0), per semitone."""
    key = int(round(12.0 * np.log2(f0 / 440.0)))
    if key not in _HP_CACHE:
        _HP_CACHE[key] = signal.butter(4, 0.55 * 440.0 * 2.0 ** (key / 12.0), "high", fs=SR, output="sos")
    return _HP_CACHE[key]


# ------------------------------------------------------------------------------------------ level takes
FLAT_WIN = 0.2             # s: the level of a recording is read in windows this long ...
FLAT_MAX_DB = 4.0          # ... and corrected by at most this much
_FLAT: dict = {}


def flat_sample(z) -> np.ndarray:
    """A sustain recording with its slow level shape taken out: from the end of its attack to its loop end
    the K-weighted level (200 ms windows) is held at its median, by a gain that moves slowly and by at most
    4 dB; the attack keeps its shape (it gets the gain of the moment it ends). The player swells or sinks by
    1 to 3 dB during a take, differently in every take: left in, the same note is up to 2.8 dB louder or softer
    depending on its length, repeated notes limp between the round robins, and a crescendo dips where one
    take hands over to the next. (The slow breath wander of a held note is put back by the engine.)"""
    key = str(z.path)
    hit = _FLAT.get(key)
    if hit is not None:
        return hit
    x = load_sample(z.path)
    n = len(x)
    hop = 240
    w = int(FLAT_WIN * SR)
    p = (signal.sosfilt(_SOS_K, x.astype(np.float64), axis=0) ** 2).sum(axis=1)
    c = np.concatenate([[0.0], np.cumsum(p)])
    idx = np.arange(0, n, hop)
    a, b = np.clip(idx - w // 2, 0, n), np.clip(idx + w // 2, 0, n)
    lev = 10.0 * np.log10((c[b] - c[a]) / np.maximum(b - a, 1) + 1e-20)
    ia = int((z.start + max(z.attack, 0.08) + 0.10) * SR) // hop
    ib = (int(z.loop_b) if z.loop_b > z.loop_a else n) // hop
    if ib - ia < 2 * w // hop:
        out = x
    else:
        ref = float(np.median(lev[ia: min(ib, ia + int(2.0 * SR) // hop)]))
        g = np.clip(ref - lev, -FLAT_MAX_DB, FLAT_MAX_DB)
        g[:ia] = g[ia]
        g[ib:] = g[ib - 1]
        out = (x * (10.0 ** (np.interp(np.arange(n), idx, g) / 20.0))[:, None]).astype(np.float32)
        out.flags.writeable = False
    if len(_FLAT) >= 96:
        _FLAT.pop(next(iter(_FLAT)))
    _FLAT[key] = out
    return out


# ------------------------------------------------------------------------------------------ the instrument
def solo_map(zones: list, lo: int, hi: int, shift: float) -> dict:
    """pitch -> [(layer position, [round robins of that layer], [])]. The recording wanted for pitch p is the
    one `shift` semitones below it (the scale model); the nearest recorded root is taken (ties: the higher
    root, i.e. the smaller horn is never stretched further than needed). Every layer has every root, so all
    layers of one pitch come from one root and stay phase-aligned."""
    layers: dict[int, list] = {}
    for z in zones:
        layers.setdefault(z.layer_idx, []).append(z)
    table = {}
    for p in range(lo, hi + 1):
        want = p - shift
        entry = []
        for _li, zs in sorted(layers.items()):
            roots = sorted({z.nominal for z in zs})
            best = min(roots, key=lambda r: (abs(r - want), r < want))
            pool = sorted([z for z in zs if z.nominal == best], key=lambda z: z.rr)
            entry.append((pool[0].layer, pool, []))
        entry.sort(key=lambda t: t[0])
        table[p] = entry
    return table


_CLASS = None


def solo_class(eng):
    """The solo trombone class, built on the section engine's module `eng` (music/instruments/trombones/
    instrument.py). It is passed in because that file has no importable name of its own (core/registry.py)."""
    global _CLASS
    if _CLASS is not None:
        return _CLASS

    class SoloTrombone(eng.Trombones):
        family = "brass"
        max_polyphony = 1
        tail = 1.0
        unpitched = False

        def __init__(self, spec: Spec, **options):
            Instrument.__init__(self, **options)
            self.spec = spec
            self.id, self.name = spec.id, spec.name
            self.ranges = {a: (spec.lo, spec.hi) for a in ("sustain", "legato", "marcato", "staccato")}
            self.sus_map = solo_map([z for z in eng._zones("osus") if z.nominal <= TOP_ROOT], spec.lo, spec.hi, spec.shift)
            self.short_map = solo_map([z for z in eng._zones("oshort") if z.nominal <= TOP_ROOT], spec.lo, spec.hi, spec.shift)
            cal = solo_cal()
            self.trims = cal.get("levels", {}).get(spec.id, {})
            self.shock = cal.get("shock", {})
            self.balance = cal.get("balance", {})
            self._force_rr = None            # calibration: play this round robin of every pool
            self._rr = {}
            # switches for measurements (README: what each stage does)
            self.use_formant = True
            self.use_shock = True
            self.use_tongue = True

        # ---- validation -----------------------------------------------------------------------------
        def problems(self, notes):
            out = Instrument.problems(self, notes)
            for e in notes:
                k = self.players_of(e)
                if k != 1:
                    out.append(f"{self.id}: params.players={k} at t={e.start:.2f}: this id is one player "
                               f"(a section is the id 'trombones')")
            return out

        # ---- helpers --------------------------------------------------------------------------------
        @staticmethod
        def play(z, pitch: float, n_out: int, skip: float, cents: float, one_shot: bool) -> np.ndarray:
            """The recording as this note plays it. Sustains are level-flattened takes (flat_sample). A held
            note that outlasts the recording's sustained part is looped from the loop end on (the section
            engine loops only when the FILE is too short, and a file continues with the player's release and
            silence)."""
            step = 2.0 ** ((pitch - z.root + cents / 100.0) / 12.0)
            start = (z.start + skip) * SR
            need = int(start + n_out * step) + 64
            if one_shot or z.loop_b <= z.loop_a:
                x = load_sample(z.path)
                if need > len(x):
                    x = np.concatenate([x, np.zeros((need - len(x), 2), dtype=np.float32)])
            else:
                x = flat_sample(z)
                if need > z.loop_b:
                    x = extend_loop(x[: z.loop_b], need, z.loop_a, z.loop_b, z.loop_xf, 0.0)
            return resample(x, step, out_len=n_out, start=start)

        def _pick_solo(self, pool: list, key, rng):
            if self._force_rr is not None:
                return pool[self._force_rr % len(pool)]
            i = self._rr.get(key)
            if i is None:
                i = int(rng.integers(0, 1 << 16))
            self._rr[key] = i + 1
            return pool[i % len(pool)]

        def _trim(self, kind: str, p_int: int, z) -> float:
            return float(self.trims.get(kind, {}).get(str(p_int), {}).get(f"{z.layer_idx}.{z.rr}", 0.0))

        def _centre(self, z) -> np.ndarray:
            """(left, right) gains that centre this recording: the horn was recorded about 2.8 dB to the right
            (solo_calibration.json "balance": each file's left/right level difference). A seat is the mixer's."""
            b = float(self.balance.get(Path(z.path).name, 0.0))
            return np.asarray([10.0 ** (-b / 40.0), 10.0 ** (b / 40.0)])

        def _formant(self, buf: np.ndarray, n_st: float, d: float) -> np.ndarray:
            if not self.use_formant:
                return buf
            return apply_fir(buf, formant_fir(n_st, self.spec.shift, d))

        def _tongue(self, e, p_int: int, d0: float, n_note: int, cents: float, level_db: float, hold: float,
                    fade: float, rng, body_power: float):
            """The tongued start: the same horn's short note at this dynamic, held `hold` s and faded out over
            `fade` s while the sustain takes over (the section engine's marcato attack, with the formant EQ).
            Returns (audio, its envelope). Its loudest 25 ms sits level_db from body_power, the sustain's
            K-weighted power, whichever round robin it is (the takes differ by up to 4 dB in how hard they
            start, and repeated notes must not limp)."""
            table = self.short_map[p_int]
            pos = np.asarray([t[0] for t in table])
            li = int(np.argmin(np.abs(pos - d0)))
            lp, pool, _ = table[li]
            z = self._pick_solo(pool, (p_int, li, True), rng)
            n = min(n_note, int((hold + fade) * SR) + 8)
            y = self.play(z, e.pitch, n, 0.0, cents, True).astype(np.float64)
            y = tilt_shelf(y, np.full(n, np.clip(eng.TILT_DB_PER_D * (d0 - lp), -12.0, 6.0)))
            y = self._formant(y, e.pitch + cents / 100.0 - z.root, d0)
            hs = min(n, int(hold * SR))
            env = np.zeros(n)
            env[:hs] = 1.0
            if n - hs > 0:
                env[hs:] = raised_cosine(n - hs, False)
            y = y * self._centre(z)
            half = LOUD_BLK // 2
            nblk = max(1, n // half)
            k = signal.sosfilt(_SOS_K, y, axis=0)[: nblk * half]
            pk = float((k ** 2).sum(axis=1).reshape(-1, min(half, len(k))).mean(axis=1).max())       # loudest 25 ms
            g = np.sqrt(body_power / max(pk, 1e-20)) * 10.0 ** (level_db / 20.0)
            out = np.zeros((n_note, 2))
            out[:n] = y * (env * g)[:, None]
            return out, env

        # ---- audio ----------------------------------------------------------------------------------
        def render_notes(self, notes, n, rng):
            out = np.zeros((n, 2), dtype=np.float64)
            self._rr = {}
            voices = []
            prev = None
            for e in notes:
                v = eng._Voice(e=e, player=0)
                legato = e.articulation == "legato" or bool(e.params.get("legato"))
                if (legato and prev is not None and prev.e.articulation != "staccato" and e.articulation != "staccato"
                        and abs(prev.e.end - e.start) < 0.04):
                    v.connected = True
                    prev.slur_out = True
                voices.append(v)
                prev = v
            for v in voices:
                buf, s0 = self._render_voice(v, rng)
                mix_into(out, buf, s0)
            return phase_rotate(out)

        def _render_voice(self, v, rng):
            e = v.e
            art = e.articulation
            short = art == "staccato"
            marcato = art == "marcato"
            p_int = int(round(e.pitch))
            table = (self.short_map if short else self.sus_map)[p_int]
            pos = [t[0] for t in table]
            if short:
                gate = float(np.clip(e.duration, 0.16, 0.6))
            elif v.slur_out:
                gate = e.duration + 0.012
            else:
                gate = e.duration
            rel = self.REL[art]
            if v.slur_out and not short:
                rel = 0.05
            n_note = int(np.ceil((gate + rel) * SR))
            gate_s = int(round(gate * SR))
            nb = n_note // CTRL + 2
            tb = np.arange(nb) * CTRL / SR
            tt = np.arange(n_note)
            d = self._dyn_curve(e, nb)
            d_lev = d
            acc_db = np.zeros(nb)
            if marcato:
                body = d * eng.MARC_BODY_D
                peak = np.minimum(1.0, d + eng.MARC_PEAK_ADD)
                d = body + (peak - body) * np.exp(-tb / eng.MARC_TAU)
                acc_db = -eng.MARC_BODY_DB * (1.0 - np.exp(-tb / eng.MARC_TAU_LEVEL))
            eq_to = None
            static = short or np.ptp(d) < 1e-6
            if static:
                li0, eq_to = self.static_layer(float(d[0]), pos, eng.LAYER_SWITCH_SHORT if short else eng.LAYER_SWITCH)
                W = np.zeros((len(pos), nb))
                W[li0] = 1.0
            else:
                W = self.layer_weights(d, pos)
            cents = float(rng.uniform(-0.8, 0.8)) + float(e.params.get("detune", 0.0))
            f0 = midi_to_hz(e.pitch + cents / 100.0)
            used = [li for li in range(len(pos)) if W[li].max() > 1e-3]
            tongue = 0.0
            if not short and not marcato and not v.connected and self.use_tongue:
                tongue = float(smoothstep((d[0] - TONGUE_FROM) / (TONGUE_FULL - TONGUE_FROM)))
            zone_of = {li: self._pick_solo(table[li][1], (p_int, li, short), rng) for li in used}
            if v.connected:
                skip = float(np.clip(max(table[li][1][0].attack for li in used) + 0.06, 0.10, 0.35))
            elif tongue > 0.0 or marcato:
                # seconds of the recording (it is read 2^(n/12) times faster than it was made); all layers skip
                # the same amount, so they stay phase-aligned
                step = 2.0 ** ((e.pitch - zone_of[used[0]].root) / 12.0)
                slowest = max(zone_of[li].attack for li in used)
                skip = (1.0 if marcato else tongue) * float(np.clip(slowest - TONGUE_SUSTAIN_ATTACK * step, 0.0, 0.25))
            else:
                skip = 0.0
            kind = "short" if short else "sus"
            buf = np.zeros((n_note, 2))
            top = None
            nblk = max(1, n_note // LOUD_BLK)
            ref_power = np.zeros(nblk)
            blk_t = (np.arange(nblk) + 0.5) * LOUD_BLK
            for li in used:
                z = zone_of[li]
                y = self.play(z, e.pitch, n_note, skip, cents, short)
                g0 = 10.0 ** ((z.gain_db + self._trim(kind, p_int, z)) / 20.0)
                part = y * (g0 * self._centre(z))
                buf += part * np.interp(tt, tb * SR, W[li])[:, None]
                # the loudness the note must have: each recording's own, weighted as the recordings are
                ref_power += np.interp(blk_t, tb * SR, W[li]) * k_power(part, nblk)
                if not short and z.layer_idx == TOP_LAYER:
                    top = (z, y, g0)
            z_any = zone_of[used[0]]
            n_st = e.pitch + cents / 100.0 - z_any.root
            P = np.asarray(pos)
            if static:
                if eq_to is not None:
                    nb_i, frac = eq_to
                    sets = eng.CAL.get("env", {}).get("sets", {})
                    za, zb = zone_of[used[0]], table[nb_i][1][0]
                    try:
                        ea = sets[za.set][str(za.nominal)][str(za.layer_idx)]
                        eb = sets[zb.set][str(zb.nominal)][str(zb.layer_idx)]
                        buf = apply_fir(buf, envelope_eq(f0, ea, eb, frac, cut_db=36.0 if short else 24.0))
                    except KeyError:
                        pass
                pos_eff = np.clip(d, P[0], P[-1])
            else:
                pos_eff = (W * P[:, None]).sum(axis=0)
            tilt = eng.TILT_DB_PER_D * (d - pos_eff) - eng.SOFT_DARK_DB_PER_D * np.maximum(0.0, eng.SOFT_DARK_FROM - d)
            buf = tilt_shelf(buf, np.interp(tt, tb * SR, np.clip(tilt, -12.0, 6.0)))
            # ff: the shock partials grow out of the top layer
            if top is not None and self.use_shock:
                w = shock_gain(d)
                if w.max() > 1e-3:
                    z5, y5, g5 = top
                    s = shock_partials(y5, f0, self.shock.get(Path(z5.path).name), w, rng)
                    if s is not None:
                        buf = buf + s * g5 * self._centre(z5)
            # the formants of this horn, wherever the recording came from
            buf = self._formant(buf, n_st, float(np.mean(d)))
            # nothing a trombone plays lies under its fundamental: what the soft recordings carry there is the
            # room (up to -29 dB re the note), and it is transposed and trimmed along with the note
            buf = signal.sosfilt(_sub_hp(f0), buf, axis=0)
            buf = loudness_follow(buf, ref_power)
            gb = max(1, min(nblk, gate_s // LOUD_BLK))
            body = float(np.median(ref_power[min(3, gb - 1): gb]))                # the sustain from 150 ms on
            if marcato:
                # the accent: the tongued short note ON TOP of the sustain (softer against an ff body, which is
                # already near attack level)
                lvl = MARCATO_TONGUE_DB - eng.MARC_SHORT_FF_CUT * float(
                    smoothstep((e.velocity / 127.0 - eng.STEEP_FROM) / (1.0 - eng.STEEP_FROM)))
                buf = buf + self._tongue(e, p_int, float(d[0]), n_note, cents, lvl, eng.MARC_SHORT_HOLD,
                                         eng.MARC_SHORT_FADE, rng, body_power=body)[0]
            elif tongue > 1e-3:
                # the tongue takes the place of the sustain's first moment: the sustain is turned down under it
                # so that the two powers add up to the body's (a plain note starts at its level, not above it;
                # the accent is the marcato's)
                tng, tenv = self._tongue(e, p_int, float(d[0]), n_note, cents, TONGUE_DB, TONGUE_HOLD, TONGUE_FADE, rng,
                                         body_power=body)
                k = tongue * 10.0 ** (TONGUE_DB / 20.0)
                buf[: len(tenv)] *= np.sqrt(1.0 - (k * tenv) ** 2)[:, None]
                buf = buf + tongue * tng
                # two recordings of one pitch add in or out of phase: where their sum comes out above the
                # body (up to 3 dB) it is taken back to it, so the start never sets the note's loudness
                na = min(nblk, 8)
                g = np.ones(nblk + 1)
                g[:na] = np.minimum(1.0, np.sqrt(body / np.maximum(k_power(buf, na), 1e-20)))
                g = np.minimum(g, np.convolve(np.pad(g, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid"))
                buf = buf * np.interp(tt, (np.arange(nblk + 1) + 0.5) * LOUD_BLK, g)[:, None]
            # level: the dynamic curve alone (every recording is trimmed onto it), a slow breath wander
            lev = self.level_db(d_lev) + acc_db
            if marcato:
                lev = lev + float(self.trims.get("art", {}).get("marcato", 0.0))
            amp = 10.0 ** (lev / 20.0)
            if not short and n_note > SR // 2:
                amp = amp * (1.0 + 0.035 * smooth_noise(nb, 0.7 * CTRL, rng, sr=SR))
            env = np.interp(tt, tb * SR, amp)
            a = max(1, int((0.035 if v.connected else 0.010 if skip > 0.0 else 0.003) * SR))
            env[:a] *= raised_cosine(a, True)
            r = n_note - gate_s
            if r > 0:
                env[gate_s:] *= release_curve(r, 5.0 if not v.slur_out else 3.0)
            buf = buf * env[:, None]
            return buf, int(round(e.start * SR))

    _CLASS = SoloTrombone
    return _CLASS


def solo_factories(eng) -> dict:
    """INSTRUMENTS entries for the three one-player ids."""
    def make(sid):
        return lambda **kw: solo_class(eng)(SPECS[sid], **kw)
    return {sid: make(sid) for sid in SPECS}
