"""One sung line of the procedural choir: a phrase (one note, or several slurred notes) sung by an ensemble
of singers of one part (S, A, T or B).

Model per singer (control rate CR, interpolated per sample inside the numba kernel):
  f0     target pitch (legato: raised-cosine glides of 70-130 ms, each singer timed slightly differently)
         + static detune (+-5..13 cents, zero mean per group) + scooped onset + delayed, growing vibrato
         (4.8-6.0 Hz, 18-40 cents, slowly wandering rate and depth) + slow drift + fast jitter + release fall
  amp    onset delay (20-70 ms spread), soft attack, level_db(d), shimmer, release spread
  timbre LF source shape (Rd) follows the dynamic: pp breathy/dark .. ff firm/bright
  noise  aspiration, modulated pitch-synchronously, louder when soft, at onsets and in releases
Singers are summed in groups (2 per group by default). Each group has its own vocal tract (formant offsets
+-3 %, slow wander) and stage position (level + time difference, like a spaced microphone pair), and runs:
  low branch   F1, F2 as a cascade of two-pole resonators (unity DC gain): vowel shape, strong fundamental
  high branch  F3, F4, F5 as parallel band-pass resonators with the table's levels (signs alternate, Klatt)
  hum zero     one FIR zero pair (the oral anti-resonance), only on the hum
  brilliance   a one-pole high shelf whose gain follows the dynamic
"""
from __future__ import annotations

import numpy as np
from numba import njit
from scipy import signal
from scipy.interpolate import CubicSpline
from scipy.ndimage import uniform_filter1d

import choir_data as CD
from core.dsp import biquad
from choir_data import PART_BREATH, PART_PAN, PART_VIB, VOWEL_HF_DB, VOWELS, vowel_formants
from choir_source import MIP_BASE, MIP_PER_OCT, RD_LEVELS, build_tables, noise_mod_table

SR = 48000
CR = 32                         # control block, samples (0.67 ms)
# attack time (raised cosine) = a + b * (1 - d)^c seconds, d = dynamic at the onset. v4: 0.06 + 0.40 (1-d)^1.5
# (pp ~0.29 s, mf ~0.15 s, ff ~0.06 s); v1-v3 used 0.07 + 0.22 (1-d)^1.3, which measured -3 dB at 158 ms for
# a pp entry: too quick for a soft choral "bloom"
ATTACK = (0.06, 0.40, 1.5)


