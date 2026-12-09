# reeds: accordion, harmonica, bagpipe

Three instruments whose reeds sound for as long as the air moves. One folder, one playing engine
(`reeds_engine.py`), three ids:

| id | range | articulations | polyphony | tail | recordings |
|---|---|---|---|---|---|
| `accordion` | E1..C#8 (28..109) | sustain, legato, marcato, staccato | 12 | 0.8 s | TinySOL (Ircam, CC BY 4.0) |
| `harmonica` | C3..D7 (48..98); the diatonic model C4..D7 | sustain, legato, marcato, staccato | 1 | 0.6 s | VCSL (CC0) |
| `bagpipe` | chanter F4..A5 (65..81), drones 36..59 | sustain, legato, drone | 3 (1 chanter note + 2 drones) | 0.7 s | FreePats Bagpipe (CC0) |

**Family: `woodwinds`** for all three. The engine allows any family name, and a family of their own would have
worked; `woodwinds` was kept because the performance engine already has settings for it (timing 5 ms) and
nothing else reads the field. Its `a2 = double` rule never fires: no accordion, harmonica or bagpipe staff is
marked a 2. If the lead prefers `keys` for the accordion, it is one line in `reeds_accordion.py`.

Nobody has heard any of this. Every statement below is a measurement, and section 7 lists what measurement
could not decide.

```
python music/vo.py test reeds                           # 337 rows, 0 failures, about 2 minutes
python music/instruments/reeds/make_audition.py         # audition/<id>_v1.wav (+ _dry.wav, .png, .json)
python music/instruments/reeds/reeds_calibrate.py       # rewrites calibration.json: about 15 minutes, 6 when
                                                        # _work/measure_*.json is still there
```

## 1. What the sources hold

Measured on every file with a scratch inventory script (not committed) and `reeds_takes.measure_take` (pitch by
`core.analysis.measure_f0` and YIN, loudness = momentary maximum, level and pitch curves in 5 to 20 ms steps).

### Accordion: two sources, measured both

| | TinySOL `Keyboards/Accordion/ordinario` | FreePats Button Accordion HN (a Hohner) |
|---|---|---|
| Files | 689, mono, 16 bit, 44.1 kHz | 17 notes + 17 key releases, stereo, 44.1 kHz |
| Notes | every semitone E1..C#8: 82 keys | 17: B2 D3 F#3 G3 A3 B3 C4 D4 E4 F#4 G4 A4 B4 C5 D5 E5 G5. The file names are an octave high ("A4" sounds A3) |
| Dynamics | pp, mf, ff (and 8 files "p"). Medians -46 / -36 / -26 LUFS: 10 dB a step. Single notes scatter by +-8 dB, and above A6 the "ff" files are quieter than the "mf" ones | one |
| Takes per note | 1 to 6 at mf (N, alt1..alt5), 1 to 3 at pp and ff. They are different reeds of the same pitch, and the folder mixes reed sets from note to note | one |
| Length | 6.9 s median: 3 to 5 s held, then the player's own ending | 1.35 to 2.47 s, cut while sounding |
| Tuning | +6 cents median (A4 = 441.5 Hz); 5th to 95th percentile -4..+9. 39 files carry a pitch flag in their name (T10d..T30u). Low reeds are up to 10 cents flatter at ff than at pp (E2: -7 / +2 / +7) | two reeds on every note: the lower at +6.7 cents (median), the other 21.6 cents above it |
| Steadiness | level swing 1.2 dB, no beating: one reed, dry | beats at 1.5 to 8.9 Hz (the two reeds), 3 to 16 dB deep |
| Speaking | 0.03 to 0.07 s from C3 up, 0.1 to 0.2 s in octave 2, 0.3 to 0.45 s in octave 1; pp takes about 0.1 s slower. The reeds up to B2 speak 11 to 59 cents flat and rise for up to a second | 0.04 to 0.7 s to the full level |
| Key release | none: the player lets the bellows go (30 dB in 0.1 to 0.5 s) | recorded: 30 dB in 0.11 to 0.38 s, median 0.15 s |
| Noise | 16 bit: a take at -50 dBFS RMS has about 30 dB over its floor (-73..-88 dBFS before the onsets) | files normalised to 0 dBFS, at most 2 samples at full scale |
| Effects | none (ordinario only) | none |

Decision: **the accordion is played from TinySOL** (four octaves more, every semitone, long steady takes, one reed
per note so it can be dry), and **the FreePats Hohner is measured, not played**: its 17 reed pairs give the musette
tuning (cents between the reeds against pitch, the level of the second reed), and its 17 recorded key releases
give the ring-down time. The Hohner alone could not be the instrument: 2.7 octaves, one dynamic, takes under 2.5 s,
and its two reeds cannot be separated, so it has no dry sound.

TinySOL's weakness is that it is a research dataset, not an instrument: the "first take" of every key (the `N`
files) steps by 6.8 dB (median; 90th percentile 10.7 dB) in its partial levels from one key to the next, because
neighbouring notes were played on different reed sets. Section 6, iteration 2, is about that.

### Harmonica: VCSL `Aerophones/Free Aerophones`

