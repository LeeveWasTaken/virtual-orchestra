# rhythm_bass: electric bass (fingers, pick) and upright bass

The rhythm section's basses, sampled from two CC0 libraries by Karoryfer Samples: a black five-string hollowbody
played with the fingers, a blue five-string solidbody played with a pick, and a 1958 double bass plucked (jazz
pizzicato) and bowed. This folder does not replace `basses` (the orchestra's double-bass section).

**A bass sounds an octave below its written part.** Every pitch here is the SOUNDING pitch (B0 = MIDI 23 =
30.9 Hz). A part read from notation is transposed down 12 semitones before it reaches these instruments.

```
python music/vo.py test rhythm_bass                                  # 403 checks, exit 0 = pass (1.5-2.5 min, 2 processes)
python music/instruments/rhythm_bass/test_rhythm_bass.py bass_upright    # one id
python music/instruments/rhythm_bass/make_audition.py                # audition/<id>_v<N>.wav/_dry.wav/.png/.json
python music/instruments/rhythm_bass/rhythm_bass_calibrate.py        # re-measure calibration.json (about 4 min, 2 processes)
```

| id | articulations | sounding range | polyphony | tail |
| --- | --- | --- | --- | --- |
| `bass_electric` (fingers) | `sustain`, `legato`, `staccato`, `ghost` | B0-E4 (23-64) | 2 | 2 s |
| `bass_electric_pick` | `sustain`, `legato`, `staccato`, `ghost` | B0-D#4 (23-63) | 2 | 2 s |
| `bass_upright` | `pizzicato`, `ghost` A0-D4 (21-62); `sustain`, `legato` (bowed) C1-A#4 (24-70) | see left | 2 | 2 s |

Family `strings`. Polyphony 2 is for double stops; a bass line is one note at a time. The same `(notes, seed)`
gives identical output. The output is dry and mono in both channels (the recordings are mono).

## Playing

**The line.** A plucked note (`sustain` on the electric basses, `pizzicato` on the upright) rings for its
duration. What ends it:
* **the next note of the line**: a note that begins up to 45 ms after the note-off (or up to 30 ms before it)
  takes the string over. No gap, no release sound. So eighth notes written at 95 % of their length are played
  through, as a bassist plays them;
* **a rest**: the note is stopped at its note-off (below);
* a note that begins while another is still held is a **double stop**: both ring.
Whatever still sounds of earlier notes (a release, a staccato or ghost note) is damped when the next note of
the line begins.

**The stop** (`bass_electric`): the recorded stop of that very note (168 release samples, four per note),
brought to the level the string still has and started where its waveform lines up with the ringing note (so the
note-off can be up to one period late: 32 ms at B0, 8 ms at B2). `params.release` scales it (0..2, default 1;
`0` or `False` = a plain damping, T60 0.10 s); the instrument option `release=0.0` does the same for every note.
The other two ids have no release recordings: a hand damping the string (T60 0.10 s, upright 0.16 s).

**`legato`** (electric basses; `params.legato` on any plucked note, so also on an upright `pizzicato`): a note
that takes over from the previous note of the line is **hammered on**: no pluck (the take starts 45 ms or 1.5
periods after its attack), 30 ms crossfade, 2.5 dB lower. A legato note with nothing before it is plucked.

**`staccato`**: short whatever the written duration. `bass_electric`: the recorded staccato takes (the hands
stop the string, about 0.2-0.3 s). `bass_electric_pick`: made from the ringing takes, stopped after 85 ms (not
recorded for this bass).

**`ghost`**: a dead note. `bass_electric`: the recorded ghost notes (two dynamics, four takes each; 13 dB
quieter than a ringing note at the same velocity, as recorded; their peak only 5 dB lower). The other two ids:
made from the plucked takes (the left hand lies on the string: low-passed at 7 x f0, gone in 0.1 s). Not recorded.

**Velocity** sets the loudness, and the timbre and hardness of the attack (below). `expr` on a plucked note is
read at its start only (a pluck cannot swell).

**Bowed notes** (`bass_upright` `sustain`, `legato`): velocity x `expr` moves level and timbre along the note
(swells are written with `expr`). Detached notes change the bow (down, up, down ...); a `legato` note that takes
over from a bowed note is slurred (same bow, no attack, 70-90 ms crossfade). `params.bow` = `"down"` / `"up"`
forces a direction. Notes longer than the recorded stroke (2-8 s) are looped in its steady part. A bowed note
speaks in 0.2-0.4 s: start it early.

`params.take` (an integer) forces the alternate take (tests and calibration). Options: `humanize=False` (no
per-note variation, takes in rotation), `limiter=False`, `release=<0..2>`.

Writing tips: write the line legato (full lengths) and use rests and `staccato` for articulation, ghost notes at
velocity 70-100 between the real notes. Walking lines on the upright: quarter notes at full length. The lowest
fifth of each instrument (B0-E1) is very dark; the pick bass cuts through best.

## What each source holds (measured on every file)

Both libraries are **mono, 24-bit, 44.1 kHz**. 2,230 of their 2,744 files are used.

### `black_blue_basses`: Karoryfer Black And Blue Basses 1.002 (CC0), 2,208 files

| | black hollowbody, fingers, neck pickup | blue solidbody, pick, bridge pickup |
| --- | --- | --- |
| notes | 42, chromatic, **B0-E4 sounding** (files named an octave higher: `b1`..`e5`) | 41, chromatic, **B0-D#4** |
| plucked takes | 672: p, mp, mf, f x 4 takes | 492: f x 4 takes, ff x 8 takes |
| recorded loudness of the layers (median, re the loudest) | -9.3 / -5.5 / -1.2 / 0 dB | -1.9 / 0 dB |
| peak over loudness (crest) | 8.5 / 8.8 / 9.5 / 10.9 dB: the attack gets harder | 8.5 / 10.8 dB |
| what changes between layers (band of partials, median) | p -> mp: under 1 dB anywhere. mp -> mf: +11..15 dB above the 12th partial. mf -> f: +8..13 dB above the 6th | f -> ff: +5..7 dB above the 12th partial |
| other takes | staccato 168 (1 x 4), ghost 336 (p, f x 4), release 168 (1 x 4) | none |
| tuning as recorded | +16 .. -23 cents: flat up the neck (about 0 at the nut, -20 at the 21st fret); staccato -39..+19 | +25 (C1) .. -21 cents |
| ring | -4..-7 dB after 1 s, -7..-11 dB after 2 s, then 1.5 (low) to 4 (high) dB per second | -6..-8 dB after 1 s, -9..-11 dB after 2 s, then the same |

* **Every sustained file is exactly 5.0 s and is faded out by the library from about 3.4 s after the pluck**
  (the decay goes from 2-4 dB/s to 27 dB/s): the recordings carry **3.4 s of natural ring**.
* Each file starts with about 20 ms of the finger or pick settling on the string before the pluck (-51..-58
  dBFS): kept, and the pluck itself is put on the note's start.
* Noise: the tails of decayed notes sit at -66..-73 dBFS, almost all of it below 40 Hz; no mains hum line; hiss
  above 1.3 kHz about -105 dBFS. DC under 1e-4 (release samples up to 6.5e-4, removed).
* Subsonics: plucked notes have -46..-54 dB below 20 Hz; ghost notes -16 dB, staccato -28 dB, release samples
  -7 dB (the thump of the stop): those three are high-passed at 0.7 x f0 (25..80 Hz).
* The finger bass's **E1 has a weak fundamental** (-14..-20 dB under its strongest low partial in every take:
  the fifth fret of the B string). Its neighbours have 0..-5 dB. Left as recorded.
