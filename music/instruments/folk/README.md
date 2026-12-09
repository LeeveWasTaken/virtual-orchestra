# folk: kalimba, mbira, dan tranh, folk harp, bowed psaltery, strumstick, balafon

Seven plucked, bowed and struck folk instruments from the CC0 VCSL library. Each is chromatic over its range at
A4 = 440, equal temperament, whatever the real instrument's scale and tuning: every recording is tuned by its
measured pitch, and the notes an instrument does not have are played by a neighbouring tine, string or bar. The
kalimbas and mbiras also offer their own tuning (`params.tuning = "own"`).

```
python music/instruments/folk/test_folk.py             # 584 checks, exit 0 = pass (165-260 s, 2 processes)
python music/instruments/folk/test_folk.py kalimba     # one id
python music/instruments/folk/make_audition.py         # audition/<id>_v<N>.wav/_dry.wav/.png/.json
python music/instruments/folk/folk_calibrate.py        # re-measure calibration.json (about 6 minutes)
python music/vo.py test folk
```

| id | articulations | sounding range | polyphony | tail | models / mallets |
| --- | --- | --- | --- | --- | --- |
| `kalimba` | `hit`, `sustain`, `staccato` | G#3-C6 (56-84); Tanzanian model G2-F#6 (43-90) | 6 | 4 s | `params.model`: `kenya` (default), `tanzania` |
| `mbira` | `hit`, `sustain`, `staccato` | A#2-D6 (46-86); mavembe A2-G#5 (45-80); nyunga D#3-G5 (51-79) | 6 | 5 s | `params.model`: `nyamaropa` (default), `mavembe`, `nyunga` |
| `dan_tranh` | `sustain`, `vibrato`, `staccato`, `tremolo` | A2-C#6 (45-85) | 8 | 5 s | |
| `folk_harp` | `sustain`, `staccato` | C2-A6 (36-93); staccato from E2 (40) | 8 | 6 s | |
| `psaltery` | `sustain` (bowed), `staccato` (spiccato bow), `pizzicato` | A4-G6 (69-91) | 4; two bowed notes at once | 5 s | |
| `strumstick` | `sustain`, `staccato` | D3-B5 (50-83) | 3 (it has three strings) | 5 s | |
| `balafon` | `hit`, `roll` | C4-G6 (60-91) | 4 | 1.5 s | `params.mallet`: `trad` (default), `hard`, `soft` |

All ids: velocity 1-127 changes level **and** timbre; the same `(notes, seed)` gives identical samples; output is
dry, with the recorded stereo image (the dan tranh was recorded in mono). `python music/vo.py instruments` lists
the default model's ranges; `describe()` also returns `models` (ranges per model) and `mallets`.

## Articulations and params

The same three ways of playing mean the same thing on every id:

* **let ring**: the natural decay, whatever the note's duration, fitted smoothly into duration + `tail`. This is
  `hit` on kalimba, mbira and balafon, `pizzicato` and `staccato` on the psaltery (its strings have no damper), and
  `params.ring = True` on a `sustain` note of the string instruments (a glissando that should ring).
* **held, then stopped**: `sustain` on kalimba, mbira, dan tranh, folk harp and strumstick. The note rings while it
  is held and a finger or the palm stops it at note-off (T60 0.1-0.5 s by register; `params.damp` = T60 in
  seconds). As on the concert harp in this repository, a note that should ring is written long.
* **stopped at once**: `staccato` on kalimba, mbira, dan tranh, folk harp and strumstick: plucked and stopped after
  30-90 ms (muted, darker by 5 dB above 2.5 x f0 except on the strumstick), calibrated 4 dB under the reference.

A new stroke on a pitch that still sounds stops the old one (the finger lands on the string or tine); not on the
balafon or the psaltery. Repeated notes never fire one sample twice: see "How it works".

Per id:

* **`kalimba`, `mbira`**: `params.model` chooses the instrument (different recordings, ranges and timbre: do not
  mix models inside one line). `params.tuning = "own"` plays the model's own tuning: the cents each tine was
  measured off equal temperament, interpolated for the notes between tines (tables below).