All 230 files are mono, 44.1 kHz, and **sound one octave above their name** (like VCSL's mallets and harpsichords).

| | Super 64 (chromatic) | Special 20 in C | Special 20 in F |
|---|---|---|---|
| Files | 78 = 39 held + 39 releases | 58 = 29 + 29 | 94 = 57 + 37 |
| Held sets | Normal, Accented, Vib: 13 notes each | Normal 9, Soft 10, Vib 10 | Normal 8, Accented 10, HandVib 10, Vib 9, Stac 10 x 2 |
| Notes (sounding) | C3 E3 G3 C4 E4 G4 C5 E5 G5 C6 E6 G6 C7 | C4 E4 G4 C5 E5 G5 C6 E6 G6 C7 (Normal has no G4) | F4 A4 C5 F5 A5 C6 F6 A6 C7 F7 (Normal has no A6, no F7) |
| Length | 3.7 to 7.1 s | 3.9 to 7.1 s | 4.5 to 8.0 s (Stac 0.5 to 0.7 s) |
| Tuning | within 4 cents of 440 (Normal G3 -7) | within 3 cents (Soft C7 +6) | within 3 cents; the Stac takes are up to 54 cents flat |
| Level (momentary max) | -6 to -22 LUFS | -4 to -26 LUFS | -4 to -26 LUFS |

* **Only blow notes** were recorded (C E G on the C instruments, F A C on the F one): no draw notes, **no bends**,
  no chords, no slide notes on the chromatic. The chromatic notes between them do not exist as recordings.
* The Normal takes are played without vibrato (pitch standard deviation 0.2 to 2 cents), many with a slow swell
  (the level reaches its plateau after up to 0.8 s) and a few cents of pitch movement in the first half second
  (C3 -7, G3 +13).
* Two takes carry something that is not the tone: the Super 64's G6 a whistle at 8.1 kHz and 16.2 kHz, 12 dB
  under its strongest partial; the Special 20's low C a buzz (sidebands 70 Hz either side of the partials, 28 to
  37 dB down).
* The 32 Vib takes hold the player's vibrato: rate 4.4 to 5.5 Hz (median 5.0), level 4 to 11 dB peak to peak
  (median 6.5), pitch 3 to 7 cents peak to peak from C5 up and 10 to 22 cents below E4, pitch about 150 degrees
  behind the level (the reed goes flat as it gets louder).
* Soft against Normal (Special 20 in C, same notes): 3 to 7 dB softer (C4: no difference), and the band above
  3 f0 falls 0.45 dB further per dB (median).
* Key releases are recorded (0.25 to 0.65 s files); the held takes end with the player's own release (30 dB in
  0.08 to 0.25 s), which is what the ring-down table is fitted to.

### Bagpipe: FreePats Bagpipe (in G, built by Olle Geris after Rémy Dubois; not a Highland pipe)

26 files, mono, 44.1 kHz (the 14 files in `samples/small` are copies): 24 chanter takes and 2 drones.

* **Chanter: 13 notes, F4 G4 A4 A#4 B4 C5 C#5 D5 D#5 E5 F5 F#5 G5**, two takes each except F4 and G5. There is no
  F#4 and no G#4. The library's README says "F4 to G6"; the recordings stop at **G5** (its own SFZ maps keys up
  to A5 by transposing G5).
* Takes are 3.4 to 7.4 s, cut at both ends: the start is the chanter's real start (most takes begin 3 to 14 cents
  sharp and settle within half a second), but **no ending was recorded**.
* One dynamic, as the instrument has. Inside a take the level moves 2 to 9 dB peak to peak at about 1 Hz and the
  pitch wanders by +-3 to 5 cents (the arm on the bag).
* **Drones: G2 (2.4 s) and G3 (8.6 s)**, steady (level swing 0.7 and 2.5 dB).
* Its tuning and scale are in section 3.

## 2. How a note is made

`reeds_engine.py` (its docstring is the reference). In short:

1. **A source** is one recording, prepared once per process: its slow pitch curve removed where calibration
   measured one (all bagpipe takes, harmonica takes up to C6, accordion reeds up to B2: 85 % of the YIN track
   smoothed over 0.12 s), its slow level drift divided out after the attack, an optional per-partial EQ
   (accordion), a high-pass under the fundamental, the level normalised. The recording's own ending is cut away.
2. **Holding**: a note longer than the take repeats a long loop of the steady part. Loops are searched in
   calibration (best correlation of the two seam windows, 12 to 40 start points):

   | | loop length | seam correlation |
   |---|---|---|
   | accordion (82 playing takes) | 1.0 to 5.6 s, median 1.6 s | 0.93 to 1.00, median 0.99 |
   | harmonica (27 takes) | 1.3 to 3.3 s, median 1.9 s | 0.70 to 1.00, median 0.99 |
   | bagpipe (26 takes) | 1.4 to 7.6 s, median 3.9 s | 0.72 to 1.00, median 0.97 |
3. **Tuning**: every take is read at its measured pitch; calibration plays each take's own key for 2 s, measures
   the pitch exactly as the test does and corrects the root, three times (rest error 0.00 cents).