* The staccato takes of one fret are almost one sound (E2: waveform correlation 0.99 over their first 150 ms).

**Held back**: `btb` / `btb_extra` (204 files: plucked behind the bridge, an effect) and the blue bass's
`fake_det` / `fake_ntp` (168 files, E0-A#0 from a B string tuned down a fifth or lowered digitally: 20.6 Hz
fundamentals, 27-39 cents sharp when detuned). The five-strings therefore end at B0.

### `meatbass`: Karoryfer Meatbass 1.001 (CC0), 536 files

A 1958 Otto Rubner double bass in **fifths tuning (C1 G1 D2 A2)**, Spirocore strings.

| | pizzicato | arco |
| --- | --- | --- |
| notes | 14, a minor third apart, **A0-C4 as named** | 17, a minor third apart, A0-A4 |
| takes | 224: 4 layers x **4** takes (the brief said five: the five-take files are the percussive noises) | 170: 5 layers x down bow, up bow |
| recorded loudness of the layers | -8.6 / -4.2 / -1.7 / 0 dB | -12.2 / -8.8 / -5.3 / -2.9 / 0 dB |
| what changes between layers | +3..5 dB per layer above the 3rd partial | +4..6 dB in all from softest to loudest |
| tuning as recorded | -47 .. +33 cents (the open C string about 30 flat; takes of one note up to 18 apart) | -33 .. +45 |
| length | 2.5 s (top) to 5.0 s (bottom): -17..-21 dB after 1 s, -34..-37 dB after 2 s | strokes of 2.1-8.2 s; the louder, the shorter (loudest: 1.5 s of steady tone) |

