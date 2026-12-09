# trombones: the section and three single players

Four ids, all family brass, all from the VSCO 2 CE trombone recordings (CC0) plus our own DSP.

| Id | What it is | Range (sounding MIDI) | Polyphony | Written for |
| --- | --- | --- | --- | --- |
| `trombones` | a section of three (two tenors + bass trombone), v3 | 34-74 (Bb1-D5) | 3 players | The Tithe. Frozen: its samples were part of its golden outputs |
| `trombone_alto` | one alto trombone, v1 | 45-77 (A2-F5) | 1 | Beethoven 5, finale |
| `trombone_tenor` | one tenor trombone, v1 | 40-74 (E2-D5) | 1 | Beethoven 5, finale |
| `trombone_bass` | one bass trombone, v1 | 34-67 (Bb1-G4) | 1 | Beethoven 5, finale |

Part 1 below is the three one-player ids. Part 2 is the section id, as it was (one new known flaw added).
Nobody has heard any of this: every statement is a measurement, and section 1.8 says what a measurement cannot tell.

# Part 1: `trombone_alto`, `trombone_tenor`, `trombone_bass`

Code: `trombones_solo.py`. Calibration: `trombones_solo_calib.py` writes `solo_calibration.json`. Numbers:
`trombones_solo_measure.py` writes `solo_measurements.json`; `test_trombones.py` writes `test_results.json`
(rows prefixed with the id). Auditions: `audition/trombone_{alto,tenor,bass,trio}_v1.*`.

## 1.1 Why three ids, and why the tenor has its own

Beethoven writes three staves (alto, tenor and bass trombone), one player each, so the piece has three tracks.
The tenor could have been `trombones` with `players` = 1. It is `trombone_tenor` instead, because:

