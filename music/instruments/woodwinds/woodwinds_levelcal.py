"""Measured level calibration of the flute and oboe takes (v5), the piccolo's and the contrabassoon's (v6), the
English horn's and the bass clarinet's (v7) -> level_calibration.json.

    python music/instruments/woodwinds/woodwinds_levelcal.py                         (all six, ~25 min)
    python music/instruments/woodwinds/woodwinds_levelcal.py piccolo contrabassoon   (only these; the rest stays)
    python music/instruments/woodwinds/woodwinds_levelcal.py english_horn bass_clarinet      (v7)

Why: calibration.json normalises every recording by the loudness of the RAW file (lufs_early, staccato lufs_mmax),
and woodwinds_timbre compensates the colour shelf through a model of its harmonic spectrum. What the listener
hears is the rendered note, and the two disagree by up to ~3 dB on some oboe takes (measured: the soft D5 take was
2.6 dB louder than the loud one at their crossover after the tilt compensation). So every take is RENDERED (forced
inside the real candidates) at every semitone it can play (sustain: its own keys and the neighbouring keys it serves
as a round-robin or a2 take, +-6; staccato: its own keys), at its own layer's dynamic, without vibrato, and measured
as the CONTRACT measures (momentary loudness, 400 ms windows; sustain: 2 s notes, the steady tone 0.7-1.8 s and
the bump of the tongued attack over it, normalised to the articulation's median for tongued notes; staccato: max). The residual against the engine's intended curve
(dyn_db + register balance + the known per-note jitter), minus the median residual of the articulation, is stored
per take and semitone; the engine adds it (dyn_cal). Measured with the residuals switched off; deterministic.

Pass 0 measures how far each harmonic of each take stands above its noise (snr: the crossover morph boosts only
real harmonics). Second pass (with the residuals on): every take is rendered half and fully morphed towards each of its layer
boundaries (woodwinds_engine._morph: just on its own side of the boundary, forced to play that take), and the
residual of the morph's modelled loudness compensation is stored per side ("up_h" / "up", "dn_h" / "dn"), with the
attack bump's ("aup_h" ...: the morph EQ changes a tongued attack's spectrum and its steady tone differently); the
engine interpolates them over the morph amount. (The model counts harmonics only; breath and reed noise carry a large share of
the loudness of soft flute and oboe takes, so the model alone was off by up to 6 dB.)
Without it the crossover could still step by up to 2.4 dB (oboe 71) where the morph EQ is large.

Bass clarinet (v7; one recorded dynamic, the softer ones made by an EQ that follows a model, instrument.BassClarinet):
a last pass renders every take at every semitone it can play at six dynamics below the recording's (DYN_D) and stores
what its loudness misses the curve by ("dyn_d", "dyn": one row per dynamic); the engine interpolates over the dynamic.
The model's own compensation counts harmonics; what the EQ does to the breath between them is in this remainder.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.events import NoteEvent as NE  # noqa: E402
from core.registry import create  # noqa: E402

OUT = HERE / "level_calibration.json"
IDS = ["flute", "oboe", "piccolo", "contrabassoon", "english_horn", "bass_clarinet"]
DYN_D = (0.12, 0.25, 0.4, 0.55, 0.7, 0.82)      # the dynamics a made-dynamics take is measured at (bass clarinet)
SEED = 1
LIMIT_DB = 6.0


class _Forced:
    """Make the instrument play take z wherever z's layer is chosen (sustain: the round robin; staccato: the take
    of the pool), inside the real candidates (so the key's layers, the base colour and the crossovers are real)."""

    def __init__(self, inst, z):
        self.inst, self.z = inst, z

    def __enter__(self):
        inst, z = self.inst, self.z
        self.saved = inst.variants, inst._stac_take
        f_v, f_s = self.saved
        inst.variants = lambda zs, layer, pitch, art_: [z] if abs(layer - z.layer) < 1e-3 else f_v(zs, layer, pitch, art_)
        inst._stac_take = lambda pool, idx: z if z in pool else f_s(pool, idx)
        return self

    def __exit__(self, *exc):
        self.inst.variants, self.inst._stac_take = self.saved


def _pitches(inst, art: str, z) -> list[int]:
    """Semitones take z can play: sustain its keys and the neighbouring keys it serves (+-6, round robin and a2);
    staccato its own keys; only where z's layer is one of the played key's layers."""
    a = inst.arts[art]
    lo, hi = inst.ranges[art]
    if a.kind == "sus":
        w = int(inst.rr_reach) + 2          # 6: two semitones beyond the round robin's reach (a2: the neighbour's take)
        ps = range(max(int(lo), int(np.floor(z.lokey)) - w, int(np.floor(z.nominal)) - w),
                   min(int(hi), int(np.ceil(z.hikey)) + w, int(np.ceil(z.nominal)) + w) + 1)
    else:
        ps = range(max(int(lo), int(np.floor(z.lokey))), min(int(hi), int(np.ceil(z.hikey))) + 1)
    return [p for p in ps if round(z.layer, 4) in inst.layers(inst.candidates(a, p))]


def measure(iid: str, offsets: dict) -> dict:
    """Pass 1: every take at every semitone it can play, at its own layer's dynamic (morph amount 0: only its base
    colour), forced inside the real candidates; residual vs the articulation's common curve."""
    inst = create(iid)
    sets = {"sustain": inst.SUS_SET, "staccato": inst.STAC_SET}
    dr = np.random.default_rng(SEED).random((1, 12))[0]       # the draws of a one-note render (engine order)
    res = {}
    for art, set_name in sets.items():
        a = inst.arts[art]
        rows = []
        jit = (dr[3] - 0.5) * 0.6 if a.kind == "sus" else (dr[7] - 0.5) * 0.8
        for z in a.zones:
            d = round(z.layer, 4)
            with _Forced(inst, z):
                for p in _pitches(inst, art, z):
                    dur = 2.0 if a.kind == "sus" else 0.25
                    y = inst.render([NE(p, 0.0, dur, d * 127.0, art, params={"vib": 0.0})], seed=SEED)
                    L, bump = level_of(y, a.kind)
                    want = float(inst.dyn_db(d, a)) + a.gain_db + inst.note_gain_db(p) + jit
                    rows.append((f"{set_name}/{z.name}", p, L - want, bump))
        off = float(np.median([r[2] for r in rows]))
        offsets[f"{iid}/{art}"] = round(off, 3)        # the articulation's common curve: dyn_db + ... + off
        mb = float(np.median([r[3] for r in rows])) if a.kind == "sus" else 0.0
        offsets[f"{iid}/{art}/bump"] = mb
        for name, p, dev, bump in rows:
            r = res.setdefault(name, {"p": [], "db": []})
            r["p"].append(p)
            r["db"].append(round(float(np.clip(off - dev, -LIMIT_DB, LIMIT_DB)), 2))
            if a.kind == "sus":
                r.setdefault("att", []).append(round(float(np.clip(mb - bump, -LIMIT_DB, LIMIT_DB)), 2))
        devs = np.array([off - r[2] for r in rows])
        print(f"{iid:6s} {art:8s} {len(rows):4d} notes  residual median 0, p5 {np.percentile(devs, 5):+.2f}, "
              f"p95 {np.percentile(devs, 95):+.2f}, worst {devs[np.argmax(np.abs(devs))]:+.2f} dB "
              f"(offset {off:+.2f})" + (f"; attack bump median {mb:+.2f} dB, spread {np.percentile([r[3] for r in rows], 5):+.2f}"
                                        f"..{np.percentile([r[3] for r in rows], 95):+.2f}" if a.kind == "sus" else ""), flush=True)
    return res


def level_of(y, kind: str) -> tuple[float, float]:
    """(level, attack bump) of a one-note render. Sustain: the STEADY tone (median momentary loudness 0.7-1.8 s:
    what a slurred or held note plays; a tongued note's recorded attack sits 0.2-3 dB over it, differently per take)
    and the bump of the attack (loudest momentary window centred 0.2-0.4 s) over it. Staccato: momentary max."""
    from core.analysis import loudness_curve
    t, L = loudness_curve(np.asarray(y, dtype=np.float64), 0.4, 0.05)
    if kind != "sus":
        return float(L.max()), 0.0
    steady = float(np.median(L[(t >= 0.7) & (t <= 1.8)]))
    return steady, float(L[(t >= 0.2) & (t <= 0.4)].max() - steady)


def measure_morph(iid: str, res: dict, offsets: dict) -> None:
    """Second pass: residual of the crossover morph at every layer boundary (see the module doc)."""
    inst = create(iid)
    dr = np.random.default_rng(SEED).random((1, 12))[0]
    for art in ("sustain", "staccato"):
        a = inst.arts[art]
        lo, hi = inst.ranges[art]
        jit = (dr[3] - 0.5) * 0.6 if a.kind == "sus" else (dr[7] - 0.5) * 0.8
        devs = []
        set_name = inst.SUS_SET if a.kind == "sus" else inst.STAC_SET
        for z in a.zones:
            r = res.get(f"{set_name}/{z.name}")
            if not r or "p" not in r:      # a take no key of the range plays (the contrabassoon's top bassoon zone)
                continue
            for k in ("up", "dn", "up_h", "dn_h") + (("aup", "adn", "aup_h", "adn_h") if a.kind == "sus" else ()):
                r[k] = [0.0] * len(r["p"])
            forced = _Forced(inst, z).__enter__()
            for i, p in enumerate(r["p"]):
                zs = inst.candidates(a, p)
                levels = inst.layers(zs)
                lv = round(z.layer, 4)
                if lv not in levels:
                    continue
                for side, nb in (("up", min([v for v in levels if v > lv + 1e-6], default=None)),
                                 ("dn", max([v for v in levels if v < lv - 1e-6], default=None))):
                    if nb is None:
                        continue
                    b = 0.5 * (lv + nb)
                    # half way (morph amount 0.5) and at the boundary (amount ~1, on the take's own side)
                    for key, d in ((side + "_h", lv + 0.5 * (b - lv)), (side, b + (-0.003 if side == "up" else 0.003))):
                        dur = 2.0 if a.kind == "sus" else 0.25
                        y = inst.render([NE(p, 0.0, dur, d * 127.0, art, params={"vib": 0.0})], seed=SEED)
                        L, bump = level_of(y, a.kind)
                        # the take's own residual is in the render; the target is the articulation's common curve
                        want = float(inst.dyn_db(d, a)) + a.gain_db + inst.note_gain_db(p) + jit + offsets[f"{iid}/{art}"]
                        r[key][i] = round(float(np.clip(want - L, -LIMIT_DB, LIMIT_DB)), 2)
                        if a.kind == "sus":      # and the attack's bump, which the morph changes too
                            r["a" + key][i] = round(float(np.clip(offsets[f"{iid}/{art}/bump"] - bump, -LIMIT_DB, LIMIT_DB)), 2)
                    devs.append(r[side][i])
            forced.__exit__()
        devs = np.array(devs)
        if not len(devs):          # one recorded dynamic (piccolo): no layer boundary, no morph
            print(f"{iid:6s} {art:8s}    0 boundary notes (one layer)", flush=True)
            continue
        print(f"{iid:6s} {art:8s} {len(devs):4d} boundary notes  morph residual p5 {np.percentile(devs, 5):+.2f}, "
              f"p95 {np.percentile(devs, 95):+.2f}, worst {devs[np.argmax(np.abs(devs))]:+.2f} dB", flush=True)


def measure_dyn(iid: str, res: dict, offsets: dict) -> None:
    """Last pass, only for an instrument that MAKES its dynamics from one recorded layer (bass clarinet): the level
    residual of every take at every semitone it can play, at the dynamics DYN_D (see the module doc)."""
    inst = create(iid)
    if not hasattr(inst, "_dresid"):
        return
    dr = np.random.default_rng(SEED).random((1, 12))[0]
    for art in ("sustain", "staccato"):
        a = inst.arts[art]
        jit = (dr[3] - 0.5) * 0.6 if a.kind == "sus" else (dr[7] - 0.5) * 0.8
        set_name = inst.SUS_SET if a.kind == "sus" else inst.STAC_SET
        dur = 2.0 if a.kind == "sus" else 0.25
        devs = []
        for z in a.zones:
            r = res.get(f"{set_name}/{z.name}")
            if not r or "p" not in r:
                continue
            r["dyn_d"] = list(DYN_D)
            r["dyn"] = [[0.0] * len(r["p"]) for _ in DYN_D]
            with _Forced(inst, z):
                for i, p in enumerate(r["p"]):
                    for j, d in enumerate(DYN_D):
                        y = inst.render([NE(p, 0.0, dur, d * 127.0, art, params={"vib": 0.0})], seed=SEED)
                        L, _ = level_of(y, a.kind)
                        want = float(inst.dyn_db(d, a)) + a.gain_db + inst.note_gain_db(p) + jit + offsets[f"{iid}/{art}"]
                        r["dyn"][j][i] = round(float(np.clip(want - L, -LIMIT_DB, LIMIT_DB)), 2)
                        devs.append(want - L)
        devs = np.array(devs)
        print(f"{iid:6s} {art:8s} {len(devs):4d} notes at {len(DYN_D)} made dynamics  residual p5 {np.percentile(devs, 5):+.2f}, "
              f"p95 {np.percentile(devs, 95):+.2f}, worst {devs[np.argmax(np.abs(devs))]:+.2f} dB", flush=True)


def measure_attack_pitch(iid: str) -> dict:
    """Before the level passes, only for an instrument whose short notes are its sustains' attacks tuned by their
    pitch curve (bass clarinet): every such take rendered alone on its own key at the recording's dynamic and its
    pitch measured as the suite measures a short note (energy-weighted 5 ms track; 85 ms frames under Bb2). What it
    misses is stored as "cents" and taken off the take's pitch (under 110 Hz the curve is a 171 ms average and the
    attack is over in less; one take read 5.5 cents sharp)."""
    from woodwinds_metrics import pitch_mean
    inst = create(iid)
    if not getattr(inst, "stac_zone_kw", {}).get("attack_local_pitch"):
        return {}
    a = inst.arts["staccato"]
    out, cs = {}, []
    for z in a.zones:
        p = int(round(z.nominal))
        with _Forced(inst, z):
            y = inst.render([NE(p, 0.0, 0.2, z.layer * 127.0, "staccato")], seed=SEED)
        c = pitch_mean(y, p, 0.0, 0.3, force_nfr=4096 if p < 46 else None)
        dt = (np.random.default_rng(SEED).random((1, 12))[0][6] - 0.5) * 3.0       # the note's own detune (engine)
        out[f"{inst.STAC_SET}/{z.name}"] = {"cents": round(float(c - dt), 2)}
        cs.append(c - dt)
    cs = np.array(cs)
    print(f"{iid:6s} staccato {len(cs):4d} attack takes  pitch remainder median {np.median(cs):+.2f}, "
          f"p5 {np.percentile(cs, 5):+.2f}, p95 {np.percentile(cs, 95):+.2f}, worst {cs[np.argmax(np.abs(cs))]:+.2f} cents", flush=True)
    return out


def write(zones: dict) -> None:
    doc = ("Written by woodwinds_levelcal.py for every flute, oboe, piccolo, contrabassoon, English horn and bass "
           "clarinet take (cbsn_* = the bassoon's recordings as the contrabassoon plays them, an octave down; eh_* = "
           "the oboe's as the English horn plays them, a fifth down; bcl_att = the bass clarinet's sustains as "
           "staccato takes): snr = dB by which each harmonic stands "
           "above the noise between the harmonics (the crossover morph boosts only real harmonics); p / db = level "
           "residual at every semitone it can play (rendered alone at its own layer's dynamic, no vibrato, "
           "momentary-max loudness vs the engine's intended curve, minus the articulation's median); up_h / up, "
           "dn_h / dn = residual of the crossover morph's modelled loudness compensation, half and fully morphed "
           "towards the upper / lower layer boundary. The engine adds them (dyn_cal). Bass clarinet: dyn_d / dyn = "
           "the made dynamics it was measured at and its level residual there (one row per dynamic).")
    lines = ["{", f' "doc": {json.dumps(doc)},', ' "zones": {']
    keys = sorted(zones)
    for i, k in enumerate(keys):
        lines.append(f"  {json.dumps(k)}: {json.dumps(zones[k], separators=(',', ':'))}" + ("," if i < len(keys) - 1 else ""))
    lines += [" }", "}"]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"written {OUT.name} ({len(keys)} takes)")


