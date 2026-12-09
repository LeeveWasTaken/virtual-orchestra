# recorders: soprano, alto, tenor and bass recorder (a consort, one player each)

Four recorders sampled from the CC0 VCSL library, played as monophonic lines: tongued, slurred and short notes, every
note held at equal temperament (A4 = 440) whatever the recording did, velocity as loudness and nothing else, no
vibrato unless asked for. Version 5.

```
python music/vo.py test recorders                               # 422 rows, exit 0 = pass (about 2 min, 2 processes)
python music/instruments/recorders/test_recorders.py recorder_alto      # one id
python music/instruments/recorders/make_audition.py             # audition/<id>_v5.wav/_dry.wav/.png/.json (+ the consort)
python music/instruments/recorders/make_audition.py --raw       # ..._v1: the recordings as they are, for comparison
python music/instruments/recorders/recorders_calib.py           # re-measure calibration.json (1 min)
python music/instruments/recorders/recorders_tables.py          # the tables below -> measurements.json (6 min)
```

| id | sounding range | articulations | polyphony | tail |
| --- | --- | --- | --- | --- |
| `recorder_soprano` | C5-C7 (72-96) | `sustain`, `legato`, `staccato` | 1 | 0.6 s |
| `recorder_alto` | F4-F#6 (65-90) | `sustain`, `legato`, `staccato` | 1 | 0.6 s |
| `recorder_tenor` | C4-D6 (60-86) | `sustain`, `legato`, `staccato` | 1 | 0.6 s |
| `recorder_bass` | F3-F5 (53-77) | `sustain`, `legato`, `staccato` | 1 | 0.6 s |

Family `woodwinds`. Pitches are SOUNDING (MIDI 60 = C4): the soprano's lowest C is note 72, the bass's lowest F is
note 53. A recorder cannot play below its lowest note, so the bottom of each range is the instrument's own; the top
is where the recordings end plus at most two semitones. The same `(notes, seed)` gives the same samples. Output is
dry and the same signal in both channels.

## For the lead

* **Seats** (not in CONTRACT section 6; what the consort audition uses): a consort sits in a shallow arc in front of
  the woodwinds, soprano left to bass right.

  | id | pan | width | send | stage | hpf | stem |
  | --- | ---: | ---: | ---: | ---: | --- | --- |
  | `recorder_soprano` | -0.30 | 0.3 | -11 | -18 | [340, 2] | high |
  | `recorder_alto` | -0.10 | 0.3 | -11 | -18 | [225, 2] | high |
  | `recorder_tenor` | +0.10 | 0.3 | -11 | -18 | [170, 2] | high |
  | `recorder_bass` | +0.30 | 0.3 | -11 | -18 | [110, 2] | high |

  `width` does nothing here (both channels are identical: see "What the recordings are"), so any value is safe. The
  hpf is 0.65 x the lowest fundamental; the instrument already cuts there itself. Send and stage are the woodwinds'.
* **Visual kind** for the app: `section` (the default the exporters give an unknown instrument), family `woodwinds`,
  `players: 1` for each id. No `visual.json` is changed by this folder.
* **Level**: every id is calibrated alone at the reference (a held note at velocity 96 = -20 LUFS momentary-max at
  every semitone). Four parts at velocity 96 sum to about -14 LUFS dry, at velocity 127 to -11.6 LUFS with a peak of
  -4.7 dBFS (`test_results.json`, consort rows).
* **After merging** (not touched here): `python music/perform/instruments.py --update`,
  `python music/perform/response.py --update`, `python music/tools/dynamic_tables.py` (the three tables do not know
  the four ids); `music/CONTRACT.md` (ids, practical ranges, seats) and `music/mix/stream_config.json` (seats).
* **For the interpreter**: send sounding pitch. A recorder part is one line per player (two notes at once are
  rejected). Staccato is one short sound whatever the written length; a tongued run is better written as `sustain`
  with the real lengths (see "Short notes").

## What the recordings are (measured before anything was built)

VCSL `Aerophones/Edge-blown Aerophones/Baroque <Soprano|Alto|Tenor|Bass> Recorder`: 141 files, 48 kHz, 16 bit,
stereo, **one dynamic and one take per note**, about a note every whole tone. `recorders_calib.py` measures every
file; `calibration.json` holds the result (per take and a summary).

| | Sustain | Staccato | SusVib (not played) |
| --- | --- | --- | --- |
| soprano | 13: C5 D5 E5 F#5 G#5 A#5 C6 D6 E6 F#6 G6 A#6 C7 | 12: the same up to A#6 | none |
| alto | 12: F4 G#4 A#4 C5 D5 E5 F#5 G#5 A#5 C6 D6 E6 | 12: F#4, then the same | 12 |
| tenor | 13: C4 D4 E4 F#4 G#4 A#4 C5 D5 E5 F#5 G#5 A5 C6 | 12: C4 ... G#5, B5 | 14 |
| bass | 12: F#3 G#3 A#3 C4 D4 E4 F#4 G#4 A#4 C5 D5 E5 | 15: F3 G3 A3 A#3 C4 D4 E4 F4 G4 A4 B4 C5 D5 E5 F5 | 14 |

* **Every file sounds one octave above its name.** The soprano's `C4` is C5 (523 Hz), the bass's `F2` is F3
  (175 Hz). (Pitches in this README are sounding.)
* **The consort is at A = 440, not 415.** Averaged over the whole note, every sustain lies within -0.6 .. +1.9
  cents of equal temperament at 440 (median +0.1): at A = 415 they would all read about 101 cents sharp. The
  sustains have evidently been tuned by the library's makers; the staccatos less so (-5 .. +22 cents, median +3.7).
