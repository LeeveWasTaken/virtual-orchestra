# Woodwinds: flute, oboe, clarinet, bassoon (each a2); piccolo, contrabassoon, bass clarinet and English horn (one player each)

Sample-based, built on the non-vibrato sustains and the staccatos of VSCO 2 CE, with our own playing
engine around them: monophonic lines, true (phase-aligned) legato, synthetic vibrato that behaves like a
player's, measured tuning of every sample, loudness and colour normalisation across keys, layers and
takes. Role in the theme: colour. A lonely oboe or clarinet on the leitmotif fragment in the intro, flute and
clarinet answering the brass, bassoon doubling the ostinato, flute flourishes at the climax. v5 brought the flute
and oboe up to Beethoven 5 I-II (oboe solos, the flute doubling the violins an octave up, sf, p-ff): velocity gives
a monotonic loudness at every semitone and the colour no longer jumps at the layer crossovers (iteration v5).
v6 added the two instruments only the finale of Beethoven 5 needs, to the same standard: the **piccolo** (the
library's ten recordings, which v1 had left out as too sparse; they turned out to be mapped an octave too low and
recorded with vibrato) and the **contrabassoon** (neither library has one: it is the bassoon's recording of the same
fingering at half speed, said plainly below). The four older instruments render the same samples as before.
v7 added two more solo players for the next original pieces: the **bass clarinet** (the University of Iowa's 46
recordings, ff only, two seconds each: every softer dynamic is MADE from them by a measured model of a clarinet's
dynamics, and the short notes are the sustains' attacks) and the **English horn** (no free recording exists: it is
DERIVED, the oboe's recording of the same fingering at 2/3 speed, a fifth lower). The six older instruments render the
same samples as before (40 hashes).

```
python music/instruments/woodwinds/test_woodwinds.py        # 748 rows, exit 0, ~6-8 min wall (2 processes)
python music/instruments/woodwinds/make_audition.py         # bass clarinet, English horn: audition/<id>_v7.* (piccolo,
                                                            #   contrabassoon: v6; flute, oboe: v5; clarinet, bassoon: v4)
python music/instruments/woodwinds/woodwinds_calib.py       # re-measure all 566 entries -> calibration.json (~4 min)
python music/instruments/woodwinds/woodwinds_levelcal.py    # flute, oboe, piccolo, contrabassoon, English horn, bass clarinet:
                                                            #   render-measured levels -> level_calibration.json (~25 min;
                                                            #   `english_horn bass_clarinet`: 15 min; `piccolo contrabassoon`: 1 min)
python music/instruments/woodwinds/woodwinds_dynmodel.py    # the clarinet dynamics model from TinySOL -> dyn_model.json (~1 min)
python music/instruments/woodwinds/woodwinds_idiom.py       # the idiom phrases of each instrument, measured
```

**level_calibration.json is measured from the engine's own renders: re-run woodwinds_levelcal.py after any change to
the flute, oboe, piccolo, contrabassoon, English horn or bass clarinet code, their settings, calibration.json or
dyn_model.json** (the test's every-semitone checks catch a stale one).

## Ids, ranges, articulations

Sounding pitch (the clarinet is written in sounding pitch too; **the piccolo sounds an octave above its written
part, the contrabassoon an octave below, the English horn a fifth below, the bass clarinet a major ninth below**: a
score sends them the sounding pitch). Ranges are enforced (`PlayabilityError`).

| id | sustain / legato | staccato | max_polyphony | tail | vibrato default |
| --- | --- | --- | --- | --- | --- |
| `flute` | C4-C7 (60-96) | F4-C7 (65-96) | 2 | 1.0 s | on (1.0) |
| `oboe` | Bb3-F6 (58-89) | Bb3-F6 (58-89) | 2 | 1.0 s | on (0.9) |
| `clarinet` | D3-G6 (50-91) | D3-G6 (50-91) | 2 | 1.0 s | off (classical straight tone) |
| `bassoon` | Bb1-E5 (34-76) | Bb1-D5 (34-74) | 2 | 1.0 s | light (0.7) |
| `piccolo` | **D5-C8 (74-108)**, written D4-C7 | D5-C8 (74-108) | 1 | 1.0 s | on (0.8) |
| `contrabassoon` | **Bb0-Bb3 (22-58)**, written Bb1-Bb4 | Bb0-Bb3 (22-58) | 1 | 1.0 s | off (straight tone; `vib` adds one) |
| `bass_clarinet` | **Bb1-Bb5 (34-82)**, written C3-C7 (in B flat, a major ninth up) | Bb1-Bb5 (34-82) | 1 | 1.0 s | off (straight tone; `vib` adds one) |
| `english_horn` | **E3-Bb5 (52-82)**, written B3-F6 (in F, a fifth up) | E3-Bb5 (52-82) | 1 | 1.0 s | light (0.6) |

* Flute staccato starts at F4: VSCO has no flute staccato below its A4 sample, and the SFZ already stretches
  that one down 4 semitones. The low flute is weak and breathy anyway; write sustain/legato there.
* Clarinet G6 and bassoon E5 are the top samples shifted up 2 and 1 semitones (formant shift 12 % / 6 %).
* **Piccolo.** Recordings exist at G5 C6 G6 C7 G7 (sustain) and Bb5 G6 Bb6 G7 Bb7 (staccato). From G5 to G7 every
  note is within 3 semitones of a recording (staccato: 4); D5-F#5 are the G5 take shifted down 1-5 semitones, G#7-C8
  the G7 take shifted up 1-5 (staccato there: the same takes' attacks). The finale stays inside E5-G7. One player (`max_polyphony` 1): a second piccolo is a
  second track.
* **Contrabassoon.** Derived: no recording exists. Bb0-Bb3 are the bassoon's Bb1-Bb4 at half speed; every sample is
  shifted by -15 to -9 semitones (-12 and the bassoon's own -3..+3 around each recording). One player. The finale
  needs C1-G3.
* **Bass clarinet.** A recording on every semitone from Db2 to Bb5, all at ff: **velocity 117 and up is the
  recording, everything below it is made** (engine notes and iteration v7). **Bb1, B1 and C2 are stretched**: the Db2
  recording 1, 2 and 3 semitones down (the low-C instrument's notes; the Iowa instrument stops at its low E flat).
  Nothing is stretched upwards. Staccato is the sustains' attacks (the library has no short notes). One player.
* **English horn.** Derived: no recording exists. E3-Bb5 are the oboe's B3-F6 at 2/3 speed; every sample is shifted
  by -9 to -5 semitones (-7 and the oboe's own -2..+2 around each recording). The oboe's low Bb3 take is not used:
  it would be an Eb3, a note the instrument does not have. One player.
* `sustain`: tongued note (the recording's own attack). `legato`: connected to the previous note of the
  same line when it starts within 40 ms of that note's end (contract); an unconnected legato note gets a
  slightly softened tongue. `staccato`: one-shot (a real short note, the written duration only matters
  for the line: the next note of the same line stops it).

### Params (`NoteEvent.params`)

| param | meaning |
| --- | --- |
| `vib` | vibrato amount 0..1.5 (overrides the default; `{"vib": 0.8}` gives the clarinet a gentle jazz/klezmer vibrato, `{"vib": 0}` makes a flute line still) |
| `attack` | seconds: a breath ("niente") entry - no tongue, the tone fades in over this time from its steady part. Ideal for the mysterious intro: `{"attack": 0.6}` on the first note of a pp phrase |
| `detune` | cents |
| `legato` | `True` = same as articulation `legato` |

`expr` works as the contract says (swells, crescendi); it moves level, layer, brightness tilt and vibrato
depth together. Use `track` to label two lines of one instrument (a2 thirds): the voice allocator keeps
tracks apart; without tracks it follows voice-leading (closest end time, then pitch order).

### What the engine does with the notes (woodwinds_engine.py)

* **Voices.** Every note is assigned to a monophonic line (two lines for a2). A new note in a line stops the
  previous one like a re-tongue (release shortened to the gap + 50 ms) - no smearing of repeated notes.
* **Legato.** Old and new note crossfade over about one beat period of their two fundamentals (20-60 ms,
  sin^1.4 / cos^1.4 = -1.2 dB for unrelated phases), centred on the boundary. The new note reads its
  recording from the steady part (no tongue) and its read position is shifted (within one period) so that
  it is IN PHASE with the old note at the crossfade centre: no beating notch. A small pitch scoop from the
  previous note (12 % of the interval, max 25 cents, tau 22 ms) and continuous vibrato across the slur.
* **Vibrato** (synthetic, on non-vibrato samples). Blooms 0.2-0.3 s after a tongued onset; depth follows the
  dynamic (none below ~vel 35: soft = dark and still; full from ~vel 80: expressive), the note length
  (eighths at 96 bpm carry ~1/3, sixteenths almost none) and the register; rate and depth wander (5 % / 12 %);
  pitch + amplitude + brightness modulation, AM in quadrature with the pitch. Depth, rate and AM are the
  measured vibrato of the library's own vibrato recordings (table below), not guesses.
* **Dynamics.** d = (velocity/127) x expr. Level: dyn_range dB per unit of d up to a knee at d = 0.75, 60 %
  of that slope above (ff is a few dB over f, and the headroom rules hold). Timbre: velocity layers with a
  narrow equal-power crossfade (+-0.06 in d) that runs only while the dynamic moves; a steady note plays
  ONE take (two takes mixed for a whole note beat against each other: measured 2-3 dB of slow pumping).
  A one-pole high shelf at max(1.5 f0, 600 Hz) tilts +-4 dB (flute 6) across each layer's dynamic span.
  **Flute and oboe (v5, `dyn_cal`):** the shelf's loudness is compensated (it colours, velocity alone sets the
  loudness); between a layer and its neighbour the colour moves by the crossover morph below, the shelf tilt only
  beyond the outermost layers; every take carries its measured level, attack and morph residuals.
* **Colour normalisation** (woodwinds_timbre.py), see iteration v3.
* **Colour morph (flute, oboe; v5).** Zero-phase per-harmonic EQs of the take itself (narrow bands at the
  harmonics, smoothed over log frequency): a sustain take is put on its layer's envelope interpolated between the
  two nearest keys (no colour switch at zone boundaries; a borrowed round robin is colour-matched); towards a layer
  boundary the mix moves to the crossover envelope (the mean of the two layers', moved to where both of the key's
  takes can get), so the soft take just below the boundary and the loud take just above it carry one envelope.
  Boosts only on harmonics that stand clear of the noise between the harmonics (measured per take).
* **Pseudo round robin.** VSCO has one sustain take per key and layer. Tongued notes cycle own take,
  neighbour below, own, neighbour above (neighbours within 4 semitones whose harmonic centroid at this
  pitch is within x1.2 of the own take's, x1.3 for the clarinet - never across the clarinet's break). Two
  players in unison never play one take (no comb filter); +4 cents between them. Flute and oboe (v5): a borrowed
  take only where the morph puts it within x1.12 of the base and crossover colours and its envelope is within 8 dB
  rms of the key's.
* **Long notes.** The recording's slow level drift (players swell or sag 3-5 dB over 6-12 s) is 80 % (flute and
  oboe v5: 100 %) flattened after the attack (K-weighted, through the zone's own shelf, both channels); notes longer than
  the steady part loop a phase-aligned slice of it with a 250 ms crossfade.
* **Staccato.** Round robin (2 takes) x 2-4 layers, layer by velocity (no crossfade for one-shots), brightness
  tilt; the measured pitch curve of every staccato take is flattened at render time (the clarinet's tongued
  notes scoop from -50 to +20 cents in 100 ms; 10 % of the movement is kept); the recorded room tail after
  the tone body decays with an extra 40 ms time constant (the hall comes from the mixer).
* **Rumble.** Per-note zero-phase high-pass at 0.65 x f0 (6th-order magnitude): a wind note has nothing below
  its fundamental, and normalising soft takes lifts their room rumble by up to 30 dB.
* **Release.** 0.22 s exponential (t60 0.31 s), shortened when the line goes on.
* **Piccolo (v6).** Its sustains are recorded with vibrato: the measured pitch curve of each take is removed when it
  is loaded (`devibrato`: the file is read along the inverse of its own pitch curve) and its level modulation
  flattened, so the vibrato above is the only one and a short note is in tune. Staccato cycles the recorded staccato
  and the nearest sustain's tongued attack cut to a staccato (two takes per key from ten recordings). Round robin for
  held notes reaches 6 semitones (the recordings lie 5 or 7 apart). One recorded dynamic: velocity sets level, shelf
  and vibrato.
* **Contrabassoon (v6).** Zones with `trans` = -12: the keys move down an octave, the files keep their pitch, so the
  read step is 0.5 and pitch, formants, attack and noise go down together. Onsets, the staccato's body (0.22 s), the
  level flattening and the attack normalisation count in sounding time; a second, faster level envelope (0.1 s of the
  file) removes the unsteady start of the soft bassoon takes. Otherwise the flute's and oboe's v5 path.
* **English horn (v7).** Zones with `trans` = -7 on the oboe's recordings: the read step is 2/3. On the oboe's v5
  path with its own level calibration, and: the attack normalisation lasts 1.5 times as long (0.375 s + 0.3 s), the
  pitch curve of every sustain is removed at load (`devibrato`), a staccato's tone body ends 0.15 s after its start
  at the latest.
* **Bass clarinet (v7): the dynamics are made** (`instrument.BassClarinet`, `woodwinds_dynmodel.py`). One layer, so
  no crossover; in place of the layer morph, ONE zero-phase EQ per note: per harmonic number the change a measured
  clarinet's spectrum shows that far under its ff (the note's distance under the recording on the instrument's own
  loudness curve), added to the key's base colour (the mean envelope of five neighbouring keys), as a curve that is
  smooth over frequency. A moving dynamic (`expr`) mixes EQs 2 dB apart along its curve: they are EQs of one
  recording, so the mix is an EQ too (no comb, no beating). The EQ's loudness is compensated from the harmonic model
  and a measured remainder per take, semitone and dynamic. A tongued held note's attack is slowed with the dynamic
  (the envelope starts up to 12 dB down and rises over 2.3 times the reference clarinet's attack time at that level).
  Every take's pitch drift is removed at load. Staccato: the sustain's attack from at most 50 ms before it has
  spoken, 0.11 s of tone, a 30 ms tail, tuned by the pitch of that part; own attack and both neighbours' alternate.
* **Bass clarinet and English horn (v7): the own take first.** Tongued held notes play their key's own recording;
  only a repetition of the pitch just played moves on to a neighbour's (own, lower, own, upper). The six older
  instruments start that cycle at a random place.

## Sources and licence

VS Chamber Orchestra Community Edition (VSCO 2 CE 1.1, Versilian Studios), **CC0 1.0**, found with
`core.paths.library("vsco2ce")`. The library's own SFZ key/velocity mapping is used (parsed with
`core.sfz.parse_sfz`), every sample re-tuned and re-levelled from our measurements.

Bass clarinet (v7): **University of Iowa Musical Instrument Samples** (Electronic Music Studios, Lawrence Fritts),
bass clarinet, ff, stereo: **free for any use** (the collection's page states no restrictions; no formal licence),
`core.paths.library("iowa_bass_clarinet")`, 46 AIFF files, no SFZ (one file per semitone, mapped by its name).
Measured, never played: **TinySOL** (Ircam, **CC BY 4.0**), B flat clarinet, `core.paths.library("tinysol")`: the
reference of the dynamics model. `dyn_model.json` holds numbers fitted to it, no audio; rendering does not need it.

| id | sustain (played) | staccato (played) |
| --- | --- | --- |
| flute | `FluteSusNV.sfz` -> `Woodwinds/Flute/susNV/` (19 files) | `FluteStac.sfz` -> `Woodwinds/Flute/stac/` (48) |
| oboe | `OboeSusNV.sfz` -> `Woodwinds/Oboe/Sus/` (18) | `OboeStac.sfz` -> `Woodwinds/Oboe/Stacc/` (51) |
| clarinet | `ClarinetSus.sfz` -> `Woodwinds/Clarinet/susLong/` (33) | `ClarinetStac.sfz` -> `Woodwinds/Clarinet/stac/` (64) |
| bassoon | `BassoonSus.sfz` -> `Woodwinds/Bassoon/sus/` (25) | `BassoonStac.sfz` -> `Woodwinds/Bassoon/stac/` (46) |
| piccolo | `PiccoloSus.sfz` -> `Woodwinds/Piccolo/Sus/` (5), an octave above the SFZ's keys | `PiccoloStac.sfz` -> `Woodwinds/Piccolo/Stac/` (5) + the attacks of the 5 sustains |
| contrabassoon | the bassoon's 25 sustains, at half speed | the bassoon's 46 staccatos, at half speed |
| bass clarinet | `BassClarinet.ff.<note>.stereo.aif` (46; Iowa), ff: softer dynamics made from them | the attacks of the same 46 |
| English horn | the oboe's 18 sustains, at 2/3 speed | the oboe's 51 staccatos, at 2/3 speed |

Measured but not played: `FluteSusVib`, `FluteExpVib`, `OboeSusVib`, `BassoonVib` - they are the reference
for the synthetic vibrato (depth, rate, AM). Reasons not to play them: their vibrato starts with the
attack (no bloom), cannot follow the dynamic or a fast passage, restarts on every slurred note, and a
vibrato take crossfaded with a straight one phases. `Flute-KS`/`Clarinet-KS` only regroup the same files.
The piccolo (5 samples per articulation) was left out until v6 as too sparse to be convincing and not needed by The
Tithe; iteration v6 says what was wrong with it and what was done. No contrabassoon, cor anglais or bass clarinet
exists in VSCO 2 CE or in VCSL (whose reeds are a tenor saxophone and a saxello); of the twenty libraries added on
2026-12-07 one holds a bass clarinet (Iowa) and none a cor anglais or a contrabassoon.

Everything else (engine, vibrato, legato, normalisation, filters) is our own code. `woodwinds_engine.py`
contains a copy of `core.resample`'s windowed-sinc kernel taking a per-sample read position (needed for
vibrato and scoops); core is untouched.

## Calibration (calibration.json, woodwinds_calib.py)

Per sample (566 entries, 48 kHz cache: 370 files of the four older instruments and their vibrato takes, the piccolo's
10, the bassoon's 71 once more as `cbsn_*` with 120 harmonics instead of 40 for the contrabassoon; v7: the oboe's 69
once more as `eh_*` with 60 harmonics for the English horn, and the bass clarinet's 46 as `bcl_sus` with 120): pitch (sustain: mean of a harmonic-weighted 10 ms pitch track over
the steady part; staccato: energy-weighted mean + the whole pitch curve), vibrato depth/rate/AM, perceptual
onset (first 10 ms frame within 20 dB of the steady level) and end of attack (within 3 dB), end of the
steady sustain, loudness (sustain: median momentary loudness of the first 2 s after the onset; staccato:
momentary max), harmonic levels (harmonics 1..40 up to 14 kHz), end of a staccato's tone body. Piccolo sustains
also: `vcurve`, the file's pitch in cents every 10 ms (its recorded vibrato, removed at load), and what is left of
the vibrato afterwards (`vib_resid_cents`). v7: the bass clarinet's and the English horn's sustains carry `vcurve` too
(their pitch drift, removed at load); the bass clarinet's also `att_cents`, the pitch of the part of the attack that
is played as a short note; the English horn's staccatos `t3_s`, where a short note is within 3 dB of its peak. The
bass clarinet's notes under Bb2 are tracked with 171 ms frames (85 ms do not resolve harmonics 58-110 Hz apart).

Findings: the non-vibrato sustains are pitch-corrected already (|mean| <= 2.5 cents, most 0.0) - the
vibrato takes are within 5 cents; the staccatos are not: clarinet mostly 10-46 cents flat (energy-weighted,
with scoops of +-30 cents; its F2 p takes +11..+15), oboe -12..+25, flute -9..+14. Raw loudness differs by 38 dB across the flute
sustains (C4 p -47 LUFS, C7 -9); attacks of several takes start 0.1-0.25 s late (pre-noise) or swell for up
to 0.6 s (start is aligned to the perceptual onset; a swell longer than 100 ms is entered 100 ms before full
level). The soft take is brighter than the loud take on oboe D5 and Bb5 and flute E6 (swapped, see v3).

**level_calibration.json (flute, oboe: v5; piccolo, contrabassoon: v6; English horn, bass clarinet: v7; woodwinds_levelcal.py).** Measured on the engine's renders, not on the
files: (0) how far each harmonic of each take stands above the noise between the harmonics (the morph boosts only
real harmonics); (1) every take forced at every semitone it can play (sustain: +-6 around its key, round robins
included) at its own layer's dynamic, no vibrato: the residual of its STEADY tone (median momentary loudness
0.7-1.8 s of a 2 s note) against the articulation's common curve, and the gain that brings the bump of its tongued
attack over the tone to the articulation's median (oboe bumps -1.2..+3.6 dB, flute -1.2..+1.5); (2) the same half
and fully morphed at each of its layer boundaries. Residuals before the correction: steady level -2.7..+0.6 dB
(flute, 5th-95th percentile) and -1.6..+1.7 (oboe); morph -2.7..+1.9 / -1.2..+0.6; staccato (momentary max) within
+-1.2. The models (harmonic levels through the shelf, K-weighted) miss because breath and reed noise carry much of a
soft take's loudness. v6, same passes: piccolo steady level -1.0..+0.5 dB (5th-95th percentile, 79 notes), staccato
-1.4..+1.8 (60 notes; one layer, so no morph pass); contrabassoon steady level -1.5..+0.9 (260 notes, worst -3.5),
staccato -2.9..+1.8 (132), morph -0.4..+0.4 (worst -1.05). v7, same passes: English horn steady level -1.9..+1.3 dB
(196 notes, worst -3.3), staccato -2.8..+2.7 (174; one take at the 6 dB limit), morph -1.0..+0.4 / -0.6..+0.2; bass
clarinet steady level -1.0..+0.8 (403 notes, worst +3.1), staccato -2.3..+1.3 (139), and its extra pass, the made
dynamics: +0.0..+2.9 dB (2418 notes at six dynamics, worst +4.5) and -0.2..+3.5 (834 short notes): the harmonic model
alone leaves soft notes that much too soft.

## Measurements (flute, oboe: v5; clarinet, bassoon: v4 - unchanged; piccolo, contrabassoon: v6 below; from test_results.json)

| | flute | oboe | clarinet | bassoon |
| --- | --- | --- | --- | --- |
| reference level, vel 96 (LUFS M-max) | -20.7 | -20.5 | -21.2 | -20.1 |
| loudness spread, every 3 st (dB) | 3.5 (C4 low by design) | 1.3 | 2.6 | 3.5 |
| register spread at vel 92, S7 measure (25/50/75 % of the range, dB) | 1.5 (v4 4.7) | 0.7 (v4 1.2) | 1.5 | 1.8 |
| velocity -> loudness, worst step at every semitone, 19 velocities, sustain / staccato (dB) | -0.46 / +0.43 | -0.31 / +0.41 | (S7: -0.9) | (S7: -0.7) |
| dynamic range vel 30 -> 120 (dB) | 18.6 | 16.9 | 21.9 | 18.6 |
| loudness vel 20 -> 127 over the range, sustain (dB) | 20.7-22.2 | 19.4-21.8 | | |
| staccato dynamic range (dB) | 17.6 | 17.0 | 19.3 | 19.8 |
| pitch, battery YIN, sustain+legato worst (cents) | 1.1 | 2.5 | 1.8 | 0.7 |
| pitch, every semitone x layer, sustain worst | 1.8 | 2.7 | 4.5 | 0.7 |
| pitch, every semitone x layer x take, staccato worst | 3.3 | 2.0 | 3.5 | 2.1 |
| leitmotif slurred: worst note (cents) | 1.5 | 4.8 | 2.9 | 0.8 |
| slur: level dip at the junction (dB, max) | 3.5 | 4.6 | 1.9 | 2.3 |
| slur: old pitch 60-120 ms after (dB) | -35 | -33 | -27 | -23 |
| vibrato at f: depth (cents) / rate (Hz) / AM (dB) | 10.1 / 5.3 / 3.1 | 5.6 / 4.9 / 2.2 | 0.1 (straight) | 2.3 / 5.6 / 0.8 |
| library vibrato takes (reference): depth / rate / AM | 4-12 / 4.4-5.7 / 0.4-4.5 | 2.3-8.2 / 4.4-5.1 / 0.7-4 | - | 1-8 / 4.7-6 / 0.3-4 |
| vibrato at vel 30 (cents) | 0.3 | 0.7 | 0.2 | 0.7 |
| harmonic centroid vel 120 / vel 30, median over range | 1.04 | 1.26 | 1.43 | 1.12 |
| keys where f is darker than p | 0 % | 6 % | 5 % | 9 % |
| colour across the layer crossover: largest centroid step per 2-6 velocities | 1.10 (v4 1.98) | 1.15 (v4 1.88) | | |
| neighbouring keys: largest centroid step, vel 40 / 100 | 1.10 / 1.16 | 1.30 / 1.17 (v4 1.51 / 1.30) | | |
| repeated notes: similarity of consecutive takes (one take = 0.99) | 0.92 | 0.65 | 0.76 | 0.83 |
| repeated notes: colour spread of the takes (median) | 0.9 % | 9 % | 3 % | 10 % |
| short tongued notes (0.26 s, vel 42): loudness spread over 4 repeats, median / worst (dB) | 1.1 / 2.5 (v4 2.2 / 4.6) | 0.6 / 4.8 (v4 3.2 / 6.8) | | |
| a2 unison: correlation of the two players | -0.02 | -0.03 | 0.00 | 0.02 |
| 14 s note: loudness swing (dB) | 0.5 | 1.1 | 0.5 | 0.3 |
| energy below 0.6 f0, worst (dB) | -53 | -48 | -46 | -64 |
| peak: single note vel 127 / a2 ff (dBFS) | -10.1 / -6.5 | -9.7 / -5.5 | -13.1 / -4.5 | -6.4 / -2.3 |
| onset latency to -20 dB, sustain / staccato (ms) | 20 / 16 | 30 / 20 | 50 / 10 | 30 / 30 |
| release t60 (s) | 0.30 | 0.31 | 0.31 | 0.31 |
| render 120 s of dense a2 writing (654 notes) | 8.1 s (v4 4.3: the EQs) | 8.2 s | 4.8 s | 4.6 s |

**Beethoven 5 idiom (woodwinds_idiom.py, v5;** phrases written for the test in the style of I-II: oboe dolce line and
recitative under a fermata, the flute on a violin melody an octave up and in its low register, sf inside p, a slurred
p -> ff run over the range, the ff motto; loudness = the loudest 100 ms of each note, K-weighted):

| | flute | oboe |
| --- | --- | --- |
| crescendo run: rise / worst note-to-note step / worst step over two notes (dB) | 24.7 / +0.48 / +1.44 | 15.0 / -0.64 / +0.50 |
| sf over the p notes around it, weakest (dB) | 13.3 | 10.5 |
| ff motto over the p dolce line (dB) | 13.8 | 12.8 |
| slurred neighbours: change of centroid / f0, max / median | x1.11 / x1.01 | x1.49 / x1.08 |
| click score at slur junctions and note-offs, worst (dB) / isolated clicks | 0.9 / 0 | 0.4 / 0 |

### Piccolo and contrabassoon (v6; from test_results.json)

| | piccolo | contrabassoon |
| --- | --- | --- |
| reference level, vel 96 (LUFS M-max) | -20.5 | -20.4 |
| loudness spread, every 3 st (dB) | 2.0 (D5 low by design, as on the flute) | 1.4 |
| register spread at vel 92, S7 measure (25/50/75 % of the range, dB) | 0.5 | 0.9 |
| velocity -> loudness, worst step at every semitone, 19 velocities, sustain / staccato (dB) | +0.45 / +0.44 | -0.10 / +0.41 |
| dynamic range vel 30 -> 120 (dB) | 17.9 | 17.5 |
| loudness vel 20 -> 127 over the range, sustain (dB) | 20.9-22.6 | 19.6-21.1 |
| staccato dynamic range (dB) | 17.7 | 17.0 |
| pitch, battery YIN, sustain+legato worst (cents) | 2.6 | 1.0 |
| pitch, every semitone x layer, sustain worst | 0.7 | 0.9 |
| pitch, every semitone x layer x take, staccato worst | 3.7 | 2.7 |
| leitmotif slurred: worst note (cents) | 0.9 | 0.7 |
| slur: level dip at the junction (dB, max) | 2.1 | 1.4 |
| slur: old pitch 60-120 ms after (dB) | -42 | -20 (YIN aperiodicity after every junction 0.002) |
| vibrato at f: depth (cents) / rate (Hz) / AM (dB) | 3.7 / 5.5 / 1.9 (at A6; design 4.1) | 0.1 (straight); `vib` 1: 2.6 |
| the recordings' own vibrato (reference; removed): depth / rate / AM | 3.7-15.0 / 5.2-5.6 / 1.1-3.5 | - |
| vibrato at vel 30 (cents) | 0.04 | 0.4 |
| harmonic centroid vel 120 / vel 30, median over range | 1.01 (one recorded dynamic; measured without vibrato) | 1.14 |
| keys where f is darker than p | 0 % | 0 % |
| colour across the layer crossover: largest centroid step per 2-6 velocities | 1.03 (one layer: no crossover) | 1.11 |
| neighbouring keys: largest centroid step, vel 40 / 100 | 1.08 / 1.08 | 1.34 / 1.17 |
| semitones with two or more takes to alternate, sustain / staccato | 25 of 35 / 25 of 35 | 28 of 37 / 37 of 37 |
| repeated notes: colour spread of the takes (median) | 0.7 % | 6.6 % |
| 14 s note: loudness swing (dB) | 0.3 | 0.8 |
| energy below 0.6 f0, worst (dB) | -52 | -61 |
| peak: single note vel 127 / ff burst (dBFS) | -13.7 / -11.0 | -8.7 / -7.3 |
| onset latency to -20 dB, sustain / staccato (ms) | 20 / 15 | 20 / 23 |
| time to full level (-3 dB), held note at f, over the range (ms) | 24-80, median 37 | 27-135, median 63 (bassoon 21-103, median 38); at p 6-113, median 86 (bassoon 42-149, 77) |
| staccato: peak after the start (ms; bassoon 50-170) | 29-105 | 50-220 (-3 dB reached after 26-168, median 80; bassoon 22-80, median 48) |
| release t60 (s) | 0.31 | 0.31 |
| render 120 s of dense solo writing (338 notes) | 2.6 s | 4.7 s |
| main formant of the harmonic envelope (Hz; bassoon: 403-570) | - | 226-285 |

**Velocity -> loudness** (momentary-max loudness of one dry note, LUFS; the tool and measure of spike S7,
`python music/tools/dynamic_tables.py --only piccolo contrabassoon`, which prints without rewriting the shared
`dynamic_tables.json`; three registers = 25 / 50 / 75 % of the range; sustain: 2 s notes, staccato: 0.25 s). All four
tables are monotonic; velocity 20 -> 127 spans 21.0-22.3 dB (piccolo sustain), 20.8 (staccato), 19.8-20.6
(contrabassoon sustain), 20.1-20.2 (staccato).

| piccolo, sustain | 20 | 36 | 50 | 64 | 78 | 92 | 108 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A#5 (82) | -37.8 | -34.1 | -30.7 | -27.2 | -23.7 | -20.4 | -18.0 | -15.5 |
| G6 (91) | -37.0 | -33.5 | -30.4 | -27.2 | -24.1 | -21.0 | -18.6 | -16.1 |
| E7 (100) | -36.9 | -33.4 | -30.2 | -27.1 | -23.9 | -20.9 | -18.4 | -15.9 |
| **piccolo, staccato** | | | | | | | | |
| A#5 (82) | -39.2 | -35.7 | -32.6 | -29.5 | -26.4 | -23.4 | -20.9 | -18.4 |
| G6 (91) | -38.8 | -35.3 | -32.2 | -29.1 | -26.0 | -22.9 | -20.5 | -18.0 |
| E7 (100) | -38.6 | -35.1 | -32.0 | -28.9 | -25.8 | -22.7 | -20.3 | -17.8 |

| contrabassoon, sustain | 20 | 36 | 50 | 64 | 78 | 92 | 108 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| G1 (31) | -36.2 | -32.7 | -29.7 | -26.6 | -23.6 | -20.7 | -18.4 | -15.9 |
| E2 (40) | -36.0 | -32.6 | -29.7 | -26.6 | -23.6 | -20.5 | -18.0 | -15.4 |
| C#3 (49) | -36.5 | -33.1 | -30.0 | -27.3 | -24.3 | -21.4 | -19.1 | -16.7 |
| **contrabassoon, staccato** | | | | | | | | |
| G1 (31) | -37.5 | -34.1 | -31.1 | -28.1 | -25.2 | -22.2 | -19.8 | -17.4 |
| E2 (40) | -37.7 | -34.3 | -31.3 | -28.3 | -25.3 | -22.4 | -20.0 | -17.6 |
| C#3 (49) | -38.0 | -34.5 | -31.5 | -28.6 | -25.6 | -22.6 | -20.3 | -17.8 |

**The finale's idiom (woodwinds_idiom.finale_phrases, v6;** phrases written for the test in the style of Beethoven 5
IV at its tempi: half note = 84, so an eighth is 0.179 s and a sixteenth 0.089 s; Presto quarters 0.134 s. A p dolce
line, sf inside p, a slurred p -> ff run (piccolo: sixteenths G5 -> G7; contrabassoon: eighths C1 -> G3), the ff
motto, the piccolo's exposed ff run in sixteenths, ff tutti with repeated staccato eighths, the Presto; loudness = the
loudest 100 ms of each note, K-weighted):

| | piccolo | contrabassoon |
| --- | --- | --- |
| crescendo run: rise / worst note-to-note step / worst step over two notes (dB) | 20.8 / -0.31 / +1.04 | 16.1 / -0.06 / +0.68 |
| sf over the p notes around it, weakest (dB) | 11.0 | 10.6 |
| ff motto over the p dolce line (dB) | 13.4 | 12.7 |
| slurred neighbours: change of centroid / f0, max / median | x1.08 / x1.01 | x1.26 / x1.10 |
| click score at slur junctions and note-offs, worst (dB) / isolated clicks | 0.7 / 0 | 2.5 / 0 |
| the ff run in slurred sixteenths: worst note (cents) / level spread (dB) | 2.6 / 1.1 | - |
| tongued sixteenths: level spread (dB) | 2.4 | - |
| eight repeated ff staccato eighths: level spread (dB) / similarity of consecutive notes, max | 0.9 / 0.95 | 1.0 / 0.95 |
| Presto staccato quarters (0.134 s): level spread / over the p line (dB) | 2.5 / +16.8 | 2.7 / +11.3 |

For the interpreter: one staccato note alone reads 1.8-2.5 dB under a 2 s note of the same velocity in a 400 ms window
(both instruments, the tables above). In a LINE the short strokes differ: the piccolo's staccato eighths at velocity
112-115 are about 4 dB over its held notes at 116-124 (loudest 100 ms: -14.7 against -18.8), the contrabassoon's
about 3 dB under (-20.5 against -17.5: a bassoon staccato at half speed peaks 0.1-0.2 s after its start, and the next
eighth cuts it there). `music/perform/response.py` measures exactly this per instrument.

### Bass clarinet and English horn (v7; from test_results.json)

| | bass clarinet | English horn |
| --- | --- | --- |
| reference level, vel 96 (LUFS M-max) | -20.4 | -20.6 |
| loudness spread, every 3 st (dB) | 0.3 | 1.6 |
| register spread at vel 92, S7 measure (25/50/75 % of the range, dB) | 0.2 | 0.4 |
| velocity -> loudness, worst step at every semitone, 19 velocities, sustain / staccato (dB) | +0.45 / +0.45 | -0.01 / +0.41 |
| dynamic range vel 30 -> 120 (dB) | 20.0 | 17.0 |
| loudness vel 20 -> 127 over the range, sustain (dB) | 22.0-24.3 | 19.9-20.6 |
| staccato dynamic range (dB) | 20.2 | 17.0 |
| pitch, battery YIN, sustain+legato worst (cents) | 0.6 | 0.6 |
| pitch, every semitone x 2 velocities, sustain worst | 0.6 | 1.1 |
| pitch, every semitone x 3 velocities x 2 notes, staccato worst | 3.6 | 2.9 |
| leitmotif slurred: worst note (cents) | 0.7 | 0.7 |
| slur: level dip at the junction (dB, max) | 0.7 | 4.8 |
| slur: old pitch 60-120 ms after (dB) | -31 | -28 |
| vibrato at f: depth (cents) / rate (Hz) / AM (dB) | 0.05 (straight); `vib` 1: 3.3 | 3.5 / 4.8 / 1.4 (design: 0.6 of the oboe's depth) |
| vibrato at vel 30 (cents) | 0.08 | 0.07 |
| harmonic centroid vel 120 / vel 30, median over range | 3.73 (made by the model; min 1.82) | 1.19 |
| harmonic centroid at velocity 117 over 64 / over 20 | 2.22 / 3.86 | - |
| colour across the layer crossover: largest centroid step per 2-6 velocities | 1.14 (one layer: the model's slope) | 1.23 (at F4) |
| largest centroid step between velocities 4 apart (16..124) | 1.17 | - |
| neighbouring keys: largest centroid step, vel 40 / 100 | 1.21 / 1.50 | 1.36 / 1.12 |
| semitones with two or more takes to alternate, sustain / staccato | 47 of 49 / 46 of 49 | 21 of 31 / 27 of 31 |
| repeated notes: similarity of consecutive takes (median) / colour spread of the takes | 0.87 / 7.7 % | 0.85 / 6.0 % |
| 14 s note: loudness swing (dB) | 0.24 (a loop of 0.75-1 s from 1.6-1.9 s on) | 0.69 |
| energy below 0.6 f0, worst (dB) | -52 | -49 |
| peak: single note vel 127 / ff burst (dBFS) | -10.0 / -10.1 | -9.2 / -9.0 |
| onset latency to -20 dB, sustain / staccato (ms) | 40 / 11 | 30 / 16 |
| attack -20 -> -3 dB at velocity 20 / 64 / 117, median over the range (ms) | 85 / 50 / 35 (the reference clarinet at the same levels under ff (22 / 11 / 0 dB): 72 / 44 / 30) | - |
| staccato: 40 dB down after (s) | 0.27 | 0.31 |
| release t60 (s) | 0.31 | 0.31 |
| render 120 s of dense solo writing (338 notes), in the suite with other sessions on the machine | 3.3 s | 3.1 s |
| the same notes after a few thousand other notes on one instance: largest difference (dBFS; -200 = identical) | -192.7 | -200.0 |
| main formant: strongest sixth-octave band of the harmonic envelope (Hz) | - | 848 (oboe 1345 Hz; mean frequency of the envelope 901 against 1342 Hz) |

**Velocity -> loudness** (momentary-max loudness of one dry note, LUFS; `music/tools/dynamic_tables.py`'s measure, called
for these two without rewriting the shared `dynamic_tables.json`; three registers = 25 / 50 / 75 % of the range;
sustain: 2 s notes, staccato: 0.25 s). All four tables are monotonic.

| bass clarinet, sustain | 20 | 36 | 50 | 64 | 78 | 92 | 108 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A#2 (46) | -38.7 | -34.7 | -31.2 | -27.6 | -24.2 | -20.7 | -18.1 | -15.2 |
| A#3 (58) | -38.9 | -34.8 | -31.3 | -27.8 | -24.3 | -20.8 | -18.2 | -15.2 |
| A#4 (70) | -39.0 | -35.0 | -31.4 | -27.9 | -24.4 | -20.9 | -18.1 | -15.2 |
| **bass clarinet, staccato** | | | | | | | | |
| A#2 (46) | -42.5 | -38.5 | -35.0 | -31.4 | -27.9 | -24.4 | -21.6 | -18.8 |
| A#3 (58) | -42.5 | -38.5 | -35.0 | -31.4 | -28.0 | -24.4 | -21.7 | -18.8 |
| A#4 (70) | -42.6 | -38.5 | -35.0 | -31.3 | -27.9 | -24.4 | -21.6 | -18.8 |

Velocity 20 -> 127 spans 23.5-23.7 dB (sustain) and 23.8-23.8 dB (staccato); register spread at velocity 92: 0.2 / 0.0 dB.

| English horn, sustain | 20 | 36 | 50 | 64 | 78 | 92 | 108 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C4 (60) | -35.9 | -32.5 | -29.5 | -26.4 | -23.5 | -20.5 | -18.3 | -16.0 |
| G4 (67) | -36.2 | -32.7 | -29.8 | -26.6 | -23.7 | -20.9 | -18.5 | -16.0 |
| D5 (74) | -36.4 | -33.0 | -30.0 | -27.0 | -24.0 | -20.9 | -18.5 | -16.1 |
| **English horn, staccato** | | | | | | | | |
| C4 (60) | -38.6 | -35.2 | -32.3 | -29.3 | -26.3 | -23.3 | -21.0 | -18.6 |
| G4 (67) | -38.9 | -35.5 | -32.5 | -29.5 | -26.5 | -23.6 | -21.2 | -18.8 |
| D5 (74) | -39.1 | -35.7 | -32.7 | -29.7 | -26.8 | -23.8 | -21.5 | -19.0 |

Velocity 20 -> 127 spans 19.9-20.3 dB (sustain) and 20.1-20.1 dB (staccato); register spread at velocity 92: 0.4 / 0.5 dB.

**How a run of short notes lands at p, f and ff** (`woodwinds_idiom.short_run`: eight staccato sixteenths 125 ms apart, up
and down a scale in the middle of the range, and a held note of the same velocity after them; level = the loudest
100 ms of each note, K-weighted):

| | velocity | level of the notes (median) | spread over the eight | against the held note | first note within 3 dB of its peak after | harmonic centroid / f0 |
| --- | --- | --- | --- | --- | --- | --- |
| bass clarinet, p | 45 | -30.9 | 1.0 dB | +2.2 dB | 35 ms | 1.02 |
| bass clarinet, f | 96 | -18.2 | 1.1 dB | +2.1 dB | 40 ms | 1.65 |
| bass clarinet, ff | 120 | -14.6 | 1.1 dB | +2.1 dB | 46 ms | 2.76 |
| English horn, p | 45 | -29.9 | 0.9 dB | +1.0 dB | 46 ms | 1.98 |
| English horn, f | 96 | -19.1 | 1.9 dB | +1.0 dB | 32 ms | 2.05 |
| English horn, ff | 120 | -16.1 | 1.9 dB | +1.0 dB | 32 ms | 2.09 |

From p to f the run rises 12.7 dB (bass clarinet) and 10.7 dB (English horn), from f to ff 3.6 and 3.0 dB.
For the interpreter: a short note is LOUDER than a held note of its velocity in a line, by the column above (a short
note alone reads lower than a held one in a 400 ms window, as the tables show: that is its length, not its level).

**The phrases** (`woodwinds_idiom.solo_phrases`, written for the test: slow solo, low register, sf in p, p -> ff run,
ff motto, fast passage, repeated staccato; loudness = the loudest 100 ms of each note, K-weighted):

| | bass clarinet | English horn |
| --- | --- | --- |
| crescendo run: rise / worst note-to-note step / worst step over two notes (dB) | 22.6 / +0.00 / +1.09 | 16.3 / -0.07 / +0.32 |
| sf over the p notes around it, weakest (dB) | 12.5 | 9.7 |
| ff motto over the p solo line (dB) | 14.6 | 13.3 |
| slurred neighbours: change of centroid / f0, max / median | x1.72 / x1.12 | x1.38 / x1.08 |
| click score at slur junctions and note-offs, worst (dB) / isolated clicks | 1.6 / 0 | 0.9 / 0 |
| fast passage, slurred sixteenths (125 ms): worst note (cents) / level spread (dB) | 1.5 / 0.9 | 1.7 / 2.5 |
| fast passage, tongued sixteenths: level spread (dB) | 1.7 | 2.3 |
| eight repeated f staccato eighths: level spread (dB) / similarity of consecutive notes, max | 0.6 / 0.86 | 1.3 / 0.97 |
| crescendo on ONE held note (expr 0.12 -> 1 over 5.5 s): worst loudness step per 50 ms | +0.11 dB (rise 21.5 dB, clicks 0) | - |

Clicks: 0 isolated clicks in every audition, leitmotif, 14 s note and the 2-minute dense part; click score
at every note-off and slur junction <= 1.6 dB (limit 12). DC 0. Deterministic per seed; a different seed
changes the performance (vibrato phase/rate wander, takes, +-0.8 cent and +-0.3 dB jitter).

### Exceptions to the standard battery (explicit in test_woodwinds.py)

* **Pitch of sustain/legato is measured with the core's YIN method** (`pitch_method="yin"`), on the
  instrument WITH its vibrato. Before the lead added it I measured the straight tone with the spectral
  method; I switched. Why the spectral method cannot be used: on a perfectly centred synthetic vibrato tone
  (+-10 cents, 5.2 Hz) it reads 0.0 cents at 880 Hz but -6.8 at 1319 Hz and -6.1 at 1480 Hz: once the
  modulation index exceeds 1.43 the carrier is weaker than its sidebands.
* **Staccato pitch is not in the battery**; it is measured on every semitone x layer x take (192-252 notes
  per instrument) as the energy-weighted mean of a 43 ms / 5 ms pitch track. Both core methods are still
  reported as info rows (spectral 4-35 cents, YIN 2-37). Why they fail on staccato: (1) spectral: a 60-150 ms
  tone plus a fast-decaying tail gives a split line (flute F4: humps at -20 and +25 cents, a notch at 0)
  while the instantaneous pitch stays within +-5 cents the whole time (verified frame by frame); on a
  synthetic staccato with a smooth envelope it is exact, so the split comes from the recordings' tails.
  (2) **YIN (core bug, for the lead):** after a staccato the buffer is digital silence; an all-zero frame has
  a difference function of 0, so `pitch_track_yin` reports aperiodicity 0 (perfectly periodic) at a random
  lag and `measure_f0_yin` averages those frames in (clarinet D3: 37 cents from frames at -200 dB). A level
  gate (ignore frames more than ~50 dB under the loudest) would fix it.
* My own thresholds that are not contract targets and are deliberately per instrument: flute loud/soft
  centroid >= 1.03 (others 1.08; the flute above C6 is nearly sinusoidal at every dynamic and its mid-register f and
  p takes carry the same harmonics, 1.00-1.04 in v4 too; v4's median 1.08 came from the swapped E5 key's outlier
  brightness, which v5's key-continuity morph removed: 1.04); sustain onset
  <= 60 ms (soft chalumeau clarinet: the p take rises over ~80 ms); slur dip < 5 dB (the oboe's worst is
  4.97 at one junction, typical 0-3).
* v5 checks (flute, oboe): velocity -> loudness is measured on 2 s notes (the CONTRACT and S7 reference) at every
  semitone and 19 velocities, dense around the layer crossover (steps of 2): no step below -0.5 dB. Colour across the
  crossover <= x1.20 per step, neighbouring keys <= x1.45 (v4 oboe 1.51). In the idiom's fast slurred run (0.14 s
  notes) adjacent notes may step -1 dB and every two-note step must rise: each note is a different stretch of a
  recording whose level wanders +-1 dB on that time scale even after flattening (measured on the oboe C5 takes; the
  oboe's vibrato AM is +-1.6 dB on top). An sf in the idiom holds 0.1 s before falling back: VSCO's attacks need
  60-100 ms to speak at f (oboe F5 70 ms, flute D6 100 ms), an sf that falls at once never reaches its level (a
  note for the P2 interpreter).

* **Contrabassoon (v6): what a 29-100 Hz fundamental does to the measures.** Its pitch is tracked with 8192-16384
  sample frames (harmonics 29 Hz apart are not resolved by the 4096 the others use); its vibrato rows are measured
  at G3 with 85 ms frames; the staccato-line row at G3 / A3. The old-pitch residue of a slur needs harmonics of the
  two notes at least 50 Hz apart: in the leitmotif at D2-Bb2 few junctions qualify (-20 dB where they do), so the
  suite adds a row of its own: the YIN track of the new note from 60 ms after EVERY junction must be periodic
  (aperiodicity under 0.2; a mixture of two pitches is not) - measured 0.002, pitch there within 1.6 cents.
* **Piccolo (v6): two measures that do not work at 1.5-4 kHz.** (1) Harmonic centroid by velocity is measured WITHOUT
  vibrato and must only not fall (>= 1.00, measured 1.01): with one recorded dynamic and a tone that is a sine from
  G6 up, the shelf has almost nothing to brighten; measured with vibrato the ratio falls below 1 on 78 % of the keys,
  an artefact (iteration v6). (2) The similarity of repeated notes passes (0.92) for the wrong reason: the detune
  between repeats decorrelates two copies of one take. The rows to read are "semitones with two or more takes".
* **One player each (v6):** no a2-unison row; "2 notes at once rejected" replaces the 3-note chord; the dense part of
  the speed test is one line. The finale rows' limits are mine: ff run pitch <= 5 cents and level spread <= 2.5 dB,
  tongued sixteenths <= 4 dB, repeated staccato eighths <= 3 dB and similarity <= 0.98.

* **Bass clarinet and English horn (v7).** One player each, as the piccolo and contrabassoon. Limits of my own, and
  why they differ from the others': neighbouring keys of the bass clarinet may differ by x1.60 in harmonic centroid
  (the others: 1.45; its recordings change colour between two groups of keys, iteration v7; measured x1.50); the
  English horn's colour across the layer crossover by x1.25 (the others: 1.20; its worst key is the oboe's worst, a
  fifth down, measured x1.23 where the oboe has x1.15: the 0.3-1.8 s that are measured are an earlier second of the
  recording at 2/3 speed). The bass clarinet's pitch under Bb2 is tracked with 171 ms frames (short notes: 85 ms): a
  soft note there is one spectral line at 58-110 Hz. Rows only these two have: the fast passage (slurred sixteenths
  of 125 ms within 5 cents and 2.5 dB, tongued ones within 4 dB), eight short notes at p, f and ff (level spread
  <= 3 dB each, louder from p to f to ff), eight repeated staccato eighths (<= 3 dB, similarity <= 0.98). Bass
  clarinet only: the attack slower the softer; the harmonic centroid at most x1.30 apart between velocities 4 apart
  (no jump); a crescendo on one held note with no loudness step under -0.3 dB per 50 ms and no click. English horn
  only: its main formant at 0.60-0.75 of the oboe's (a fifth is 0.67; the measure has sixth-octave steps).
* **The suite's time.** Eight instruments take about 8 minutes of wall time on two processes (the CONTRACT asks for
  about 3): the every-semitone checks render 19 velocities on each semitone in two articulations.

## Iterations (before -> after, measured)

**Development before v1** (the engine's first runs): loudness spread across the flute 6.3 dB (one swelling
take normalised on its whole sustain) -> 2 dB with the early-loudness normalisation and perceptual onsets;
the staccato round robin never alternated (zones compared by measured root, rr1 and rr2 differ by 2 cents)
-> correlation of repeats 0.99 -> 0.02; clarinet staccato 25-46 cents flat by the core FFT -> per-sample pitch
curves flattened, every staccato take within 3.5 cents (track); slur junctions had 8-10 dB beating notches
(equal-power 35-75 ms crossfade of two pitches) -> beat-period crossfade + phase alignment, 2-5 dB; oboe a2
chord peaked at 0.0 dBFS -> dynamics knee, -2.9 dBFS; a2 unison of one take (comb) -> neighbour take,
correlation 0.0.

**v1** - the complete engine (voices, legato, vibrato, layers + tilt, calibration). Auditions
`audition/*_v1.*`. Weakest measurable point: the oboe spectrogram showed an orange haze under 100 Hz.

**v1 -> v2: rumble under the fundamental.** Energy below 0.6 f0 relative to the note, worst / median over
every 3rd semitone at vel 35 and 100 (dB):

| | flute | oboe | clarinet | bassoon |
| --- | --- | --- | --- | --- |
| v1 | -39 / -47 | **-12 / -24** | -35 / -41 | -34 / -62 |
| v2 | -53 / -61 | -47 / -62 | -45 / -59 | -59 / -87 |

Cause: normalisation lifts the soft oboe takes ~30 dB, and their room rumble with them (oboe audition
20-60 Hz band: -25 dB -> -95 dB). Fix: per-note zero-phase high-pass at 0.65 f0 (an instrument-wide filter
at 150 Hz left -33 dB: the rumble reached 400 Hz).

**v2 -> v3: every repeated note was the same take; colour jumped between keys and layers.** Similarity of
consecutive repeated sustain notes (max cross-correlation, median over the range): 0.992 / 0.993 / 0.995 /
0.998 -> 0.92 / 0.52 / 0.76 / 0.83 (flute / oboe / clarinet / bassoon; the flute stays high because a flute
tone is nearly a sine). Borrowing neighbouring takes exposed VSCO's colour differences (take spread of the
harmonic centroid up to 111 % flute, 87 % oboe, 201 % clarinet), and the soft take was brighter than the
loud one on many keys. Fixes: harmonic spectra of all takes in the calibration; brighter take = loud layer
where the library has it the other way (flute E6, oboe D5, Bb5); per-layer brightness targets smoothed
across the keyboard, loud >= 1.15-1.35 x soft, met per zone and semitone by the shelf (+-8 dB) with
loudness compensation; neighbours only if colour-matched; a steady note plays one take. Measured (vel 100):

| | flute | oboe | clarinet | bassoon |
| --- | --- | --- | --- | --- |
| take colour spread, median / max (%), without -> with | 3 / 111 -> 1.6 / 22 | 23 / 87 -> 8 / 28 | 39 / 201 -> 9 / 29 | 24 / 53 -> 9 / 34 |
| centroid vel 120 / vel 30, median | 1.00 -> 1.08 | 1.04 -> 1.24 | 1.25 -> 1.43 | 1.10 -> 1.12 |
| keys where f is not >= 5 % brighter than p | 63 % -> 47 % | 56 % -> 19 % | 0 % -> 5 % | 27 % -> 18 % |
| largest colour step between adjacent keys | 19 % -> 14 % | 35 % -> 28 % | 83 % -> 90 % | 38 % -> 22 % |

(The clarinet's largest step is its register break, throat Bb4 to clarion B4: real, and the normalisation
does not fight it.) The test's slur-dip metric was also corrected here (2-period windows, the tone's own
vibrato troughs as reference), so v1/v2 dip numbers in the JSONs are not comparable with v3/v4.

**v3 -> v4: long notes drifted.** Loudness swing of a 10 s note at vel 90 (LUFS-M, 1-9.5 s), worst / median
over every 4th semitone (dB):

| | flute | oboe | clarinet | bassoon |
| --- | --- | --- | --- | --- |
| v3 | 4.3 / 2.7 | 5.0 / 3.4 | 5.3 / 3.2 | 4.0 / 0.9 |
| v4 | 1.2 / 0.8 | 2.0 / 1.4 | 1.1 / 0.6 | 1.1 / 0.4 |

Causes: the players swell or sag 3-5 dB inside the 6-12 s takes (now 80 % flattened, measured K-weighted
through the zone's shelf and on both channels: the mono sum of these spaced-pair recordings drifts against
the channel powers by up to 3 dB), and at vel ~90 the clarinet mixed its mf and f takes for the whole note
(slow beating; now one take unless the dynamic moves).

**v4 -> v5: the flute and oboe for Beethoven 5 I-II: loudness that follows the velocity, colour that does not
jump.** (Clarinet and bassoon are untouched: the new path is the class flag `dyn_cal`, on for the flute and oboe
only; The Tithe's clarinet and bassoon renders are sample-identical to v4.)

What spike S7 measured (3 registers x 8 velocities, momentary-max loudness of a 2 s note): the oboe sustain
*fell* 6.7 dB from velocity 50 to 64 at its low register (4.1 in the middle), its staccato 0.7 dB at 78 -> 92;
the flute's register spread at velocity 92 was 4.7 dB. Measured at EVERY semitone (velocity steps of 6) it was
worse, and the flute was not monotonic either:

| v4, every semitone | worst step | semitones with a step < -0.5 dB | largest colour step per 6 velocities |
| --- | --- | --- | --- |
| oboe sustain | -9.2 dB | 32 of 32 | x1.88 (A5, at the layer crossover) |
| oboe staccato | -5.3 dB | 27 of 32 | x1.31 |
| flute sustain | -6.25 dB | 29 of 37 | x1.98 (C4) |
| flute staccato | -1.9 dB | 22 of 32 | x1.27 |

Causes, each measured: (1) the brightness tilt (a +-4 dB shelf, flute 6, across each layer's span) changed the
loudness and nothing compensated it: at the crossover the soft take played at +4 dB and the loud one at -4 dB;
(2) the takes were levelled by the loudness of the RAW file and a harmonics-only model of the shelf, and the
rendered notes missed by up to 4.6 dB (oboe), 2.9 (flute): breath and reed noise carry a large share of the
loudness of the soft takes; (3) the two recorded layers of a key differ more in colour than any shelf can bridge
(the oboe's Bb5 key at G#5: the soft take spans 851-932 Hz harmonic centroid over a +-12 dB shelf, the loud one
1331-1526); (4)
borrowed round robins with a different spectrum; (5) a take's level drifting with note length (80 % flattening
left a 1.2 s note 0.9 dB under a 2 s note on one oboe take).

Fixes (woodwinds_timbre.dyn_tables / morph_spec, woodwinds_engine._dyn_tilt / _morph / _reaches,
woodwinds_levelcal.py -> level_calibration.json):
* **The shelf colours, it does not make louder.** For every take, semitone and shelf gain (-12..12 dB) the
  K-weighted loudness compensation is tabulated and follows the shelf per control block; velocity alone sets the
  loudness (dyn_range 24 -> 27 dB oboe, 26 -> 28 flute, so velocity 30 -> 120 still spans ~17 dB).
* **Crossover morph.** Towards a layer boundary the take is mixed with a zero-phase EQ of ITSELF that moves its
  harmonic envelope to the crossover envelope (the mean of the two layers'); at the boundary the soft and the loud
  take carry one envelope (no second recording is mixed in, so no comb filter or beating). The crossover target
  moves to where both of the key's takes can get.
* **Key-continuity morph.** A sustain take is put on its layer's envelope interpolated between the two nearest
  keys: neighbouring notes no longer switch recordings' colours at a zone boundary, and a borrowed round robin is
  colour-matched to the key it plays. The EQs are narrow bands at the harmonics, smoothed over log frequency
  (sigma 0.2 octave), cuts to -15 dB, boosts to +10 dB only on harmonics that stand 6-18 dB over the noise between
  the harmonics (measured per take), base corrections capped at +-8 dB.
* **Measured level calibration** (woodwinds_levelcal.py, ~5 min): every take rendered at every semitone it can play
  at its own layer's dynamic, and half and fully morphed at each of its layer boundaries; the residuals of its
  steady tone and of its tongued attack's bump against the intended curve are stored per take and semitone and
  added (pass 0 measures the harmonics' signal-to-noise ratio). Calibrated on the steady tone, not the momentary
  max: a slurred note plays no attack, and the takes' attacks stand 0.2-3.6 dB over their tone, differently per
  take (calibrated on the max, a slurred oboe run stepped down 1.9 dB at the crossover).
* **Round robin**: a borrowed take is used only if it reaches the base and crossover colours within x1.12 and its
  envelope is within 8 dB rms of the key's. **Flattening** of the recordings' slow drift 0.8 -> 1.0 (at 0.8 a 1.2 s
  note of one oboe take sat 0.9 dB under a 2 s one).

Dead ends, measured: a crossover by shelf alone (cannot reach: see cause 3); a broadband morph EQ (dB interpolated
between the harmonics) lifted the noise between them, notes came out 1.6-3.9 dB louder than its model; boosting
harmonics at -58 dB (breath noise) made a soft flute note 7.7 dB louder; unsmoothed per-harmonic corrections
(+10/-11/+5/+10/-13 dB on harmonics 1-5 of a borrowed oboe take) turned the slow change of its spectral balance
into a 6 dB level drift; a round-robin colour tolerance of x1.12 instead of the gates replayed one take (similarity
0.99); a calibration bug (the target included the take's own residual) overshot the flute E5 crossover by 2.2 dB.

After (v5, same measures; 19 velocities per semitone, dense at the crossover):

| v5, every semitone | worst step | semitones with a step < -0.5 dB | largest colour step (crossover, per 2-6 velocities) |
| --- | --- | --- | --- |
| oboe sustain | -0.31 dB | 0 of 32 | x1.15 |
| oboe staccato | +0.41 dB | 0 of 32 | |
| flute sustain | -0.46 dB | 0 of 37 | x1.10 |
| flute staccato | +0.43 dB | 0 of 32 | |

S7's own tool (`python music/tools/dynamic_tables.py --only flute oboe`): both monotonic in sustain and staccato
(v4: oboe not monotonic in either); register spread at velocity 92 flute 4.7 -> 1.5 dB, oboe 1.2 -> 0.7; velocity
20 -> 127 spans 21-22 dB (flute) and 20 dB (oboe). Neighbouring keys (largest centroid step, vel 40 / 100): oboe
1.51 / 1.30 -> 1.30 / 1.17, flute 1.10 / 1.16 -> 1.10 / 1.16; keys where f is darker than p: oboe 19 % -> 6 %,
flute 11 % -> 0 %; take colour spread on repeated notes oboe 15 % -> 9 %. Short tongued notes (0.26 s, vel 42,
4 repeats): oboe spread 3.2 -> 0.6 dB median, 7.5 -> 3.0 dB across the range. Clicks: 0. Cost: 120 s of dense a2
writing renders in 8 s instead of 4 (the EQs). The Tithe's clarinet and bassoon tracks re-rendered: sample-identical
to golden.json.

**v5 -> v6: piccolo and contrabassoon, the two woodwinds only the finale of Beethoven 5 needs.** (Flute, oboe,
clarinet and bassoon are untouched: their renders are sample-identical to v5, checked by hash over 40 s of dense
writing, the leitmotif and single notes at five velocities on every second semitone; The Tithe's golden hashes hold.)

What the finale asks for, read from the piece's own score (`music/pieces/beethoven-5/source/musescore-7878515/`, the
CC0 MuseScore edition; both parts are tacet in I-III and never have two notes at once):

| | piccolo | contrabassoon |
| --- | --- | --- |
| notes in IV | 704 | 969 |
| written / sounding range | E4-G6 / **E5-G7 (76-103)** | C2-G4 / **C1-G3 (24-55)** |
| where it lives | C6-E7 (691 of 704 notes) | G1-G2 (735 of 969; G1 168 times, C2 182) |
| shortest notes | sixteenths: 89 ms at half note = 84 (168 of them, 48 slurred) | sixteenths (25); eighths 179 ms (439) |
| marked staccato / under a slur | 127 / 101 | 144 / 64 |
| notes by the dynamic mark in force | ff 442, f 150, sf 53, p 59 | ff 531, sf 234, f 134, fp 49, p 21 |
| longest run of one repeated pitch | 29 notes | 18 notes |
| Presto (whole note = 112) | quarters of 134 ms | quarters of 134 ms |

The ranges offered are the instruments' own as orchestration books give them (from memory, not looked up: piccolo
written D4-C7, contrabassoon written Bb1-Bb4), wider than the finale on both sides.

**Why the piccolo had been dropped, and what was wrong with it.** v1 left it out as "too sparse to be convincing": ten
recordings (five sustains, five staccatos), ONE dynamic, ONE take each, a fourth or a fifth apart. Measuring them for v6
showed three more things nobody had written down:

1. **VSCO's SFZ maps them an octave too low.** `piccolo_G4_sustain1.wav` (key centre 67) sounds 785.9 Hz = G5: the
   file names and key centres are the WRITTEN pitch. Played through the SFZ the piccolo is a flute-range instrument
   made of recordings at half speed. v6 puts every recording where it sounds (`woodwinds_calib.KEY_SHIFT`): sustains
   at G5 C6 G6 C7 G7, staccatos at Bb5 G6 Bb6 G7 Bb7.
2. **The sustains are recorded with vibrato** (there is no straight take): 15.0 / 10.6 / 4.6 / 5.4 / 3.7 cents at
   5.2-5.6 Hz with 1.1-3.5 dB of level modulation, and the G7 take sits 14 cents flat. A short note reads a random
   part of the vibrato cycle: slurred sixteenths (89 ms) were **13.4 cents off in the median over the range, 17.6 at
   worst, more than 5 cents on 35 of 35 semitones**, and the vibrato could neither bloom nor stop at p (17 cents at
   velocity 30). **Fix:** the pitch curve of every sustain is measured over the whole file (43 ms frames every 5 ms,
   two passes: `calibration.json` `vcurve`) and the take is read along its inverse when it is loaded
   (`woodwinds_engine.devibrato`: variable-rate resampling, no pitch shifter); its level modulation is flattened
   with a 40 ms envelope. What is left of the recorded vibrato: 0.03-1.04 cents; pitch spread of the steady part
   (10th-90th percentile) 11.3-27.9 -> 0.0-0.4 cents. The engine's own vibrato then does what it does on the flute,
   with the depths, rate and AM measured on these same recordings as its design values.
3. **One staccato take per key, and none below Bb5** (to reach D5 the Bb5 take would be stretched 8 semitones).
   **Fix:** the tongued attack of the nearest SUSTAIN serves as a second staccato take: 85 ms of its tone, then the
   tail (tau 22 ms), the shape of the recorded staccatos (which fall 20 dB in 0.12-0.22 s and 40 dB in 0.14-0.26 s;
   the cut attacks: 0.12-0.17 s and 0.17-0.22 s). Every one of the ten recordings now plays staccato.

| piccolo | as the library gives it | v6 |
| --- | --- | --- |
| slurred sixteenths (89 ms), pitch error over 6 seeds: median over the range / worst (cents) | 13.4 / 17.6 | 2.3 / 6.6 (the slur's own scoop included: 12 % of the interval, gone after 22 ms) |
| semitones where such a note is more than 5 cents off | 35 of 35 | 2 of 35 |
| the ff run in sixteenths (finale phrase): worst note / level spread | 22.7 cents / 5.3 dB | 2.6 cents / 1.1 dB |
| vibrato at velocity 30, G5 (cents) | 17.2 | 0.7 |
| staccato takes per semitone; semitones with two | 1; 0 of 35 | 1-2; 25 of 35 (all of A#5-A#7) |
| a staccato's nearest recording | up to 8 semitones away | up to 5 (D5, C8), 3 from E5 to A#7 |
| sustain: semitones with a second take for repeated notes | 14 of 35 (neighbours within 4 semitones) | 25 of 35 (within 6: all of F#5-F#7) |

**The contrabassoon: derived, and how.** Neither library has one (VSCO: flute, oboe, clarinet, bassoon, piccolo; VCSL's
reeds are saxophones). Every contrabassoon note is **the bassoon's recording of the same fingering, the note an octave
higher, played at half speed** (variable-rate resampling in the engine: `transpose = -12`; the zones' keys move, the
files keep their pitch). A contrabassoon is close to a bassoon of twice the length, so one transposition moves the
pitch and the resonances together:

* **Formants.** Measured on the renders (strongest sixth-octave band of the harmonic envelope, mean over every second
  semitone of the range): bassoon **403-570 Hz, peak at 508 Hz**; contrabassoon **226-285 Hz, peak at 254-285 Hz**. The
  textbook values are about 500 Hz for the bassoon and about 250 Hz for the contrabassoon (J. Meyer's figures, quoted
  from memory, not looked up). A formant-preserving shift would have kept the bassoon's 500 Hz: a bassoon playing
  notes it does not have. Nothing else is corrected: there is no contrabassoon recording to correct towards.
* **How far a sample is shifted.** Exactly -12 semitones where the bassoon was recorded on that note; a bassoon
  recording serves up to six keys, so the shift is **-15 to -9 semitones for sustains, -14 to -10 for staccatos**
  (the bassoon's own -3..+3, an octave down). The finale's two main notes: C2 is the bassoon's C3 recording at -12,
  G1 its A2 recording at -14.
* **Time doubles with it**, and that had to be handled: onsets, the staccato's length, the level flattening and the
  attack normalisation are kept in SOUNDING time (below).

Iterations, measured:

| contrabassoon | before | after |
| --- | --- | --- |
| **(a) the bassoon's v4 path, an octave down -> the v5 path** (`dyn_cal`: loudness-compensated shelf, crossover and key morph, measured levels): velocity -> loudness at every semitone, 19 velocities, sustain: worst step / semitones with a step under -0.5 dB | -7.02 dB / 26 of 37 | -0.10 dB / 0 of 37 |
| the same, staccato | -4.96 dB / 27 of 37 | +0.41 dB / 0 of 37 |
| largest colour step across the layer crossover | x1.28 | x1.11 |
| **(b) the first half second.** At half speed a note's first 0.36-1.4 s lay before the level flattening began (it starts 0.18-0.7 s into the FILE), and the attack normalisation ended inside it: worst velocity step in momentary-max loudness | -0.61 dB (F#1; the steady tone was monotonic) | -0.31 dB in the suite, -0.10 after (c) |
| **(c) the soft bassoon takes start unsteadily**: the A2 p take swings +3.7 / -3.0 / +1.5 / -2.0 dB at 2.8 Hz in its first second, which half speed spreads over two seconds, and a slurred note reads 90 ms of it at a random place. Fixed with a second, faster level envelope after the attack (0.1 s of the file, whole periods: `flatten_am`). Level of that take's sustain in 40 ms windows, 5th-95th percentile | -0.88..+0.69 dB | -0.17..+0.40 dB |
| the slurred p -> ff run in eighths (finale phrase), worst note-to-note step over 8 seeds | -3.9..-0.4 dB (under -1 dB in 3 of 8) | -0.2..+0.4 dB |
| **(d) onsets.** The calibration's onset is quantised to 10 ms of the file = 20 ms of sound; a transposed zone now starts 5 ms of the file later. Onset to -20 dB, worst: staccato / sustain | over 30 ms (the suite's limit) / 40 ms | 23 ms / 20 ms |
| **(e) the staccato's length.** A bassoon staccato takes 0.25-0.60 s to fall 40 dB; at half speed twice that. The tone body now ends 0.22 s after the start at the latest (`stac_body`), then the tail. 20 dB / 40 dB down after | 0.33-0.79 s / 0.43-0.80 s (the one-shot's cap) | 0.23-0.31 s / 0.33-0.40 s |

Dead ends and things found on the way, measured:
* The piccolo's colour seemed to DARKEN with velocity on 78 % of the keys (harmonic centroid at velocity 120 against
  30). An artefact of the measure: at 1.5-4 kHz the vibrato, which grows with the dynamic, moves the harmonics by more
  than the analysis resolves and takes up to 8 dB off their peaks. Measured without vibrato the ratio is 1.01 (0 % of
  the keys darker); the test measures the piccolo that way.
* The waveform similarity of repeated notes (the v3 measure, 0.99 = one take replayed) says nothing on the piccolo:
  at 1.5-3 kHz the +-0.8 cent detune between repeats alone decorrelates two copies of ONE take (0.94 measured with
  no second take). The suite reports how many semitones have a second take instead.
* A cut sustain attack is 5.4-8.2 dB quieter in a 400 ms window than the steady tone it was levelled by: +7 dB
  (`ATTACK_TAKE_DB`), the remainder per take in level_calibration.json (within +-2.1 dB).
* Measuring "before" and "after" on two instruments of one process gave identical numbers: the zones are cached and
  shared between instances, so switching the vibrato removal off on one switched it off on both. The numbers above
  were taken with copied zones.

**v6 -> v7: a bass clarinet and an English horn, one player each.** (The six older instruments are untouched: their
renders are sample-identical to v6, checked by hash over 40 s of dense writing, the leitmotif with two seeds, single
notes at five velocities on every second semitone in both articulations, a phrase with `expr`, `attack`, `vib` and
`detune`, and an a2 passage: 40 hashes; The Tithe's golden hashes hold, 97 of 97.)

**What the bass clarinet recordings hold** (University of Iowa Musical Instrument Samples; measured before anything
was built, `woodwinds_calib.py bcl_sus`):

| | measured |
| --- | --- |
| files | **46**, not 48: Db2 (37) to Bb5 (82), every semitone, named by SOUNDING pitch (`Db2` sounds 69.2 Hz; nothing at half of it: -60 dB) |
| format | 44.1 kHz, 24 bit, "stereo" files whose two channels are **identical** (largest difference 0): one microphone, mono |
| length | 1.98-2.60 s each; the steady part (end of the attack to 6 dB under the level) 1.63-2.08 s. Anything longer is a loop |
| dynamic | ff only; raw loudness -21.4 LUFS (Eb2) to -12.6 (F5): 8.8 dB, rising with the pitch |
| tuning against the file name | **-39.6 to +17.4 cents**, median -9.2; 36 of 46 more than 5 cents off, 24 more than 10, 4 more than 20 (Gb5 -39.6, F5 -32.0, D2 -22.7, G4 -20.0; A5 and Bb5 +17) |
| pitch inside a take (10th-90th percentile of the steady part) | 1.2-13.8 cents, median 5.5; over 5 cents on 25 of 46 (they start low or high and settle). No vibrato (0.3-3.1 cents) |
| pitch of the attack against the take's mean | -44.8 (Gb5) to +19.0 (A5) cents; beyond 8 cents on 11 takes |
| noise | the level before the note is 33-63 dB under the tone (median 49); an anechoic room: no tail, the notes end with the player's stop at -79 to -106 dBFS |
| attack (-20 dB to -3 dB of the level) | 10-140 ms, median 40; from the first sound to the level up to 0.30 s (G4), 0.25 s (A2) |
| level inside a take | most swell: -0.7 to +1.7 dB per second, 0.6-4.4 dB between the 5th and 95th percentile |
| the low register's fundamental | Db2-A2: 2.5-5.6 dB UNDER the third harmonic, which is the strongest; from B2 up the fundamental is the strongest |
| even against odd harmonics | 13-25 dB weaker from Eb2 to F4 (Db2: 4.6), 0-10 dB above G4: a clarinet, register by register |
| evenness of colour | harmonic centroid of neighbouring notes up to x1.7 apart (C5 to Db5; Db5's fundamental lies 13 dB under its third harmonic) |

**The dynamics are made, by a measured model** (`woodwinds_dynmodel.py` -> `dyn_model.json`). The reference is
TinySOL's B flat clarinet (Ircam, CC BY 4.0): every semitone D3-G6 at pp, mf and ff, 126 notes. Nothing of it is
played. Measured on it: its mf lies **11.9 dB** and its pp **27.4 dB** under its ff (median loudness; the pp of single
keys 20-43 dB); from ff to pp the third harmonic falls 20-27 dB further than the fundamental and the fifth 30-50 dB
(low chalumeau: 6 and 18 dB); the breath between the harmonics falls with the level (mf: 13-17 dB under ff at every
harmonic); the attack takes 30 / 45 / 85 ms from -20 to -3 dB at ff / mf / pp. The model: harmonic k of the note
`key`, played x dB under its ff, changes against the fundamental by `a min(x, 12) + b max(x - 12, 0)` dB, fitted over
neighbouring keys and harmonics and weighted by the harmonics' amplitude. The bass clarinet takes it by harmonic
NUMBER at the same fingering (its note p = the clarinet's p + 12), with x read from its own loudness curve: a note
12 dB under the recording's ff gets the spectrum a clarinet has 12 dB under its ff. One zero-phase EQ per note does
it, smooth over frequency (narrow bands at the harmonics, as the flute and oboe morph, cannot be resolved at
58-140 Hz with a kernel of 85 ms), and the loudness it takes away is given back: from the harmonic model, and what
that misses (the breath, the kernel's resolution: +2.9 dB at the 95th percentile, 4.5 dB at worst) from 3252 measured
renders (`woodwinds_levelcal.measure_dyn`: every take at every semitone it can play, at six dynamics).

How well the model predicts a clarinet (harmonic centroid predicted over measured; 1.00 is exact):

| | notes | median | 10th-90th percentile | no model (the ff spectrum as it is) | rms error, power-weighted |
| --- | --- | --- | --- | --- | --- |
| each TinySOL key from the other keys, mf | 42 | 0.91 | 0.75-1.09 | 1.19 | 3.1 dB |
| the same, pp | 42 | 1.00 | 0.91-1.02 | 1.75 | 0.7 dB |
| this folder's clarinet (VSCO 2 CE, another instrument, player and room): its two softer layers from its loud one, 3.1-12.9 dB apart | 18 | 1.04 | 0.95-1.42 | 1.22 | 2.0 dB |
| first fit, a quadratic `c1 x + c2 x^2` (dropped): mf / pp / VSCO | | 0.87 / 1.00 / 1.01 | 0.70-1.03 / 0.92-1.02 / 0.93-1.32 | | 3.6 / 0.7 / 2.0 dB |

Where the made dynamics land (harmonic centroid over the fundamental, by harmonic number, median per register; the
reference clarinet at the same fingerings beside it):

| register (sounding) | bass clarinet: ff (vel 117, the recording) | 12 dB under (vel 62) | 20 dB under (vel 30) | 27 dB under (vel 1) | reference clarinet: ff | mf | pp |
| --- | --- | --- | --- | --- | --- | --- | --- |
| D2-C#3 | 6.24 | 3.03 | 1.51 | 1.08 | 3.32 | 1.63 | 1.02 |
| D3-G#3 | 4.70 | 1.31 | 1.01 | 1.00 | 2.20 | 2.15 | 1.00 |
| A3-A#4 | 2.88 | 1.03 | 1.01 | 1.00 | 1.25 | 1.14 | 1.00 |
| B4-G5 | 2.19 | 1.15 | 1.04 | 1.01 | 1.18 | 1.03 | 1.01 |

Read plainly: the Iowa ff is about twice as bright as the reference's ff (a close microphone and a long tail of high
harmonics: harmonics 20-30 only 15-20 dB under the strongest in the low register), both end as a near sine at pp, and
in between the bass clarinet falls faster, because the model takes the tail away as measured and what the Iowa
recordings hold under the tail is little more than the fundamental (D3-G#3 at mf: 1.31 against the reference's 2.15).

Iterations of the bass clarinet, measured:

| bass clarinet | before | after |
| --- | --- | --- |
| **(a) tuning.** Played at the file names' pitch -> every take at its measured pitch | up to 39.6 cents flat, 36 of 46 notes over 5 cents | sustain within 0.61 cents on every semitone at two velocities (98 notes) |
| **(b) pitch drift inside the takes** removed when a take is loaded (`devibrato`, the piccolo's tool). Slurred sixteenths of 125 ms, which read a random stretch of the take: 6 seeds, every second semitone Bb2-Ab5, 540 notes | median 3.0, 95th percentile 9.6, worst 19.4 cents; 129 of 540 over 5 cents | median 0.4, 95th percentile 1.0, worst 1.3 cents; 0 of 540 |
| **(c) dynamics: velocity as level and a +-6 dB shelf (the piccolo's way) -> the model.** Harmonic centroid at velocity 120 over 30, median over the range (min-max) | 1.45 (1.08-1.63) | 3.73 (1.82-5.91); 120 over 64: 2.14 |
| **(d) soft attacks.** First attempt, a fade from nothing over the extra time: attack -20 -> -3 dB at velocity 30 / 64 / 117. It did nothing: a fade from zero holds the -20 dB point back more than the -3 dB point | 40 / 35 / 40 ms | 80 / 50 / 35 ms (the envelope starts up to 12 dB down and rises over 2.3 x the reference's attack time; the reference at those levels: 65 / 44 / 30 ms, and 87 / 59 / 40 ms scaled to these recordings' own ff attack) |
| **(e) loudness against velocity** at every semitone, 19 velocities: the harmonic model's compensation alone -> with the measured remainder. Velocity 20 -> 127, sustain (min / median / max) | 23.7 / 25.0 / 27.7 dB; level across the range at velocity 96: 1.48 dB | 22.0 / 23.7 / 24.3 dB; 0.27 dB (worst step +0.45 dB before and after: it never fell) |
| **(f) colour from key to key**: the recordings as they are -> every take on the mean envelope of five keys (1-2-3-2-1, at most +-8 dB) and its own take first. Largest centroid step between neighbouring keys at velocity 40 / 100 | x1.71 / x1.51 | x1.21 / x1.50 (soft notes are evened; at f nothing is gained, see below) |
| **(g) short notes from the attacks.** Each take entered 12 ms before its first sound, 0.11 s of tone -> entered at most 50 ms before it has spoken, tuned by the pitch of the part that is played, 2 dB up. Eight staccato sixteenths at p / f / ff: level spread | 3.8 / 4.3 / 5.1 dB (a third of the attacks take over 0.1 s: the next note cut them before they sounded); one take 5.9 cents flat | 1.0 / 1.1 / 1.1 dB; every short note within 3.6 cents (294 notes). Their level: with the sustain's gain 4.3 dB over a held note of the same velocity, now +2.1 dB |

| **(h) the same notes after other notes.** Two things made a render depend on what the instance had played before. The engine keeps a take's colour table under its FILE NAME, and here a sustain take and the short-note take made of its attack are one file with two tables: whichever was played first served both. And a long note's loop buffer was only as long as the first note that asked for it, so a later, longer note on that take read past its end (the loop steps here are 0.75-1 s; the older six's are 2.4-7.8 s, longer than the 2 s the buffers are sorted by, so they are not exposed). Both fixed for these two instruments (`BassClarinet._morph_tab`, `loop_whole_bucket`) | one phrase's slurred-neighbour colour step read x1.121 in one process and x1.091 in another; a 3.0 s D3 after a 1.9 s D3 differed from 2.88 s on (-41 dBFS) | identical after staccatos, short notes or 2 s notes on every pitch; a row of the suite compares a used instance with a fresh one |

Dead ends and things found on the way, measured:
* Smoothing the colour over more keys does not remove the two steps that are left at f (Gaussian windows of 1.5, 2.5
  and 4 semitones, +-8 or +-12 dB: x1.50 every time, against x1.51 with no smoothing at all). They are steps between
  two GROUPS of keys in the recordings, not single odd notes: up to F#2 the notes are 1.5 times brighter at f than
  from G2 up, and G#4-A4 than G4. The largest that is left is x1.50 (F#2 to G2); the suite allows the bass clarinet 1.60.
* A quadratic through the mf and pp points made the mf 13 % too dark (table above): a clarinet's upper harmonics
  fall slowly from ff to mf and fast below it. Two slopes with a knee at 12 dB.
* The model's own loudness compensation (harmonics only) was already monotonic, but 1-3 dB short at soft dynamics.

**The English horn: derived, and how.** No free recording of a cor anglais with a usable licence exists (the libraries
in `docs/LIBRARIES.md` have none). Every note is **the oboe's recording of the same fingering, the note a fifth
higher, at 2/3 of its speed** (`transpose = -7`, the contrabassoon's way: the zones' keys move, the files keep their
pitch). A cor anglais is an oboe a fifth lower, so one transposition moves pitch and resonances together:

* **Formants.** Measured on the renders as README v6 does for the contrabassoon (strongest sixth-octave band of the
  harmonic envelope over every second semitone at velocity 100): oboe **1345 Hz**, English horn **848 Hz**; the mean
  frequency of the same envelope 1342 against 901 Hz (x0.67). What a real cor anglais has there I cannot check: from
  memory, not looked up and not trusted, the textbooks put its main formant nearer 1000 Hz than 850 (its reed is not
  1.5 times an oboe's), so this one is probably darker and more covered than the real instrument. Nothing is
  corrected: there is no recording to correct towards.
* **What it cannot give:** the bulb bell, which colours the lowest notes of the real instrument, and a real player's
  low B: the oboe's Bb3 take at 2/3 speed would be an Eb3 the cor anglais does not have, so the range starts at E3.
* **How far a sample is shifted:** -7 semitones where the oboe was recorded on that fingering; an oboe recording
  serves up to four keys, so -9 to -5 semitones for sustains.
* **Time stretches by 1.5 with it**, as the contrabassoon's doubles; what that did is in the table.

| English horn | before | after |
| --- | --- | --- |
| **(a) the oboe's v5 path a fifth down with the oboe's level calibration -> its own** (`woodwinds_levelcal.py english_horn`): velocity -> loudness at every semitone, sustain: worst step / semitones with a step under -0.5 dB | -3.51 dB / 14 of 31 | -1.05 dB / 2 of 31 |
| **(b) the attack normalisation ended too early.** At 2/3 speed a soft take's bump over its tone (1.6 dB on the oboe's D4 take, 0.2 dB on its loud one) lasts 1.5 times as long and outlasted the 0.25 s + 0.2 s: 0.375 s + 0.3 s | -1.05 dB at G#3, velocity 62 -> 64 (the steady tone was monotonic) | -0.01 dB / 0 of 31 |
| **(c) the own take first.** The round robin started at a random place, so a note played once could be a neighbouring key's recording, and the oboe's F4 and Bb4 soft takes differ a lot (third harmonic 10 dB over the fundamental against a fundamental on top): largest centroid step between neighbouring keys at velocity 40 / 100 | x1.56 / x1.21 (the oboe itself at those fingerings, measured the same way: x1.35) | x1.36 / x1.12 |
| **(d) the oboe's takes are 5-11 cents sharp in places just after the attack** (the oboe itself: +10.2 cents on a slurred D6, +10.1 on B5). The pitch curve of every sustain is removed at load, as on the piccolo. Slurred sixteenths of the fast passage, worst note; the leitmotif's worst note | 9.65 cents (11.8 with another seed); 4.23 cents | 1.72 cents; 0.74 cents |
| **(e) short notes of every length.** The oboe's staccato takes last 0.2-0.5 s (0.3-0.7 s at 2/3 speed), each differently, and are levelled one by one in a 400 ms window; in a run the next note cuts them all to one length. The tone body now ends 0.15 s after the start at the latest. Eight staccato sixteenths at p / f / ff: level spread | 2.3 / 5.1 / 5.1 dB (the oboe itself: 1.8 / 3.5 / 3.5) | 0.9 / 1.9 / 1.9 dB; +1.0 dB against a held note of the same velocity; 40 dB down after 0.31 s (before: 0.55 s) |

Dead ends, measured:
* The colour step of (c) looked like the brightness shelf's corner, which sits at 600 Hz for the oboe and for its
  copy a fifth down alike. Scaled by 2/3 with the instrument: x1.57, unchanged. It was the round robin.
* Letting a short note enter its recording nearer to where it has spoken (the bass clarinet's fix) changed nothing
  here: the oboe's staccatos are within 3 dB of their peak 20-80 ms after their start. Their lengths were the cause.

## Self-critique: how real is it, and why

What should convince: tuning (every note within 5 cents including vibrato and staccato scoops; exposed
unisons and thirds will not beat sourly), the slurred line (no re-attack, no smear: the old pitch is 23-35 dB
down 60 ms after the boundary, no notch), vibrato that behaves (still at p, blooming on long notes, thinning
in runs, continuous through slurs, rate/depth taken from the library's own vibrato takes), clean soft
entries (`attack` param) and noise-free soft notes, consistent level across the range.

What will give it away, most likely first:
1. **Legato is a crossfade between two recordings, not a recorded transition.** Real slurs have a brief
   transitional noise/instability and register-dependent behaviour (clarinet break, flute octave jumps).
   Ours is clean and uniform: a fast intervallic line may sound "too smooth" / synthetic, though in the
   theme (slow leitmotif, hall reverb) it should pass. Fix: record-like transition noise bursts or
   interval-dependent transition shapes measured from real slurs (none in VSCO).
2. **The flute's and oboe's colour comes from an EQ of two takes per key.** v5 morphs each take's harmonic
   envelope between keys and towards the crossover (colour steps now <= x1.15 across a crossover, <= x1.30 between
   neighbouring keys, v4 x1.9 / x1.5), but an EQ cannot add harmonics a take does not play: where the soft take is
   nearly a sine (flute C4, oboe C5) the colour still moves fast across a few velocities around the crossover
   (x1.2 per 6 velocities), and in the oboe's dolce line G5 -> F5 the colour changes by x1.4 relative to the pitch
   between two neighbouring keys whose recordings differ a lot. More takes per key would be the real fix.
   The noise between the harmonics is not morphed (on purpose: boosting it made notes louder with breath).
3. **Synthetic vibrato** is pitch + level + brightness modulation of a straight take; real vibrato also moves
   the noise and the spectral envelope non-uniformly. The flute's measured AM (3.1 dB) is at the top of the
   library's range; if it sounds "wobbly", lower `am_db` to 1.5.
4. Only one take per key and layer (+ neighbours); repeated notes on range edges still replay one take
   (worst similarity 0.99), more often on the oboe since v5 (its borrowed takes must reach the key's colour:
   median similarity 0.52 -> 0.65).
7. **Every take's level still wanders +-1 dB over 0.1-0.2 s** (the player's unsteadiness, and the morph reweighting
   harmonics whose balance drifts), so in a fast slurred run a note can be 0.6 dB under the previous one inside a
   crescendo (oboe idiom run). Short tongued notes still vary with their recorded attacks (oboe worst 4.8 dB over
   four repeats of one pitch at p, median 0.6).
8. **level_calibration.json must follow the code.** It is measured from the engine's renders (~5 min); a change to
   the flute or oboe engine path, their settings or calibration.json without re-running woodwinds_levelcal.py
   leaves it stale (the every-semitone checks would show it). For the P2 interpreter: an sf / fp needs ~0.1 s of
   held level before it falls (the recorded attacks speak in 60-100 ms at f).
5. Releases are our 0.22 s exponential fade, not the recordings' natural endings (no breath-off noise).
6. Staccato dynamics have only 2-4 layers without crossfade; the bassoon low staccatos (Bb1-Eb2) have one layer.

### Piccolo and contrabassoon (v6)

What should convince, by measurement: both are in tune on every semitone, layer and take (pitch track: sustain within
1 cent, staccato within 3.7; the battery's YIN reads up to 2.6 on the piccolo with its vibrato), their loudness rises with velocity at every semitone (no step under -0.10 dB in 2 x 19 x 72
notes) and is level across the range, slurs have no hole and no smear, nothing clicks, and the piccolo's sixteenths
in a slurred ff run are within 2.6 cents and 1.1 dB of each other.

What will give them away, most likely first. **Piccolo:**
1. **Ten recordings for 35 semitones.** A sustain serves five to seven keys: the harmonic colour is morphed between
   the recordings (largest step between neighbouring keys x1.08), but the breath noise and the attack belong to the
   recording and move with the pitch: a note 3 semitones above its recording has an attack 16 % shorter and its
   breath 19 % higher. In a scale the recording changes every fourth or fifth. D5-F#5 and G#7-C8 are stretched up to
   5 semitones (the finale does not go there).
2. **One recorded dynamic.** Velocity gives 21 dB of level, the shelf and the vibrato's depth, and from G6 up the tone
   is a sine at every dynamic (harmonics 28-38 dB down; centroid ratio f / p 1.01). A real piccolo is pure at p and
   shrill and breathy at ff; ours at ff is the recorded tone, louder. Harmonics could be synthesised (on G6 and G7,
   recorded both ways, the staccato's second harmonic is 8-11 dB stronger than the sustain's); I did not, having no
   ear to set it by.
3. **The vibrato is taken out and put back.** The recorded pitch movement is gone (0.03-1.04 cents left) and its
   level movement flattened, but the recording's harmonics also shifted balance with the player's vibrato at
   5.2-5.6 Hz; that stays, and can beat slowly against the engine's vibrato at 5.4 Hz. The read rate wanders by up
   to 0.9 % with the removal, so the breath noise is very slightly frequency-modulated instead of the tone.
4. **Staccato alternates two different things**: a recorded staccato (peak 35-60 ms after the start) and a sustain's
   attack cut short (peak 30-105 ms: softer and later on the G5, G6 and C7 takes). Levelled to the same loudness
   (repeated ff eighths within 0.9 dB), but whether it reads as double tonguing or as two instruments taking turns
   is not something I can measure. D5-A5 and B7-C8 have only the cut attack.
5. **Fast slurred runs are crossfades**: at 89 ms per note a 20 ms crossfade is nearly a quarter of every note, and
   the slur's scoop (up to 3 cents on such a note) is part of the 6.6 cents measured at worst.
6. **Level.** The loudness measure counts 2-4 kHz up by 4 dB, so at the CONTRACT's -20 LUFS a piccolo note carries
   4 dB less sound pressure than a mid-range instrument's, in the band where hearing is keenest. Whether that is
   the right weight against the orchestra is the mixer's and the interpreter's to set; nothing here judges it.

**Contrabassoon** ("derived instruments sounding synthetic" was listed as a main risk; here is where):
1. **It is a bassoon at half speed, and nobody compared it with a contrabassoon.** By construction right: the pitch,
   the main formant an octave down (226-285 Hz against the bassoon's 403-570 Hz; the textbook figures are about 250
   and 500 Hz), the register of every note (same fingering). Not known to be right: everything above the formant.
   Ours falls to -41 dB at 1 kHz and -55 dB at 2 kHz at f, which is the bassoon's spectrum an octave down; a real
   contrabassoon's reed is far from twice the bassoon's size, and its rattle probably carries more energy there. I
   applied no correction: there is no contrabassoon recording in the libraries to correct towards, and one made up
   would be decoration.
2. **Time is doubled too.** A held note at f reaches full level after 63 ms in the median, up to 135 (bassoon 38,
   up to 103); a staccato after 80 ms in the median, up to 168 (bassoon 48, up to 80), and it peaks up to 0.22 s
   after its start. At the finale's eighths (0.179 s) each staccato is cut by the next around its peak; at the
   Presto's quarters (0.134 s) before it: levels spread 2.7 dB between the takes and the line sits 3 dB under what
   held notes give. Real contrabassoons speak late as well, and their players anticipate; this one starts on the
   beat. Breath, key noise and the recorded room also sound an octave lower and twice as long (a staccato's room
   tail is faded with a 40 ms time constant; a held note's is not).
3. **The soft takes are polished harder than the bassoon's own.** Their unsteady start (+-3 dB at 2.8 Hz) is
   flattened by a 0.1 s envelope, the slow drift fully: a long p note is steadier than a player would hold it
   (14 s note: 0.8 dB swing).
4. **On Bb0-D1 the fundamental is 42-52 dB under the strongest harmonic** (the 7th to 11th; these are the bassoon's
   two lowest recordings, and a real contrabassoon's low notes are weak in the fundamental too); from Eb1 up it is
   10-20 dB under. The finale's low C (C1, 11 notes) is heard from its harmonics at 65 Hz and above. Whether it has
   the weight the finale wants on a full-range system, I cannot tell; the CONTRACT's loudness measure cuts below
   38 Hz.
5. 9 of 37 semitones have one sustain take at f (repeated held notes replay it); every semitone has two staccatos.
6. Vibrato is off; `vib` adds a synthetic one (2.6 cents at G3), untested against any real player.

Not judged by ear (nobody can hear the audio): whether the half-speed bassoon reads as a contrabassoon or as a slowed
tape; the piccolo's tone after the vibrato removal, and its ff at C7-G7; the alternating staccato takes; how either
sits against the orchestra in the finale (`audition/piccolo_v6.*`, `contrabassoon_v6.*`, sections "finale ...").

### Bass clarinet and English horn (v7)

What should convince, by measurement: both are in tune on every semitone and take (bass clarinet sustain within
0.61 cents, English horn 1.11; short notes within 5), slurred sixteenths included; their loudness rises with the
velocity at every semitone without a step down; they sit on the CONTRACT's level within 0.6 dB and the bass clarinet
is level across its range within 0.3 dB; a crescendo on one note has no step and no click; the same notes give the
same samples whatever the instance played before.

What will give them away, most likely first. **Bass clarinet:**
1. **Every dynamic under ff is an EQ of the ff recording.** The harmonics move as they do on a measured clarinet, but
   it is ANOTHER clarinet's behaviour laid over this one's loudest tone, and three things do not come with it: the
   way a soft reed speaks (only the envelope of the attack is slowed, the tongue of an ff attack is still under it),
   the breath (it falls with the upper harmonics, by up to 40 dB at pp; on the reference it fell with the level,
   about 27 dB), and the small unsteadiness of soft playing (the loud take's steadiness stays).
2. **From D3 up the soft dynamics are close to a sine.** At velocity 62 the harmonic centroid is 1.03-1.31 times the
   fundamental (the reference clarinet's mf: 1.14-2.15), at velocity 30 it is 1.01. Under the long tail of high
   harmonics that the model removes, these recordings hold little but the fundamental. Probably too pure and too
   dark at mp-mf in the chalumeau and clarion registers; all the change of colour happens between velocity 62 and
   117. A second recorded dynamic would be the real fix (whether the University of Iowa's collection holds softer bass
   clarinet takes I did not check: the pinned library is its ff set).
3. **The ff is a close, anechoic ff:** twice as bright as the reference clarinet's ff by the centroid, with a buzz up
   to harmonics 20-30 in the low register. Velocity 117-127 plays it as it is; f (velocity 96) is 3 dB under it and
   already 6-7 dB down on that tail. Whether the top velocities are usable in an orchestral tutti or only as an
   effect, I cannot tell.
4. **Two seconds per note.** A held note loops 0.75-1 s of the take from 1.6-1.9 s on. The loop is level (14 s note:
   0.24 dB of swing) and steady in pitch, but whatever movement of colour the take has in that second comes round
   every 0.75 s. Long pedal notes are the bass clarinet's daily work, and this is where a listener may hear a machine.
5. **Loudness under 150 Hz.** A soft note below D3 is its fundamental at 58-147 Hz and nearly nothing else. The
   CONTRACT's loudness measure gives that full weight; the ear and small loudspeakers do not. At p and pp the low
   register will sound softer than it reads, and softer against the other instruments than its velocity says.
6. **Short notes are 0.11 s of an ff attack**, entered up to 50 ms before the take has spoken: the slow takes lose
   the start of their attack, and there is no recorded staccato to compare with. Under D3 a short note lasts 16
   periods (up to 0.23 s): in the first 0.1 s of a low note the partials have not locked (F2: the fundamental reads
   +12 cents, the third harmonic -30, both -6 once the tone stands), so shorter than that it has no one pitch. In a
   run they stand 2.1 dB over a held note of the same velocity. Each pitch alternates three takes, two of
   them a semitone away.
7. **Bb1, B1 and C2** are the Db2 recording 1-3 semitones down (formants 6-19 % down with it, the attack up to 19 %
   slower). The low-C instrument's own notes are not in the library.
8. **Colour steps at f** between F#2 and G2 and between G4 and G#4 (x1.50 at most): the recordings' own, one
   microphone in an anechoic room; smoothing over keys does not bridge them.
9. **One microphone:** both channels are the same signal. The instrument has no width of its own; the hall has to
   give it one.

**English horn** (a derived instrument: the same risk):
1. **It is an oboe at 2/3 speed, and nobody compared it with a cor anglais.** Right by construction: the pitch and
   the fingering's register. Its main formant lands at 848 Hz (the oboe's 1345 Hz); if the real instrument's lies
   nearer 1000 Hz, as I half remember, this one is darker and more hollow than a cor anglais, somewhere between it
   and a bass oboe. The bulb bell's colour on the low notes is missing.
2. **Time is stretched by 1.5.** The attack, the breath, the oboe's small unsteadiness and VSCO's recorded room all
   run slower and a fifth lower. A held note reaches its level later than the oboe's; the soft takes' swell after
   the attack is held down by a longer normalisation (0.675 s), not removed.
3. **It inherits the oboe's weak points:** two recorded dynamics per key and a morph between them (largest colour
   step across the crossover x1.23 at F4, the oboe's C5 take; the suite allows it 1.25), nine recordings for 31
   semitones (neighbouring keys up to x1.36 apart at velocity 40, where the oboe's F4 and Bb4 soft takes meet),
   slurs that dip up to 4.8 dB (limit 5).
4. **It is better in tune than the oboe it is made from** (pitch curves removed), which is a difference between two
   instruments of one section that a listener could notice the other way round: the oboe's slurred fast notes are
   up to 10 cents sharp, the English horn's 1.7.
5. **Short notes are cut to 0.15 s of tone.** Longer staccatos than that do not exist; a held note of the written
   length is the way to write them.
6. **Vibrato** is the oboe's measured depth times 0.6 at 4.7 Hz, a choice, untested against any player.

Not judged by ear (nobody can hear the audio): whether the made soft dynamics read as a bass clarinet playing softly
or as a filtered loud one; the looped long notes; the top velocities' buzz; whether the 2/3-speed oboe reads as a cor
anglais or as a slowed tape; its vibrato; how either sits in an orchestra (`audition/bass_clarinet_v7.*`,
`english_horn_v7.*`: listen first to "pp to ff", "slow solo" and "low register").

Expected: in context, behind strings and brass, with the hall, the four should read as a real section's
solo winds for slow lyrical material (the theme's needs); fast exposed passagework is the weakest case (that holds
for the piccolo's runs too; in an ff tutti it doubles the flutes and violins an octave up, which is kinder). Not judged
by ear (nobody can hear the audio): whether the morphed takes sound natural (the EQs reach +10 / -15 dB on single
harmonics), whether the crossover is inaudible in a slow crescendo, and the Beethoven phrases themselves
(`audition/flute_v5.*`, `oboe_v5.*`, section "beethoven").

## For the lead, after merging v7 (things outside this folder that were NOT touched)

* **Seats** (suggested; not judged by ear). English horn: beside the oboes on their outer side, pan **+0.18**, width
  0.3, hall send -11 dB (the oboe's: the recordings carry VSCO's room, stretched). Bass clarinet: beside the
  clarinets on their outer side, pan **-0.18**, hall send **-9 dB** (2 dB more than the clarinets: the recordings are
  anechoic and have no room of their own); `width` does nothing on it, both channels are the same signal. Stem
  `high` for the English horn; the bass clarinet's notes are `low` material, but the stems group woodwinds as `high`.
* **Shared tables** not refreshed here: `music/tools/dynamic_tables.json`, `music/perform/instruments.json`,
  `music/perform/response.json` (`python music/tools/dynamic_tables.py --only bass_clarinet english_horn` prints both
  as monotonic without rewriting the file). `describe()` carries two extra keys on each (`source`, and `made` or
  `derived`).
* **Credits.** The bass clarinet plays the University of Iowa samples; TinySOL is measured for the dynamics model and
  never played (`dyn_model.json` holds numbers only). `CREDITS.md` was not edited.
* **Libraries.** A render of `bass_clarinet` needs `iowa_bass_clarinet`; `english_horn` needs only `vsco2ce`.
  `tinysol` is needed only to re-fit the model (`woodwinds_dynmodel.py`).
* **Sounding pitch.** Send both the sounding pitch. An English horn part is written a fifth above it (in F), a bass
  clarinet part in B flat a major ninth above it (treble clef). Ranges: `english_horn` E3-Bb5 (52-82),
  `bass_clarinet` Bb1-Bb5 (34-82), of which Bb1-C2 are stretched.
* **Found while testing v7, NOT changed (the six older instruments had to stay sample-identical): the piccolo
  depends on what was played before.** Its short-note takes made of the sustains' attacks share a file name, and so
  an entry of the engine's colour-table cache, with those sustains (`_morph_tab`: key `("morph", z.name, ...)`). The
  finale phrases rendered by a fresh piccolo and by one that had first played a staccato on every pitch differ by up
  to **-30.8 dBFS**; the other five older instruments are identical in the same test. Inside one piece it means: on
  each pitch, whichever of sustain and staccato comes first sets the table for both. The fix is one cache per
  articulation kind (what `BassClarinet._morph_tab` does); it changes the piccolo's renders (Beethoven 5 IV), so it
  is the lead's to decide. The loop-buffer defect of iteration (h) does not reach the older six as they are (their
  loop steps are 2.41-7.84 s), but would reach any future instrument with short recordings: set `loop_whole_bucket`.
* **For the interpreter.** Bass clarinet: velocity 117 and up is the recording as it is (a hard, buzzing ff); f at
  96 is the loudest dynamic that sounds like ordinary playing. In a run its short notes stand 2.1 dB OVER a held
  note of the same velocity, the English horn's 1.0 dB; sf and fp need 0.1 s of held level before they fall, as
  on the other woodwinds.

## Files

`instrument.py` (ids, ranges, per-instrument settings, the zones: SFZ mapping + calibration, the contrabassoon's and
English horn's transposition, the piccolo's and bass clarinet's attack takes, the bass clarinet's made dynamics),
`woodwinds_engine.py` (rendering), `woodwinds_timbre.py` (colour model,
dynamic tables, morph corrections), `woodwinds_calib.py` (measurement -> `calibration.json`),
`woodwinds_levelcal.py` (flute, oboe, piccolo, contrabassoon, English horn, bass clarinet: render-measured levels ->
`level_calibration.json`), `woodwinds_dynmodel.py` (how a clarinet's spectrum and attack change with its dynamic,
measured on TinySOL -> `dyn_model.json`; the bass clarinet's dynamics),
`woodwinds_idiom.py` (the idiom phrases and their measurements: Beethoven 5 I-II for the flute and oboe, the finale
for the piccolo and contrabassoon, solo phrases and the run of short notes for the bass clarinet and English horn),
`woodwinds_metrics.py` (test measurements), `test_woodwinds.py`
(-> `test_results.json`), `make_audition.py` (-> `audition/<id>_v1..v7`: default audition + "breath pp", "vibrato",
"a2 thirds", flute "flourish", bassoon "ostinato", oboe/clarinet/bass clarinet/English horn "lonely intro",
flute/oboe "beethoven", piccolo/contrabassoon "finale dolce / sf / cresc / motto / run / tutti / presto", bass
clarinet/English horn "pp to ff", "slow solo", "low register", "sf in p", "p to ff run", "ff motto", "fast passage",
"repeated staccato").
