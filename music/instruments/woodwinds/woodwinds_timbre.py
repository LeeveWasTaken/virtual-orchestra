"""Timbre normalisation of the woodwind zones (brightness continuity across keys, layers and takes).

Problem (measured): a VSCO recording serves 2-4 keys, and neighbouring recordings differ a lot in
brightness: harmonic centroid of the oboe 'f' layer 1313 Hz on A#4 (sounding Bb4) and 819 Hz on D5 one
key-zone up; the oboe 'p' recording is BRIGHTER than the 'f' one on 4 of 9 keys, the flute's on E6. So a
scale changes colour in steps of four notes, a pseudo round robin that borrows the neighbouring take
changes colour, and velocity does not reliably brighten the tone.

Model: every recording's harmonic levels are in calibration.json (harm_db). A note at pitch p from a zone
keeps those harmonic levels (resampling moves everything), so its harmonic centroid and its K-weighted
loudness can be computed for any pitch and any gain of the engine's high shelf - without rendering.

Targets: per dynamic layer, the zones' centroids are smoothed across the keyboard (log domain, 1-2-1
over neighbouring keys) and interpolated per semitone; loud is then held at least `sep` times brighter
than soft at every pitch. Per zone and per semitone it serves (+-4 for borrowing), the shelf gain that
meets the target (max +-8 dB) and the gain that keeps the K-weighted loudness are tabulated.
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.dsp import biquad

_KW = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, SR), biquad("highpass", 38.0, 0.5, 0.0, SR)])


def hz(p):
    return 440.0 * 2.0 ** ((np.asarray(p, dtype=float) - 69.0) / 12.0)


def shelf_fc(f0: float) -> float:
    """Corner of the engine's brightness shelf for a note of fundamental f0."""
    return float(np.clip(max(1.5 * f0, 600.0), 600.0, 9000.0))


def shelf_power(f: np.ndarray, fc: float, g_db: float) -> np.ndarray:
    """|H|^2 of the engine's shelf y = lp + G (x - lp), lp = one-pole low-pass at fc (exact digital)."""
    a = np.exp(-2 * np.pi * fc / SR)
    z = np.exp(-1j * 2 * np.pi * np.asarray(f) / SR)
    hl = (1 - a) / (1 - a * z)
    G = 10 ** (g_db / 20)
    return np.abs(hl + G * (1 - hl)) ** 2


def kweight_power(f: np.ndarray) -> np.ndarray:
    _, h = signal.sosfreqz(_KW, worN=np.asarray(f, dtype=float), fs=SR)
    return np.abs(h) ** 2


def centroid(harm_pow: np.ndarray, f0: float, g_db: float = 0.0) -> float:
    f = f0 * np.arange(1, len(harm_pow) + 1)
    w = harm_pow * shelf_power(f, shelf_fc(f0), g_db)
    return float((f * w).sum() / (w.sum() + 1e-30))


def kloud(harm_pow: np.ndarray, f0: float, g_db: float = 0.0) -> float:
    f = f0 * np.arange(1, len(harm_pow) + 1)
    return float((harm_pow * shelf_power(f, shelf_fc(f0), g_db) * kweight_power(f)).sum())


def _bin(layer: float) -> str:
    return "soft" if layer < 0.4 else ("mid" if layer < 0.6 else "loud")


def swap_inverted_layers(zones: list, harm: dict, margin: float = 1.05) -> list[str]:
    """Where a key's soft recording is clearly brighter than its loud one (VSCO oboe D5/Bb5, flute E6),
    the brighter take serves the loud layer: brightness is the cue of 'louder' that survives the loudness
    normalisation. Returns the swapped keys."""
    hp = {z.name: 10 ** (np.asarray(harm.get(z.name) or [0.0]) / 10) for z in zones}
    swapped = []
    for k in sorted({z.nominal for z in zones}):
        zs = [z for z in zones if z.nominal == k]
        soft = [z for z in zs if _bin(z.layer) == "soft"]
        loud = [z for z in zs if _bin(z.layer) == "loud"]
        if len(soft) != len(loud) or not soft or {z.rr for z in soft} != {z.rr for z in loud}:
            continue
        cs = np.mean([centroid(hp[z.name], hz(z.root)) for z in soft])
        cl = np.mean([centroid(hp[z.name], hz(z.root)) for z in loud])
        if cs > cl * margin:
            ls, ll = soft[0].layer, loud[0].layer
            for z in soft:
                z.layer = ll
            for z in loud:
                z.layer = ls
            swapped.append(f"{k:g}")
    return swapped