4. **Air**: `d(t) = velocity / 127 x expr(t)` is the bellows or breath pressure. Level is a power law,
   `20 x LEVEL_EXP x log10(d / d96)` dB, so an expression curve from 0 fades in from silence; the partials above
   `TILT_FC x f0` move a further `TILT_K` dB per dB (pressure changes the colour). `LEVEL_EXP` / `TILT_K`:
   accordion 1.5 / 0.2, harmonica 1.1 / 0.45, bagpipe 1.0 / 0 (a plain gain).
5. **Speaking**: a note starts with the take's own first milliseconds; a soft note gets a longer fade on top.
6. **Release**: when the air stops the note decays exponentially with the measured ring-down time of its pitch,
   the high band in 0.55 of that time, the rate fading in over 10 ms (no click).
7. **Lines** (harmonica legato, the chanter always): the old note fades over 30 ms (12 ms on the chanter) while the
   new one enters from inside its steady part.
8. A look-ahead limiter at -1.5 dBFS on the sum; it is idle unless a loud chord comes close to full scale.

All three sources are mono, so the output is the same in both channels. There is no disk cache of our own
(`core.samples` keeps the 48 kHz copies; prepared sources live in memory, keyed by every number that shapes them).

## 3. The instruments

### `accordion`

A concert accordion, dry by default (one reed per key), with **real polyphony**: 12 notes, every note its own
reed, bellows and release. Chords and melody go on one track.

* `sustain`, `legato`: the same sound. Every key has its own reed, so a slur is fingers only; hold the notes
  into each other for legato.
* `marcato`: a bellows accent (5 dB, dying away in 0.14 s; brighter with it).
* `staccato`: the key is down for half the written length, at most 0.11 s.
* `params.musette`: `False` (default) | `True` or `"musette"` | `"tremolo"` | `"swing"` | a number of cents.
  A second reed of the same pitch (another recording of that key, never a copy) is added, tuned sharp. `True`
  follows the tuning measured on the Hohner: 20.6 cents at A4 and 0.15 cents more for every semitone down
  (22.4 at A3, 18.7 at A5), which beats 2.9 / 5.3 / 9.6 times a second at A3 / A4 / A5, the second reed 1 dB
  under the first. `"tremolo"` is 0.7 and `"swing"` 0.35 of it; a number is the detuning at A4 in cents. **The
  lower reed is the one in tune**, as on the Hohner; the pair as a whole is
  therefore half its width sharp of the orchestra, which is how a wet accordion sits in a band. Musette on or off
  is the same loudness (+-0.3 dB).
* `params.detune`: cents.
* The expression curve is the bellows: a swell from `expr` 0.1 to 1 rises 22.1 dB and gets brighter; `expr` 0 is
  silence.
* Speaking time is the reed's own: to 3 dB under the held level E1 takes 0.27 s, C2 0.16 s, C3 to C7 0.06 to
  0.07 s. A soft note speaks later (0.20 s more fade per 20 dB under the reference: velocity 30 reaches that
  point 22 ms after velocity 96).
* Ring-down after the key: 30 dB in 0.19 s at E1, 0.15 s at E4, 0.11 s at E6, 0.08 s at C#8.

### `harmonica`

One line (polyphony 1). Two models, chosen per note or per instance with `params.model`:

* `"chromatic"` (default): the Super 64, C3..D7. Recorded: C, E and G of every octave (13 takes).
* `"diatonic"`: the Special 20 in C and in F together, C4..D7. Recorded: C4 E4 F4 A4 C5 E5 F5 G5 A5 C6 E6 F6 G6 C7
  (14 takes; where both instruments hold a note the C instrument plays it).

**Every other note is made from the nearest recording** (ties: the lower one), read faster or slower: on the
chromatic model that is 38 of 51 keys (C# from C, D from C, D# from E, F from E, F# from G, G# from G, A from G,
A# from C, B from C; at most 2 semitones); on the diatonic 25 of 39 keys (at most 2 semitones: D, G4, A6 and A#6).
Their pitch error is that of the recording they come from (worst 0.48 cents over all keys of both models).
A made note is also **graded in colour**: its band above 3 f0 is shelved (at most 5.5 dB) until it lies on
the line between its two recorded neighbours, so the colour moves in small steps (largest 1.4 dB from key
to key) instead of jumping where the source changes (4.4 dB before).

* `sustain`: tongued. `legato`: the breath carries on, no second attack, a 30 ms crossfade into the new note.
* `marcato`: a breath accent (4 dB, 0.12 s). `staccato`: half the written length, at most 0.13 s.
* `params.vibrato` 0..1 (default 0.6): the player's throat vibrato, synthesised to the numbers of the library's
  own vibrato takes: 5.0 Hz with a little wander, level 6.5 dB peak to peak at 1.0 (the colour moves with it),
  pitch 16 cents peak to peak at C4 falling to 6 at C5 and 4 above, 150 degrees behind the level. It blooms
  0.25 s after a tongued note over 0.35 s, carries through a slur without starting again, and notes under about
  0.4 s have none. `params.vibrato_rate` in Hz.
* `params.bend`: `[[t_seconds, semitones], ...]`, a pitch curve over the note (-3..+1; a blues bend is a dip of
  -0.5 to -2). **The recordings hold no bends.** The take is read slower and its high band lowered by 2.5 dB per
  semitone; this is a pitch glide, not the sound of a bent reed.
* `params.detune`: cents.

### `bagpipe`

* `sustain`, `legato`: the chanter, F4..A5. **A bagpipe has no tongue**: notes that follow each other (within
  40 ms) are finger changes on the sounding reed whatever the articulation says, a 12 ms crossfade into the next
  take; a gap in the score stops the chanter and the next note starts with the recorded start. Repeated notes
  need a short note of another pitch between them (a cut), as on the instrument. **The two takes of a note
  alternate** (a counter per pitch). F#4 and G#4 are made from G4, G#5 and A5 from G5.
* `drone`: the drones as their own keys. 43 (G2) and 55 (G3) are the two pipes as recorded; 36..47 is the low
  pipe and 48..59 the high pipe transposed, as the library's own SFZ does, so a piece can hold drones on D or A
  under a tune in that key. At most two at once. A drone comes in over 0.12 s. Write them as long notes that
  start before the tune.
* **Balance**: at the same velocity the drones sit under the chanter where the library's author put them (the
  SFZ plays the drone files 11 and 3 dB down): the low pipe 14.9 dB and the high pipe 5.9 dB under the
  chanter in loudness. `params.level` (dB) on a drone note moves that.
