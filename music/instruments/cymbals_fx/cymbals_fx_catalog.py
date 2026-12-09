"""Which library files the cymbals and fx use, at which dynamic layer, and how each is tuned.

Every zone: (lib, relative path, layer, rr, tune-rule). `layer` is the velocity (1..127) the recording
represents; the player picks the next brighter layer at or above the played velocity and darkens it down
(see instrument.py). Measurements (onset, loudness, peak time, tuning) live in calibration.json, written by
cymbals_fx_calibrate.py.

Tune rules
  None                      play as recorded (unpitched noise-like metal)
  ("fixed", semitones)      a fixed shift for a whole instrument (tam-tam: the gong made larger)
  ("partial", f_near, f_target, t0, t1)
                            measure the strongest partial within +-150 cents of f_near between t0 and t1 s
                            and shift so it lands on f_target (gong -> D3, bell ping -> A5, anvil -> D6)
  ("strong_dfa", t0, t1)    strongest partial 60..1000 Hz -> nearest D, F or A (iron clank body)
"""
from __future__ import annotations

VC = "Idiophones/Struck Idiophones"
VCM = "Membranophones/Struck Membranophones"
V1 = "VSCO 1 Percussion"

D3, D6, A5 = 146.8324, 1174.659, 880.0
TAMTAM_SHIFT = -4.627          # 12*log2(110 / 143.7): the gong's 143.7 Hz partial -> A2, a larger, darker plate


def z(lib, rel, layer, rr=0, tune=None, kind="hit", **kw):
    d = {"lib": lib, "rel": rel, "layer": layer, "rr": rr, "tune": tune, "kind": kind}
    d.update(kw)
    return d


CLASH = [  # key 49: clash cymbals a2 (two pairs: VCSL Clash Cymbals 1 and 2)
    z("vcsl", f"{VC}/Clash Cymbals 1/cymbal_crash1_pp1.wav", 26, 0),
    z("vcsl", f"{VC}/Clash Cymbals 1/cymbal_crash1_pp2.wav", 26, 1),
    z("vcsl", f"{VC}/Clash Cymbals 2/cymbal_crash2_mp1.wav", 48, 0),
    z("vcsl", f"{VC}/Clash Cymbals 1/cymbal_crash1_mp1.wav", 48, 1),
    z("vcsl", f"{VC}/Clash Cymbals 2/cymbal_crash2_mp2.wav", 48, 2),
    z("vcsl", f"{VC}/Clash Cymbals 1/cymbal_crash1_mp2.wav", 48, 3),
    z("vcsl", f"{VC}/Clash Cymbals 1/cymbal_crash1_mf1.wav", 68, 0),
    z("vcsl", f"{VC}/Clash Cymbals 1/cymbal_crash1_mf2.wav", 68, 1),
    z("vcsl", f"{VC}/Clash Cymbals 2/cymbal_crash2_f1.wav", 86, 0),
    z("vcsl", f"{VC}/Clash Cymbals 1/cymbal_crash1_ff2.wav", 104, 0),
    z("vcsl", f"{VC}/Clash Cymbals 1/cymbal_crash1_ff3.wav", 104, 1),
    z("vcsl", f"{VC}/Clash Cymbals 2/cymbal_crash2_fff1.wav", 122, 0),
    z("vcsl", f"{VC}/Clash Cymbals 2/cymbal_crash2_fff2.wav", 122, 1),
]

SUS_HIT = [  # key 51 hit: soft-mallet strokes on two suspended cymbals (VCSL Suspended Cymbal 1 + its VSCO rr2, Suspended Cymbal 2)
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_hit_pp1.wav", 22, 0),
    z("vsco2ce", "Percussion/susCymb1-hit_pp_rr2.wav", 22, 1),
    z("vcsl", f"{VC}/Suspended Cymbal 2/susCymb2_hit_pp1.wav", 22, 2),
    z("vcsl", f"{VC}/Suspended Cymbal 2/susCymb2_hit_mp1.wav", 40, 0),
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_hit_mp1.wav", 56, 0),
    z("vsco2ce", "Percussion/susCymb1-hit_mp_rr2.wav", 56, 1),
    z("vcsl", f"{VC}/Suspended Cymbal 2/susCymb2_hit_mf1.wav", 56, 2),
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_hit_f1.wav", 88, 0),
    z("vsco2ce", "Percussion/susCymb1-hit_f_rr2.wav", 88, 1),
    z("vcsl", f"{VC}/Suspended Cymbal 2/susCymb2_hit_f1.wav", 88, 2),
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_hit_fff1.wav", 120, 0),
    z("vsco2ce", "Percussion/susCymb1-hit_fff_rr2.wav", 120, 1),
    z("vcsl", f"{VC}/Suspended Cymbal 2/susCymb2_hit_fff1.wav", 120, 2),
]