# ------------------------------------------------------------------------------------------ the kernel
@njit(cache=True, fastmath=True)
def _group_kernel(n, cr, f0c, ampc, dposc, nzc, tables, nmod, ca1, ca2, cg, pa1, pa2, pg, zb1c, zb2c, zgc,
                  shelfc, seeds, phases, mip_base, mip_per_oct, inv_sr, nz_tilt, vg, c_lp, n_lp):
    S = f0c.shape[0]
    NB = f0c.shape[1]
    ND = tables.shape[0]
    NM = tables.shape[1]
    L = tables.shape[2]
    NC = ca1.shape[1]
    NP = pa1.shape[1]
    nml = nmod.shape[0]
    out = np.zeros(n)
    st = seeds.copy()
    ph = phases.copy()
    nprev = np.zeros(S)
    nlp = np.zeros(S)
    cy1 = np.zeros(NC)
    cy2 = np.zeros(NC)
    py1 = np.zeros(NP)
    py2 = np.zeros(NP)
    x1 = 0.0
    x2 = 0.0
    zx1 = 0.0
    zx2 = 0.0
    lp = 0.0
    d0 = np.zeros(S, np.int64)
    m0 = np.zeros(S, np.int64)
    w = np.zeros((S, 4))
    s13 = np.uint64(13)
    s7 = np.uint64(7)
    s17 = np.uint64(17)
    s11 = np.uint64(11)
    scale53 = 1.0 / 9007199254740992.0
    for b in range(NB - 1):
        i0 = b * cr
        if i0 >= n:
            break
        i1 = min(n, i0 + cr)
        for s in range(S):
            f = max(f0c[s, b], f0c[s, b + 1], 1.0)
            m = mip_per_oct * np.log2(f / mip_base)
            if m < 0.0:
                m = 0.0
            if m > NM - 1.000001:
                m = NM - 1.000001
            mi = int(m)
            wm = m - mi
            dp = 0.5 * (dposc[s, b] + dposc[s, b + 1])
            if dp < 0.0:
                dp = 0.0
            if dp > ND - 1.000001:
                dp = ND - 1.000001
            di = int(dp)
            wd = dp - di
            d0[s] = di
            m0[s] = mi
            w[s, 0] = (1.0 - wd) * (1.0 - wm)
            w[s, 1] = (1.0 - wd) * wm
            w[s, 2] = wd * (1.0 - wm)
            w[s, 3] = wd * wm
        for i in range(i0, i1):
            fr = (i - i0) / cr
            x = 0.0
            for s in range(S):
                f = f0c[s, b] + (f0c[s, b + 1] - f0c[s, b]) * fr
                p = ph[s] + f * inv_sr
                if p >= 1.0:
                    p -= 1.0
                ph[s] = p
                a = ampc[s, b] + (ampc[s, b + 1] - ampc[s, b]) * fr
                if a <= 1e-12:
                    continue
                pos = p * L
                j = int(pos)
                q = pos - j
                if j >= L:
                    j = L - 1
                j2 = j + 1
                if j2 >= L:
                    j2 = 0
                di = d0[s]
                mi = m0[s]
                v00 = tables[di, mi, j] + q * (tables[di, mi, j2] - tables[di, mi, j])
                v01 = tables[di, mi + 1, j] + q * (tables[di, mi + 1, j2] - tables[di, mi + 1, j])
                v10 = tables[di + 1, mi, j] + q * (tables[di + 1, mi, j2] - tables[di + 1, mi, j])
                v11 = tables[di + 1, mi + 1, j] + q * (tables[di + 1, mi + 1, j2] - tables[di + 1, mi + 1, j])
                v = w[s, 0] * v00 + w[s, 1] * v01 + w[s, 2] * v10 + w[s, 3] * v11
                z = st[s]
                z ^= z << s13
                z ^= z >> s7
                z ^= z << s17
                st[s] = z
                u = (z >> s11) * scale53 * 2.0 - 1.0
                hp = u - nz_tilt * nprev[s]
                nprev[s] = u
                nlp[s] += n_lp * (hp - nlp[s])
                hp = nlp[s]
                nzl = nzc[s, b] + (nzc[s, b + 1] - nzc[s, b]) * fr
                x += a * (vg * v + nzl * nmod[int(p * nml) % nml] * hp)
            # low branch: two-pole resonators, unity DC gain inside each section (states stay at signal
            # level); coefficients interpolated per sample (stepping them injects a broadband error floor)
            yl = x
            for k in range(NC):
                a1 = ca1[b, k] + (ca1[b + 1, k] - ca1[b, k]) * fr
                a2 = ca2[b, k] + (ca2[b + 1, k] - ca2[b, k]) * fr
                g = cg[b, k] + (cg[b + 1, k] - cg[b, k]) * fr
                y = g * yl - a1 * cy1[k] - a2 * cy2[k]
                cy2[k] = cy1[k]
                cy1[k] = y
                yl = y
            # high branch: parallel band-pass resonators (zeros at DC and Nyquist), gain and sign in pg
            dx = x - x2
            x2 = x1
            x1 = x
            yh = 0.0
            for k in range(NP):
                a1 = pa1[b, k] + (pa1[b + 1, k] - pa1[b, k]) * fr
                a2 = pa2[b, k] + (pa2[b + 1, k] - pa2[b, k]) * fr
                g = pg[b, k] + (pg[b + 1, k] - pg[b, k]) * fr
                y = g * dx - a1 * py1[k] - a2 * py2[k]
                py2[k] = py1[k]
                py1[k] = y
                yh += y
            sm = yl + yh
            zb1 = zb1c[b] + (zb1c[b + 1] - zb1c[b]) * fr
            zb2 = zb2c[b] + (zb2c[b + 1] - zb2c[b]) * fr
            zg = zgc[b] + (zgc[b + 1] - zgc[b]) * fr
            yz = (sm + zb1 * zx1 + zb2 * zx2) * zg
            zx2 = zx1
            zx1 = sm
            # dynamic brilliance: one-pole high shelf (corner ~1.2 kHz), HF gain follows the dynamic
            lp += c_lp * (yz - lp)
            sh = shelfc[b] + (shelfc[b + 1] - shelfc[b]) * fr
            out[i] = lp + sh * (yz - lp)
    return out