def normalise(zones: list, harm: dict, sep: float, max_db: float = 8.0, borrow: int = 4) -> None:
    """Fill z.tp (semitones), z.tg (shelf dB), z.tc (loudness compensation dB), z.tcen (resulting harmonic
    centroid, Hz) for every zone. harm: zone name -> harmonic levels in dB (calibration). sep: minimum
    loud/soft centroid ratio."""
    hp = {z.name: 10 ** (np.asarray(harm.get(z.name) or [0.0]) / 10) for z in zones}
    # natural centroid of every zone at its own pitch, per layer bin
    bins: dict[str, list] = {"soft": [], "mid": [], "loud": []}
    keys_layers: dict[float, set] = {}
    for z in zones:
        keys_layers.setdefault(z.nominal, set()).add(round(z.layer, 2))
    for z in zones:
        if len(keys_layers[z.nominal]) == 1 and len({_bin(l) for ls in keys_layers.values() for l in ls}) > 1:
            continue                       # a key with one recording for all dynamics: not a layer reference
        # at the pitch it is played (a transposed zone: root + trans; else its own pitch)
        bins[_bin(z.layer)].append((z.nominal, np.log(centroid(hp[z.name], hz(z.root + getattr(z, "trans", 0.0))))))

    def curve(pts):
        if not pts:
            return None
        by_key: dict[float, list] = {}
        for k, v in pts:
            by_key.setdefault(k, []).append(v)
        ks = sorted(by_key)
        vs = np.array([np.mean(by_key[k]) for k in ks])
        if len(vs) >= 3:
            sm = vs.copy()
            sm[1:-1] = 0.25 * vs[:-2] + 0.5 * vs[1:-1] + 0.25 * vs[2:]
            sm[0] = (2 * vs[0] + vs[1]) / 3
            sm[-1] = (2 * vs[-1] + vs[-2]) / 3
            vs = sm
        return np.array(ks, dtype=float), vs

    cs = {b: curve(p) for b, p in bins.items()}
    have = [b for b in ("soft", "mid", "loud") if cs[b] is not None]

    def targets(p: float) -> dict:
        t = {b: float(np.interp(p, cs[b][0], cs[b][1])) for b in have}
        if "soft" in t and "loud" in t:
            gap = t["loud"] - t["soft"]
            if gap < np.log(sep):
                c = 0.5 * (t["loud"] + t["soft"])
                t["soft"], t["loud"] = c - 0.5 * np.log(sep), c + 0.5 * np.log(sep)
            t["mid"] = 0.5 * (t["soft"] + t["loud"])
        elif "mid" not in t:
            t["mid"] = float(np.mean(list(t.values())))
        return t

    gains = np.arange(-max_db, max_db + 0.01, 0.25)
    for z in zones:
        h = hp[z.name]
        ref_loud = kloud(h, hz(z.root), 0.0)
        b = _bin(z.layer) if len(keys_layers[z.nominal]) > 1 else "mid"
        ps = np.arange(int(np.floor(z.lokey)) - borrow, int(np.ceil(z.hikey)) + borrow + 1, dtype=float)
        tg, tc, tcen = [], [], []
        for p in ps:
            f0 = float(hz(p))
            tgt = targets(p)[b]
            cens = np.array([centroid(h, f0, g) for g in gains])
            i = int(np.argmin(np.abs(np.log(cens) - tgt)))
            g = float(gains[i])
            tg.append(g)
            tcen.append(float(cens[i]))
            tc.append(float(-10 * np.log10(kloud(h, f0, g) / (ref_loud + 1e-30) + 1e-30)))
        z.tp, z.tg, z.tc, z.tcen = ps, np.array(tg), np.array(tc), np.array(tcen)