* **Inside a note the pitch follows the breath.** A sustain starts up to 55 cents flat (or 19 sharp), a staccato
  up to 56 cents sharp (the tongue's pressure), and a held note wanders by 3 cents sd in the median (9.6 at worst);
  inside 8 s the pitch ranges over 17 cents in the median and 44 at worst (v1 column below).
  In the vibrato takes the level follows the pitch: **3.5 cents per dB** (median of the 22 of 40 takes where the
  two correlate with r >= 0.6; quartiles 2.4 and 4.9). That is why a recorder has so little dynamic range: 6 dB
  louder by breath alone is 20 cents sharp.
* **The colour hardly follows the breath.** Inside the same vibrato the upper harmonics move 1.34 dB per dB of the
  fundamental (median; quartiles 0.6 and 2.8; only 21 of 80 harmonic pairs correlate at all).
* **The vibrato** of the SusVib takes: 5.42 Hz, 7.0 cents peak, 1.83 dB of level (medians of 40 takes).
* **The two channels are not one stereo picture.** Over the 141 files their correlation runs from -0.89 to +0.98
  (26 files negative), the left channel is between 16 dB under and 9 dB over the right, and a plain L+R sum loses
  more than 3 dB against the channel powers on 25 files, 10.8 dB at worst. A nearly pure tone in a room puts each
  microphone into its own pattern of nodes. The mixer narrows woodwinds to width 0.3: some notes would have nearly
  vanished from the mix while every loudness meter (which adds channel powers) called them calibrated.
* **At one microphone a held note is not steady either**: its level (50 ms windows) moves by 5.2 dB in the median
  and 18 dB at worst while the note is held, and differently in the two channels (the pitch drifts a few cents and
  the nodes move with it).
* **Levels**: the steady level of the sustains runs from -47 to -17 dBFS (30 dB), low notes soft, high notes loud.
* **Noise**: what lies between the harmonics while a note sounds (breath, room) is 37 to 41 dB under the tone in the
  median of each recorder, 28.7 dB on the weakest takes that are played (alto F4, bass A#3). It is scaled with
  the note.
* **How even they are**: 15 of the 50 sustains take more than 70 ms to rise from -20 to -3 dB (the tenor's low C4,
  D4, E4: 0.21-0.42 s; the bass's low register and C5, D5: 0.08-0.15 s). Neighbouring notes differ strongly in
  colour: the strongest of harmonics 2-4 stands anywhere from 37 dB under to 10 dB over the fundamental (table
  "Colour").

**Takes that are not played**, each excluded by a measurement (`calibration.json`, key `exclude`):

| take | why |
| --- | --- |
| soprano Sustain C7 | noisy: what lies between the harmonics is only 26 dB under the tone in its steadiest 1.5 s |
| alto Sustain D5 | noisy: 25 dB |
| tenor Sustain C5 | noisy: 26 dB (with it, a 14 s C#5 still wobbled 6 cents after the pitch had been held) |
| bass Sustain G#3 | unstable: the pitch moves 37 cents inside its steadiest 1.5 s |
| bass Staccato F3 | overblown: the fundamental is 26 dB under the octave (it sounds F4) |
| bass Staccato A3 | the noise before the note is only 10 dB under the tone |

The SusVib takes are measured (the numbers above) and not played: a consort plays straight, and the optional
vibrato is synthesised from those numbers.

## What the engine does (recorders_engine.py)

Before a take is played (once per process):
1. **One channel.** `calibration.json` names, per sustain, the channel AND the window in which level and pitch
   move least (both channels are searched; a quieter channel and a window whose colour differs from the attack's
   pay a price): 3 s on 31 of the 46 sustains that are played, 2 s on 8, 1.5 s on 7; inside it the level moves
   1.4-2.0 dB and the pitch 7-13 cents in the median of each recorder. Short notes use the louder channel.
2. **Rumble**: zero-phase high-pass at 0.58 x the take's fundamental.
3. **Pitch held.** The measured pitch curve (10 ms steps; at every moment read from the strongest of harmonics
   1-3) is removed by reading the file at a varying rate: the take then stands at its equal-tempered pitch.
   15 % of the movement inside the attack stays (the tongue's scoop), nothing of the wander after it.
4. **Level held.** From the end of the rise on, the K-weighted level (40 ms or 8 periods) is held at the level of
   the steady window, by at most 10 dB. A held note does not swell or sag on its own.
5. **Layout**: the attack, then (0.25 s after the end of the rise, if the steady window lies later in the file:
   40 of the 46) a phase-aligned 60 ms crossfade into that window, which then loops (whole periods,
   phase-aligned, 150 ms crossfade) for as long as the note lasts.

When a note is played:
* **`sustain`**: tongued. The take from its onset (a sustain that rises slowly is entered 50 ms before the end of
  its rise). Every recorded pitch has a **second tongued start**: the recorded staccato of the same pitch (or of
  the semitone beside it) for 85 ms, crossfaded in phase into the sustain. Repeated notes alternate between the
  two. The first 120 ms of every start are brought towards one weight.
* **`legato`**: slurred when the note starts within 40 ms of the previous note's end (the contract's rule): no new
  attack, old and new note crossfade over about one beat period of their two fundamentals (15-45 ms), the new one
  read from its steady window and put in phase with the old one at the centre, with a scoop of 8 % of the interval
  (15 cents at most, gone after 15 ms). Not connected, a `legato` note is a soft tongue (25 ms).
* **`staccato`**: a short note, 130 ms of tone at most and then a decay: the recorded staccato (pitch held like a
  sustain's), alternating with the tongued start of the sustain cut short. The written length does not lengthen it;
  the next note of the line cuts it.
* **Dynamics**: one recorded dynamic, so velocity (x `expr`) sets the level: 22 dB per unit of velocity/127 up to
  velocity 96, half of that above it (a recorder has less to give upwards), and below velocity 10 it also fades to
  nothing (`expr` 0 is silence). A first-order shelf above 1.5 f0 follows the level by 0.34 dB per dB (the measured
  1.34) and is loudness-compensated. **The pitch never moves with the level.**
* **Release**: 140 ms (60 ms when the next note follows at once), exactly to zero.

### Params (`NoteEvent.params`)

| param | meaning |
| --- | --- |
| `vib` | 0..1.5, default 0. 1 = a light breath vibrato: 6 cents at 5.42 Hz, the level following the pitch by 1.5 dB (in phase, as measured), starting after 0.15 s and blooming over 0.35 s; notes under 0.16 s carry none |
| `attack` | seconds: a breath entry, the tone fades in over this time instead of being tongued |
| `detune` | cents |
| `legato` | `True` = same as articulation `legato` |

## Ranges: what is stretched and by how much

A take is moved by at most 2 semitones (`test_recorders.py` checks it). One recording carries a semitone's held
tone (the lower one where two are equally near), so a repeated note never alternates between two colours.

| id | semitones | held: own recording / moved 1 / moved 2 | short: nearest source its own / 1 away / 2 away | short: a recorded staccato of its own |
| --- | ---: | --- | --- | ---: |
| `recorder_soprano` | 25 | 12 / 12 / 1 | 12 / 12 / 1 | 12 |
| `recorder_alto` | 26 | 11 / 13 / 2 | 13 / 12 / 1 | 12 |
| `recorder_tenor` | 27 | 12 / 13 / 2 | 14 / 12 / 1 | 12 |
| `recorder_bass` | 25 | 11 / 13 / 1 | 17 / 8 / 0 | 13 |

Moved by 2 semitones, held: soprano C7 (the A#6 take up; its own take is excluded), alto D5 (C5 up) and F#6 (E6 up),
tenor C5 (A#4 up) and D6 (C6 up), bass G#3 (F#3 up). The bass's low F3 is the F#3 take a semitone down.
Short notes: every semitone has two sources (a recorded staccato and a sustain's start) except the tenor's D6
(the C6 sustain's start, 2 up; the nearest recorded staccato is 3 away). `measurements.json` (`tables.<id>.stretch`)
lists what plays every semitone.

## Dynamics: velocity is level

Momentary-max loudness (LUFS, 400 ms) of one dry note, held 2 s (`sustain`) or 0.25 s (`staccato`), at the three
registers `music/tools/dynamic_tables.py` uses and over every semitone (`recorders_tables.py`, `measurements.json`).

**`recorder_soprano`** (C5-C7)

| velocity | 20 | 36 | 50 | 64 | 78 | 92 | 96 | 108 | 127 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sustain F#5 | -33.0 | -30.2 | -27.8 | -25.4 | -23.0 | -20.6 | -19.9 | -18.8 | -17.2 |
| sustain C6 | -33.0 | -30.2 | -27.8 | -25.4 | -23.0 | -20.6 | -19.9 | -18.8 | -17.2 |
| sustain F#6 | -33.0 | -30.2 | -27.8 | -25.4 | -23.0 | -20.6 | -19.9 | -18.8 | -17.2 |
| sustain, every semitone: lowest | -33.3 | -30.5 | -28.1 | -25.7 | -23.2 | -20.8 | -20.1 | -19.1 | -17.4 |
| sustain, every semitone: highest | -33.0 | -30.2 | -27.8 | -25.4 | -23.0 | -20.5 | -19.9 | -18.8 | -17.2 |
| staccato F#5 | -38.5 | -35.7 | -33.2 | -30.8 | -28.4 | -26.0 | -25.3 | -24.2 | -22.6 |
| staccato C6 | -38.2 | -35.4 | -33.0 | -30.6 | -28.1 | -25.7 | -25.0 | -24.0 | -22.4 |
| staccato F#6 | -38.4 | -35.6 | -33.2 | -30.8 | -28.4 | -25.9 | -25.2 | -24.2 | -22.6 |
| staccato, every semitone: lowest | -39.5 | -36.8 | -34.3 | -31.9 | -29.5 | -27.1 | -26.4 | -25.3 | -23.7 |
| staccato, every semitone: highest | -38.1 | -35.3 | -32.9 | -30.4 | -28.0 | -25.6 | -24.9 | -23.9 | -22.2 |

**`recorder_alto`** (F4-F#6)

| velocity | 20 | 36 | 50 | 64 | 78 | 92 | 96 | 108 | 127 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sustain B4 | -33.0 | -30.2 | -27.8 | -25.4 | -23.0 | -20.6 | -19.9 | -18.8 | -17.2 |
| sustain F#5 | -33.0 | -30.3 | -27.8 | -25.4 | -23.0 | -20.6 | -19.9 | -18.8 | -17.2 |
| sustain C6 | -33.0 | -30.2 | -27.8 | -25.4 | -23.0 | -20.6 | -19.9 | -18.8 | -17.2 |
| sustain, every semitone: lowest | -33.3 | -30.5 | -28.1 | -25.7 | -23.3 | -20.8 | -20.1 | -19.1 | -17.5 |
| sustain, every semitone: highest | -33.0 | -30.2 | -27.8 | -25.4 | -22.9 | -20.5 | -19.8 | -18.8 | -17.1 |
| staccato B4 | -38.7 | -35.9 | -33.5 | -31.0 | -28.6 | -26.2 | -25.5 | -24.4 | -22.8 |
| staccato F#5 | -38.4 | -35.6 | -33.2 | -30.8 | -28.3 | -25.9 | -25.2 | -24.2 | -22.5 |
| staccato C6 | -38.6 | -35.9 | -33.4 | -31.0 | -28.6 | -26.1 | -25.5 | -24.4 | -22.8 |
| staccato, every semitone: lowest | -39.0 | -36.2 | -33.8 | -31.4 | -29.0 | -26.5 | -25.9 | -24.8 | -23.2 |
| staccato, every semitone: highest | -38.0 | -35.2 | -32.8 | -30.4 | -28.0 | -25.6 | -24.9 | -23.8 | -22.2 |

**`recorder_tenor`** (C4-D6)

| velocity | 20 | 36 | 50 | 64 | 78 | 92 | 96 | 108 | 127 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sustain F#4 | -33.0 | -30.2 | -27.8 | -25.4 | -23.0 | -20.6 | -19.9 | -18.8 | -17.2 |
| sustain C#5 | -33.0 | -30.2 | -27.8 | -25.4 | -23.0 | -20.6 | -19.9 | -18.8 | -17.2 |
| sustain G#5 | -33.0 | -30.2 | -27.8 | -25.4 | -23.0 | -20.6 | -19.9 | -18.8 | -17.2 |
| sustain, every semitone: lowest | -33.3 | -30.5 | -28.1 | -25.7 | -23.2 | -20.8 | -20.1 | -19.1 | -17.4 |
| sustain, every semitone: highest | -33.0 | -30.2 | -27.8 | -25.4 | -23.0 | -20.5 | -19.8 | -18.8 | -17.1 |
| staccato F#4 | -38.4 | -35.6 | -33.2 | -30.8 | -28.3 | -25.9 | -25.2 | -24.2 | -22.5 |
| staccato C#5 | -38.0 | -35.3 | -32.8 | -30.4 | -28.0 | -25.6 | -24.9 | -23.8 | -22.2 |
| staccato G#5 | -38.2 | -35.5 | -33.1 | -30.6 | -28.2 | -25.8 | -25.1 | -24.1 | -22.4 |
| staccato, every semitone: lowest | -39.3 | -36.6 | -34.1 | -31.7 | -29.3 | -26.9 | -26.2 | -25.2 | -23.5 |
| staccato, every semitone: highest | -38.3 | -35.5 | -33.1 | -30.6 | -28.2 | -25.8 | -25.1 | -24.1 | -22.4 |

**`recorder_bass`** (F3-F5)

| velocity | 20 | 36 | 50 | 64 | 78 | 92 | 96 | 108 | 127 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sustain B3 | -33.0 | -30.2 | -27.8 | -25.4 | -22.9 | -20.5 | -19.8 | -18.8 | -17.1 |
| sustain F4 | -33.0 | -30.2 | -27.8 | -25.4 | -23.0 | -20.5 | -19.9 | -18.8 | -17.2 |
| sustain B4 | -33.0 | -30.2 | -27.8 | -25.4 | -22.9 | -20.5 | -19.8 | -18.8 | -17.1 |
| sustain, every semitone: lowest | -33.3 | -30.5 | -28.1 | -25.7 | -23.2 | -20.8 | -20.1 | -19.1 | -17.4 |
| sustain, every semitone: highest | -32.9 | -30.1 | -27.8 | -25.4 | -22.9 | -20.5 | -19.9 | -18.8 | -17.2 |
| staccato B3 | -38.5 | -35.7 | -33.3 | -30.9 | -28.4 | -26.0 | -25.3 | -24.3 | -22.6 |
| staccato F4 | -38.7 | -36.0 | -33.5 | -31.1 | -28.7 | -26.3 | -25.6 | -24.5 | -22.9 |
| staccato B4 | -38.5 | -35.8 | -33.4 | -30.9 | -28.5 | -26.1 | -25.4 | -24.3 | -22.7 |
| staccato, every semitone: lowest | -39.1 | -36.4 | -33.9 | -31.5 | -29.1 | -26.6 | -25.9 | -24.9 | -23.2 |
| staccato, every semitone: highest | -37.9 | -35.1 | -32.7 | -30.3 | -27.8 | -25.4 | -24.7 | -23.6 | -22.0 |

* Every semitone of every id: a held note at velocity 96 is -20.14 .. -19.82 LUFS (the +-0.15 dB is the per-note
  variation the seed draws); the smallest step between two of 19 velocities is +0.34 dB, at every semitone, for
  held and short notes: no step down anywhere. Velocity 30 -> 120 is 13.5 dB, 20 -> 127 is 15.8 dB.
* A short note at the same velocity measures about 5.5 dB less on a 400 ms meter because it is 130 ms long, not
  because it is softer: its loudest 100 ms are within -0.5 .. +0.4 dB of the held note's steady level, at every
  semitone and for every take.
* **Pitch against level**: the same note at velocity 20, 64 and 127 differs by 0.02 cents at most; across a
  crescendo on one note the pitch moves by 0.04 cents. (On the instrument: 13.5 dB by breath alone would be about
  47 cents.)
* **How much the colour really changes**, velocity 30 -> 120 (13.5 dB): harmonic 2 gains 1.3 dB on the
  fundamental and harmonic 3 gains 2.0-2.1 dB (medians); the harmonic centroid rises by 1 % in the median (soprano,
  alto, tenor) and 4 % on the bass, 19 % at most (a tenor note whose 3rd harmonic is as strong as its
  fundamental). On most notes that is nothing one could hear as a change of colour: the upper harmonics sit 20 dB
  and more under the fundamental. Velocity is a fader with a trace of brightness. That is the honest size: the
  recordings hold one dynamic, and inside it the instrument's own colour moved by 1.34 dB per dB.
* `expr` works on held notes the same way: a crescendo 0.15 -> 1 rises 13.5 dB without ever falling back, a
  diminuendo to 0 ends in silence.

## Short notes: how a run lands at p and f

Runs of 16 notes up and down a fifth, from every third semitone of the range. Per cell: the notes' loudest 60 ms
against a held note of the same velocity (dB) / the run's momentary-max loudness against that held note (dB) /
note-to-note level spread inside a run, median (worst), dB.

| run (note length, dynamic) | soprano | alto | tenor | bass |
| --- | --- | --- | --- | --- |
| staccato 0.125 s p (velocity 45) | +0.3 / -0.4 / 1.2 (1.2) | +0.6 / -0.5 / 1.1 (1.2) | +0.5 / -0.5 / 1.3 (1.4) | +0.6 / -0.4 / 1.4 (1.7) |
| staccato 0.125 s f (velocity 105) | +0.3 / -0.4 / 1.2 (1.2) | +0.6 / -0.5 / 1.1 (1.3) | +0.5 / -0.5 / 1.2 (1.4) | +0.6 / -0.4 / 1.5 (1.7) |
| staccato 0.25 s p (velocity 45) | +0.4 / -2.2 / 1.2 (1.3) | +0.7 / -2.2 / 1.2 (1.4) | +0.6 / -2.3 / 1.2 (1.4) | +0.6 / -2.3 / 1.2 (1.6) |
| staccato 0.25 s f (velocity 105) | +0.3 / -2.2 / 1.2 (1.3) | +0.6 / -2.2 / 1.2 (1.5) | +0.6 / -2.3 / 1.2 (1.4) | +0.6 / -2.3 / 1.2 (1.6) |
| sustain 0.125 s p (velocity 45) | -0.5 / -1.5 / 1.1 (1.7) | -0.1 / -1.4 / 1.3 (1.8) | -0.1 / -1.6 / 0.9 (1.3) | -0.1 / -1.6 / 1.1 (1.2) |
| sustain 0.125 s f (velocity 105) | -0.5 / -1.5 / 1.1 (1.4) | -0.1 / -1.5 / 1.2 (1.8) | -0.1 / -1.6 / 0.9 (1.2) | -0.0 / -1.5 / 1.0 (1.1) |
| sustain 0.25 s p (velocity 45) | -0.0 / -0.6 / 0.5 (0.9) | +0.1 / -0.5 / 0.9 (1.5) | +0.1 / -0.6 / 0.6 (0.9) | +0.1 / -0.5 / 0.6 (0.7) |
| sustain 0.25 s f (velocity 105) | -0.0 / -0.6 / 0.4 (0.9) | +0.1 / -0.5 / 0.9 (1.3) | +0.1 / -0.6 / 0.6 (0.9) | +0.1 / -0.5 / 0.6 (0.7) |

* p and f are the same picture 13.5 dB apart: nothing in a run depends on the dynamic.
* A **staccato** run: each note's tone is as loud as a held note (+0.3 .. +0.7 dB); sixteenths at 120 (0.125 s)
  fill the 400 ms meter almost like a held note (-0.4 dB), eighths (0.25 s) leave gaps and read -2.2 dB.
* A **tongued** run (`sustain`, written lengths): sixteenths read 1.5 dB under a held note (each note spends a
  third of its 0.125 s rising), eighths 0.5 dB under.
* Notes inside a run differ by about 1 dB (1.8 dB at worst) because neighbouring notes are different recordings
  with different attacks.

## Colour (what the recordings bring, measured on the instrument's output)

| | soprano | alto | tenor | bass |
| --- | ---: | ---: | ---: | ---: |
| harmonic centroid / fundamental, over the range: min | 1.00 | 1.01 | 1.00 | 1.00 |
| median | 1.02 | 1.02 | 1.02 | 1.09 |
| max | 1.18 | 1.31 | 2.05 | 2.94 |
| strongest of harmonics 2-4 against the fundamental (dB): min | -35.5 | -35.1 | -37.3 | -36.7 |
| median | -23.6 | -23.0 | -20.7 | -16.5 |
| max | -14.1 | -7.9 | -0.7 | +10.3 |
| centroid step between neighbouring semitones: median | 1.002 | 1.003 | 1.003 | 1.005 |
| largest | 1.15 (C#5-D5) | 1.28 (F#4-G4) | 1.88 (F4-F#4) | 2.33 (G#3-A3) |
| centroid of a held note's first quarter second against its steady part (semitones): median | 0.06 | 0.14 | 0.10 | 0.16 |
| worst | 1.6 | 5.0 | 4.7 | 3.5 |

Mostly a nearly pure tone (centroid 1.02 x the fundamental). The exceptions are single recordings: the tenor's E4
(its 3rd harmonic as strong as the fundamental, and it only arrives after the attack), the bass's lowest notes (F3
to G#3 are the F#3 take: its octave is 10 dB over the fundamental). Between two recordings the colour can jump
(tenor F4 to F#4: the centroid 1.9 times apart); between the two semitones one recording serves it does not.

## Measurements (test_results.json; the four ids, soprano / alto / tenor / bass)

| check | value | limit |
| --- | --- | --- |
| pitch, every semitone held at p and f: worst mean (cents) | 0.73 / 0.74 / 0.87 / 0.77 | 5 |
| largest wander inside a held note, sd (cents) | 0.35 / 0.75 / 0.74 / 0.98 | 2 |
| pitch, every semitone staccato, 3 velocities x 4 repeats: worst (cents) | 2.84 / 2.48 / 2.81 / 2.47 | 5 |
| mean pitch of a note's first 20-100 ms, worst (cents) | 2.6 / 1.4 / 4.2 / 2.1 | info |
| held velocity 96 at every semitone, furthest from -20 LUFS | -19.85 / -19.82 / -19.84 / -19.85 | +-0.5 |
| velocity -> loudness at every semitone, 19 velocities: smallest step (dB), held | 0.34 / 0.34 / 0.34 / 0.34 | > 0 |
| the same, staccato | 0.35 / 0.34 / 0.34 / 0.34 | > 0 |
| dynamic range velocity 30 -> 120 (dB) | 13.5 / 13.5 / 13.5 / 13.5 | >= 10 |
| staccato: loudest 100 ms against the held tone (dB) | -0.44..+0.32 / -0.45..+0.30 / -0.43..+0.33 / -0.51..+0.32 | +-1 |
| staccato: 40 dB down after (s, longest) | 0.28 / 0.28 / 0.27 / 0.28 | 0.4 |
| onset: -20 dB point of a held note (ms, worst) | 10 / 10 / 10 / 10 | 30 |
| onset: within 3 dB of the steady level (ms, worst) | 50 / 60 / 50 / 50 | 100 |
| isolated clicks in held notes at every semitone, slurs, a 14 s note, a dense 120 s part | 0 | 0 |
| note-off click score at every semitone, worst (dB) | 0.8 / 1.2 / 1.9 / 1.2 | 12 |
| release: 60 dB down after (s); buffer end | 0.23; digital silence | 0.4; -70 dBFS |
| slurs, 72 joins over the range: worst click score (dB) | 1.1 / 0.3 / 1.3 / 0.6 | 12 |
| slurs: deepest level dip at a join (dB) | 1.5 / 1.6 / 1.6 / 1.5 | 3 |
| slurs: old pitch left 60-120 ms after a join (dB) | -39.6 / -31.1 / -30.3 / -29.2 | -15 |
| slurs: aperiodicity 60-260 ms after a join (YIN) | 0.01 / 0.01 / 0.00 / 0.00 | 0.2 |
| slurs: worst pitch of a slurred note (cents) | 0.82 / 0.77 / 0.82 / 1.21 | 5 |
| a slur against the same two notes tongued: lowest 5 ms level at the join (dB) | -1.8 vs -7.1 / -1.0 vs -10.2 / -0.6 vs -13.9 / -1.2 vs -8.1 | > -3 vs < -3 |
| eight repeated notes, every semitone: neighbours that are one take replayed, staccato / tongued | 0 / 0 (all four) | 0 |
| eight repeated notes: level spread (dB, worst), staccato | 0.41 / 0.58 / 0.57 / 0.48 | 2 |
| the same, tongued held notes (first 120 ms) | 0.40 / 0.56 / 0.48 / 0.54 | 3 |
| 14 s note: loudness swing (dB) / pitch range (cents) | 0.02 / 1.5, 0.01 / 1.0, 0.01 / 1.3, 0.01 / 1.6 | 1 / 4 |
| level at the end of a 0.4 / 1 / 3 / 8 s note: largest difference (dB) | 0.08 / 0.04 / 0.14 / 0.10 | 1 |
| straight by default: 3-9 Hz pitch movement of a held note (cents) | 0.07 / 0.05 / 0.05 / 0.08 | 1 |
| `vib` = 1: depth (cents) / rate (Hz) / level (dB) | 5.7 / 5.41 / 1.5 (all four) | 4.5-7.5 / 4.8-5.9 |
| energy below 0.6 f0 (dB, worst) | -50.4 / -53.2 / -59.2 / -51.6 | -40 |
| peak of a single note at velocity 127 (dBFS) | -16.9 / -15.7 / -16.4 / -15.5 | -3 |
| render 120 s of dense solo writing (s) | 1.1 / 1.1 / 2.0 / 1.8 | 30 |

Plus the standard battery of `core.testkit` (pitch probes, loudness spread 0.03-0.09 dB, reference level -20.1 LUFS,
DC, clipping, releases, determinism, range) and the consort rows: 422 rows, 0 failures.
`python music/vo.py golden`: 97/97 identical, also after re-rendering The Tithe's bassoon and clarinet tracks with
this folder in the registry. Nothing outside `music/instruments/recorders/` is changed.

**Exception to the standard battery** (explicit in `test_recorders.py`): staccato pitch is not in the battery's
list. Its spectral measure reads 0.6 s of a 0.2 s note (it still comes out within 0.9-3.5 cents, info rows); every
staccato semitone is measured by an energy-weighted pitch track instead (312-324 notes per id).

## Iterations (before -> after, measured)

Every step of the engine can be switched off (`create("recorder_alto", pitch_fix=False, ...)`), so each version is
measured by the same code: `recorders_tables.py`, `measurements.json` (`iterations`). All four recorders together,
every semitone (103); "a / b" is median / worst, in the two "min .. max" rows the two ends. v1-v4 play a repeated
tongued note from one take, so their spread in the row before last is only the seed's level variation.

| measure (all four recorders) | v1 | v2 | v3 | v4 | v5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| held: worst mean pitch (cents) | 10.65 | 0.87 | 0.81 | 0.81 | 0.8 |
| held: wander inside a 2 s note, sd (cents), median / worst | 2.5 / 6.01 | 0.22 / 0.84 | 0.2 / 0.98 | 0.2 / 0.98 | 0.19 / 0.98 |
| held: mean pitch of the first 20-100 ms, worst (cents) | 18.3 | 3.2 | 3.2 | 3.2 | 4.2 |
| held: pitch range inside an 8 s note (cents), median / worst | 17.1 / 44.3 | 1.6 / 12.5 | 1.25 / 4.9 | 1.25 / 4.9 | 1.25 / 4.9 |
| held: velocity 96 at every semitone, LUFS M-max, min .. max | -21.45 / -11.11 | -21.46 / -11.13 | -20.14 / -19.84 | -20.14 / -19.84 | -20.14 / -19.82 |
| held: loudness swing inside an 8 s note (dB), median / worst | 2.33 / 9.12 | 2.28 / 9.13 | 0.02 / 0.1 | 0.02 / 0.1 | 0.02 / 0.1 |
| held: level at the end of a 0.4 / 1 / 3 / 8 s note, largest difference (dB), median / worst | 1.59 / 12.99 | 1.58 / 12.97 | 0.01 / 0.82 | 0.01 / 0.82 | 0.03 / 0.83 |
| staccato: worst pitch (cents) | 15.9 | 3.1 | 2.85 | 2.85 | 2.85 |
| staccato: eight repeats, spread of each note's LUFS M-max (dB), median / worst | 0.62 / 2.79 | 0.62 / 2.8 | 0.62 / 2.41 | 0.53 / 1.11 | 0.53 / 1.11 |
| staccato: loudest 100 ms against the held tone (dB), min .. max | -2.16 / 4.79 | -2.15 / 4.76 | -0.52 / 0.33 | -0.52 / 0.36 | -0.52 / 0.36 |
| tongued repeats: neighbours that are one take replayed | 271 | 251 | 253 | 253 | 0 |
| tongued repeats: semitones with a single start | 103 | 103 | 103 | 103 | 0 |
| tongued repeats: spread of the first 120 ms (dB), median / worst | 0.26 / 0.32 | 0.25 / 0.36 | 0.25 / 0.31 | 0.25 / 0.31 | 0.28 / 0.56 |
| slurs: level dip at the join (dB), median / worst | 1.98 / 13.83 | 1.73 / 13.78 | 2.96 / 13.78 | 0.54 / 1.44 | 0.52 / 1.45 |

**v1: the recordings as they are**: one channel, each take tuned by its mean pitch and levelled by one number,
played straight through and looped after the attack, slurs crossfaded without alignment, short notes at their
recorded length, one start per note. The 10 dB of loudness spread and the 13 dB between the end of a short and a
long note are the room: the level at one microphone depends on where in the note you are. `audition/*_v1.*` is this
version.

**v2: pitch held.** The measured pitch curve is taken out. Worst mean pitch 10.7 -> 0.9 cents, wander inside a note
2.5 / 6.0 -> 0.2 / 0.8 cents, pitch range inside 8 s 17 / 44 -> 1.6 / 12.5 cents, staccato 15.9 -> 3.1 cents.
Found on the way: a short note of the low register starts on its octave or twelfth and ends on its fundamental,
and the two disagree by up to 20 cents. A curve tracked on one harmonic left the tenor's staccato E4 25.2 cents
and the bass's G3 19.7 cents off; reading every frame from the harmonic that is strongest there: 2.9 and 2.1.

**v3: level held, steady window.** The level is held from the end of the rise on, and the note moves into the
steadiest window of its take and loops there. Velocity 96 over all semitones -21.5 .. -11.1 -> -20.14 .. -19.84
LUFS, loudness swing inside 8 s 2.3 / 9.1 -> 0.02 / 0.1 dB, end of a short against a long note 1.6 / 13.0 ->
0.01 / 0.8 dB, pitch range inside 8 s 12.5 -> 4.9 cents at worst (the window is also where the pitch is calmest).
The short notes' reference became the time-domain level of their loudest 100 ms (a spectrum of 100 ms through a
Hann window had put them -2.4 .. +0.5 dB against the held tone): -0.5 .. +0.4 dB.
Three sustains failed here and were excluded by rule (noise between the harmonics above -27 dB): with them a slur
left the old pitch only 11 dB down (limit 15; now 29 at worst), a 14 s tenor C#5 wobbled 6.0 cents (now 1.3) and
the soprano's C7 carried -36.8 dB under 0.6 f0 (limit -40; now -50.4).

**v4: short notes of one length, slurs in phase.** The recorded staccatos last 0.11-0.27 s; cut to 130 ms of tone,
eight repeats of a note spread 0.5 / 1.1 dB on the meter instead of 0.6 / 2.4. The new note of a slur is put in
phase with the old one at the centre of the crossfade: level dip at a join 3.0 / 13.8 -> 0.5 / 1.4 dB.

**v5: a second tongued start, starts of one weight, one recording per semitone.** With one take per note, a
repeated tongued note was one attack played again: 253 of 721 neighbouring pairs measured as the same take
outright (the others were the same take too, told apart only by the seed's 0.8 cents of detune), and all 103
semitones had a single start. The recorded staccato of the pitch,
grafted onto the sustain for 85 ms, is a second real attack: 0 replayed pairs, 0 semitones with a single start.
The two starts differed by 0.6 / 2.4 dB in their first 120 ms; brought towards one weight: 0.3 / 0.6 dB.
(Holding that correction for 0.27 s lifted slow starts on the 400 ms meter: highest velocity-96 note -19.60 LUFS;
ending it after 0.14 s: -19.78.)
Two things the first v5 measurement showed, both fixed: a semitone between two recordings alternated between them
on a repeated note, and on the tenor's F4 the two were 2.7 times apart in harmonic centroid: now one recording per
semitone, with its two starts. And on a few takes the steady window had another colour than the attack (bass D4:
the 2nd harmonic 18 dB weaker, so a note changed 0.3 s in): the window search now also asks that harmonics 2 and 3
stand as they do just after the attack. Centroid of a note's first quarter second against its steady part, worst:
soprano 2.3 -> 1.6 semitones, tenor 11.9 -> 4.7 (the tenor's own takes change that much after their attack: 5.8
played straight through); alto 5.0 and bass 3.5 did not move (played straight through, without handover or graft,
those two notes read 3.1 and 1.1: there the handover is still what changes the note).

## Self-critique: what could not be judged by ear

Nobody has heard any of this. Every statement above is a measurement; these are the things only ears can settle,
most doubtful first.

1. **Is a note this steady still a recorder?** Pitch within 1 cent sd and level within 0.02 dB for 14 seconds is an
   organ pipe's steadiness. The breath noise and the take's small colour changes are still there, the player's
   breathing is not. A consort does play straight, but not like this. If it sounds synthetic, the first thing to
   try is to leave in part of the level movement (step 4) or of the pitch wander (step 3): both are one number.
2. **The handover 0.25 s into a held note** (attack, then a 60 ms crossfade into a window from seconds later). It is
   in phase and level-matched, and the search prefers a window of the attack's colour, but on single notes the
   centroid still moves by up to 5 semitones in the first quarter second. Where that is the take's own behaviour
   (tenor F4) it is real; where it is the handover (alto G4, bass A3) it may be heard as a note that changes after
   it starts.
3. **The loop.** 1.5-3 s of breath noise repeating under a long note. Measured: no click, no pumping (0.02 dB).
   Whether the repetition can be heard in a solo line is unknown.
4. **The grafted start**: 85 ms of the recorded staccato, then the sustain. Same pitch, phase-aligned, same level;
   whether the two recordings' attacks belong to one note in the ear is unknown. Without it a repeated note is a
   machine gun, so it stays unless it is heard to be worse.
5. **Neighbouring notes are different recordings** and differ in colour and in attack (table "Colour"; 1 dB note to
   note inside a run). On a real recorder notes differ too (forked fingerings), and nothing here says whether this
   is that or a patchwork. The tenor's E4 with its loud twelfth and the bass's lowest fourth with its loud octave
   are the first notes to check.
6. **Short notes cut to 130 ms** and laid over with a decay: even, but perhaps clipped. Slow, detached music may
   want the recorded lengths back (`STAC_BODY`).
7. **Slurs** are a 15-45 ms crossfade with an 8 % scoop. A finger slur on a recorder has a small click of its own
   (the hole opening); there is none here.
8. **One microphone.** Dual mono is safe and dull; the recordings' room is still in the dry signal (it was never
   separable), and the hall comes on top.
9. **The top of the soprano**: B6 and C7 are the A#6 take moved up (its own C7 take is too noisy to use), with the
   A#6 take's breath noise 27 dB under the tone above 2 kHz. Probably thin and airy.
10. **The vibrato** is synthetic (a sine with the measured rate, depth and level coupling). It is off by default.

Known weaknesses that are measured, not guessed:
* One dynamic: no real p or f colour. A crescendo is a fader with 2 dB of shelf.
* Staccato on the tenor's D6 has a single source (it replays).
* The bass's low F3 to G#3 are one recording (F#3), and its staccato F3 is the G3 take two semitones down.
* Level and pitch are held by riding gain and read rate: on the 5 % of a note where the recording dipped by
  10 dB the noise comes up by as much. The window search avoids those stretches for held notes; the first 0.25 s
  cannot avoid them.
* A slur into a note takes the note's steady window: the slurred note never has the take's own start, which is
  right, but two slurred notes of the same pitch class in one phrase start from nearly the same place (a random
  offset of up to 0.3 s).

## Sources and licence

Versilian Community Sample Library (VCSL), Versilian Studios LLC and contributors, CC0 1.0, pinned in
`music/libraries.json`: `Aerophones/Edge-blown Aerophones/Baroque {Soprano,Alto,Tenor,Bass} Recorder/`. Everything
else (the pitch and level holding, grafts, loops, vibrato) is our own code. No other samples, impulse responses or
presets. Nothing was downloaded.

## Files

| file | what |
| --- | --- |
| `instrument.py` | the four ids (`INSTRUMENTS`) |
| `recorders_engine.py` | preparation of a take (`Sustain`, `Shot`, `Graft`) and the player (`Recorder`) |
| `recorders_takes.py` | inventory of the VCSL files, access to `calibration.json` |
| `recorders_calib.py` -> `calibration.json` | per take: channel, steady window, onset, pitch curve, harmonics, noise, exclusions; the summary |
| `recorders_metrics.py` | the measurements (pitch track, K-weighted levels, slur junction, attack difference ...) |
| `test_recorders.py` -> `test_results.json` | the tests |
| `recorders_tables.py` -> `measurements.json` | velocity tables, runs, colour, stretch, the iterations |
| `recorders_audition.py`, `make_audition.py` -> `audition/` | each recorder alone (scale tongued and slurred, a tune, fast tonguing, three dynamics, swell, vibrato, lowest and highest note) and a four-part consort passage; `_v1` = the recordings as they are, `_v5` = now |

No disk cache of its own: takes are prepared in memory (about 1 s per instrument); `core.samples` caches the files
as it does for every instrument.
