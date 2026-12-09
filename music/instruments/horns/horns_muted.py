"""One horn player with a mute: `horn_muted`.

    horn_muted   G2..F5 (43..77)   up to four players, one per note. VSCO 2 CE (CC0), `Brass/F Horn/mute`: the
                                   section's horn player with a mute, 9 recorded notes (A#2..F5), 1 to 3 dynamics.

Played by horns_voice.py: one recording per note, a firm attack made by reading the recording's bloom faster,
timbre by a FIR onto a model of the spectrum at every dynamic and pitch, measured level trims. The section id
`horns` (instrument.py) does not use any of this and is not touched.

The dynamic model is the OPEN horn of TinySOL (Ircam, CC BY 4.0): its harmonic levels at pp, mf and ff on every
semitone. The mute is fitted as a linear filter on that model (one transfer curve for all 17 recordings, one
effort per recording). A dynamic the mute was not recorded at (D5 and F5 have ONE recording each) is the nearest
recording plus the open horn's measured change of spectrum. No TinySOL audio is played by this id: only its
measured harmonic levels are used. README.md has the numbers.

    python music/instruments/horns/horns_muted.py            measure, fit, calibrate levels -> muted_calibration.json
    python music/instruments/horns/horns_muted.py --levels   only the level trims (after an engine change)
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core import SR  # noqa: E402
from core.dsp import mix_into  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.instrument import Instrument  # noqa: E402
from core.paths import library  # noqa: E402

from horns_voice import CTRL, Colour, PrepCfg, Voice, VoiceSpec, assign_desks, link_slurs  # noqa: E402

CAL_PATH = HERE / "muted_calibration.json"
OPEN_LAYERS = {"pp": 0.20, "mf": 0.55, "ff": 0.92}       # where TinySOL's three dynamics sit on d = velocity / 127
MODEL_RANGE = (41, 77)
MUTED_RANGE = (43, 77)

# a horn speaks later than a trumpet (its real short notes are within 5 dB after 25 ms, the trumpet's after 16),
# gets brighter rather than louder at the top, and four players sit wider
MUTED_SPEC = VoiceSpec(level_d=(0.0, 0.236, 0.5, 0.756, 0.945, 1.0), level_db=(-22.7, -15.6, -7.7, 0.0, 3.6, 4.5),
                       t5_firm=0.024, t5_soft=0.075, t5_stac=0.020, release=0.24, stac_fill=0.7, stac_release=0.06,
                       marc_acc_db=4.0, vib_cents=14.0, vib_rate=5.0, slur_xf=0.03, slur_glide=0.045, slur_law=0.8,
                       seats=(0.0, -0.3, 0.3, -0.12), lag=(0.0, 0.007, 0.011, 0.005), detune=(0.0, 2.0, -1.8, 1.2),
                       rr_spread=3, att_soft=0.045)


@lru_cache(maxsize=1)
def calibration() -> dict:
    return json.loads(CAL_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=2)
def colour(name: str = "mute") -> Colour:
    cal = calibration()
    c = cal["colours"][name]
    return Colour(name, library(c["library"]), c["takes"], cal["model"], c["transfer"], keep=0.85,
                  prep=PrepCfg(), max_shift=4.0, dev_scale=c.get("level_timbre", {}).get("dev_scale", 1.0))


class HornMuted(Instrument):
    id = "horn_muted"
    name = "French horn with a mute, up to four players"
    family = "brass"
    unpitched = False
    ranges = {a: MUTED_RANGE for a in ("sustain", "legato", "marcato", "staccato")}
    max_polyphony = 4
    tail = 0.5
    spec = MUTED_SPEC
    trim_id = "horn_muted"

    def __init__(self, **options):
        super().__init__(**options)
        trims = {} if options.get("calibrating") else calibration().get("trims", {}).get(self.trim_id, {})
        self.voice = Voice(self.spec, trims)

    def colour_of(self, e: NoteEvent) -> Colour:
        return colour("mute")

    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    def note_dynamic(self, e: NoteEvent, t0: float, nb: int) -> np.ndarray:
        """d = velocity / 127 * expr, per control block from t0 (s, absolute)."""
        tb = t0 + np.arange(nb) * CTRL / SR - e.start
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.clip(tb, 0.0, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(nb)
        return np.clip(float(e.velocity) / 127.0 * ex, 0.0, 1.0)

    def render_notes(self, notes, n, rng):
        sp = self.spec
        out = np.zeros((n, 2), dtype=np.float64)
        seed0 = int(rng.integers(0, 2 ** 31 - 1))
        pred = link_slurs(notes, self.is_legato)
        succ = [-1] * len(notes)
        for i, p in enumerate(pred):
            if p >= 0:
                succ[p] = i
        desks = assign_desks(notes, pred, self.max_polyphony)
        nd = self.max_polyphony
        # each desk's person: constant through the piece, from the seed
        lag = [sp.lag[k % len(sp.lag)] * float(rng.uniform(0.7, 1.3)) for k in range(nd)]
        det = [sp.detune[k % len(sp.detune)] * float(rng.uniform(0.7, 1.3)) for k in range(nd)]
        gdb = [0.0] + [-float(rng.uniform(0.0, 0.6)) for _ in range(nd - 1)]
        rr: dict = {}
        rr0 = int(rng.integers(0, 3))
        phase_at: dict = {}
        xf = sp.slur_xf
        for i, e in enumerate(notes):
            prng = np.random.default_rng([seed0, i])
            jit = prng.uniform(-1.0, 1.0, size=3)
            art = e.articulation if e.articulation != "legato" else "sustain"
            dk = desks[i]
            col = self.colour_of(e)
            connected = pred[i] >= 0 and pred[i] in phase_at
            followed = succ[i] >= 0 and art != "staccato"
            J_in = int(round(e.start * SR))
            if connected:
                t_on = max(0.0, e.start - 0.5 * xf - 0.002)
            else:
                t_on = max(0.0, e.start + lag[dk] + 0.001 * jit[0] * (1 if dk else 0))
            s_on = int(round(t_on * SR))
            if art == "staccato":
                gate = float(np.clip(sp.stac_fill * e.duration, sp.stac_min, sp.stac_max))
                rel = sp.stac_release
            elif followed:
                J_out = int(round(notes[succ[i]].start * SR))
                gate = (J_out - s_on) / SR + 0.5 * xf + 0.001
                rel = 0.002
            else:
                gate = max(e.end - s_on / SR, 0.02)
                rel = sp.release
            nn = int(np.ceil((gate + rel) * SR))
            nb = nn // CTRL + 2
            d = self.note_dynamic(e, s_on / SR, nb)
            if art == "staccato":
                d = np.full(nb, d[0])
            # round robin: a repeated pitch alternates between the recordings of neighbouring roots (short notes only;
            # a held note always takes its own root, whose level trim is the most finely measured)
            variant = 0
            if art == "staccato":
                key = (round(float(e.pitch)), col.name)
                variant = rr.get(key, rr0)
                rr[key] = variant + 1
            vib = (float(np.clip(e.params.get("vibrato", 0.0), 0.0, 1.5)),
                   float(e.params.get("vibrato_rate", sp.vib_rate)), float(e.params.get("vibrato_delay", sp.vib_delay)))
            buf, s0, info = self.voice.note(
                col, e, d, t_on=s_on / SR, gate=gate, rel=rel, art=art, variant=variant,
                seed=int(prng.integers(0, 2 ** 31 - 1)),
                cents0=det[dk] + 0.5 * jit[1] + float(e.params.get("detune", 0.0)),
                connected={"phase": phase_at[pred[i]], "n": J_in - s_on} if connected else None,
                followed={"n": J_out - s_on, "interval": float(notes[succ[i]].pitch - e.pitch)} if followed else None,
                vib=vib, db=gdb[dk] + 0.25 * jit[2], trim_key=self.trim_key(col, art), desk=dk,
                take=self.options.get("force_take"))
            if followed:
                phase_at[i] = info["phase"]
            mix_into(out, buf, s0)
        return out

    @staticmethod
    def trim_key(col: Colour, art: str) -> str:
        return ("stac:" if art == "staccato" else "sus:") + col.name


INSTRUMENTS = {"horn_muted": lambda **kw: HornMuted(**kw)}


# ------------------------------------------------------------------------------------------------ calibration
D_GRID = [0.06, 0.16, 0.26, 0.36, 0.46, 0.56, 0.66, 0.76, 0.86, 0.94, 1.0]
STAC_D = [0.16, 0.36, 0.56, 0.76, 0.94]
# short notes are levelled as RUNS: a run of staccato notes this long (sounding RUN_GATE of their slot, as in
# music/perform/response.py) reads the held note's loudness at the same velocity on the 400 ms meter
RUN_LENGTH, RUN_GATE, RUN_SECONDS = 0.14, 0.88, 0.75      # five notes: they fill the meter's window
REFERENCE_LUFS = -20.0


def dumps(obj: dict) -> str:
    """JSON with one line per list of numbers or pairs."""
    import re
    text = json.dumps(obj, indent=1)
    text = re.sub(r"\[\s*(-?[\d.eE+-]+(?:,\s*-?[\d.eE+-]+)*)\s*\]",
                  lambda m: "[" + ",".join(v.strip() for v in m.group(1).split(",")) + "]", text)
    return re.sub(r"\],\s+\[", "],[", text)


def measure_sources() -> dict:
    """Every muted recording, the open model (from TinySOL's horn; only its numbers are kept) and the mute fit."""
    import horns_voice_calib as vc
    from core.sfz import parse_sfz
    from core.theory import name_to_midi
    lib_t, lib_v = library("tinysol"), library("vsco2ce")
    open_takes = []
    for p in sorted((lib_t / "Brass" / "Horn" / "ordinario").glob("*.wav")):
        parts = p.stem.split("-")
        key = name_to_midi(parts[2])
        if not (MODEL_RANGE[0] - 2 <= key <= MODEL_RANGE[1]):
            continue
        t = vc.measure_take(p, key)
        t.update({"file": p.relative_to(lib_t).as_posix(), "key": key, "layer": parts[3]})
        open_takes.append(t)
        print(f"open  {p.name:30} bloom {t['bloom'] * 1000:4.0f} ms cents {t['cents']:+5.1f} lk {t['lk']:6.1f} partials {t['valid'].count('1')}")
    model = vc.open_model(open_takes, OPEN_LAYERS, *MODEL_RANGE)
    model["source"] = {"library": "tinysol", "recordings": len(open_takes),
                       "summary": [{"file": Path(t["file"]).name, "key": t["key"], "layer": t["layer"], "lk": t["lk"],
                                    "cents": t["cents"], "bloom": t["bloom"], "centroid_h": t["centroid_h"]} for t in open_takes]}
    om = vc.OpenModel(model)
    takes = []
    for r in parse_sfz(lib_v / "FHornMute.sfz"):
        t = vc.measure_take(r.sample, r.root)
        t.update({"file": r.sample.relative_to(lib_v).as_posix(), "key": int(r.root), "layer": "v" + r.sample.name.split("_v")[1][0]})
        takes.append(t)
    takes.sort(key=lambda t: (t["key"], t["layer"]))
    fit = vc.fit_mute(takes, om)
    for t, f in zip(takes, fit["takes"]):
        t.update({"s": f["s"], "fit_rms_db": f["rms_db"], "fit_level_residual_db": f["level_residual_db"]})
        print(f"mute  {Path(t['file']).name:28} s {t['s']:.2f} fit {f['rms_db']:.1f} dB  bloom {t['bloom'] * 1000:4.0f} ms "
              f"over {t['overshoot_db']:+.0f} cents {t['cents']:+5.1f} lk {t['lk']:6.1f} noise {t['noise_db']:.0f} lr {t['lr_corr']:.2f}")
    # the same player's open horn (the section's recordings), fitted the same way: the mute against ITS open horn
    opn = []
    for r in parse_sfz(lib_v / "FHornSus.sfz"):
        if r.root < 41:
            continue
        t = vc.measure_take(r.sample, r.root)
        t.update({"key": int(r.root), "layer": "v" + r.sample.name.split("_v")[1][0]})
        opn.append(t)
    fo = vc.fit_mute(opn, om)
    return {"model": model,
            "colours": {"mute": {"library": "vsco2ce", "takes": takes,
                                 "transfer": {k: fit[k] for k in ("grid_hz", "transfer_db", "level_const_db")},
                                 "against_open_same_player": {"bands_hz": vc.BANDS_HZ, "rows": vc.direct_comparison(takes, opn)},
                                 "open_same_player": {"transfer_db": fo["transfer_db"], "level_const_db": fo["level_const_db"],
                                                      "efforts": [[t["key"], t["layer"], f["s"]] for t, f in zip(opn, fo["takes"])]}}}}


def level_trims(inst_cls, col_names: list[str], lo: int, hi: int, passes: int = 1) -> dict:
    """Closed loop: for every pitch and every recording that can play it, render held notes over the dynamics
    that recording covers, measure the momentary-max loudness and store what is missing to the level curve;
    the same for short notes, as a run of staccato sixteenths. One pass is exact at the measured points (the level
    is linear in the trim and the render is deterministic); `passes` = 2 measures what is left and adds it."""
    from core.analysis import lufs_momentary_max
    run_step = RUN_LENGTH / RUN_GATE
    run_n = int(np.ceil(RUN_SECONDS / run_step))
    trims: dict = {}
    for col_name in col_names:
        col = colour(col_name)
        for kind in ("sus", "stac"):
            trims[f"{kind}:{col_name}"] = {}
        for _ in range(passes):
            inst = inst_cls(calibrating=True)
            inst.voice.trims = trims
            for pitch in range(lo, hi + 1):
                for kind, variants in (("sus", (0,)), ("stac", (0, 1, 2))):
                    tab = trims[f"{kind}:{col_name}"].setdefault(str(pitch), {})
                    for idx, (d_lo, d_hi) in col.usable(pitch, variants, inst.spec.rr_spread).items():
                        take = col.takes[idx]
                        if kind == "sus":       # an expr may take any recording down to pp: measured from the bottom
                            grid = [d for d in D_GRID if d <= d_hi + 0.11]
                        else:
                            grid = [d for d in STAC_D if d_lo - 0.21 <= d <= d_hi + 0.21]
                        row = tab.get(str(idx), [grid, [0.0] * len(grid)])
                        new = []
                        for d, old in zip(grid, row[1]):
                            vel = float(np.clip(d * 127.0, 1.0, 127.0))
                            target = REFERENCE_LUFS + float(inst.voice.level_db(vel / 127.0))
                            inst.options["force_take"] = take
                            if kind == "sus":
                                y = inst.render([NoteEvent(pitch, 0.0, 1.3, vel, "sustain")], seed=1)
                                got = lufs_momentary_max(y)
                            else:
                                y = inst.render([NoteEvent(pitch, 0.1 + i * run_step, RUN_LENGTH, vel, "staccato")
                                                 for i in range(run_n)], seed=1)
                                got = lufs_momentary_max(y)
                            new.append(round(old + target - got, 2))
                        tab[str(idx)] = [grid, new]
                print(f"  {col_name} {pitch}", end="\r", flush=True)
        print(f"  trims {col_name}: done        ")
    return trims


def measure_coupling(cal: dict) -> None:
    """How much a swell inside a recording changes its timbre (needs the model and the fit in place)."""
    import horns_voice_calib as vc
    for name, c in cal["colours"].items():
        c.pop("level_timbre", None)
    CAL_PATH.write_text(dumps(cal) + "\n", encoding="utf-8", newline="\n")
    calibration.cache_clear()
    colour.cache_clear()
    for name, c in cal["colours"].items():
        c["level_timbre"] = vc.level_timbre_coupling(colour(name))
        print(f"level and timbre inside a recording, {name}: {c['level_timbre']}")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--levels" in argv and CAL_PATH.exists():
        cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    else:
        cal = measure_sources()
    cal["trims"] = {}
    measure_coupling(cal)
    CAL_PATH.write_text(dumps(cal) + "\n", encoding="utf-8", newline="\n")
    calibration.cache_clear()
    colour.cache_clear()
    cal["trims"]["horn_muted"] = level_trims(HornMuted, ["mute"], *MUTED_RANGE)
    CAL_PATH.write_text(dumps(cal) + "\n", encoding="utf-8", newline="\n")
    print("wrote", CAL_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