DYN_GAINS = np.arange(-12.0, 12.001, 0.25)      # shelf gains (dB) of the dynamic tables
MORPH_A = np.linspace(0.0, 1.0, 11)               # morph amounts of the crossover tables
MORPH_CUT_DB = 15.0                               # largest per-harmonic cut of the crossover morph
MORPH_BOOST_DB = 10.0                             # largest boost, only for harmonics the take really plays:
MORPH_SMOOTH_OCT = 0.2                            # the corrections are smoothed over log frequency (sigma, octaves)
MORPH_BASE_DB = 8.0                               # largest correction towards the base (key) colour
MORPH_SNR_DB = (6.0, 18.0)                        # none where the harmonic is < 6 dB over the noise between the
                                                  # harmonics (z.snr, level_calibration.json), full from 18 dB


def dyn_tables(zones: list, harm: dict) -> None:
    """Flute and oboe (v5): what the DYNAMIC brightness shelf does to the loudness of every zone, so the engine
    keeps the loudness on the dynamic curve while the shelf moves (the shelf colours, it does not make louder).

    Fills, on the semitone grid z.tp of normalise() (call it first), for every shelf gain of DYN_GAINS:
      z.kc[i, j]  loudness compensation (dB) that keeps the K-weighted loudness of the recording at pitch z.tp[i]
                  through a shelf of DYN_GAINS[j] equal to its unshelved loudness (z.tc is this at g = z.tg)
    and z.hdb = the recording's harmonic levels (dB) for the crossover morph (morph_spec).
    Measured (README v5): uncompensated, the +-4 dB tilt of the two layers at their crossover made the soft oboe
    take up to 6.7 dB LOUDER than the loud one."""
    G = DYN_GAINS
    for z in zones:
        h = 10 ** (np.asarray(harm.get(z.name) or [0.0]) / 10)
        k = np.arange(1, len(h) + 1)
        ref = kloud(h, hz(z.root), 0.0)
        kc = np.zeros((len(z.tp), len(G)))
        for i, p in enumerate(z.tp):
            f0 = float(hz(p))
            f = f0 * k
            a = np.exp(-2 * np.pi * shelf_fc(f0) / SR)
            zz = np.exp(-1j * 2 * np.pi * f / SR)
            hl = (1 - a) / (1 - a * zz)
            gl = 10 ** (G / 20)
            sp = np.abs(hl[None, :] + gl[:, None] * (1 - hl[None, :])) ** 2 * h[None, :]   # (gains, harmonics)
            kc[i] = -10 * np.log10((sp * kweight_power(f)[None, :]).sum(axis=1) / (ref + 1e-30) + 1e-30)
        z.kc = kc
        z.hdb = np.asarray(harm.get(z.name) or [0.0], dtype=float)