* **`dan_tranh`**:
  * `params.bend = [[t, semitones], ...]`: the left hand presses the string (linear between the points, -2..+4
    semitones; times in seconds from the note's start).
  * `vibrato` (articulation), or `params.vibrato` on a `sustain` note (`True`, or the depth in cents peak to peak):
    6.8 Hz, 60 cents peak to peak, centred on the written pitch, eased in over 0.12 s. `params.vib_rate` in Hz.
    Measured on the library's 32 recorded vibrato notes: median 6.8 Hz, 34-175 cents at mf. The recorded vibrato
    only presses UP from the open string (median +32 cents); ours is centred so the note stays in tune.
  * `params.twang`: a hard pluck on these slack steel strings starts sharp and falls back (measured: 4 cents at
    mf, 42 at f, 50 at ff in the median, up to 290). The takes are de-glided so each has one pitch; by default a
    bounded glide is put back (at most 10 cents at the start and 2.5 cents in the mean over the first 0.6 s).
    `params.twang = 1.0` puts all of it back, `0` none. Stopped notes and tremolo strokes have none.
  * `tremolo`: single plucks on one string at 9.5-10.5 strokes per second (`params.rate` 4..30), +-12 % timing
    jitter, each stroke's dynamic = velocity x `expr` at its time (crescendo with `expr`), down and up stroke
    0.4 dB and 1 dB of tilt apart, each stroke partly stopping the one before. 15 of the 16 recorded tremolos
    measure 7.1-12.8 strokes per second (median 9.3; one could not be counted). Strokes use the mf and f takes
    only.
* **`folk_harp`**, **`strumstick`**: `params.twang` as on the dan tranh. Their glides are small: 26 of 57 harp
  takes (median 8 cents, at most 24) and 19 of 57 strumstick takes (median 7, at most 42) have one.
* **`psaltery`**: `sustain` is one bow. Velocity x `expr` is the bow's pressure, continuously (swells with
  `expr`; 24 dB per unit of velocity/127 under 96). The note reaches its level 0.06-0.2 s after its start (the
  recorded strokes swell for 1-2 s; they are levelled, see below). At note-off the bow leaves
  as it does in the recording and the string rings on (5-22 dB down after 0.5 s); `params.damp` (T60, s) stops
  it. Notes longer than the recorded stroke (1.7-3.2 s) are crossfade-looped.