def measure_snr(iid: str) -> dict:
    """Pass 0: how far every harmonic of every take stands above the noise between the harmonics (dB): the peak
    within +-3 % of k f0 against the median of the bins between (k-0.5) f0 and (k+0.5) f0 outside +-20 %. Measured
    on the same part of the recording as calibration.json's harmonic levels (sustain: 1 s of the steady part;
    staccato: 0.15 s from the onset). The crossover morph boosts only harmonics that are really played."""
    from core.samples import load_sample
    from woodwinds_calib import mono
    from woodwinds_timbre import hz
    inst = create(iid)
    out = {}
    for art in ("sustain", "staccato"):
        a = inst.arts[art]
        set_name = inst.SUS_SET if a.kind == "sus" else inst.STAC_SET
        for z in a.zones:
            m = mono(load_sample(z.path))
            t0 = z.entry if a.kind == "sus" else z.start
            seg = m[int(t0 * 48000): int(t0 * 48000) + int((1.0 if a.kind == "sus" else 0.15) * 48000)]
            nfft = 1 << (int(np.ceil(np.log2(len(seg)))) + 1)
            sp = 10 * np.log10(np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft)) ** 2 + 1e-30)
            fq = np.fft.rfftfreq(nfft, 1 / 48000)
            f0 = float(hz(z.root))
            snr = []
            for k in range(1, len(z.hdb) + 1):
                pk = sp[(fq > k * f0 * 0.97) & (fq < k * f0 * 1.03)]
                bg = sp[(fq > (k - 0.5) * f0) & (fq < (k + 0.5) * f0) & (np.abs(fq - k * f0) > 0.2 * f0)]
                snr.append(round(float(pk.max() - np.median(bg)), 1) if len(pk) and len(bg) else 0.0)
            out[f"{set_name}/{z.name}"] = {"snr": snr}
    return out


def _reload(ids) -> None:
    mod = sys.modules[type(create(ids[0])).__module__]       # reload the takes with what was just written
    mod._level_cal.cache_clear()
    mod.zones.cache_clear()


def main(ids) -> None:
    zones = json.loads(OUT.read_text(encoding="utf-8"))["zones"] if OUT.exists() else {}
    for k in [k for k in zones if any(k.startswith(create(i).SUS_SET + "/") or k.startswith(create(i).STAC_SET + "/")
                                       for i in ids)]:
        del zones[k]
    for iid in ids:
        zones.update(measure_snr(iid))
    write(zones)
    _reload(ids)
    for iid in ids:
        for k, r in measure_attack_pitch(iid).items():
            zones[k].update(r)
    write(zones)
    _reload(ids)
    offsets: dict = {}
    for iid in ids:
        for k, r in measure(iid, offsets).items():
            zones[k].update(r)
    write(zones)
    _reload(ids)
    for iid in ids:
        measure_morph(iid, zones, offsets)
    write(zones)
    _reload(ids)
    for iid in ids:
        measure_dyn(iid, zones, offsets)
    write(zones)


if __name__ == "__main__":
    main(sys.argv[1:] or IDS)