# ------------------------------------------------------------------------------------------ helpers
def smooth_noise(nb: int, rate_hz: float, rng: np.random.Generator, cr_hz: float) -> np.ndarray:
    """Band-limited random wander, unit-ish std, at control rate (cubic spline through random points)."""
    k = max(4, int(nb * rate_hz / cr_hz) + 4)
    pts = rng.standard_normal(k)
    xp = np.linspace(0, nb - 1, k)
    y = CubicSpline(xp, pts)(np.arange(nb))
    sd = y.std()
    return y / sd if sd > 1e-9 else y


def smoothstep(x):
    """0 for x <= -0.5, 1 for x >= 0.5, raised cosine between."""
    x = np.clip(x + 0.5, 0.0, 1.0)
    return 0.5 - 0.5 * np.cos(np.pi * x)


def release_shape(x):
    """1 -> 0 for x in 0..1, exponential-like (-60 dB at x ~0.95), exactly 0 at the end, held 0 beyond."""
    x = np.clip(x, 0.0, 1.0)
    c = 6.0
    return (np.exp(-c * x) - np.exp(-c)) / (1 - np.exp(-c))


def vowel_weights(spec) -> np.ndarray:
    """'a' or {'a': 0.85, 'o': 0.15} -> weight vector over VOWELS."""
    w = np.zeros(len(VOWELS))
    if isinstance(spec, dict):
        for k, v in spec.items():
            w[VOWELS.index(k)] += v
    else:
        w[VOWELS.index(spec)] = 1.0
    return w / w.sum()


D_REF = 96.0 / 127.0          # the calibration dynamic (velocity 96)
BASE_GAIN_DB = -40.0          # puts the uncalibrated level near the -20 LUFS reference (trims stay small)


def level_db(d, opts=None):
    """Amplitude (dB re the calibrated velocity-96 level) for the dynamic d = velocity/127 * expr.
    Below velocity 96 the level follows 20*1.3*log10(d) (pp is ~13 dB under mf before timbre); above it the
    amplitude even falls a little (-1.9 dB at 127) and ff is carried by timbre (Rd, ring, brilliance add
    +4..6 LUFS by themselves): the contract's 8-voice ff chord must peak under -1 dBFS (README, headroom)."""
    opts = opts or {}
    g_lo = float(opts.get("level_gamma", 1.3))
    g_hi = float(opts.get("level_gamma_top", -0.8))
    x = np.maximum(np.asarray(d, float), 1e-4) / D_REF
    return BASE_GAIN_DB + np.where(x < 1.0, 20.0 * g_lo * np.log10(x), 20.0 * g_hi * np.log10(x))


def ring_db(d):
    """Choir-mode level of F3..F7 re the (solo-voice) table: -8 dB at ff .. -18 dB at pp."""
    return -8.0 - 10.0 * (1.0 - np.clip(d, 0.0, 1.0)) ** 1.2


_TABLE_CACHE: dict = {}


def part_vowel_matrix(part: str):
    """(F (6, 5) Hz, A (6, 5) dB, B (6, 5) Hz, Z (6, 3)) for the part, one row per vowel in VOWELS."""
    if part not in _TABLE_CACHE:
        rows = [vowel_formants(part, v) for v in VOWELS]
        _TABLE_CACHE[part] = tuple(np.array([r[k] for r in rows], float) for k in range(4))
    return _TABLE_CACHE[part]


_SRC_CACHE: dict = {}


def source_mag_db(h: np.ndarray) -> np.ndarray:
    """Magnitude (dB) of the modal (Rd 1.0) LF source at fractional harmonic number h >= 1."""
    if "lf" not in _SRC_CACHE:
        from choir_source import lf_period
        c = np.abs(np.fft.rfft(lf_period(1.0)))[1:600]
        _SRC_CACHE["lf"] = (np.log(np.arange(1, 600)), 20 * np.log10(c / c[0]))
    lh, db = _SRC_CACHE["lf"]
    return np.interp(np.log(np.maximum(h, 1.0)), lh, db)


def _two_pole(F, B):
    r = np.exp(-np.pi * B / SR)
    return -2.0 * r * np.cos(2 * np.pi * F / SR), r * r


