# horns: the section (a4) and a muted horn

Two ids, family brass, sounding pitch.

| Id | What it is | Range (sounding MIDI) | Polyphony | Recordings |
| --- | --- | --- | --- | --- |
| `horns` | French horn section a4 (unison on one line, divisi in chords), v3 | 41-77 (F2-F5) | 4 | VSCO 2 CE horn (CC0). Frozen: its samples were part of The Tithe's golden outputs |
| `horn_muted` | one horn with a mute per note, v1 | 43-77 (G2-F5) | 4 | VSCO 2 CE, the same player with a mute (CC0); the dynamic model is measured on TinySOL's open horn (Ircam, CC BY 4.0), of which no audio is played |

Part 1 below is `horn_muted` (added 2026-12-07). Part 2 is the section, as it was.
Nobody has heard any of this: every statement is a measurement, and 1.8 says what a measurement cannot tell.

# Part 1: `horn_muted`

```python
from core.registry import create
hm = create("horn_muted")
hm.render([NoteEvent(62, 0.0, 2.0, 110, "marcato")], seed=0)        # a brassy accent
```

Code: `horns_muted.py` (the id and its calibration), `horns_voice.py` (the player), `horns_voice_calib.py`
(measuring recordings, the open model, the mute fit), `horns_voice_checks.py` and `horns_muted_checks.py` (tests;
`test_horns.py` runs them in a second process and adds their rows, prefixed `[horn_muted]`). Data:
`muted_calibration.json`, `muted_measurements.json`. Audition: `audition/horn_muted_v1.*`.

    python music/instruments/horns/horns_muted.py            # measure, fit, level trims (about 4 minutes)
    python music/instruments/horns/horns_muted.py --levels   # the level trims only, after an engine change
    python music/instruments/horns/make_audition.py horn_muted

`horns_voice.py`, `horns_voice_calib.py` and `horns_voice_checks.py` are copies of the trumpet folder's
`trumpets_voice*.py` with the names changed (the contract forbids imports between instrument folders); a `diff`
shows nothing else. The trumpet folder's README, Part 1.5, describes the player in full; 1.4 below is the short
form with the horn's numbers.

## 1.1 The muted horn was left out once. Why, and why it is in now

`music/REPORT.md` lists "muted horns" under "dropped as unconvincing". Part 2 of this file says what happened: VSCO
has 17 con-sordino recordings, "but they would need a calibration of their own and the dark intro is served by
soft sustain chords. Dropped, not faked." Nobody had judged them bad; they were measured once (`horns_zones.py`
still lists `FHornMute.sfz`) and set aside because the theme did not need them.

What a calibration of their own had to deal with, measured now (1.2): nine recorded notes for three octaves with
gaps of five and seven semitones; one to three dynamics per note, not the same ones from note to note; D5 and F5
with a single recording each; no short notes. Played as they are they would step in colour from key to key, have
no pp above C5 and no staccato. This build places every recording on one measured scale of effort, treats the mute
as a filter, and takes softer, louder and transposed notes from a measured model (1.4). The numbers that say
whether that worked are in 1.5.

## 1.2 What the recordings hold (measured, `muted_calibration.json`)

**The muted horn (VSCO 2 CE, `Brass/F Horn/mute`, 17 files, 44.1 kHz 16 bit stereo; the player of the section's
recordings).** "s" is the effort the fit gives the recording: its place on the open horn's scale, where TinySOL's
pp = 0.20, mf = 0.55, ff = 0.92.

| Note | Layer | Held (s) | Tuning (c) | Drift p5/p95 (c) | Level (LK) | Peak (dBFS) | Noise (dB) | L/R corr | Within 2 dB after (ms) | Attack overshoot (dB) | Effort s | Fit rms (dB) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A#2 (46) | v1 | 5.3 | +1.0 | -8/+10 | -39.0 | -30.5 | -26 | 0.63 | 70 | +2 | 0.55 | 5.7 |
| A#2 (46) | v2 | 3.9 | +1.4 | -10/+12 | -34.9 | -26.0 | -24 | 0.63 | 60 | +2 | 0.55 | 5.0 |
| D#3 (51) | v1 | 7.0 | +0.1 | -2/+2 | -42.1 | -35.9 | -32 | 0.95 | 60 | +0 | 0.32 | 4.7 |
| D#3 (51) | v2 | 4.2 | +0.5 | -4/+4 | -33.5 | -24.6 | -24 | 0.89 | 95 | +4 | 0.49 | 4.4 |
| F3 (53) | v1 | 7.6 | +0.1 | -5/+3 | -40.5 | -30.6 | -36 | 0.67 | 35 | +4 | 0.25 | 8.4 |
| F3 (53) | v2 | 4.8 | +0.4 | -2/+2 | -26.2 | -19.4 | -37 | 0.65 | 115 | +1 | 0.56 | 4.5 |
| C4 (60) | v1 | 9.8 | +0.1 | -2/+2 | -37.9 | -29.8 | -30 | 0.62 | 105 | +2 | 0.08 | 5.6 |
| C4 (60) | v2 | 4.1 | -0.1 | -2/+3 | -21.7 | -13.8 | -39 | 0.71 | 55 | +3 | 0.67 | 5.3 |
| C4 (60) | v3 | 3.8 | -0.1 | -2/+2 | -19.9 | -11.4 | -37 | 0.69 | 45 | +2 | 0.74 | 4.3 |
| D#4 (63) | v1 | 16.3 | +0.1 | -1/+2 | -35.3 | -30.7 | -38 | 0.79 | 130 | +0 | 0.12 | 5.5 |
| D#4 (63) | v2 | 4.5 | -0.1 | -2/+2 | -20.0 | -13.2 | -40 | 0.67 | 75 | +2 | 0.77 | 4.9 |
| G#4 (68) | v1 | 8.2 | +0.1 | -1/+2 | -35.0 | -28.4 | -30 | 0.92 | 45 | +5 | 0.31 | 4.3 |
| G#4 (68) | v2 | 4.5 | +0.1 | -1/+1 | -23.0 | -14.4 | -38 | 0.46 | 15 | +6 | 0.81 | 4.9 |
| A#4 (70) | v1 | 7.5 | +0.1 | -1/+1 | -30.7 | -22.7 | -45 | 0.99 | 30 | +4 | 0.45 | 3.8 |
| A#4 (70) | v2 | 3.8 | -0.1 | -2/+2 | -21.6 | -13.8 | -38 | 0.51 | 25 | +3 | 0.85 | 4.7 |
| D5 (74) | v1 | 3.5 | +0.1 | -1/+1 | -22.0 | -13.0 | -41 | 0.43 | 35 | +3 | 0.71 | 3.4 |
| F5 (77) | v1 | 3.3 | +0.1 | -1/+1 | -18.0 | -11.8 | -39 | 0.86 | 30 | +3 | 0.89 | 5.1 |

