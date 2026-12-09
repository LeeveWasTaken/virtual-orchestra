# trumpets: the section and two one-player ids

Three ids, family brass.

| Id | What it is | Range (sounding MIDI) | Polyphony | Recordings |
| --- | --- | --- | --- | --- |
| `trumpets` | a section of three (a3 on one line, divided in chords), v5 | 54-86 (F#3-D6) | 3 | VSCO 2 CE trumpet (CC0). Frozen: its samples were part of The Tithe's golden outputs |
| `trumpet_solo` | one trumpet, open, v1 | 54-86 (F#3-D6) | 1 | TinySOL trumpet in C (Ircam, CC BY 4.0) |
| `trumpet_muted` | one trumpet per note with a straight or a harmon mute, v1 | 55-84 (G3-C6) | 3 | VSCO 2 CE, the same trumpeter with each mute (CC0) |

Part 1 below is the two one-player ids (added 2026-12-07). Part 2 is the section, as it was.
Nobody has heard any of this: every statement is a measurement, and 1.11 says what a measurement cannot tell.

# Part 1: `trumpet_solo` and `trumpet_muted`

```python
from core.registry import create
solo = create("trumpet_solo")
muted = create("trumpet_muted")
solo.render([NoteEvent(74, 0.0, 2.0, 96, "sustain", params={"vibrato": 0.6})], seed=0)
muted.render([NoteEvent(70, 0.0, 1.0, 80, "sustain", params={"mute": "harmon"})], seed=0)
```

Code: `trumpets_solo.py` (the two ids, their calibration), `trumpets_voice.py` (the player: one brass voice, note by
note), `trumpets_voice_calib.py` (measuring recordings, the open model, the mute fit), `trumpets_voice_checks.py` and
`trumpets_solo_checks.py` (tests; `test_trumpets.py` runs them in a second process and adds their rows, prefixed
with the id). Data: `solo_calibration.json` (every recording's measurements, the model, the fits, the level trims),
`solo_measurements.json` (the tables below). Auditions: `audition/trumpet_solo_v1.*`, `audition/trumpet_muted_v1.*`.

    python music/instruments/trumpets/trumpets_solo.py            # measure, fit, level trims: about 5 minutes
    python music/instruments/trumpets/trumpets_solo.py --levels   # the level trims only, after an engine change
    python music/instruments/trumpets/make_audition.py trumpet_solo | trumpet_muted

## 1.1 The mutes were dropped once. Why, and why they are back

`music/REPORT.md` lists "muted horns, muted trumpets" under "dropped as unconvincing". This folder's own record
(Part 2, "Ranges") says something narrower: the straight and harmon recordings were measured as a candidate for the
section's SOFT colour, and they are "nasal and bright (spectral centroid 1.5-3.8 kHz against 0.4-1.4 kHz for the
open soft take): the opposite of the veiled, distant soft colour asked for". They were not found bad as mutes. They
were found to be the wrong tool for a veiled pianissimo, and nobody built them as what they are.

What stood in the way of using them as they are, measured now (1.3):

* two dynamics per note, and not the same two from note to note (the "soft" straight recordings sit anywhere from
  effort 0.24 to 0.53 on the open trumpet's scale, the "loud" ones from 0.52 to 0.90);
* soft recordings played as accents (the level overshoots the held level by 5 to 10 dB in the first 100 ms);
* eight recorded notes for two and a half octaves;
* no short notes at all.

A sampler that plays these files as they are steps in brightness from key to key and has no pp, no ff and no
staccato. That would have been unconvincing. This build does not play them as they are: it places every recording
on one measured scale of effort, treats the mute as a filter, and takes softer, louder and transposed notes from a
model that was itself measured (1.5). Whether that is better is a question of numbers, and they are in 1.8: the
colour moves by at most 0.29 (straight) and 0.51 octaves (harmon) of centroid from one
semitone to the next, loudness rises with every velocity step on every semitone, and a run of staccato notes lands
+0.1 to +0.7 dB from the held note at p, f and ff. What the numbers cannot say is in 1.11.

## 1.2 What differs from `trumpets` with `players` = 1

`trumpet_solo` is not the section's first player under another name.

| | `trumpets`, `params.players` = 1 | `trumpet_solo` |
| --- | --- | --- |
| Player and room | VSCO's trumpeter, stereo pair with the room | another player, a trumpet in C, one close microphone, dry (Ircam) |
| Recorded notes | 10 (F3-C6); the others are transposed up to 2 semitones | every semitone F#3-D6 (33) |
| Recorded dynamics | 2: soft and mf (on TinySOL's scale they sit at 0.02-0.22 and 0.40-0.67, measured) | 3: pp, mf, ff |
| ff | the mf recording plus an EQ lift and a steepening model | a recorded ff (G3-C6; F#3, C#6 and D6 take the neighbour's, 1-2 semitones) |
| Between two dynamics | one recording, a shelf, a veil | one recording, moved partial by partial onto the spectrum measured at that dynamic |
| Attack | the recording's own, lifted by a gain curve from mf up | the recording's own bloom, played faster (no gain on a tone that is not there yet) |
| Staccato | 66 recorded short notes | made from the held recording (TinySOL has no short notes): 1.11, point 1 |
| Marcato | a short recording laid over a held one (two tongues may show) | one recording; the accent is level and timbre |
| Slur | 30 ms crossfade, pitch scoop | the old note glides, the new one enters in phase with it, 24 ms |
| Vibrato | `params.vibrato`, +-14 cents at 5 Hz | `params.vibrato`, +-20 cents at 5.3 Hz, rate and delay adjustable, a little level movement with it |
| Notes at once | 3 | 1 (a second note is a `PlayabilityError`) |
| Level | 5.3 dB under the a3 unison | calibrated alone: -20 LUFS at velocity 96 on every semitone |
| Needs | VSCO 2 CE | TinySOL (CC BY 4.0: a credit) |

## 1.3 What the recordings hold (measured, `solo_calibration.json`)

Measured per recording by `trumpets_voice_calib.measure_take`: onset, held part, tuning (median of a YIN track) and
how far the pitch moves inside the note (5th and 95th percentile), loudness of the body (K-weighted, "LK"), noise
(energy between the partials over energy at them, 0.6 f0 to 10 kHz), L/R correlation, how long the attack takes to
come within 2 dB of the held level, how far it overshoots it, and the level of every partial up to 15 kHz (channels
measured apart and their powers averaged; a partial is trusted when it stands 9 dB out of the floor beside it).

**The open trumpet (TinySOL, `Brass/Trumpet_C/ordinario`, 96 files, 44.1 kHz 16 bit mono, about 6 s each).**

| | pp | mf | ff |
| --- | --- | --- | --- |
| Notes | F#3-D6, every semitone (33) | F#3-D6 (33) | G3-C6 (30); none for F#3, C#6, D6 |
| Loudness of the body (LK), median (range) | -45.8 (-53.0..-33.3) | -33.3 (-41.6..-27.0) | -22.2 (-28.5..-18.8) |
| Peak (dBFS) | -44.6..-28.7 | -30.5..-21.5 | -14.7..-5.7 |
| Tuning (cents), range; mean of the absolute | -8.8..+10.5; 4.0 | -6.6..+8.6; 2.6 | -14.9..+8.7; 5.7 |
| Pitch inside a note, 5th / 95th percentile (median) | -5.1 / +4.8 | -3.7 / +3.4 | -5.4 / +6.2 |
| Within 2 dB of the held level after, median (range) | 90 ms (25..410) | 235 ms (35..450) | 88 ms (10..265) |
| Noise between the partials (dB re the partials) | -38 (-43..-33) | -36 (-39..-32) | -29 (-39..-27) |

41 of the 96 files were retuned by their makers (the file name says by how many cents, up to 39) and 4 are a
neighbour's recording moved a semitone (G#3 ff, A#3 ff, B3 ff, E5 mf). The three dynamics are real ones: 23.6 dB
between pp and ff in the median. They are not even from note to note: the ff of D#4, E4 and F4 is duller
(centroid 4.5 to 5.4 times the fundamental) than D4's and G4's (7.9 and 6.7), and quieter (-27 to -28 LK against
-26 and -21). The notes bloom slowly: a staccato cannot be cut out of them as they are.

**The same trumpeter as the section, with a straight mute (VSCO 2 CE, `Brass/Trumpet/straightM-sus`, 16 files,
44.1 kHz 16 bit stereo).** "s" is the effort the fit gives the recording (1.5): its place on the open trumpet's
scale, where pp = 0.20, mf = 0.55, ff = 0.92.

| Note | Layer | Held (s) | Tuning (c) | Drift p5/p95 (c) | Level (LK) | Peak (dBFS) | Noise (dB) | L/R corr | Within 2 dB after (ms) | Attack overshoot (dB) | Effort s | Fit rms (dB) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A#3 (58) | v1 | 8.3 | -0.7 | -12/+14 | -43.9 | -34.7 | -20 | 0.74 | 60 | +7 | 0.32 | 4.5 |
| A#3 (58) | v3 | 5.3 | +0.2 | -11/+7 | -28.4 | -17.6 | -20 | 0.72 | 20 | +3 | 0.64 | 2.1 |
| C4 (60) | v1 | 7.9 | +0.3 | -6/+6 | -47.8 | -37.9 | -18 | 0.48 | 120 | +5 | 0.35 | 3.6 |
| C4 (60) | v3 | 5.9 | +1.3 | -8/+4 | -29.9 | -20.7 | -19 | 0.57 | 25 | +1 | 0.62 | 2.5 |
| D4 (62) | v1 | 8.9 | +0.5 | -4/+5 | -49.5 | -33.3 | -18 | 0.67 | 30 | +10 | 0.24 | 4.1 |
| D4 (62) | v3 | 8.6 | +0.5 | -4/+5 | -28.7 | -21.6 | -17 | 0.68 | 30 | -0 | 0.52 | 3.9 |
| G4 (67) | v1 | 8.8 | +0.1 | -6/+5 | -39.4 | -29.1 | -24 | 0.48 | 20 | +8 | 0.35 | 6.2 |
| G4 (67) | v3 | 8.5 | -0.3 | -4/+5 | -20.2 | -13.8 | -33 | 0.68 | 55 | +1 | 0.80 | 3.1 |
| A#4 (70) | v1 | 9.1 | +0.3 | -6/+5 | -40.2 | -29.5 | -26 | 0.33 | 20 | +7 | 0.32 | 5.8 |
| A#4 (70) | v3 | 8.0 | +0.0 | -3/+3 | -21.6 | -15.0 | -34 | 0.49 | 25 | +3 | 0.73 | 3.6 |
| D5 (74) | v1 | 8.3 | +1.1 | -6/+3 | -32.1 | -18.8 | -25 | 0.18 | 15 | +8 | 0.53 | 4.8 |
| D5 (74) | v3 | 6.4 | +0.8 | -6/+4 | -19.8 | -10.4 | -31 | 0.40 | 40 | +4 | 0.90 | 3.6 |
| F5 (77) | v1 | 8.5 | +0.4 | -4/+3 | -33.8 | -20.1 | -27 | 0.76 | 10 | +9 | 0.35 | 5.8 |
| F5 (77) | v3 | 6.3 | +0.3 | -3/+3 | -17.0 | -7.6 | -30 | 0.73 | 15 | +5 | 0.83 | 1.8 |
| A5 (81) | v1 | 8.1 | +0.5 | -5/+5 | -29.6 | -17.0 | -29 | 0.50 | 35 | +7 | 0.46 | 4.6 |
| A5 (81) | v3 | 6.1 | +0.3 | -3/+2 | -16.8 | -9.4 | -31 | 0.42 | 50 | +0 | 0.89 | 3.5 |

**With a harmon mute (`Brass/Trumpet/harmonM-sus`, 16 files).**

| Note | Layer | Held (s) | Tuning (c) | Drift p5/p95 (c) | Level (LK) | Peak (dBFS) | Noise (dB) | L/R corr | Within 2 dB after (ms) | Attack overshoot (dB) | Effort s | Fit rms (dB) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A#3 (58) | v1 | 5.1 | +0.1 | -8/+7 | -48.5 | -39.8 | -25 | 0.97 | 10 | +3 | 0.34 | 4.5 |
| A#3 (58) | v3 | 5.1 | -0.5 | -5/+5 | -33.8 | -23.8 | -23 | 0.96 | 30 | -0 | 0.65 | 5.7 |
| C4 (60) | v1 | 6.2 | +0.4 | -7/+6 | -45.5 | -36.2 | -28 | 1.00 | 65 | +2 | 0.30 | 2.9 |
| C4 (60) | v3 | 5.4 | -0.8 | -4/+8 | -34.6 | -25.2 | -21 | 0.93 | 25 | +4 | 0.62 | 4.5 |
| D#4 (63) | v1 | 5.0 | +0.3 | -9/+7 | -45.8 | -40.9 | -28 | 0.94 | 25 | +0 | 0.35 | 5.2 |
| D#4 (63) | v3 | 4.6 | +0.1 | -3/+3 | -34.0 | -26.6 | -28 | 0.89 | 25 | +1 | 0.60 | 4.9 |
| G#4 (68) | v1 | 5.0 | +0.9 | -4/+4 | -47.6 | -38.1 | -28 | 0.95 | 25 | +4 | 0.27 | 3.7 |
| G#4 (68) | v3 | 4.6 | -0.6 | -4/+6 | -27.6 | -18.8 | -27 | 0.80 | 225 | -1 | 0.72 | 6.1 |
| A#4 (70) | v1 | 7.3 | +0.6 | -5/+4 | -46.1 | -38.7 | -26 | 0.90 | 25 | +6 | 0.39 | 6.2 |
| A#4 (70) | v3 | 6.5 | +0.3 | -3/+4 | -23.0 | -12.4 | -33 | 0.77 | 50 | +1 | 0.83 | 5.3 |
| D5 (74) | v1 | 8.4 | +0.5 | -5/+4 | -43.4 | -33.3 | -27 | 0.82 | 10 | +8 | 0.49 | 6.5 |
| D5 (74) | v3 | 6.1 | -0.3 | -5/+7 | -21.6 | -14.1 | -31 | 0.74 | 150 | -1 | 0.85 | 7.3 |
| F5 (77) | v1 | 6.6 | +0.4 | -5/+6 | -36.4 | -26.5 | -28 | 0.85 | 30 | +4 | 0.53 | 5.6 |
| F5 (77) | v3 | 5.7 | -0.1 | -5/+5 | -19.5 | -13.7 | -32 | 0.81 | 30 | +1 | 0.96 | 5.1 |
| A5 (81) | v1 | 7.2 | -0.2 | -6/+6 | -30.7 | -24.0 | -28 | 0.71 | 130 | -2 | 0.56 | 4.8 |
| A5 (81) | v3 | 4.0 | -0.2 | -9/+4 | -19.8 | -11.9 | -30 | 0.51 | 45 | +2 | 0.84 | 5.0 |

What this says:

* **Notes.** Eight recorded notes per mute between A#3 and A5, two dynamics each. Nothing below A#3, nothing above
  A5, no short notes, no round robins. (The file names are an octave low; the SFZ's keys are right.)
* **Dynamics.** The two layers are 12 to 21 dB apart in recorded level (straight) and 11 to 23 dB (harmon). They
  are not the same two dynamics on every note: the soft straight recordings sit at s = 0.24 to 0.53, the loud ones
  at 0.52 to 0.90; harmon 0.27 to 0.56 and 0.60 to 0.96. On the low notes (A#3 to D4, D#4) the "loud" recording is
  an mf (s 0.52 to 0.65): a muted ff down there was never recorded. Above A#4 it is an f to ff (0.73 to 0.96).
* **Tuning.** Good: every recording within 1.3 cents of its note in the median. Inside a note the pitch moves by
  +-3 to +-14 cents (the low soft ones most).
* **Noise.** The three lowest straight notes are noisy at both dynamics: -17 to -20 dB between the partials (the
  open pp recordings: -38). It does not fall when the note is 15 dB louder, so it is the mute's own hiss and the
  room, not the recorder's floor. From G4 up -24 to -34 dB. The harmon: -21 to -33 dB.
* **Attacks.** The loud straight recordings start firmly (within 2 dB after 15 to 55 ms). The soft ones are played
  as accents: 5 to 10 dB over their held level in the first 100 ms. Two loud harmon recordings arrive late (G#4
  after 225 ms, D5 after 150 ms).
* **Stereo.** The straight recordings are wide: L/R correlation 0.18 to 0.76. The harmon 0.51 to 1.00.
* **Against his own open trumpet** (no model: each muted recording against the same player's open recording of
  the same note whose recorded loudness is nearest; share of the partials' power per band, muted minus open, median
  and range over 12 pairs; the open recordings are softer in effort, so this is the mute AND some effort):

  | | below 0.5 kHz | 0.5-1 kHz | 1-2 kHz | 2-4 kHz | 4-8 kHz |
  | --- | --- | --- | --- | --- | --- |
  | straight | -12 (-23..-6) | -7 (-14..+0) | +4 (-6..+11) | +15 (+5..+28) | +19 (+13..+46) |
  | harmon | -0 (-16..+2) | -11 (-27..-3) | -6 (-25..+1) | +20 (+5..+34) | +34 (+7..+45) |

## 1.4 Ranges, articulations, params

| Id | Range | Recorded | Stretched |
| --- | --- | --- | --- |
| `trumpet_solo` | F#3-D6 (54-86) | every semitone at pp and mf; ff from G3 to C6 | at ff only: F#3 is G3's ff recording 1 semitone lower, C#6 and D6 are C6's 1 and 2 semitones higher |
| `trumpet_muted`, straight | G3-C6 (55-84) | A#3 C4 D4 G4 A#4 D5 F5 A5 | G3-A3: the A#3 recording 3 to 1 semitones lower. A#5-C6: the A5 recording 1 to 3 higher. Between two recorded notes: the nearer one, at most 2 semitones; at ff E4 and B4 take the next note above, 3 semitones lower, because its recording is louder |
| `trumpet_muted`, harmon | G3-C6 (55-84) | A#3 C4 D#4 G#4 A#4 D5 F5 A5 | the same at both ends; in between at most 2 semitones; at ff F4 and G4 take the next recorded note above, 3 semitones lower |

Never more than 3 semitones. A stretched recording is not a plain transposition: its partials are set to the levels
the model has at the new pitch, so the mute's resonances stay where they are (1.5). The limits are the recordings':
a muted trumpet can play lower and higher than these two sets of files go.

**Which dynamics are recordings and which are the model** (`trumpet_muted`; s from the table in 1.3, velocity =
127 s). Between a note's two recordings the dynamic is one of them moved toward the other. Beyond them it is the
model:

| Recorded note | straight: soft / loud recording at velocity | harmon |
| --- | --- | --- |
| A#3 | 41 / 81 | 43 / 83 |
| C4 | 44 / 79 | 38 / 79 |
| D4 (straight), D#4 (harmon) | 30 / 66 | 44 / 76 |
| G4, G#4 | 44 / 102 | 34 / 91 |
| A#4 | 41 / 93 | 50 / 105 |
| D5 | 67 / 114 | 62 / 108 |
| F5 | 44 / 105 | 67 / 122 |
| A5 | 58 / 113 | 71 / 107 |

So a muted pp (velocity below about 30 to 70, by note) and a muted ff on the low notes (above velocity 66 to 83
from A#3 to D#4) are the nearest recording plus the open trumpet's measured change of spectrum between those two
dynamics, and the level from the level curve. The lift this needs is limited to 15 dB per partial.
`trumpet_solo` needs the model only below velocity 25 and above 117, and for the three ff notes named above.

| Articulation | What it is |
| --- | --- |
| `sustain` | held note; velocity x `expr` sets level and timbre, continuously. The attack is soft at p and firm from mf up, and firm on any note shorter than 0.16 s. Release 0.16 s (muted 0.20 s) |
| `legato` | slurred from the previous note when that ended within 40 ms of this start (1.5). A legato note with nothing to slur from is a `sustain` |
| `marcato` | a firm attack, an accent of 4 dB that is held 50 ms and decays (time constant 0.12 s) into a body 1.5 dB under a plain note, brighter at the attack (+0.10 in dynamic). One recording: no second tongue |
| `staccato` | a firm attack; the note sounds 65 % of its written length (at least 60 ms, at most 1 s) and stops in 45 ms. Made from the held recording's beginning; repeated notes alternate between the recordings of neighbouring notes |

| `params` | Default | Meaning |
| --- | --- | --- |
| `mute` (`trumpet_muted`) | `"straight"` | `"straight"` or `"harmon"`, note by note. Anything else is a `PlayabilityError` |
| `vibrato` | 0 | 0..1 (up to 1.5): depth, +-20 cents at 1. Off unless asked for. It starts 0.25 s after the attack and grows over 0.35 s; a slurred note carries it on. Not on staccato |
| `vibrato_rate` | 5.3 | Hz |
| `vibrato_delay` | 0.25 | s |
| `detune` | 0 | cents |
| `legato` | False | same as the articulation |

`expr` works on every held articulation. Polyphony: `trumpet_solo` 1 (a second note is refused), `trumpet_muted` 3,
one player per note (no a2 or a3 doubling on one note: write it as two notes if wanted; two desks on one pitch are
the same recording twice, 2 cents and a few ms apart, 3.1 dB over one). Tails 0.4 and 0.45 s. No key map.
`trumpet_solo` needs TinySOL installed; `trumpet_muted` plays VSCO 2 CE only (the model's numbers are in
`solo_calibration.json`).

## 1.5 How a note is made (`trumpets_voice.py`)

The player knows nothing about trumpets: it is given a set of sustained recordings (a "colour": open, straight,
harmon), what the calibration measured on them, and a few playing constants.

**One recording per note.** Never two mixed (two takes of one pitch beat against each other). It is prepared once:
trimmed to its onset; read along its measured pitch curve, so that every stretch of it sounds at its key (the
recordings are +-15 cents off and move by 5 to 30 cents inside a note; afterwards every note is within 1 cent,
1.8); levelled (the held part by a 0.15 s envelope, an overshooting attack capped); the two channels brought to
equal power and to an L/R correlation of at least 0.5 (the straight recordings go down to 0.18; a seat that
narrows the image would take a different amount from each of them); one loudness for all; and a **phase clock**:
the unwrapped phase of the fundamental, sample by sample.

**Time: the reader may jump.** Two reading heads; a jump is always a whole number of cycles of the fundamental (the
phase clock says where that is) and the heads crossfade. Two things are jumps:

* *A firm attack.* TinySOL's notes bloom: they come within 2 dB of their level after 90 ms (pp), 235 ms (mf) and
  88 ms (ff) in the median, the slowest after 450 ms. A real tongued short note (VSCO's 66 staccato recordings,
  measured for this) is within 6 dB of its peak after 16 to 22 ms and within 3 dB after 26 to 34 ms (medians of
  its three dynamics). So the bloom is **played faster**: the first 6 ms as recorded, then one jump per cycle
  until the recording's level is within 5 dB of its held level for good, in 14 ms (firm), up to 60 ms (soft),
  11 ms (staccato). It is the recording's own path of level and brightness, shortened; no gain is put on a tone
  that is not there yet. How firm:
  fully for staccato and marcato; for a held note rising from dynamic 0.30 to 0.62 (velocity 38 to 79), and fully
  for any note shorter than 0.16 s (none above 0.40 s). The softest attacks also fade in (2 ms to 22 ms on the open
  trumpet, to 47 ms with a mute, whose recordings start hard even when soft). No two tongues are alike: the
  attack's length varies by +-18 % and the colour by +-0.012 of dynamic from note to note (from the seed).
* *A loop*, for a note that outlasts the recording's held part (4 to 9 s): back by whole cycles, 50 ms crossfade,
  equal power when the two sides of the seam do not match.

Pitch is the reading rate: the desk's tuning, a slow drift (+-1.2 cents), vibrato, the glide of a slur.

**Timbre: a model of the spectrum at every dynamic and pitch.** The dynamic is d = velocity / 127 x `expr`.

    target(d, p)[k]  =  O(d, p)[k]  +  M(k f0)  +  keep x R(d, p)[k]            k = partial number

* **O, the open trumpet.** TinySOL's 96 recordings give the level of every partial at pp, mf and ff on every
  semitone. They are smoothed over +-2 semitones (partial by partial; a partial lost in a recording's noise floor
  does not vote) and placed at d = 0.20, 0.55 and 0.92. Between two dynamics the levels are interpolated in dB;
  below pp the pp-to-mf slope continues, above ff 60 % of the mf-to-ff slope.
* **M, the mute, as a linear filter.** For each mute ONE transfer curve (a value every sixth of an octave) and one
  "effort" s per recording are fitted so that  levels(recording)[k] = O(s, key)[k] + M(k f0) + a constant. The fit
  uses the partials and, weakly, the recorded loudness. It answers two questions at once: what the mute does
  (1.6), and which dynamic of the open trumpet each muted recording corresponds to (1.3: the s column). For the
  open id M is 0 and s is the layer's d.
* **R, what a recording has beyond that.** The difference between a recording and O + M at its own s and key,
  interpolated between the recordings (in pitch and in dynamic). `keep` says how much of it is played: 0.3 on the
  open trumpet (its 96 recordings are one per semitone and dynamic, and differ: R smooths them), 0.85 with a mute
  (the recordings are far apart; R is interpolated between them, so the colour is continuous without smoothing).

The recording is moved onto the target by a **zero-phase FIR** whose gain is given at the partials:
gain[k] = target(d, p)[k] - levels(recording)[k], limited to -48..+15 dB; a partial lost in the recording's floor
takes its neighbours' gain but is never lifted; above 7 kHz lifts fade out (11 kHz: none), cuts do not. So:

* a recording at its own key and dynamic gets (1 - keep) of R removed and nothing else;
* a transposed recording gets its partials put where the MUTE's resonances are at the new pitch (a plain
  transposition would carry them along);
* a dynamic nobody recorded is the nearest recording plus the open trumpet's measured change of spectrum. This is
  the "measured model" for softer and louder muted notes (1.4 says where it starts);
* a dynamic that moves inside a note (`expr`, a marcato's accent) blends filter outputs of the SAME recording at
  dynamics 0.1 apart. All filters are zero-phase, so the outputs add in phase; the small loss of a blend of two
  different spectra is computed from the partials and given back.

Which recording: the nearest recorded note (`trumpet_solo`: the note itself); between two recorded dynamics the
louder one plays from 35 % of the way up (a bright recording is cut rather than a dark one lifted far); a note that
was not recorded as loud as it is asked for gives way to a neighbour that was (one semitone weighs like 0.05 of
dynamic). Repeated short notes alternate between the recordings of neighbouring notes (all moved onto the same
target, so the colour does not alternate).

**Three levellers that follow the recording.** (a) A recording that swells by 3 dB inside the note is brighter
there. The leveller takes the swell out of the level; the same deviation is taken out of the timbre, as a shift of
the dynamic. How strongly was measured on the recordings themselves (level above the 3rd partial against the level
of the whole tone, along each recording): the open trumpet 1.67 dB per dB (the model says 1.62: full strength),
the straight mute 1.13 (model 1.68: 19 % strength), the harmon 1.24 (model 2.15: 21 %). (b) An attack is brighter
than its body, and a filter that lifts the upper partials by 10 dB makes it louder than the body. So the level of
the recording's first moments THROUGH each filter is measured (K-weighted, 30 ms) and brought to the held level:
cut from the first sample, lifted only after the bloom, for 0.15 s and fading over 0.3 s. (c) After that the
BODY: a recording's upper partials come and go (the harmon's buzz most of all) while its level stays put, and
through a filter that lifts them that is loudness: a harmon note moved by 2.4 dB twice a second. So every
partial's level along each recording is kept (0.2 s windows), the loudness through each filter follows from it,
and it is levelled (+-6 dB at most).

**Level.** Every filter is scaled to keep the K-weighted loudness of the partials. Then the level curve (the
section's: d 0 / 0.236 / 0.5 / 0.756 / 0.945 / 1 -> -27 / -17.4 / -8.3 / 0 / +3.1 / +3.7 dB) and a **measured trim**
for every pitch and every recording that can play it (`solo_calibration.json`, "trims"): held notes over the
dynamics, and short notes as a run of five staccato sixteenths, which must read the held note's loudness.
One pass: the level is linear in the trim.

**Slur.** A note that starts within 40 ms of the previous note's end continues it: the old note glides to the new
pitch in 30 ms, the new recording enters past its attack, shifted by a fraction of a cycle so that its fundamental
is in phase with the old one (the two phase clocks), and they crossfade over 24 ms.

**`trumpet_solo` only: six all-pass sections.** A close, dry recording of a loud low trumpet is a train of pulses:
15 dB between peak and loudness at velocity 127 (F#3). The all-passes (250 Hz to 8 kHz) spread the partials'
phases; the spectrum is untouched; 7.9 dB. On the muted recordings (a room is in them) they gain 1 dB and are off.

**`trumpet_muted`: three desks.** One player per note. A chord's top note goes to desk 1; a slurred note stays with
its player. Desks 2 and 3 are 3.5-6.5 and 5.6-10.4 ms late, +-1.5 to 2.9 cents off, up to 0.6 dB softer, and sit
0.15 left and right (all from the seed, constant through a piece). Every player is calibrated alone: three notes
are 4.7 (straight) and 5.4 (harmon) dB louder than one.

## 1.6 What each mute does (measured)

**As fitted** (`solo_calibration.json`, "transfer": one curve per mute for all its recordings, in dB against the
open model, here re its value at 630 Hz):

| Hz | 250 | 400 | 630 | 800 | 1000 | 1250 | 1600 | 2000 | 2500 | 3200 | 4000 | 5000 | 6300 | 8000 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| straight | -6 | 0 | 0 | -1 | 0 | +1 | +3 | +10 | +12 | +13 | +11 | +10 | +11 | +14 |
| harmon | +23 | +12 | 0 | -4 | -9 | -15 | -7 | +8 | +18 | +14 | +14 | +18 | +20 | +22 |
| the same player's open trumpet, fitted the same way | +4 | 0 | 0 | -2 | -3 | -4 | -3 | -1 | +2 | +3 | +2 | 0 | +2 | +3 |

The last row is the check on the method: between 250 Hz and 8 kHz VSCO's open trumpet differs from the TinySOL
model by no more than 4 dB (another trumpet, another room), so what the mute rows show is the mute.

* **Straight mute: the nasal edge.** Nothing changes up to 1.25 kHz; from 2 kHz up everything is 10 to 14 dB
  stronger against the body. Said the other way round, as a mute works: the body under 1.6 kHz is taken down by
  10 dB or more and the edge is left.
* **Harmon mute: the thin buzz.** A hole between 0.8 and 1.6 kHz (15 dB deep at 1.25 kHz against 630 Hz, 33 dB
  against 2.5 kHz), the fundamental region left standing (+12 to +23 dB below 400 Hz against 630 Hz), and a buzz
  from 2.5 kHz up that is 14 to 22 dB over the 630 Hz level. Two of the loud recordings (A#4, D5) carry a seventh
  to a fifth of their energy above 8 kHz: that is in the files, not made here.

**As played** (the checks: `trumpet_muted` against `trumpet_solo` at the same pitch and velocity, five pitches,
velocity 64 and 110; share of the energy in a band, muted minus open):

| Mute | Band | Median | Range |
| --- | --- | --- | --- |
| straight | 0-1000 Hz | -5.9 dB | -11.0..-2.8 dB |
| straight | 2000-8000 Hz | +5.5 dB | +2.9..+10.9 dB |
| harmon | 600-1600 Hz | -16.7 dB | -22.5..-11.8 dB |
| harmon | 2000-8000 Hz | +5.3 dB | +3.0..+14.3 dB |

**A recording at its own key and dynamic keeps its colour**: the largest change in any of six bands is
2.6 dB (straight) and 2.2 dB (harmon); the timbre filter moves no strong partial by more
than 2.1 / 2.0 dB there.

## 1.7 Sources and licences

| Library | Licence | Files | Used for |
| --- | --- | --- | --- |
| TinySOL (Ircam: Cella, Ghisi, Lostanlen, Levy, Fineberg, Maresz), `core.paths.library("tinysol")` | **CC BY 4.0** (credit required; `CREDITS.md` has it) | `Brass/Trumpet_C/ordinario/TpC-ord-*.wav`, 96 files | PLAYED by `trumpet_solo`; MEASURED as the dynamic model of both ids |
| VSCO 2 CE (Versilian Studios), `library("vsco2ce")` | **CC0 1.0** | `TrumpetStraightMuteSus.sfz` -> `Brass/Trumpet/straightM-sus/` (16 files); `TrumpetHarmonMuteSus.sfz` -> `Brass/Trumpet/harmonM-sus/` (16 files) | PLAYED by `trumpet_muted` |
| VSCO 2 CE | CC0 1.0 | `TrumpetSus.sfz` (20 files), `TrumpetStac.sfz` (66 files) | measured only: the same player without a mute (1.3, 1.6), and what a real short note is (1.5) |

Everything else is our own code. Copied from core (which stays read-only): `trumpets_voice._read` is
`core.resample._core` with a position array, an explicit step and a weight that lets it skip silent samples; it
uses core's Kaiser table unchanged. No impulse response, no preset, no other recording.

No disk cache of its own: prepared recordings live in memory (at most 72, about 3.5 MB each). The only cache on
disk is `core.samples.load_sample`'s (the 48 kHz copies of the library files, keyed by file and size).

## 1.8 Measurements (`solo_measurements.json`; `test_results.json`, the rows prefixed with an id)

`python music/vo.py test trumpets`: 512 rows, 0 failures, about 4 minutes (two processes). 393 rows are new:
`trumpet_solo` 129, `trumpet_muted` with the straight mute 130, with the harmon 130, and 4 on `params.mute`.

119 rows are the section's, and the section renders as before: 30 note lists (every articulation every 5
semitones, a staccato run, a crescendo) hash the same from the untouched folder of the last commit and from this
one, and The Tithe's 97 outputs are byte-identical (`vo golden`). Four of its rows nevertheless read differently
from the committed `test_results.json`: pitch staccato G5 1.80 -> 2.76 c, C6 -0.25 -> 0.04 c, D6 0.50 -> 0.48 c and
their summary (worst 2.29 -> 2.76 c). The untouched folder reads 2.76 / 0.04 / 0.48 too: the committed file was
older than the code it sat beside. All other section rows are unchanged, the render-time row apart.

**Velocity to loudness, held note** (LUFS momentary max of a 0.9 s note; median, lowest and highest over every
semitone of the range):

| Velocity | 16 | 28 | 40 | 52 | 64 | 76 | 88 | 96 | 104 | 112 | 120 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `trumpet_solo` | -42.1 | -38.3 | -34.9 | -31.7 | -28.4 | -25.4 | -22.3 | -20.3 | -19.2 | -18.2 | -17.2 | -16.6 |
| lowest | -42.2 | -38.3 | -35.0 | -31.7 | -28.5 | -25.4 | -22.4 | -20.3 | -19.3 | -18.2 | -17.2 | -16.6 |
| highest | -42.1 | -38.2 | -34.8 | -31.6 | -28.4 | -25.3 | -22.2 | -20.2 | -19.1 | -18.1 | -17.1 | -16.5 |
| `trumpet_muted straight` | -42.1 | -38.3 | -35.0 | -31.7 | -28.4 | -25.4 | -22.3 | -20.3 | -19.4 | -18.5 | -17.6 | -17.1 |
| lowest | -42.2 | -38.4 | -35.0 | -31.8 | -28.8 | -25.8 | -22.7 | -20.7 | -19.8 | -19.0 | -18.1 | -17.6 |
| highest | -42.0 | -38.1 | -34.9 | -31.6 | -28.3 | -25.2 | -22.2 | -20.1 | -19.3 | -18.4 | -17.6 | -17.1 |
| `trumpet_muted harmon` | -42.1 | -38.3 | -34.9 | -31.6 | -28.4 | -25.4 | -22.3 | -20.2 | -19.4 | -18.5 | -17.7 | -17.1 |
| lowest | -42.2 | -38.3 | -35.0 | -31.8 | -28.8 | -25.8 | -22.7 | -20.5 | -19.6 | -18.8 | -17.9 | -17.4 |
| highest | -42.0 | -38.2 | -34.8 | -31.6 | -28.3 | -25.2 | -22.2 | -20.1 | -19.1 | -18.4 | -17.6 | -17.1 |

**One staccato note** (its loudest 100 ms, LUFS; what is levelled is a RUN of staccato notes, below):

| Velocity | 16 | 28 | 40 | 52 | 64 | 76 | 88 | 96 | 104 | 112 | 120 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `trumpet_solo` | -39.5 | -35.7 | -32.4 | -29.1 | -25.8 | -22.7 | -19.8 | -17.7 | -16.7 | -15.6 | -14.6 | -13.9 |
| lowest | -39.7 | -35.9 | -32.8 | -29.1 | -25.9 | -22.9 | -20.2 | -18.1 | -17.1 | -16.1 | -15.0 | -14.4 |
| highest | -39.4 | -35.6 | -32.2 | -28.9 | -25.6 | -22.6 | -19.6 | -17.6 | -16.5 | -15.4 | -14.4 | -13.8 |
| `trumpet_muted straight` | -39.8 | -35.8 | -32.4 | -29.1 | -25.9 | -22.9 | -19.8 | -17.8 | -16.8 | -15.9 | -15.1 | -14.6 |
| lowest | -40.1 | -36.2 | -32.8 | -29.6 | -26.3 | -23.2 | -19.9 | -17.9 | -17.0 | -16.1 | -15.2 | -14.8 |
| highest | -39.3 | -35.5 | -32.2 | -29.0 | -25.8 | -22.7 | -19.6 | -17.6 | -16.7 | -15.8 | -14.9 | -14.4 |
| `trumpet_muted harmon` | -39.7 | -35.8 | -32.4 | -29.2 | -25.9 | -22.9 | -19.8 | -17.7 | -16.8 | -15.9 | -15.1 | -14.6 |
| lowest | -40.4 | -36.2 | -32.9 | -29.5 | -26.2 | -23.1 | -19.9 | -17.8 | -16.9 | -16.0 | -15.2 | -14.7 |
| highest | -39.6 | -35.5 | -32.2 | -28.8 | -25.8 | -22.7 | -19.5 | -17.4 | -15.7 | -14.9 | -13.8 | -13.3 |

Smallest step between two neighbouring velocities on any semitone: `trumpet_solo` +0.57 dB held, +0.58 dB staccato (363 steps each); `trumpet_muted straight` +0.42 dB held, +0.48 dB staccato (330 steps each); `trumpet_muted harmon` +0.46 dB held, +0.44 dB staccato (330 steps each).

**Runs of short notes at p, f and ff** (velocity 50 / 96 / 120; notes sounding 88 % of their slot, as
`music/perform/response.py` measures them; dB against the held note at the same velocity, 400 ms meter):

| Id | Pitch | Dynamic | Held (LUFS) | sustain 0.10 s | 0.14 s | 0.20 s | 0.28 s | staccato 0.14 s | 0.28 s | marcato 0.14 s | 0.28 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `trumpet_solo` | D4 | p | -32.0 | -0.8 | -0.7 | -0.6 | -0.8 | +0.2 | +0.6 | +0.8 | +0.1 |
| `trumpet_solo` | D4 | f | -19.9 | -0.7 | -0.7 | -0.6 | -0.7 | +0.1 | +0.4 | +1.0 | +0.3 |
| `trumpet_solo` | D4 | ff | -16.8 | -0.5 | -0.6 | -0.5 | -0.6 | +0.1 | +0.4 | +1.0 | +0.3 |
| `trumpet_solo` | A#4 | p | -32.0 | +0.4 | -0.8 | -0.3 | -0.8 | +0.2 | +0.5 | +0.8 | +0.3 |
| `trumpet_solo` | A#4 | f | -20.0 | +0.1 | -1.1 | -0.7 | -1.0 | +0.1 | +0.3 | +0.7 | +0.2 |
| `trumpet_solo` | A#4 | ff | -16.9 | +0.5 | -0.5 | -0.2 | -0.5 | +0.2 | +0.5 | +1.2 | +0.6 |
| `trumpet_solo` | F#5 | p | -32.0 | +0.1 | -0.8 | -0.5 | -0.8 | +0.2 | +0.5 | +0.8 | +0.3 |
| `trumpet_solo` | F#5 | f | -20.0 | -0.6 | -0.8 | -0.7 | -0.8 | +0.2 | +0.4 | +0.9 | +0.3 |
| `trumpet_solo` | F#5 | ff | -16.9 | -0.6 | -0.8 | -0.7 | -0.8 | +0.2 | +0.5 | +1.0 | +0.3 |
| `trumpet_muted straight` | D4 | p | -32.0 | -0.2 | -0.4 | -0.5 | -0.6 | +0.2 | +0.5 | +1.0 | +0.3 |
| `trumpet_muted straight` | D4 | f | -20.0 | -1.5 | -1.6 | -1.6 | -1.6 | +0.2 | +0.4 | +0.3 | -0.3 |
| `trumpet_muted straight` | D4 | ff | -17.4 | -1.8 | -1.9 | -1.9 | -1.9 | +0.2 | +0.4 | -0.3 | -0.9 |
| `trumpet_muted straight` | A#4 | p | -32.0 | +0.9 | -0.2 | +0.2 | -0.1 | +0.2 | +0.4 | +1.6 | +1.1 |
| `trumpet_muted straight` | A#4 | f | -19.9 | -0.5 | -1.3 | -1.1 | -1.2 | +0.1 | +0.3 | +0.2 | -0.4 |
| `trumpet_muted straight` | A#4 | ff | -17.3 | -1.2 | -1.6 | -1.5 | -1.5 | +0.1 | +0.4 | -0.1 | -0.8 |
| `trumpet_muted straight` | F5 | p | -32.0 | -0.2 | -0.1 | -0.4 | -0.5 | +0.1 | +0.4 | +1.6 | +0.7 |
| `trumpet_muted straight` | F5 | f | -19.9 | +0.6 | -0.2 | -0.2 | -0.5 | +0.1 | +0.3 | +1.4 | +0.5 |
| `trumpet_muted straight` | F5 | ff | -17.3 | +0.3 | -0.3 | -0.3 | -0.5 | +0.1 | +0.3 | +1.3 | +0.5 |
| `trumpet_muted harmon` | D4 | p | -31.9 | -0.4 | -1.0 | -0.6 | -0.7 | +0.1 | +0.6 | +0.1 | -0.2 |
| `trumpet_muted harmon` | D4 | f | -20.1 | -0.3 | -0.0 | +0.0 | -0.2 | +0.2 | +0.6 | +1.9 | +1.1 |
| `trumpet_muted harmon` | D4 | ff | -17.5 | -0.1 | -0.0 | +0.1 | -0.0 | +0.1 | +0.7 | +1.6 | +0.9 |
| `trumpet_muted harmon` | A#4 | p | -32.1 | +0.2 | -0.2 | +0.1 | -0.2 | +0.4 | +0.7 | +1.7 | +1.0 |
| `trumpet_muted harmon` | A#4 | f | -20.1 | +0.8 | +0.1 | +0.2 | -0.1 | +0.3 | +0.6 | +1.3 | +0.5 |
| `trumpet_muted harmon` | A#4 | ff | -17.3 | -0.3 | -0.8 | -0.6 | -0.8 | +0.1 | +0.3 | +0.6 | -0.1 |
| `trumpet_muted harmon` | F5 | p | -32.0 | +0.7 | +0.1 | +0.2 | -0.3 | +0.2 | +0.5 | +1.6 | +0.7 |
| `trumpet_muted harmon` | F5 | f | -20.0 | -0.2 | -0.3 | -0.0 | -0.2 | +0.2 | +0.5 | +1.4 | +0.9 |
| `trumpet_muted harmon` | F5 | ff | -17.5 | -0.2 | -0.2 | -0.1 | -0.2 | +0.3 | +0.6 | +1.4 | +0.9 |

`trumpet_solo`: staccato runs +0.1 to +0.6 dB of the held note; sustain runs -1.1 to +0.5 dB (0.10 s notes: -0.8 to +0.5); ff staccato sixteenths read -16.7, -16.7, -16.7 LUFS against held ff notes of -16.8, -16.9, -16.9.
`trumpet_muted straight`: staccato runs +0.1 to +0.5 dB of the held note; sustain runs -1.9 to +0.9 dB (0.10 s notes: -1.8 to +0.9); ff staccato sixteenths read -17.2, -17.2, -17.2 LUFS against held ff notes of -17.4, -17.3, -17.3.
`trumpet_muted harmon`: staccato runs +0.1 to +0.7 dB of the held note; sustain runs -1.0 to +0.8 dB (0.10 s notes: -0.4 to +0.8); ff staccato sixteenths read -17.3, -17.2, -17.2 LUFS against held ff notes of -17.5, -17.3, -17.5.

| Measure | `trumpet_solo` | `trumpet_muted straight` | `trumpet_muted harmon` | Target |
| --- | --- | --- | --- | --- |
| Pitch, the contract's battery (8 probes x 4 articulations), worst | 0.79 c | 0.82 c | 1.08 c | +-5 c |
| Pitch, every semitone at velocity 40 / 96 / 120, worst | +0.71 c | -1.84 c | +0.80 c | +-5 c |
| Reference level, sustain, velocity 96 (battery median) | -20.23 LUFS | -20.21 LUFS | -20.22 LUFS | -20 +-2 |
| Loudness spread across the range, sustain (battery) | 0.12 dB | 0.70 dB | 0.12 dB | <= 6 dB |
| Velocity 96 on every semitone: lowest | -20.30 LUFS | -20.69 LUFS | -20.49 LUFS | within 1 dB of -20 |
| Velocity 96 on every semitone: highest | -20.17 LUFS | -20.15 LUFS | -20.15 LUFS |  |
| Spread over the range at any one velocity, held | 0.15 dB | 0.57 dB | 0.53 dB | <= 3 dB |
| Spread over the range at any one velocity, staccato | 0.66 dB | 0.78 dB | 1.34 dB | <= 3 dB |
| Dynamic range velocity 30 -> 120 | 20.4 dB | 20.0 dB | 20.2 dB | >= 10 (brass 15-25) |
| Centroid rise velocity 30 -> 120, mean | 1.47 oct (smallest 1.01 oct) | 1.40 oct (smallest 1.14 oct) | 2.39 oct (smallest 0.90 oct) | >= 0.6 oct |
| Colour from one semitone to the next, velocity 64: largest centroid jump | 0.19 oct (at C#6; mean 0.057 oct) | 0.29 oct (at C#4; mean 0.075 oct) | 0.51 oct (at G3; mean 0.153 oct) | (own) |
| ... velocity 112 | 0.37 oct (at A#5; mean 0.109 oct) | 0.24 oct (at G5; mean 0.069 oct) | 0.34 oct (at B3; mean 0.137 oct) | (own) |
| A recording at its own key and dynamic: largest change in a band | 4.8 dB | 2.6 dB | 2.2 dB | (own) |
| Attack at velocity 110, held note: within 5 dB of the level, slowest | 17 ms (median 17 ms; within 2 dB: median 20, slowest 21 ms) | 18 ms (median 16 ms; within 2 dB: median 19, slowest 21 ms) | 17 ms (median 16 ms; within 2 dB: median 18, slowest 19 ms) | real short notes: 16-22 ms to -6 dB |
| Attack at velocity 30: within 5 dB, median | 47 ms (slowest 64 ms) | 26 ms (slowest 53 ms) | 26 ms (slowest 53 ms) | softer than firm |
| Staccato at velocity 100: within 5 dB, slowest | 16 ms (median 13 ms) | 16 ms (median 12 ms) | 19 ms (median 13 ms) |  |
| Onset (-20 dB) after the written start, velocity 100: latest - earliest | 6 ms (median 5 ms) | 3 ms (median 5 ms) | 4 ms (median 5 ms) | <= 12 ms |
| Slur: the new note's fundamental against the old one's at the junction, worst | 6.8 degrees | 6.8 degrees | 3.1 degrees | <= 20 (in phase) |
| Slur: deepest dip of the 20 ms level at a junction | 1.79 dB (a held note's 20 ms level dips 0.5 dB by itself (90th percentile)) | 1.86 dB (a held note's 20 ms level dips 0.7 dB by itself (90th percentile)) | 3.77 dB (a held note's 20 ms level dips 1.0 dB by itself (90th percentile)) | <= 4.5 dB (own) |
| Slur: highest bump | 1.02 dB (a held note's rises 0.3 dB by itself) | 3.31 dB (a held note's rises 1.0 dB by itself) | 3.20 dB (a held note's rises 0.6 dB by itself) | <= 4.5 dB (own) |
| Slur: worst click score; clicks found | 0.8 dB | -0.9 dB | 1.0 dB | < 12 dB; 0 |
| Slur: pitch between the glides, worst | 0.84 c | 0.92 c | 0.93 c | +-5 c |
| No vibrato unless asked for: pitch movement of a held note | +-0.81 c | +-0.93 c | +-1.18 c | <= 3 c |
| `params.vibrato` = 1: rate | 5.32 Hz (depth +-19.0 cents) | 5.32 Hz (depth +-19.0 cents) | 5.32 Hz (depth +-19.1 cents) |  |
| `params.vibrato` = 1: mean pitch | -0.29 c | -0.36 c | -0.34 c | +-5 c |
| `vibrato` 0.5, `vibrato_rate` 6.3: rate | 6.30 Hz (depth +-9.5 cents) | 6.30 Hz (depth +-9.9 cents) | 6.30 Hz (depth +-9.8 cents) |  |
| A 14 s note (the recording loops): loudness range | 0.59 dB | 1.14 dB | 1.01 dB | <= 3 dB |
| A 14 s note: clicks; pitch after 8 s | 0; +0.42 c | 0; +0.33 c | 0; +0.93 c | 0; +-5 c |
| Crescendo pp -> ff on one note: span | 22.6 dB | 21.7 dB | 22.3 dB | >= 15 dB |
| Crescendo: loudness falls back by | 0.02 dB | 0.16 dB | 0.00 dB | <= 1 dB |
| Crescendo: centroid end / start | x3.79 (807 -> 3055 Hz) | x2.63 (1479 -> 3888 Hz) | x4.88 (1055 -> 5148 Hz) | >= 1.6 |
| Marcato: accent over its own body | 4.20 dB | 3.93 dB | 4.24 dB | see the rows |
| Marcato: attack brighter than a held note's | x1.25 | x1.17 | x1.30 |  |
| Repeated sixteenths: onset jitter | 1 ms | 3 ms | 2 ms | <= 8 ms |
| Repeated sixteenths: likeness of neighbouring attacks (1.00 = one recording twice) | 0.973 | 0.509 | 0.594 | see the rows |
| Repeated sixteenths: loudness from note to note | 0.54 dB | 0.48 dB | 0.51 dB | <= 1.5 dB |
| Repeated sixteenths: level between two notes | -59 dB | -57 dB | -58 dB | <= -8 dB |
| A chord against one note | - | +4.73 dB | +5.43 dB | see the rows |
| Two players on one pitch against one | - | +3.11 dB | +3.07 dB |  |
| Peak, one note at velocity 127 (mid range) | -12.6 dBFS | -9.7 dBFS | -9.9 dBFS | <= -3 |
| Peak, the loudest chord at full polyphony | -10.0 dBFS | -1.7 dBFS | -5.0 dBFS | < -1 |
| ... true peak | -9.8 dBTP | -1.7 dBTP | -4.9 dBTP | < -0.5 |
| DC offset | 0.00000 | 0.00000 | 0.00001 | < 1e-3 |
| Click score at note-off (sustain) | -0.3 dB | -0.2 dB | 0.2 dB | < 12 dB |
| Release: t60 | 0.25 s | 0.29 s | 0.29 s | fits the tail |
| Speed: 30 s of dense writing | 1.0 s (54 notes, peak -11.5 dBFS, true peak -11.4 dBTP) | 1.5 s (130 notes, peak -3.7 dBFS, true peak -3.7 dBTP) | 1.8 s (130 notes, peak -4.7 dBFS, true peak -4.5 dBTP) | < 15 s |

Centroid at velocity 30 / 64 / 96 / 120 (Hz), `trumpet_solo`: A3 756 / 1056 / 1489 / 3258; E4 800 / 1140 / 1461 / 1832; A#4 807 / 1178 / 1675 / 2964; E5 968 / 1194 / 1448 / 2129; B5 1221 / 1432 / 1590 / 2461.
Centroid at velocity 30 / 64 / 96 / 120 (Hz), `trumpet_muted straight`: A3 1383 / 1985 / 2514 / 3058; E4 969 / 1675 / 2116 / 2632; A#4 1467 / 1777 / 2773 / 3708; D#5 1201 / 1872 / 2742 / 3943; A#5 1615 / 2276 / 3270 / 4078.
Centroid at velocity 30 / 64 / 96 / 120 (Hz), `trumpet_muted harmon`: A3 294 / 624 / 2205 / 4170; E4 395 / 1162 / 2788 / 3992; A#4 1063 / 2246 / 3292 / 5112; D#5 1625 / 2455 / 3290 / 5009; A#5 2472 / 2769 / 3837 / 4602.

**Auditions** (`python music/instruments/trumpets/make_audition.py trumpet_solo | trumpet_muted`; PNG and JSON are
committed, the WAVs are not). `audition/trumpet_solo_v1`: a scale, a staccato run, the leitmotif slurred, the same
with vibrato, a fanfare (staccato triplets into marcato), pp to ff on one note, velocity steps 20 to 127,
sixteenths at p, f and ff: 52.3 s, integrated loudness -22.0 LUFS, momentary max -16.4, peak -10.0 dBFS,
centroid 1841 Hz, clicks found 0. `audition/trumpet_muted_v1`: the same sections (without the vibrato melody) and
three players in chords, first with the straight mute, then with the harmon: 107.4 s, integrated loudness
-20.1 LUFS, momentary max -14.2, peak -4.3 dBFS, centroid 3010 Hz, clicks found 0.


## 1.9 Iterations (weakest measured point -> change -> before / after)

All on the way to v1; the numbers are from the checks and from scratch measurements at the time.

| # | Weakest measured point | Change | Before -> after |
| --- | --- | --- | --- |
| 1 | F#3 has no ff recording: the mf one was lifted by the model and came out 0.82 octave duller than G3 at velocity 120 | a note that was not recorded as loud as it is asked for gives way to a neighbour that was | largest centroid jump between semitones, velocity 120: 0.82 -> 0.63 oct |
| 2 | ff colour uneven between semitones although the target is smooth: recordings swell and sag by 2 to 5 dB inside the note, and the short test note caught their bright beginning | the timbre follows the recording's own level deviation; strength measured per colour (1.5) | 0.63 -> 0.37 oct (mean 0.19 -> 0.15) |
| 3 | runs of staccato sixteenths 1.4 to 2.5 dB under the held note (open), down to 4.3 dB under (straight, D4); repeated notes were one recording (cross-correlation 1.00: a comparison shut the neighbours out) | short notes levelled as runs of sixteenths; the round robin repaired; every tongue varies in length (+-18 %) and colour | runs -2.5..-0.7 and -4.3..-1.0 -> +0.1..+0.7 dB (all three colours, p / f / ff, three registers); neighbouring attacks 1.00 -> 0.97 / 0.51 / 0.59 (open / straight / harmon) |
| 4 | peaks. Low straight-mute notes at ff peaked 6 to 8 dB over their own body in the first 50 ms (the filter lifts an attack that is already bright); a three-note ff chord reached -0.05 dBFS; the open trumpet's dry low notes had 15 dB between peak and loudness | attack leveller behind the timbre filter; six all-passes on the open trumpet; top of the muted level curve 0.6 dB lower | peak over loudness at velocity 127, worst note: open 14.9 -> 7.9 dB, straight 15.5 -> 11.5 dB; first 200 ms over the body: up to +8 -> +0.5 dB; ff chord of three: -0.05 -> -1.68 dBFS |
| 5 | muted slurs dipped 3.2 dB (only the fundamentals are in phase; the rest adds like noise) | crossfade law between linear and equal power (exponent 0.7; open 0.85) | deepest dip, straight: 3.2 -> 1.9 dB |
| 6 | two loud harmon recordings reach -5 dB, sag and arrive 150 to 225 ms later: the "firm" attack took 71 ms | the bloom ends when the level is within 5 dB FOR GOOD | slowest harmon attack at velocity 110: 71 -> 17 ms |
| 7 | a soft muted attack was as hard as a loud one (13 against 15 ms): the soft recordings start with an accent | the softest attack fades in over up to 47 ms | velocity 30, median: 13 -> 26 ms |
| 8 | `keep` 0.6 changed a recording at its own key by up to 5.7 dB in a band and bought nothing (the target is continuous anyway) | `keep` 0.85 for the mutes | own colour: 5.7 -> 2.6 dB; centroid jump unchanged |
| 9 | harmon notes 1.3 dB quieter as 0.9 s notes than as 1.3 s notes: through the filter their loudness moved by 2.4 dB twice a second (the buzz comes and goes; the level itself is flat) | the leveller follows 0.15 s (was 0.35 s), and the loudness of the body THROUGH each filter is levelled, from the level of every partial along the recording | velocity 96 at every semitone, lowest: -21.3 -> -20.49 LUFS; loudness inside a 3 s harmon note 2.4 -> 0.8 dB (median over the range; worst 1.6) |

## 1.10 Dropped again, and not offered

* **A phase rotator on the muted recordings**: tried for headroom, measured 1.1 to 1.5 dB at the worst note (the
  room in those recordings has spread the phases already). Off. (On the dry open trumpet: 7 dB. On.)
* **TinySOL's own attacks** as soft attacks: they take up to 450 ms and differ by a factor of ten from note to note.
  The softest attack is capped at 60 ms.
* **`keep` = 0.6 for the mutes** (40 % of each recording's own deviation taken out): it changed the recordings at
  their own key by up to 5.7 dB in a band and bought no continuity. 0.85 now.
* **VSCO's vibrato recordings** (`Brass/Trumpet/susvib`, 22 files): depth 3 to 52 cents, level falling by 1 to 5 dB
  a second. Not used; vibrato is a parameter.
* **Not offered**: cup, plunger, bucket and practice mutes (no recordings: `params.mute` refuses them), a harmon
  mute with the stem moved by hand (wah), flutter tongue, falls and shakes, a2/a3 doubling in the muted id.

## 1.11 Self-critique: what could not be judged by ear

Nothing here was heard. In the order in which I would listen:

1. **Every firm attack is made, not recorded.** A staccato, a marcato and the start of an f note are the recording's
   slow bloom played 2 to 15 times faster, a cycle at a time. Level and brightness then rise as fast as a real
   tongued note's (1.8), and nothing is boosted. But a hard tongue has its own noise and its own first
   milliseconds, and the open trumpet has no recorded short note to compare with. And repeated short notes of the
   open trumpet are very alike: they take turns between the recordings of neighbouring semitones, but moved onto
   one spectrum their attacks correlate at 0.97 (the muted ones 0.51 and 0.59; the section's recorded round robins
   0.75). Listen to the staccato run, the fanfare and the sixteenths in `trumpet_solo_v1`: tongued, or a tone
   switched on, and does a fast repeated note rattle like a machine?
2. **A muted ff on the low notes is a model.** From A#3 to D#4 the loud recording is an mf. Above velocity 66 to 83
   the upper partials are lifted by up to 15 dB, by what the OPEN trumpet of another player gains between those
   dynamics. The breath and hiss between the partials is lifted with them, and those are the noisiest recordings
   (-17 to -20 dB). Listen to "pp to ff on one note" and the ff sixteenths of both mutes.
3. **The mute as a filter is an assumption.** One transfer curve per mute, fitted with 2 to 7 dB rms left over per
   recording. A player blows differently against a mute; the fit cannot see that.
4. **The harmon's colour moves from note to note** (centroid up to 0.51 octave between neighbours): its
   spectrum has two humps (the fundamental, and a buzz above 2 kHz) with a hole between, and a few dB between the
   humps move the centroid far. Soft low harmon notes are almost a sine, as recorded.
5. **Slurs**: only the fundamentals of the two notes are in phase (measured at every junction: within 7
   degrees). The other partials are not, and on the harmon, whose buzz is a few strong partials, the 20 ms level
   moves by up to 3.8 dB at a junction. No valve noise, no lip slur.
6. **Loops** after 4 to 9 s: the seam is matched on the fundamental; where the upper partials do not match it is a
   50 ms equal-power crossfade (level range over a 14 s note up to 1.1 dB).
7. **Two rooms.** `trumpet_solo` is mono and dry, `trumpet_muted` carries VSCO's room in stereo. In one mix the open
   trumpet needs more hall than the muted one (1.12).
8. **The six all-passes on the open trumpet** change the waveform, not the spectrum. Phase is said to be inaudible
   on sustained tones; on the attack it smears a few ms.
9. **Vibrato** is a sine in pitch with a little level movement. A player's is not a sine.
10. **Soft is the same player, softer**: one recording per note and dynamic, no second take. Two equal soft notes in
    a row are the same recording (short notes alternate between neighbours' recordings; held notes do not).

What to do next: a recorded staccato for the open trumpet (TinySOL has none; VSCO's are another instrument in
another room), a muted ff recorded on the low notes, and a cup mute.

## 1.12 For the lead

* **Seats** (not judged by ear; contract section 6). `trumpet_solo`: pan +0.20 (the trumpets' seat) or centre for a
  solo line, width 0 (it is mono), send -8 dB: it is recorded close and dry and needs about 2 dB more hall than
  the section, which carries VSCO's room. `trumpet_muted`: pan +0.20, width 0.4, send -10 dB like the section.
  Both in the stem the brass is in. Visual kind `section`.
* **Levels.** All three colours are calibrated alone at -20 LUFS for velocity 96 on every semitone, mute or not. A
  real mute takes level away; here the mix decides (a muted trumpet at the open trumpet's fader will be too loud
  for most uses: try -4 to -8 dB).
* **Tables to refresh after merging** (not touched here): `python music/perform/instruments.py --update` (the
  snapshot does not know three new ids, two of them in this folder), `python music/perform/response.py --update`,
  `python music/tools/dynamic_tables.py`.
* **`CREDITS.md`** (not touched): TinySOL is now PLAYED (the trumpet in C, `trumpet_solo`) and MEASURED (trumpet and
  horn, as the dynamic model of `trumpet_muted` and `horn_muted`). Its entry says "single notes at pp, mf, ff:
  viola, cello, accordion, horn, alto sax and nine more"; the attribution it requires is already there.
* **`music/REPORT.md`** says "Dropped as unconvincing: muted horns, muted trumpets", and `docs/LIBRARIES.md` "muted
  trumpet and muted horn (in VSCO 2 CE): not built yet". Both are out of date now.
* **For the interpreter.** `con sord.` is `trumpet_muted` (the straight mute is the orchestra's default; a harmon is
  asked for by name) with `params.mute`; `senza sord.` goes back to the open id. Staccato runs land on the held
  level (the staccato offset in `response.json` should come out near 0), and an unslurred 0.10 s `sustain` note
  already reaches its mark (within 1.8 dB at p, f and ff; the tolerance there is 3), so `short_below_s` should
  come out 0.
* **TinySOL must be installed for `trumpet_solo`** (`fetch_libraries.py`); `trumpet_muted` runs on VSCO 2 CE alone.
* The test run: `python music/vo.py test trumpets` takes about 4 minutes (two processes).

# Part 2: `trumpets`, the section (a3), as it was

A section of three trumpets for the GRAVELUCK theme, built from the VSCO 2 CE solo trumpet (CC0) and our
own DSP. A lone line sounds a3 (three players in unison); chords divide the section. Dynamics change the
timbre much faster than the level: soft is veiled and distant, ff is brassy and ringing.

```python
from core.registry import create
tp = create("trumpets")                      # Trumpets(players="auto")
audio = tp.render(notes, seed=0)             # (n, 2) float32, 48 kHz, dry
```

Files: `instrument.py` (the instrument), `trumpets_dsp.py` (variable-rate sinc reader, time-varying SVF
low-pass and high shelf, pitch-synchronous comb, Burgers steepening, loop extension), `trumpets_calib.py`
(measures every sample, writes `calibration.json`; ~40 s), `test_trumpets.py`, `make_audition.py`.

## Ranges, articulations, polyphony

| Articulation | Range (sounding) | What it is |
| --- | --- | --- |
| `sustain` | F#3 (54) - D6 (86) | held note, natural tongued attack (firm from mf up), release 0.25 s |
| `legato` | F#3 (54) - D6 (86) | slurred: a note starting within 40 ms of the previous note's end connects (no re-attack, 30 ms crossfade centred on the written time, short pitch scoop through the interval) |
| `marcato` | F#3 (54) - D6 (86) | accented sustain: tongued staccato front layered on the sustain, +4.5 dB accent held 60 ms then decaying (tau 120 ms), sustain 2 dB under a plain sustain, brighter attack. For fanfare accents |
| `staccato` | F#3 (54) - D6 (86) | short tongued note. It sounds 65 % of the written length (min 70 ms, max 1 s) then stops in 60 ms: 16ths at 96 bpm speak about 100 ms with a real gap between them |

* `max_polyphony = 3` (three players), `tail = 0.5` s. Out-of-range notes, a fourth simultaneous note and
  unknown articulations (pizzicato, tremolo) raise `PlayabilityError`.
* The sample compass is F3..C6; D6 is the C6 take raised 2 semitones (pitching up uses a widened sinc
  kernel: no aliasing). The low limit F#3 is the brief's (a trumpet can play E3, but a section rarely does).
* Dropped as the section's SOFT colour: the straight and harmon mute takes. They are nasal and bright (spectral
  centroid 1.5-3.8 kHz against 0.4-1.4 kHz for the open soft take) - the opposite of the "veiled, distant" soft
  colour asked for - so the soft colour is built from the open soft take plus a dynamic veil instead. (Since
  2026-12-07 they are the id `trumpet_muted`, as the mutes they are: Part 1.) The vibrato
  takes (`TrumpetSusVib`) are not used either: section trumpets in this style play straight; vibrato is
  available as a parameter on the straight takes (below).

## The section model ("players")

Every note is played by one, two or three virtual players. The section's total power is constant, like a
real section of three:

| Situation (auto) | Players |
| --- | --- |
| a note alone at its onset | all three (a3 unison) |
| two notes sounding | top note players 1+2, lower note player 3 |
| three notes | one player each (top = 1st trumpet) |
| a slurred note | the players of the note it connects to |

So a3 unison and a three-note chord at the same velocity are equally loud (measured -0.5 dB), and a
single player is 4.8 dB softer than a3 (measured -5.3 dB). Each player has a constant personality drawn
from the render seed: timing lag (0 / 3-7 / 5-10 ms), detune (0 / +1.5..3 / -1.5..3 cents), level
(0 / -0..0.8 dB), seat (centre / slightly left / slightly right, +-0.18), and a slow pitch drift (+-1.2 c)
and breath wander (+-0.6 dB) of his own. In a3 the three players read three different recordings: the
note's own sample and the two nearest other recorded pitches within 5 semitones (otherwise the other
round robin / the own take again).

## Parameters

| `NoteEvent.params` key | Meaning |
| --- | --- |
| `players` | 1, 2 or 3: force the number of players on this note (1 = solo trumpet) |
| `vibrato` | 0..1: delayed vibrato (onset 0.35 s, ramp 0.4 s), about 5 Hz, +-14 cents at 1 (measured 4.98 Hz, +-14.1 c). Default 0 (straight) |
| `detune` | cents added to every player |
| `legato` | `True` = treat as `legato` |

`expr` is fully supported: the dynamic d = velocity/127 * expr(t) drives level AND timbre continuously
(take choice, brightness morph, veil, brass lift, steepening) along the note. Constructor options:
`Trumpets(players="auto" | 1 | 2 | 3)`; `brighten`, `only_player`, `ff_tilt_override` are measurement
hooks used by the tests and the calibration.

No key map (pitched instrument).

## How dynamics become timbre

| Dynamic | Velocity | What happens |
| --- | --- | --- |
| d < 0.30 | < 38 | soft take (v1) + 2-pole low-pass tracking d (1.6 kHz at d=0 .. open at mf, never below 2.4 x f0), softer tongue (attack fade up to 30 ms): veiled, mellow, distant |
| 0.30 .. 0.72 | 38 .. 91 | each player plays ONE take; players switch from the soft to the f take at different dynamics (35 / 25 / 45 % of the way); a time-varying high shelf at 2.5 x f0 morphs the take's brightness to the interpolated target (loudness kept). Mixing two takes of the same pitch phase-cancels (it gave 0.8 octave centroid jumps between neighbouring semitones) |
| d > 0.40 | > 51 | attack firming: slow-blooming takes (100-260 ms swells) get a firm tongued attack, full by d=0.75 |
| d > 0.60 | > 76 | ff colour, rising to full at d=1: a linear brass-band lift (peak EQ +9 dB at 2.8 kHz, +12 dB low down) plus a Burgers steepening term y = x + a d(x^2)/dt (nonlinear wave steepening in the bore: added harmonics grow with amplitude and frequency). Band-limited: the input to the square is low-passed (8th order) at 11 x f0 (max 6 kHz), so every product is below 12 kHz (no aliasing; x^2 of a harmonic tone is harmonic: no inharmonic fizz); a pitch-synchronous comb keeps breath noise out of the square (no grit). Loudness is compensated so the level curve, not the brightening, sets the level (+2 dB "bite" at full) |

Level curve (dB re velocity 96, before the timbre stages): d 0 / 0.236 / 0.5 / 0.756 / 0.945 / 1 ->
-27 / -17.4 / -8.3 / 0 / +3.1 / +3.7.

## Calibration (`calibration.json`)

`python music/instruments/trumpets/trumpets_calib.py` measures every take (20 sustain, 66 staccato):

* **tuning**: sustain f0 by `measure_f0` over 0.35-1.6 s; staccato by energy-weighted 25 ms YIN frames
  (their pitch glides). Takes are -4.4..+8.2 c (sustain) and -9.6..+10.1 c (staccato) off; mean |error|
  2.4 / 2.8 c; all corrected.
* **attack pitch scoop** (`track`): low staccatos swoop from -90 to +50 cents in 200 ms; 75 % of the
  per-take track is removed on staccato, 70 % of the first 0.35 s on sustain.
* **intonation drift** (`track_long`): the takes drift 5-10 cents over a long note and the soft takes
  wobble; 85 % is removed after the attack ("a section tunes to itself").
* **start offsets**: every attack reaches -20 dB (re its peak) 6 ms after note-on, and -12 dB no later than
  14 ms (sustain) / 10 ms (staccato); offsets 0-64 ms.
* **loudness**: every take to the same loudness (sustain: momentary max of 2 s; staccato: max 100 ms
  window); trims -7..+34 dB, so velocity alone sets the level.
* **brightness continuity** (`tilt_db`, `c_t`, `cmap`): per take, a high shelf that moves its centroid (in
  harmonic numbers) 80 % of the way to a quadratic fit across the key map, plus the centroid of the take
  under every shelf gain (used by the morph).
* **ff continuity** (`ff_tilt_db`, second pass with the instrument): the ff colour brightens each recorded
  note differently; a shelf in proportion to the ff amount moves each key 80 % toward a smooth fit.
* **attack firming curves** (`att_gain`), **loop points** (`loop_a/b`, only used when a note outlasts the
  take: 5.6-19 s).

## Sources and licence

* VS Chamber Orchestra 2 Community Edition (Versilian Studios), **CC0 1.0**, `core.paths.library("vsco2ce")`:
  * `TrumpetSus.sfz` -> `Brass/Trumpet/sus/Sum_SHTrumpet_sus_*_v1|v3_rr1.wav` (10 pitches F3..C6, 2 layers)
  * `TrumpetStac.sfz` -> `Brass/Trumpet/stac/Sum_SHTrumpet_stac_*_v1|v2|v3_rr1|rr2.wav` (11 pitches, 3 layers, 2 round robins)
  * Key mapping from the SFZ (file names are one octave low: `A2` = A3 = key 57).
* Everything else (section model, dynamics, steepening, filters, calibration) is procedural, our own code.
* Copied from core: `trumpets_dsp.vread` is `core.resample._core` with a per-sample position array instead
  of a fixed step (needed for the players' pitch paths); it uses core's Kaiser table unchanged.

## Measurements (v5, `test_results.json`: 119 checks, 0 failures, ~120 s)

| Quantity | Value | Target / reference |
| --- | --- | --- |
| Pitch, worst over 8 probes x 4 articulations (core YIN) | 2.3 c | +-5 c |
| Staccato pitch, energy-weighted frames, worst | 2.7 c | +-5 c |
| Reference level (sustain, vel 96, a3) | -19.9 LUFS M-max | -20 +-2 |
| Loudness spread across range, sustain / staccato (100 ms) | 1.2 / 3.4 dB | <= 6 |
| Level by velocity 20/30/45/64/80/96/112/120/127 (median, LUFS M-max) | -42.2 / -38.9 / -34.8 / -28.8 / -24.4 / -20.2 / -17.2 / -15.6 / -14.5 | |
| Dynamic range vel 30 -> 120 | 24.1 dB | >= 10 (brass 15-25) |
| Centroid A4 at vel 30 / 64 / 96 / 120 | 569 / 840 / 1587 / 2502 Hz (+2.1 oct for +23 dB) | rises much faster than level |
| Centroid rise vel 30 -> 120, mean / min over A3..A5 | 1.76 / 1.30 oct | |
| Brass band 1.5-5 kHz share, vel 120 / vel 30 | -2.2 / -15.9 dB | real ff staccato takes: -1..-4 dB |
| Fizz 5-12 kHz share at vel 120 (max) | -11.8 dB | real ff staccato: -9..-26 |
| HF crest (>3 kHz) at vel 127, A3 / C4 / D#4 / G4 / D5 / A5 | 16.4 / 17.1 / 18.0 / 15.4 / 11.0 / 10.8 dB | real ff takes 18-19 / 16-20 / 15-16 / 12-16 / 10-12 / 8 |
| Steepening of a clean D6 tone: inharmonic/harmonic | -85.7 dB | no aliasing |
| Steepening products vs source, inharmonic/harmonic (max) | -1.5 dB | no grit |
| Timbre continuity: max centroid jump between neighbouring semitones, vel 64 / 110 | 0.33 / 0.25 oct | |
| Attack rise -20 -> -3 dB at vel 110, max / median | 39 / 24 ms | |
| Onset (-20 dB) latency, every zone and layer: median / max / p10-p90 spread | 6 / 11 / 8 ms | |
| Repeated 16ths: onset jitter / max attack xcorr / level std | 7 ms / 0.75 / 1.2 dB | crisp, not machine-gun |
| a3 comb filtering (sum vs power sum, 1/6 oct), max D4 / A4 / D5 | 1.2 / 1.0 / 0.5 dB | natural; players' waveform correlation 0.00-0.04 |
| a3 intonation: players' pitch spread (median) E4 p / D5 f | 4.1 / 4.8 c | |
| Legato: level dip at junction / pitch error 60 ms after / click score | <= 2.7 dB / 2 c / <= -1.4 dB | |
| Marcato accent over its own sustain (sustain's own) / attack centroid vs sustain | 5.9 (2.3) dB / x1.44 | |
| Peak: single ff note / 3-note ff chord (true peak) | -7.7 / -6.8 (-6.8) dBFS | <= -3 / < -1 (-0.5 TP) |
| DC, clicks at note-off, release t60 / end level | 0, < 0 dB, 0.34 s / -200 dB | |
| Render speed: 30 s of dense 3-part writing | 3.6-4.1 s (2 min ~ 16 s) | well under a minute |

Exceptions to the contract: none loosened. The battery runs with `pitch_method="yin"` (core update): every
note here is a three-player section, whose spectral peak the default method can lock onto one player or a
beat (it scattered up to +-12 c on in-tune staccato a3 notes; YIN gives <= 2.3 c). My own energy-weighted
frame check for staccato is kept as a second, stricter look at the note body.

## Iterations (before -> after, measured)

Before v1 (development): a sign error in the tuning correction (roots moved the wrong way: +7 c errors)
was found by measuring single players; the first steepening blew up on attacks (|u| unbounded; now <= 2
by construction); its products intermodulated breath noise (+4.5 dB inharmonic energy -> pitch-synchronous
comb, now -1.5 dB); low staccatos measured +-10 c (attack swoops -> track flattening, 2.7 c); repeated
staccatos smeared into each other (no gap between 16ths -> length from the written duration, -60 dB gaps).

| Version | Weakest measured point | Fix | Before -> after |
| --- | --- | --- | --- |
| v1 -> v2 | ff low register over-sharpened: HF crest A3 / C4 / D#4 at vel 120 26.0 / 20.7 / 22.7 dB vs 18-19 / 16-20 / 15-16 in the real ff takes (derivative doublet after every pulse: buzz) | ff colour split into a linear brass-band lift + less nonlinear drive low down | 16.6 / 16.5 / 18.2 dB, brass-band share kept (-2.2 dB) |
| v1 -> v2 | room rumble under soft notes (soft takes are lifted 15-21 dB): energy below 0.75 f0 at vel 40 up to -33.8 dB; held 12 s notes drifted 5.5-7.1 dB | 4th-order high-pass at 0.65 f0; held-note leveller (60 % of the slow drift) + breath wander | -37.9 dB worst (< 120 Hz: -53..-103 dB); held notes 1.3-3.5 dB momentary range |
| v2 -> v3 | timbre jumps between neighbouring semitones (zone borders): max centroid jump 0.78 oct at vel 64, 0.42 oct at vel 110 | one take per player + brightness morph shelf (no phase-cancelling layer mix), per-take tilt toward a smooth fit, ff continuity pass | 0.33 / 0.25 oct (mean 0.132 -> 0.088, 0.117 -> 0.097) |
| v3 -> v4 | slow attacks at f: rise -20 -> -3 dB up to 258 ms (F5 zone), 109-169 ms (D#4..G#4 zones) | calibrated attack firming from mp to f | max 39 ms, median 24 ms |
| v4 -> v5 | a3 intonation: each take's own drift and wobble (-10..+7 c) made the unison beat at 0.8-1.9 Hz with 10-15 dB dips of the fundamental | 85 % of every take's long pitch track removed | players' spread 5.6-8.6 -> 3.8-5.0 c, beat rate 0.8-1.9 -> 0.3-1.4 Hz, a3 comb max 2.9 -> 1.2 dB; numba comb: render 6.6 -> 3.6 s per 30 s |

Auditions: `audition/trumpets_v1..v5.{png,json}` (WAVs regenerable). Sections: scale, staccato run, chord,
pp->ff crescendo, leitmotif legato, soft p vs heroic ff (head cell in the D5 octave), fanfare call
(staccato triplets into marcato, a3), divisi marcato/staccato chords, repeated 16ths, and the leitmotif at
the climax after a key lift (E minor, ff, a3 legato, up to C6).

## Self-critique: how real does it likely sound?

What should convince: the pitch is clean (the section is tighter than the raw takes, but still breathes:
4-5 c spread, slow beating); attacks are on time and firm at f/ff, gentle at p; ff gets the right kind of
change (1.5-5 kHz energy matching real ff tongued trumpet takes, centroid +2 octaves for +23 dB, no fizz,
no aliasing); a3 has no comb colour (players are different recordings, not copies); repeated tonguing has
real gaps and per-note variation.

Known flaws (in order of how much I expect them to be heard):

1. **The ff is partly synthetic.** The recorded "loud" sustain take is only mf-f (centroid 1.0-1.4 kHz).
   Everything above about velocity 90 is the original take plus EQ and a first-order steepening model. The
   measured spectra match real ff tongued notes, but the waveform is not a true shock front, and the
   dynamics of a real ff (how the brassiness swells after the attack, the slight roughness/flutter of
   a blasting player) are not there. D#4 at ff remains 2 dB spikier than the real takes.
2. **One player, three times.** All three virtual players come from the same trumpeter's takes; players 2
   and 3 use neighbouring recorded notes transposed up to 5 semitones (formants shift by up to 33 %). The
   unison is decorrelated and plausible, but it has one player's tone colour, not three instruments'.
3. **Legato is a crossfade**, not recorded slurs: a 30 ms blend with a 30 % pitch scoop through the interval
   and a 90 ms skip of the new take's attack. Slow lyrical slurs are fine; fast slurred runs will sound
   spliced (no lip-slur "blip", no valve noise).
4. **Releases are synthetic** (0.25 s fade): the takes' own room tails are cut, so the dry signal ends
   abruptly and relies on the mixer's hall. Long notes are levelled (60 % of the slow drift removed):
   diminuendi must be written with `expr`.
5. **Marcato** is a layering of a staccato take on a sustain take; on some notes the two attacks of
   different takes may be audible as a slightly doubled tongue.
6. Morphing the soft take toward the f brightness (or back) uses shelves up to +-15 dB; around velocity
   50-85 the brighter players are EQ'd soft takes, which can sound a little "filtered" rather than played.

What to improve next: record or source a real ff sustain layer (or derive a third layer from the ff
staccato bodies), true slur transitions (interval-aware crossfades with a short noise burst), a shock-wave
model (Burgers time-warp with proper band-limiting) for the top dynamic, and per-player EQ (different
instrument resonances) to make the three players three instruments.
