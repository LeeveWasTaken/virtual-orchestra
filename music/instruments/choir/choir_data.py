"""Static data of the procedural choir: part ranges, vowel formant tables, seating.

Vowel formants (F1..F5 Hz, levels dB re F1, bandwidths Hz): the classic soprano / alto / tenor / bass
table published in the Csound manual ("Formant values" appendix), the standard reference set for FOF /
formant singing synthesis. Tenor and bass rows contain the singer's formant cluster (F3..F5 within about
2.3..3.3 kHz, strong); soprano and alto rows do not (sopranos have no pronounced singer's formant: Sundberg,
"The Science of the Singing Voice", 1987). The levels describe a solo (operatic) voice; the choir model
lowers F3..F5 ("choir mode", see choir_voice.ring_db), because choral singers blend with less ring
(Rossing, Sundberg & Ternstrom 1986, solo vs. choir singing).

How the table is used (choir_voice): F1 and F2 run as an all-pole cascade (unity gain at DC: correct
low-frequency behaviour, strong fundamentals, true vowel shapes); F3..F5 run in parallel (Klatt 1980's
parallel branch idea) with the table's levels. A pure five-pole cascade was tried first: it loses 50-90 dB
above 4 kHz (truncated pole series plus the extra pole of the singer's-formant cluster) - see README.

Hum ("m", lips closed): nasal murmur, our own estimate from the nasal-consonant literature (Fujimura 1962:
first nasal formant 250-300 Hz, broad; an anti-resonance from the closed oral cavity near 0.8-1.2 kHz for
/m/; weak, broad higher nasal formants).
"""
from __future__ import annotations

# part: (lowest, highest, tessitura centre) sounding MIDI. Contract: B E2-E4, T C3-A4, A F3-D5, S C4-B5.
PARTS = {
    "B": (40, 64, 50.0),
    "T": (48, 69, 58.0),
    "A": (53, 74, 65.0),
    "S": (60, 83, 72.0),
}
PART_ORDER = ("B", "T", "A", "S")
HUM_TOP = {"B": 62, "T": 67, "A": 72, "S": 79}      # humming above these gets thin and pinched: not allowed

VOWELS = ("a", "e", "i", "o", "u", "m")

# vowel: ((F1..F5 Hz), (A1..A5 dB re F1), (B1..B5 Hz))
FORMANTS = {
    "S": {
        "a": ((800, 1150, 2900, 3900, 4950), (0, -6, -32, -20, -50), (80, 90, 120, 130, 140)),
        "e": ((350, 2000, 2800, 3600, 4950), (0, -20, -15, -40, -56), (60, 100, 120, 150, 200)),
        "i": ((270, 2140, 2950, 3900, 4950), (0, -12, -26, -26, -44), (60, 90, 100, 120, 120)),
        "o": ((450, 800, 2830, 3800, 4950), (0, -11, -22, -22, -50), (70, 80, 100, 130, 135)),
        "u": ((325, 700, 2700, 3800, 4950), (0, -16, -35, -40, -60), (50, 60, 170, 180, 200)),
    },
    "A": {
        "a": ((800, 1150, 2800, 3500, 4950), (0, -4, -20, -36, -60), (80, 90, 120, 130, 140)),
        "e": ((400, 1600, 2700, 3300, 4950), (0, -24, -30, -35, -60), (60, 80, 120, 150, 200)),
        "i": ((350, 1700, 2700, 3700, 4950), (0, -20, -30, -36, -60), (50, 100, 120, 150, 200)),
        "o": ((450, 800, 2830, 3500, 4950), (0, -9, -16, -28, -55), (70, 80, 100, 130, 135)),
        "u": ((325, 700, 2530, 3500, 4950), (0, -12, -30, -40, -64), (50, 60, 170, 180, 200)),
    },
    "T": {
        "a": ((650, 1080, 2650, 2900, 3250), (0, -6, -7, -8, -22), (80, 90, 120, 130, 140)),
        "e": ((400, 1700, 2600, 3200, 3580), (0, -14, -12, -14, -20), (70, 80, 100, 120, 120)),
        "i": ((290, 1870, 2800, 3250, 3540), (0, -15, -18, -20, -30), (40, 90, 100, 120, 120)),
        "o": ((400, 800, 2600, 2800, 3000), (0, -10, -12, -12, -26), (40, 80, 100, 120, 120)),
        "u": ((350, 600, 2700, 2900, 3300), (0, -20, -17, -14, -26), (40, 60, 100, 120, 120)),
    },
    "B": {
        "a": ((600, 1040, 2250, 2450, 2750), (0, -7, -9, -9, -20), (60, 70, 110, 120, 130)),
        "e": ((400, 1620, 2400, 2800, 3100), (0, -12, -9, -12, -18), (40, 80, 100, 120, 120)),
        "i": ((250, 1750, 2600, 3050, 3340), (0, -30, -16, -22, -28), (60, 90, 100, 120, 120)),
        "o": ((400, 750, 2400, 2600, 2900), (0, -11, -21, -20, -40), (40, 80, 100, 120, 120)),
        "u": ((350, 600, 2400, 2675, 2950), (0, -20, -32, -28, -36), (40, 80, 100, 120, 120)),
    },
}