* **Notes.** A#2 D#3 F3 C4 D#4 G#4 A#4 D5 F5: nine notes. Gaps: A#2 to D#3 (5 semitones), F3 to C4 (7), D#4 to G#4
  (5). (The file names are an octave low; the SFZ's keys are right.)
* **Dynamics.** One to three per note. The fit puts the soft recordings anywhere from s = 0.08 to 0.55 and the loud
  ones from 0.49 to 0.89. A#2's two recordings are the same effort (0.55 both, 4 dB apart in level): only the
  louder one is played. D5 and F5 have ONE recording, an f (0.71 and 0.89). The low notes' loud recordings are an
  mf (A#2, D#3, F3: 0.49 to 0.56).
* **Tuning.** Every recording within 1.4 cents of its note; the pitch moves +-1 to +-5 cents inside a note (A#2:
  +-11).
* **Noise.** -24 to -45 dB between the partials: cleaner than the muted trumpets.
* **Attacks.** Within 2 dB of the held level after 15 to 130 ms; no accents (overshoot 0 to +6 dB).
* **Stereo.** L/R correlation 0.43 to 0.99; the left channel is up to 5.8 dB louder (D5).
* **What kind of mute.** The files say "mute" and nothing else. Whether a straight mute or a stopping mute, and
  how the hand was held, cannot be read from them. A hand-stopped horn (gestopft, "+") is not recorded separately,
  and this id is not one.
* **Against his own open horn** (no model: each muted recording against the same player's open recording of the
  same note whose recorded loudness is nearest, here within 6.5 dB; share of the partials' power per band, muted
  minus open, median and range over 9 pairs):

  | below 0.5 kHz | 0.5-1 kHz | 1-2 kHz | 2-4 kHz | 4-8 kHz (D5, F5) |
  | --- | --- | --- | --- | --- |
  | -4 (-6..+1) | 0 (-1..+6) | +10 (+5..+23) | +27 (+8..+31) | +24, +23 |

  That is the colour: the body below 1 kHz about as it was, 10 dB more between 1 and 2 kHz and some 25 dB more
  above 2 kHz than the open horn at the same loudness. Thin, nasal, brassy; at ff a rasp.

**The open horn that the dynamic model is measured on (TinySOL, `Brass/Horn/ordinario`, 117 files from D#2 to F5,
44.1 kHz 16 bit mono).** Three dynamics on every semitone, no gap. Loudness of the body (LK), median: pp -39.8,
mf -29.9, ff -24.1. Tuning -8.5 to +7.7 cents. Within 2 dB of the held level after 85 ms (pp), 170 ms (mf),
100 ms (ff) in the median. Only its numbers are used (the level of every partial at three dynamics); no TinySOL
audio is played by `horn_muted`, so the id runs on VSCO 2 CE alone.

Why not the section's own open recordings as the model: they have nothing between C4 and D5 and one dynamic above
it. Fitted the same way against TinySOL's horn they sit at efforts 0.02 to 0.89 with the same scatter.

## 1.3 Range, articulations, params

**G2-F5 (43-77), every articulation.** A#2 to F5 is what the recordings carry. G2, G#2 and A2 are the A#2 recording
played 3, 2 and 1 semitones lower. Between two recorded notes the nearer one plays, at most 3 semitones away
(G#3: F3 +3; A3: C4 -3); at ff a note whose own recording is not loud enough takes a louder neighbour's, at most
4 semitones (G#3 at ff: C4 -4). A stretched recording is not a plain transposition: its partials are set to the
levels the model has at the new pitch, so the mute's resonances stay where they are. Below G2 nothing is offered
(the open section goes to F2).

**Which dynamics are recordings and which are the model.** Between a note's recordings the dynamic is one of them
moved toward the other; beyond them it is the nearest recording plus the open horn's measured change of spectrum,
with the level from the level curve:

| Recorded note | recordings at velocity (127 s) | modelled |
| --- | --- | --- |
| A#2 | 70 | everything else |
| D#3 | 41, 62 | below 41, above 62 |
| F3 | 32, 71 | above 71 |
| C4 | 10, 85, 94 | above 94 |
| D#4 | 15, 98 | above 98 |
| G#4 | 39, 103 | below 39, above 103 |
| A#4 | 57, 108 | below 57, above 108 |
| D5 | 90 | everything else (a pp is the f recording made dark by the model) |
| F5 | 113 | everything else |

| Articulation | What it is |
| --- | --- |
| `sustain` | held note; velocity x `expr` sets level and timbre, continuously. Soft attack at p, firm from mf up and on any note shorter than 0.16 s. Release 0.24 s |
| `legato` | slurred from the previous note when that ended within 40 ms of this start: the old note glides (45 ms), the new one enters in phase with it, 30 ms crossfade. With nothing to slur from: a `sustain` |
| `marcato` | a firm attack, an accent of 4 dB held 50 ms and decaying into a body 1.5 dB under a plain note, brighter at the attack: the sforzato of a muted horn |
| `staccato` | a firm attack; the note sounds 70 % of its written length (at least 60 ms, at most 1 s) and stops in 60 ms. Made from the held recording's beginning (there are no muted short notes); repeated notes alternate between the recordings of the nearest roots |

`params`: `vibrato` (0..1, off by default; +-14 cents at 5 Hz), `vibrato_rate`, `vibrato_delay`, `detune` (cents),
`legato` (bool). `expr` on every held articulation. Polyphony 4, one player per note (no a2/a4 doubling of one
note; the section id does that for the open horn). Tail 0.5 s. No key map.

## 1.4 How a note is made (`horns_voice.py`, short form)

* **One recording per note**, prepared once: read along its measured pitch curve (so every stretch sounds at its
  key), levelled (0.15 s envelope; these recordings wander by 1 to 2 dB), the channels brought to equal power and
  to an L/R correlation of at least 0.5, one loudness for all, and a phase clock (the fundamental's unwrapped
  phase).
* **A firm attack is the recording's bloom played faster.** The muted recordings come within 2 dB of their level
  after 15 to 130 ms; the same player's real short notes (VSCO's 55 open staccato recordings, measured for this)
  are within 6 dB after 25 to 28 ms and within 3 dB after 41 to 46 ms in the median. The reader jumps ahead by whole
  cycles of the fundamental until the level is within 5 dB of the held level for good: in 24 ms (firm), up to 75 ms
  (soft), 20 ms (staccato). No gain is put on a tone that is not there yet. Firm for staccato and marcato, from
  velocity 38 to 79 for held notes, and for any note shorter than 0.16 s. The softest attack also fades in over up
  to 47 ms. Every tongue differs a little in length (+-18 %) and colour.
* **Timbre is a model of the spectrum at every dynamic d = velocity / 127 x `expr` and pitch:**
  target(d, p)[k] = O(d, p)[k] + M(k f0) + 0.85 R(d, p)[k]. O is the open horn of TinySOL (the level of every
  partial at pp, mf, ff on every semitone, smoothed over +-2 semitones, at d = 0.20, 0.55, 0.92). M is the mute as
  a linear filter: ONE transfer curve for all 17 recordings and one effort s per recording, fitted so that
  levels(recording)[k] = O(s, key)[k] + M(k f0) + a constant (left over: 3.4 to 5.7 dB rms per recording, F3 soft
  8.4). R is what a recording has beyond that, interpolated between the recordings. A zero-phase FIR moves the
  recording onto the target, partial by partial (-48..+15 dB; a partial lost in the recording's floor is never
  lifted; no lift above 11 kHz). So a recording at its own key and dynamic is changed by 15 % of R and nothing
  else (measured: at most 3.3 dB in a band); a transposed one keeps the mute's resonances where they are; a
  dynamic nobody recorded is the nearest recording plus the OPEN horn's measured change of spectrum. A dynamic
  that moves inside a note blends filter outputs of the same recording (zero-phase: in phase).
* **Level.** The filters keep the K-weighted loudness of the partials; the attack's level through each filter is
  measured and brought to the held level (an attack is brighter than its body, and a filter that lifts the upper
  partials would make it louder), and so is the loudness of the body through it (from the level of every partial
  along the recording, 0.2 s windows). Then the level curve (d 0 / 0.236 / 0.5 / 0.756 / 0.945 / 1 -> -22.7 / -15.6 /
  -7.7 / 0 / +3.6 / +4.5 dB: the section's 30 dB per unit of dynamic, a flatter top) and a measured trim for every
  pitch and every recording that can play it (1138 values, -2.4 to +3.5 dB): held notes over the dynamics, short
  notes as runs of staccato sixteenths that must read the held note's loudness.
* **Level and timbre inside a recording.** Where a recording swells it could be brighter too. Measured along the 17
  recordings: the level above the 3rd partial moves 1.26 dB per dB of the whole tone; the model would say 2.06. So
  24 % of the model's coupling is applied (on TinySOL's open trumpet, in the trumpet folder, the same measurement
  gives 1.67 against 1.62: there it is applied in full).
* **Slur**: the old note glides to the new pitch in 45 ms, the new recording enters past its attack with its
  fundamental in phase with the old one, 30 ms crossfade.
* **Four desks**, one player per note; a chord's top note goes to desk 1, a slurred note stays with its player.
  Desks 2 to 4 are 3.5 to 14 ms late, 0.8 to 2.6 cents off, up to 0.6 dB softer and sit at -0.3, +0.3 and -0.12
  (from the seed, constant through a piece). Every player is calibrated alone: four notes are 6.9 dB louder than
  one.

## 1.5 Measurements (`muted_measurements.json`; `test_results.json`, the rows prefixed `[horn_muted]`)

`python music/vo.py test horns`: 236 rows, 0 failures, about 100 s (two processes). 103 rows are the section's
(their values are unchanged); 133 are `horn_muted`'s.

**Velocity to loudness, held note** (LUFS momentary max of a 0.9 s note; median, lowest and highest over every
semitone of the range):

| Velocity | 16 | 28 | 40 | 52 | 64 | 76 | 88 | 96 | 104 | 112 | 120 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `horn_muted` | -39.2 | -36.3 | -33.5 | -30.7 | -27.9 | -25.0 | -22.1 | -20.2 | -19.0 | -17.8 | -16.6 | -15.7 |
| lowest | -39.4 | -36.5 | -33.7 | -30.9 | -28.0 | -25.2 | -22.2 | -20.3 | -19.1 | -17.9 | -16.7 | -15.8 |
| highest | -39.1 | -36.2 | -33.4 | -30.6 | -27.7 | -24.9 | -22.0 | -20.1 | -18.8 | -17.7 | -16.5 | -15.6 |

**One staccato note** (its loudest 100 ms, LUFS; what is levelled is a RUN of staccato notes, below):

| Velocity | 16 | 28 | 40 | 52 | 64 | 76 | 88 | 96 | 104 | 112 | 120 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `horn_muted` | -36.8 | -33.9 | -31.1 | -28.3 | -25.5 | -22.7 | -19.8 | -17.9 | -16.6 | -15.4 | -14.2 | -13.3 |
| lowest | -37.3 | -34.4 | -31.5 | -28.4 | -25.8 | -23.0 | -20.2 | -18.3 | -17.0 | -15.8 | -14.6 | -13.7 |
| highest | -36.6 | -33.7 | -30.9 | -28.0 | -25.1 | -22.3 | -19.4 | -17.6 | -16.2 | -15.0 | -13.9 | -13.1 |

Smallest step between two neighbouring velocities on any semitone: `horn_muted` +0.83 dB held, +0.82 dB staccato (385 steps each).

**Runs of short notes at p, f and ff** (velocity 50 / 96 / 120; notes sounding 88 % of their slot, as
`music/perform/response.py` measures them; dB against the held note at the same velocity, 400 ms meter):

| Id | Pitch | Dynamic | Held (LUFS) | sustain 0.10 s | 0.14 s | 0.20 s | 0.28 s | staccato 0.14 s | 0.28 s | marcato 0.14 s | 0.28 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `horn_muted` | E3 | p | -30.9 | -0.2 | +0.0 | -0.4 | -0.6 | +0.1 | +0.5 | +1.7 | +0.7 |
| `horn_muted` | E3 | f | -20.1 | +0.6 | +0.7 | +0.5 | +0.2 | +0.1 | +0.5 | +2.5 | +1.4 |
| `horn_muted` | E3 | ff | -16.5 | +0.8 | +1.0 | +0.7 | +0.4 | +0.1 | +0.6 | +2.5 | +1.4 |
| `horn_muted` | C4 | p | -30.9 | -2.6 | -1.3 | -0.8 | -1.4 | +0.0 | +0.5 | +0.1 | -0.7 |
| `horn_muted` | C4 | f | -20.0 | -1.1 | -0.4 | -0.2 | -0.7 | +0.0 | +0.4 | +1.4 | +0.4 |
| `horn_muted` | C4 | ff | -16.4 | -0.4 | -0.3 | -0.3 | -0.4 | +0.0 | +0.6 | +0.9 | +0.2 |
| `horn_muted` | G#4 | p | -30.9 | +0.6 | +0.2 | -0.5 | -0.5 | +0.1 | +0.5 | +1.4 | +0.5 |
| `horn_muted` | G#4 | f | -20.0 | +0.6 | -0.1 | -0.6 | -0.6 | +0.1 | +0.4 | +1.5 | +0.5 |
| `horn_muted` | G#4 | ff | -16.5 | +0.9 | +0.5 | +0.2 | +0.1 | +0.1 | +0.5 | +1.8 | +1.0 |

`horn_muted`: staccato runs +0.0 to +0.6 dB of the held note; sustain runs -2.6 to +1.0 dB (0.10 s notes: -2.6 to +0.9); ff staccato sixteenths read -16.3, -16.4, -16.4 LUFS against held ff notes of -16.5, -16.4, -16.5.

| Measure | `horn_muted` | Target |
| --- | --- | --- |
| Pitch, the contract's battery (8 probes x 4 articulations), worst | 3.99 c | +-5 c |
| Pitch, every semitone at velocity 40 / 96 / 120, worst | +2.75 c | +-5 c |
| Reference level, sustain, velocity 96 (battery median) | -20.23 LUFS | -20 +-2 |
| Loudness spread across the range, sustain (battery) | 0.09 dB | <= 6 dB |
| Velocity 96 on every semitone: lowest | -20.30 LUFS | within 1 dB of -20 |
| Velocity 96 on every semitone: highest | -20.13 LUFS |  |
| Spread over the range at any one velocity, held | 0.33 dB | <= 3 dB |
| Spread over the range at any one velocity, staccato | 0.83 dB | <= 3 dB |
| Dynamic range velocity 30 -> 120 | 19.2 dB | >= 10 (brass 15-25) |
| Centroid rise velocity 30 -> 120, mean | 1.29 oct (smallest 0.37 oct) | >= 0.6 oct |
| Colour from one semitone to the next, velocity 64: largest centroid jump | 0.35 oct (at G#3; mean 0.097 oct) | (own) |
| ... velocity 112 | 0.59 oct (at C3; mean 0.147 oct) | (own) |
| A recording at its own key and dynamic: largest change in a band | 3.3 dB | (own) |
| Attack at velocity 110, held note: within 5 dB of the level, slowest | 28 ms (median 22 ms; within 2 dB: median 27, slowest 46 ms) | his real short notes: 25-28 ms to -6 dB |
| Attack at velocity 30: within 5 dB, median | 40 ms (slowest 77 ms) | softer than firm |
| Staccato at velocity 100: within 5 dB, slowest | 30 ms (median 20 ms) |  |
| Onset (-20 dB) after the written start, velocity 100: latest - earliest | 6 ms (median 5 ms) | <= 12 ms |
| Slur: the new note's fundamental against the old one's at the junction, worst | 10.6 degrees | <= 20 (in phase) |
| Slur: deepest dip of the 20 ms level at a junction | 1.37 dB (a held note's 20 ms level dips 0.4 dB by itself (90th percentile)) | <= 4.5 dB (own) |
| Slur: highest bump | 1.91 dB (a held note's rises 0.3 dB by itself) | <= 4.5 dB (own) |
| Slur: worst click score; clicks found | -2.7 dB | < 12 dB; 0 |
| Slur: pitch between the glides, worst | 0.65 c | +-5 c |
| No vibrato unless asked for: pitch movement of a held note | +-0.56 c | <= 3 c |
| `params.vibrato` = 1: rate | 4.98 Hz (depth +-13.3 cents) |  |
| `params.vibrato` = 1: mean pitch | -0.37 c | +-5 c |
| `vibrato` 0.5, `vibrato_rate` 6.3: rate | 6.30 Hz (depth +-6.7 cents) |  |
| A 14 s note (the recording loops): loudness range | 1.03 dB | <= 3 dB |
| A 14 s note: clicks; pitch after 8 s | 0; +0.49 c | 0; +-5 c |
| Crescendo pp -> ff on one note: span | 21.0 dB | >= 15 dB |
| Crescendo: loudness falls back by | 0.03 dB | <= 1 dB |
| Crescendo: centroid end / start | x3.46 (454 -> 1571 Hz) | >= 1.6 |
| Marcato: accent over its own body | 4.72 dB | >= the held note's + 2.5 dB (0.5) |
| Marcato: attack brighter than a held note's | x1.63 |  |
| Repeated sixteenths: onset jitter | 3 ms | <= 8 ms |
| Repeated sixteenths: likeness of neighbouring attacks (1.00 = one recording twice) | 0.352 | < 0.97 |
| Repeated sixteenths: loudness from note to note | 0.59 dB | <= 1.5 dB |
| Repeated sixteenths: level between two notes | -27 dB | <= -8 dB |
| A chord against one note | +6.93 dB | +6.0 +- 2.5 dB |
| Two players on one pitch against one | +3.01 dB |  |
| Peak, one note at velocity 127 (mid range) | -8.8 dBFS | <= -3 |
| Peak, the loudest chord at full polyphony | -3.0 dBFS | < -1 |
| ... true peak | -2.9 dBTP | < -0.5 |
| DC offset | 0.00000 | < 1e-3 |
| Click score at note-off (sustain) | 0.1 dB | < 12 dB |
| Release: t60 | 0.33 s | fits the tail |
| Speed: 30 s of dense writing | 2.0 s (168 notes, peak -1.7 dBFS, true peak -1.7 dBTP) | < 15 s |

Centroid at velocity 30 / 64 / 96 / 120 (Hz), `horn_muted`: A#2 413 / 453 / 1036 / 1133; F3 570 / 618 / 830 / 1059; C4 455 / 515 / 805 / 1850; G4 401 / 432 / 610 / 1290; D5 610 / 656 / 725 / 788.
Energy between 1 and 8 kHz against the section's open horn (one player, same pitch and velocity), median: 7.3 (range +0.7..+13.9 dB over 5 pitches x 2 dynamics)

Audition `audition/horn_muted_v1` (57.5 s; a scale, a staccato run, the leitmotif slurred, a fanfare, pp to ff on one note,
velocity steps, sixteenths at p, f and ff, sforzato accents, four players): integrated loudness -19.7 LUFS, momentary
max -12.3, peak -4.6 dBFS, centroid 997 Hz, clicks found 0.

## 1.6 Iterations (weakest measured point -> change -> before / after)

| # | Weakest measured point | Change | Before -> after |
| --- | --- | --- | --- |
| 1 | repeated sixteenths were one recording every time (likeness of neighbouring attacks 1.00): with roots 3 to 7 semitones apart no second recording was near enough to take turns | short notes alternate between the nearest roots up to 3 semitones further away, all moved onto the same target | 1.00 -> 0.35 |
| 2 | the crescendo fell back 1.35 dB: a blend of two filters' outputs is quieter than either | the loss is computed from the partials' amplitudes and given back | 1.35 -> 0.83 dB (after 7: 0.03) |
| 3 | runs of staccato sixteenths 0.8 to 2.0 dB under the held note (single notes were levelled, not runs) | short notes are levelled as runs of sixteenths | -2.0..-0.8 -> +0.0..+0.6 dB |
| 4 | a recording at its own key and dynamic came out up to 11.7 dB different in a band: the timbre followed the recording's level deviation as strongly as the model says, and the recordings do not (1.26 against 2.06 dB per dB) | the coupling is measured per mute (24 %); `keep` 0.6 -> 0.85 | 11.7 -> 6.0 -> 3.3 dB; the centroid jump between semitones stayed (0.34 -> 0.35 oct) |
| 5 | headroom: four ff notes peaked at -1.46 dBFS | top of the level curve lowered by 0.6 to 0.8 dB; the attack leveller (from the trumpets: the filter made bright attacks up to 8 dB louder than their body) | -1.46 -> -2.98 dBFS |
| 6 | the centroid fell from velocity 96 to 120 on D5 (712 -> 703 Hz): one recording, nearly a sine | none in the engine (it is what the recording is); the check allows 3 %; after the other changes 725 -> 788 Hz | reported |
| 7 | the loudness of a held note moved by itself: a recording's upper partials come and go while its level stays, and through a filter that lifts them that is loudness (a 14 s note: 2.4 dB) | the loudness of the body through each filter is levelled, from the level of every partial along the recording | 14 s note 2.40 -> 1.03 dB; crescendo fall-back 0.83 -> 0.03 dB |

## 1.7 Dropped, and not offered

* A#2's softer recording (v1): the fit gives both A#2 recordings the same effort; only the louder is played.
* A phase rotator for headroom: measured, it made the worst note 1.2 to 2.7 dB WORSE (the room in the recordings
  has spread the phases already). Off.
* An open one-player horn from TinySOL: the 117 recordings are measured for the model and the player could play
  them (as it plays TinySOL's trumpet in the trumpet folder), but it was not asked for and is not built.
* Not offered: a hand-stopped horn ("+"), bells up, flutter tongue, a2/a4 doubling of one note, notes below G2.

## 1.8 Self-critique: what could not be judged by ear

Nothing here was heard. In the order in which I would listen (`audition/horn_muted_v1.wav`, rendered by
`make_audition.py horn_muted`):

1. **Is it the right colour?** The recordings' own colour is kept (15 % of each recording's deviation from the
   model is taken out). Whether VSCO's "mute" is the sound a composer means by a muted or stopped horn (thin and
   nasal at p, a rasp at ff) is for an ear. Sections "scale" and "sforzato accents".
2. **The dynamics are mostly the model.** D5 and F5 have one recording each (an f), the low notes' loud recordings
   are an mf: a pp up there and an ff down there are that recording plus what TinySOL's OPEN horn gains or loses
   between the two dynamics. That a mute changes with effort as the open horn does is an assumption; the fit
   leaves 3 to 8 dB rms per recording. Section "pp to ff on one note" (D4: the model above velocity 98).
3. **Every firm attack is made**: the recording's bloom played faster, a cycle at a time. No muted short note was
   ever recorded to compare with. Sections "staccato", "fanfare", "sixteenths p, f, ff".
4. **The gaps.** F#3 to B3 are the F3 or the C4 recording moved up to 3 semitones (4 at ff); the colour steps by up
   to 0.59 octave of centroid from one semitone to the next at ff (C3, where A#2's recording hands over to D#3's).
5. **Slurs** align only the fundamentals of the two notes (measured: within 11 degrees at every junction; the
   20 ms level moves by up to 1.9 dB); no lip slur, no valve.
6. **Four players from one**: the same recordings a few ms and cents apart. Two on one pitch add 3.0 dB, as two
   different sounds would, but they are not two horns. Section "four players".
7. **Loops** after 3.3 to 16 s (D5 and F5 loop first): seam matched on the fundamental, 50 ms crossfade.

## 1.9 For the lead

* **Seat** (not judged by ear): the horns' (pan -0.40, width 0.5, send -9 dB), the stem the brass is in, visual kind
  `section`. Calibrated alone at -20 LUFS for velocity 96 like every id: a real mute takes level away, so in a mix
  it wants to sit under the open horns (try -4 to -8 dB).
* **After merging** (not touched here): `python music/perform/instruments.py --update`,
  `python music/perform/response.py --update`, `python music/tools/dynamic_tables.py`. `CREDITS.md`: TinySOL's horn
  is MEASURED for this id (its harmonic levels are the dynamic model); no TinySOL audio is played by it, and the id
  renders with VSCO 2 CE alone. `music/REPORT.md` ("dropped as unconvincing: muted horns") and `docs/LIBRARIES.md`
  ("muted horn: not built yet") are out of date.
* **For the interpreter**: `con sord.` and stopped notes ("+") can both go to `horn_muted` (there is one muted
  colour); a `sfz` on a stopped note is a `marcato`. Staccato runs land on the held level (+0.0 to +0.6 dB), a
  0.10 s `sustain` note within 2.6 dB of its mark.

# Part 2: `horns`, the section (a4), as it was

`INSTRUMENTS = {"horns": ...}`, family `brass`, sounding pitch, `max_polyphony = 4`, `tail = 2.0 s`.

## Ranges and articulations

| Articulation | Range (MIDI, sounding) | What it is |
| --- | --- | --- |
| `sustain` | 41 (F2) - 77 (F5) | held note, natural tongued attack, velocity + `expr` swells (timbre and level) |
| `legato` | 41 - 77 | a note starting within 40 ms of the previous note's end is **slurred**: one continuous tone per player, the pitch glides (35-70 ms lip slur), no new attack. An unconnected legato note = sustain with a 12 ms softer attack. `params.legato = True` on a sustain note does the same. |
| `marcato` | 41 - 77 | accent: the same player's staccato take (one dynamic step brighter, +1 dB) over a sustain that enters under it and settles 2 dB below the written level |
| `staccato` | 41 - 77 | real short-note takes (2 round robins x 3 layers), played out with their room; principal-led section (see below) |

Not offered in this id: **muted / stopped**. VSCO has 17 con-sordino takes (9 roots, 1-3 layers), but they would
need a calibration of their own and the dark intro is served by soft sustain chords. Dropped, not faked. (Since
2026-12-07 they have that calibration and are the id `horn_muted`: Part 1.)

### Section model (what a "note" means)

* A lone note is the whole section in **unison: 4 players**. Simultaneous notes split the section like real
  divisi: 2 notes -> 2 players each, 3 notes -> 2+1+1 (top voice doubled), 4 notes -> 1 each. A 4-note chord is
  therefore as loud as the unison (measured -0.93 dB), as with four real horns.
* Each player has a seat (pan -0.5/-0.17/+0.17/+0.5), a lateness (0/6/11/17 ms), a tuning offset
  (-2.0/+0.85/-0.7/+1.85 cents, mean 0), independent pitch drift (+-1.5 c at ~0.6 Hz) and jitter (+-0.6 c at ~4 Hz),
  a level (0/-1.2/-0.6/-1.8 dB) and a dynamic offset. After the attack, each player continues in a different stretch
  of the take (horns_zones.spliced, correlation-matched jump), so four players made from one recording do not
  share micro-fluctuations and harmonic phases. Players slur together (lateness only at phrase entry).
* Staccato is **principal-led**: the first player of the note at 0 dB, the others 6 dB under, each on a
  *different* take. Two players on the same take a few ms apart comb-filter.

### params (all optional)

| key | default | effect |
| --- | --- | --- |
| `players` | auto (divisi) | force 1..4 players for this note (`1` = solo horn) |
| `spread` | 1.0 | section looseness: scales lateness, detune, drift, seating, level offsets, splices (0 = all players identical) |
| `detune` | 0 | cents added to every player |
| `bright` | 0.0 | shifts the timbre dynamic by 0.3 x bright (e.g. +1 = brassier/cuivré at the same level, -1 = darker) |
| `legato` | False | treat a `sustain` note as slurred |

`expr` works on every sustained articulation: the dynamic is `velocity/127 * expr(t)` and changes level **and**
timbre continuously (crescendo pp -> ff: +22.4 dB and +39.6 dB brass index, monotonic, click-free).

## Sources and licence

VSCO 2 CE (Versilian Studios), **CC0 1.0**, located with `core.paths.library("vsco2ce")`:
`FHornSus.sfz` / `FHornStac.sfz` (`FHornMute.sfz` measured, unused), WAVs in `Brass/F Horn/sus/` and
`Brass/F Horn/stac/` (one player, "MOHorn"). File names are an octave low; the SFZ key mapping is used. Roots used:
43 46 50 53 57 60 74 77 (sus: 3-4 layers below C4, **one soft take** at D5 and F5, **nothing between 60 and 74**;
stac: 2-3 layers x 2 round robins). Everything else is our own code (procedural DSP in `horns_dsp.py`).

## How it works (files)

| File | What |
| --- | --- |
| `instrument.py` | section/divisi logic, legato phrase renderer (one continuous resampled tone per player), take choice, staccato/marcato |
| `horns_zones.py` | sample measurement, preparation (onset alignment, DC block, pitch flattening, slow level flattening, loudness normalisation), splices, loops |
| `horns_dsp.py` | variable-rate windowed-sinc resampler (a copy of `core.resample`'s method generalised to a time-varying step, 16 zero crossings), wave steepening, timbre `tilt`, time-varying low-pass, `SectionSum` (in blocks, bounded memory), `sosfiltfilt_inplace` |
| `horns_calib.py`, `horns_trim.py` | write `calibration.json` (per-take tuning, pitch curves, loudness, timbre tables, per-pitch level trims) |
| `horns_metrics.py` | brass index, comb check, slur continuity |
| `test_horns.py`, `make_audition.py` | tests, auditions |

Regenerate the calibration: `python music/instruments/horns/horns_calib.py` (takes, ~50 s), then
`... horns_calib.py --trim --bright` (timbre tables + level trims, ~90 s). `calibration.json` is committed.

**Calibration per take:** onset (all layers aligned on it); tuning; **pitch curve** of every sustain take (0.2 s
windows, 0.1 s hop) used to read the take at exactly its key (the takes drift by up to ~8 cents and players
continue in different stretches); loudness (K-weighted, every take to the same level, so velocity alone sets the
level); slow level flattening after the attack (+-6 dB, removes the player's unintended swells, so `expr` is the
only swell); loop points on whole periods; DC block. Staccato takes: static tuning correction (-17..+33 cents
measured); 2 takes whose correction does not hold (>4 cents afterwards) are excluded.

**Timbre (the heart of "soft and heroic").** Brightness is measured as the *brass index* BI: mean level of the
harmonics that fall in 0.7-5 kHz, relative to the total harmonic power (works at every pitch: low notes h8-h50, high
notes h3-h8). For each root a shared curve runs from the softest sustain take (pp anchor) to the **same player's ff
staccato** at that root (smoothed over roots, at least 22 dB brighter, never darker than its brightest sustain take),
convex in the dynamic (the tone opens fastest near the top). Per block the renderer plays the single take whose own
BI is nearest the target (plus a dynamic-position term, with hysteresis; switches = 80 ms crossfades with gains
compensated for the takes' measured correlation) and a calibrated **tilt** moves it exactly onto the curve:
* brighter: **nonlinear wave steepening**, the Riemann solution of lossless nonlinear propagation in the bore
  (high-pressure parts travel faster, fronts steepen, energy moves to high harmonics; Hirschberg et al. 1996),
  implemented as an exact inverse time map below the shock (sigma <= 0.92), band-limited and DC-blocked; plus a
  +5 dB zero-phase "ring" shelf at 1.6 kHz (bell radiation);
* darker: a zero-phase high shelf above 2.5 f0 (down to -24 dB); below pp a tracking low-pass (distant, round).
Each take's BI-vs-tilt table is measured (`calibration.json: tilt`) and inverted at play time.

Why one take at a time: mixing two takes of the same note (the usual dynamic crossfade) makes their fundamentals beat
slowly; one player's held note wobbled +-5 dB (100 ms windows) that way. Now +-1 dB.

**Section summation.** Four players on one pitch, summed coherently at one point, fade by 10+ dB as their partials
drift in and out of phase. In a hall the listener hears close to the power sum. `SectionSum` keeps the coherent mix's
waveform and steers its short-time band powers (STFT 85 ms, smoothed ~60 ms x 3 bins, limited -6..+9 dB) towards the
sum of the players' powers. Chords and single players are untouched by construction.

**Memory: bounded, same samples.** `SectionSum` used to hold the players' power spectrogram for the whole piece and
run a whole-piece STFT, 3 x 3 smoothing and ISTFT with all their copies: 12.2 GB for a 10-minute part (spike S4), about
1.2 GB per minute. It now computes the same result in blocks of 128 frames (2.7 s), sample for sample. Each step
repeats scipy's own arithmetic in the same order: the STFT frames of a slice of the mix; the smoothing's time pass,
which scipy computes as a running sum along each line, so the sum is carried from block to block (`_running3`); and
istft's overlap-add in frame order, written back into the mix in place. One number still couples the whole piece:
the gain floor `eps` follows the loudest bin of the whole mix, so no gain is known before the last note is rendered,
and the players' power sum P (float64, 1.5 MB per second of music) has to be kept until then. P lives in 2 MB
chunks. After each note `render_notes` tells `SectionSum.release()` which frames no later player can reach (every
buffer of a note starts at or after its start), and those chunks go to an anonymous temporary file (deleted on
close). `apply()` reads each chunk back once. The hint is not trusted: a write to a chunk that was already put away
reads that chunk back first. The final 15 Hz zero-phase high-pass is `sosfiltfilt_inplace`: scipy's sosfiltfilt in
place, in chunks, with the same bits. The mix is allocated column-major, the layout the old sosfiltfilt returned, so
`render()`'s float32 array matches the old one in layout too: the battery's DC offset (a mean over time, which depends
on the summation order) reads exactly as before. The frames are computed without scipy's copies
(`_frames_of`: window product, rfft, scale, the same operations), so the extra pass over the mix that `eps` needs
costs less than those copies did.

Proof, all against the old code:
* The Tithe's horns (the track and the four stingers) hash as before. A full build of The Tithe (`vo build
  the-tithe --app`) passes `vo golden` with 97/97 outputs identical.
* Randomised tests (blocks of 1 to 128 frames, chunks of 1 to 64, with and without release hints) and
  `sosfiltfilt_inplace` against scipy are bit-identical.
* The 10-minute render_scale part rendered by both versions side by side: the same output hash. CPU 102.4 s
  (old) and 100.9 s (new); the section stage alone took 15.6 s instead of 17.0 s (6 minutes, median of 3).
* `music/tools/render_scale.py --jobs 1 --only horns` (synthetic busy part, fresh process):

| Part | Peak before | Peak after | CPU before | CPU after |
| --- | --- | --- | --- | --- |
| 10 minutes (1163 notes) | 12.20 GB | **1.16 GB** | 137.3 s | 104.5 s |
| 16 minutes (1883 notes) | about 20 GB (S4's 1.2 GB per minute) | **1.55 GB** | - | 159.7 s |

The machine was shared with other jobs during these runs, and CPU seconds moved by tens of percent between runs of
the same code. The side-by-side run above is the fair speed comparison. What still grows with length is the mix itself (float64,
plus render()'s float32 copy: 65 MB per minute) and the temporary file (1.5 MB per second of music, in the OS file
cache or on disk, not in the process). A single phrase is still rendered whole: a slurred line of several minutes
would need its own arrays of that length.

**Levels.** Dynamic d = (velocity/127) * expr. Level 30 dB per unit up to d = 0.8, 20 dB per unit above (brightens far
more than it gets louder at the top, keeps headroom). Per-pitch trims measured at velocity 40, 96 and 120 and
interpolated in d, so the register balance is flat at pp and ff too, not only at the reference velocity.

## Measurements (final, v3; `test_results.json`, `audition/horns_v3.json`)

| Measure | Value | Target |
| --- | --- | --- |
| Pitch, battery (sustain/legato/marcato, YIN), worst | 4.17 c (F2 legato) | +-5 c |
| Pitch, every 2nd semitone at vel 40 and 120 (YIN), worst | 3.33 c | +-5 c |
| same, spectral peak (info: locks onto one player's partial) | 5.64 c | - |
| Pitch, one player (spectral) / leitmotif notes inside the slurs (YIN) | -1.81 c / 1.97 c | +-5 c |
| Pitch, staccato: every take alone (root, +-2 st) / leading player | 4.93 c / 2.28 c | +-5 c |
| Pitch, staccato a4 sum (spectral peak, 3 seeds) | 10.99 c | exception, below |
| Reference level, sustain vel 96 (median) | -20.01 LUFS | -20 +-2 |
| Loudness spread vel 96, battery probes / every semitone | 0.76 dB / 1.6 dB | <= 6 dB |
| Register spread every semitone at vel 40 / 120 | 1.2 dB / 0.9 dB | (own) |
| Dynamic range vel 30 -> 120 (B3) / per register | 18.1 dB / 18-20 dB | >= 10 (brass 15-25) |
| Brass index rise vel 30 -> 120 (A2 F3 C4 E4 G4 A#4 D5 F5) | 43 40 45 43 40 29 24 25 dB | >= 15 dB (own) |
| 1-4 kHz energy share rise vel 30 -> 120 (A2..A#4 / D5, F5) | 13-28 dB / 6.6, 7.6 dB | >= 8 dB to A#4 (own) |
| Brightness rise / loudness rise, mid register | > 1.2 (BI +24..+45 dB for +18..+20 dB) | brighten faster |
| Spectral centroid vel 30 -> 127: A2 / D4 / G4 / D5 | 291->491 / 327->668 / 412->685 / 600->711 Hz | rises |
| Fizz: energy > 8 kHz at ff (G4 vel 127) | -44.5 dB re total | <= -30 |
| Peak: single note vel 127 / 4-note chord ff (true peak) | -4.06 dBFS / -5.12 dBFS (-5.11 dBTP) | <= -3 / < -1 |
| DC / clicks at note-off / at slurs | < 1e-5 / <= 0.1 dB / <= 0.2 dB | < 1e-3 / < 12 dB |
| Release t60 / re-swell / end level | 0.37 s / 0 dB / silent | fits tail |
| Crescendo pp -> ff: fall-back / span / BI rise / clicks | 0.0 dB / 22.4 dB / 39.6 dB / 0 | monotonic |
| Slur, one player: dip / bump (20 ms RMS) | 2.15 / 1.40 dB | <= 3 dB (own) |
| Slur, a4 leitmotif: dip / bump (50 ms RMS) | 3.49 / 3.03 dB | <= 4 dB (own) |
| Unison comb (unison vs players' power sum): worst / mean | 2.4 / 0.61 dB | (own) |
| L/R correlation of the unison | 0.38 | 0.3-0.97 |
| Marcato accent over its sustain / attack brighter by | +8.7 dB / +7.1 dB BI | (own) |
| Staccato: level 0.4-0.6 s after onset / round robin corr | -42 dB / 0.82 | short / varied |
| Speed: 30 s dense part-writing / 74.6 s audition | 3.1 s / 16.7 s | 2 min < 1 min |

Test: `python music/instruments/horns/test_horns.py` -> **103 rows, 0 failures**, ~80-100 s, one process.

### Exception: staccato section pitch (argued, explicit)

`standard_battery(..., pitched=["sustain", "legato", "marcato"], pitch_method="yin")`: staccato is taken out of the
battery's pitch check and tested in `test_horns.py` section 2b instead. Reason, measured: the staccato takes are 0.2 s
notes with pitch scoops (+30..+85 cents in the first 15-45 ms, falls at the release). Each take alone and the leading
player are within +-5 cents (4.93 / 2.28 c, spectral = energy-weighted, the body you hear). But the FFT peak of a SUM
of four different such takes is not defined to +-5 c: a 0.2 s lobe is about +-30 c wide and the cross terms of
differently chirping takes skew it (equal-level takes: 5-67 c depending only on the random seed; principal-led: <= 11 c;
the leader alone: 2.3 c). The YIN mean does not rescue it either (single takes read up to 31 c off, dominated by the
release fall). So the section sum gets a sanity bound of +-15 c, and the +-5 c contract target applies to every take
and to the leader. Per the lead's core update, sustained articulations use the YIN mean pitch (section-thickened
tones); the spectral worst case is still reported (5.64 c, one player's partial).

## Iterations (weakest measurable point -> fix -> before / after)

Development, before the first audition (test-driven; numbers from `test_horns.py` / scratch measurements):

1. **Steepening was only self-phase-modulation.** `x(t + beta x(t))` gives J_n(sigma) harmonics; at sigma 0.8, h4 was
   -36.8 dB vs the Fubini -19.3 dB. Exact inverse time map (implicit Riemann solution): within 0.6 dB of Fubini up to
   h8 (h4 -18.9 dB).
2. **Crescendo fell back 8.3 dB** (four copies of one take beating coherently). Per-player splices into different
   stretches of the take, independent drift/jitter, level offsets: fall-back 8.3 -> 0.0-0.6 dB.
3. **One player's held note wobbled +-5 dB** (two takes of the same note mixed by the dynamic crossfade). One take
   at a time + calibrated tilt: +-5 -> +-1 dB; one-player slur steps up to 10.4 -> <= 3.5 dB.
4. **The a4 unison faded by up to 14 dB in 100 ms windows** (Rayleigh interference). Section summation:
   100 ms loudness of the leitmotif from -20..-34 to -22..-29 LUFS.
5. **Sustain pitch up to +7.4 c** (players continue in later parts of takes that drift). Pitch-curve flattening of
   every sustain take: each player within 0.7 c of its intended offset; D#3 a4 +7.4 -> -2.1 c.
6. **Staccato a4 pitch +40 / +26 / -13 c** (two players on the same take a few ms apart = comb; one unstable take).
   Distinct takes, take exclusion, principal-led section: leader <= 2.3 c, sum <= 11 c (exception above).
7. **Section slurs dipped 8.7 dB** (players slurring a few ms apart change their relative phase by 2 pi df dt).
   Synchronous slurs: 8.7 -> 3.5 dB.
8. **DC 1.5e-3 and ff single-note peak -2.63 dBFS.** DC-blocked steepening output + final 15 Hz block, gentler level
   slope above d = 0.8: DC < 1e-5, peak -4.06 dBFS.
   Test status across development: 17 failures (first full run) -> 22 (new stricter checks) -> 6 -> 5 -> 1 -> 0.

Auditions (`audition/horns_vN.png/.json`; WAVs are regenerable):

* **v1** = the architecture above. Weakest point measured afterwards: register balance off the reference velocity:
  loudness spread over every semitone **7.8 dB at vel 40 and 7.1 dB at vel 120** (low register 6-7 dB too loud at ff;
  the single vel-96 trim itself caused most of it: untrimmed the ff spread is 3.2 dB).
* **v2**: per-pitch trims at three dynamic anchors (vel 40/96/120), interpolated in d. Spread at vel 40 / 96 / 120:
  **7.8 -> 1.2 dB, 1.2 -> 1.6 dB, 7.1 -> 0.9 dB**. Next weakest point: the brightness reversal where players switch from
  the transposed C4 take to the transposed D5 take: G4 -> G#4 **-4.0 dB BI at vel 96** (-3.2 at 120, -3.0 at 64),
  right where the leitmotif turns (G4 A4 Bb4).
* **v3**: source-choice kernel widened in proportion to the gap between the bracketing roots (2.6 -> 5 semitones
  across 60..74, bracketing roots only), so the players hand over gradually (F#4 3/1, G4 2/2, G#4 1/3). G4 -> G#4
  reversal **-4.0 -> -3.0 dB (vel 96), ~-4 -> -2 dB (vel 120), -3.0 -> -2.0 dB (vel 64)**; largest adjacent BI step
  58..76: 4.0/4.0/3.2 -> 3.9/3.3/2.3 dB (vel 64/96/120; what remains is inside one take's transposition range).

## Self-critique: how real is it likely to sound, and why

I cannot hear it; this is reasoning from the measurements and the known acoustics of the horn.

Likely good: tuning and balance are measured flat (+-4 c mean pitch, 1-2 dB register spread at pp, f and ff). The
dynamic behaviour follows brass physics rather than a filter sweep: the BI rises 24-45 dB from pp to ff for 18-20 dB of
level, and at ff the added harmonics come from the same shock-wave mechanism as in a real bore (validated against the
Fubini spectrum), calibrated to the same player's own ff. Swells and slurs are continuous (a slur is one tone whose pitch
moves), crescendos are monotonic, nothing clicks, and the section does not phase or pump.

Likely weaker, and why:
1. **The leitmotif register is built from transposed takes.** Nothing was recorded between C4 and D5. F#4-B4 are C4 takes
   shifted up to +8 semitones or D5 takes shifted down to -8. Their attacks are time-scaled by up to 1.6x and their
   formant region moves; expect a slightly "smaller/nasal" colour on C4-shifted notes and a duller one on D5-shifted
   notes. D5/F5 have only one soft take, so all f/ff colour above G#4 is synthetic steepening: correct in spectrum
   (BI on target) but without the noise and roughness of a real blare.
2. **Four players from one player.** Splices, offsets, drift and different takes avoid phasing, but the four "players"
   share one tone colour, one attack style and no vibrato. Expect "one horn, thickened" rather than four individuals,
   especially exposed in pp unisons. The section-summation stage removes interference dips, but an STFT gain can soften
   very fast transients or make sustained unisons a touch "smooth".
3. **Articulation detail is generic.** No recorded slur transitions (no lip "blip" or partial-change noise), no release
   samples (the release is a 0.28 s fade of the sustaining take, t60 0.37 s, plus the take's own room), marcato is a
   layered construction. Staccato takes scoop by up to +85 c; the section staccato is principal-led to keep it clean,
   so it is a bit less "wide" than a real a4.
4. **Darkness.** VSCO's horn is a dark, bell-away recording; we calibrate ff to its own staccato ff, so the ff spectral
   centroid is ~650-710 Hz (literature for a mid-register ff horn is closer to ~1 kHz). The `bright` param or mixer
   presence can open it further; measured fizz headroom is large (-44.5 dB above 8 kHz).

What to improve next: formant (spectral-envelope) correction for the gap transpositions; a recorded or synthesised
lip-slur transient; a robust short-time pitch tracker to flatten staccato scoops (a Hilbert attempt was unreliable on
low notes and was reverted). (The con-sordino takes are now `horn_muted`, Part 1.)