* **A0** (below the open C string) was recorded with the string tuned down. Plucked it is usable (partials in
  tune, fundamental 22 dB down). Bowed loudly it goes 17-47 cents sharp and drifts: the bowed range starts at C1.
* The fundamental of a plucked note is pulled 5-30 cents away from its partials by the body (C2 soft:
  fundamental -35 cents, partials -6): see Pitch.
* Inside one bow stroke the pitch drifts **6.3 cents in the median (up to 36.5)** and the level wanders 4.2 dB
  (up to 9.1).
* The low notes ring on at about -45 dB re the pluck for seconds (the open strings ring with them).
* **Four takes are clipped**: the loudest D#1 pizzicato takes sit at full scale for 5 to 39 samples at the peak
  of the pluck. Three are repaired (below); the fourth has runs of two samples only.
* Noise: files end at -72..-79 dBFS. DC under 5e-5.

**Held back**: `arco_looped` (102 files: the arco files cut at a loop point) and `perc1`..`perc8` (40 files,
"percussive noises": thumps with their energy at 64-205 Hz, `perc8` clipped in all five takes; nobody here can
say by ear what each is, so none is mapped).

## What is stretched, and by how much

| | |
| --- | --- |
| electric basses | **nothing**: every note has its own takes. Each take is resampled by its tuning error only (up to 25 cents; staccato up to 39). Staccato and ghost notes also draw on the takes of the frets one semitone above and below (for variety). |
| upright, plucked | each recorded note serves itself and the semitone on either side (5.9 %). A#0 = A0 + 1, B0 = C1 - 1. The top: C#4 = C4 + 1, **D4 = C4 + 2** (12 %). |
| upright, bowed | the same, C1 to A#4 (= A4 + 1). |
| long notes | electric: past 3.3 s the natural ring before the library's fade is repeated (1.2 s, phase-matched, each pass lower by the decay the note shows). Bowed: the steady part of the stroke is looped (1.5-4.8 s). Plucked upright: nothing is added, the recording rings out. |

## How it works (short)

**Preparation** (`rhythm_bass_prep.py`, cached mono in `<cache>/rhythm_bass/`, 1.6 GB when every take has been
touched; the key holds the sha1 of that module, so the cache follows the code): flat tops at full scale are
repaired (cubic through the samples on both sides: 68 samples in three takes), 48 kHz, a causal third-order
high-pass at half the fundamental (a zero-phase filter would ring before the pluck), the onset put at a fixed
place (20 ms in for the electric basses), ends faded.

**Calibration** (`rhythm_bass_calibrate.py` -> `calibration.json`): per take its tuning, loudness, peak, the
power in seven octave bands of its partials; per note the band differences between neighbouring recorded
dynamics; for bowed takes the loop region and an intonation track; for staccato takes the short-note tuning.

**One note is one take.** Two recordings of one string beat against each other like two basses in unison, so
layers are never crossfaded. Instead:
* **the take**: the recorded dynamic nearest to d = velocity/127 (in the middle half between two layers the
  choice is random, weighted by nearness), and among its alternates one that was not one of the last two on that
  note;