BELL = [  # key 53: bell of Suspended Cymbal 1, its ping (906 Hz, A5+51c) tuned to A5
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_hit_bell_pp1.wav", 30, 0, ("partial", 906.0, A5, 0.3, 3.0)),
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_hit_bell_mf1.wav", 72, 0, ("partial", 906.0, A5, 0.3, 3.0)),
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_hit_bell_fff1.wav", 118, 0, ("partial", 906.0, A5, 0.3, 3.0)),
]

_TT = ("fixed", TAMTAM_SHIFT)
TAMTAM = [  # key 52 hit: VSCO-1 "Gong" (a large unboxed gong with a slow, broadband bloom), made larger
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_pppp.wav", 16, 0, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_ppp.wav", 16, 1, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_p.wav", 36, 0, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_p_2.wav", 36, 1, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_p_hard.wav", 36, 2, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_p_hard2.wav", 36, 3, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_mp.wav", 56, 0, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_mp-mf.wav", 56, 1, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_mf.wav", 74, 0, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_mf_2.wav", 74, 1, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_mf_3.wav", 74, 2, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_f.wav", 90, 0, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_ff.wav", 108, 0, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_ff_hard.wav", 108, 1, _TT),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_hit_fff.wav", 124, 0, _TT),
]

TAMTAM_SWELL = [  # key 52 swell: mallet-roll crescendos on the same gong
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_roll_medium_f.wav", 110, 0, _TT, kind="cresc"),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_roll_medium_ff.wav", 110, 1, _TT, kind="cresc"),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_roll_long_f.wav", 110, 2, _TT, kind="cresc"),
    z("vsco2ce", f"{V1}/varMetal/Gong/gong_roll_long_ff.wav", 110, 3, _TT, kind="cresc"),
]

_G = ("partial", 143.0, D3, 1.0, 6.0)
GONG = [  # key 54: VCSL Gong 1, its low partial (~142-144 Hz) tuned to D3
    z("vcsl", f"{VC}/Gong 1/gong_p.wav", 36, 0, _G),
    z("vcsl", f"{VC}/Gong 1/gong_2_mp.wav", 56, 0, _G),
    z("vcsl", f"{VC}/Gong 1/gong_mf.wav", 74, 0, _G),
    z("vcsl", f"{VC}/Gong 1/gong_f.wav", 92, 0, _G),
    z("vcsl", f"{VC}/Gong 1/gong_2_f.wav", 92, 1, _G),
    z("vcsl", f"{VC}/Gong 1/gong_fff.wav", 120, 0, _G),
]

SUS_SWELL = [  # key 51 swell: soft-mallet roll crescendos (nominal lengths in the names)
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_cresc_1.5s.wav", 110, 0, kind="cresc"),
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_cresc_2s.wav", 110, 1, kind="cresc"),
    z("vcsl", f"{VC}/Suspended Cymbal 2/susCymb2_cresc_2.5s2.wav", 110, 2, kind="cresc"),
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_cresc_4s.wav", 110, 3, kind="cresc"),
    z("vcsl", f"{VC}/Suspended Cymbal 2/susCymb2_cresc_4s.wav", 110, 4, kind="cresc"),
    z("vsco2ce", f"{V1}/varMetal/Cymbals/susp/susp_hit_softmall_roll2_cresc.wav", 110, 5, kind="cresc"),
    z("vsco2ce", f"{V1}/varMetal/Cymbals/susp/susp_hit_softmall_roll3_ff.wav", 110, 6, kind="cresc"),
    z("vcsl", f"{VC}/Suspended Cymbal 2/susCymb2_cresc_7s.wav", 110, 7, kind="cresc"),
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_cresc_7.5s.wav", 110, 8, kind="cresc"),
    z("vsco2ce", f"{V1}/varMetal/Cymbals/susp/susp_hit_softmall_roll4_fff_long.wav", 110, 9, kind="cresc"),
]

