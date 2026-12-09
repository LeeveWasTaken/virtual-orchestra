"""Woodwinds of the GRAVELUCK orchestra: flute, oboe, clarinet, bassoon (each a2 = two players), for the
finale of Beethoven 5 a piccolo and a contrabassoon (one player each; sounding pitch: an octave above / below written),
and since v7 a bass clarinet and an English horn (one player each; sounding pitch).

Sources: VSCO 2 CE (Versilian Studios, CC0) - non-vibrato sustains and staccatos under Woodwinds/,
mapped through the library's own SFZ files, every sample re-tuned and loudness-normalised from
calibration.json (woodwinds_calib.py measures it). The engine (woodwinds_engine.py) adds the playing:
monophonic lines, true legato transitions, synthetic vibrato, layer crossfades with a brightness tilt.
Piccolo: the library's ten recordings where they really sound (its SFZ maps them an octave too low), their recorded
vibrato removed. Contrabassoon: no recording exists; it is the bassoon's recording of the same fingering at half speed.
Bass clarinet: University of Iowa Musical Instrument Samples (free for any use), 46 notes Db2-Bb5 recorded at ff only;
every softer dynamic is MADE from the ff recording by a measured model of how a clarinet's harmonics and attack change
with its level (woodwinds_dynmodel.py, dyn_model.json), and the short notes are the sustains' attacks.
English horn: DERIVED, no recording exists: the oboe's recording of the same fingering at 2/3 of its speed (a fifth
lower, pitch and formants together).

    from core.registry import create
    fl = create("flute")
    audio = fl.render([NoteEvent(74, 0.0, 1.2, 90, "legato"), NoteEvent(76, 1.2, 1.2, 90, "legato")])

Articulations: sustain, legato, staccato. Params (NoteEvent.params):
    vib     vibrato amount 0..1.5 (default: flute 1, oboe 0.9, piccolo 0.8, bassoon 0.7, English horn 0.6; clarinet,
            bass clarinet and contrabassoon 0 = straight tone). Vibrato depth also follows the dynamic (none below ~vel 35, full from ~vel 80) and note
            length (fast notes carry little), and blooms ~0.2 s after a tongued onset.
    attack  seconds: a breath ("niente") entry - no tongue, the tone fades in over this time.
    detune  cents.
    legato  True = same as articulation "legato".
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from woodwinds_calib import set_regions  # noqa: E402
from woodwinds_engine import Vibrato, WArt, WindInstrument, WZone  # noqa: E402
from woodwinds_timbre import dyn_tables, normalise, swap_inverted_layers  # noqa: E402

CAL = _HERE / "calibration.json"
LEVEL_CAL = _HERE / "level_calibration.json"      # measured level residual per take (flute, oboe; woodwinds_levelcal.py)
SWAPPED: dict = {}        # set -> keys whose soft/loud takes were swapped (brighter take = loud layer)
ATTACK_TAKE_DB = 7.0      # a sustain's attack cut to a staccato: its 0.4 s loudness is this far under the steady tone's
                          # (measured 5.4-8.2 dB on the piccolo; level_calibration.json holds each take's remainder)


@lru_cache(maxsize=None)
def _cal() -> dict:
    return json.loads(CAL.read_text(encoding="utf-8"))["samples"]


@lru_cache(maxsize=None)
def _level_cal() -> dict:
    if not LEVEL_CAL.exists():
        return {}
    return json.loads(LEVEL_CAL.read_text(encoding="utf-8"))["zones"]


@lru_cache(maxsize=None)
def zones(set_name: str, kind: str, lo_ext: float | None = None, hi_ext: float | None = None,
          timbre_sep: float = 0.0, dyn: bool = False, transpose: float = 0.0, attacks_of: str = "",
          attack_body: float = 0.0, attacks_lo: float = 0.0, attack_after: float = 0.0,
          attack_spread: float = 0.0, stac_lead: float = 0.0, attack_local_pitch: bool = False,
          attack_periods: float = 0.0) -> tuple:
    """Zones of one sample set from its SFZ mapping + calibration (measured root, onset, sustain window,
    loudness, harmonic spectrum). Layers sit at the centre of the SFZ velocity range. The outermost zones
    are stretched to lo_ext / hi_ext (the instrument's enforced range). timbre_sep > 0: timbre
    normalisation (woodwinds_timbre.normalise: smooth brightness across keys and takes, loud at least
    timbre_sep x brighter than soft). dyn (flute, oboe, piccolo, contrabassoon): + the dynamic tables
    (woodwinds_timbre.dyn_tables) and the measured level residual of every take (level_calibration.json).
    transpose (contrabassoon: -12): the zones' KEYS are moved by this many semitones, the files keep their pitch,
    so every note is the recording of the same fingering played at 2 ** (transpose / 12) of its speed; onset
    offsets are kept in sounding time. attacks_of (piccolo staccato): the name of a sustain set whose tongued
    attacks serve as a second staccato take per key (the first attack_body s of the tone, then the staccato's
    tail), mapped between the midpoints of that set's recordings, from attacks_lo up; with them lo_ext / hi_ext
    stretch nothing (the attack takes are the outermost zones). Bass clarinet (v7; its staccato set has no files, the
    attacks are all there is): attack_after > 0 lets the tone body last at least that long after the take has
    reached its level (its attacks take 10-250 ms), attack_spread widens every take's keys by that many semitones
    (a recording per semitone: each pitch then has its own attack and both neighbours' to alternate);
    attack_local_pitch tunes an attack take by the pitch curve over the part it plays, not by the whole sustain's
    (a neighbour's attack on G5 read 5.9 cents flat), and by what a render of it still misses (level_calibration.json:
    "cents", woodwinds_levelcal.measure_attack_pitch); attack_periods makes the tone body at least that many periods
    long (in the first 0.1 s of a low clarinet note the partials have not locked: on F2 the fundamental reads +12
    cents and the third harmonic -30, both -6 once the tone stands; 0.11 s of that has no one pitch).
    stac_lead (v7, s of sound): a short note enters its recording at most this long before the take is within 3 dB
    of its level, so every short note has spoken by then (a third of the oboe's staccatos peak over 0.1 s after
    their start, 0.15 s at 2/3 speed: in a run of sixteenths the next note cut them before)."""
    cal = _cal()
    out, harm = [], {}
    speed = 2.0 ** (transpose / 12.0)             # file seconds per sounding second
    # the onsets (t20) are measured in 10 ms frames of the file: at half speed that is 20 ms of sound, so a
    # transposed zone starts later by the difference (measured: staccato onsets 6-28 ms -> see README v6)
    late = 0.01 * (1.0 - speed) if transpose else 0.0
    for r in set_regions(set_name):
        c = cal[f"{set_name}/{r.sample.name}"]
        root = r.root_pitch + c.get("cents_flat", c["cents"]) / 100.0
        layer = round(((r.lovel + r.hivel) / 2.0) / 127.0, 4)
        rr = 1 if float(r.opcodes.get("lorand", 0.0)) >= 0.5 else 0
        if kind == "sus":
            t20, t3 = c["t20_s"], c["t3_s"]
            start, fade = max(0.0, t20 - 0.015 * speed + late), 0.004
            if t3 - t20 > 0.10 * speed:  # a slow swell-in: start 100 ms before full level (timing)
                start, fade = t3 - 0.10 * speed, 0.012
            vc = c.get("vcurve")
            z = WZone(path=r.sample, root=root, lokey=r.lokey + transpose, hikey=r.hikey + transpose, layer=layer,
                      gain_db=-c["lufs_early"], rr=rr, start=start,
                      entry=float(np.clip(t3 + 0.1, t20 + 0.18, t20 + 0.7)),
                      sus_end=max(t20 + 1.5, c["sus_end_s"] - 0.35), length=c["len_s"], name=r.sample.name,
                      nominal=r.root_pitch + transpose, attack_fade=fade)
            if vc:
                z.vcurve = np.stack([np.arange(len(vc)) * 0.01, np.asarray(vc, dtype=float) - c["cents"]], axis=1)
            if transpose:        # the level flattening starts as long after the attack, in sounding time, as elsewhere
                z.flat_from = float(np.clip(t3 + 0.1 * speed, t20 + 0.18 * speed, t20 + 0.7 * speed))
        else:
            pc = np.asarray(c.get("pcurve") or [], dtype=float)
            z = WZone(path=r.sample, root=root, lokey=r.lokey + transpose, hikey=r.hikey + transpose, layer=layer,
                      gain_db=-c["lufs_mmax"], rr=rr, start=max(0.0, c["t20_s"] - 0.012 * speed + late),
                      entry=c["t20_s"], sus_end=c["len_s"], length=c["len_s"], name=r.sample.name,
                      nominal=r.root_pitch + transpose, pcurve=pc if len(pc) >= 2 else None, pc_mean=c["cents"],
                      tail_from=c.get("body_end_s", 0.0))
            if stac_lead and c["t3_s"] - stac_lead * speed > z.start:
                z.start, z.attack_fade = c["t3_s"] - stac_lead * speed, 0.008
        z.trans = transpose
        out.append(z)
        harm[z.name] = c.get("harm_db")
    if attacks_of:
        rs = sorted(set_regions(attacks_of), key=lambda r: r.root_pitch)
        for i, r in enumerate(rs):
            c = cal[f"{attacks_of}/{r.sample.name}"]
            lok = attacks_lo if i == 0 else float(np.floor(0.5 * (rs[i - 1].root_pitch + r.root_pitch)) + 1)
            hik = 127.0 if i == len(rs) - 1 else float(np.floor(0.5 * (r.root_pitch + rs[i + 1].root_pitch)))
            if attack_spread:
                lok, hik = (lok if i == 0 else lok - attack_spread), (hik if i == len(rs) - 1 else hik + attack_spread)
            vc = np.asarray(c.get("vcurve") or [], dtype=float)
            t20 = c["t20_s"]
            body_end = t20 + attack_body
            if attack_after:
                body_end = max(body_end, c["t3_s"] + attack_after)
            if attack_periods:        # a low short note lasts at least this many periods (bass clarinet)
                a0 = max(t20 - 0.012, c["t3_s"] - stac_lead) if stac_lead else t20 - 0.012
                body_end = max(body_end, a0 + attack_periods / (440.0 * 2.0 ** ((r.root_pitch - 69.0) / 12.0)))
            pcm = c["cents"]
            if attack_local_pitch and len(vc) >= 2:        # the pitch of the part that is played
                a0 = max(t20, c["t3_s"] - stac_lead) if stac_lead else t20
                pcm = float(np.mean(vc[int(round(a0 * 100)): int(round(body_end * 100)) + 1]))
            z = WZone(path=r.sample, root=r.root_pitch + pcm / 100.0, lokey=lok, hikey=hik,
                      layer=round(((r.lovel + r.hivel) / 2.0) / 127.0, 4), gain_db=-c["lufs_early"] + ATTACK_TAKE_DB, rr=1,
                      start=max(0.0, t20 - 0.012), entry=t20, sus_end=c["len_s"], length=c["len_s"],
                      name=r.sample.name, nominal=r.root_pitch,
                      pcurve=np.stack([np.arange(len(vc)) * 0.01, vc], axis=1) if len(vc) >= 2 else None,
                      pc_mean=pcm, tail_from=body_end)
            if stac_lead and c["t3_s"] - stac_lead > z.start:
                z.start, z.attack_fade = c["t3_s"] - stac_lead, 0.008
            out.append(z)
            harm[z.name] = c.get("harm_db")
    if lo_ext is not None:
        m = min(z.lokey for z in out)
        for z in out:
            if z.lokey == m:
                z.lokey = min(z.lokey, lo_ext)
    if hi_ext is not None:
        m = max(z.hikey for z in out)
        for z in out:
            if z.hikey == m:
                z.hikey = max(z.hikey, hi_ext)
    if timbre_sep > 0:
        if kind == "sus":
            SWAPPED[set_name] = swap_inverted_layers(out, harm)
        normalise(out, harm, timbre_sep)
        if dyn:
            dyn_tables(out, harm)
            lc = _level_cal()
            for z in out:
                r = lc.get(f"{set_name}/{z.name}")
                if r and "snr" in r:
                    z.snr = np.asarray(r["snr"], dtype=float)
                if r and "cents" in r:        # an attack take's measured pitch remainder (bass clarinet)
                    z.root += float(r["cents"]) / 100.0
                if r and "p" in r:
                    z.lr_p, z.lr_db = np.asarray(r["p"], dtype=float), np.asarray(r["db"], dtype=float)
                    if "att" in r:
                        z.ar_db = np.asarray(r["att"], dtype=float)
                    if "up_h" in r:
                        z.mr = {k: np.asarray(r[k], dtype=float) for k in ("up_h", "up", "dn_h", "dn", "aup_h", "aup",
                                                                             "adn_h", "adn") if k in r}
                    if "dyn" in r:      # bass clarinet: the made dynamics, measured (woodwinds_levelcal.measure_dyn)
                        z.dy_d = np.asarray(r["dyn_d"], dtype=float)
                        z.dy_db = np.asarray(r["dyn"], dtype=float)
    return tuple(out)


class _Wind(WindInstrument):
    SUS_SET = ""
    STAC_SET = ""
    sus_kw: dict = {}
    stac_kw: dict = {}
    timbre_sep = 1.2              # loud layer at least this many times the harmonic centroid of soft

    transpose = 0.0               # contrabassoon: -12 (zones())
    stac_zone_kw: dict = {}       # piccolo: the sustains' attacks as second staccato takes (zones())

    def __init__(self, **options):
        super().__init__(**options)
        lo, hi = self.ranges["sustain"]
        slo, shi = self.ranges["staccato"]
        dk = (True,) if self.dyn_cal else ()       # clarinet, bassoon: the v4 call, unchanged
        tk = dict(transpose=self.transpose) if self.transpose else {}
        sus = WArt(zones=list(zones(self.SUS_SET, "sus", lo, hi, self.timbre_sep, *dk, **tk)), kind="sus", **self.sus_kw)
        stac = WArt(zones=list(zones(self.STAC_SET, "stac", slo, shi, self.timbre_sep, *dk, **tk, **self.stac_zone_kw)),
                    kind="stac", **self.stac_kw)
        self.arts = {"sustain": sus, "legato": sus, "staccato": stac}


class Flute(_Wind):
    id = "flute"
    name = "Flute a2 (VSCO 2 CE non-vibrato + staccato)"
    ranges = {"sustain": (60, 96), "legato": (60, 96), "staccato": (65, 96)}
    SUS_SET, STAC_SET = "flute_nv", "flute_stac"
    dyn_cal = True
    flatten = 1.0                 # v5: the recordings' slow drift fully removed (0.8 left a take's loudness depending on
                                  # the note length: a 1.2 s note 0.9 dB under a 2 s one, README v5)
    vibrato = Vibrato(amount=1.0, rate=5.2, depth=((60, 5.5), (69, 9.5), (81, 11.5), (88, 10.0), (96, 7.0)),
                      am_db=2.0, bright_db=1.5, delay=0.2, ramp=0.45)
    register_db = ((60, -2.5), (67, -1.0), (74, 0.0), (96, 1.0))
    timbre_sep = 1.15
    # v5: 26 -> 28 dB: with the tilt loudness-compensated, velocity alone sets the loudness (vel 30 -> 120: 17.7 dB)
    sus_kw = dict(dyn_range_db=28.0, gain_db=-21.0, tilt_db=6.0)
    stac_kw = dict(dyn_range_db=28.0, gain_db=-21.0, max_len=0.75)


class Oboe(_Wind):
    id = "oboe"
    name = "Oboe a2 (VSCO 2 CE non-vibrato + staccato)"
    ranges = {"sustain": (58, 89), "legato": (58, 89), "staccato": (58, 89)}
    SUS_SET, STAC_SET = "oboe_nv", "oboe_stac"
    dyn_cal = True
    flatten = 1.0                 # v5: the recordings' slow drift fully removed (0.8 left a take's loudness depending on
                                  # the note length: a 1.2 s note 0.9 dB under a 2 s one, README v5)
    vibrato = Vibrato(amount=0.9, rate=4.8, depth=((58, 4.0), (70, 5.3), (82, 8.5), (89, 7.5)),
                      am_db=1.6, bright_db=1.2, delay=0.25, ramp=0.5)
    register_db = ((58, 0.5), (74, 0.0), (89, -0.5))
    timbre_sep = 1.2
    # v5: 24 -> 27 dB: with the tilt loudness-compensated, velocity alone sets the loudness (vel 30 -> 120: 17 dB)
    sus_kw = dict(dyn_range_db=27.0, gain_db=-21.0)
    stac_kw = dict(dyn_range_db=27.0, gain_db=-21.1, max_len=0.8)


class Clarinet(_Wind):
    id = "clarinet"
    name = "Clarinet in Bb a2 (VSCO 2 CE sustain + staccato), sounding pitch"
    ranges = {"sustain": (50, 91), "legato": (50, 91), "staccato": (50, 91)}
    SUS_SET, STAC_SET = "clar_sus", "clar_stac"
    rr_colour_tol = 1.3           # the clarinet's takes differ more; 1.3 still never crosses the break
    vibrato = Vibrato(amount=0.0, rate=5.0, depth=((50, 4.0), (91, 6.0)), am_db=0.8, bright_db=0.6,
                      delay=0.3, ramp=0.6)
    register_db = ((50, 0.5), (64, 0.0), (67, -1.0), (70, -1.0), (72, 0.0), (91, 0.5))
    timbre_sep = 1.35
    sus_kw = dict(dyn_range_db=30.0, gain_db=-20.8)
    stac_kw = dict(dyn_range_db=30.0, gain_db=-22.0, max_len=0.7)


class Bassoon(_Wind):
    id = "bassoon"
    name = "Bassoon a2 (VSCO 2 CE non-vibrato + staccato)"
    ranges = {"sustain": (34, 76), "legato": (34, 76), "staccato": (34, 74)}
    SUS_SET, STAC_SET = "bsn_sus", "bsn_stac"
    vibrato = Vibrato(amount=0.7, rate=5.5, depth=((34, 2.0), (48, 2.2), (60, 4.5), (69, 7.0), (76, 7.0)),
                      am_db=1.0, bright_db=0.8, delay=0.3, ramp=0.55)
    register_db = ((34, 0.5), (60, 0.0), (76, -1.5))
    timbre_sep = 1.15
    sus_kw = dict(dyn_range_db=26.0, gain_db=-20.6)
    stac_kw = dict(dyn_range_db=26.0, gain_db=-21.6, max_len=0.8)


class Piccolo(_Wind):
    """One player. VSCO 2 CE's piccolo: five sustains (G5 C6 G6 C7 G7, recorded with vibrato) and five staccatos
    (Bb5 G6 Bb6 G7 Bb7), one dynamic and one take each; the SFZ maps them an octave too low (woodwinds_calib)."""
    id = "piccolo"
    name = "Piccolo (VSCO 2 CE sustain + staccato), sounding pitch: an octave above written"
    max_polyphony = 1
    ranges = {"sustain": (74, 108), "legato": (74, 108), "staccato": (74, 108)}
    SUS_SET, STAC_SET = "picc_sus", "picc_stac"
    dyn_cal = True
    flatten = 1.0
    flatten_am = 1.0              # the recorded vibrato's level modulation goes with its pitch (devibrato)
    rr_reach = 6.0                # recordings lie 5 or 7 semitones apart: the nearer neighbour is the second take
    # depth, rate and AM: the vibrato of these same recordings, measured before it is removed (calibration.json:
    # 15.0 / 10.6 / 4.6 / 5.4 / 3.7 cents at 5.5 / 5.6 / 5.3 / 5.2 / 5.2 Hz, AM 1.1-3.5 dB)
    vibrato = Vibrato(amount=0.8, rate=5.4, depth=((74, 14.0), (79, 14.0), (84, 10.5), (91, 5.0), (96, 5.4),
                                                  (103, 3.7), (108, 3.5)),
                      am_db=1.6, bright_db=1.0, delay=0.18, ramp=0.4)
    register_db = ((74, -2.0), (81, -0.5), (86, 0.0), (108, 0.5))    # the bottom octave is the weak one, as on the flute
    timbre_sep = 1.15
    sus_kw = dict(dyn_range_db=28.0, gain_db=-20.2, tilt_db=6.0)
    # the recorded staccatos fall 20 dB in 0.12-0.22 s and 40 dB in 0.14-0.26 s; a sustain's attack is cut to the
    # same shape: 85 ms of tone, then the tail (tau 22 ms)
    stac_kw = dict(dyn_range_db=28.0, gain_db=-21.0, max_len=0.6, tail_tau=0.022)
    # the recorded staccatos keep the SFZ's keys (Bb5-Bb7, each within 4 semitones of its recording); the attack
    # takes cover the whole range, so D5-A5 and B7-C8 have the attack take alone
    stac_zone_kw = dict(attacks_of="picc_sus", attack_body=0.085, attacks_lo=74.0)

    def _stac_pool(self, zs, lv, pitch):
        """Every take whose keys hold the pitch: the recorded staccato, then the sustain's attack (two takes per
        key from ten recordings)."""
        pool = [z for z in zs if round(z.layer, 4) == lv and z.covers(pitch)]
        return sorted(pool, key=lambda z: (z.rr, abs(z.nominal - pitch))) or super()._stac_pool(zs, lv, pitch)


class Contrabassoon(_Wind):
    """One player. Neither library has a contrabassoon: every note is the BASSOON's recording of the same fingering
    (the note an octave higher) at half speed, so pitch, formants, attack and noise all move down an octave together."""
    id = "contrabassoon"
    name = "Contrabassoon (derived: VSCO 2 CE bassoon at half speed), sounding pitch: an octave below written"
    max_polyphony = 1
    ranges = {"sustain": (22, 58), "legato": (22, 58), "staccato": (22, 58)}
    SUS_SET, STAC_SET = "cbsn_sus", "cbsn_stac"
    transpose = -12.0
    dyn_cal = True
    flatten = 1.0
    flatten_am, am_win = 1.0, 0.1         # the soft takes' unsteady start (engine: flatten_am)
    vibrato = Vibrato(amount=0.0, rate=5.2, depth=((22, 2.0), (46, 2.5), (58, 4.0)), am_db=0.8, bright_db=0.6,
                      delay=0.35, ramp=0.6)
    register_db = ((22, 0.5), (48, 0.0), (58, -1.0))                 # the bassoon's balance, an octave down
    timbre_sep = 1.15
    sus_kw = dict(dyn_range_db=27.0, gain_db=-21.0)
    stac_kw = dict(dyn_range_db=27.0, gain_db=-21.0, max_len=0.8, stac_body=0.22)


class _Solo(_Wind):
    """One exposed player (bass clarinet, English horn; v7): a tongued note plays its KEY'S OWN take, and only a
    repetition of the pitch just played moves on (own, lower neighbour, own, upper neighbour). The older instruments
    start that cycle at a random place, so in a tongued line a note played once may be a neighbouring key's recording:
    measured on the English horn at velocity 40, neighbouring keys then differed by up to x1.56 in harmonic centroid
    (the oboe's F4 and Bb4 soft takes, a third harmonic 10 dB over the fundamental against a fundamental on top,
    taking each other's keys); with the own take first x1.36, at the boundary of those two takes (README v7)."""
    max_polyphony = 1
    loop_whole_bucket = True      # a long note's loop does not depend on which note was rendered before it (engine)

    def _pick_rr(self, zs, layer, pitch, art, rr_state: dict, draw: float, keep=None):
        vs = self.variants(zs, layer, pitch, art)
        if keep is not None:
            vs = vs[:1] + [v for v in vs[1:] if keep(v)]
        if rr_state.get("solo_note") != draw:            # once per note (a note may ask for two layers)
            same = rr_state.get("solo_pitch") == round(pitch, 2)
            rr_state["solo_idx"] = rr_state.get("solo_idx", 0) + 1 if same else 0
            rr_state["solo_note"], rr_state["solo_pitch"] = draw, round(pitch, 2)
        idx = rr_state["solo_idx"]
        if len(vs) >= 3:
            return vs[[0, 1, 0, 2][idx % 4]]
        return vs[idx % len(vs)]


class BassClarinet(_Solo):
    """One player. University of Iowa Musical Instrument Samples: 46 single notes, Db2-Bb5, every semitone, recorded
    at ff ONLY in an anechoic room (one microphone in both channels), each two seconds long. What the library does
    not have is made here:

      softer dynamics   one zero-phase EQ per note, following a measured model of how a clarinet's harmonics change
                        with its level (woodwinds_dynmodel: TinySOL's B flat clarinet at pp / mf / ff, taken by
                        harmonic number at the same fingering, an octave up). x dB under the recording's ff on the
                        instrument's own loudness curve sounds like a clarinet x dB under its ff. The EQ is smooth
                        over frequency (no narrow bands: at 58-140 Hz they cannot be resolved), so the breath between
                        the harmonics falls with them. Velocity alone sets the loudness: the EQ's loss is compensated
                        from the harmonic model, the remainder measured per take, semitone and dynamic
                        (woodwinds_levelcal.measure_dyn).
      soft attacks      a tongued note fades in over the extra time a soft clarinet attack takes (measured on the
                        same reference: 30 / 45 / 85 ms from -20 to -3 dB at ff / mf / pp).
      short notes       the sustains' tongued attacks, entered at most 50 ms before the take has spoken: 0.11 s of
                        tone, then a tail of 30 ms. Each pitch alternates its own attack and both neighbours'.
      steady pitch      the takes drift by 1-14 cents over their two seconds: removed when a take is loaded
                        (devibrato), and every take is played at its measured pitch (the files are up to 40 cents flat).
      even colour       a take is put on the mean harmonic envelope of its key and two neighbours on each side
                        (1-2-3-2-1, at most +-8 dB): one microphone in an anechoic room hears every fingering's own
                        radiation.
      Bb1, B1, C2       the Db2 recording, 1-3 semitones down (the notes of the low-C instrument)."""
    id = "bass_clarinet"
    name = ("Bass clarinet in Bb (University of Iowa MIS, recorded at ff only; softer dynamics and short notes made "
            "from it), sounding pitch")
    ranges = {"sustain": (34, 82), "legato": (34, 82), "staccato": (34, 82)}
    SUS_SET, STAC_SET = "bcl_sus", "bcl_att"
    dyn_cal = True
    soft_attack = True
    flatten = 1.0
    rr_reach = 2.0                # a recording on every semitone: the neighbours are the round robins
    vibrato = Vibrato(amount=0.0, rate=5.0, depth=((34, 3.0), (58, 4.0), (82, 5.5)), am_db=0.8, bright_db=0.6,
                      delay=0.3, ramp=0.6)
    register_db = ((34, 0.0), (82, 0.0))
    timbre_sep = 1.2
    # 32 dB per unit of d (the clarinet: 30): velocity 20 -> 127 spans 24 dB, so velocity 64 lies 11 dB under the
    # recording's ff (the reference's mf: 12) and velocity 20 lies 22 dB under it (its pp: 27). tilt_db 0: the colour
    # of the dynamics comes from the model, not from the shelf
    sus_kw = dict(dyn_range_db=32.0, gain_db=-20.2, tilt_db=0.0)
    # short notes 2.8 dB down: a made short note is 0.11 s of level tone, and with the sustain's gain its loudest
    # 100 ms stood 4.3 dB OVER a held note of the same velocity in a run (the English horn's: 1.0 dB over)
    stac_kw = dict(dyn_range_db=32.0, gain_db=-23.0, tilt_db=0.0, max_len=0.6, tail_tau=0.03)
    # a short note: the take's attack from 50 ms before it has spoken (the recorded attacks take 10-250 ms: a third
    # of them would be cut by the next sixteenth before they sound), 0.11 s of tone at least and 60 ms after that
    # point and 16 periods (0.11 s from D3 up, 0.18 s at F2, 0.23 s at Db2), then the tail
    stac_zone_kw = dict(attacks_of="bcl_sus", attack_body=0.11, attacks_lo=34.0, attack_after=0.06, attack_spread=1.0,
                        stac_lead=0.05, attack_local_pitch=True, attack_periods=16.0)
    D_REF = round(117.0 / 127.0, 4)       # the dynamic the recordings stand for (ff); above it nothing changes
    DYN_KEY = 12.0                # the note p shares its fingering with the B flat clarinet's p + 12
    X_MAX = 30.0                  # dB under ff where the model ends
    X_STEP = 2.0                  # dB between the EQs a moving dynamic (expr) is mixed from
    STAC_ATTACK = 0.5             # a short note's fade-in: this share of a held note's extra time, 40 ms at most
    ATTACK_FLOOR = 0.25           # a held note's slowed attack starts 12 dB down (from ATTACK_X dB under ff; less above)
    ATTACK_X = 12.0
    ATTACK_K = 2.3                # and rises over this many times the reference's attack time at that level

    def __init__(self, **options):
        super().__init__(**options)
        self._dyn_cache: dict = {}
        self._tab_cache: dict = {"sus": {}, "stac": {}}

    def _morph_tab(self, z, art, zs, lv, nb, pitch):
        """The engine caches a take's colour table by its file name. Here a sustain take and the short-note take made
        of its attack ARE one file and have different tables (the sustain is put on the mean of five keys, the short
        note is left as it is): one cache per articulation kind, or whichever was played first would serve both and
        the same notes would render differently after different notes (measured before the fix: the same phrases'
        slurred-neighbour colour step read 1.121 in one process and 1.091 in another)."""
        shared, self._ext_cache = self._ext_cache, self._tab_cache[art.kind]
        try:
            return super()._morph_tab(z, art, zs, lv, nb, pitch)
        finally:
            self._ext_cache = shared

    def describe(self) -> dict:
        d = super().describe()
        d["source"] = "University of Iowa Musical Instrument Samples (free for any use): 46 notes Db2-Bb5, ff only"
        d["made"] = ("recorded at ff only: softer dynamics are made by a measured model of a clarinet's dynamics, "
                     "staccato from the sustains' attacks; Bb1-C2 are the Db2 recording shifted down 1-3 semitones")
        return d

    def _x(self, d, art):
        """dB under the recording's dynamic, on this articulation's loudness curve."""
        return np.clip(self.dyn_db(self.D_REF, art) - self.dyn_db(d, art), 0.0, self.X_MAX)

    def _attack_time(self, d0: float, art) -> float:
        """A short note's fade-in from nothing: a share of the extra time a held note's attack takes, 40 ms at most."""
        from woodwinds_dynmodel import load
        m = load()
        t = (m.attack(float(self._x(d0, art))) - m.attack(0.0)) / 0.43      # a raised cosine: -20 -> -3 dB in 0.43 T
        return min(t * self.STAC_ATTACK, 0.04)

    def _soften_attack(self, env, d0: float, art) -> None:
        """A held note's attack, slowed as a soft clarinet attack is slower (measured on the reference: 30 / 45 /
        85 ms from -20 to -3 dB at ff / mf / pp): the envelope starts up to 12 dB down and rises over T. A fade
        from nothing does not do it: it holds the -20 dB point back more than the -3 dB point and the attack reads
        SHORTER (measured: 40 / 35 / 40 ms at velocity 30 / 64 / 117, README v7)."""
        from woodwinds_dynmodel import load
        from core import SR
        from core.dsp import raised_cosine
        m = load()
        x = float(self._x(d0, art))
        floor = 1.0 - (1.0 - self.ATTACK_FLOOR) * min(x / self.ATTACK_X, 1.0)
        k = min(len(env), int(self.ATTACK_K * m.attack(x) * SR))
        if k > 1 and floor < 1.0:
            env[:k] *= floor + (1.0 - floor) * raised_cosine(k, True)

    def _layer_env(self, art, zs, layer: float, pitch: float) -> list:
        """The colour a sustain take is put on: the mean envelope of the played key and two neighbours on each side
        (weights 1-2-3-2-1)."""
        if art.kind != "sus":
            return super()._layer_env(art, zs, layer, pitch)
        ks = sorted({c.nominal for c in art.zones})
        k0 = min(ks, key=lambda k: (abs(k - pitch), k))
        return [([c for c in art.zones if c.nominal == k], w)
                for k, w in ((k0, 3.0), (k0 - 1, 2.0), (k0 + 1, 2.0), (k0 - 2, 1.0), (k0 + 2, 1.0)) if k in ks]

    def _stac_pool(self, zs, lv, pitch):
        """The key's own attack, then its neighbours' (three takes to alternate; two at the ends of the range)."""
        pool = [z for z in zs if round(z.layer, 4) == lv and z.covers(pitch)]
        return sorted(pool, key=lambda z: (abs(z.nominal - pitch), z.nominal)) or super()._stac_pool(zs, lv, pitch)

    def _dresid(self, z, pitch: float, d: np.ndarray) -> np.ndarray:
        """Measured level residual (dB) of take z at `pitch` for the dynamics d (0 at the recording's own)."""
        if z.dy_d is None or z.dy_db is None or z.lr_p is None:
            return np.zeros_like(d)
        r = [float(np.interp(pitch, z.lr_p, row)) for row in z.dy_db]
        return np.interp(d, np.append(z.dy_d, z.layer), np.append(r, 0.0))

    def _dyn_eq(self, z, art, zs, lv: float, pitch: float, x: float):
        """(zero-phase EQ kernel, loudness compensation in dB) that makes take z, played at `pitch`, sound x dB under
        the recording's dynamic: per harmonic number the model's change of a clarinet's spectrum, plus the base
        colour (_layer_env), as ONE smooth gain curve over frequency."""
        key = (z.name, art.kind, round(float(pitch), 3), round(float(x), 3))
        hit = self._dyn_cache.get(key)
        if hit is None:
            from woodwinds_dynmodel import load
            from woodwinds_timbre import hz, kweight_power, shelf_fc, shelf_power
            from core import SR
            tab = self._morph_tab(z, art, zs, lv, None, pitch)
            f0 = float(hz(pitch))
            K = len(tab["f"])
            kap = np.arange(1, K + 1, dtype=float)
            mdl = load()
            ck = tab["cB"] + mdl.delta(pitch + self.DYN_KEY, kap, x)
            e = z.hdb[:K] + 10 * np.log10(shelf_power(tab["f"], shelf_fc(f0), z.timbre(pitch)[0]))
            pw = 10 ** (e / 10) * kweight_power(tab["f"])
            comp = float(-10 * np.log10((pw * 10 ** (ck / 10)).sum() / pw.sum()))
            nf, n = 16384, 4095
            kq = np.maximum(np.fft.rfftfreq(nf, 1 / SR) / f0, 1.0)
            db = np.interp(kq, kap, tab["cB"]) + mdl.delta(pitch + self.DYN_KEY, kq, x)
            h = np.roll(np.fft.irfft(10 ** (db / 20), nf), n // 2)[:n] * np.hanning(n)
            if len(self._dyn_cache) > 600:
                self._dyn_cache.clear()
            hit = self._dyn_cache[key] = (h, comp)
        return hit

    def _morph(self, y, z, zs, lv, levels, d, pitch, art, t_idx):
        """Replaces the layer morph of the flute and oboe (there is one layer): the take's colour for the dynamic d.
        A steady note: one EQ. A moving dynamic (expr): EQs X_STEP dB apart, mixed along the curve (they are
        zero-phase EQs of one recording, so the mix is itself an EQ: no comb, no beating)."""
        from scipy import signal
        x = self._x(d, art)
        self._att_morph = np.zeros_like(d)
        if t_idx is None or float(x.max() - x.min()) < 0.05:
            h, c = self._dyn_eq(z, art, zs, lv, pitch, float(np.mean(x)))
            out = signal.fftconvolve(y, h[:, None], mode="same", axes=0)
            comp = np.full_like(d, c)
        else:
            xs = np.arange(np.floor(x.min() / self.X_STEP), np.ceil(x.max() / self.X_STEP) + 1) * self.X_STEP
            xa = np.interp(np.arange(len(y)), t_idx, x)
            out = np.zeros_like(y)
            cs = []
            for xj in xs:
                h, c = self._dyn_eq(z, art, zs, lv, pitch, float(xj))
                cs.append(c)
                w = np.clip(1.0 - np.abs(xa - xj) / self.X_STEP, 0.0, 1.0)
                if w.max() > 0:
                    out += signal.fftconvolve(y, h[:, None], mode="same", axes=0) * w[:, None]
            comp = np.interp(x, xs, cs)
        return out, comp + self._dresid(z, pitch, d)


class EnglishHorn(_Solo):
    """One player. DERIVED: no free recording of a cor anglais with a usable licence exists. Every note is the OBOE's
    recording of the same fingering (the note a fifth higher) at 2/3 of its speed, so pitch, formants, attack and
    noise all move down a fifth together: a cor anglais is a larger oboe (with a bulb bell, which this cannot give)."""
    id = "english_horn"
    name = "English horn (derived: VSCO 2 CE oboe at 2/3 speed, a fifth lower), sounding pitch: a fifth below written"
    ranges = {"sustain": (52, 82), "legato": (52, 82), "staccato": (52, 82)}
    SUS_SET, STAC_SET = "eh_sus", "eh_stac"
    transpose = -7.0
    dyn_cal = True
    flatten = 1.0
    # the attack normalisation lasts as long as the oboe's does in the recording: 0.25 s + 0.2 s of the file are
    # 0.375 s + 0.3 s of sound at 2/3 speed (with the oboe's times a soft take's bump outlasted it: G#3 fell 1.05 dB
    # from velocity 62 to 64, README v7)
    ATT_HOLD, ATT_FADE = 0.375, 0.3
    # a light vibrato: 0.6 of the oboe's depths (the library's oboe vibrato takes, README), a fifth down, a little slower
    vibrato = Vibrato(amount=0.6, rate=4.7, depth=((51, 4.0), (63, 5.3), (75, 8.5), (82, 7.5)),
                      am_db=1.6, bright_db=1.2, delay=0.28, ramp=0.55)
    register_db = ((51, 0.5), (67, 0.0), (82, -0.5))                 # the oboe's balance, a fifth down
    timbre_sep = 1.2
    sus_kw = dict(dyn_range_db=27.0, gain_db=-21.0)
    # the oboe's staccato takes last 0.2-0.5 s (0.3-0.7 s at 2/3 speed), each differently: the tone body ends 0.15 s
    # after the start at the latest (as the contrabassoon's at 0.22 s). Uncut, eight sixteenths at f spread 5.1 dB
    stac_kw = dict(dyn_range_db=27.0, gain_db=-21.1, max_len=0.8, stac_body=0.15)

    def describe(self) -> dict:
        d = super().describe()
        d["source"] = "VSCO 2 CE oboe (CC0)"
        d["derived"] = ("no recording of an English horn: the oboe's recording of the same fingering at 2/3 speed "
                        "(a fifth lower, pitch and formants together); written pitch is a fifth above sounding")
        return d


INSTRUMENTS = {
    "flute": lambda **kw: Flute(**kw),
    "oboe": lambda **kw: Oboe(**kw),
    "clarinet": lambda **kw: Clarinet(**kw),
    "bassoon": lambda **kw: Bassoon(**kw),
    "piccolo": lambda **kw: Piccolo(**kw),
    "contrabassoon": lambda **kw: Contrabassoon(**kw),
    "bass_clarinet": lambda **kw: BassClarinet(**kw),
    "english_horn": lambda **kw: EnglishHorn(**kw),
}