* **`balafon`**: `params.mallet` (`trad` = the instrument's own rubber-headed sticks; `hard`; `soft`).
  `roll`: alternating strokes at 11-14 per second (`params.rate`), +-6 % jitter, crescendo with `expr`; the bar
  rings out after the last stroke.
* everywhere: `params.detune` (cents), `params.bright` (dB of extra shelf), `params.rank` (0 or 1: force the
  first or second source; tests and calibration).

## What each instrument is, and how its recordings were tuned

**Every one of the 446 files sounds an octave above its name** (the mallets folder found the same in VCSL's
xylophone, marimba and vibraphone). Each take's pitch is measured after preprocessing, in the window its
articulation is judged in, and the take is resampled from that root (windowed sinc, `core.resample`).

| id / model | sources (measured, cents off equal temperament) | notes made from a neighbour | largest shift |
| --- | --- | --- | --- |
| `kalimba` kenya | B3-8 C#4+20 D#4+9 D#4+10 F#4+15 G#4+44 G#4+45 B4+18 B4+18 C#5+20 D#5+27 F#5+36 A5-37 | 18 of 29 | 3.4 semitones (C6) |
| `kalimba` tanzania | G#2-37 G#2+8 A#2+43 C#3-2 D#3+35 F3+43 G#3-47 B3-35 C#4-44 E4-49 F4+40 G4+17 B4-48 C#5+11 D#5+15 D#5+34 F5+27 B5-42 C#6+37 E6-26 F#6-21 | 21 of 48 | 2.6 (G#5) |
| `mbira` nyamaropa | B2+17 D#3-20 E3+16 F#3+12 G#3-7 A3+20 B3+30 C#4-7 D#4+8 E4+11 F#4+15 G#4+12 A4+20 B4+12 B4+22 C#5+2 C#5+3 D#5+8 E5+10 F#5+5 A5-46 A5+47 B5+32 D6-49 | 17 of 41 | 1.8 (C#3) |
| `mbira` mavembe | A#2-12 C3-20 D3-26 D#3-12 F3+12 G3-9 G#3+13 A#3-1 C4-5 D4-27 D#4-16 F4-12 G4-20 G4+0 G#4-4 G#4+10 A#4-28 C5-22 C#5-37 D5-6 D#5+10 F#5+45 | 15 of 36 | 1.5 (G#5) |
| `mbira` nyunga | F3+29 A3-10 A#3+27 C4+8 D4-5 E4-1 E4+1 F4+16 G4+7 A4-24 A#4-28 A#4-26 C5-2 C5+11 D5+8 D5+10 E5-9 E5-7 F5+6 | 15 of 29 | 2.3 (D#3) |
| `dan_tranh` | B2+0 D#3-1 F#3-7 G#3+2 B3-4 C#4+41 D#4+2 F#4-11 G#4-7 B4-6 C#5-4 D#5-1 F#5-6 G#5-6 B5-12 | 25 of 41 | 2.1 (C#6) |
| `folk_harp` | C2 to G#6 in whole tones (29 strings), -7..+5 cents | 29 of 58 | 1.0 |
| `psaltery` | A#4 to F#6 in whole tones (11 strings), -2..+3 cents | 12 of 23 | 1.0 |
| `strumstick` | D3 E3 F#3 G3 (string 1), A3 B3 C#4 D4 (string 2), E4 to A5 in D major (string 3), -8..+1 cents | 15 of 34 | 2.1 (B5) |
| `balafon` | C#4+11 F4+19 C5-3 F5+1 C6+0 F6-14 | 26 of 32 | 3.0 (A5) |

A "note made from a neighbour" is more than 0.6 semitones from every source; all others are a source's own note
(retuned by the cents shown).

* **Kalimba, Kenya** (15 tines recorded, 13 used; one dynamic). A two-octave B pentatonic (B C# D# F# G#), tuned
  15 cents sharp on average with G# 44 cents sharp. D#4, F#4, G#4 and B4 exist twice (two rows of tines): the twin
  is the second round-robin source. A twin's note starts 15-23 cents flat and rises in a step as the stroke dies
  down (both tines of a pair do it; the unpaired tines are steady): the takes are de-glided (see below). The
  default model because it is the cleaner one: the note itself is the strongest partial in every used take.
* **Kalimba, Tanzania** (27 tines recorded, 21 used; one dynamic; files peak-normalised one by one). 4.5 octaves,
  no equal-tempered scale at all: tines sit up to 49 cents from the nearest semitone. A box with strong sympathy:
  the top tines last 0.1-0.3 s and are followed by a second of OTHER tines ringing. The bass tines (G#2, A#2,
  C#3) have a fundamental 4-12 dB under their own clang (about 6 x f0).
* **Mbira dzaVadzimu, nyamaropa** (24 tines, all used; recorded at -44..-35 LUFS, SNR 85-93 dB). B Mixolydian
  from B2, 7 cents sharp on average; buzzers audible on the low tines (spectral centroid 3-4.9 kHz).
  **Mbira mavembe (gandanga)** (24 tines, 22 used): G Phrygian from A#2, heavy buzz, the noisiest set (SNR
  60-71 dB). **Nyunga nyunga (karimba)** (19 tines, all used): F major from F3, five notes twice.
* **Dan tranh** (16 strings x mf / f / ff, mono; 43 of 48 takes used). B major pentatonic B2-B5. One string (C#4)
  was 41 cents sharp in all three takes. The vibrato, tremolo, glissando and FX recordings are not played: the
  first two were measured for the defaults above; the glissandi are fixed pentatonic sweeps (write fast runs).
* **Folk harp** (29 strings in whole tones x 2 dynamics; 57 of 58 takes used). Well tuned (-7..+5 cents). The
  bass strings ring for 15-20 s.
* **Bowed psaltery** (11 strings in whole tones; long bow, spiccato, plucked; one dynamic each). In tune within
  3 cents. Each long bow is ONE crescendo stroke of 1.7-3.2 s (the level rises 8-15 dB), then the string rings.
  The spaced microphones are partly out of phase (L/R correlation down to -0.54).
* **Strumstick** (three strings, D major frets, finger-plucked, 3 dynamics; all 57 takes used). The wound low
  string's fundamental is 27-44 dB under its partials.
* **Balafon** (6 bars only: C#4 F4 C5 F5 C6 F6; 3 mallets x 3 dynamics; all 54 takes used). With six bars over
  2.3 octaves the instrument's own scale cannot be known, so there is no `tuning = "own"` here, and most notes
  are a bar shifted by 1-3 semitones.

Own tunings (`params.tuning = "own"`; cents off equal temperament at the notes the model has, twins averaged):

* `kalimba` kenya: B3-8 C#4+20 D#4+10 F#4+15 G#4+44 B4+18 C#5+20 D#5+27 F#5+36 A5-37 (mean +15)
* `kalimba` tanzania: G#2-15 A#2+43 C#3-2 D#3+35 F3+43 G#3-47 B3-35 C#4-44 E4-49 F4+40 G4+17 B4-48 C#5+11 D#5+25
  F5+27 B5-42 C#6+37 E6-26 F#6-21 (mean -3)
* `mbira` nyamaropa: B2+17 D#3-20 E3+16 F#3+12 G#3-7 A3+20 B3+30 C#4-7 D#4+8 E4+11 F#4+15 G#4+12 A4+20 B4+17 C#5+2
  D#5+8 E5+10 F#5+5 A5+1 B5+32 D6-49 (mean +7)
* `mbira` mavembe: A#2-12 C3-20 D3-26 D#3-12 F3+12 G3-9 G#3+13 A#3-1 C4-5 D4-28 D#4-16 F4-12 G4-10 G#4+3 A#4-28
  C5-22 C#5-37 D5-6 D#5+10 F#5+45 (mean -8)
* `mbira` nyunga: F3+29 A3-10 A#3+27 C4+8 D4-5 E4+0 F4+16 G4+7 A4-24 A#4-27 C5+4 D5+9 E5-8 F5+6 (mean +2)

The table rounds a tine to its nearest semitone (the Tanzanian E4-49 is as much a sharp D#4), and where two tines
round to one note it holds their mean (nyamaropa's A5 = the tines at -46 and +47).

**Left out** (16 takes; `folk_takes.EXCLUDE` holds the measurement for each): Tanzania k19 (three partials within
3 dB), k21 (two partials 42 cents apart), k22 (pitch jumps 34 cents), k2, k26, k27 (ticks of 0.08-0.15 s over
the box's ring); Kenya k15 (the note is 3 dB under two lower tines) and k5 (drifts 6.5 cents; its twin stays);
mavembe k22, k24; dan tranh C#2 ff (starts 145 cents sharp and never settles), F#2 ff (glides 130 cents),
F#4 f (drifts 9.9 cents), and both remaining takes of the C#2 string (see iteration 6); folk harp C1 v3.

## How it works

One player (`folk_player.py`) for all seven; `folk_takes.py` prepares the recordings, `folk_calibrate.py`
measures, `folk_common.py` holds the DSP (copied from `mallets/mallets_common.py`: folders do not import each
other; the variable-rate resampler uses the kernel of `core/resample.py`).

1. **Preparation** of a take: zero-phase high-pass at 0.6 x the nominal fundamental; cut to 1.5 ms before the
   onset and to where the decay meets the noise floor; a tine's recording ends where the tine's own band has
   fallen 35 dB (what follows is other tines ringing); stereo made mono-safe (the side signal is scaled down to
   the mid's level where it was louder: psaltery); the take's **pitch curve is removed** by reading it at a
   varying rate ("de-gliding": 114 of 343 takes; kept only when the result is at least as steady); the click is
   held at loudness + 14.5 dB by a look-ahead limiter where it stood higher (115 of 343 takes, at most 6.9 dB).
2. **Pitch**: a take has three roots, one per window: 0.03-0.6 s (let ring), 0.12-2 s (held), 0.03-0.2 s
   (stopped), each corrected by PLAYING the take once per articulation (stage 2 of the calibration). Stopped notes
   are also tuned per pitch as they come out, tremolo strokes per take.
3. **A stroke**: the nearest source's take of the layer nearest to d = velocity/127 (the crossover dithered by
   +-0.04), level 32 dB per unit d under velocity 96 and 6 dB above, a high shelf of 10-16 dB per unit
   (d - layer position) above 2.5 x f0 whose own loudness change is taken out again (from the take's spectrum), a
   trim per pitch and source from calibration, and a seeded variation: +-0.25 dB, +-0.6 dB of tilt and a comb of
   0.04-0.22 periods (where the finger lands), the fundamental's level restored.
4. **Repeats**: the same pitch again alternates between the nearest source and the second-nearest within 3.1
   semitones (balafon 3.6); a roll or tremolo stays on one source.
5. One stroke never peaks over -3.15 dBFS: a second, per-stroke limiter (1.5 ms ahead, 10 ms release). At
   velocity 96 it works on 15 of 366 tine notes (at most 0.9 dB) and on nothing else; at velocity 127 on 225 of
   366 tine notes (median 1-3 dB, at most 5.2 on the Kenyan kalimba), on 71 of 192 balafon notes (at most 1.4)
   and by at most 0.7 dB on dan tranh and strumstick. A safety limiter at -1.5 dBFS at the end, idle on single notes.

No disk cache of its own: only `core.samples` caches the 48 kHz conversions (keyed by the file).

## Measurements

Calibration (`calibration.json`, 407 takes measured, 343 playable):

| set | takes used | left out | de-glided | click held (takes, max dB) | recorded at (LUFS M-max) | SNR dB (min-median) | time to -40 dB (median, s) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| kalimba, Kenya | 13 | 2 | 6 | 9, 4.6 | -34..-23 | 77-84 | 1.1 |
| kalimba, Tanzania | 21 | 6 | 3 | 13, 4.3 | -23..-9 | 82-105 | 1.7 |
| mbira nyamaropa | 24 | 0 | 0 | 9, 6.3 | -44..-35 | 85-93 | 1.6 |
| mbira mavembe | 22 | 2 | 2 | 11, 4.3 | -24..-12 | 60-71 | 2.3 |
| nyunga nyunga | 19 | 0 | 6 | 14, 6.9 | -27..-15 | 64-75 | 1.2 |
| dan tranh | 43 | 5 | 38 | 9, 3.1 | -45..-20 | 36-61 | 2.3 |
| folk harp | 57 | 1 | 34 | 4, 0.7 | -45..-11 | 47-61 | 3.1 |
| psaltery | 33 | 0 | 0 | 2, 2.4 | -34..-20 | 58-73 | 2.7 |
| strumstick | 57 | 0 | 25 | 13, 3.2 | -48..-17 | 45-67 | 3.6 |
| balafon | 54 | 0 | 0 | 31, 4.2 | -61..-23 | 48-76 | 0.5 |

Tests (`test_results.json`): **584 checks, 0 failures** (kalimba 85, mbira 95, dan tranh 110, folk harp 77,
psaltery 81, strumstick 67, balafon 69); two processes, 163 s wall on a quiet machine, 256 s while five other
sessions were rendering. That is over the contract's "about 3 minutes" when the machine is busy: the pitch check
alone plays 1 700 notes.

| | kalimba | mbira | dan tranh | folk harp | psaltery | strumstick | balafon |
| --- | --- | --- | --- | --- | --- | --- | --- |
| pitch, every semitone x every model/mallet x every pitched articulation x 2 sources: worst (cents) | 3.79 | 0.70 | 0.78 | 0.74 | 0.76 | 1.59 | 0.75 |
| the same at velocity 40 / 122, every 3rd semitone | 0.34 / 0.34 | 0.09 / 0.09 | 0.12 / 0.30 | 2.28 / 0.18 | 0.76 / 0.76 | 1.33 / 0.21 | 0.30 / 0.92 |
| reference level, velocity 96, median of all semitones (LUFS M-max) | -20.35 | -20.23 | -19.76 | -20.37 | -20.00 | -19.49 | -19.70 |
| spread over all semitones (dB) | 0.67 | 1.23 | 0.98 | 1.44 | 0.01 | 1.55 | 1.03 |
| dynamic range velocity 30 to 120 (dB) | 18.2 | 19.5 | 17.7 | 17.8 | 13.6 | 17.5 | 17.4 |
| single note velocity 127: highest peak, 3 pitches x 2 sources x 2 seeds (dBFS) | -3.15 | -3.15 | -3.31 | -3.52 | -3.36 | -3.32 | -3.15 |
| loudest chord at max polyphony + stabs: peak / true peak | -1.50 / -1.37 | -1.50 / -1.23 | -1.50 / -1.49 | -1.50 / -1.49 | -2.54 / -2.11 | -1.50 / -1.15 | -1.50 / -1.44 |
| limiter on a 4-note chord at velocity 96 (dB) | 2.9 | 2.2 | 1.9 | 1.1 | 0.8 | 0.8 (3 notes) | 4.0 |
| repeated note: correlation of the two strokes / level difference (dB) | 0.28 / 0.1 | 0.51 / 0.5 | 0.32 / 0.4 | 0.86 / 0.0 | 0.23 / 1.2 | 0.66 / 0.9 | 0.55 / 0.6 |
| the same on ONE source (the seeded variation alone) | 0.991 | 0.988 | 0.999 | 0.999 | 0.966 | 0.010 | 0.894 |
| clicks away from onsets (repeats, run, chord) | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 30 s of 4-voice eighths: render time (s) | 1.1 | 2.0 | 2.3 | 3.3 | 6.8 | 1.1 | 0.9 |
| L/R correlation of a mid note | 0.74 | 0.49 | 1.00 (mono) | 0.83 | 0.23 | 0.69 | 0.40 |

The kalimba's 3.79 is the Tanzanian model's F#6 held (`sustain`) from its second source; the Kenyan model's worst
is 0.84. Rows for the non-default models and mallets are in `test_results.json` (reference level -20.3..-19.9,
spread 1.0-1.7 dB).

**Velocity to loudness** (LUFS momentary max, one mid-range note, the per-stroke variation switched off; it is
+-0.25 dB by design). Every step up in velocity is a step up in loudness at three pitches per id (smallest step
+0.19 dB, dan tranh B2 from 120 to 127); a harder stroke is also brighter (energy above 2.5 x f0: +5.7..+23.1 dB
from velocity 30 to 120; the psaltery's spiccato and pizzicato by their centroid, x1.15 and x1.36).

| id, articulation, note | 8 | 16 | 24 | 32 | 40 | 52 | 64 | 76 | 88 | 96 | 104 | 112 | 120 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `kalimba` hit A#4 | -42.4 | -40.4 | -38.3 | -36.3 | -34.3 | -31.3 | -28.2 | -25.1 | -22.1 | -20.0 | -19.6 | -19.1 | -18.7 | -18.4 |
| `mbira` hit F#4 | -43.4 | -41.4 | -39.3 | -37.2 | -35.1 | -32.0 | -28.8 | -25.5 | -22.2 | -20.0 | -19.4 | -18.8 | -18.2 | -17.8 |
| `dan_tranh` sustain F4 | -42.3 | -40.3 | -38.2 | -36.2 | -34.2 | -31.2 | -28.1 | -25.1 | -22.0 | -20.0 | -19.7 | -19.3 | -18.9 | -18.5 |
| `folk_harp` sustain E4 | -42.2 | -40.2 | -38.2 | -36.1 | -34.1 | -31.1 | -28.1 | -25.0 | -22.0 | -20.0 | -19.6 | -19.2 | -18.8 | -18.5 |
| `psaltery` sustain (bowed) G#5 | -36.6 | -35.1 | -33.6 | -32.1 | -30.6 | -28.3 | -26.0 | -23.8 | -21.5 | -20.0 | -19.6 | -19.2 | -18.9 | -18.5 |
| `psaltery` pizzicato G#5 | -42.6 | -40.6 | -38.5 | -36.4 | -34.4 | -31.3 | -28.2 | -25.1 | -22.0 | -20.0 | -19.6 | -19.2 | -18.8 | -18.4 |
| `psaltery` staccato G#5 | -42.2 | -40.2 | -38.2 | -36.1 | -34.1 | -31.1 | -28.1 | -25.0 | -22.0 | -20.0 | -19.6 | -19.2 | -18.9 | -18.5 |
| `strumstick` sustain F#4 | -42.0 | -40.0 | -37.9 | -35.9 | -33.8 | -30.7 | -27.8 | -24.8 | -21.7 | -20.0 | -19.5 | -19.0 | -18.4 | -18.0 |
| `balafon` hit D#5 | -42.0 | -40.0 | -38.0 | -36.0 | -34.0 | -30.9 | -28.1 | -24.9 | -21.8 | -20.0 | -19.6 | -19.1 | -18.7 | -18.3 |

Of its own: dan tranh vibrato 6.71 Hz, 57.5-65.0 cents (119.8-114.3 for `vibrato: 120`), mean pitch +1.6..+3.2
cents; a whole-tone bend reads +0.0..+0.6 cents at the top and -4.3..+2.4 after the release; twang on B3 at
velocity 124, first 20-90 ms: off +5.3, default +12.6, whole +97.6 cents; tremolo 9.6 / 10.1 / 10.6 strokes per
second (envelope modulation), steady within 0.38-0.48 dB over 6 s, its strokes within 4.93 cents (velocity 60),
3.69 (96), 3.70 (120), within 1.28 dB of a `sustain` note, crescendo +20.2 dB. Psaltery: an 8 s bowed note is
steady within 0.02-0.11 dB (1 s loudness), no clicks at the loop seams, swell +11.2 dB, the string 5.5 / 12.5 /
22.1 dB down 0.5 s after the bow leaves. Balafon: centroid hard 1137 / trad 753 / soft 637 Hz; rolls 11.3 / 12.5 /
13.9 Hz, steady within 0.24-0.41 dB, within 1.2 dB of a hit, crescendo +17.5 dB; T60 of D#5 0.87 s. Folk harp let
ring: T60 5.3 s (D2), 4.9 s (D4), 1.1 s (F#6). Own tuning: 84 notes over five models sound within 0.16 cents of
their tine.

Auditions (`audition/<id>_v1.png`, `.json`; integrated loudness and peak of the dry render, clicks found):
kalimba 52.8 s, -20.1 LUFS, -1.7 dBFS, 0 clicks; mbira 64.0 s, -19.9, -2.1, 0; dan tranh 66.7 s, -20.9, -3.0, 0;
folk harp 49.4 s, -20.4, -2.6, 0; psaltery 63.6 s, -20.5, -4.7, 0; strumstick 44.2 s, -21.0, -2.2, 0; balafon
50.3 s, -19.4, -1.5, 0 (the limiter takes 2.1 dB in its two-bar fortissimo roll).

`python music/vo.py golden`: 97/97 identical, also after re-rendering The Tithe in this worktree with the folder
present. Nothing outside `music/instruments/folk/` is changed.

## Iterations (what was measured, what changed)

1. **Which note is it?** A first survey took the lowest strong spectral peak as the fundamental. On the Tanzanian
   kalimba that read 14 of 27 files wrong (the top tine C#7 as A#2, F#6 as F1): lower tines ringing in sympathy.
   Now: the strongest partial within 160 cents of file name + 12 in the first 0.3 s, then a tracker that follows
   it. All 407 takes read; the octave offset of every file was found here.
2. **A take has to have one pitch.** Dan tranh B2 ff: +81.5 cents in the first 100 ms, +37.5, +12.3, +0.9 later;
   the Kenyan kalimba's twin tines 15-23 cents flat at first. First try, an exponential fitted to the pitch track:
   garbage on the harp's bass (D2: -434 cents at tau 0.03 s; G#2: +245). Second: the measured track itself
   (median of 3 points), undone by variable-rate resampling, and kept only if the take is then at least as steady.
   The tracker needed windows of 100 ms on tines (60 ms gave single outliers of 40 cents) and a comb over partials
   1-4 on strings (a search led by the fundamental ran 2196 cents away on the strumstick, whose fundamental is
   38 dB down). After: steadiness (pitch 0.03-0.6 s minus 0.12-2 s) at most 6.4 cents on any used take.
3. **Loud enough without clipping.** A tine's click stands up to 21.4 dB over the note's momentary loudness; at
   -20 LUFS such a note peaks over full scale. First calibration with only a peak cap: kalimba G#3-C4 8.9 dB
   UNDER the reference (median of the Kenyan model -3.6 dB), nyamaropa C#5-D5 -8.9..-9.7, nyunga -8.5. With the click held
   at loudness + 14.5 dB in the take: the Kenyan kalimba's reference median -20.35 LUFS, spread 0.67 dB; every id
   within 1.6 dB over its range. What the take-level limiter leaves is held per stroke at -3.15 dBFS: idle at
   velocity 96 (15 of 366 tine notes, at most 0.9 dB), up to 5.2 dB at velocity 127 (numbers under "How it
   works").
4. **Stopped notes are 0.1-0.3 s long** and cannot be tuned from the open take: residuals 27.6 cents (Kenyan
   kalimba), 16.6 (harp), 16.2 (dan tranh), 16.0 (strumstick). Now each take is played once per articulation and
   corrected (worst left on shifted takes: 7.9 cents kalimba, 4.5 harp), then stopped notes are tuned per pitch:
   worst 1.24 cents.
5. **The strumstick's low stopped notes read -16 or +16 cents** (D3 -16.1, D#3 +16.1) with the correction
   applied. The wound string's fundamental lies about 30 dB under its partials, exactly where `measure_f0` changes
   from reading the fundamental to reading partials 2-4, and on a 0.1 s note the two readings are 16 cents apart;
   the stop's darkening shelf pushed the note across. The strumstick's stopped notes are no longer darkened:
   worst 0.73 cents. (Why the two readings differ that much on so short a note is not understood.)
6. **One dan tranh string, two pitches.** The C#2 string (sounding C#3) read -6.3 cents at velocity 40 and +7.7 at
   96 and 122: fundamental 30 dB under its partials and 7 cents flat of them. Left out; C3-D3 come from the B2 and
   D#3 strings. Dan tranh worst: 7.69 -> 0.78 cents.
7. **Tremolo.** Alternating two strings made strong and weak strokes (an onset counter found 5.0 of 10 strokes
   per second at E3, 8.0 of 16 at F4): now one string per tremolo (9.7-10.0, 16.0). YIN read the tremolo up to
   11 cents sharp, a spectrum picks its 10 Hz sidebands: each stroke is now measured on its own. Strokes were 16.9
   cents off before their own per-take tuning and -7.25 at A3 with ff takes (which glide up to 290 cents): tremolo
   strokes use mf and f takes. After: 4.93 / 3.69 / 3.70 cents at velocity 60 / 96 / 120.
8. **The bowed psaltery went silent** after the recorded stroke: `core.sampler.Sampler.extend` needs a loop of
   1 s and gives silence otherwise (8 s notes: loudness std 36.7-75.1 dB; swell -169.7 dB). The strokes are single
   crescendos, so: level the stroke (gain up to 12 dB towards its loudest 150 ms), an own equal-power loop, and
   the recording's own ending at note-off. After: std 0.02-0.11 dB, swell +11.2 dB, no clicks.
9. **After a short tine, other tines.** The Tanzanian D#6 held from its second source read +11.4 cents (the only
   note of the folder over 4 cents in a sweep of every model, articulation and source; the test had not covered
   it). Tine recordings now end where the tine's own band is 35 dB down; the test covers every combination.
   After: worst 3.79 cents (F#6, same model).
10. **Test runs**: first complete run: kalimba 0, mbira 0, dan tranh 7 failures and a crash in the harp's test;
    then 3, 1, 0. The psaltery's first run: 8 failures (iteration 8). Final: 584 checks, 0 failures.

## Self-critique

**Nobody has heard any of this.** What follows could not be judged by measurement.

* **Is it the instrument?** Whether these sound like a kalimba or a dan tranh to someone who knows them is
  unknown. Levels, pitch, decay and spectra are measured; character is not.
* **The click.** 115 of 343 takes have their click limited by up to 6.9 dB (nyunga), and above velocity 96 a
  tine's stroke is limited again (up to 5.2 dB at 127): a fortissimo gets brighter and fuller but its tick does
  not grow. The contract's reference level and headroom cannot both be met otherwise, but a tine's tick is much
  of its sound: the kalimbas and mbiras may sound softer-edged than the recordings. Chords go further: four notes
  at velocity 96 cost 2-4 dB of safety limiter on kalimba, mbira and balafon.
* **Tines end early.** Every tine take ends 35 dB under its start in its own band (up to 5.9 s before the file
  does) and fades over its last 30 %: the last 20-25 dB of the decay are a fade. A nyamaropa B5 is silent 0.45 s
  after the stroke. The box's sympathetic ring is cut with it; what remains inside a take is still at the
  instrument's own tuning and moves with every transposition (in the files: up to 49 cents off the scale and
  10-20 dB under the note, on the Tanzanian kalimba especially; not measured after the cut).
* **De-gliding assumes one pitch.** A Kenyan twin tine is two components about 20 cents apart whose balance
  changes; shifting both makes the measured pitch steady, not the physics right. The dan tranh's low strings keep
  falling after 2 s (the curve ends at 1.9 s). Default twang (at most 10 cents) is far less than the real ff
  pluck (50 in the median): the dan tranh's most recognisable attack is behind `params.twang`.
* **One dynamic** was recorded for kalimbas, mbiras and psaltery: their dynamics are a level law and a shelf, not
  other recordings. The level law itself (32 dB per unit below velocity 96) is a choice near the recorded
  layers' 31-38 dB, not a measurement of each instrument.
* **Notes made from neighbours**: half of every range. The balafon has six bars for 32 notes (shifts up to 3
  semitones: the resonator's formant moves with the note); the Kenyan kalimba reaches G#3 and C6 by 3 and 3.4
  semitones.
* **Noise.** Dan tranh takes have SNR down to 36 dB (B1 f: about -55 dBFS of hiss under a -20 LUFS note until it
  is stopped); mavembe 60 dB. Nothing is denoised.
* **Stopped notes** are tuned per pitch at velocity 96; at other velocities other takes play and only the open
  take's correction applies. The test measures them at 96 only.
* **Tremolo and rolls** are built from single strokes; the recorded dan tranh tremolos (irregular, 30-50 %
  timing variation) are not used. The 12 % jitter is tidier than the player was.
* **The bowed psaltery** is one stroke levelled and looped: bow changes do not exist, a long note is one endless
  down-bow, and the levelling raises the stroke's quiet start (and its bow noise) by up to 12 dB.
* **Vibrato is centred** on the note; the real one only presses upward.
* **Images.** The Kenyan kalimba leans left by 3.5 dB on some tines (as recorded: tines sit left and right); the
  dan tranh is mono; the psaltery's side signal was reduced on some takes.
* **Pitch meters disagree on stiff strings** (iterations 5 and 6): "within 5 cents" here means as
  `core.analysis.measure_f0` reads it.

## For the lead

* **Shared tables not refreshed** (`music/tools/dynamic_tables.json`, `music/perform/instruments.json`,
  `music/perform/response.json`): seven new ids, with models on `kalimba` and `mbira` whose ranges differ from the
  default (`describe()["models"]`).
* Family: `plucked` for all but `balafon` (`mallets`). `vo test folk` passes; `vo golden` 97/97.

| id | pan | width | hall send (dB) | visual kind | why |
| --- | --- | --- | --- | --- | --- |
| `kalimba` | -0.20 | 0.5 | -12 | `mallets` | a small solo voice near the front; tines light up like bars (`sparkle` if that reads better) |
| `mbira` | +0.20 | 0.5 | -12 | `mallets` | as the kalimba, opposite side so the two can answer each other |
| `dan_tranh` | -0.35 | 0.4 | -11 | `harp` | plucked zither, left of centre; mono source, so width adds nothing |
| `folk_harp` | -0.60 | 0.5 | -11 | `harp` | where the concert harp sits (not at the same time) |
| `psaltery` | +0.30 | 0.4 | -9 | `harp` | bowed, thin and high: more hall than the plucked ones; keep it narrow (spaced microphones) |
| `strumstick` | +0.40 | 0.3 | -12 | `harp` | a small strummed lute, right |
| `balafon` | -0.45 | 0.6 | -9 | `mallets` | with the mallet instruments |

## Sources and licence

VCSL (Versilian Community Sample Library), CC0 1.0, pinned in `music/libraries.json`:
`Idiophones/Plucked Idiophones/` (Kalimba, Kenya; Kalimba, Tanzania; Mbira dzaVadzimu Nyamaropa; Mbira Mavembe
(Gandanga); Nyunga Nyunga), `Chordophones/Zithers/` (Dan Tranh; Psaltery, Bowed and Plucked),
`Chordophones/Composite Chordophones/` (Folk Harp; Strumstick), `Idiophones/Struck Idiophones/Balafon`.
Everything else is our own code. No other samples, impulse responses or presets.