SUS_ROLL = [  # key 51 roll: held soft-mallet rolls (no loop) + the recorded release when the roll stops
    # set 0: Suspended Cymbal 2 (pp, f, fff); set 1: Suspended Cymbal 1 (mp, f, ff)
    z("vcsl", f"{VC}/Suspended Cymbal 2/susCymb2_roll_pp1_nloop.wav", 28, 0, kind="roll",
      release=f"{VC}/Suspended Cymbal 2/susCymb2_roll_pp1_rel.wav"),
    z("vcsl", f"{VC}/Suspended Cymbal 2/susCymb2_roll_f1_nloop.wav", 86, 0, kind="roll",
      release=f"{VC}/Suspended Cymbal 2/susCymb2_roll_f1_rel.wav"),
    z("vcsl", f"{VC}/Suspended Cymbal 2/susCymb2_roll_fff1_nloop.wav", 122, 0, kind="roll",
      release=f"{VC}/Suspended Cymbal 2/susCymb2_roll_fff1_rel.wav"),
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_roll_mp1_nloop.wav", 50, 1, kind="roll",
      release=f"{VC}/Suspended Cymbal 1/susCymb1_roll_mp1_rel.wav"),
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_roll_f1_nloop.wav", 86, 1, kind="roll",
      release=f"{VC}/Suspended Cymbal 1/susCymb1_roll_f1_rel.wav"),
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_roll_ff2_nloop.wav", 118, 1, kind="roll",
      release=f"{VC}/Suspended Cymbal 1/susCymb1_roll_ff2_rel.wav"),
]

# ---- fx sources -------------------------------------------------------------------------------------------
REVERSE_SRC = [  # key 61: forward cymbal strokes that are reversed (with their hall bloom)
    z("vcsl", f"{VC}/Suspended Cymbal 2/susCymb2_hit_fff1.wav", 110, 0, kind="rev"),
    z("vcsl", f"{VC}/Clash Cymbals 1/cymbal_crash1_ff3.wav", 110, 1, kind="rev"),
    z("vcsl", f"{VC}/Suspended Cymbal 1/susCymb1_hit_fff1.wav", 110, 2, kind="rev"),
]

IMPACT_BODY = [  # key 36 body: large ethnic drum, mallet (taiko-like) ...
    z("vsco2ce", f"{V1}/drums/other/ethnic/giant/mallet/EthnicLargeMallet_hit_pp_1.wav", 30, 0),
    z("vsco2ce", f"{V1}/drums/other/ethnic/giant/mallet/EthnicLargeMallet_hit_mf_1.wav", 64, 0),
    z("vsco2ce", f"{V1}/drums/other/ethnic/giant/mallet/EthnicLargeMallet_hit_f_1.wav", 90, 0),
    z("vsco2ce", f"{V1}/drums/other/ethnic/giant/mallet/EthnicLargeMallet_hit_ff_1.wav", 118, 0),
    z("vsco2ce", f"{V1}/drums/other/ethnic/giant/mallet/EthnicLargeMallet_hit_ff_2.wav", 118, 1),
]
IMPACT_BD = [  # ... plus a concert bass drum (VCSL Bass Drum 1) for weight
    z("vcsl", f"{VCM}/Bass Drum 1/BDrumNew_hit_v2_rr1_Sum.wav", 40, 0),
    z("vcsl", f"{VCM}/Bass Drum 1/BDrumNew_hit_v2_rr2_Sum.wav", 40, 1),
    z("vcsl", f"{VCM}/Bass Drum 1/BDrumNew_hit_v3_rr1_Sum.wav", 62, 0),
    z("vcsl", f"{VCM}/Bass Drum 1/BDrumNew_hit_v3_rr2_Sum.wav", 62, 1),
    z("vcsl", f"{VCM}/Bass Drum 1/BDrumNew_hit_v5_rr1_Sum.wav", 90, 0),
    z("vcsl", f"{VCM}/Bass Drum 1/BDrumNew_hit_v5_rr2_Sum.wav", 90, 1),
    z("vcsl", f"{VCM}/Bass Drum 1/BDrumNew_hit_v7_rr1_Sum.wav", 118, 0),
    z("vcsl", f"{VCM}/Bass Drum 1/BDrumNew_hit_v7_rr2_Sum.wav", 118, 1),
]