* `params.scale`: `"equal"` (default) | `"own"`.
* `params.detune`: cents.
* **Velocity and expr set the level and nothing else** (12 dB from velocity 30 to 120): the instrument has one
  loudness and one colour, and keeps them. The centroid is the same at every velocity (ratio 1.000).

**Its own tuning and scale.** As recorded, the chanter is 24 to 66 cents under equal temperament at A4 = 440; its
G4 is 37 and 44 cents low (a G of 383 Hz against 392). The drones, in the same library, are 3.5 and 0.9 cents
sharp of 440, so the published chanter and drone files do not agree by about 40 cents (the library's SFZ
corrects each chanter file by +24 to +65 cents).

| note | F4 | G4 | A4 | A#4 | B4 | C5 | C#5 | D5 | D#5 | E5 | F5 | F#5 | G5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| the takes as recorded, cents against A4 = 440 | -39 | -37 / -44 | -30 / -37 | -45 / -45 | -44 / -43 | -37 / -35 | -53 / -36 | -24 / -28 | -66 / -66 | -64 / -62 | -53 / -53 | -57 / -50 | -32 |
| against its own G4 (`scale = "own"`) | +2 | +0 | +7 | -4 | -3 | +5 | -4 | +15 | -25 | -23 | -12 | -12 | +9 |

Against its own G the scale is not equal: A +7, C +5, D +15 and the top G +9 are wide; D#, E, F and F# are 12 to
25 cents narrow. By default every take is put on equal temperament at A4 = 440 so the pipe can play with the
orchestra (every key within 0.88 cents). `scale = "own"` keeps the row above against G4 = 392.0 Hz.

## 4. Levels

Reference: velocity 96, 2 s, momentary-max loudness -20 LUFS at every key of every id (calibrated in closed loop
per recording: worst key 0.34 dB away). Loudness rises with every velocity step, no step down
(the test's smallest step between 16-velocity steps is +1.1 dB).

Loudness (LUFS, momentary max) of a 2 s note:

| instrument, key | v1 | v16 | v32 | v48 | v64 | v80 | v96 | v112 | v127 | v30 to v120 |
|---|---|---|---|---|---|---|---|---|---|---|
| accordion C2 | -84.2 | -46.1 | -36.2 | -30.3 | -26.0 | -22.7 | -20.0 | -17.7 | -15.8 | 20.4 dB |
| accordion C4 | -83.5 | -45.7 | -35.9 | -30.1 | -25.9 | -22.7 | -20.0 | -17.7 | -15.9 | 20.1 dB |
| accordion C6 | -81.1 | -44.4 | -35.0 | -29.5 | -25.6 | -22.5 | -20.0 | -17.9 | -16.1 | 19.0 dB |
| accordion C4 musette=True | -83.2 | -45.6 | -35.8 | -30.0 | -25.8 | -22.6 | -19.9 | -17.7 | -15.8 | 20.1 dB |
| harmonica G3 | -68.3 | -40.6 | -33.1 | -28.4 | -25.0 | -22.3 | -20.1 | -18.2 | -16.6 | 16.5 dB |
| harmonica C5 | -69.2 | -41.1 | -33.4 | -28.6 | -25.1 | -22.4 | -20.1 | -18.2 | -16.6 | 16.9 dB |
| harmonica G6 | -66.3 | -39.0 | -31.9 | -27.6 | -24.5 | -22.1 | -20.1 | -18.3 | -16.9 | 15.0 dB |
| harmonica C5 model=diatonic | -69.9 | -41.4 | -33.5 | -28.7 | -25.2 | -22.4 | -20.1 | -18.1 | -16.5 | 17.1 dB |
| bagpipe G4 | -59.6 | -35.6 | -29.5 | -26.0 | -23.5 | -21.6 | -20.0 | -18.7 | -17.6 | 12.0 dB |
| bagpipe E5 | -59.6 | -35.6 | -29.5 | -26.0 | -23.5 | -21.6 | -20.0 | -18.7 | -17.6 | 12.0 dB |

Brightness (spectral centroid, Hz) of the same notes, and the peak at velocity 127 (dBFS):

| instrument, key | v1 | v16 | v32 | v48 | v64 | v80 | v96 | v112 | v127 | peak v127 |
|---|---|---|---|---|---|---|---|---|---|---|
| accordion C2 | 366 | 483 | 521 | 544 | 559 | 571 | 580 | 587 | 593 | -5.9 |
| accordion C4 | 628 | 887 | 993 | 1060 | 1110 | 1148 | 1179 | 1206 | 1227 | -5.3 |
| accordion C6 | 1389 | 1503 | 1559 | 1599 | 1631 | 1658 | 1681 | 1702 | 1719 | -11.6 |
| accordion C4 musette=True | 645 | 922 | 1033 | 1104 | 1155 | 1195 | 1228 | 1255 | 1277 | -6.6 |
| harmonica G3 | 471 | 770 | 983 | 1142 | 1266 | 1365 | 1447 | 1516 | 1571 | -7.8 |
| harmonica C5 | 1623 | 2639 | 3199 | 3570 | 3838 | 4043 | 4205 | 4336 | 4439 | -12.5 |
| harmonica G6 | 3764 | 4286 | 4583 | 4803 | 4979 | 5126 | 5251 | 5360 | 5451 | -14.5 |
| harmonica C5 model=diatonic | 2052 | 2948 | 3384 | 3653 | 3838 | 3975 | 4081 | 4165 | 4229 | -10.7 |
| bagpipe G4 | 2411 | 2411 | 2411 | 2411 | 2411 | 2411 | 2411 | 2411 | 2411 | -12.5 |
| bagpipe E5 | 2804 | 2804 | 2804 | 2804 | 2804 | 2804 | 2804 | 2804 | 2804 | -14.0 |

* The accordion's 20 dB from velocity 30 to 120 is what the recordings show between pp and ff (medians -46 and
  -26 LUFS).