def morph_spec(z, base: list, side_a: list | None, side_b: list | None, pitch: float, own_a: list | None = None,
               own_b: list | None = None) -> dict:
    """The per-harmonic colour corrections of take z at `pitch` (flute, oboe; v5). A target is a list of
    (takes, weight): the weighted mean (dB) of the takes' envelopes (round robins pooled).

      base     the envelope z should have at its own layer: for sustain the layer's envelope interpolated between
               the two nearest keys (so neighbouring notes do not switch recordings' colours at a zone boundary, and
               a borrowed round robin is colour-matched to the key it plays); for staccato z itself (no change)
      side_a/b the two layers' envelopes at this pitch (same kind of target) when z's dynamic approaches the
               boundary between them: the crossover envelope is their mean, reached at the boundary (amount 1)
      own_a/b  the played key's own takes of the two layers: the crossover envelope is moved to where both of them
               can actually get (their boosts are limited to real harmonics): the mean of what each reaches, three
               rounds (measured: the soft oboe C5 take could not be brightened to the plain mean and stopped 1.28x
               below the loud take at the boundary, README v5)

    Every take is seen as it plays at this pitch (harmonic levels through its static colour shelf, normalised to
    K-weighted loudness 0). Returns {f: harmonic frequencies, cB / cT: corrections (dB) to the base / crossover
    envelope, g: loudness compensation (dB) of the mix (1-a) EQ_B + a EQ_T for every a of MORPH_A, cm / ct:
    harmonic centroid of z fully morphed / of the crossover envelope, cbm / cbt: of z on its base colour / of the
    base envelope, brms: power-weighted rms (dB) of z's difference from its base envelope}. The engine applies the corrections as
    zero-phase EQs of z itself (narrow bands at the harmonics): no second recording, so no comb filter or beating."""
    allz = [z] + [x for tk, _ in base for x in tk]
    for sd in (side_a, side_b):
        if sd:
            allz += [x for tk, _ in sd for x in tk]
    f0 = float(hz(pitch))
    K = min(len(x.hdb) for x in allz)
    f = f0 * np.arange(1, K + 1)
    fc = shelf_fc(f0)
    kw = kweight_power(f)

    def env(zz):
        e = zz.hdb[:K] + 10 * np.log10(shelf_power(f, fc, zz.timbre(pitch)[0]))
        return e - 10 * np.log10((10 ** (e / 10) * kw).sum())

    def tenv(spec):
        return sum(w * np.mean([env(x) for x in tk], axis=0) for tk, w in spec) / sum(w for _, w in spec)
    ez = env(z)
    # an EQ cannot add a harmonic the take does not play: where the peak is not clearly above the breath / reed
    # noise between the harmonics (measured per take, z.snr) a boost would only lift noise (measured: boosting the
    # soft flute's -58 dB "harmonics" made a note 7.7 dB louder with noise, README v5); cuts are always allowed
    def room_of(zz):
        snr = np.asarray(zz.snr, dtype=float)[:K] if getattr(zz, "snr", None) is not None else np.zeros(K)
        if len(snr) < K:
            snr = np.concatenate([snr, np.zeros(K - len(snr))])
        return MORPH_BOOST_DB * np.clip((snr - MORPH_SNR_DB[0]) / (MORPH_SNR_DB[1] - MORPH_SNR_DB[0]), 0.0, 1.0)
    room = room_of(z)
    # the correction follows the spectral ENVELOPE, not every harmonic: smoothed over log frequency (Gaussian,
    # sigma 0.2 octave: the lowest harmonics keep their own correction, the upper ones follow the shape). Measured:
    # unsmoothed, a borrowed oboe take got +10/-11/+5/+10/-13 dB on harmonics 1-5, and the slow change of its
    # spectral balance over the note became a 6 dB level drift (README v5)
    lk = np.log2(np.arange(1, K + 1))
    wsm = np.exp(-0.5 * ((lk[:, None] - lk[None, :]) / MORPH_SMOOTH_OCT) ** 2)
    wsm /= wsm.sum(axis=1, keepdims=True)
    eb = tenv(base)
    cB = np.clip(wsm @ (eb - ez), -MORPH_BASE_DB, np.minimum(room, MORPH_BASE_DB))
    wb = 10 ** (eb / 10) * kw
    brms = float(np.sqrt((wb * (eb - ez) ** 2).sum() / wb.sum()))      # how far z is from its base colour
    target = 0.5 * (tenv(side_a) + tenv(side_b)) if side_a and side_b else None
    if target is not None and own_a and own_b:
        for x in own_a + own_b:
            if x.hdb is not None and len(x.hdb) < K:
                break
        else:
            for _ in range(3):
                reach = [np.mean([env(x) + np.clip(wsm @ (target - env(x)), -MORPH_CUT_DB, room_of(x)) for x in own], axis=0)
                         for own in (own_a, own_b)]
                target = 0.5 * (reach[0] + reach[1])
    cT = np.clip(wsm @ (target - ez), -MORPH_CUT_DB, room) if target is not None else cB
    pw = 10 ** (ez / 10) * kw
    HB, HT = 10 ** (cB / 20), 10 ** (cT / 20)
    g = np.array([-10 * np.log10((pw * ((1 - a) * HB + a * HT) ** 2).sum() / pw.sum()) for a in MORPH_A])

    def cen(e):
        w = 10 ** (e / 10)
        return float((f * w).sum() / w.sum())
    return {"f": f, "cB": cB, "cT": cT, "g": g, "cm": cen(ez + cT),
            "ct": cen(target) if target is not None else cen(ez + cB), "cbm": cen(ez + cB), "cbt": cen(eb),
            "brms": brms}
