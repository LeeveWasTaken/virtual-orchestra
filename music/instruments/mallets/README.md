# mallets: xylophone, marimba, vibraphone, steel pan, hand chimes, wine glasses

Keyboard percussion played with mallets, sampled from the CC0 VCSL library: a bright wooden xylophone (three
mallet hardnesses), a warm 4.5-octave marimba, and a vibraphone with soft and hard mallets, a damper pedal, a
synthesised motor and bowed notes. Every note is tuned to A4 = 440 by measurement (the xylophone was recorded
12-21 cents sharp).

Since 2026-12-07 the folder also holds a tenor **steel pan** (jSteelDrum v2, public domain), **hand chimes** and
rubbed **wine glasses** (VCSL): see "Steel pan, hand chimes, wine glasses" below. The sections before it describe
the first three.

```
python music/instruments/mallets/test_mallets.py            # 460 checks, exit 0 = pass (1 process; see below)
python music/instruments/mallets/test_mallets.py marimba    # one id
python music/instruments/mallets/make_audition.py           # audition/<id>_v<N>.wav/_dry.wav/.png/.json
python music/instruments/mallets/make_audition.py steel_pan hand_chimes wine_glasses
python music/instruments/mallets/mallets_calibrate.py       # re-measure calibration.json (~2 min + the three below)
python music/instruments/mallets/mallets_calibrate.py steel_pan      # one of steel_pan (~4 min), hand_chimes, wine_glasses
python music/vo.py test mallets
```

| id | articulations | sounding range | polyphony | tail | mallets (`params.mallet`) |
| --- | --- | --- | --- | --- | --- |
| `xylophone` | `hit`, `roll` | F4-C8 (65-108) | 4 | 2 s | `hard` (default), `medium`, `soft` |
| `marimba` | `hit`, `roll` | F2-C7 (41-96) | 4 | 5 s | one set (the library has one) |
| `vibraphone` | `hit`, `sustain`, `bowed` | F3-F6 (53-89), bowed too | 8 (pedal), 2 bowed at once | 6 s | `soft` (default), `hard` |
| `steel_pan` | `hit`, `roll` | C4-B5 (60-83) | 2 | 2.5 s | - |
| `hand_chimes` | `hit`, `sustain` | C4-C7 (60-96) | 8 | 8 s | - |
| `wine_glasses` | `sustain` | A#4-G6 (70-91) | 4 | 6 s | - |

The test suite ran in 197 s for all six ids while other sessions were rendering on the machine (xylophone 25 s,
marimba 31 s, vibraphone 61 s, steel_pan 34 s, hand_chimes 18 s, wine_glasses 28 s), and in 268 s when they kept
it at 100 %; the first three alone took 95 s on a free machine. That's above the contract's 3 minutes when the
machine is busy.

The xylophone sounds an octave above written (written F3-C7). The marimba is a low-F 4.5-octave instrument (the
recorded bars span exactly F2-C7, so there's no extrapolation). The vibraphone is the standard 3-octave F3-F6.
Polyphony counts written durations: four mallets for xylophone and marimba; the vibraphone's 8 is for pedalled
chords (two 4-mallet chords under one pedal).

All ids: velocity 1-127 changes level **and** timbre (layer crossfade). The same `(notes, seed)` gives identical
output. Output is dry, centred, with the natural stereo image.

**For the app**: visual kind **`mallets`**, family **`percussion`** (keyboard percussion sits with the percussion
section; the glockenspiel and celesta keep family `bells`). Seating suggestion: like celesta/glock, pan -0.45,
width 0.8, send -8 dB. `music/pieces/the-tithe/visual.json` is not changed by this folder.

## Articulations and params

**`hit`** (all three): one stroke. Xylophone and marimba have no dampers, so the bar rings out whatever the
duration. The ring is fitted smoothly into duration + `tail` (the last 0.6 s / 1.5 s fade). Vibraphone `hit` =
**pedal down**: the bar rings its natural decay (T60 about 5 s mid-range), fitted into duration + 6 s (the last
2.5 s fade).

**`sustain`** (vibraphone): the pedal is held for the note's duration, then **the damper falls** (T60 0.4 s; its
decay rate fades in over 20 ms, so there's no click). This is the normal notated vibraphone note. `params.damp` =
the damper's T60 in seconds (e.g. `1.5` = a half-pedal release).

**`roll`** (xylophone, marimba): alternating strokes (right/left hand) for the note's duration.
* `params.rate`: strokes per second, both hands together (4..30). The default follows the register: xylophone
  14 (F4) to 17 (C8), marimba 8 (F2) to 13 (C7). Low marimba bars are rolled slowly.
* Each stroke's dynamic is velocity x `expr` at its time, so **crescendo rolls** are written with `expr`, e.g.
  `expr=[[0, 0.15], [4.0, 1.0]]`. Strokes have ±6 % timing jitter, ±1.5 % force and ±0.25 dB level, and the
  left hand is 0.4 dB lighter.
* The last stroke falls at least half a stroke before the note's end; the bar then rings out.
* A velocity-96 roll has the same momentary loudness as a velocity-96 hit (calibrated per pitch). Write the
  dynamic you want to hear, not the force of each stroke.

**`bowed`** (vibraphone): a bass bow on the bar edge. It has one recorded dynamic, so velocity and `expr` set
the level continuously (24 dB per unit of velocity/127 below 96; swells via `expr`). Bowed notes start softly
(the bow takes 0.3-1 s to speak) and notes longer than the recorded bow stroke (3-6 s) are crossfade-looped in
the steady part. At note-off the damper falls (T60 0.6 s, `params.damp` overrides). Range F3-F6: the bowed bars
are A3 E4 G4 D5 A5 E6, so other notes are shifted by up to 3.5 semitones (F3-G#3: the A3 bar 1-4 semitones down).
Two bows at once at most.

**`params.motor`** (vibraphone, every articulation): the motor that turns the resonator discs. A rate in Hz, or
`True` = 4.5 Hz. `params.motor_depth` (0..1, default 0.7) sets how far the fundamental drops at the trough
(0.7 = -10.5 dB). Only the fundamental band (below 2.2 x f0) pulses, as on the real instrument (the resonators
amplify only the fundamental). The phase is that of one shaft turning since t = 0 of the piece, so all notes
pulse together.

**`params.mallet`**: see the table. An unknown mallet is a `PlayabilityError`. Mallet hardness changes the
timbre (measured centroids: xylophone D6 1332 / 1233 / 1205 Hz hard / medium / soft; vibraphone B4 877 / 574 Hz
hard / soft). Xylophone mallets also change the level (medium -1.7 dB, soft -3.2 dB, half the recorded
difference). The vibraphone's two mallets are level-matched (see iteration 6).

`params.rank` (0/1) forces the nearest / second-nearest bar (calibration and tests only).
Options: `trims=False`, `humanize=False`, `limiter=False` (calibration only).

Writing tips:
* Xylophone notes are short (T60 0.4 s mid-range): write rolls for anything held.
* Marimba low notes ring 3-4 s; four-mallet chords voiced in tenths sound best in the low-middle register.
* Vibraphone: `sustain` for melodies (the pedal follows the notation); `hit` for let-ring arpeggios; motor
  3-4.5 Hz for the classic shimmer. Bowed notes make dark, glassy pads (they speak slowly, so start them early).

## Sources and licences

Only VCSL (Versilian Community Sample Library, **CC0 1.0**, pinned in `music/libraries.json`) is used:
`Idiophones/Struck Idiophones/Xylophone` (48 files: hard/medium/soft mallets x pp/ff x 8 bars),
`.../Marimba` (30 files: soft/med/loud x 10 bars), `.../Vibraphone` (44 struck: soft v1/v2, hard v2/v3 x 11 bars;
6 bowed). VSCO 2 CE's `Percussion/Xylo` (8 files) and `Percussion/Marimba` (10) are **byte-identical** (md5)
to VCSL's Medium-ff xylophone and loud marimba takes, so they add nothing. `Percussion/vibraring_*` is not a
vibraphone. The processing, the roll and motor models and the calibration are our own code.

**Every file sounds one octave above its name** (measured; VSCO's own SFZ maps them the same way). Sounding
bars: xylophone G4 C5 G5 C6 G6 C7 G7 C8; marimba F2 C3 G3 B3 F4 C5 G5 B5 F6 C7; vibraphone F3 A3 C4 E4 G4 B4 D5
F5 A5 C6 E6 (struck), A3 E4 G4 D5 A5 E6 (bowed).

**Excluded takes** (measured, `mallets_takes.EXCLUDE`; calibration.json still lists their numbers):
* `Xylo_Hard_G3_pp`: named G (G4 sounding) but plays **F#4 + 13 cents** (-86.8 cents from G4; correlation with
  its ff partner 0.01). The hard-mallet G4 bar therefore has its ff take only.
* The vibraphone's **F3 bar** (all four `F2` takes): the fundamental sits **14-29 dB under the bar's third mode**
  (1.9 kHz) in the first 0.3 s and decays 20+ dB per second faster than the neighbouring bars' (-48 dB at 1-2 s
  for the hard takes, against -4 to -8 dB for G4-D5). The resonator was most likely closed or the bar touched.
  F3-G#3 are played by the A3 bar, shifted down.

## How it works (short)

Preprocessing (`mallets_takes.py`, cached in memory): a zero-phase 4th-order high-pass at 0.6 x the bar's
fundamental removes rumble, room and sympathetic low bars (the marimba's upper takes carried 70-160 Hz only
4-20 dB under the note). Then the leading silence is trimmed to 1.5 ms before the onset (bowed: 20 ms before the
bow speaks), the layers of a bar are **aligned** to its loudest layer by cross-correlation around f0 (so velocity
crossfades sum coherently), and the tail is faded where the decay meets the noise floor (+6 dB).

Calibration (`mallets_calibrate.py`, `calibration.json`):
1. Per take: f0 (`core.analysis.measure_f0`, first 0.6 s; bowed 1-3 s) becomes the take's root, so every take
   is resampled to equal temperament. Also loudness (momentary max), peak, brightness, length, SNR, and the
   correlation of neighbouring aligned layers.
2. Per mallet: the recorded loudness of each layer relative to the loudest, which sets the velocity-law slope
   below velocity 96 (clamped to 24..40 dB per unit d).
3. On the rendered instrument at velocity 96: residual level trims per pitch and per bar rank (hits), per pitch
   (rolls, the mean of 4 seeds) and per pitch (bowed), so every note lands on -20 LUFS.

Playing (`mallets_player.py`, a `core.sampler.Sampler` subclass using its `Zone`/`ArtSpec` data and
`Sampler.extend` for bowed loops):
* **Velocity**: d = v/127 (x expr). Crossfade between the bar's two neighbouring recorded layers (pp 0.30,
  mf 0.58, ff 0.85). The weights are divided by sqrt(wa² + wb² + 2ρ·wa·wb) with the measured correlation ρ, so
  power stays constant.