* Headroom: a single note at velocity 127 peaks at -5.3 dBFS on the accordion (C4; C2 -5.9), -7.8 dBFS on the
  harmonica (G3) and -12.5 dBFS on the bagpipe. The accordion's loudest chord in the standard battery (8 notes
  at velocity 127) reaches the limiter: peak -1.5 dBFS, true peak -1.4 dBTP. A 12-note chord at velocity 80
  peaks at -3.0 dBFS without the limiter working.
* The bagpipe's drones at velocity 96 read -34.9 LUFS (G2) and -25.9 LUFS (G3), the library's balance; with
  `level` = +14.9 / +5.9 they read -20.0.

## 5. Tests

`python music/vo.py test reeds` (`test_reeds.py`, results in `test_results.json`): 337 rows, 0 failures.
Per id the standard battery of `core.testkit` (pitch every 5 semitones, loudness spread, reference level,
dynamics, headroom, DC, clicks at note-off and at legato junctions, release tails, determinism, playability),
then:

| | accordion | harmonica | bagpipe |
|---|---|---|---|
| Pitch at EVERY key, worst | 1.26 cents (82 keys) | 0.48 / 0.18 cents (51 chromatic + 39 diatonic keys) | 0.88 cents (17 chanter keys); all 24 takes at their own key 0.00; 24 drone keys 0.11 |
| Level at every key (velocity 96) | spread 0.25 dB | spread 0.37 / 0.13 dB | spread 0.40 dB |
| Velocity ladder 16..127, smallest step | 1.75 dB | 1.42 dB | 1.09 dB |
| Held 12 s: level swing, clicks, pitch after 2 s | 0.03 to 0.31 dB, none, at most 2.1 cents (G1, C3, A4, C7) | 0.23 to 0.25 dB without vibrato, none, at most 0.1 cents | 0.6 to 2.4 dB (the bag), none, at most 1.3 cents; a drone over 20 s: 0.14 dB, none |
| Swell expr 0.1 to 1 | +22.1 dB, brighter (centroid x1.25), no step back | +18.6 dB, brighter (x1.42) | +12.0 dB, colour unchanged (x1.00) |
| Release: loudest buffer end, largest re-swell | -106.7 dBFS, 0.14 dB (8 keys) | -123.8 dBFS, 0.0 dB (8 keys) | exact zero, 0.0 dB (3 keys) |
| Its own | keys even: partial levels of neighbouring keys differ by 1.12 dB (median) and 2.5 dB (90th percentile) against 6.8 and 10.7 dB for the dataset's first takes; noise above 4 kHz at most -38.5 dB; every key from C3 up speaks within 0.086 s; a soft note speaks 22 ms later; the musette's lower reed within 0.28 cents and the pair within 0.74 cents of the measured curve at 11 keys, and as loud as dry within 0.29 dB; 12 notes at once, 13 rejected; a melody over a held chord in tune | no key more than 2 semitones from its recording; no whistle; colour steps between neighbouring keys at most 1.22 / 1.39 dB; vibrato 1.0: 6.6 dB, 5.05 Hz, 15 cents at C4; none on a 0.3 s note; a bend of -1 reads -98.6 cents and returns to 0.0; legato junctions dip at most 2.1 dB, no click, and enter 14 dB fuller than a tongued note; a second note at once rejected | the two takes alternate (1st and 3rd identical, 2nd different); finger changes dip at most 1.5 dB, click score under 1 dB; the notes of a tune read -4.1 to -0.1 cents; `own` scale within 0.1 cent of the table; drones 14.9 and 5.9 dB under the chanter, in tune in the mix under a tune; two chanter notes or three drones rejected |