* `trombones` could not change by one sample (The Tithe's golden hashes), so nothing new could go into it. The alto
  and the bass need a new engine (formants, a real ff, a tongued start, levelled takes), and a tenor on the old
  engine between them would not match. Measured the same way on the section id: its sustained ff against its own
  ff short notes is uneven from note to note, in 3-5 kHz from 8 dB under to 13 dB over, in 5-8 kHz from 24 dB
  under to 18 dB over (the new ids from F#2 up: 1 dB over to 8 dB under); an ff note reaches -3 dB of its level
  after 85 ms (median) and the slowest after 285 ms (the new ids: 49 to 77 ms, slowest 125 ms).
* `trombones` with one note is not one player in the middle. It picks one of three seats by register (below Bb2
  the bass trombone's, with a low shelf), sits 2.0 dB to the right (measured) and 1.2 cents sharp, and accepts
  three notes at once. A one-player id rejects a second note, so an importer finds a chord on a one-player staff.
* One engine for all three makes them a set: same level curve, same attack, same ff, calibrated the same way.

The names keep the folder's ids together in every sorted list (`trombone_alto`, `trombone_bass`, `trombone_tenor`,
`trombones`).

## 1.2 Ranges and articulations

| Id | Range | The part in the finale | Recordings it plays |
| --- | --- | --- | --- |
| `trombone_alto` | A2-F5 (45-77) | G#3-F5 (56-77), 296 notes | A2-A4: the recording 3 semitones below (the nearest root: +2 to +4). Bb4-F5: the F4 recording, +5 to +12 |
| `trombone_tenor` | E2-D5 (40-74) | C3-A4 (48-69), 296 notes | E2-F#4: the recording at the note (at most 1 semitone away). G4-D5: the F4 recording, +2 to +9 |
| `trombone_bass` | Bb1-G4 (34-67) | F2-C4 (41-60), 291 notes | C#2-Eb4: the recording 3 semitones above (the nearest root: -4 to -2). Bb1-C2: the F2 recording, -7 to -5. E4-G4: the F4 recording, -1 to +2 |

All four articulations cover the whole range of each id.

| Articulation | What it is |
| --- | --- |
| `sustain` | held note. Velocity x `expr` sets level and timbre. From mf up it starts with a tongue (1.5) |
| `legato` | slurred from the previous note when that ends within 40 ms of this start: no tongue, a 35 ms soft join. A legato note with nothing to slur from plays as `sustain` |
| `marcato` | the accent (the score's wedge): the tongued short note on top of a bright sustain that relaxes 1.5 dB into its body |
| `staccato` | short tongued note, one-shot (sounds 0.16 to 0.6 s whatever the written length) |

`params`: `legato` (bool, same as the articulation), `detune` (cents), `players` (must be 1 or absent; anything else
is a `PlayabilityError` that names the id `trombones`). Polyphony 1. Tail 1.0 s (t60 after note-off 0.39 s).

**What was checked.**
* The parts themselves, read from the CC0 MuseScore edition in this repo
  (`music/pieces/beethoven-5/source/musescore-7878515/`, parts "Alto Trombone", "Tenor Trombone", "Bass Trombone",
  measures 1127-1572 = the finale): the ranges above; note values from eighth to whole (per part 189 to 197
  quarters, 36 halves, 19 to 21 dotted halves, 24 or 25 wholes, 10 to 12 eighths, 8 to 10 dotted quarters); **no
  slur anywhere**; 9 staccato dots and 12 accent wedges per part; dynamics ff 14 times (bass 13), f 9, sf 5, p
  once. At half note = 84 a quarter lasts 0.357 s, in the Presto (whole note = 112) 0.134 s. So the finale needs:
  tongued notes that speak at once at f and ff, accents, short notes, long ff chords. Legato is not needed there
  and is kept for other pieces.
* The instruments' ranges as the orchestration manuals give them, from memory (not looked up in this session):
  alto A2-Eb5, tenor E2-Bb4 (D5 for a strong player), bass trombone Bb1 to about G4. The alto's range here ends
  on Beethoven's F5, one tone above the manuals. Pedal notes below E2 on the tenor are left to the bass.
* Of the 296 alto notes, 87 (Bb4 and above) are the F4 recording transposed 5 to 12 semitones. The tenor has 4
  such notes (G4, A4), the bass none.

## 1.3 Sources (all CC0 1.0, VS Chamber Orchestra Community Edition, `core.paths.library("vsco2ce")`)

| Folder | Files used | Role |
| --- | --- | --- |
| `Brass/OldTrombone/Sustain` | the 15 roots F2-F4, 5 layers each (124 files) | sustain, legato, marcato body |
| `Brass/OldTrombone/Short` | the same 15 roots, 3 layers, 1 to 5 round robins (151 files) | staccato, the tongue |

One horn (a 1950s Olds Super, a small-bore tenor) is all three instruments. The G4 sustain (only 2 layers) and
the folder `Brass/Tenor Trombone` (the section id's pedal register) are not used, so every layer of every note
comes from one root and the layers stay phase-aligned. The library has no alto and no bass trombone.

## 1.4 What makes an alto or a bass out of a tenor

Said plainly: **the alto is the tenor recording made a minor third lower, played 18.9 % faster. The bass is the
recording made a minor third higher, played 15.9 % slower.** Pitch, formants (the whole spectral envelope) and
every time constant move by that factor together, as they do between a smaller and a larger horn. For most of
each range nothing else is done to the timbre.

* **The size of the shift.** Against this small-bore tenor (bell 7.5 in, bore about 0.49 in) an alto has a bell of
  6.5 to 7 in and a tube a fourth shorter; a bass trombone has a bell of 9.5 to 10 in and a bore of 0.56 in (sizes
  from memory, not measured). A minor third (a factor 1.19) lies between the bell's ratio and the tube's for the
  alto, and between the bore's ratio and the bell's for the bass. It is one constant per id (`Spec.shift`: +3, 0,
  -3 semitones); +-1 semitone is as defensible.
* **Where the recordings end** (they span F2 to F4) the nearest one is transposed further than the shift: up to
  +12 for the alto's F5, +9 for the tenor's D5, -7 for the bass's Bb1. A plain transposition takes the formants
  along: that is the sped-up tenor. So an EQ puts them back to where the id's shift has them:

      gain(f) = M(f / 2^(shift/12)) - M(f / 2^(n/12))        n = the transposition used, in semitones

  M is the tenor's spectral envelope, pooled over the roots F2-C4 for each dynamic layer (plus the ff short notes
  for the top). Pooling is allowed because a brass envelope hardly depends on the note played: a single harmonic
  deviates from the pooled curve by 2.7 to 3.5 dB rms. The EQ cuts up to 30 dB and lifts at most 9 dB.
* **Checked against real recordings.** One recorded root is transposed to another root's pitch and compared,
  harmonic by harmonic up to 4 kHz, with that root's own recording (same layer; 350 pairs):

  | Transposed by | Shape error, plain | with the EQ | Tilt of the error, plain | with the EQ |
  | --- | --- | --- | --- | --- |
  | +2 semitones | 4.3 dB rms | 3.7 | +1.3 dB per octave | 0.0 |
  | +5 | 6.8 | 4.1 | +3.9 | +0.3 |
  | +7 | 8.6 | 4.1 | +5.9 | +0.7 |
  | -5 | 6.4 | 4.5 | -3.4 | -1.2 |
  | -7 | 7.9 | 5.3 | -4.7 | -2.2 |

  3.7 dB is what two takes of neighbouring notes differ by anyway. With the EQ a recording moved up a fifth is as
  close to the real one as a neighbour is; moved down a fifth the correction is good but not complete.
* **What comes out.** The spectral envelope of the alto, measured over the notes all three share (A2-G4), sits
  **+3.0 semitones** above the tenor's and its centroid is **1.21 times** the tenor's at the same pitch: lighter
  and brighter. The bass sits **-2.5 semitones** and **0.83 times**: broader and darker. The top note of each id
  loses the plain transposition's brightness: centroid 1355 -> 855 Hz (alto F5), 1133 -> 713 Hz (tenor D5),
  762 -> 529 Hz (bass G4).
* **Time.** The alto's attacks are 16 % shorter than the tenor's, the bass's 19 % longer (measured medians at ff:
  49 / 64 / 77 ms). At the alto's top the recording runs up to twice as fast, and so do its breath noise and its
  small level movements.

## 1.5 The engine

Shared with the section id: the calibrated recordings, the level curve (36 dB per decade of velocity below
velocity 96, 30 above), one recording per steady note EQ'd toward its neighbour layer, phase-aligned layer morphing
for moving dynamics, the darkening below mp, loops, the phase rotator. New in the one-player ids:

1. **Formants** (1.4).
2. **A real ff: shock partials.** The loudest sustained recordings are an f: against the same horn's ff short
   notes the recordings from D4 up lack 6 to 24 dB in 3-5 kHz and 17 to 32 dB in 5-8 kHz, those from A2 to C4 0 to
   18 and 6 to 31 dB, F2 and G2 nothing (`solo_calibration.json` "shock_report"). A real ff has shock waves in
   the bore; the ff short notes show it (harmonics falling only about 2 dB per harmonic up to 6 kHz, their phases
   lined up). From dynamic 0.80 to 0.95 (velocity 102 to 121, a marked ff) the missing upper partials are
   synthesised on top of the loudest layer:
   * the level and the phase of one strong harmonic of the recording are tracked (a 40 Hz lock-in, per channel),
     so every partial is exactly harmonic and shares the recording's pitch drift;
   * partial k gets the amplitude it lacks against the ff short note of the same root (minus 3 dB above 3 kHz: a
     short note's body is brighter than a held ff). Where the recording has the partial, the new one is added in
     its phase; beyond, the phase advance per harmonic is continued, so the waveform keeps its pulse;
   * partial k follows the blowing level as level^gamma(k), gamma = min(2.6, 0.5 + 0.6 log2 k): the upper partials
     bloom after the attack and move more than the fundamental. The law is read off two ff short notes, C4 and
     F4 (gamma 0.4 to 0.8 at k = 1, 2.1 to 2.5 at k = 8, 2.3 to 3.0 from k = 12);
   * a slow shared wander of up to 2 dB (4 Hz) keeps a held ff from being static;
   * nothing is generated below 1 kHz or above 10 kHz. No waveshaper, so no aliasing and no lifted breath noise.
3. **The tongue.** From dynamic 0.45 (fading in to 0.80) an unslurred note starts with the same horn's tongued
   short note, held 50 ms and cross-faded over 140 ms into the sustain. Its loudest 25 ms sits 3 dB under the
   sustain's level whichever take it is; the sustain is turned down under it so the two powers add up to the
   body's, and where the two recordings still add in phase the sum is taken back to the body. A sustain take that
   speaks slower than 100 ms is entered later. The marcato adds the tongue instead (+1 dB against the body at mf,
   -3 dB at ff) and that is its accent.
4. **Level takes.** Every sustain recording is played with its slow swell or sag taken out: from the end of its
   attack to its loop end the K-weighted level (200 ms windows) is held at its median (at most 4 dB of gain). The
   breath wander of a held note (+-0.3 dB) is the engine's.
5. **Level trims.** Every recording at every pitch of every id has its own trim (`solo_calibration.json`
   "levels": 269 to 285 sustain and 332 to 358 staccato trims per id), measured on the engine's own render at the
   recording's dynamic. The timbre stages are loudness-neutral (K-weighted, 50 ms blocks; for a morph the
   reference is the weighted mean of the recordings' own powers, so a morph cannot dip where two waveforms cancel).
6. **Loops.** A held note is looped from the recording's loop end on. (The section id loops only when the file is
   too short; see Part 2, flaw 10.)
7. **The centre.** The horn was recorded 2.8 dB to the right (median of 275 files; 0.6 to 4.6). Every recording is
   balanced to the centre; a seat is the mixer's. One player: no section spread, +-0.8 cents per note.
8. **Below the fundamental** a 4th-order high-pass at 0.55 f0 removes the room the soft recordings carry there
   (worst note -29 dB re the note before, -43 dB after).

## 1.6 Measurements (v1)

`python music/vo.py test trombones`: **464 rows, 0 failures** (358 rows for the new ids; 27 of the 464 are
information only), 120 to 155 s, 2 processes. The section id's 106 rows have the values they had (only its
render-time row moves, 5.9 -> 7.0 s, because a second process runs beside it).

| Quantity | alto | tenor | bass | Target |
| --- | --- | --- | --- | --- |
| Pitch, worst over every semitone, sustain (1 s notes) | 1.0 cents | 1.3 | 1.4 | +-5 |
| Pitch, worst over every semitone, staccato (3 velocities x 2 seeds) | 1.8 | 1.7 | 3.7 | +-5 |
| Reference level, sustain, velocity 96, median (battery) | -20.03 LUFS | -20.01 | -20.00 | -20 +-2 |
| Velocity 96 at EVERY semitone, min .. max | -20.03 .. -19.93 | -20.04 .. -19.92 | -20.12 .. -19.88 | spread <= 6 dB |
| Staccato (0.25 s), velocity 96, every semitone | -20.91 .. -20.54 | -20.86 .. -20.54 | -20.87 .. -20.43 | |
| **Loudness against velocity at every semitone, 19 velocities 20..127: smallest step, sustain** | **+0.47 dB** | **+0.43** | **+0.46** | > 0 |
| the same, staccato | +0.53 dB | +0.53 | +0.53 | > 0 |
| Dynamic range velocity 20 -> 127 (30 -> 120: 21.1 dB) | 27.9-28.0 dB | 27.9-28.2 | 27.9-28.2 | >= 10 |
| Peak, one note at velocity 127 | -11.1 dBFS | -11.6 | -10.8 | <= -3 |
| Click score at note-off, worst articulation | 1.2 dB | 1.2 | 1.2 | < 12 |
| Click score at legato junctions, worst / level dip there / old note under the new after 120 ms | -0.3 dB / 0.2-0.6 dB / 35 dB | 0.3 / 0.3-0.4 / 40 | 0.6 / 0.5-0.7 / 32 | < 12 / 0..6 / >= 20 |
| core `find_clicks`: legato phrase, 9 s f, 9 s ff, 9 s pp, crescendo, fanfare, 1 min of finale writing | 0 everywhere | 0 | 0 | 0 |
| Release: end of the buffer / re-swell | silence / 0 dB | same | same | < -70 dBFS / < 4 dB |
| 9 s held note, level max-min, f / ff | 0.37 / 0.25 dB | 0.39 / 0.29 | 0.40 / 0.25 | <= 3 |
| 9 s ff, 3-8 kHz band max-min (the shock partials across the loops) | 1.7 dB | 1.9 | 2.3 | <= 6 |
| A 1.2 s note against a 2 s note, worst | -0.18 dB | -0.12 | -0.27 | |
| Crescendo pp -> ff on one note: range / largest drop | 21.9 / 0.0 dB | 21.9 / 0.0 | 22.0 / 0.0 | >= 18 / <= 1.5 |
| Centroid at velocity 30 / 60 / 96 / 110 / 121 / 127 (middle of the range) | 563 / 662 / 927 / 1037 / 1299 / 1306 Hz (C#4) | 505 / 539 / 746 / 891 / 1135 / 1144 (A3) | 470 / 500 / 678 / 799 / 947 / 973 (D3) | rising |
| Velocity 96 -> 127: 2-8 kHz share / level | +6.8 to +10.0 dB / +3.6 to +4.0 | +10.5 to +13.7 / +3.7 | +9.3 to +15.7 / +3.7 | brightness faster than level |
| **Sustained ff (velocity 121) against the id's own real ff short notes, 3-5 / 5-8 kHz, median over the range** | **-4.5 / -4.4 dB** | **-4.4 / -4.0** | **-4.2 / -3.1** | -3 by design, about -4 with both notes' brightness shelves |
| the same, note by note from F#2 up | +1 .. -7 dB | 0 .. -8 | 0 .. -8 | |
| the same without the shock partials, median (worst note) | -11.2 / -19.8 (-30.4) | -11.6 / -20.2 (-30.7) | -7.6 / -13.5 (-31.1) | |
| the same on the notes made from the F2 recording (alto: none; tenor E2-F2; bass Bb1-D2) | | +11 / +17 | +14 to +20 | see 1.8, point 4 |
| Harmonic-to-noise ratio of the ff upper band (3-8 kHz), two notes | 27 / 35 dB | 25 / 34 | 18 / 28 | >= 12 |
| 19-24 kHz at the top note, velocity 127 (with = without the shock partials) | -53.8 dB | -57.7 | -73.2 | nothing added |
| Formant shift against the tenor / centroid ratio | +3.0 st / 1.21 | 0 / 1 | -2.5 st / 0.83 | +3 / 0 / -3 |
| ff note speaks: start to -3 dB of the body, median (slowest note) | 49 ms (123) | 64 (125) | 77 (111) | |
| the same without the tongue | 68 ms (169) | 82 (237) | 107 (341) | |
| ff note, slowest start to -6 dB of the body | 71 ms | 87 | 103 | <= 110 |
| A plain ff note's start above its body, median (max) | +0.3 dB (1.2) | +0.4 (1.8) | +0.5 (1.5) | at its level, not above |
| Marcato accent over a plain note | +4.3 dB | +4.4 | +3.5 | >= 1.5 |
| Twelve repeated ff quarter notes, spread of their peaks: median over 7 pitches (max) | 0.5 dB (0.7) | 0.5 (0.7) | 0.5 (1.9) | <= 3 |
| Left/right balance of a note | 0.0 dB | 0.1 | 0.2 | centred |
| Render: 1 min of the finale's writing at ff (125 notes) | 4.6 s | 6.0 s | 6.4 s | well under 1 min |

**Velocity to loudness** (momentary-max LUFS of one dry note; sustain 2 s, staccato 0.25 s; registers at 25 %, 50 %
and 75 % of the range). Every column rises with every step. The three ids and all registers agree within 0.2 dB
because every recording is trimmed onto one level curve: a marked dynamic is the same loudness on all three.

**`trombone_alto`**

| Velocity | F3 sustain | C#4 sustain | A4 sustain | F3 staccato | C#4 staccato | A4 staccato |
| --- | --- | --- | --- | --- | --- | --- |
| 20 | -44.5 | -44.5 | -44.5 | -45.0 | -45.0 | -45.0 |
| 26 | -40.4 | -40.4 | -40.4 | -40.9 | -40.9 | -40.9 |
| 32 | -37.1 | -37.1 | -37.2 | -37.6 | -37.7 | -37.7 |
| 38 | -34.5 | -34.5 | -34.5 | -34.9 | -35.0 | -35.0 |
| 44 | -32.2 | -32.2 | -32.2 | -32.7 | -32.8 | -32.8 |
| 50 | -30.2 | -30.2 | -30.2 | -30.7 | -30.8 | -30.8 |
| 56 | -28.3 | -28.4 | -28.3 | -28.9 | -29.0 | -29.0 |
| 62 | -26.8 | -26.8 | -26.8 | -27.3 | -27.4 | -27.4 |
| 68 | -25.3 | -25.4 | -25.3 | -25.9 | -25.9 | -25.9 |
| 74 | -24.0 | -24.1 | -24.0 | -25.0 | -24.9 | -24.7 |
| 80 | -22.8 | -22.8 | -22.9 | -23.8 | -23.7 | -23.5 |
| 86 | -21.7 | -21.7 | -21.7 | -22.6 | -22.5 | -22.3 |
| 92 | -20.6 | -20.6 | -20.7 | -21.5 | -21.4 | -21.3 |
| 98 | -19.7 | -19.7 | -19.7 | -20.5 | -20.4 | -20.3 |
| 104 | -19.2 | -19.2 | -19.2 | -19.6 | -19.6 | -19.5 |
| 110 | -18.4 | -18.4 | -18.5 | -18.7 | -18.7 | -18.7 |
| 116 | -17.8 | -17.8 | -17.8 | -18.0 | -18.0 | -18.0 |
| 122 | -17.1 | -17.1 | -17.1 | -17.3 | -17.3 | -17.3 |
| 127 | -16.6 | -16.6 | -16.6 | -16.7 | -16.8 | -16.8 |

**`trombone_tenor`**

| Velocity | C3 sustain | A3 sustain | F#4 sustain | C3 staccato | A3 staccato | F#4 staccato |
| --- | --- | --- | --- | --- | --- | --- |
| 20 | -44.5 | -44.5 | -44.5 | -45.0 | -45.0 | -45.0 |
| 26 | -40.4 | -40.4 | -40.4 | -40.9 | -40.9 | -40.9 |
| 32 | -37.2 | -37.1 | -37.2 | -37.6 | -37.7 | -37.7 |
| 38 | -34.5 | -34.5 | -34.5 | -34.9 | -35.0 | -35.0 |
| 44 | -32.2 | -32.2 | -32.2 | -32.7 | -32.7 | -32.7 |
| 50 | -30.1 | -30.2 | -30.2 | -30.7 | -30.7 | -30.7 |
| 56 | -28.3 | -28.3 | -28.3 | -28.9 | -28.9 | -28.9 |
| 62 | -26.8 | -26.8 | -26.8 | -27.3 | -27.3 | -27.3 |
| 68 | -25.4 | -25.4 | -25.4 | -25.9 | -25.9 | -25.9 |
| 74 | -24.0 | -24.0 | -24.0 | -25.0 | -24.9 | -24.7 |
| 80 | -22.8 | -22.8 | -22.8 | -23.8 | -23.7 | -23.5 |
| 86 | -21.7 | -21.7 | -21.7 | -22.6 | -22.5 | -22.4 |
| 92 | -20.6 | -20.6 | -20.6 | -21.5 | -21.4 | -21.3 |
| 98 | -19.7 | -19.7 | -19.7 | -20.5 | -20.4 | -20.3 |
| 104 | -19.2 | -19.2 | -19.2 | -19.6 | -19.6 | -19.5 |
| 110 | -18.5 | -18.4 | -18.5 | -18.7 | -18.7 | -18.7 |
| 116 | -17.8 | -17.8 | -17.8 | -18.0 | -18.0 | -18.0 |
| 122 | -17.1 | -17.1 | -17.1 | -17.3 | -17.3 | -17.3 |
| 127 | -16.6 | -16.6 | -16.6 | -16.7 | -16.8 | -16.8 |

**`trombone_bass`**

| Velocity | F#2 sustain | D3 sustain | B3 sustain | F#2 staccato | D3 staccato | B3 staccato |
| --- | --- | --- | --- | --- | --- | --- |
| 20 | -44.5 | -44.5 | -44.5 | -45.0 | -45.0 | -45.0 |
| 26 | -40.4 | -40.4 | -40.4 | -40.9 | -40.9 | -40.9 |
| 32 | -37.2 | -37.1 | -37.2 | -37.7 | -37.7 | -37.6 |
| 38 | -34.5 | -34.5 | -34.5 | -35.0 | -35.0 | -34.9 |
| 44 | -32.2 | -32.2 | -32.2 | -32.7 | -32.6 | -32.8 |
| 50 | -30.2 | -30.2 | -30.2 | -30.7 | -30.6 | -30.8 |
| 56 | -28.3 | -28.1 | -28.3 | -28.9 | -28.8 | -29.0 |
| 62 | -26.7 | -26.7 | -26.8 | -27.3 | -27.2 | -27.3 |
| 68 | -25.3 | -25.3 | -25.4 | -25.9 | -25.8 | -25.9 |
| 74 | -24.0 | -23.9 | -24.0 | -24.8 | -25.1 | -24.9 |
| 80 | -22.8 | -22.8 | -22.8 | -23.6 | -23.8 | -23.7 |
| 86 | -21.7 | -21.7 | -21.6 | -22.4 | -22.6 | -22.5 |
| 92 | -20.6 | -20.6 | -20.6 | -21.4 | -21.6 | -21.4 |
| 98 | -19.7 | -19.7 | -19.7 | -20.4 | -20.5 | -20.4 |
| 104 | -19.2 | -19.2 | -19.2 | -19.5 | -19.6 | -19.6 |
| 110 | -18.4 | -18.4 | -18.4 | -18.7 | -18.7 | -18.7 |
| 116 | -17.8 | -17.8 | -17.8 | -18.0 | -18.0 | -18.0 |
| 122 | -17.1 | -17.1 | -17.1 | -17.3 | -17.3 | -17.3 |
| 127 | -16.6 | -16.6 | -16.6 | -16.8 | -16.7 | -16.8 |

The dynamic tables of the performance engine use 8 of these velocities; `music/tools/dynamic_tables.json` was not
refreshed here (the lead's, after merging).

## 1.7 Iterations (before -> after)

1. **Transposing the top: sped-up tenor -> formants in place.** The first alto was the scale model alone: fine
   up to A4, but 87 of the finale's 296 alto notes lie above and are transposed 5 to 12 semitones. Where a real
   recording exists to compare with (5 and 7 semitones up) a plain transposition is 6.8 to 8.6 dB rms away from
   it and tilted +3.9 to +5.9 dB per octave too bright. With the envelope EQ: 4.1 dB (two takes of neighbouring
   notes differ by 3.7), tilt +0.3 to +0.7. The top notes' centroids fall by 31 to 37 % (1.4).
2. **A measurement that lied: the mono sum.** The first shock-partial calibration compared spectra of the mono
   sum, as `calibration.json` does. The sustained ff then seemed 8 to 10 dB short of its target above 4.5 kHz
   although every synthesised partial had exactly its calibrated amplitude. Cause: the two microphones are out of
   phase above about 2 kHz, so the mono sum of a real recording reads 3 to 8 dB low there. All spectra here are
   now per-channel power; the residual became -1 to -5 dB. (Other instruments' calibrations that sum to mono
   before a spectrum have the same bias.)
3. **ff: polite -> shock partials.** Without them the sustained ff is 11.2 / 19.8 dB (alto), 11.6 / 20.2 (tenor),
   7.6 / 13.5 (bass) under the real ff short notes in 3-5 / 5-8 kHz, the worst note 30 dB. With the partials:
   4.5 / 4.4, 4.4 / 4.0, 4.2 / 3.1, every note from F#2 up between 1 dB over and 8 dB under. The section id's
   waveshaper, measured the same way, is right on average in 3-5 kHz (median -0.6 dB) but scatters from -8 to +13
   dB there and from -24 to +18 dB in 5-8 kHz. The upper band stays harmonic (HNR 18 to 35 dB).
4. **The tongue, three versions.** No tongue: a sustain at ff reached -3 dB of its level after 68 to 107 ms
   (median), the slowest take after 169 to 341 ms: no fanfare. Added short note at -5 dB (tenor): 41 to 47 ms, but
   2.3 dB above the body (max 4.5), and repeated quarter notes limped by up to 4.6 dB (alto), because the short
   notes' takes start differently hard and each note got another one. Final (level set against the note's own
   sustain, cross-faded, ceiling): 49 / 64 / 77 ms, slowest 111 to 125 ms, 0.3 to 0.5 dB above the body, repeated
   notes within 0.5 dB (worst pitch 1.9). That is as fast as this horn's own ff short notes speak.
5. **Loudness at every semitone.** A trim for every recording at every pitch, takes as recorded: right for 2 s
   notes, but a 1.2 s note was up to 2.8 dB under its 2 s self (p on A2, where a take swells for two seconds) and
   the smallest step between neighbouring velocities at 1.2 s was -0.46 dB (tenor B2, velocity 90 -> 100). Level
   takes: -0.09 dB at one note (the added tongue put the loudest 400 ms into the attack on some takes).
   Cross-faded tongue: -0.04 dB. With the ceiling on the start: **+0.43 dB**, and 1.2 s against 2 s differs by at
   most 0.27 dB. The crescendo's largest drop went 1.7 dB (alto, where one take hands over to the next) -> 0.0.
6. **Held notes went silent.** A 6 s D3 on the bass stopped sounding after 4.7 s: the file is longer than the
   note, so nothing looped, and the file continues with the player's release. Now a note loops from the loop end.
   (9 s notes always worked, which is why the old test never saw it. The section id still has it: Part 2, flaw 10.)
7. **Centre and room.** Notes sat 2.8 dB to the right -> 0.0 to 0.2 dB. Room rumble under soft notes -29 -> -43 dB.

## 1.8 Self-critique

**What the numbers say is right.** Pitch within 1.4 cents on held notes. One level curve for all three ids at
every semitone, rising with every velocity step. ff sustains with the harmonic spectrum of this horn's real ff.
Notes that speak like its real short notes. No clicks in any test. A measured formant shift of +3.0 and -2.5
semitones.

**What could not be judged by ear** (nobody listened), most doubtful first:

1. **The shock partials are synthesis.** Their levels, phases and level law come from real ff notes, but the
   only life they have is the tracked harmonic's drift and one shared 4 Hz wander. A real ff sizzles: every
   partial fluctuates on its own (1.6 to 4 dB rms in the f sustains) and there is turbulence noise between them.
   Held ff chords may sound too clean, like an organ reed, above 3 kHz: the harmonic-to-noise ratio there is 24 to
   28 dB (median) in our ff sustains and 12 to 18 dB in the real ff short notes (a 200 ms window of a short note
   smears too, so the true gap is smaller). This is where a derived sound is most likely to be heard as synthetic,
   and it is on every ff note above the lowest fifth of each range, most in the upper half.
   `SoloTrombone.use_shock = False` is the comparison.
2. **The alto's top fifth.** Bb4 to F5 is one F4 recording played up to twice as fast. The EQ puts the envelope
   right on average (4 dB rms), not the note's own character: the breath noise is an octave too high, the level
   movements twice as fast, the attack half as long (a real F5 speaks faster than an F4, but not twice). Beethoven's
   one F5 and two E5 are the weakest notes of the set.
3. **Is a minor third the right size?** The shift is argued from bell and bore sizes, not measured on an alto or a
   bass trombone: the library has none. The bass in particular is a tenor made larger, not a bass trombone: no
   wider bore's weight in the low register, no valve notes' colour.
4. **The bass's bottom.** Bb1 to C2 is the F2 recording 5 to 7 semitones down: attacks a third slower, the
   formant correction incomplete (tilt -2.2 dB per octave left at -7). Pedal notes are not recorded pedal notes.
   And the F2 short notes are not a real ff: on the notes made from that recording (bass Bb1-D2, tenor E2-F2) a
   staccato ff, and the tongue of a held ff, are 11 to 20 dB duller above 2.5 kHz than the held note. The finale
   does not go there (bass from F2, tenor from C3).
5. **Level takes flatten the player.** Every held note now sits within 0.4 dB of one level for 9 s, with only
   the engine's 0.3 dB wander. That is what the loudness tables and a tutti chord want, and it may be what makes a
   solo line sound held by a machine. A crescendo with no dip at all (0.0 dB) is smoother than any player.
6. **The tongue is a cross-fade of two recordings of one pitch.** Their partials meet at whatever phase the two
   takes have; the ceiling takes the sum back when it is too loud, nothing lifts it when they cancel. Starts can
   differ in colour from note to note more than in level.
7. **Three players from one horn.** In a chord the three ids play different recordings, but in unison or at the
   octave (the finale has many C-C-C) they are the same player three times, a third apart in size. No difference
   of embouchure, no three rooms.
8. **Everything the section id inherits**: legato is a 50 ms join without slide noise; mid-velocity staccatos
   are EQ'd ff short notes (hard articulation, mf colour); the velocity seam near velocity 99.

**Next**: per-partial fluctuation and noise for the shock partials, measured on the f sustains; a time-scale that
does not follow the transposition for the alto's top (pitch-synchronous resynthesis); real alto or bass trombone
recordings if a CC0 source appears, to check the shift.

## 1.9 After merging (for the lead)

* `python music/perform/instruments.py --update` (the snapshot lacks the three ids, so perform's snapshot test
  fails until then), `python music/perform/response.py --update`, and the dynamic tables tool.
* The three ids are calibrated as single instruments at the reference level: a marked dynamic gives the same
  loudness on each. Three of them at ff sum to -11.6 LUFS momentary-max dry, peak -0.9 dBFS (the trio audition:
  three tracks summed without any gain).
* `visual.json` of the piece and the mixer's seating are not touched here (three tracks of family brass).
* An unslurred f or ff note should be `sustain` (it has a tongue) and an accent wedge `marcato`. Notes under
  0.25 s as `staccato`, as the interpreter does now, is right for these ids.
* Calibration: `python music/instruments/trombones/trombones_solo_calib.py` (about 9 minutes) after any change to
  `trombones_solo.py`; `levels` alone (6 minutes) after a change that only moves levels.

# Part 2: the section id `trombones` (a3: two tenors + bass trombone)

Unchanged since v3 (the text below is as it was, except flaw 10 and the file list). Its samples were frozen by
The Tithe's golden hashes.

Id `trombones` (family brass). Sample-based (VSCO 2 CE recordings, CC0) plus our own DSP. It plays dark pp
chorales, menacing low accents and a snarling ff with real 1-3 kHz energy. Every number below is measured
by `test_trombones.py` or the calibration script. Current audition: `audition/trombones_v3.*`.

## Ranges and articulations

| Articulation | Range (sounding MIDI) | What it is |
| --- | --- | --- |
| `sustain` | 34-74 (Bb1-D5) | held note; the dynamic (velocity x `expr`) morphs timbre and level |
| `legato` | 34-74 | slurred from a note of the same player that ends within 40 ms of this start (soft-tongue join, no glissando). A legato note with nothing to slur from plays as `sustain` |
| `marcato` | 34-74 | accent: the same horn's tongued short note for the first 60 ms, fading over 160 ms into a bright sustain that relaxes 1.5 dB into its body |
| `staccato` | 34-70 (Bb1-Bb4) | short tongued note, one-shot (sounds 0.16-0.6 s whatever the written length) |

* **Range vs the contract guidance (E2-F5):** the bottom is extended to the bass trombone's pedal Bb1
  (recorded VSCO tenor pedal notes A#0/C#1 exist). The top stops at D5 (sustain) and Bb4 (staccato). The
  highest recordings are G4 (sustain, only 2 layers) and F4 (shorts), so D5 is already +7 semitones of
  transposition, and the brief names ~D5 as the practical orchestral limit. Notes outside the range raise
  `PlayabilityError`.
* **Polyphony 3 = three players.** Each note is one player. `params.players` 2 or 3 (or `a2` / `a3: true`)
  plays an a2/a3 unison and uses that many players: an a3 note plus any other note is rejected.
* **Tail** 1.0 s. Measured t60 after note-off is 0.39 s; the hall comes from the mixer.

### params

| key | values | effect |
| --- | --- | --- |
| `players` | 1 (default), 2, 3 | unison doubling: other recordings/roots, -0.8 dB each extra player, own intonation and timing; measured +5.5 dB for a3 vs solo, mean pitch +0.75 cents (YIN) |
| `a2`, `a3` | bool | aliases for `players` 2 / 3 |
| `player` | 0, 1, 2 | force 1st tenor / 2nd tenor / bass trombone. Default allocation: chord rank (top = 1st tenor, bottom = bass trombone), single notes below Bb2 go to the bass, a legato note stays with the player it slurs from (nearest pitch, same `track`) |
| `legato` | bool | same as articulation `legato` |
| `detune` | cents | extra detune |

Section model: per-player intonation +1.2 / -1.8 / +0.8 cents (plus ±0.8 per note), entry offsets
0 / 9 / 4 ms (+0-4 ms jitter; slurred notes have no offset), level 0 / -0.4 / +0.3 dB, balance -0.10 /
+0.04 / +0.14 inside the section image (1-2-bass from left to right). The bass trombone colour is a +2 dB
low shelf at 180 Hz. No key map (pitched instrument).

## Sources (all CC0 1.0, VS Chamber Orchestra Community Edition 1.1, Versilian Studios)

Resolved with `core.paths.library("vsco2ce")`:

| Folder | Files used | Role |
| --- | --- | --- |
| `Brass/OldTrombone/Sustain` | 127 of 127 | main sustain/legato/marcato body: 1950s Olds Super tenor, 5 dynamic layers, 24-bit, pitch-flattened ("phase-locked"), roots F2-G4 every 1-2 semitones |
| `Brass/OldTrombone/Short` | 151 of 191 | staccato and the marcato tongue: 3 layers x 4-7 round robins. 40 excluded because their pitch moves > 20 cents inside the note or they are shorter than 0.45 s |
| `Brass/Tenor Trombone/sus` | A#0, C#1 roots (Bb1-C#2) | pedal register below D2 (2 layers) |
| `Brass/Tenor Trombone/stac` | A#0 root only | pedal staccato. The tenor's other stac notes drift 20-90 cents within the note and are not used |

`TromboneSus/Vib/Stac.sfz` were read to confirm the key mapping: file names are one octave low, e.g.
`tenortbn_sus_F3` sits on key 65 = F4. At run time every root is measured, not taken from the SFZ. Vibrato,
Buzz and Fall folders are not used: orchestral trombones play without vibrato. All DSP is procedural, our
own code (`instrument.py`, `trombones_dsp.py`).

## How it works

1. **Calibration** (`trombones_calib.py`, writes `calibration.json`). For every file it measures:
   * the root (sustains: steady part; shorts: the energy-weighted pitch over 30-600 ms, the window a
     listener integrates; the contract test measures the same window). Sustains were already in tune
     (median 0.2 cents, max 1.7); shorts are not (tenor stac median 12.6, max 56), so their tuning is
     corrected;
   * onset and attack;
   * loudness, used to trim every recording to -20 LUFS so velocity alone sets the level;
   * a phase-coherent loop: the seam end is chosen by cross-correlation (median corr 0.96), plus the
     recording's level trend across the loop (median -0.24 dB/s), which is removed in the repeats;
   * inter-layer phase alignment (median corr 0.94);
   * every recording's harmonic envelope (harmonic k = 1..12 kHz, in dB relative to its total level).

   Two fitted stages follow (see 3 and 5).
2. **Dynamic -> recordings.** Layers sit at fixed dynamic positions (OldTrombone 0.20 / 0.36 / 0.52 /
   0.70 / 0.90). A steady note plays one recording: two recordings mixed on a held note phase as their
   waveforms drift, and two mixed short notes smear the pitch (measured up to 19 cents). That recording is
   EQ'd toward its neighbouring layer by the fraction of the way the dynamic lies between them. The EQ is
   a minimum-phase FIR built from the two harmonic envelopes; it never lifts a harmonic that is noise in
   either recording, and allows up to 12 dB of lift and 24 dB of cut (36 for shorts). The upper,
   brighter layer takes over at 40% of the way (15% for shorts), because cutting a bright recording is
   safe and lifting a dark one is not. Moving dynamics (`expr`, marcato) crossfade phase-aligned layers
   instead.
3. **ff brightness** (above d = 0.74, smoothstep to d = 1):
   * a bounded nonlinear-steepening time warp y(t) = x(t + beta*x(t)): the explicit Burgers/Fubini form
     of shock formation in the bore. It runs 4x oversampled, is capped at shock formation, adds nothing
     above 9.5 kHz and is DC-blocked;
   * a gain on the harmonics only (STFT mask at the note's f0) in 2.5-9 kHz.

   Both are fitted per register so that a vel-127 sustain matches the same horn's real ff short-note
   spectrum in 3-8 kHz, minus 3 dB because a short note's body still carries attack brightness. The
   whole timbre chain is loudness-neutral (K-weighted, block-wise), so the level curve
   36·log10(d/d96) dB (30 dB/decade above vel 96) alone decides loudness: ff gets much brighter than
   louder, as real brass does.
4. **Below the layers / transposition:** a first-order high shelf keeps tracking the dynamic beyond the
   outer layers, darkens further below d = 0.5 (pp chorale), and trims upward transpositions beyond +2
   semitones by -0.8 dB/semitone (bell cutoff).
5. **Levels:** an articulation trim plus a smoothed per-pitch trim (fitted at vel 96) make the range
   uniform.
6. **Phase rotator:** five 2nd-order allpasses at 100-1600 Hz on the output: flat magnitude, a few ms of
   LF group delay. Low ff trombone notes are pulse trains with 13-17 dB crest factor; the rotator removes
   5-7 dB of that, which is the headroom the contract asks for at max polyphony, without a limiter.
7. **Legato:** the previous note keeps sounding 12 ms past its end, then releases in 50 ms. The new note
   enters 60 ms past its recorded attack (all layers skip the same amount, so they stay phase-aligned),
   with a 35 ms fade-in. Old pitch 120 ms later: 37-48 dB below the new one, i.e. no smear.
8. **Long notes:** de-trended loops plus a ±0.3 dB, 0.7 Hz "breath" level wander.

## Measurements (final state, v3)

| Quantity | Value | Target |
| --- | --- | --- |
| Tests | **100 checks passed, 0 failed** (+6 info rows), 23-36 s, 1 process | exit 0 |
| Pitch, worst of all articulations x probes | 2.1 cents (spectral) | ±5 |
| Staccato pitch, every semitone 34-70 x 4 seeds x vel 60/96/120 | worst 2.6 cents | ±5 |
| Reference level, sustain, median over the range, vel 96 | -19.98 LUFS (M max) | -20 ±2 |
| Loudness spread across the range (every 3 st) | sustain/legato 0.9 dB, staccato 0.8, marcato 1.7 | ≤ 6 |
| Dynamic range vel 30 -> 120 | 21.3 dB | ≥ 10 (brass 15-25) |
| Centroid vs velocity 30 / 60 / 96 / 115 / 127, A2 | 504 / 549 / 698 / 1011 / 1104 Hz | rising |
| same, G3 | 439 / 468 / 746 / 1386 / 1548 Hz | |
| same, D4 | 695 / 777 / 918 / 1186 / 1282 Hz | |
| vel 96 -> 127: centroid x / level + | A2 x1.58 / +3.6 dB, G3 x2.07 / +3.9 dB, D4 x1.40 / +3.6 dB | brightness faster than level |
| 1-3 kHz share of total, vel 30 -> 120 (G3) | -23.4 -> -3.7 dB | strong 1-3 kHz at ff |
| Peak: single note vel 127 / 3-note chord vel 127 (true peak) | -8.6 dBFS / -1.84 dBFS (-1.83 dBTP) | ≤ -3 / < -1, < -0.5 |
| Peak: 3-note marcato chord vel 127 | -1.21 dBFS | < -1 |
| DC | 4e-6 | < 1e-3 |
| Note-off click score (core) | sustain -0.3, marcato -1.1, staccato 0 dB | < 12 |
| Legato junction click score / level dip | 6.3, -1.0 dB / 0.6-1.0 dB | < 12 / no gap |
| core `find_clicks`: legato phrase, 9 s sustain (loops), 9 s pp, crescendo, 2-min dense render | 0, 0, 0, 0, 0 | 0 |
| 9 s held note, loudness max-min after the attack | 2.1 dB | ≤ 3 |
| Crescendo pp -> ff (one note) | +21.3 dB, centroid x3.1, largest drop 0.9 dB | monotone |
| Velocity seams: worst 2-step centroid jump, vel 20-126 | sustain 164-219 cents, staccato 93-288 cents | (was 644 / 1114) |
| HNR of the ff brightening, vel 120, 3-5 / 5-8 kHz | G3 19.5/15.9, D4 18.3/13.9, Eb4 11.0/7.8, F4 19.9/8.7, Bb4 20.9/20.9 dB | |
| Aliasing (19-24 kHz share, vel 127) | D4 -92 dB, D5 -74 dB | < -60 |
| Attack (onset -> -3 dB of first-600 ms max), median | sustains 0.13 s, shorts 0.10 s (tenor stac 0.045 s) | recorded |
| Vibrato | none (orchestral style) | |
| Ensemble detune / timing | ±1-2 cents per player, 0-13 ms entries | |
| Render speed: 2 min of dense 3-part writing (390 notes) | 10.9 s | well under 1 min |

Fitted ff brightening per recorded root (`calibration.json` `steep`):
* steepening kappa ≈ 0 for F2-C3 (those recordings are already as bright as the ff target), 0.6-1.1 for
  D3-G3, 1.5-2 from A3 up;
* harmonic band gain 0 below G3, 4.5 dB at G3, 12-18 dB from A3 up;
* residual vs target: 0 dB from A2 to C4, then -6 dB (D4), -13 (Eb4), -11 (F4). F2/G2 stay 10/4 dB
  brighter than the target (the warp cannot darken).

**Core measurement update.** The lead's core update arrived during this work (90th-percentile context in
`click_score`, period-aware `find_clicks`, 50 ms `release_report`, YIN in `measure_f0`):
* I re-ran everything with it.
* The old median-based detectors flagged a raw VSCO recording (OldTrombone D2 v4) 472 times, because of
  the once-per-period lip-buzz burst. For that I had written a pitch-synchronous scan (`periodic_clicks`
  in the test: each 2 ms HF frame against the same phase one and two periods away). I kept it as an
  extra, stricter seam test, and now also require core `find_clicks` == 0.
* The a3-unison pitch uses `method="yin"` (+0.75 cents; spectral peak -2.96). The battery keeps the
  spectral pitch method: no vibrato.
* No contract target needed an exception; the battery runs with default limits.

## Iterations (before -> after)

### Development (before v1, measured on single notes)

* **Steepener:** an explicit-Euler quadratic Burgers step ran away (vel 127 peak +12.9 dBFS at G3). Fix:
  the bounded time-warp form. Peak -> -8 dBFS.
* **Headroom:** low ff notes have a crest factor of 16-17 dB, and a vel-127 chord peaked at +5.7 dBFS.
  Phase rotator (crest -6 to -7 dB) plus loudness-neutral timbre plus a flatter level top -> -1.8 dBFS.
* **Loop seams:** each repeat replayed the recording's diminuendo as a sawtooth (3.06 dB range on a 9 s
  note). De-trended repeats -> 2.1 dB.
* **Staccato pitch:** 11 cents (D#2) and 16 cents (D2 from the tenor stac set). Energy-weighted roots,
  drift exclusion, pedal stac from A#0 only -> 2.6 cents worst.
* **DC:** 3.2e-3 (the warp moves the waveform's mean). 40 Hz high-pass on the warp difference -> 4e-6.
* **Marcato:** an envelope accent on the sustain recordings gave only +0.85 dB, because they ramp up over
  50-400 ms. The tongue from the same horn's short note -> +4.6 dB accent.

### v1 -> v2: high-register ff "haze"

v1's spectrogram showed noise between the harmonics at 2-10 kHz on ff D4-F4, because the band gain
raised breath noise too. Fix: the gain acts only on harmonics (STFT mask at the known f0); the band-gain
cap rose 15 -> 18 dB.

HNR in 3-5 / 5-8 kHz at vel 120:

| Note | v1 | v2 |
| --- | --- | --- |
| D4 | 9.8 / 5.2 | 18.3 / 13.9 |
| Eb4 | 7.4 / -2.0 | 11.0 / 7.8 |
| F4 | 13.0 / -1.8 | 19.9 / 8.7 |
| Bb4 | 14.6 / 12.3 | 20.9 / 20.9 |
| G3 | 17.2 / 13.5 | 19.5 / 15.9 |

### v2 -> v3: velocity seams

Static notes snapped to the nearest recording, so a 2-step velocity change could swap mf for ff timbre.
Worst 2-step centroid jump:

| Articulation | A2 | G3 | D4 |
| --- | --- | --- | --- |
| sustain, v2 | +506 | +644 | +142 |
| sustain, v3 | +219 | +196 | -164 |
| staccato, v2 | +491 | +1114 | +741 |
| staccato, v3 | +93 | +288 | +98 |

Steps tried, measured, and kept or rejected:
* 1/3-octave EQ toward the neighbour layer: staccato G3 still 667 cents. Low bands alternate between
  "contains a harmonic" and "contains none", so smoothing erased the real corrections.
* Equal-power mixing of two shorts: seam 195 cents, but pitch smeared up to 19 cents. Rejected.
* Harmonic-number envelopes, early switch for shorts: kept (table above).

The v3 audition's staccato run is now even in level and brightness; v2 had isolated ff stripes. Also in
v3: unison (a3) legato lines now slur player by player instead of re-tonguing every note.

## Self-critique (honest)

**What should sound convincing:**
* Real recordings of one good tenor trombone, 5 dynamic layers, in tune to a few cents, with natural
  attacks and no loop artefacts.
* The pp end is genuinely dark: harmonics end around 3 kHz, centroid about 440 Hz on G3.
* ff gets twice as bright for +4 dB, with phase-coherent shock-like harmonics, as brass does.
* Legato is clean (no smear, no gap), marcato has a real tongued bite, and staccatos are real short
  notes with round robins.
* Chords sound like three people: separate recordings, small intonation and timing spread, bass colour.

**Known flaws, worst first:**
1. **The high register at ff is still too polite.** From D4 up, the sustained recordings are only "f"
   (their v5 sits 20 dB below the same horn's ff shorts at 3-8 kHz). Even after steepening plus 18 dB of
   harmonic gain, vel 127 stays 6-13 dB short of the ff target. A heroic high tenor line will not blaze
   like a real ff tenor trombone. Fixing it needs real ff sustain recordings or a proper shock solver.
2. **There is no real section and no real bass trombone.** Three "players" are built from one Olds horn
   (plus the VSCO tenor in the pedal register): different recordings/roots, ±2 cents, 0-13 ms entries and
   a low-shelf bass colour. The ensemble width and the true bass-trombone sound (bigger bore, darker and
   heavier in the low register) are approximations. A real a3 unison has more beating and room blend
   than ours.
3. **Legato is synthetic.** It is a 50 ms crossfade into the recording's sustained part. There are no
   recorded legato transitions, no slide or lip-slur noise, and only a 0.6-1 dB dip, where real soft
   tonguing gives a few dB. Fast legato runs will sound smooth but slightly "keyboard".
4. **Above G4 everything is transposed** (up to +7 st to D5, from F4/G4 recordings with only 2-5
   layers), with a shelf trim for the bell cutoff. Expect a slightly small, nasal top; keep it for
   climaxes only.
5. **Residual velocity seams:** about 300 cents of centroid at staccato G3 vel 72->74 and about 200 cents
   in sustains around vel 99. Mid-velocity staccatos (vel 74-88) are heavily EQ'd ff tongued notes, so
   their articulation stays hard while the colour is mf.
6. **The phase rotator** changes the waveform (not the spectrum) of low ff notes; it may soften the
   "blat" of the lowest notes a little (the Schroeder-phase effect at f0 < 150 Hz).
7. **Long notes** repeat a 2-8 s loop with only a ±0.3 dB breath wander: no slow timbre evolution and no
   vibrato option.
8. **The pedal register (Bb1-C#2)** comes from a different horn with 2 layers and unstable pedal stacs;
   its colour does not match the rest.
9. **Marcato ff chord headroom** is only -1.2 dBFS (the contract asks < -1).
10. **A held note can fall into the recorded release** (found while building the one-player ids; not fixed,
    because any fix changes this id's samples). `play()` loops only when the FILE is too short, and a file
    continues after the sustained part with the player's release and silence. Of 1480 held notes (every
    semitone, 4 velocities, 3 to 7 s, 2 seeds) 33 lose more than 6 dB before their end; the worst is silent from
    2.85 s on (E3, velocity 100, 4 s long). A 9 s note works, which is why the test never saw it. The repair is the
    one-player ids' `play()` (loop from the loop end on); it changes exactly such notes.

**What to improve next:**
* a crossfaded "soft tongue" transient for legato, measured against real legato recordings;
* a shock-capable Burgers solver for the high-register ff;
* per-player body EQ fitted from real bass trombone spectra, if a CC0 source appears;
* layer-pair attack matching for staccato.

# Files

* `instrument.py`: the section engine and `INSTRUMENTS` (all four ids).
* `trombones_dsp.py`: loop, tilt, steepener, harmonic mask/brass band, envelope EQ, loudness match, phase
  rotator.
* `trombones_calib.py`: `python music/instruments/trombones/trombones_calib.py [samples|env|steep|levels]`
  writes `calibration.json` (the section id; the one-player ids read its per-sample rows and never write it).
  The default runs all stages, about 70 s.
* `trombones_solo.py`: the one-player engine (formant EQ, shock partials, tongue, level takes).
* `trombones_solo_calib.py [model] [shock] [levels] [marcato] [validate]` writes `solo_calibration.json`
  (about 9 minutes, 2 processes).
* `trombones_solo_measure.py` writes `solo_measurements.json` (the numbers of Part 1, about 7 minutes).
* `test_trombones.py [id ...]`, which writes `test_results.json` when it runs all four ids.
* `make_audition.py [solo|trombones|all|<id>|trombone_trio]`. Default: the three one-player ids and the trio
  (`audition/trombone_{alto,tenor,bass,trio}_v1.{png,json}`). `trombones`: the section id's audition (scale,
  staccato, chord, crescendo, leitmotif legato, pp chorale, low marcato, heroic a3, ff chord swell;
  `audition/trombones_v1..v3.{png,json}`). WAVs and PNGs are regenerable and not committed.