* **Level**: slope s_lo dB per unit d below velocity 96, 6 dB per unit above. At the top a harder stroke adds
  brightness, not level: mallet attacks have 10-16 dB of crest factor and the single-note peak must stay under
  -3 dBFS.
* **Xylophone only**: a high shelf above 2.5 x f0 at 10 dB per unit d (0 at velocity 96), because its hard and
  soft pp/ff takes differ little in brightness.
* **Round robin**: repeated strokes on one pitch alternate between the nearest bar and the second-nearest within
  5.5 semitones (a real other bar, shifted), plus small per-stroke variation.
* **Chords**: notes written together land 0-10 ms apart.
* **Roll strokes**: each lands on the ringing bar and takes energy out of it (mallet contact). The existing ring
  is scaled by 0.75 (xylophone, hard mallets) or 0.55 (marimba, yarn mallets resting 3-5 ms, about half a
  period of a low bar), spread over 40 % of the stroke interval.
* **Vibraphone**: damper (`sustain`, `bowed`), motor (post-processing of each note's fundamental band, shared
  shaft phase).
* **Safety limiter** (-1.5 dBFS, look-ahead 4 ms; release 40 ms for the xylophone, 120 ms otherwise). It is
  idle for single notes and moderate chords; see the self-critique.

## Measurements (test_results.json: the 246 rows of xylophone, marimba and vibraphone, all pass)

| | xylophone | marimba | vibraphone |
| --- | --- | --- | --- |
| recorded tuning (corrected) | +11.9..+20.7 cents (stretched upward) | -2.3..+4.6 cents | -2.8..+0.3 cents (bowed -1.2..-0.4) |
| pitch, every semitone, every mallet, both RR bars (worst) | 0.25 cents | 3.88 cents (G2 from the C3 bar) | 0.18 cents; bowed 0.39 cents |
| reference vel 96 (battery) | -20.12 LUFS | -20.11 LUFS | -20.12 LUFS (sustain) |
| spread every semitone, vel 96 | 0.09 / 0.09 / 0.11 dB (hard/medium/soft) | 0.04 dB | 0.01 / 0.04 dB; bowed 0.01 dB |
| dynamics vel 30 -> 120 | 16.4 / 17.9 / 14.0 dB | 21.9 dB | 21.8 dB |
| upper-partial share vel 30 -> 120 | +9.2 / +31.1 / +25.3 dB | +21.1 dB | +42.0 / +13.1 dB (soft/hard) |
| single note vel 127 peak | -4.4 dBFS | -9.9 dBFS | -14.1 dBFS |
| max-polyphony fff chord + stabs: peak / TP | -1.50 / -1.35 | -2.14 / -2.13 | -1.89 / -1.88 |
| natural ring (T60) | 0.41 s (D6) | F2 3.4 s, G#4 2.9 s, C7 0.6 s | D4 5.1 s (pedal down); damper drop 71-75 dB in 0.5 s |
| roll: 1 s loudness std (8 s, low/mid/top) | 0.13 / 0.77 / 0.11 dB | 0.92 / 0.48 / 0.20 dB | - |
| roll: stroke rate (onsets/s, nominal) | 14.2/14, 15.5/15.5, 17.2/17 | 8.2/8, 10.5/10.5, 13.2/13 | - |
| roll vs hit, vel 96 (worst every 3rd semitone) | 0.79 dB | 1.62 dB | - |
| crescendo roll (expr 0.15 -> 1): rise / worst dip | 15.4 / 0.33 dB | 22.2 / 0.71 dB | - |
| motor 4.5 Hz: fundamental modulation / phase corr | - | - | 9.7-9.9 dB p-p / 0.99 (off: <= 0.9 dB) |
| bowed 10 s: 1 s loudness std; loop clicks | - | - | 0.4-1.36 dB; 0 |
| 60 s of 4-voice eighths (768 notes): render time | 2.0 s | 4.4 s | 9.9 s |