Every claim in section 3 that can be measured has a row (the musette's two reeds and their distance, the short
note without vibrato, the bend's pitch, the legato entry, the alternating takes, the finger changes, the scale
`own`, the drones' balance, the rejected chords).

## 6. Iterations

Each one was found by a measurement, changed, and measured again.

1. **Bagpipe: the takes begin sharp and wander.** Found by the closed tuning loop: with the roots taken from the
   steady part, a 2 s note read up to 8.1 cents off, and the loops searched on the raw takes closed with a seam
   correlation of 0.19 to 0.99 (median 0.94, six of 26 under 0.85). Change: the slow pitch curve of every take is
   measured in calibration and 85 % of it removed before anything else; the loop is searched after that, with 40
   start points and 60 ms seams. After: the first two seconds and the rest of a take agree within 2.7 cents, the
   seams correlate by 0.72 to 0.998 (median 0.97), the notes of a tune read -4.1 to -0.1 cents in 0.35 s
   windows, and 12 s notes have no click.
2. **Accordion: one instrument out of a dataset.** The partial levels of neighbouring keys (partials 1 to 40,
   weighted RMS) differ by 6.8 dB (median) and 10.7 dB (90th percentile) on the dataset's first takes. One take
   per key chosen by dynamic programming over all mf and ff takes: 5.2 / 7.3 dB. A per-partial EQ towards the
   running median of +-3 keys: 2.2 / 3.5 dB as rendered. The same EQ corrected twice in closed loop on the rendered
   keyboard: **1.1 / 2.5 dB** (largest step 4.3 dB, at G5).
3. **Accordion: takes that hiss or speak late.** Chosen for smoothness alone, the series had an E3 that needed
   0.26 s to come within 10 dB of its level (its neighbours 0.04 s) and an F#3 with noise above 4 kHz at -36 dB.
   Hiss, sound between the partials and late speaking were added to the cost of a take: the slowest key from C3
   up now needs 0.086 s (median 0.040 s), the worst hiss is -38.5 dB (median -53.5 dB).
4. **Accordion: the lowest reeds.** The closed tuning loop moved E1 to C2 by up to 21 cents: they speak flat and
   rise for up to a second, so a root tuned on the first 2 s left the held note 5 to 20 cents sharp. The
   pitch-curve step was extended to every accordion take up to B2: the first two seconds and the rest now agree
   within 2.7 cents on the playing reeds (7.9 on one musette reed, F#1), and a G1 held for 12 s reads +2.1 cents
   after its first 2 s.
5. **Harmonica: the players' swells.** Flattening the level only once a take was within 3 dB of its plateau kept
   the slow swells of the Normal takes: a note needed 0.13 / 0.09 / 0.16 / 0.33 s (E3 / E4 / G4 / E6) to come
   within 3 dB of its level. Flattening from 10 dB under: 0.08 / 0.05 / 0.04 / 0.07 s.
6. **Harmonica: dynamics and vibrato to the recordings.** Velocity 30 to 120 spanned 18.4 dB (the library's soft
   and loud takes are about 10 dB apart): `LEVEL_EXP` 1.2 to 1.1 gives 16.8 dB. Vibrato 1.0 swung the level by
   8.2 dB (the 32 recorded vibrato takes: 6.5 dB median): the low band's share went from 3.25 to 2.6 dB, and the
   note now swings 6.6 dB at C4 and 6.4 dB at E5.
7. **Harmonica: a whistle, and colour jumps.** A scan for sound between the partials read -5.8 dB at F#6: the
   Super 64's G6 take (the source of F#6 to A6) holds a whistle at 8.13 and 16.25 kHz, 12 dB under its strongest
   partial. Calibration now looks for such peaks on every harmonica take and notches them (Q 30); no key has one
   over -25 dB. The same scan showed that made notes jump in colour where their source changes: 4.0 dB
   (chromatic) and 4.4 dB (diatonic) in the band above 3 f0 between neighbouring keys. With the grading of
   section 3: 1.2 and 1.4 dB.
8. **Accordion: a soft note that did not speak later.** The test read 0.000 s between velocity 30 and 96 with
   0.06 s of extra fade per 20 dB, and 4 ms with 0.12 s: the fade was over before the take's own attack was.
   With 0.20 s per 20 dB (at most 0.6 of a short note): 22 ms later to 3 dB under the level, 30 ms to 1 dB. The
   recordings show about 0.1 s between pp and mf; that is not matched, because a longer fade swallows soft short
   notes.
9. **Bagpipe: drones as loud as the chanter.** With every articulation at -20 LUFS the two drones together read
   -19 LUFS under a chanter at -20 in the first audition. The library's own SFZ plays the drone files 11 and 3 dB
   down; in loudness that is 14.9 and 5.9 dB under the chanter. Built in as the default balance, with
   `params.level` to move it.

## 7. Self-critique: what could not be judged by ear

Nobody has heard these instruments. The spectrograms of the three auditions were looked at; everything else is
numbers. What the numbers cannot settle:

**All three**
* Whether they sound like their instruments at all. Pitch, level, steadiness, clicks and envelopes are measured;
  "this is an accordion and not an organ stop" is not.
* The sources are mono: there is no stereo image (a real accordion has a bass side and a treble side; a bagpipe's
  drones stand over the player's shoulder). The mixer's `width` has nothing to work on.
* A held note is a loop of 1 to 7.6 s of the recording. Level and seams are measured clean (no click in 12 s and
  20 s notes, level swing under 0.5 dB on accordion and harmonica); whether the repetition can be heard as a
  pattern is not measurable here.
* Release and speaking are envelopes fitted to measured times, not recordings: no key or valve noise at the end
  of an accordion note, no breath at the end of a harmonica note.

**Accordion**
* It is assembled from 82 takes out of 8 sets of a research dataset (25 mf first takes, 16 + 8 + 14 + 5 mf
  alternatives 1 to 4, 6 + 7 + 1 ff takes). Calibration evens the partial levels along the keys (section 6, 2)
  and prefers takes with little hiss that speak quickly; it cannot even out what is not in a spectrum (the
  grain of one reed against the next, the room). The EQ moves single partials by up to 12 dB (mean 3.9 dB).
* Brighter with pressure: the measured slope is weak and uncertain (median 0.14 dB per dB, quartiles
  -0.08 and 0.41, on 201 pairs that are not guaranteed to be the same reed). It is set to 0.2. A real accordion may
  change colour more than this, or differently in each register.
* Low reeds go flat when blown hard (measured: up to 10 cents between pp and ff in octave 2). **Not built**: every
  dynamic is in tune.
* The lowest reeds speak flat and rise (11 to 59 cents on the recordings); 85 % of that is removed so they are in
  tune from the start. The real bass growls up into its pitch; this one mostly does not.
* No registers: one reed per key (plus the musette's second). No bassoon or piccolo reed in octaves, no
  three-reed musette, no bass machine: a left-hand button of a real accordion sounds 2 to 5 reeds in octaves, a
  note here sounds one. Write the octaves if the bass should be full.
* The musette is two recordings of the same key with the Hohner's measured tuning. The real pairs are irregular
  (15 to 29 cents from note to note); these follow the fitted line, so the beating is more regular than on an
  instrument. The ring-down time also comes from the Hohner, a small button accordion, and is applied to a concert
  instrument.
* No bellows turn (push and pull are the same reed here), no bellows shake, and the air noise is only what the
  takes hold. Noise between the partials above 4 kHz is 53.5 dB under the note at the median key and 38.5 dB
  at the worst (C#6).
* A chord louder than about 8 notes at velocity 127 runs into the limiter (it holds the gain down, release
  0.12 s). Chords written at musical velocities do not reach it (12 notes at velocity 80: peak -3.0 dBFS).

**Harmonica**
* Only blow notes were recorded, three per octave on the chromatic. 38 of its 51 keys are a neighbour read up to
  2 semitones faster or slower: pitch and level are exact, the colour moves with the reading speed (12 % at 2
  semitones). A real chromatic alternates blow and draw reeds, which do not sound alike; this one is more even
  than the instrument.
* The diatonic model takes its notes from two instruments (a Special 20 in C and one in F). They are levelled,
  and the made notes are graded between their neighbours, but two recorded neighbours can still differ by more
  than one instrument's would.
* **Bends are not recorded.** `bend` glides the pitch and darkens the tone; the choked, nasal colour of a bent
  reed (two reeds coupling in one chamber) is not there. Overblows do not exist.
* The vibrato is synthetic, built to the measured rate, depth and phase of the 32 vibrato takes, which are
  themselves not played (their rate would change with every transposition, and a loop would cut their cycles).
  The hand vibrato (10 HandVib takes) and the recorded staccato takes (bent, 5 to 54 cents flat) are not used.
* 85 % of the slow pitch movement of each take up to C6 is removed, and with it most of the scoop of a tongued low
  note (C3: 46 cents on the recording). Above C6 nothing is removed (no reliable pitch track); those takes are
  within 1.2 cents between their first two seconds and the rest.
* Breath noise is whatever the takes hold (noise between the partials above 4 kHz: about 34 dB under the note
  on the chromatic model and 30 dB on the diatonic at the median key; the diatonic's low C is the airiest at
  23 dB under, and it buzzes); it does not grow with a breathy soft attack.

**Bagpipe**
* The recordings have no ending and the drones no beginning: the chanter's stop (30 dB in 0.07 s), the drones'
  entry (0.12 s) and their stop are assumed. A real drone slides up as the bag fills; these start in tune.
* In equal temperament (the default) the pipe has lost its scale; `scale = "own"` gives it back against an
  equal-tempered G, which is still not what its maker tuned (the chanter was recorded 40 cents under the drones).
* 85 % of the slow pitch movement and half of the slow level movement of each take are removed. That makes tunes
  in tune (notes read within 4 cents in 0.35 s windows) and takes away most of the bag's unsteadiness, which is
  part of the sound.
* No ornaments by itself: cuts, strikes and doublings are notes the composer writes. The two takes alternate by
  a counter, not by ear.
* Drones on other keys than G are the two recordings read slower or faster (down to a fifth lower, up to a major
  third higher): colour and wobble move with them.
* The drone balance is the SFZ author's; it puts the low pipe 15 dB under the chanter, which reads low on a
  meter. Nobody here can say whether it is right.

## 8. For the lead

* **Seats** (suggestions, not heard; all three are mono sources):

  | id | pan | width | hall send | stem | why |
  |---|---|---|---|---|---|
  | `accordion` | -0.20 | 0.3 | -12 dB | keys | a soloist or continuo at the front, left of centre beside the woodwinds |
  | `harmonica` | +0.10 | 0.2 | -12 dB | high | a solo line at the front |
  | `bagpipe` | +0.30 | 0.3 | -9 dB | high | loud and penetrating (centroid 2.4 to 2.8 kHz): further back, more hall |

  Each id is at -20 LUFS for one note. An accordion chord adds up (five notes: about +7 dB), so an accordion
  track that plays chords needs less gain than a woodwind line. The bagpipe's drones are already under the chanter.
* **Visual kind**: `section` for all three, one player each (players as lights; it is what the woodwinds use).
  `organ` would draw a pipe façade and `piano` a grand; a kind of their own would be a schema change.
* **Tables**: not refreshed here (`music/tools/dynamic_tables.json`, `music/perform/instruments.json`,
  `music/perform/response.json`). perform's snapshot test reports the three ids as "not in the snapshot" until
  `python music/perform/instruments.py --update` has run.
* **Performance engine**: `bagpipe` has no `staccato` and no `marcato` (it cannot play them); `harmonica` is
  strictly one note at a time; `accordion` takes chords on one track (12 notes). `describe()` has the standard
  keys only.
* **Credits**: `CREDITS.md` already lists all four libraries; not edited here. Used: TinySOL (played: `accordion`),
  VCSL (played: `harmonica`), FreePats Bagpipe (played: `bagpipe`), FreePats Button Accordion HN (measured only:
  the musette tuning and the ring-down times; none of its samples is in a render).
* **TinySOL asks for attribution (CC BY 4.0)**. Wherever the accordion is heard:
  *Accordion samples: Carmine Emanuele Cella, Daniele Ghisi, Vincent Lostanlen, Fabien Lévy, Joshua Fineberg and
  Yan Maresz, "TinySOL: an audio dataset of isolated musical notes" (version 6.0), Ircam, Zenodo,
  doi:10.5281/zenodo.3685367, licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). The
  recordings were changed: resampled, tuned, equalised, looped and mixed.*
* **Not built, possible next**: accordion registers (bassoon and piccolo reeds in octaves, from the same
  dataset), a bass machine, the Hohner as a second model (it needs loops over its beats); the harmonica's hand
  vibrato from the HandVib takes; a drone that slides into its pitch.

## 9. Files

| | |
|---|---|
| `instrument.py` | `INSTRUMENTS = {"accordion", "harmonica", "bagpipe"}` |
| `reeds_engine.py` | sources, air (level and colour), speaking, release, lines, limiter |
| `reeds_accordion.py`, `reeds_harmonica.py`, `reeds_bagpipe.py` | the three instruments |
| `reeds_dsp.py` | resampling at a moving speed, pitch flattening, loops, the two-band shelf, release curve, EQ kernel, limiter |
| `reeds_takes.py` | the recordings and what is measured on each |
| `reeds_calibrate.py` | writes `calibration.json`: takes, loops, pitch curves, the accordion's choice and EQ, tuning and level in closed loop, the tables |
| `calibration.json` | committed; the instruments read nothing else |
| `test_reeds.py`, `test_results.json` | the tests and their last result |
| `reeds_audition.py`, `make_audition.py`, `audition/` | the audition scores, their spectrograms and measurements (WAVs and PNGs are not committed) |

Auditions (`audition/<id>_v1.png`, `.json`): the accordion plays a scale C3 to C6, a bass scale E1 to E2, four
chords, a chord swell, a long-note swell, an eight-bar waltz with bass, chords and tune (dry, then with musette),
the three musette widths, the leitmotif at velocity 40, 80 and 120, marcato and staccato (98 s, -18.4 LUFS
integrated, peak -2.9 dBFS, no click, limiter idle); the harmonica a tongued scale, a slurred chromatic octave,
the top, long notes without and with vibrato, a swell, a slow tune with bends and slurs on both models, three
bends, the leitmotif at three velocities, marcato and staccato (97 s, -21.2 LUFS, peak -10.9 dBFS, no click); the
bagpipe its scale, the chromatic chanter, separate notes, the drones alone, a tune over the drones in equal
temperament and in its own scale, a swell, drones a fifth lower, the leitmotif at three velocities (92 s, -21.0
LUFS, peak -11.8 dBFS, no click). The tunes were written for these auditions.