* **the timbre morph**: a cascade of peaking filters on the octaves of the note's partials moves the take to
  where d sits between the two recorded dynamics (and 60 % of the way from the take's own spectrum to its
  layer's mean). The result is measured on the note's first 0.4 s and corrected once. Below the softest layer
  the trend continues at 60 % (pick: 100 %, it has only f and ff), above the loudest at 50 %;
* **the level**: the note is brought to the loudness the velocity law asks for, measured on the note itself
  (momentary max of its first 0.8 s). Loudness therefore never steps down with velocity and every pitch sits
  on the reference.

**Velocity law** (dB re velocity 96, straight lines between): d = 0: -21.5, 0.30: -12.5, 0.50: -6.5, 0.70: -1.2,
0.756 (velocity 96): 0, 0.92: +2.0, 1.0: +2.5. It is **wider than the recordings**: between the positions of the
softest and the loudest finger layer (0.30, 0.92) the law gives 14.5 dB, the player gave 9.3. Bowed: -30 / -17.5
/ -11.5 / -6.0 / 0 / +2.8 / +3.3 at d = 0 / 0.20 / 0.38 / 0.56 / 0.756 / 0.92 / 1 (20.3 dB against 12.2 recorded).

**Per-note variation** (`humanize`): d x exp(N(0, 0.02)), level N(0, 0.3 dB); upright: one of five intonations
(0, +-0.6, +-1.2 cents).

**Upright peak guard**: a plucked zone whose loudest takes have more than 12 dB of crest is turned down by the
excess at every velocity (D#1 -1.6, F#2 -2.3, C3 -0.6, D#3 -0.2, F#3 -1.6, A3 -1.5, C4 -4.0 dB). Short high notes measure
quiet for their peak; without it D4 peaked at -1.8 dBFS at velocity 127.

**Bowed takes** are flattened before use: read along their intonation track (4-point Hermite), and 80 % of
their slow level change taken out. Timbre along a swell: two morphs of the same take (the softest and the
loudest moment of the note) at one loudness, blended along d(t); the level follows the law along d(t).

**Safety limiter** at -1.5 dBFS: idle in every test (an fff double stop peaks at -3.3 dBFS).

## Pitch: how it is judged

`core.analysis.measure_f0` gives two readings: the fundamental's error, and the error of partials 2-4. The rule
(`rhythm_bass_takes.tuning_cents`, used by the calibration and by the tests):

* **Electric basses**: the two agree within 6 cents (string stiffness). The mean of both when the fundamental
  is within 12 dB of the strongest low partial, else partials 2-4 alone (E1 on the finger bass: the weak
  fundamental's peak reads +22 cents in every soft take while the partials read -1). The tests also require
  each reading alone within 5 cents wherever the fundamental is strong (worst 4.2).
* **Upright, plucked**: partials 2-4 below D3, the fundamental from D3 up. The fundamental mode couples to the
  body and is pulled 5-30 cents from the partials; the ear follows partials 3-5 of a low tone. This is the
  exception the orchestra's `basses` folder argues, with the same boundary. Checked on the first 0.6 s.
* **Upright, bowed**: a bowed string is periodic; the mean of both readings.
* **Staccato**: a 0.2 s note at 31 Hz is six periods. Partials 2-4 lie where the note's own spectral width is
  80-140 cents: they read +17 to +97 cents on the four B0 takes. `short_estimate` uses the partials between
  150 Hz and 1.2 kHz instead. Stiff strings make those sharp, so the number is compared with what the RINGING
  takes of the same fret read with it (+0.7..+8.0 cents). **Control**: 84 ringing takes given the envelope of a
  staccato take read within -0.31..+0.34 cents of themselves (worst 0.73). By this measure the staccato takes
  are 3.1 cents flat of the ringing ones in the median (5 %: -11.6, 95 %: +6.9), each tuned on its own.

## Measurements (test_results.json: 403 checks, 0 failures)

| | `bass_electric` | `bass_electric_pick` | `bass_upright` |
| --- | --- | --- | --- |
| pitch, every semitone, three dynamics, takes in rotation (worst) | 1.8 cents (168 notes) | 1.8 cents (304 notes, all eight ff takes) | plucked 3.6 (168), bowed 2.1 (188) |
| pitch, staccato, every semitone, every take (worst) | 1.6 cents | 3.8 cents (re the same take ringing) | - |
| pitch in the first 0.6 s of a hard pluck (worst) | 5.6 cents | 2.9 cents | - |
| reference, velocity 96 (median of every semitone) | -19.9 LUFS | -19.9 LUFS | plucked -20.2, bowed -20.0 |
| spread over every semitone, velocity 96 | 0.3 dB | 0.3 dB | plucked 4.0 dB (the peak guard), bowed 0.8 dB |
| dynamics velocity 30 -> 120 | 16.6 dB | 16.6 dB | plucked 16.5, bowed 19.2 dB |
| smallest loudness step over 16 velocities | +0.33 dB | +0.34 dB | +0.34 dB (bowed +0.35) |
| upper partials, loudest vs softest (B0 / A1 / A2 / A3; upright C1 ...) | +7 / +12 / +22 / +16 dB (above 6 x f0) | +6 / +11 / +18 / +19 dB (above 12 x f0) | +2 / +7 / +13 / +12 dB (above 4 x f0) |
| largest brightness step between two of 16 velocities | 4.8 dB | 4.5 dB | 7.2 dB |
| attack hardness (peak over loudness), velocity 40 -> 120 | +0.8 / +1.6 / +2.7 / +4.4 dB | -0.3 / +2.3 / +4.0 / +2.4 dB | +0.6 / -0.2 / +1.8 / +2.2 dB |
| peak, velocity 127, every semitone (worst) | -4.7 dBFS | -4.9 dBFS | plucked -4.3, bowed -9.5 dBFS |
| fff double stop: peak (limiter) | -3.6 dBFS (0 dB) | -3.9 dBFS (0 dB) | -3.3 dBFS (0 dB) |
| stopped note: 0.25 s after the note-off | 50 dB down (recorded stop; 60 dB in 0.40 s) | silent (damped) | silent (damped) |
| the next note takes over: gap / what is left of the old note | 0.0 dB / nothing | 0.0 dB / nothing | 0.0 dB / nothing |
| repeated eighths (32): takes used; a take again within three notes | 8 (two layers); 0 | 12; 0 | 8; 0 |
| ... consecutive notes, waveform correlation (median / largest) | 0.82 / 0.97 | 0.24 / 0.99 | 0.79 / 0.99 |
| ... level of the notes (std / range) | 0.5 / 2.0 dB | 0.7 / 2.5 dB | 0.4 / 1.7 dB |
| lowest notes: fundamental re the strongest low partial | B0 -4.4, C1 -4.9, D1 0, E1 -14 dB | -11.7, -12.0, -9.8, -11.4 dB | plucked A0 -21.7, C1 -16.8, D1 -10; bowed C1 -28 dB |
| ... energy below 0.6 x f0 / below 20 Hz | -44..-50 / -45..-52 dB | -51..-60 / -51..-61 dB | -43..-56 / -44..-56 dB |
| DC offset | 2e-5 | under 1e-4 | under 1e-4 |
| 10 s note: clicks; largest level rise after 1 s | 0; 0.03 dB | 0; 0.0 dB | 8 s plucked: 0; 3.2 dB at A0 (beats, as recorded), 0.02 elsewhere |
| 60 s of eighths (240 notes): render time | 3.0 s | 2.2 s | 3.0 s |

The upright's fundamentals are weak because a double bass radiates little of them; nothing is added.
Bowed notes: 12 s at C1 / A1 / A2 / A3 / A#4: loudness std over 1 s windows 0.05-0.19 dB, no clicks at the loop
seams, pitch in the looped part within 0.25 cents. A swell (`expr` 0.15 -> 1): +17.7 dB, largest dip 0.36 dB,
upper partials +1.8..+2.0 dB where it is loud (same stroke, crescendo against its mirror). A slur keeps the bow and
dips 1.4 dB at the junction; a bow change dips 4-5 dB.

### Velocity to loudness (momentary max, LUFS, one 1 s note)

| velocity | 8 | 16 | 24 | 32 | 40 | 48 | 56 | 64 | 72 | 80 | 88 | 96 | 104 | 112 | 120 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bass_electric` A1 | -39.6 | -37.7 | -35.8 | -33.9 | -32.0 | -30.1 | -28.2 | -26.3 | -24.6 | -22.9 | -21.2 | -19.9 | -19.1 | -18.3 | -17.7 | -17.4 |
| `bass_electric_pick` A1 | -39.7 | -37.8 | -35.9 | -34.1 | -32.2 | -30.3 | -28.4 | -26.5 | -24.9 | -23.2 | -21.5 | -20.1 | -19.0 | -18.3 | -17.7 | -17.3 |
| `bass_upright` pizzicato A1 | -39.6 | -37.7 | -35.8 | -33.9 | -32.0 | -30.2 | -28.3 | -26.4 | -24.7 | -23.0 | -21.4 | -20.0 | -19.2 | -18.5 | -17.8 | -17.5 |
| `bass_upright` bowed A2 | -46.0 | -42.1 | -38.2 | -35.7 | -33.1 | -31.0 | -29.1 | -27.7 | -25.7 | -23.8 | -21.9 | -20.0 | -18.9 | -17.8 | -17.0 | -16.7 |

B0, A2 and A3 are within 0.2 dB of the A1 rows (upright A3: 1.5 dB lower, the peak guard). Ghost notes: 13 dB
lower (finger bass, as recorded), 14-16 dB lower (the other two). Recorded staccato: 1.6 dB lower.

### A run of short notes (16 notes, eighths at 120 bpm, 0.2 s each, a line around A1)

| | p (velocity 40) | f (100) | ff (124) |
| --- | --- | --- | --- |
| `bass_electric` `sustain`: integrated / momentary max / peak | -31.4 / -30.7 LUFS / -21.3 dBFS | -18.8 / -18.1 / -6.7 | -16.8 / -15.9 / -5.4 |
| `bass_electric` `staccato` | -31.8 / -30.8 / -20.2 | -19.3 / -18.4 / -7.9 | -17.4 / -16.4 / -4.8 |
| `bass_electric_pick` `sustain` | -32.6 / -31.8 / -22.0 | -19.7 / -18.7 / -6.8 | -17.5 / -16.4 / -4.8 |
| `bass_electric_pick` `staccato` | -36.0 / -34.3 / -22.0 | -22.5 / -20.3 / -6.8 | -19.9 / -18.0 / -4.8 |
| `bass_upright` `pizzicato` | -31.5 / -30.0 / -19.0 | -18.8 / -17.6 / -7.6 | -17.0 / -15.8 / -4.9 |

A run of short notes lands 12-13 dB apart between p and f and 2 dB between f and ff, the same steps as single
long notes: nothing collapses or jumps when the notes get short. The run's momentary max is 1-2 dB above a
single note's because the notes follow each other closely. Upper partials p -> ff: +10 dB (fingers), +5 dB
(pick), +9 dB (upright).

## Auditions

`audition/<id>_v1.png/.json` (WAVs and PNGs not committed). Content: a two-octave scale, 32 steady eighths, a walking
line over ii-V-I-VI with two hammer-ons, a syncopated sixteenth figure with ghost notes, staccato and rests,
long notes (three left to ring into rests, one of 7 s, a double stop), and one two-bar phrase at p, f and ff;
the upright adds a bowed phrase (detached, then slurred) and a bowed swell. The "wet" file has the hall at
-20 dB (a bass sits dry). Dry measurements:

| | length | notes | LUFS-I | M-max | peak | sub / low / low-mid / mid / high band | clicks found | limiter |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bass_electric` | 79.8 s | 188 | -21.1 | -16.3 | -4.9 dBFS | -10.1 / -1.4 / -7.9 / -19.0 / -56.8 dB | 0 | 0 dB |
| `bass_electric_pick` | 79.8 s | 188 | -21.4 | -16.6 | -5.4 dBFS | -13.1 / -1.2 / -7.3 / -21.9 / -42.1 dB | 0 | 0 dB |
| `bass_upright` | 97.8 s | 205 | -21.0 | -15.5 | -4.6 dBFS | -8.5 / -1.1 / -10.9 / -22.9 / -39.4 dB | 5 | 0 dB |

The five "clicks" in the upright's JSON are pluck onsets (each within 0 ms of a note start: a hard pizzicato is
an isolated burst above 3 kHz, which is what the detector looks for). The suite's phrase test, which leaves out
the plucks themselves, finds none.

## Iterations (before -> after, measured)

1. **Tuning by measurement, with the right ruler.** As recorded the takes are -47..+33 cents off (finger bass
   up to 23 flat at the top frets, the upright's open C 30 flat). Tuning every take by `measure_f0`'s
   fundamental would have put E1 on the finger bass 22 cents wrong and the plucked upright 5-30 cents wrong
   (body coupling). With the rule above: worst **1.8 cents** (both electric basses), **3.6** (upright).
2. **Layers bridged by a timbre morph instead of a crossfade or a switch.** Switching layers only: 12-14 of 15
   velocity steps change nothing in the spectrum and one step jumps **10.2-17.4 dB** (finger bass A1-A3).
   Morph, open loop: largest step 4.8-9.0 dB. Morph measured on the note and corrected once: **3.8-7.3 dB**
   (single takes, all four; the upright's worst 7.5). The pick's rise from softest to loudest went from
   2.7-9.7 dB to **6.2-20.1 dB** by continuing the recorded f -> ff trend below f.
3. **Long notes.** The first extension looped the last 1.2 s of the file: a sawtooth, the level jumping
   **8.0-11.2 dB** up every pass. Cause: the library fades each file from 3.4 s on. Looping the natural ring
   before the fade instead: largest rise **0.00-0.03 dB**, and the note goes on decaying (6-32 dB from 4 s to
   10 s).
4. **Bowed notes in tune and steady.** With one tuning number per take the bowed notes read up to **7.1 cents**
   off, depending on which second of the stroke was measured, and the loudness at velocity 96 ran -18.8..-20.1
   LUFS. Reading each take along its intonation track and flattening its level: worst **0.9 cents** at
   velocities 40 / 96 / 127 (2.1 in the suite's rotation), -19.6..-20.3 LUFS, 12 s notes steady to 0.19 dB.
5. **Bowed swells.** The first blend mixed a soft and a loud version by level: the loud one (24 dB stronger)
   took over in the first few percent, so the timbre changed at the very start and then stood still (upper
   partials start vs top of the swell: -0.6 dB). Both versions at one loudness, blended along d(t): **+1.8..+2.0 dB**
   at the loud moment against the soft moment of the same stroke.
6. **Staccato tuning.** Tuned by partials 2-4 the lowest staccato notes read up to **94 cents** off (B0), and
   the four takes of a fret scattered 12-50 cents. With the short-note estimate (control: within 0.34 cents):
   worst **1.6 cents** over all 168 takes.
7. **Staccato alternates.** The four staccato takes of a fret correlate 0.993 (median): a repeated staccato
   note was nearly one sample. With the neighbouring frets' takes in the pool: **11 different takes** in 32
   notes, consecutive notes correlate 0.87 in the median.
8. **Upright peaks.** D4 at velocity 127 peaked at **-1.8 dBFS** (limit -3): short high notes measure quiet
   for their peak. With the peak guard: **-4.3 dBFS** worst, at the price of a 4.0 dB loudness spread.
9. **Clipped takes.** Three D#1 pizzicato takes sat at full scale for 11, 18 and 39 samples (up to 0.9 ms):
   repaired, peaks now +0.1 / +0.3 / +1.2 dB above the old full scale.
10. **Speed.** The suite took 4.6 min; the 60 s upright passage 10.8 s (every note had its own pitch offset,
    so nothing was reused). Five intonations per note, the morph's check on the first 0.42 s only, fewer but
    rotating takes in the pitch checks, two processes: **91 s** on a quiet machine (2-2.5 min while
    other sessions render), the passage **3.0 s**.

## Self-critique (I cannot listen: this is reasoned from measurements and from how the instruments work)

**Not judged by ear, and where I would listen first:**
* **The timbre morph is a static filter on a whole note.** It moves the note's octave bands to where they
  should be; it does not make a soft pluck's attack harder or take the clank out of a hard one. A take two
  thirds of the way to the next dynamic may sound filtered rather than played harder. A single take still
  steps up to 7.3 dB in brightness where the layer changes (the worst of the finger bass's four takes; 4.8 in
  the suite's rotation; upright 7.5); in normal use the random choice between the two layers hides the step,
  and makes neighbouring notes differ instead.
* **The velocity law is wider than the players' dynamics** (14.5 dB against 9.3 between the softest and loudest
  finger layer). Soft notes are quieter than recorded; whether pp still sounds like a bass and not like a
  turned-down mf take was not heard.
* **The pick bass below f** is an extrapolation: only f and ff exist. Its p is the f take, darker and quieter.
* **The stop** uses the recorded release, level-matched and phase-aligned, but a release recorded after a long
  note is darker than a note stopped 60 ms after its pluck. The note-off can be a period late.
* **The hammer-on** is the take without its first 45 ms, not a recorded hammer-on. It has no fret sound.
* **Ghost and staccato on the pick bass, ghost on the upright** are made from ringing takes (damping and a
  low-pass). Plausible on paper, unheard.
* **The upright's intonation is cleaner than a player's**: every take is within 3.6 cents; a real bassist
  wanders 10. Five small offsets per note do not replace that. Pitch-shifted zones (one semitone, two at D4)
  move the body's resonances with them.
* **Bowed notes**: one stroke per dynamic and direction, flattened in level and pitch, looped every 1.5-4.8 s
  in long notes. A cycle may be audible in a very long pedal. The recorded layers differ little in timbre
  (+4..6 dB in the upper partials over the whole range), so a swell is mostly level. The slur is a crossfade,
  not a recorded transition.
* **Long electric notes**: past 3.3 s every partial decays at one rate and the same 1.2 s repeats.
* **Level by loudness, not by ear.** Every note is set by its momentary-max loudness. The upright's peak guard
  makes seven of its fourteen zones 0.2 to 4 dB quieter; a player would call that uneven or natural, I cannot say which.

**What a bass player would miss:** slap and pop; palm muting; slides, pull-offs and real hammer-ons;
harmonics; vibrato and bends; the choice of string and position (each pitch exists once, as recorded; a double
stop that needs two notes on one string is not rejected); fret and finger noise between notes; an amplifier
(these are direct-input recordings, clean and wide; the rules allow no amp model or impulse response);
a release sound on the pick bass and the upright; on the upright bowed staccato, tremolo, harmonics and
vibrato control, and plucked notes above D4.

**Known oddities kept as recorded:** the finger bass's weak E1 fundamental; the A0-B0 notes of the upright (a
string tuned down, flabby, fundamental 22 dB under its partials); the plucked A0 beating as it dies (a 3.2 dB
rise at -45 dB re the pluck); the low upright notes ringing on at -45 dB.

## For the lead

* **Seats in a mix** (suggested; the sources are mono, so width does nothing):
  | id | pan | width | hall send | stem |
  | --- | --- | --- | --- | --- |
  | `bass_electric`, `bass_electric_pick` | 0.00 | 0 | -24 dB (almost dry) | low |
  | `bass_upright` | 0.00 (+0.10 in a small group) | 0 | -18 dB | low |
* **Visual kind for the app**: `section` with one player (it lights on each note: short notes flash, held notes
  glow); family `strings`. A plucked-string kind of its own would fit better if the app gets one.
* **Written an octave above sounding**: the performance engine must transpose these three ids down 12 (their
  names say so, as the contrabassoon's does).
* **Shared tables not refreshed** (`music/tools/dynamic_tables.json`, `music/perform/instruments.json`,
  `music/perform/response.json`), `CREDITS.md` not edited. For the response table: the pluck sits on the note's
  start (20 ms of finger noise before it); bowed notes reach their level after 0.2-0.4 s.
* **Disk**: `music/.cache/rhythm_bass/` grows to 1.6 GB (mono). The key follows `rhythm_bass_prep.py`.
* **Articulation names outside CONTRACT section 4**: `ghost`.
* `core/` and every other instrument folder are untouched; `python music/vo.py golden` reports 97/97 here.

## Files

| file | what |
| --- | --- |
| `instrument.py` | `INSTRUMENTS = {"bass_electric", "bass_electric_pick", "bass_upright"}` |
| `rhythm_bass_player.py` | the instruments: the line, take choice, timbre morph, level, stops, bowed notes |
| `rhythm_bass_takes.py` | inventory, pitch estimates and the tuning rule, per-take measurements, bowed flattening |
| `rhythm_bass_prep.py` | one file -> prepared mono take (clip repair, high-pass, onset, fades), the disk cache |
| `rhythm_bass_common.py` | damping, limiter, calibration I/O, morph filters, ring and loop extension |
| `rhythm_bass_calibrate.py` | writes `calibration.json` |
| `rhythm_bass_audition.py`, `make_audition.py` | the auditions |
| `test_rhythm_bass.py`, `test_results.json` | the tests and their last results |
| `calibration.json` | per take: tuning, loudness, peak, bands, loops, intonation tracks; per note: timbre steps |