Auditions (`audition/<id>_v1.png/.json`; the dry render keeps the calibrated level): xylophone 42 s, LUFS-I
-22.4, peak -3.0 dBFS; marimba 34 s, -22.9, -6.2 dBFS; vibraphone 57 s, -22.9, -8.7 dBFS. All have 0 clicks and
0 dB limiter gain reduction. Content: the scale (xylophone: hard, medium, soft; vibraphone: soft, hard), a
4-note chord, rising strokes, a crescendo roll (vibraphone: a motor chord and bowed swells), and the leitmotif
(rolled landing; vibraphone with motor, then bowed).

## Iterations (before -> after, measured)

1. **Takes checked by measurement, not by name.** The first calibration measured `Xylo_Hard_G3_pp` at -86.8
   cents and a correlation of 0.012 with its ff partner. The tuning correction would have pulled a different
   bar (F#) up 87 cents and crossfaded it with the real G bar. The vibraphone's F3 bar measured its fundamental
   14-29 dB under a 1.9 kHz mode. Both were excluded (above). Every remaining take is within 21 cents of its
   name before correction, and the rendered instrument within 0.25 cents (xylophone) after it.
2. **Roll level calibrated on humanised rolls.** v0 measured each pitch's roll trim with exactly periodic
   strokes. These add with a fixed phase relation, constructive at some pitches and destructive at others. Roll
   trims spread **-12.5..-5.4 dB** over the range and "roll vs hit" was off by **3.07 dB** at worst. Calibrating
   on humanised strokes (mean of 4 seeds): trims -9.0..-7.4 dB (now -8.6..-6.7 with the contact model), worst
   roll-vs-hit difference **0.79 dB** (xylophone).
3. **Marimba roll build-up.** Low marimba bars ring for 3 s, so a roll piles up dozens of strokes with random
   phases, and their sum wanders like a random walk. F2 roll at 8 strokes/s: 1-s loudness std **3.63 dB**; an
   onset count of 21/s against 8/s nominal (the beating fooled it); roll-vs-hit 3.08 dB. Modelling the mallet
   contact (each stroke leaves 55 % of the ring's amplitude) gave std **0.92 dB** (G#4 1.01 -> 0.48, C7 0.20),
   stroke rate 8.2/s and roll-vs-hit 1.62 dB.
4. **Contact damping without thumps.** v1 of the contact model scaled the ring over 4 ms. That modulation put
   sidebands ±250 Hz around the note: in the D4 crescendo roll the energy below 200 Hz reached **-28..-65 dB**
   (median about -40 dB) re the roll, with visible streaks under the fundamental in the spectrogram. Spreading
   it over 40 % of the stroke interval gives **-43..-73 dB** (median -59.9 dB). Roll steadiness and rates are
   unchanged.
5. **Xylophone timbre with velocity.** The hard-mallet pp/ff takes are almost equally bright: at D6 the
   centroid went *down* from velocity 30 to 120 (ratio **0.97**; soft 1.03). Adding a velocity high shelf above
   2.5 x f0 (10 dB per unit d) gives an upper-partial share of **+9.2 dB** hard, +25.3 dB soft (centroid 1250 ->
   1443 Hz hard).
6. **Vibraphone mallets level-matched.** The first mallet trim (half the recorded difference at the shared
   "v2" layer) made the hard mallets **3.7 dB quieter** than the soft ones. The file names' v1/v2/v3 aren't one
   scale across mallets (soft v2 was recorded 7.4 dB louder than hard v2). Now both mallets are at -20 LUFS and
   the mallet changes the timbre only (centroid 877 vs 574 Hz).
7. **Speed and chords.** The resample cache (48 entries, cleared when full) thrashed on a 60 s marimba passage
   over the whole range: **41.4 s** to render. An LRU cache bounded by memory (512 MB) brings it to **6.0 s**.
   A 4-note xylophone chord at velocity 100 drove the limiter to 3.9 dB of gain reduction. Spreading the chord
   0-10 ms (was 0-6) and a 40 ms limiter release make it idle up to velocity 64; at velocity 110 it still takes
   5.2 dB (see below).
8. **Test fixes.** A plain HF-envelope onset detector counted soft marimba strokes up to 2x wrong in the low
   register. A spectral-flux detector counts F2 rolls at 6, 8 and 20 strokes/s and every xylophone case
   exactly. The round-robin test now isolates the second stroke by subtracting a render of the first alone.
   Before, the first stroke's ring made the second look 2.3 dB louder.

## Self-critique (I cannot listen: this is reasoned from measurements, spectrograms and acoustics)

* **One take per bar and dynamic.** Round robin is "the neighbouring bar, shifted" (up to 5.5 semitones), so
  repeated notes really differ (waveform correlation -0.79..0.30 between successive strokes, level within 0.54 dB). But a bar shifted
  by 5 semitones has its attack noise and decay shifted too. Nobody has judged whether that alternation sounds
  natural.
* **Xylophone chords at f/ff hit the safety limiter.** Short, peaky notes calibrated to -20 LUFS momentary have
  10-16 dB of crest, so four of them at velocity 110 peak above 0 dBFS. The limiter takes 5.2 dB (40 ms
  release). Single notes and mf chords are untouched. A mix would normally sit the xylophone lower, but the
  limiting may be audible as a dulled chord attack.
* **The roll models are inventions tuned by measurement.** The contact damping (0.75 / 0.55), the rates by
  register and the jitter aren't compared to real rolls: VCSL has no xylophone or marimba rolls. The measured
  textures are even (1-s std <= 0.92 dB) and the strokes are countable. Whether the marimba's low rolls breathe
  like a player's is not known.
* **"Roll = hit loudness" at the same velocity** is a musical choice (the player lightens each stroke), not a
  measurement.
* **The motor is synthesised.** It is amplitude modulation of the band below 2.2 x f0, depth 0.7. A real motor
  also changes the decay slightly and modulates the attack's radiation. There's no motor recording in either
  library to compare.
* **Bowed notes**: six bars, one dynamic, so velocity is level only. Shifts up to 4 semitones (F3 from A3). The
  1-s loudness wobble is up to 1.36 dB at A3 (the recorded bow pressure varies). The bow noise (broadband up to
  10 kHz in the spectrogram) is as recorded, at a level nobody has judged.
* **Vibraphone low end**: F3-G#3 come from the A3 bar, whose soft-v2 and hard takes have a strong third mode
  (a bright "clank" before the ring). That's consistent with the C4 bar's hard takes, so it's probably how this
  instrument sounds, but the fundamental of A3 rings 11-22 dB under its strike.
* **Hard xylophone around G4** (F4-A#4): the G4 bar has only its ff take (the pp file is misnamed), so the timbre
  changes with velocity only through the shelf.
* **Marimba layer coherence**: the med/loud takes of the C3 and G3 bars correlate at only 0.78-0.80 after
  alignment, so a crossfade there mixes two partly different strokes. The power normalisation keeps the level,
  but the timbre in between was not judged.

## Steel pan, hand chimes, wine glasses (added 2026-12-07)

Three more tuned percussion instruments in this folder, each in a module of its own (`mallets_pan.py`,
`mallets_chimes.py`, `mallets_glass.py`). Xylophone, marimba and vibraphone render exactly as before: 14 renders of
them were hashed before and after (identical), and their 246 test rows keep their values, the three render-speed
rows aside.

| id | articulations | sounding range | polyphony | tail | params |
| --- | --- | --- | --- | --- | --- |
| `steel_pan` | `hit`, `roll` | C4-B5 (60-83): the 24 recorded pads | 2 (two mallets) | 2.5 s | `rate` (rolls) |
| `hand_chimes` | `hit` (let ring), `sustain` (damped at the note's end) | C4-C7 (60-96) | 8 (a choir of ringers) | 8 s | `damp` |
| `wine_glasses` | `sustain` | A#4-G6 (70-91) | 4 (two hands, two fingers each) | 6 s | `waver`, `finger`, `attack`, `damp` |

Family `mallets` for all three, so the performance engine treats them like the vibraphone (the wine glasses are
rubbed, not struck: `sustain` is their only articulation). Velocity 1-127 changes level and colour on all three.
The same `(notes, seed)` gives identical output.

### What the sources hold (measured before anything was built)

**jSteelDrum v2** (Jeff Learman, public domain / Unlicense, key `jsteeldrum`): one hand-made tenor pan from Trinidad.
368 FLAC files, 16-bit, 44.1 kHz, stereo, 1.1-4.3 s long (median 1.9 s), starting within 0.7 ms of the stroke.

| layer | files | takes per pad | brightness (centroid of the first 0.25 s, median) | recorded loudness | first 60 ms against the take's pitch (median / largest) |
| --- | --- | --- | --- | --- | --- |
| 1 (softest) | 75 | 2-4 | 497 Hz | -7..-32 LUFS | -1 / +21 cents |
| 2 | 77 | 2-4 | 594 Hz | -8..-18 | 0 / +15 |
| 3 | 81 | 1-6 | 1016 Hz | -9..-15 | +4 / +34 |
| 3a (low octave only) | 42 | 3-4 | 1192 Hz | -10..-15 | +33 / +142 |
| 4 (hardest) | 93 | 3-6 | 1579 Hz | -9..-16 | +19 / +82 |

* **Notes**: 24 pads, C4 to B5, every semitone. A pad sounds the note of its name (no octave offset).
  The author left out the three innermost pads (C#6, D#6, F6) as "not musically very useful".
* **Dynamics**: five layers in the low octave, four in the high one (the author's SFZ holds layer 3 where 3a is
  missing, and so do we). The files are peak-normalised (layers 2-4 peak at 0 dBFS), so the recorded levels say
  nothing about dynamics: only the colour does (the centroid triples from layer 1 to 4). The soft layer of the
  high octave is the exception: it was recorded 20-30 dB lower, and its noise floor lies only 30-43 dB under the
  stroke, so its ring ends after 0.3-0.5 s.
* **Takes**: 1 to 6 per pad and layer, median 3. Inside one pad and layer they agree to 0.3 cents and 1.0 dB
  (medians).
* **Tuning**: -27..+22 cents per pad (soft strokes): C4 +12, C#4 -15, D4 +7, D#4 -2, E4 -14, F4 -9, F#4 -14, G4 -5,
  G#4 +7, A4 +1, A#4 -4, B4 +3, C5 -13, C#5 +4, D5 -6, D#5 +7, E5 +17, F5 +2, F#5 +17, G5 +13, G#5 +4, A5 -26,
  A#5 0, B5 -4.
* **A hard stroke starts sharp and settles** (last column): D4 in layer 3a is +72 cents in its first 60 ms, +26 at
  0.1 s and +5 at 0.6 s. That's the pan, not the recording.
* **Two pitches at once**: in 147 of the 368 takes a second component within 130 cents of the note stands less
  than 12 dB under it (B5: +15 cents, 0-8 dB under the note in every take; G5 -14 cents; C5 +24 cents). It is another pad
  ringing along that isn't in tune with this one: C5's second component sits where the C4 pad's octave is
  (C4 is +12 cents, C5 is -13). In 44 takes it is within 4 dB, and `core.analysis.measure_f0` then reads one
  or the other from take to take.
* **Ring**: short. Time to -20 dB 0.2-0.6 s; rendered T60 1.8 s (C4), 1.5 s (B4), 1.1 s (B5).
* **Noise**: the file ends are 49-69 dB under the peak (median per layer); above 4 kHz the tails are at -83 dBFS.
* **Stereo: the files are already left and right.** The pan was recorded with a mid/side pair (README of the
  library), so the brief expected mid and side in the two channels. Measured on all 368 files:
  * the two channels carry the same energy on the median (+0.6 dB), and **either one is the louder**: channel 0
    by up to 5.8 dB, channel 1 by up to 5.0 dB; channel 1 is the louder one for 9 of the 24 pads. A side
    microphone has its null on the pan: it would be the quieter one for every pad;
  * their correlation is **always positive** (0.43-1.00, median 0.87). The polarity of a side signal flips between
    sources left and right of the axis, so raw mid/side would give both signs;
  * the level difference per pad follows the pan's layout: around the circle of fifths (the layout of a tenor
    pan) it fits a sine of 1.55 dB with R² 0.64 in the low octave and 0.37 in the high one; around the chromatic
    circle, as a control, R² is 0.11 and 0.02;
  * the sum of the channels has 3.6-28 dB (median 10.6) more energy than their difference in every file;
  * the author's SFZ uses `width` (0 = mono), which only makes sense on left/right files.
  So nothing is decoded. Channel 0 is kept as left, as the files and the author's SFZ have it. G4, D4, A4 and E4
  lie on that side by 1.4-2.4 dB; G#4, A#4 and D#4 on the other by 0.7-1.9 dB. On a fourths-and-fifths pan those
  are the player's right and left: the image would be the listener's view, facing the player. That last step
  rests on the layout, which I could not check for this hand-made pan.

**VCSL Hand Chimes** (`Idiophones/Struck Idiophones/Hand Chimes`, CC0): 19 files `sus_<note>_r01_main.wav`, 24-bit,
44.1 kHz, stereo, 3.6-16.3 s. One stroke per chime: one dynamic, one take.

* **Notes**: every file sounds **one octave above its name** (as the xylophone, marimba and vibraphone files do).
  Sounding: C4 D4 E4 F#4 G#4 A#4 C5 D5 E5 F#5 G#5 **A5** C6 D6 E6 F#6 G#6 A#6 C7: a whole-tone series with A5
  where A#5 would be.
* **Tuning** (cents) and **ring** (T60 of the fundamental, fitted from 0.2 s until 35 dB down): C4 +14 / 29 s,
  D4 +12 / 19 s, E4 +7 / 28 s, F#4 +13 / 21 s, G#4 +2 / 14 s, A#4 +4 / 9.8 s, C5 +1 / 7.3 s, D5 0 / 12.5 s,
  E5 +3 / 5.5 s, F#5 +5 / 3.6 s, G#5 +3 / 10.9 s, A5 +1 / 18.7 s, C6 +1 / 5.2 s, D6 -2 / 9.1 s, E6 +4 / 4.5 s,
  F#6 +2 / 4.1 s, G#6 +4 / 3.4 s, A#6 +3 / 2.8 s, C7 -2 / 2.8 s. The ring is uneven from chime to chime.
* **Colour**: almost a pure tone. Nothing above the fundamental is stronger than -21.5 dB, and that only in the
  first half second (the tine's overtone near 5.9 x f0, and the clapper).
* **Level**: every file is normalised to a -15 dBFS peak, so loudness runs from -17 to -33 LUFS: it says how
  peaky a stroke is, not how loud.
* **Noise**: most files are gated to silence (-108 dBFS or lower at the end). The C4 file is cut 13 s into a
  29 s ring, 28 dB down.
* **Stereo**: each chime was held somewhere else. The second channel is 16 samples early to 9 late at the
  fundamental and 7.0 dB louder to 3.3 dB softer.
* **Two strokes that did not ring** (left out, `mallets_chimes.EXCLUDE`): A5 and D6. Below 1.6 x f0 their first
  20 ms are 9 and 12 dB louder than the ring that follows (the other 17: -17..+6 dB), the peak stands 19 and
  16 dB over the momentary loudness (the others: 2-11 dB), and a partial that isn't a harmonic (2.08 and
  1.85 x f0) stands 19 and 25 dB under the weak fundamental (the others have nothing above -21.5 dB).

**VCSL Wine Glasses** (`Idiophones/Friction Idiophones/Wine Glasses`, CC0): 16 files, 24-bit, 44.1 kHz, stereo. Four
glasses, each rubbed with a fast and a slow finger (8 sustains, 11.7-25.4 s) and the ring after the finger has
left (8 releases, 1.0-3.1 s).

| glass (file name) | sounds | wavering fast finger (peak to peak left / right, strongest rate) | slow finger | 2nd partial fast / slow | hiss | ring T60 | mono sum |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 (`D#4`) | 635.2 Hz = D#5 +36 cents | 25.6 / 20.5 dB, 5.0 Hz | 31.0 / 24.9 dB, 0.6 Hz | -30 / -38 dB | -42 / -37 dB | 4.2 s | -0.6 dB |
| 2 (`F#4`) | 737.3 Hz = F#5 -6 | 16.6 / 22.9 dB, 2.2 Hz | 26.0 / 28.5 dB, 0.5 Hz | -31 / -29 | -48 / -45 | 4.2 s | -2.7 |
| 3 (`A#4`) | 959.5 Hz = A#5 +50 | 19.6 / 19.3 dB, 4.6 Hz | 23.0 / 22.4 dB, 2.6 Hz | -40 / -40 | -36 / -38 | 1.7 s | -5.2 |
| 4 (`D5`) | 1177.4 Hz = D6 +4 | 13.9 / 18.4 dB, 5.3 Hz | 20.7 / 23.5 dB, 0.6 Hz | -39 / -46 | -47 / -49 | 1.5 s | -6.6 |

* **Notes**: four, one octave above their names and none in tune (glass 3 is exactly between A#5 and B5).
* **Dynamics**: two finger speeds. The fast finger is 5-11 dB louder, and its wavering is faster.
* **The tone is not steady.** The fundamental is a cluster of lines a few Hz apart (glass 1, fast: lines at 0,
  -1.0 and -4.9 Hz within 6 dB of each other) that beat: **15-33 dB peak to peak** at one microphone, 14-26 dB in
  the two channels' summed power. The glass's pattern of vibration turns with the finger past the microphone.
  The brief's "gentle wavering" is the pattern of this beating, not its depth.
* **Colour**: nearly a sine. The second partial is 29-46 dB down, the finger's hiss 36-49 dB down.
* **No beginning, no ping**: the fundamental is within 10 dB of its level 0-82 ms into every sustain file (they
  are cut out of a longer rub). Nobody struck a glass in these recordings, so there is no second articulation.
* **Ring** after the finger leaves (fast-finger releases): 14 dB/s for glasses 1 and 2, 35-40 dB/s for 3 and 4.
* **Stereo**: the two microphones are 35-146 degrees apart in phase at the fundamental. Their mono sum loses 0.6
  to 7.6 dB (last column: fast finger).
* **Level**: quiet. The fundamental is at -29..-47 dBFS.

### steel_pan

**`hit`**: one stroke; the pad rings out whatever the duration (T60 1.1-1.8 s), fitted into duration + 2.5 s.
**`roll`**: alternating strokes for the note's duration, as a steel band sustains a long note. `params.rate` =
strokes per second, both hands together (4..30; default 13 at C4 to 16 at B5). Crescendo rolls are written with
`expr`. A velocity-96 roll is as loud as a velocity-96 hit (worst difference 0.54 dB).

* **Every note has its own pad**: nothing is shifted, each take is only tuned (by up to 27 cents).
* **Velocity** crossfades the recorded layers (positions 21, 52, 76, 100 and 120 of 127: the centres of the
  author's own crossfades) and sets the level: 30 dB per unit of velocity/127 below velocity 96, 8 dB above.
* **Repeated notes** take the next recorded take of the pad and layer (3 x 4 takes repeat after 12 strokes).
* **Two mallets**: polyphony 2 over written durations. Write short durations for notes that only ring, and a
  chord as a double stop, as a quick arpeggio ("strum") or on two tracks. **Two rolled notes at once** share the
  hands: one clock, the strokes alternate between the notes, each note gets every second stroke (14.0 strokes
  per second counted for both together, 13.7 for one rolled note alone; the level is the same within 0.13 dB).
* **Cuts**: in 141 takes the second component (above) is lowered to 12 dB under the note by a zero-phase cut 1.3
  to 3 Hz wide (197 cuts, median depth 8.1 dB, 7 at the limit of 22 dB). Every take then has one pitch, and a
  gentle beat is left. Two takes (`SteelDrum_064__E4_4-3`, `SteelDrum_065__F4_4`) still have two pitches after
  their cuts (a glide through several Hz) and are left out.
* **Stereo** as recorded: single notes lie 1.7 dB right to 2.8 dB left (the pads' places), 0.3 dB left on average.

### hand_chimes

**`hit`**: let ring. The chime rings its natural decay, fitted into duration + 8 s (the last 3 s fade); write a
long duration for a long ring (C4 would ring 29 s). **`sustain`**: rings for the note's duration, then is damped
(T60 0.25 s; `params.damp` = the damper's T60 in seconds, e.g. `1.5` for a slow hand).

* **Which chime plays which note**: the 17 used chimes play their own notes. Every note in between is the chime
  below it, 0.86-1.00 semitones up (A5 too: the G#5 chime), with four exceptions around the two left-out takes:
  A#5 is the G#5 chime 1.97 up, B5 the C6 chime 1.01 down, D6 the C6 chime 1.99 up, D#6 the E6 chime 1.04 down.
* **Velocity**: one recorded dynamic, so the level law is ours (26 dB per unit below velocity 96, 6 above) and
  the colour is a shelf: everything above 2.5 x f0 (the clapper, the tine's overtone) moves by 18 dB per unit of
  velocity/127 against the fundamental, for the first 2.5 s. The fundamental itself doesn't change.
* **A repeated note** is the same chime struck again. The clapper takes the old ring down to 35 % over 30 ms
  before the new stroke adds to it (iteration 12).
* **Stereo**: the second channel is shifted by whole samples until the fundamental is in phase in both, and the
  channels are set to the same level: every chime sits in the centre.

### wine_glasses

**`sustain`**: the finger rubs for the note's duration. The tone sings in over 0.22 s (ff) to 0.5 s (pp), holds
with a gentle wavering for as long as the note lasts, and rings on when the finger leaves (T60 4.2 s at the
bottom, 1.5 s at the top).

* `params.waver` (0..1, default 0.2): the depth of the wavering. 0 = a still tone, 1 = about as deep as
  recorded. Every take's envelope is scaled to 24 dB peak to peak at 1, so the default is 4.8 dB per channel.
* `params.finger`: `"slow"` or `"fast"`. Default: slow below velocity 58, fast from there (a louder glass is a
  faster finger; its wavering is faster too).
* `params.attack`: seconds until the tone has sung in (0.03..3). `params.damp`: T60 in seconds of a glass stopped
  by the hand instead of left to ring.
* **How the tone is made** (`mallets_glass.py`): the recorded fundamental is a beating cluster with no single
  pitch, so it isn't played back. The fundamental is a sine at the exact pitch, the same in both channels, and
  its level follows the recorded fundamental's own envelope in each channel, scaled down to the wanted depth:
  the rate and shape of the wavering are the recording's. Everything else (overtones, the finger's hiss) is the
  recording with the fundamental taken out, at its recorded level against the tone. The beginning is ours (the
  files have none): the tone grows in, the hiss is there a little earlier.
* **Which glass plays which note** (the fundamental is exact at any pitch; this is how far the overtones, the
  hiss and the wavering rate are moved): glass 1 for A#4-E5 (-5.36..+0.64 semitones), glass 2 for F5-G#5
  (-0.94..+2.06), glass 3 for A5-C6 (-1.50..+1.50), glass 4 for C#6-G6 (-1.04..+4.96). The range is the notes
  within 5.5 semitones of a recorded glass (`SHIFT_MAX`, the folder's limit for a shifted bar).
* **A glass rubbed again** while it rings keeps swinging: one sine per pitch runs through the whole piece, and
  the finger takes the old ring over instead of adding to it.
* A note longer than the recording (12-25 s) runs round it with a 0.5 s crossfade (40 s: no clicks, steady to
  0.37 dB).

### Measurements (test_results.json: 214 rows for the three, all pass)

| | steel_pan | hand_chimes | wine_glasses |
| --- | --- | --- | --- |
| recorded tuning (corrected) | -27..+22 cents | -2.1..+13.7 cents | -11..+51 cents |
| pitch at every semitone (worst) | 0.42 cents (vel 96, all 12 strokes); 0.16 / 0.16 / 0.28 at vel 30 / 64 / 120 | 0.09 cents (vel 96 and 30) | 0.00 cents (both fingers; also at waver 1) |
| reference vel 96 (median of all semitones) | -20.21 LUFS | -20.18 LUFS | -19.74 LUFS |
| spread over the range, vel 96 | 1.11 dB (every stroke of every pad) | 0.03 dB | 0.23 dB (fast), 0.86 dB (slow, vel 40) |
| dynamics vel 30 -> 120 (battery) | 17.1 dB | 14.9 dB | 13.6 dB |
| colour vel 30 -> 120 (share above 1.6 x f0) | +16.3 / +8.2 / +11.1 dB (C4 / B4 / B5); centroid B4 575 -> 1489 Hz | +6.8 dB | +5.2 dB (overtones and hiss) |
| single note vel 127: peak | -4.13 dBFS (worst of every pad and take) | -5.01 dBFS (worst semitone) | -16.1 dBFS |
| loudest chord + stabs: peak / true peak | -4.63 / -4.63 (2 notes) | -1.50 / -1.49 (8 notes: the limiter takes 3.0 dB) | -6.07 / -6.06 (4 notes, limiter idle) |
| natural ring | T60 1.82 / 1.51 / 1.12 s (C4 / B4 / B5) | T60 26.6 / 7.4 / 5.1 / 2.8 s (C4 / C5 / C6 / C7; recorded 28.9 / 7.3 / 5.2 / 2.8) | T60 4.18 / 4.17 / 1.49 s (A#4 / F#5 / G6) after the finger leaves |
| stop | - | damper: 112 dB in 0.5 s (T60 0.25 s); `damp` 1.5: 27 dB | `damp` 0.3: 88 dB in 0.5 s; the hiss is 49 dB down |
| long notes | roll 8 s: 1 s loudness std 0.46 / 0.25 / 0.54 dB; 13.0 / 14.5 / 16.2 strokes per second (nominal 13.0 / 14.4 / 16.0) | - | 40 s: std 0.37 / 0.31 dB, 0 clicks |
| crescendo | roll, expr 0.15 -> 1: +15.6 dB, largest dip 0.00 dB, centroid 514 -> 1412 Hz | - | swell, expr 0.1 -> 1: +12.5 dB, largest dip 0.54 dB |
| wavering | - | - | 4.5-5.2 dB peak to peak per channel, 4.0-4.7 dB in mono (default); 0.01 dB at waver 0; 20.9 dB at waver 1; rate 3.93 / 4.35 / 1.71 Hz (recorded 3.75 / 4.18 / 1.32) |
| attack | - | - | 0.16 s (vel 110) / 0.32 s (vel 40) to -3 dB of the held level |
| repeated note | another take: waveform correlation 0.85, level within 0.57 dB | 8 strokes: loudness within 2.15 dB | rubbed again: -2.3 / +0.0 dB through the join |
| mono sum against the channels' power | (as recorded) | -0.83 dB at worst | -0.02 dB |
| left minus right per note | -1.7..+2.8 dB (the pads' places), mean +0.28 | 0.06 dB at worst | 0.40 dB at worst |
| 60 s dense passage: render time | 1.4 s (768 notes) | 0.9 s (768 damped notes; 10 s if all are left to ring) | 4.0 s (120 notes with their rings) |

**Velocity to loudness** (momentary-max LUFS of one 2 s note, dry; steel pan: the mean of four round-robin
strokes). Every row rises; in steps of 3 velocities from 4 to 127 the smallest step is +0.15 dB (steel pan B4),
+0.15 dB (hand chimes F#5) and +0.14 dB (wine glasses G#5).

| velocity | 16 | 32 | 48 | 64 | 80 | 96 | 112 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| steel_pan C4 | -39.4 | -35.5 | -31.6 | -27.7 | -23.9 | -20.4 | -19.6 | -18.4 |
| steel_pan B4 | -39.2 | -35.2 | -31.3 | -27.6 | -23.9 | -20.3 | -19.1 | -18.2 |
| steel_pan B5 | -39.3 | -35.6 | -31.7 | -27.8 | -23.8 | -20.5 | -19.7 | -18.6 |
| hand_chimes C4 | -37.3 | -33.9 | -30.5 | -27.0 | -23.5 | -20.5 | -19.4 | -18.4 |
| hand_chimes F#5 | -37.1 | -33.7 | -30.3 | -26.9 | -23.4 | -20.5 | -19.6 | -18.8 |
| hand_chimes C7 | -37.1 | -33.7 | -30.3 | -26.9 | -23.4 | -20.5 | -19.6 | -18.8 |
| wine_glasses A#4 | -35.7 | -32.7 | -29.6 | -26.2 | -23.1 | -20.1 | -19.4 | -18.6 |
| wine_glasses G#5 | -35.0 | -32.0 | -28.9 | -26.0 | -23.0 | -20.0 | -19.2 | -18.5 |
| wine_glasses G6 | -34.9 | -31.8 | -28.8 | -26.2 | -23.2 | -20.1 | -19.4 | -18.7 |

(The rows sit 0.1-0.5 dB under the reference because a single render with one seed carries one draw of the
stroke-to-stroke variation; the calibration is made without it.)

Auditions (`audition/<id>_v1.png/.json`; dry numbers): steel_pan 45 s, LUFS-I -22.2, peak -5.2 dBFS; hand_chimes
52 s, -21.2, -4.7 dBFS; wine_glasses 81 s, -21.4, -8.6 dBFS. All have 0 clicks and 0 dB limiter gain reduction.
Each has a scale, three dynamics (p, mf, ff), chords (steel pan: double stops, a strum, rolled thirds; chimes: let
ring, rung upwards, damped; glasses: three and four glasses), a crescendo (rising strokes and a crescendo roll; a
swell) and the tune (the leitmotif); the glasses also show waver 0, default and 1.

### Iterations for the three (before -> after, measured)

9. **Steel pan: one pitch per take.** Tuned by measurement like the bars, **57 of 348** note-and-take
   combinations missed 5 cents at velocity 96 (C#4 read +65 cents, A4 +19, every note made from the B5 pad +15),
   127 of 2784 over eight velocities: `measure_f0` read the second component instead of the note. Leaving out
   the 24 worst takes did not cure it. The cuts (above) lowered the count of takes with a second component
   within 4 dB from **44 to 2**, and the misses to **8 of 2304**.
10. **Steel pan: range.** The first version reached E6 (the usual top of a tenor pan) with the B5 pad shifted up
   1-5 semitones, as the author's SFZ does. All five notes read +15.5 cents on half their takes (48 misses at
   velocity 80): the shift moves `measure_f0`'s window onto B5's second component. The range is now the 24
   recorded pads.
11. **Steel pan: crossfades that cancelled the note.** The last 8 misses were all pairs of takes that hardly
   correlate (0.31, 0.06, -0.09, -0.04). The takes of one pad are up to 20 cents apart before tuning, and I had
   aligned and correlated them at their recorded pitch: within 0.4 s they drift 0.8 of a cycle apart, so a
   crossfade could cancel the note and leave what rings beside it. Aligned by the phase of the note AFTER
   tuning (delays only, up to 3.1 ms) and correlated as played: **0 misses of 2304**, worst 0.42 cents, and the
   takes of one note now differ by 1.11 dB at most (1.95 dB before).
12. **Hand chimes: a repeated note.** The same recording struck again adds to its own ring with whatever phase
   the timing gives: 8 strokes on C5 came out **6.4 dB** apart in loudness (median of 18 cases, worst 7.5 dB),
   cancelling or doubling. With the clapper taking the old ring down to 35 % over 30 ms: **2.1 dB** (worst 2.7).
13. **Hand chimes: velocity did not change the colour.** The first shelf used a causal filter. Its 75 degrees of
   phase at 3 x f0 left that partial almost untouched: the share above 1.6 x f0 rose by **+2.0 dB** from
   velocity 30 to 120 (limit +3). Zero-phase band, 18 instead of 14 dB per unit: **+6.8 dB**. Also from this
   round: the two channels of each chime aligned and centred (mono sum -1.38 dB -> -0.83 dB at worst, median
   -0.42 -> -0.06; left minus right -7.0..+3.3 dB -> within 0.06 dB), and the shelf made cheap (the band above
   2.5 x f0 is filtered once per pitch and kept for 2.5 s, instead of filtering every 8 s stroke): 768 let-ring
   notes took 17 s, now 10 s.
14. **Wine glasses: from playback to a rebuilt fundamental.** Played as recorded, a glass wavers 15-33 dB, has no
   single pitch (lines 13 cents apart within 2 dB) and loses up to 7.6 dB in mono. Rebuilt: 4.0-5.2 dB of
   wavering at the recorded rate, 0.00 cents, -0.02 dB in mono.
15. **Wine glasses: a glass rubbed again.** With one sine per pitch the new note added to the old ring: the
   fundamental rose **+4.5 dB** over the held level at the join. A rubbed glass is as loud as the finger makes
   it, so the finger now takes the ring over during its attack: **-2.3 / +0.0 dB** through the join.
16. **Speed, headroom, the top of the scale.** Wine glasses: every gain was computed per sample over the whole
   6 s ring; at control rate, and with the hiss rendered only while it sounds, a 60 s passage went from 25 s to
   6 s with identical numbers. Steel pan: 3 of 144 hard strokes peaked above -3 dBFS at velocity 127 (worst
   -2.60); ten takes whose peak stands more than 14 dB over their loudness are now played up to 1.6 dB softer:
   worst -4.13 dBFS. Steel pan and chimes: with the folder's clamp at velocity/127 = 1, velocities 124 and 127
   came out equally loud when the stroke variation was positive (step 0.000 dB); the law is open to 1.06 there.
17. **Test fixes.** The stroke detector's margin (2 dB over the running median) missed the steel pan takes with a
   soft attack: 8.5 strokes per second counted on B4 for 14.4 played. With 0.8 dB it finds every stroke (13.0 /
   14.5 / 16.2 for 13.0 / 14.4 / 16.0); the bars keep 2 dB. The double-stop roll's two notes each had their own
   clock and drifted into each other (9.7 strokes per second counted of 13.5): one clock now, 14.0. The chimes'
   ring was fitted over a fixed 1-6 s, past the end of the short chimes (C6: 2.3 s read for 5.2); now from 0.2 s
   until 35 dB down, as the calibration does (5.1 s). The "hiss stops" check let the ringing fundamental through
   its filter (-10.5 dB read); with a steeper one, -49 dB.

### Self-critique of the three (I cannot listen: reasoned from measurements and spectrograms)

**Steel pan**
* **The cuts change the instrument.** Lowering the second component in 141 takes makes this pan cleaner than it
  is: less of the shimmer between pads that are not in tune with each other. I did it because no single tuning
  fits a take with two pitches, and tuning each pad apart breaks the pan's own relations anyway. Nobody has
  heard whether 12 dB is the right depth. `KEEP_DB` in `mallets_pan.py` sets it; `mallets_calibrate.py steel_pan`
  (4 minutes) applies a new value.
* **Hard strokes still bend.** A take is tuned by its pitch between 30 and 600 ms, so the loud part of the stroke
  sits on the note: a hard stroke on D4 starts about 50 cents sharp and ends about 15 cents flat. Layers 3a and
  4 start 33 and 19 cents above their own tuning in the median, 142 and 82 at most. That is how this pan answers
  a hard stroke; whether it reads as lively or as out of tune was not judged.
* **Only two octaves.** C4 to B5 is this pan, not the usual tenor range to E6.
* **Take pairs correlate poorly** (median 0.51; 279 of 945 pairs under 0.2): a velocity between two layers mixes
  two strokes whose overtones are unrelated. The level is kept (constant power), the note adds in phase, but the
  colour between layers was not judged.
* **The soft layer of the high octave is short**: its ring is cut where it meets the noise (0.3-0.5 s).
* **Rolls**: the contact damping (0.7), the rate by register and the hands' timing are inventions, as for the
  bars; the library has no rolls. Below the fundamental a roll carries -33..-52 dB of its energy (a single
  stroke -41..-80 dB): part of it is lower pads ringing along, part the damping's modulation.
* **Left and right**: which side is which could not be verified (above).

**Hand chimes**
* **One take, one dynamic.** Soft and loud are the same stroke at another level, with more or less clapper. A real
  chime struck harder also rings differently; nothing recorded tells how.
* **The repeated-note model is an invention** (35 % left, 30 ms). It keeps 8 strokes within 2.1 dB instead of
  6.4 dB. A real clapper on a ringing tine does something in between; not judged.
* **The ring is uneven**: F#5 rings 3.6 s, G#5 beside it 10.9 s. That's what was recorded.
* **A let-ring note ends after its duration + 8 s** however long the chime would ring (C4: 29 s).
* **A5, A#5 and D6 are neighbours shifted up to 2 semitones**, because their own takes did not ring.
* **Eight notes at once reach the limiter**: 0.4 dB of gain reduction at velocity 96, 1.5 dB at 110, 3.0 dB at
  127. Eight pure tones at the reference level add up to a peak of -1.7 dBFS. Four notes at velocity 110 don't.

**Wine glasses**
* **The fundamental is synthesis shaped by the recording, not the recording.** It is a pure sine: the cluster of
  lines that made the recorded tone restless is gone, and with it whatever made it sound like glass rather than
  like a sine with a hiss. The overtones and the hiss are real, 29-49 dB under the tone. Nobody has heard
  whether that is enough.
* **The attack is invented** (0.22-0.5 s, a raised cosine to the power 1.5): the files have no beginning.
* **"Gentle" is my number.** The default leaves 4-5 dB of a wavering recorded at 15-33 dB. `params.waver` goes
  back up to about the recorded depth; at 1 the pitch still reads 0.00 cents.
* **Four glasses, two of them 50 and 36 cents off.** 22 notes come from them, up to 5.4 semitones away. The
  range stops there because nobody can judge how a glass sounds further from its recording. The fundamental is
  exact at any pitch, so a wider range (C4-C7) is one constant (`SHIFT_MAX`) and `mallets_calibrate.py
  wine_glasses` away, if the owner likes the extremes.
* **The slow-finger takes are noisier** (hiss up to -37 dB) and are the ones soft notes use.
* **Clicks in the hiss**: the recorded hiss has a few short ticks of the finger; they are kept (the click test
  finds none in the dry audition, the spectrogram shows them faintly).
* **No "ping"**: the recordings contain no struck glass.

### For the lead

* `music/tools/dynamic_tables.json`, `music/perform/instruments.json`, `music/perform/response.json` and
  `CREDITS.md` are not touched. `CREDITS.md` already credits jSteelDrum v2 and VCSL; it names hand chimes, not the
  wine glasses.
* **Suggested seats** (`music/mix/stream_config.json` format; none of the three is in CONTRACT section 6):

  | id | pan | width | send | stage | hpf | stem | why |
  | --- | --- | --- | --- | --- | --- | --- | --- |
  | `steel_pan` | +0.15 | 0.6 | -10 | -14 | [200, 2] | perc | a solo colour near the front; its own image already moves 4.5 dB between pads, so not too wide |
  | `hand_chimes` | -0.35 | 0.8 | -7 | -16 | [200, 2] | synth (with the bells) or perc | like celesta and glockenspiel; they carry a hall well |
  | `wine_glasses` | -0.10 | 0.8 | -7 | -16 | [300, 2] | synth or keys | the two channels waver apart from each other, so the image breathes at full width |

* **Visual kind for the app**: `steel_pan` -> `mallets` (struck, rings on); `hand_chimes` -> `chimes`;
  `wine_glasses` -> `glow` (it sounds for as long as it is rubbed). App family `percussion` for the pan and the
  chimes, as for the other mallets; the wine glasses fit `bells` or `percussion`.
* **Composing**: steel pan polyphony is 2 (hits ring whatever their duration: write them short); wine glasses
  need 0.2-0.5 s to speak, so nothing faster than about a quarter note at 96 BPM; a let-ring chime is `hit`, a
  notated (damped) one `sustain`.
* **Memory**: each instrument keeps what it has played: the steel pan 190 MB if a piece uses every take, the
  chimes 130 MB for all 37 notes, the glasses about 20 MB per recording in use (8 at most).

## Files

| file | what |
| --- | --- |
| `instrument.py` | `INSTRUMENTS = {"xylophone", "marimba", "vibraphone", "steel_pan", "hand_chimes", "wine_glasses"}` |
| `mallets_player.py` | the instruments (struck loop, rolls, damper, motor, bowed) |
| `mallets_takes.py` | inventory, exclusions, preprocessing, alignment, per-take measurement |
| `mallets_common.py` | damper, end fit, safety limiter, calibration I/O (copied from tower_bells_common) |
| `mallets_pan.py` | steel pan: takes, cuts, tuning, alignment, the instrument, its calibration |
| `mallets_chimes.py` | hand chimes: takes, exclusions, channel alignment, the instrument, its calibration |
| `mallets_glass.py` | wine glasses: the takes taken apart (envelope, hiss), the instrument, its calibration |
| `mallets_calibrate.py` | writes `calibration.json` (takes, dyn, trims; one section per added id) |
| `mallets_audition.py`, `make_audition.py` | the auditions |
| `test_mallets.py`, `test_results.json` | the tests and their last results |
| `calibration.json` | per-take tuning, loudness, alignment, correlations; velocity-law slopes; trims; sections `steel_pan` (cuts, shifts, pairs), `hand_chimes`, `wine_glasses` (wavering, ring) |
