"""Small percussion: the light colours beside the heavy drums. Three key-mapped (unpitched) instruments.

    from core.registry import create
    aux = create("aux_percussion")
    audio = aux.render([NoteEvent(aux.KEYS["triangle_open"], 0.0, 0.5, 96, "hit")])

  aux_percussion   triangle, tambourine, woodblocks, claves, sleigh bells, shaker, maracas, cabasa, guiro,
                   cowbell, agogo, slapstick, ratchet, vibraslap, hi-hat, claps
  hand_drums       bongos, congas (quinto, conga, tumba), darbuka, frame drums, cajon
  toms             four concert toms, high to low

Keys follow General MIDI's percussion map wherever it has the sound (triangle 80/81, tambourine 54, bongos
60/61, toms 41/45/47/50 ...): a score.mid then plays sensibly anywhere. `KEYS` maps names to keys, `KEYMAP`
keys to sounds. Articulations: `hit` rings out naturally (the duration is ignored), `roll` lasts the event's
duration and follows velocity * expr, `choke` is a hit damped by hand at the event end. No params.
The ATTACK of every sound is on the event time (see small_percussion_engine.py); README.md has the sources,
the levels and the measurements.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from small_percussion_engine import (KeyedPercussion, Layer, OneShot, RecordedRoll, RollLayer,  # noqa: E402
                                     StrokeRoll, Take)

VI = "Idiophones/Struck Idiophones"
VM = "Membranophones/Struck Membranophones"
V1 = "VSCO 1 Percussion"
NO_DETUNE = (0.0,)        # long-ringing metal: a detuned copy would beat against the ring of the last stroke


def _takes(lib: str, folder: str, names, **kw) -> tuple:
    return tuple(Take(lib, f"{folder}/{n}.wav", **kw) for n in names)


def _layers(lib: str, folder: str, spec: dict, **kw) -> list[Layer]:
    """spec: {velocity: [file stems]}."""
    return [Layer(v, _takes(lib, folder, names, **kw)) for v, names in spec.items()]


# ============================================================================================ aux percussion
class AuxPercussion(KeyedPercussion):
    id = "aux_percussion"
    name = "Auxiliary percussion (triangle, tambourine, wood, shakers, bells, hi-hat, claps)"
    max_polyphony = 8             # three or four players
    tail = 6.0                    # the open triangle rings
    KEYMAP = {
        28: {"name": "slapstick (whip)", "arts": ["hit"]},
        30: {"name": "ratchet (hit = one short crank)", "arts": ["hit", "roll"]},
        39: {"name": "hand clap, one player", "arts": ["hit"]},
        40: {"name": "hand claps, a group", "arts": ["hit"]},
        42: {"name": "hi-hat closed", "arts": ["hit"]},
        44: {"name": "hi-hat pedal (foot close)", "arts": ["hit"]},
        46: {"name": "hi-hat open", "arts": ["hit", "choke"]},
        54: {"name": "tambourine (hit = struck, roll = shake roll)", "arts": ["hit", "roll"]},
        55: {"name": "tambourine single shake (jingles only)", "arts": ["hit"]},
        56: {"name": "cowbell", "arts": ["hit"]},
        58: {"name": "vibraslap", "arts": ["hit"]},
        67: {"name": "agogo bell high", "arts": ["hit"]},
        68: {"name": "agogo bell low", "arts": ["hit"]},
        69: {"name": "cabasa (hit = one twist)", "arts": ["hit", "roll"]},
        70: {"name": "maracas (hit = one shake)", "arts": ["hit", "roll"]},
        73: {"name": "guiro short scrape", "arts": ["hit"]},
        74: {"name": "guiro long scrape", "arts": ["hit"]},
        75: {"name": "claves", "arts": ["hit"]},
        76: {"name": "woodblock high", "arts": ["hit"]},
        77: {"name": "woodblock low", "arts": ["hit"]},
        79: {"name": "triangle closed (fully muted, a dry tick)", "arts": ["hit"]},
        80: {"name": "triangle damped (muted by the hand, a short ping)", "arts": ["hit"]},
        81: {"name": "triangle open", "arts": ["hit", "roll", "choke"]},
        82: {"name": "shaker (hit = one shake; accent when loud)", "arts": ["hit", "roll"]},
        83: {"name": "sleigh bells (hit = one shake)", "arts": ["hit", "roll"]},
    }
    KEYS = {"slapstick": 28, "ratchet": 30, "clap": 39, "claps": 40, "hihat_closed": 42, "hihat_pedal": 44,
            "hihat_open": 46, "tambourine": 54, "tambourine_shake": 55, "cowbell": 56, "vibraslap": 58,
            "agogo_high": 67, "agogo_low": 68, "cabasa": 69, "maracas": 70, "guiro_short": 73, "guiro_long": 74,
            "claves": 75, "woodblock_high": 76, "woodblock_low": 77, "triangle_closed": 79, "triangle_damped": 80,
            "triangle_open": 81, "shaker": 82, "sleigh_bells": 83}

    def build(self) -> None:
        S, R = self.sounds, self.rolls
        # ---- triangle: VCSL Triangle3 (the largest of the three: longest ring), two dynamics x two takes
        tri = dict(hp=250.0, max_len=5.6)
        S[81] = OneShot("tri_open", _layers("vcsl", f"{VI}/Triangles", {
            48: ["Triangle3_Hit_v1_rr1_Mid", "Triangle3_Hit_v1_rr2_Mid"],
            108: ["Triangle3_Hit_v2_rr1_Mid", "Triangle3_Hit_v2_rr2_Mid"]}, **tri), detune=NO_DETUNE, tilt_hz=5000.0,
            color_hz=(2000.0, 9000.0))
        S[80] = OneShot("tri_damped", _layers("vcsl", f"{VI}/Triangles", {
            48: ["Triangle3_HitM_v1_rr1_Mid", "Triangle3_HitM_v1_rr2_Mid"],
            108: ["Triangle3_HitM_v2_rr1_Mid", "Triangle3_HitM_v2_rr2_Mid"]}, hp=250.0), detune=NO_DETUNE,
            tilt_hz=5000.0, color_hz=(2000.0, 9000.0))
        S[79] = OneShot("tri_closed", _layers("vcsl", f"{VI}/Triangles", {
            48: ["Triangle3_HitFM_v1_rr1_Mid", "Triangle3_HitFM_v1_rr2_Mid"],
            108: ["Triangle3_HitFM_v2_rr1_Mid", "Triangle3_HitFM_v2_rr2_Mid"]}, hp=250.0), detune=(-4.0, 0.0, 4.0),
            tilt_hz=5000.0, color_hz=(2000.0, 9000.0))
        R[81] = RecordedRoll("tri_roll", [RollLayer(96, Take("vcsl", f"{VI}/Triangles/Triangle3_Roll_v2_rr1_Mid.wav",
                                                            kind="roll", hp=250.0))],
                             seg=(0.8, 2.0), xfade=0.08, max_end=5.6, ring_hold=0.4, ring_tau=1.5, level_amount=0.6,
                             tilt_hz=5000.0)
        # ---- tambourine: Tambourine 1 (VSCO 2 CE 'Sum' takes: two per dynamic), its shake roll and single shakes
        S[54] = OneShot("tamb_hit", _layers("vsco2ce", "Percussion", {
            50: ["Tamb1-Hit_v1_rr1_Sum", "Tamb1-Hit_v1_rr2_Sum"],
            108: ["Tamb1-Hit_v2_rr1_Sum", "Tamb1-Hit_v2_rr2_Sum"]}, hp=120.0), tilt_hz=4000.0)
        R[54] = RecordedRoll("tamb_roll", [
            RollLayer(64, Take("vcsl", f"{VI}/Tambourine 1/Tamb1_Roll_v2_rr1_Mid.wav", kind="roll", hp=120.0)),
            RollLayer(108, Take("vcsl", f"{VI}/Tambourine 1/Tamb1_Roll_v3_rr1_Mid.wav", kind="roll", hp=120.0))],
            seg=(0.6, 1.4), xfade=0.03, max_end=1.6, tilt_hz=4000.0)
        S[55] = OneShot("tamb_shake", [Layer(96, _takes("vcsl", f"{VI}/Tambourine 1", [
            "Tamb1_Shake_rr1_Mid", "Tamb1_Shake_rr2_Mid"], kind="gesture", hp=120.0))], tilt_hz=4000.0)
        # ---- wood
        wb = {30: ["wood_click_pp_rr1", "wood_click_pp_rr2", "wood_click_pp_rr3"],
              62: ["wood_click_mp", "wood_click3_vl1"],
              94: ["wood_click_f_rr1", "wood_click_f_rr2"],
              120: ["wood_click_ff", "wood_click3_vl2"]}
        S[77] = OneShot("wb_low", _layers("vcsl", f"{VI}/Woodblock", wb, hp=150.0), detune=(-8.0, -3.0, 3.0, 8.0))
        S[76] = OneShot("wb_high", _layers("vcsl", f"{VI}/Woodblock", wb, hp=150.0, semis=4.0),
                        detune=(-8.0, -3.0, 3.0, 8.0))
        S[75] = OneShot("claves", _layers("vsco2ce", "Percussion", {
            36: ["Claves1_Hit_v1_rr1_Sum", "Claves1_Hit_v1_rr2_Sum"],
            78: ["Claves1_Hit_v2_rr1_Sum", "Claves1_Hit_v2_rr2_Sum"],
            116: ["Claves1_Hit_v3_rr1_Sum", "Claves1_Hit_v3_rr2_Sum"]}, hp=300.0))
        S[73] = OneShot("guiro_short", [Layer(96, _takes("vcsl", f"{VI}/Guiro/Legacy", [
            "guiro_short", "guiro_short2", "guiro_short3", "guiro_short4", "guiro_short5"], kind="gesture", hp=200.0))],
            detune=(-10.0, 0.0, 10.0))
        S[74] = OneShot("guiro_long", [Layer(96, _takes("vcsl", f"{VI}/Guiro/Legacy", [
            "guiro_long", "guiro_long2"], kind="gesture", hp=200.0))], detune=(-12.0, -4.0, 4.0, 12.0))
        S[28] = OneShot("slapstick", _layers("vcsl", f"{VI}/Slapstick", {
            52: ["slapstick_quiet_rr1", "slapstick_quiet_rr2"],
            112: ["slapstick_rr1", "slapstick_rr3"]}, hp=150.0), detune=(-10.0, -3.0, 3.0, 10.0))
        S[30] = OneShot("ratchet", [Layer(96, _takes("vcsl", f"{VI}/Ratchet", [
            "Ratchet1_Crank_rr1_Mid", "Ratchet1_Crank_rr3_Mid"], hp=200.0))], detune=(-8.0, -3.0, 3.0, 8.0))
        R[30] = RecordedRoll("ratchet_roll", [RollLayer(96, Take("vcsl", f"{VI}/Ratchet/Ratchet1_Fast_rr1_Mid.wav",
                                                                kind="roll", hp=200.0))],
                             seg=(0.5, 1.2), xfade=0.03, max_end=1.2)
        S[58] = OneShot("vibraslap", [Layer(96, _takes("vcsl", f"{VI}/Vibraslap/Legacy", [
            "vibraslap_rr1", "vibraslap_rr2", "vibraslap_rr3", "vibraslap_rr4"], hp=200.0))], detune=(-6.0, 0.0, 6.0))
        # ---- shaken
        sh = f"{VI}/Shaker, Large"
        up = _takes("vcsl", sh, ["LShaker_Shake1U_rr1_Mid", "LShaker_Shake1U_rr4_Mid"], kind="gesture", hp=250.0)
        down = _takes("vcsl", sh, ["LShaker_Shake1D_rr2_Mid", "LShaker_Shake1D_rr3_Mid"], kind="gesture", hp=250.0)
        S[82] = OneShot("shaker", [Layer(50, up), Layer(88, down), Layer(120, _takes("vcsl", sh, [
            "LShaker_Hit_rr1_Mid", "LShaker_Hit_rr2_Mid"], hp=250.0))], detune=(-10.0, 0.0, 10.0), tilt_hz=5000.0)
        # the roll: the same shaker's own up and down shakes in alternation (the library's only recorded shaker
        # roll is another, much brighter shaker with thumps below 250 Hz: one key must stay one instrument)
        R[82] = StrokeRoll(OneShot("shaker_strokes", [Layer(60, up), Layer(104, down)], detune=(-10.0, 0.0, 10.0),
                                   tilt_hz=5000.0, spread=14.0), rate=9.0, jitter_ms=4.0, vscale=0.82, hand_db=0.0, damp=0.0)
        S[70] = OneShot("maracas", [Layer(96, _takes("vsco2ce", f"{V1}/varWood", [
            "maraca1", "maraca2", "maraca4", "maraca5"], kind="gesture", hp=300.0, fade_db=(-30.0, -50.0)))],
            detune=(-10.0, 0.0, 10.0), tilt_hz=5000.0)
        R[70] = RecordedRoll("maraca_roll", [RollLayer(96, Take("vsco2ce", f"{V1}/varWood/maraca_shake.wav",
                                                               kind="roll", hp=300.0))],
                             seg=(0.5, 1.2), xfade=0.012, max_end=0.6, level_win=0.4)
        S[69] = OneShot("cabasa", _layers("vcsl", f"{VI}/Cabasa", {
            56: ["Cabasa1_Rub_v1_rr1_Mid", "Cabasa1_Rub_v1_rr2_Mid"],
            108: ["Cabasa1_Rub_v2_rr1_Mid", "Cabasa1_Rub_v2_rr2_Mid"]}, kind="gesture", hp=400.0),
            detune=(-10.0, 0.0, 10.0), tilt_hz=6000.0)
        R[69] = RecordedRoll("cabasa_roll", [RollLayer(96, Take("vsco2ce", f"{V1}/varMetal/various/cabasa_roll2.wav",
                                                               kind="roll", hp=400.0))],
                             seg=(0.4, 0.9), xfade=0.012, max_end=0.6, level_win=0.4)
        S[83] = OneShot("sleigh", [Layer(96, _takes("vcsl", f"{VI}/Sleigh Bells", [
            "Sleighbells_Hit_rr1_Mid", "Sleighbells_Hit_rr2_Mid"], hp=300.0))], detune=NO_DETUNE, tilt_hz=5000.0)
        R[83] = RecordedRoll("sleigh_roll", [RollLayer(96, Take("vcsl", f"{VI}/Sleigh Bells/sleighbell2_shake1.wav",
                                                               kind="roll", hp=300.0))],
                             seg=(0.5, 1.2), xfade=0.03, max_end=1.4)
        # ---- bells
        S[56] = OneShot("cowbell", _layers("vsco2ce", "Percussion", {
            30: ["Cowbell1_Hit_v1_rr1_Sum", "Cowbell1_Hit_v1_rr2_Sum"],
            62: ["Cowbell1_Hit_v2_rr1_Sum", "Cowbell1_Hit_v2_rr2_Sum"],
            94: ["Cowbell1_Hit_v3_rr1_Sum", "Cowbell1_Hit_v3_rr2_Sum"],
            120: ["Cowbell1_Hit_v4_rr1_Sum", "Cowbell1_Hit_v4_rr2_Sum"]}, hp=150.0), detune=(-4.0, 0.0, 4.0))
        S[67] = OneShot("agogo_high", _layers("vcsl", f"{VI}/Agogo Bells", {
            40: ["Agogo_High_v1_rr1_Mid"], 80: ["Agogo_High_v2_rr1_Mid"], 116: ["Agogo_High_v3_rr1_Mid"]}, hp=300.0),
            detune=(-5.0, -1.5, 1.5, 5.0))
        S[68] = OneShot("agogo_low", _layers("vcsl", f"{VI}/Agogo Bells", {
            52: ["Agogo_Low_v1_rr1_Mid"], 108: ["Agogo_Low_v2_rr1_Mid"]}, hp=300.0), detune=(-5.0, -1.5, 1.5, 5.0))
        # ---- hi-hat
        hh = f"{VI}/Hi-Hat Cymbal"
        S[42] = OneShot("hh_closed", _layers("vcsl", hh, {
            30: ["HiHat_HitC_v1_rr1_Mid", "HiHat_HitC_v1_rr2_Mid"], 62: ["HiHat_HitC_v2_rr1_Mid", "HiHat_HitC_v2_rr2_Mid"],
            94: ["HiHat_HitC_v3_rr1_Mid", "HiHat_HitC_v3_rr2_Mid"], 120: ["HiHat_HitC_v4_rr1_Mid", "HiHat_HitC_v4_rr2_Mid"]},
            hp=200.0), detune=(-6.0, 0.0, 6.0), tilt_hz=6000.0)
        # (the pedal takes carry the stand's thump: 60-250 Hz was 13.5 dB under the total; steeper high-pass)
        S[44] = OneShot("hh_pedal", [Layer(96, _takes("vcsl", hh, ["HiHat_Close_rr1_Mid", "HiHat_Close_rr2_Mid"],
                                                    hp=300.0, hp_order=4))], detune=(-6.0, 0.0, 6.0), tilt_hz=6000.0)
        S[46] = OneShot("hh_open", [Layer(96, _takes("vcsl", hh, ["HiHat_HitO_rr1_Mid", "HiHat_HitO_rr2_Mid"],
                                                   hp=200.0, max_len=4.0))], detune=NO_DETUNE, tilt_hz=6000.0)
        # ---- claps
        S[39] = OneShot("clap", _layers("vcsl", f"{VI}/Claps", {
            36: ["SoloClap_vl1"], 66: ["SoloClap_vl2"], 96: ["SoloClap_vl3"], 122: ["SoloClap_vl4"]}, hp=150.0),
            detune=(-14.0, -5.0, 5.0, 14.0), color_db=1.5)
        S[40] = OneShot("claps", [Layer(96, _takes("vcsl", f"{VI}/Claps", [
            "Clap_rr1", "Clap_rr2", "Clap_rr3", "Clap_rr4", "Clap_rr5", "Clap_rr6"], hp=150.0))],
            detune=(-8.0, 0.0, 8.0))


# ============================================================================================ hand drums
class HandDrums(KeyedPercussion):
    id = "hand_drums"
    name = "Hand drums (bongos, congas, darbuka, frame drums, cajon)"
    max_polyphony = 4             # two players, two hands
    tail = 2.5
    KEYMAP = {
        57: {"name": "bongo high, muted", "arts": ["hit"]},
        59: {"name": "bongo low, muted", "arts": ["hit"]},
        60: {"name": "bongo high, open", "arts": ["hit", "roll"]},
        61: {"name": "bongo low, open", "arts": ["hit", "roll"]},
        62: {"name": "conga high (quinto), bass tone (palm, muted)", "arts": ["hit"]},
        63: {"name": "conga high (quinto), open tone", "arts": ["hit", "roll"]},
        64: {"name": "conga low (tumba), open tone", "arts": ["hit", "roll"]},
        65: {"name": "conga low (tumba), bass tone (palm, muted)", "arts": ["hit"]},
        66: {"name": "conga middle, open tone", "arts": ["hit", "roll"]},
        67: {"name": "conga middle, bass tone (palm, muted)", "arts": ["hit"]},
        68: {"name": "darbuka dum (bass, centre)", "arts": ["hit"]},
        69: {"name": "darbuka tek (rim, bright)", "arts": ["hit", "roll"]},
        70: {"name": "darbuka ka (lighter rim stroke)", "arts": ["hit"]},
        71: {"name": "frame drum large, open", "arts": ["hit", "roll"]},
        72: {"name": "frame drum large, muted", "arts": ["hit"]},
        73: {"name": "frame drum small, open", "arts": ["hit", "roll"]},
        74: {"name": "frame drum small, muted", "arts": ["hit"]},
        75: {"name": "cajon bass", "arts": ["hit"]},
        76: {"name": "cajon slap", "arts": ["hit"]},
    }
    KEYS = {"bongo_high_muted": 57, "bongo_low_muted": 59, "bongo_high": 60, "bongo_low": 61, "quinto_bass": 62,
            "quinto_open": 63, "tumba_open": 64, "tumba_bass": 65, "conga_open": 66, "conga_bass": 67,
            "darbuka_dum": 68, "darbuka_tek": 69, "darbuka_ka": 70, "frame_large": 71, "frame_large_muted": 72,
            "frame_small": 73, "frame_small_muted": 74, "cajon_bass": 75, "cajon_slap": 76}

    def build(self) -> None:
        S, R = self.sounds, self.rolls
        hd = dict(hp=40.0)
        det = (-7.0, -2.5, 2.5, 7.0)

        def rr(stem: str, vs: dict, suffix: str = "Mid") -> dict:
            return {vel: [f"{stem}_v{k}_rr1_{suffix}", f"{stem}_v{k}_rr2_{suffix}"] for vel, k in vs.items()}
        bo = f"{VM}/Bongos"
        S[60] = OneShot("bongo_h", _layers("vcsl", bo, rr("BongoH_Hit1", {36: 1, 76: 2, 116: 3}), **hd), detune=det)
        S[61] = OneShot("bongo_l", _layers("vcsl", bo, rr("BongoL_Hit1", {36: 1, 76: 2, 116: 3}), **hd), detune=det)
        S[57] = OneShot("bongo_hm", _layers("vcsl", bo, rr("BongoH_HitMuted1", {40: 1, 82: 2, 116: 3}), **hd), detune=det)
        S[59] = OneShot("bongo_lm", _layers("vcsl", bo, rr("BongoL_HitMuted2", {36: 1, 82: 2, 116: 3}), **hd), detune=det)
        co = f"{VM}/Conga"
        S[63] = OneShot("quinto", _layers("vcsl", co, rr("Quinto_HitN", {36: 1, 76: 2, 116: 3}, "Sum"), **hd), detune=det)
        S[62] = OneShot("quinto_b", _layers("vcsl", co, rr("Quinto_HitFM1", {40: 1, 104: 2}, "Sum"), **hd), detune=det)
        S[66] = OneShot("conga", _layers("vcsl", co, rr("Conga_HitN", {36: 1, 76: 2, 116: 3}, "Sum"), **hd), detune=det)
        S[67] = OneShot("conga_b", _layers("vcsl", co, rr("Conga_HitFM", {48: 1, 108: 2}, "Sum"), **hd), detune=det)
        tumba = rr("Tumba_HitN", {64: 2, 92: 3, 118: 4}, "Sum")
        tumba[34] = ["Tumba_HitN_v1_rr2_Sum"]           # v1_rr1 peaks at -58 dBFS: under the noise, left out
        S[64] = OneShot("tumba", _layers("vcsl", co, tumba, **hd), detune=det)
        S[65] = OneShot("tumba_b", _layers("vcsl", co, rr("Tumba_HitFM", {44: 2, 84: 3, 116: 4}, "Sum"), **hd), detune=det)
        da = f"{VM}/Darbuka"

        def darb(i: int) -> dict:
            return {58: [f"Darbuka_{i}_hit_vl1_rr1", f"Darbuka_{i}_hit_vl1_rr2"],
                    112: [f"Darbuka_{i}_hit_vl2_rr1", f"Darbuka_{i}_hit_vl2_rr2"]}
        S[68] = OneShot("dum", _layers("vcsl", da, darb(1), **hd), detune=det)
        S[69] = OneShot("tek", _layers("vcsl", da, darb(2), **hd), detune=det)
        S[70] = OneShot("ka", _layers("vcsl", da, darb(3), **hd), detune=det)
        fr = f"{VM}/Frame Drum"
        S[71] = OneShot("frame_l", _layers("vcsl", fr, rr("HDrumL_Hit", {56: 2, 110: 3}, "Sum"), **hd), detune=det)
        S[72] = OneShot("frame_lm", _layers("vcsl", fr, rr("HDrumL_HitMuted", {56: 2, 110: 3}, "Sum"), **hd), detune=det)
        S[73] = OneShot("frame_s", _layers("vcsl", fr, rr("HDrumS_Hit", {56: 2, 110: 3}, "Sum"), **hd), detune=det)
        S[74] = OneShot("frame_sm", _layers("vcsl", fr, rr("HDrumS_HitMuted", {56: 2, 110: 3}, "Sum"), **hd), detune=det)
        ca = f"{VI}/Cajon"
        S[75] = OneShot("cajon_bass", _layers("vcsl", ca, {
            28: ["Cajon_hit2_pp_rr1", "Cajon_hit2_pp_rr2"], 56: ["Cajon_hit3_p_rr1", "Cajon_hit3_p_rr2"],
            80: ["Cajon_hit2_mp_rr1", "Cajon_hit2_mp_rr2"], 102: ["Cajon_hit3_mp_rr1", "Cajon_hit3_mp_rr2"],
            122: ["Cajon_hit2_f_rr1", "Cajon_hit2_f_rr2", "Cajon_hit3_f_rr2"]}, **hd), detune=det)   # hit3_f_rr1 is clipped
        S[76] = OneShot("cajon_slap", _layers("vcsl", ca, {
            50: ["Cajon_hit1_mp_rr1", "Cajon_hit1_mp_rr2"], 90: ["Cajon_hit1_f_rr1", "Cajon_hit1_f_rr2"],
            122: ["Cajon_hit1_fff_rr1", "Cajon_hit1_fff_rr2"]}, **hd), detune=det)
        # finger rolls: single strokes, alternating hands
        for key, rate, damp in ((60, 15.0, 0.06), (61, 14.0, 0.07), (63, 13.0, 0.05), (64, 12.0, 0.07), (66, 12.5, 0.06),
                                (69, 16.0, 0.05), (71, 11.0, 0.08), (73, 13.0, 0.06)):
            R[key] = StrokeRoll(S[key], rate=rate, damp=damp)


# ============================================================================================ toms
class Toms(KeyedPercussion):
    id = "toms"
    name = "Concert toms (four, high to low)"
    max_polyphony = 4
    tail = 2.5
    KEYMAP = {
        50: {"name": "tom 1, high (about C3)", "arts": ["hit", "roll"]},
        47: {"name": "tom 2 (about A2)", "arts": ["hit", "roll"]},
        45: {"name": "tom 3 (about F#2)", "arts": ["hit", "roll"]},
        41: {"name": "tom 4, floor (about D2)", "arts": ["hit", "roll"]},
    }
    KEYS = {"tom_1": 50, "tom_2": 47, "tom_3": 45, "tom_4": 41, "high": 50, "mid": 47, "low": 45, "floor": 41}
    HIGH_SEMIS = 3.1              # tom 2's drum (109.5 Hz) -> about C3 (131 Hz)
    FLOOR_SEMIS = -2.75           # legacy 'tenor lower' (86 Hz) -> about D2 (73 Hz)

    def build(self) -> None:
        S, R = self.sounds, self.rolls
        det = (-7.0, -2.5, 2.5, 7.0)
        tm = dict(hp=35.0)

        def modern(stem: str, folder: str, semis: float = 0.0) -> list[Layer]:
            return _layers("vcsl", folder, {vel: [f"{stem}_v{k}_rr1_Mid", f"{stem}_v{k}_rr2_Mid"]
                                            for vel, k in {46: 2, 86: 3, 118: 4}.items()}, semis=semis, **tm)
        S[47] = OneShot("tom2", modern("TomH_HitS", f"{VM}/Tom 1/Stick"), detune=det, tilt_hz=2000.0)
        S[45] = OneShot("tom3", modern("TomL_HitS", f"{VM}/Tom 2/Stick"), detune=det, tilt_hz=2000.0)
        # tom 1: the same drum as tom 2, a minor third smaller (resampled: shorter and brighter, like a smaller
        # shell). The legacy 'tenor higher' (107 Hz, 22 takes) was tried first: its takes are 3-5 dB peakier than
        # the modern toms', which put tom 1 4 dB under the others at equal velocity (README, iteration 4).
        S[50] = OneShot("tom1", modern("TomH_HitS", f"{VM}/Tom 1/Stick", semis=self.HIGH_SEMIS), detune=det, tilt_hz=2000.0)
        lo = f"{VM}/Legacy Toms/tenor_lower"
        S[41] = OneShot("tom4", _layers("vcsl", lo, {
            28: ["tenor_ppp_rr1", "tenor_pp_rr1", "tenor_pp_rr2", "tenor_pp_rr3", "tenor_pp_rr4"],
            66: ["tenor_mp_rr1", "tenor_mf_rr1", "tenor_mf_rr2", "tenor_mf_rr3", "tenor_mf_rr4"],
            94: ["tenor_f_rr1", "tenor_f_rr2"], 110: ["tenor_ff_rr1", "tenor_ff_rr2", "tenor_ff_rr3"],
            124: ["tenor_fff_rr1", "tenor_fff_rr2", "tenor_fff_rr3", "tenor_fff_rr4"]},
            semis=self.FLOOR_SEMIS, **tm), detune=det, tilt_hz=2000.0)

        def roll(name: str, folder: str, stem: str, semis: float = 0.0) -> RecordedRoll:
            return RecordedRoll(name, [
                RollLayer(46, Take("vcsl", f"{folder}/{stem}_v1_rr1_Mid.wav", kind="roll", semis=semis, **tm)),
                RollLayer(100, Take("vcsl", f"{folder}/{stem}_v2_rr1_Mid.wav", kind="roll", semis=semis, **tm))],
                seg=(0.5, 1.2), xfade=0.05, max_end=2.2, tilt_hz=2000.0)
        R[47] = roll("tom2_roll", f"{VM}/Tom 1/Stick", "TomH_RollS")
        R[45] = roll("tom3_roll", f"{VM}/Tom 2/Stick", "TomL_RollS")
        # tom 1: tom 2's roll at tom 1's pitch; tom 4 (a legacy drum without rolls): tom 3's roll at its pitch
        R[50] = roll("tom1_roll", f"{VM}/Tom 1/Stick", "TomH_RollS", semis=self.HIGH_SEMIS)
        R[41] = roll("tom4_roll", f"{VM}/Tom 2/Stick", "TomL_RollS", semis=-3.8)


# ============================================================================================ export
KEYMAP = {"aux_percussion": AuxPercussion.KEYMAP, "hand_drums": HandDrums.KEYMAP, "toms": Toms.KEYMAP}
KEYS = {"aux_percussion": AuxPercussion.KEYS, "hand_drums": HandDrums.KEYS, "toms": Toms.KEYS}

INSTRUMENTS = {
    "aux_percussion": lambda **kw: AuxPercussion(**kw),
    "hand_drums": lambda **kw: HandDrums(**kw),
    "toms": lambda **kw: Toms(**kw),
}