# nasal murmur for the hum (male base, frequencies scaled per part) + the oral anti-resonance (Hz, bw)
_HUM = ((270, 1050, 2150, 2800, 3500), (0, -20, -48, -54, -62), (90, 260, 320, 380, 420))
_HUM_ZERO = (950.0, 160.0)
_HUM_SCALE = {"B": 0.94, "T": 1.0, "A": 1.08, "S": 1.14}


def vowel_formants(part: str, vowel: str):
    """((F1..F5), (A1..A5 dB), (B1..B5), (zero_hz, zero_bw, zero_on 0/1)) for a part and vowel."""
    if vowel == "m":
        s = _HUM_SCALE[part]
        return (tuple(v * s for v in _HUM[0]), tuple(_HUM[1]), tuple(_HUM[2]),
                (_HUM_ZERO[0] * s, _HUM_ZERO[1], 1.0))
    f, a, b = FORMANTS[part][vowel]
    return tuple(f), tuple(a), tuple(b), (_HUM_ZERO[0], _HUM_ZERO[1], 0.0)


# Higher resonances above F5 (not in the table): (Hz above F5, bandwidth Hz, level dB re the vowel's A5).
# Without them the spectrum fell ~40 dB from the singer's formant to 4 kHz (measured), where real voices
# fall ~15 dB. Levels and spacing were tuned so that "aah" at mf follows the long-term-spectrum targets of
# the README (the female F5 levels in the table are very low, hence the large offsets for A and S).
HIGH = {
    "B": ((1100.0, 700.0, -4.0), (2700.0, 1400.0, -14.0)),
    "T": ((1150.0, 700.0, -4.0), (2750.0, 1400.0, -14.0)),
    "A": ((1300.0, 700.0, -4.0), (2900.0, 1400.0, -12.0)),
    "S": ((1300.0, 700.0, 8.0), (2900.0, 1400.0, -2.0)),
}
# floors for the female F4, F5 levels re F3 (dB): the alto table has F4 -16 dB and F5 -40 dB under F3,
# which left a hole at 4-5 kHz (v3: 4 kHz band 17 dB under the target)
FLOOR_RE_F3 = {"A": (-6.0, -16.0)}
# "air": one RBJ high shelf per part (Hz, dB) after the tract, the last few dB of the long-term-spectrum
# fit above 8 kHz (v3: the female top octave was 10-23 dB under the target)
AIR_SHELF = {"B": (7500.0, 5.0), "T": (8000.0, 8.0), "A": (11000.0, 8.0), "S": (10000.0, 14.0)}


# choral vowel colour: the rounded vowels are sung darker in a choir than the solo table suggests
VOWEL_HF_DB = {"a": 0.0, "e": 0.0, "i": 0.0, "o": -4.0, "u": -10.0, "m": 0.0}


# seating (pan -1..+1 inside the choir's own image; the mixer centres the whole choir at width 1.0)
PART_PAN = {"S": -0.30, "A": 0.30, "T": -0.15, "B": 0.15}
# part colour: aspiration (female voices are breathier: posterior glottal chink), vibrato depth scale
PART_BREATH = {"S": 1.25, "A": 1.2, "T": 1.0, "B": 0.95}
PART_VIB = {"S": 1.1, "A": 1.0, "T": 1.0, "B": 0.9}