_AN = ("partial", 1248.0, D6, 0.01, 0.6)
ANVIL = [  # key 38 transient: VCSL Anvil, its 1248 Hz mode (D#6+5c) tuned to D6
    z("vcsl", f"{VC}/Anvil/Anvil_Hit{h}_v{v}_rr1_Mid.wav", L, h - 1, _AN)
    for h in (1, 2, 3) for v, L in ((1, 40), (2, 76), (3, 116))
]
CLANK = [  # key 38 body: heavy iron hits (VSCO 2 CE "Miscellania Raw"), strongest partial tuned to D/F/A
    z("vsco2ce", "Miscellania Raw/Misc 1/metal_hit14.wav", 100, 0, ("strong_dfa", 0.03, 0.8)),
    z("vsco2ce", "Miscellania Raw/Misc 1/metal_hit8.wav", 100, 1, ("strong_dfa", 0.03, 0.8)),
]

GROUPS = {
    "clash": CLASH, "sus_hit": SUS_HIT, "bell": BELL, "tamtam": TAMTAM, "tamtam_swell": TAMTAM_SWELL,
    "gong": GONG, "sus_swell": SUS_SWELL, "sus_roll": SUS_ROLL, "reverse": REVERSE_SRC,
    "impact_body": IMPACT_BODY, "impact_bd": IMPACT_BD, "anvil": ANVIL, "clank": CLANK,
}

# high-pass per group (Hz, order): cymbals carry almost nothing below ~100 Hz; the filter removes room rumble.
# sus_roll (v3): Suspended Cymbal 2's rolls and release files carry room rumble (< 40 Hz up to -1 dB of
# their energy); anvil: only its bright strike is used, the D-tuned ring and the clank give the body.
GROUP_HP = {"clash": (110.0, 4), "sus_hit": (60.0, 2), "bell": (120.0, 2), "sus_swell": (60.0, 2),
            "sus_roll": (140.0, 4), "reverse": (80.0, 2), "anvil": (350.0, 2)}
# velocity -> brightness for the struck groups: target spectral centroid (Hz) at velocity 0 and 127
# (log-interpolated), reached by darkening the chosen recording with a high shelf at shelf_hz (never by
# brightening). The recordings' own layers do not get darker monotonically (soft VCSL clashes are the
# brightest takes), so the target makes "harder = brighter" hold for every round robin.
GROUP_BRIGHT = {"clash": (1800.0, 6500.0, 2500.0), "sus_hit": (300.0, 4500.0, 1500.0),
                "bell": (1500.0, 3600.0, 2500.0), "tamtam": (120.0, 2800.0, 800.0), "gong": (120.0, 750.0, 400.0)}
GROUP_SHELF = {"impact_body": 2500.0, "impact_bd": 2500.0, "anvil": 2500.0, "clank": 2500.0,
               "sus_swell": 2500.0, "tamtam_swell": 1200.0, "reverse": 2500.0, "sus_roll": 2500.0}
for _g, _lst in GROUPS.items():
    for _zd in _lst:
        _zd["hp"] = GROUP_HP.get(_g)
        _zd["bright"] = GROUP_BRIGHT.get(_g)
        _zd["shelf_hz"] = GROUP_BRIGHT[_g][2] if _g in GROUP_BRIGHT else GROUP_SHELF.get(_g, 2500.0)


def zone_id(zd: dict) -> str:
    return f"{zd['lib']}:{zd['rel']}"