# ------------------------------------------------------------------------------------------ the phrase
class PhraseSpec:
    """Plain container: what the instrument hands to render_phrase."""

    def __init__(self, part, pitches, starts, durs, d_curves, vowel_curves, cal_db):
        self.part = part
        self.pitches = pitches            # list of MIDI pitches
        self.starts = starts              # absolute seconds
        self.durs = durs
        self.d_curves = d_curves          # list of callables t_rel -> dynamic 0..1 (velocity * expr)
        self.vowel_curves = vowel_curves  # list of callables t_rel (array) -> (nb, len(VOWELS)) weights
        self.cal_db = cal_db              # list of per-note level trims (calibration + register), dB


def render_phrase(ph: PhraseSpec, rng: np.random.Generator, opts: dict) -> tuple[int, np.ndarray]:
    """Render one phrase. Returns (start sample, (n, 2) float64 buffer)."""
    cr_hz = SR / CR
    n_sing = int(opts.get("singers", 8))
    n_groups = int(min(opts.get("groups", 4), n_sing))
    vib_scale = float(opts.get("vibrato", 1.0))
    var = float(opts.get("variation", 1.0))        # 0 = every singer identical (analysis only)
    part = ph.part
    t0 = ph.starts[0]
    s_rel = np.array(ph.starts) - t0
    T_end = float(s_rel[-1] + ph.durs[-1])
    nn = len(ph.pitches)

    # ---- phrase-level dynamic, calibration and vowel curves --------------------------------------------
    d_end = float(ph.d_curves[-1](ph.durs[-1]))
    d_beg = float(ph.d_curves[0](0.0))
    # one common cut-off for the section (the conductor's release): with individually staggered releases a
    # singer that was cancelling another one faded out first and the tail re-swelled (measured up to +15 dB
    # in 40 % of notes). The voice stops within ~0.2-0.45 s; the hall (mixer) provides the long tail.
    rel_t = (0.20 + 0.25 * (1.0 - min(1.0, d_end))) * (rng.uniform(0.9, 1.1) if var else 1.0)
    rel_t = np.full(n_sing, rel_t)
    rel_off = np.zeros(n_sing)
    total = T_end + float(np.max(rel_off + rel_t)) + 0.03
    n = int(np.ceil(total * SR))
    NB = n // CR + 3
    tb = np.arange(NB) * (CR / SR)

    idx = np.clip(np.searchsorted(s_rel, tb, side="right") - 1, 0, nn - 1)   # active note per control point
    d = np.zeros(NB)
    cal = np.zeros(NB)
    vw = np.zeros((NB, len(VOWELS)))
    for i in range(nn):
        sel = idx == i
        if not np.any(sel):
            continue
        tr = np.minimum(tb[sel] - s_rel[i], ph.durs[i])
        d[sel] = ph.d_curves[i](tr)
        cal[sel] = ph.cal_db[i]
        vw[sel] = ph.vowel_curves[i](tr)
    if nn > 1:   # smooth the junctions: dynamics over 40 ms, level trims 60 ms, vowel morphs 130 ms
        d = uniform_filter1d(d, max(1, int(0.04 * cr_hz)), mode="nearest")
        cal = uniform_filter1d(cal, max(1, int(0.06 * cr_hz)), mode="nearest")
        vw = uniform_filter1d(vw, max(1, int(0.13 * cr_hz)), axis=0, mode="nearest")
    d = np.clip(d, 0.0, 1.0)

    # ---- target pitch per singer (legato glides) ------------------------------------------------------
    glide_bump = np.zeros((n_sing, NB))
    p_sing = np.tile(np.full(NB, float(ph.pitches[0])), (n_sing, 1))
    for j in range(1, nn):
        dp = ph.pitches[j] - ph.pitches[j - 1]
        gmax = 0.8 * min(ph.durs[j - 1], ph.durs[j])
        # v2: glides 70-130 ms (10-90 % ~ 40-80 ms per singer), singers spread over ~60 ms; v1 used 50-100 ms
        # and measured only 35 ms (10-90 %) on the ensemble - a quick, almost re-articulated slur
        g = np.minimum(rng.uniform(0.07, 0.13, n_sing), gmax)
        off = rng.uniform(-0.02, 0.04, n_sing) * var
        if var == 0:
            g[:] = min(0.10, gmax)
        for s in range(n_sing):
            x = (tb - (s_rel[j] + off[s])) / g[s]
            p_sing[s] += dp * smoothstep(x)
            glide_bump[s] += np.where(np.abs(x) < 0.75, np.cos(np.pi * x / 1.5) ** 2, 0.0)
    glide_bump = np.minimum(glide_bump, 1.0)
    f0_ens = 440.0 * 2.0 ** ((p_sing.mean(axis=0) - 69.0) / 12.0)     # ensemble target f0, no vibrato

    # ---- formants: vowel weights -> F, A, B, zero; dynamics; F1 tuning ---------------------------------
    Fm, Am, Bm, Zm = part_vowel_matrix(part)
    F = vw @ Fm
    Adb = vw @ Am
    Bw = vw @ Bm
    zf = vw @ Zm[:, 0]
    zbw = vw @ Zm[:, 1]
    zon = vw @ Zm[:, 2]
    F[:, 0] *= 0.96 + 0.07 * d                                  # louder = more open jaw = higher F1
    Bw[:, 0] *= 1.4                                             # open-phase damping: phonation widens F1, F2
    Bw[:, 1] *= 1.3
    Bw[:, 2:5] *= (1.4 - 0.4 * d)[:, None]                     # high formants broader (weaker ring) when soft
    F[:, 0] = (F[:, 0] ** 4 + (1.12 * f0_ens) ** 4) ** 0.25    # F1 tuned just above f0 when f0 is high
    F[:, 1] = np.maximum(F[:, 1], F[:, 0] + 250.0)
    for k in range(2, 5):
        F[:, k] = np.maximum(F[:, k], F[:, k - 1] + 150.0)
    vhf = vw @ np.array([VOWEL_HF_DB[v] for v in VOWELS])
    Adb[:, 2:5] += (ring_db(d) + vhf)[:, None] + float(opts.get("ring", 0.0))

    tables = build_tables()
    nmod = noise_mod_table()
    out = np.zeros((n + 64, 2))
    pan_slots = np.linspace(-1.0, 1.0, n_groups) if n_groups > 1 else np.zeros(1)
    pan_slots = rng.permutation(pan_slots)
    breath_part = PART_BREATH[part]
    group_of = np.arange(n_sing) % n_groups

    # ---- per-singer control trajectories --------------------------------------------------------------
    f0c = np.zeros((n_sing, NB))
    ampc = np.zeros((n_sing, NB))
    dposc = np.zeros((n_sing, NB))
    nzc = np.zeros((n_sing, NB))
    # static detune: +-5..12 cents. Zero mean inside every group: a group shares one vocal tract colour, so
    # it cannot pull the (power-weighted) ensemble pitch to its side by more than its small group offset.
    # Groups themselves sit +-4 cents apart (zero mean overall): with all groups on exactly the same mean
    # pitch their partials summed like phasors with frozen random phases and the loudness of a note varied
    # +-1.2 dB from seed to seed; slow inter-group beating averages that out.
    det = np.clip(rng.normal(0.0, 7.0, n_sing), -12, 12) * var
    gdet = np.clip(rng.normal(0.0, 4.0, n_groups), -7, 7) * var
    gdet -= gdet.mean()
    for g in range(n_groups):
        mem = group_of == g
        if mem.sum() > 1:
            det[mem] -= det[mem].mean()
        det[mem] += gdet[g]
    det -= det.mean()
    # slow drift (4 cents, ~0.45 Hz) and fast jitter (2.5 cents, ~28 Hz). Group and ensemble means are
    # removed at every instant: individuals wander around the pitch, the choir as a whole does not.
    drifts = np.zeros((n_sing, NB))
    jits = np.zeros((n_sing, NB))
    if var:
        drifts = np.array([smooth_noise(NB, 0.45, rng, cr_hz) * 4.0 for _ in range(n_sing)])
        jits = np.array([smooth_noise(NB, 28.0, rng, cr_hz) * 2.5 for _ in range(n_sing)])
        if n_sing > 1:
            for g in range(n_groups):
                mem = group_of == g
                if mem.sum() > 1:
                    drifts[mem] -= drifts[mem].mean(axis=0)
                    jits[mem] -= jits[mem].mean(axis=0)
            drifts -= drifts.mean(axis=0)
            jits -= jits.mean(axis=0)
        else:
            a0 = int(min(NB - 1, 0.15 * cr_hz))
            a1 = int(min(NB, T_end * cr_hz)) + 1
            drifts -= drifts[:, a0:a1].mean(axis=1, keepdims=True)
            jits -= jits[:, a0:a1].mean(axis=1, keepdims=True)
    first_dur = ph.durs[0]
    spread = (0.02 + 0.05 * (1.0 - d_beg)) * var
    lev = 10.0 ** ((level_db(d, opts) + cal) / 20.0)
    norm = np.sqrt(8.0 / n_sing)
    breath_opt = float(opts.get("breath", 1.0))
    hum_w = vw[:, VOWELS.index("m")]
    for s in range(n_sing):
        on = rng.uniform(0.0, 1.0) * spread
        att = (ATTACK[0] + ATTACK[1] * (1.0 - d_beg) ** ATTACK[2]) * (rng.uniform(0.85, 1.2) if var else 1.0)
        att = min(att, 0.45 * first_dur)
        tt = tb - on
        env = np.where(tt <= 0, 0.0, 0.5 - 0.5 * np.cos(np.pi * np.clip(tt / att, 0, 1)))
        env *= 0.9 + 0.1 * (1.0 - np.exp(-np.maximum(tt, 0) / 0.25))      # bloom after the attack
        t_off = T_end + rel_off[s]
        rel_prog = np.clip((tb - t_off) / rel_t[s], 0, 1)
        env *= release_shape((tb - t_off) / rel_t[s])
        # pitch, cents re A4
        cents = (p_sing[s] - 69.0) * 100.0 + det[s]
        scoop_d = rng.uniform(10, 32) * (1.2 - 0.5 * d_beg) * var
        scoop_tau = rng.uniform(0.035, 0.07)
        cents += -scoop_d * np.exp(-np.maximum(tt, 0) / scoop_tau)
        rate = rng.uniform(4.8, 6.0) if var else 5.4
        rate_c = rate * (1.0 + 0.05 * var * smooth_noise(NB, 0.6, rng, cr_hz))
        vphase = 2 * np.pi * np.cumsum(rate_c) / cr_hz + rng.uniform(0, 2 * np.pi)
        depth = (rng.uniform(18, 40) if var else 29.0) * PART_VIB[part] * vib_scale
        vdel = rng.uniform(0.15, 0.35) if var else 0.25
        vgrow = rng.uniform(0.3, 0.6) if var else 0.45
        ramp = smoothstep((tt - vdel - vgrow / 2) / vgrow)
        depth_c = depth * ramp * (1.0 + 0.2 * var * smooth_noise(NB, 0.5, rng, cr_hz)) * (0.75 + 0.35 * d)
        depth_c *= 1.0 - 0.6 * glide_bump[s]
        cents += depth_c * np.sin(vphase)
        cents += drifts[s] + jits[s]
        cents += -rng.uniform(3, 12) * rel_prog * var
        f0c[s] = 440.0 * 2.0 ** (cents / 1200.0)
        # level
        gs = 10 ** (rng.normal(0, 0.8) * var / 20)
        shim = 10 ** ((smooth_noise(NB, 22.0, rng, cr_hz) * 0.35 * var) / 20) if var else 1.0
        ampc[s] = gs * env * lev * shim * norm
        # timbre: Rd position follows the dynamic; breathier at the onset and while releasing
        onset_soft = np.exp(-np.maximum(tt, 0) / max(att, 0.03))
        dpos = 3.0 * np.clip((d - 0.1) / 0.85, 0, 1) ** 0.9 + rng.uniform(-0.12, 0.12) * var
        dpos -= 0.6 * onset_soft + 0.6 * rel_prog
        dposc[s] = np.clip(dpos, 0.0, len(RD_LEVELS) - 1.0)
        breath = (0.08 + 0.30 * (1.0 - d) ** 1.6) * breath_part * breath_opt * (1.0 - 0.9 * hum_w)
        nzc[s] = breath * (1.0 + 0.8 * onset_soft + 1.2 * rel_prog)

    if opts.get("debug") is not None:
        opts["debug"].append({"tb": tb, "f0c": f0c.copy(), "ampc": ampc.copy(), "dposc": dposc.copy(),
                              "nzc": nzc.copy(), "F": F.copy(), "A": Adb.copy(), "B": Bw.copy(), "t0": t0})

    # ---- groups: vocal tract, kernel, stereo placement ------------------------------------------------
    w_db = np.where(d < 0.63, -14.0 * (1.0 - d / 0.63), 4.0 * (d - 0.63) / 0.37)
    w_db = w_db - 10.0 * hum_w                       # lips closed: the hum loses its top
    shelf = 10.0 ** (w_db / 20.0)
    c_lp = 1.0 - np.exp(-2 * np.pi * 1200.0 / SR)
    n_lp = 1.0 - np.exp(-2 * np.pi * 2500.0 / SR)        # aspiration noise rolls off above ~2.5 kHz
    rz = zon * np.exp(-np.pi * zbw / SR)
    zb1 = -2.0 * rz * np.cos(2 * np.pi * zf / SR)
    zb2 = rz * rz
    zg = 1.0 / (1.0 + zb1 + zb2)
    # F6, F7: higher resonances above F5, levels tied to the vowel's F5
    if part in CD.FLOOR_RE_F3:
        f4, f5 = CD.FLOOR_RE_F3[part]
        Adb[:, 3] = np.maximum(Adb[:, 3], Adb[:, 2] + f4)
        Adb[:, 4] = np.maximum(Adb[:, 4], Adb[:, 2] + f5)
    hi = CD.HIGH[part]
    F = np.concatenate([F] + [(F[:, 4] + dh)[:, None] for dh, _, _ in hi], axis=1)
    Bw = np.concatenate([Bw] + [np.full((NB, 1), bw) for _, bw, _ in hi], axis=1)
    Adb = np.concatenate([Adb] + [(Adb[:, 4] + da)[:, None] for _, _, da in hi], axis=1)
    sign = np.array([(-1.0) ** k for k in range(F.shape[1] - 2)])     # +F3 -F4 +F5 -F6 ... (Klatt)
    for g in range(n_groups):
        members = np.nonzero(group_of == g)[0]
        Fg = F.copy()
        if var:
            off = np.concatenate([rng.normal(0, 0.025, 2), rng.normal(0, 0.03, F.shape[1] - 2)])
            wand = 0.012 * smooth_noise(NB, 0.25, rng, cr_hz)
            Fg *= (1.0 + off[None, :] + wand[:, None])
        Fg = np.minimum(Fg, 0.45 * SR)
        ca1, ca2 = _two_pole(Fg[:, :2], Bw[:, :2])
        cg = 1.0 + ca1 + ca2
        # low-branch level at F1 (re DC) and the modal source's fall from F1 to Fk: the parallel gains are
        # set so that, with the modal source, the output peak at Fk sits A_k dB under the peak at F1
        w1 = 2 * np.pi * Fg[:, 0] / SR
        e1, e2 = np.exp(-1j * w1), np.exp(-2j * w1)
        h1 = np.abs(cg[:, 0] / (1 + ca1[:, 0] * e1 + ca2[:, 0] * e2) * cg[:, 1] / (1 + ca1[:, 1] * e1 + ca2[:, 1] * e2))
        src = source_mag_db(Fg[:, 0:1] / f0_ens[:, None]) - source_mag_db(Fg[:, 2:] / f0_ens[:, None])
        pa1, pa2 = _two_pole(Fg[:, 2:], Bw[:, 2:])
        pg = 0.5 * (1.0 - pa2) * h1[:, None] * 10.0 ** ((Adb[:, 2:] + src) / 20.0) * sign[None, :]
        seeds = rng.integers(1, 2 ** 62, len(members)).astype(np.uint64)
        phases = rng.uniform(0, 1, len(members))
        c = np.ascontiguousarray
        y = _group_kernel(n, CR, c(f0c[members]), c(ampc[members]), c(dposc[members]), c(nzc[members]), tables,
                          nmod, c(ca1), c(ca2), c(cg), c(pa1), c(pa2), c(pg), zb1, zb2, zg, shelf, seeds, phases,
                          MIP_BASE, float(MIP_PER_OCT), 1.0 / SR, 0.6, float(opts.get("voiced", 1.0)), c_lp, n_lp)
        p = PART_PAN[part] + 0.5 * pan_slots[g] + rng.normal(0, 0.06) * var
        p = float(np.clip(p, -0.95, 0.95)) * float(opts.get("width", 1.0))
        gl = np.sqrt(0.5 * (1.0 - 0.6 * p))
        gr = np.sqrt(0.5 * (1.0 + 0.6 * p))
        tau = float(opts.get("itd_ms", 0.9)) * 1e-3
        dl = int(round(max(0.0, p) * tau * SR))
        drr = int(round(max(0.0, -p) * tau * SR))
        out[dl:dl + n, 0] += gl * y
        out[drr:drr + n, 1] += gr * y
    fc, gdb = CD.AIR_SHELF[part]
    out = signal.sosfilt(biquad("highshelf", fc, 0.707, gdb, SR), out, axis=0)
    return int(round(t0 * SR)), out
