# ukulele_banjo: ukulele, banjo

Two fretted, plucked instruments from two thin CC0 sources: a tenor ukulele (FreePats: 13 notes, one take, one
dynamic) and a banjo (ganjo: 61 files of a **six-string guitar-banjo**, not a five-string banjo). Both are played
through a string model: every note sits on a string, rings until it is stopped or its string is plucked again,
chords can be strummed, and velocity changes level **and** colour. The colour of soft and loud strokes is
**modelled, not recorded** (both sources hold one dynamic).

```
python music/instruments/ukulele_banjo/test_ukulele_banjo.py         # 266 checks, exit 0 = pass (~65 s, 1 process)
python music/instruments/ukulele_banjo/test_ukulele_banjo.py banjo   # one id
python music/instruments/ukulele_banjo/make_audition.py              # audition/<id>_v<N>.wav/_dry.wav/.png/.json
python music/instruments/ukulele_banjo/ukulele_banjo_calibrate.py    # re-measure calibration.json (~2 min)
python music/vo.py test ukulele_banjo
```

| id | articulations | sounding range | strings (= polyphony) | tail |
| --- | --- | --- | --- | --- |
| `ukulele` | `sustain`, `staccato`, `chuck`, `tap` | C4-D6 (60-86) | 4: G4 C4 E4 A4 (re-entrant) | 0.5 s |
| `banjo` | `sustain`, `staccato` | E2-D5 (40-74) | 6: E2 A2 D3 G3 B3 E4 (`params.tuning = "open_g"`: 5: g4 D3 G3 B3 D4, then D3-D5) | 0.5 s |

Family `plucked` (as the harp). Pitch is sounding pitch, chromatic, A4 = 440. The same `(notes, seed)` gives the
same samples. Output is dry and centred: the ukulele is a mono recording (both channels equal), the banjo a stereo
one. `describe()` carries two extra keys, `tunings` and `default_tuning`.

**For the lead** (nothing outside this folder was touched): suggested seats, not judged by ear: ukulele pan -0.30,
width 0.3 (it is mono: width does nothing), hall send -12 dB; banjo pan +0.30, width 0.5, send -12 dB (folding the
banjo to mono costs at most 0.43 LU on any note: measured). Both are close, dry, rhythmic instruments: more hall
blurs strums and rolls. Visual kind: `harp` is the nearest existing kind (plucked strings); a kind of its own would
be a schema change. The shared tables (`music/tools/dynamic_tables.json`, `music/perform/instruments.json`,
`music/perform/response.json`) and `CREDITS.md` are not refreshed here. Both libraries are already pinned and
credited; the force filter was fitted on two VCSL instruments (already credited), none of whose samples is played.

## Writing for them

**A note** is one pluck. `duration` is how long the string is left alone: at the written end the finger lifts and
the string is stopped (0.10-0.16 s on the ukulele, 0.07-0.12 s on the banjo, the upper partials first). Sooner than
that it ends only if **its string is plucked again** (a 16 ms choke that begins 4 ms before the new pluck) or, on
the ukulele, by a `chuck`. Written long, a note rings out by itself: the ukulele's low strings for about 3 s, its
top for 1 s; the banjo for 0.3 to 1.1 s (it is a short-ringing instrument).

**Strings.** Every note is put on a string of the tuning: the cheapest of not cutting a note that is still held,
a low fret, staying near the hand's last position and a small stretch inside a chord. So a scale written legato is
clean (each note on a string stops the one before), and notes on different strings ring over each other, as on
the instrument. Notes that start together (within 1 ms) are a chord: one string each. What is refused
(`PlayabilityError`): a note outside the range, more notes at once than strings, a chord with two notes that
need the same string (ukulele C4 + D4: both exist only on the C string). Notes that merely follow each other on
one string are never an error: the later one stops the earlier one, whatever its written length. `max_polyphony`
is the number of strings; overlapping written durations are not counted. `inst.fingering(notes)` returns string,
fret, the real pluck time and when and why each note stops (`off`, `choke`, `mute`): use it to see what a line
does.

| `params` | |
| --- | --- |
| `let_ring: True` | the note is not stopped at its written end: it rings until its string is plucked again or it has died away. **Write rolls and finger-picking with it** (or with long durations): a banjo roll in sixteenths with written sixteenth lengths is stopped after every note |
| `strum: "down"` / `"up"` | on the notes of one chord: the strings are plucked one after the other, down = from the string nearest the player's face (ukulele G4, banjo E2 or the short g4) to the first string, up = the other way. The first string is on the written start. An up stroke is lighter (0.88 of the dynamic) |
| `strum_ms` | milliseconds between neighbouring strings (0-80; default ukulele 11, banjo 8; a skipped string still takes its time). Each gap is jittered +-25 % (seeded); each later string is plucked 3 % lighter |
| `string` | force a string: 1 = the first string (the last a down strum reaches: ukulele A4, banjo E4 / D4), up to 4, 6 or 5 |
| `tuning` | banjo only, one per part: `"guitar"` (default: what was recorded) or `"open_g"` (see below) |
| `detune` | cents added to this note |

**`staccato`** is the damped stroke: the palm lies on the strings at the bridge. Everything decays from the pluck
on (T60 0.18-0.30 s on the ukulele, 0.16-0.28 s on the banjo; what lies above 2.2 x the fundamental, banjo 4.5 x,
within 60 ms). It is 5 dB under a ringing note of the same velocity (calibrated per pitch) and can be strummed too.

**`chuck`** and **`tap`** (ukulele) are the two recorded noises: the strum into damped strings and a knock on the
body. Their pitch is ignored (any pitch of the range is accepted; several written as one chord are one stroke).
A chuck stops every ringing string in 25 ms, a tap stops nothing. Velocity 96 puts their sample peak at -8 dBFS
(-25.8 LUFS momentary): they are short, loudness numbers flatter them.

**Velocity** 1-127 sets level and colour (tables below); `expr` only counts at the note's start (a pluck cannot
swell). A chord without `strum` is plucked together (the notes land within 3 ms, seeded).

**The banjo's two tunings.** The recordings are a guitar-banjo, so the default is its guitar tuning: six strings,
E2 upward. `params.tuning = "open_g"` (on any note of the part; all notes must agree) lays the same recordings out
as a five-string banjo: g4 (the short fifth string) D3 G3 B3 D4, lowest note D3. Use it for five-string idiom:
which notes ring over which, the drone on string 5, strums that begin with the high g. The sound is the
guitar-banjo's in both.

Writing tips: strummed ukulele chords read best as down strokes on the beats and lighter up strokes between, a
`chuck` on 2 and 4; a rest after a chord stops it, `let_ring` lets it ring through. Banjo rolls: sixteenths with
`let_ring`, patterns over three or four different strings; they stay even up to at least 208 to the quarter.
Banjo strums and thick `let_ring` textures above velocity 96 run into the output limiter (see the self-critique).
The banjo's G4, G#4 and everything from A4 up have one recording each (repeats differ only by the seeded
variation), and C5-D5 are a stretch: stay below C5 for exposed lines.

## What the sources hold (measured, `calibration.json` "takes")

**FreePats Ukulele 2026-08-11** (`freepats_ukulele`, CC0; a Flight Fireball tenor, one microphone). 13 notes: C4
D4 E4 F#4 G4 A4 B4 C#5 D#5 F5 G5 A5 C6, one take each, one dynamic, 48 kHz 24-bit mono FLAC, 1.1 to 3.25 s long,
plus `body-tap` (0.31 s) and `chuck` (0.16 s). High-passed at 190 Hz by its maker.
* Tuning: 9.0 cents flat to 8.2 sharp of the name (median 2.9 flat). Loudness as shipped: within 1.7 dB (the maker
  matched them), peaks -3.0 to -8.4 dBFS.
* Noise: the files end 60 to 73 dB under their peak. Hum at 135 and 212 Hz 41 to 44 dB under the strongest
  partial. The open E4 and G4 strings ring along in other notes, 26 to 42 dB down. Energy off the note's own
  partials: -29 to -40 dB of the whole.
* How long the notes ring: 20 dB down after 0.25 s (F#4) to 1.96 s (C4), 40 dB down after 0.48 s (C6) to 3.1 s
  (C4). Neighbours differ a lot (D4 1.45 s, E4 0.35 s): open and fretted strings, as on the instrument.
* The pluck is 2.0 to 4.9 ms into the file (C#5: 15.9 ms). Pitch in the first tenth of a second: 2.6 cents under
  to 4.2 over the ringing pitch.
* **F#4 is not used**: it holds two components 12 cents apart (a loud early one, a soft tail). The contract's two
  pitch windows read it 14.9 cents apart, 9.5 after the flattening. G4 plays F#4.

**ganjo** (`ganjo`, CC0, by itsclipping; an SX guitar-banjo). 61 WAV, 44.1 kHz float, stereo, 0.5 to 2.1 s long,
1 to 11 files per note. **It is a six-string guitar-banjo, not a five-string banjo**: a banjo body with a guitar
neck. Its open strings (read from the partials that ring along in every file) are D#2 G#2 C#3 F#3 A#3 D#4, about
30 cents sharp: a guitar tuned down a half step.
* Every file sounds **one octave below its name** ("A#4" is A#3; the maker's SFZ maps them so). Named notes,
  sounding: D#2-B2, C#3-C#4, D#4, G4, G#4, A#4, B4.
* Tuning: 6 cents flat to 57 sharp of the name, file by file (median 34 sharp), and the takes of one note differ
  by up to 48 cents. The maker's SFZ plays them uncorrected.
* Nearly every file is peak-normalised to 0 dBFS, so loudness as shipped spans 9.5 dB (-11.6 to -21.1 LUFS
  momentary). The right channel is 0.3 to 3.4 dB louder than the left (correlation 0.77 to 0.98). 4-15 Hz bumps
  25 to 40 dB down.
* The pluck is 0.1 to 21.8 ms into the file. Two takes begin with a low thump 2.2 and 4.6 ms before the pick
  leaves the string.
* The low strings' fundamentals are 30 to 50 dB under their strongest partial (a banjo head does not radiate
  80 Hz).
* How long the notes ring: 20 dB down after 0.11 to 0.52 s, 40 dB down after 0.24 to 1.09 s. What the files hold
  after that is other strings ringing along, tens of cents from the note.
* The pitch is not steady inside a take: the first tenth of a second is up to 24 cents (mean; 48 at the extreme)
  off the ringing pitch, mostly FLAT at first (a hard pluck presses the bridge into the head).
* **21 of the 61 files are not used** (each with its number in `calibration.json` and in
  `ukulele_banjo_takes.py: EXCLUDE`): 5 are the same recording twice (waveform correlation 0.998 or more), 1 is a
  natural harmonic, 1 is cut off 21 dB under its peak, 1 slides into the note from 140 cents below, 4 drift (the
  two pitch windows more than 5 cents apart even after the flattening), 6 have other strings ringing less than
  12 dB under the note (one holds a second, louder note), 2 beat (the envelope swells again by 7 dB while it
  decays), 1 is a much harder stroke than all the others. Used: **40 takes of 23 notes**.

**Which note comes from which recording.** A take is resampled so that its measured pitch lands on the note.
* Ukulele: the recorded notes play themselves (shifts of 0.01 to 0.09 semitone: their own tuning error). In
  between: C#4 = C4 +0.98, D#4 = E4 -0.94, F4 = E4 +1.06, F#4 = G4 -1.05, G#4 = G4 +0.95, A#4 = B4 -0.98, C5 =
  C#5 -0.97, D5 = D#5 -0.94, E5 = F5 -0.95, F#5 = G5 -0.93, G#5 = A5 -0.91, A#5 = A5 +1.09, B5 = C6 -0.96, C#6 =
  C6 +1.04, **D6 = C6 +2.04** (the top of the range is the C6 recording read 12.5 % faster).
* Banjo: the recorded notes are shifted by -0.57 to +0.03 semitone (the instrument was sharp). Notes without a
  usable recording (takes named by the note they sound): B2 = A#2 +0.63, C3 = C#3 -1.40 or A#2 +1.63, **G3 = the three F#3 takes +0.70 to +0.91**, D4 =
  C#4 +0.72 or D#4 -1.07, E4 = D#4 +0.93, F4 = D#4 +1.93 or G4 -1.97, F#4 = G4 -0.97, G#4 = G4 +1.03, A4 = A#4
  -1.57, B4 = A#4 +0.43, C5 = A#4 +1.43, C#5 = A#4 +2.43, **D5 = A#4 +3.43**. Takes per note: 12 notes have one,
  16 two, 7 three to eight (A#3: eight). A note with a single take borrows the neighbouring note's take as its
  second when that is within 1.6 semitones.

## How a note is made

1. **The take** (`ukulele_banjo_takes.py: prepared`): banjo channels brought to the same energy; a high-pass
   against sub-sonic bumps; the pluck found as the click of finger or pick (what lies above 1.5 kHz) and put
   exactly 2 ms into the take; **the pitch made steady** (the take's pitch is followed through time on its
   strongest partials and the take is read a little faster or slower, three passes); from 60 ms after the pluck a
   high-pass at 0.7 x the fundamental (the pluck keeps its body knock, the ringing part loses hum and the strings
   ringing below the note); banjo takes end where the note has fallen 42 dB under its peak.
2. **Tuning**: each take's pitch is measured as the contract's test measures it, on the rendered note, in both of
   its windows (0.12 s to the end; 0.03 to 0.6 s), and the midpoint is put on the note. The damped stroke has its
   own correction per take (-6.7 to +7.9 cents): it lets you hear only the first tenth of a second.
3. **Level**: every take is brought to the same loudness, half by its first 120 ms (what a fast roll lets you
   hear), half by its loudest 400 ms; one gain per instrument puts velocity 96 on the reference.
4. **Velocity** (`d = velocity / 127`). Level: `20 x 1.5 x log10(d / d_ref)` dB below velocity 96; above it
   `20 x 1.0` (ukulele) or `20 x 0.5` (banjo: its plucks peak 10 to 18 dB above their loudness). Colour: **the
   force filter**, a spectral tilt above the fundamental whose slope is proportional to the level change.
   **This is a model.** It is fitted to the only plucked instruments in the pinned libraries that were recorded
   at three dynamics: VCSL's Strumstick (a small fretted folk instrument, finger: 54 pairs of layers, for the
   ukulele) and Dan Tranh (a zither played with picks: 48 pairs, for the banjo). Per pair: the level difference
   and the difference of every partial. Result: 0.32 dB per octave for every dB of level from 1.4 x f0 (finger),
   0.20 from 2.0 x f0 (picks), over 6 octaves, limited to -6 .. +1.5 dB per octave. At velocity 40 the ukulele's
   C#5 is tilted by -3.65 dB per octave (its 12th partial 10 dB down against the fundamental), the banjo's A3 by
   -2.28 (5.5 dB). The filter's own loudness change is taken out again, so the level law holds to 0.01 dB.
   No Strumstick or Dan Tranh sample is played.
5. **Variation** (seeded): the banjo takes its takes in turn, never the same twice running. Both: a pluck-point
   comb (`y + a y(t - delta T0)`, a up to 0.26 on the ukulele, 0.20 on the banjo: partials move by up to 2.5 dB),
   +-0.7 dB on the first 25 ms, 0.25 dB (sigma) of level, 2 % (sigma) of force.
6. **Stops** as described above; a note still ringing where the render ends is faded into the end.
7. **Limits**: no single pluck peaks above -3.3 dBFS (a 4 ms dip at its peak; idle on the ukulele, up to 0.5 dB
   at velocity 96 and 1.9 dB at 127 on the banjo's peakiest takes); a look-ahead limiter at -1.5 dBFS on the sum.

## Measurements (`test_results.json`)

Velocity to loudness (momentary max, LUFS; one note, 2 s, seed 3) and colour (energy above the given frequency
re the whole note, dB):

| velocity | 10 | 20 | 30 | 40 | 50 | 64 | 72 | 80 | 88 | 96 | 104 | 112 | 120 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ukulele D4 | -49.0 | -39.9 | -34.7 | -30.9 | -28.0 | -24.8 | -23.3 | -21.9 | -20.7 | -19.6 | -18.9 | -18.3 | -17.7 | -17.2 |
| ukulele C#5 | -49.2 | -40.2 | -34.9 | -31.2 | -28.3 | -25.1 | -23.6 | -22.2 | -21.0 | -19.9 | -19.2 | -18.5 | -17.9 | -17.5 |
| ukulele C6 | -50.1 | -41.1 | -35.8 | -32.1 | -29.2 | -26.0 | -24.5 | -23.1 | -21.9 | -20.8 | -20.1 | -19.4 | -18.8 | -18.4 |
| ukulele C#5: above 1.9 kHz | -24.4 | -24.4 | -22.3 | -20.4 | -18.9 | -17.2 | -16.4 | -15.7 | -15.1 | -14.5 | -14.0 | -13.5 | -13.1 | -13.0 |
| ukulele C#5: sample peak dBFS | -37.2 | -28.2 | -22.8 | -19.1 | -16.2 | -13.1 | -11.7 | -10.4 | -9.1 | -8.0 | -7.4 | -6.7 | -6.1 | -5.7 |
| banjo F#2 | -51.3 | -42.2 | -36.9 | -33.1 | -30.2 | -26.9 | -25.4 | -24.0 | -22.8 | -21.6 | -21.3 | -21.0 | -20.7 | -20.5 |
| banjo A3 | -51.3 | -42.4 | -37.1 | -33.4 | -30.5 | -27.3 | -25.8 | -24.4 | -23.2 | -22.1 | -21.7 | -21.4 | -21.1 | -20.9 |
| banjo C5 | -51.7 | -42.7 | -37.4 | -33.7 | -30.8 | -27.6 | -26.0 | -24.7 | -23.4 | -22.3 | -21.9 | -21.6 | -21.3 | -21.1 |
| banjo A3: above 1.2 kHz | -21.1 | -18.4 | -16.9 | -15.8 | -15.0 | -14.1 | -13.6 | -13.2 | -12.9 | -12.6 | -12.3 | -12.0 | -11.8 | -11.7 |
| banjo A3: sample peak dBFS | -36.9 | -27.8 | -22.5 | -18.7 | -15.8 | -12.6 | -11.1 | -9.8 | -8.5 | -7.4 | -7.0 | -6.7 | -6.4 | -6.2 |

Every step is a step up (smallest: 0.49 dB ukulele, 0.21 dB banjo, between 120 and 127). Velocity 30 to 120: 17.0
dB (ukulele), 16.0 to 16.2 dB (banjo). Below velocity 20 the ukulele's tilt has reached its limit (-6 dB per
octave): softer still is only softer.

| | ukulele | banjo |
| --- | --- | --- |
| reference, velocity 96, median of every semitone | -20.05 LUFS | -21.49 LUFS (inside the contract's -20 +-2; its plucks are peaks) |
| loudness spread, every semitone / every note x every take | 1.53 / 1.53 dB | 1.33 / 1.46 dB |
| pitch, every note x every take (27 / 78), held-note window, worst | 1.82 cents | 3.73 cents |
| the same, plucked window / damped stroke, worst | 1.82 / 0.10 cents | 2.76 / 1.35 cents |
| pitch at velocity 30 and 127, worst | 1.61 cents | 2.38 cents |
| first 12-90 ms against the ringing part, per take: as recorded, worst / median | 4.2 / 0.8 cents | 18.7 / 3.8 cents |
| the same as played | 0.20 / 0.03 cents | 3.45 / 0.22 cents |
| damped stroke against a ringing note, median (range) | -4.9 dB (-6.4 .. -4.3) | -5.1 dB (-7.0 .. -3.9) |
| time to -20 dB, lowest / middle / highest note | 1.97 / 0.96 / 0.32 s | 0.49 / 0.16 / 0.11 s |
| largest swell inside a decay (a beat in the recording), any take | 0.3 dB | 4.0 dB (F#3; A#4_2: 3.3) |
| a note stopped at its end: 60 dB down after | 0.25 s | 0.21 s |
| next pluck on the same string: the first note 50-300 ms later | silent (-275 dB) | silent (-260 dB) |
| next pluck on another string: the first note | unchanged (0.0 dB) | unchanged (0.0 dB) |
| strum: audio against its notes placed at the planned times | -149 dB (one string 1 ms late: -3 dB) | -149 dB |
| strum gaps, written 12 ms, seed 4 | 14.7 12.1 14.9 ms | 14.7 12.1 14.9 9.5 12.6 ms |
| up stroke against down stroke | -1.07 dB | -0.88 dB |
| full strum against one note, velocity 96 | +5.5 dB | +5.8 dB |
| two plucks of one note: largest difference among partials 1-8 | 2.5 dB (waveform correlation 0.994) | 15.9 dB (two takes; correlation 0.52) |
| one note at velocity 127, every semitone: loudest sample peak | -4.0 dBFS | -3.3 dBFS |
| clicks away from plucks in the test phrase | 0 | 0 |
| 60 s of dense playing: render time | 2.3 s (780 notes) | 1.5 s (570 notes) |

Banjo rolls (five-string layout, forward roll over G, `let_ring`, 48 notes): every take alone starts within 1.0
ms of every other (onset read by a 1 ms spectral-flux detector, std 0.48 ms). Sixteenths at 132: 95 % of the
onsets within 1.56 ms of the grid at velocity 90 (std 0.86 ms, worst reading 2.1 ms) and at velocity 40 (std 1.31
ms; one reading of 5.5 ms on a take that reads on time alone: the detector, in soft overlapping notes). The first
60 ms of the notes vary by 0.65 dB (std) over the roll, one pitch from stroke to stroke by 0.8 dB at most. At 208
all 48 onsets are found and the limiter stays idle.

The auditions (`audition/ukulele_v1`, `banjo_v1`, `banjo_v1_open_g`: JSON committed, WAV and PNG not): scale,
arpeggio left to ring, strums down and up, a slow strum, a picked pattern, one phrase at velocity 36, 76 and 118,
the same damped, one note eight times; the ukulele adds chuck and tap. `find_clicks` reports 4 "clicks" in the
ukulele audition: they are its four body taps, alone in silence (a knock is a click).

## Iterations

| | what changed | before | after |
| --- | --- | --- | --- |
| 1 | **Screening and tuning by measurement.** As the maker's SFZ plays the ganjo: every file, by its name | banjo 6 flat to 57 sharp of the name, takes of one note up to 48 cents apart; ukulele -9.0 to +8.2 cents | every note x every take within 3.7 cents (banjo), 1.8 (ukulele) |
| 2 | **Roots measured through the instrument**, as the test reads them (midpoint of both windows), instead of from the partial series of the file | worst reading 20 to 25 cents (banjo: weak fundamentals, the test switches method) | 2.7 cents |
| 3 | **Banjo takes end with the note** (42 dB under the peak) | take "G4": the open G#3 string outlives the note, the held-note window reads 20.6 cents off | the tail is gone (that take was dropped later: it also drifts by 11 cents) |
| 4 | **Force filter**: one high shelf, then a tilt | the shelf fit ran into every limit of its grid (corner 8 x f0, the widest slope, the largest gain): the data is a steady slope, not a step | tilt 0.32 (finger) and 0.20 (picks) dB per octave per dB; residual of single partials 10.9 -> 10.0 dB and 7.3 -> 7.1 dB (see the self-critique) |
| 5 | **Damped stroke**: longer decay, the banjo keeps partials up to 4.5 x f0, own tuning per take, own level | banjo 6 to 14 dB under a ringing note (E2: 13 dB), pitch readings up to 14 cents off (G#3) and unreadable above G4 | 5 dB under (banjo -7.0 to -3.9, ukulele -6.4 to -4.3); every note x every take within 1.4 cents |
| 6 | **Pitch made steady** (three passes) | banjo: first tenth of a second up to 24.4 cents off (mean; 48 at the extreme), 5 takes needed more than 10 cents of staccato correction (up to 37.5); synthetic glide of 20.6 cents at 15 ms: one pass leaves 3.5 | worst take 3.5 cents (median 0.2); staccato corrections at most 7.9 |
| 7 | **Takes aligned on the click**, not on the first rise | the pick's click 0.6 ms before to 4.6 ms after the nominal pluck (takes "G5", "G#5_2"); roll at 132: onsets -4.7 to +4.1 ms off the grid | takes within 1.0 ms of each other; roll: worst reading 2.1 ms, std 0.86 ms |
| 8 | **Two beating takes dropped** ("B5", "G#5_2") | envelope swells again by 7.1 dB inside the decay | worst remaining 4.0 dB; price: G#4 and A4-D5 now come from one take each, D5 is +3.43 semitones instead of +2.96 |
| 9 | **Up stroke** 0.95 -> 0.88 of the dynamic | ukulele up against down: -0.09 dB (the taper favours the bright first string) | -1.07 dB |

## Self-critique

Nobody has heard any of this. What the numbers cannot tell:

* **Whether the screening kept the right takes.** "Other strings ring 10 dB under the note" and "beats by 7 dB"
  are measurements; whether a banjo player would call those takes lively or sour, I do not know. The limits (12 dB,
  5 cents, 4.5 dB) are mine. The one C#3 take is kept with other strings 12.9 dB under it, because nothing else
  plays C#3.
* **The force filter is a median trend, not a law.** It lowers the scatter of single partials between soft and
  loud recordings only from 10.9 to 10.0 dB (finger) and 7.3 to 7.1 dB (picks): two plucks differ mostly by where
  the finger lands, not by force. It is also weaker than the band medians of the same data (finger, partials 3-4:
  measured -0.76 dB per dB of level, filter -0.29). And it comes from a steel-strung Strumstick and a zither: a
  nylon-strung ukulele and a banjo head may answer force differently. Soft strokes are duller and softer; a real
  soft stroke also has less nail and a slower attack, which is not modelled.
* **The pitch flattening** removes what was wrong (takes 15 to 24 cents off for a tenth of a second) and also
  what was natural (a pluck that starts a few cents off and settles). Three takes still start 2 to 3.5 cents off.
  Whether the result sounds steady or sterile needs ears.
* **Shifted notes.** 15 ukulele notes are a neighbour a semitone away, D6 two; with them the open strings'
  faint ringing (E4, G4, 26 to 42 dB down) lands on wrong pitches. The banjo's G3, the open third string of a
  five-string and its most played note, has no usable recording and is the F#3 takes 0.7 to 0.9 semitone up; its
  top (C5 to D5) is one take up to 3.4 semitones up: brighter and shorter than a fretted note would be.

What a player would miss:

* **It is not a five-string banjo.** A guitar-banjo is darker and plunkier than a resonator five-string with its
  long thin strings; the `open_g` layout gives the five-string's ringing pattern and drone, not its sound. And
  this particular instrument was recorded out of tune with itself (in the low F#2 take, partials 3, 5, 6 and 7
  sit 51 cents above F#2, partials 2 and 4 only 13 to 21: I read that as the open F#3 string ringing along):
  single notes are corrected, the ringing of the other strings inside a take is not.
* **One dynamic, few takes.** The ukulele has one recording per note: repeated notes differ by a modelled
  pluck-point change of up to 2.5 dB per partial, not by a second pluck. A hard ukulele strum (nails, the strings
  slapping the frets) does not exist here; velocity 127 is the recorded stroke, 2.4 dB louder and a little
  brighter.
* **No left hand.** No hammer-on, pull-off, slide, bend or vibrato, no harmonics, no finger noise on the strings.
  The banjo's slides and hammer-ons are half its idiom.
* **Strums are tidy.** The strings follow each other at even, jittered gaps with a fixed taper; a real strum
  speeds up, misses strings, brushes the body, and an up stroke often takes only the top two or three strings
  (write those yourself). The 3 % taper and the 0.88 of the up stroke are guesses.
* **The damped stroke and the stopping finger are models** (two decay rates; a low-pass faded in): no buzz of a
  half-stopped string, no thud of the palm.
* **Sympathetic ringing** between the strings of a chord is only what the recordings happen to contain.
* **The banjo runs into the limiters.** Its plucks peak 10 to 18 dB above their loudness. At the reference level
  a single note at velocity 127 needs the pluck ceiling (up to 1.9 dB on the peakiest takes); a six-string strum
  at velocity 100 takes 1.2 dB of the output limiter, six strings plucked together at 127 2.5 dB, and a minute
  of rolls at velocity 84 with a strum at 96 on every bar up to 5 dB at the strums (without the limiters that
  minute peaks at +3.5 dBFS; 1.35 % of it lies within 50 ms of a sample the limiter has to hold; the ukulele's
  strummed minute: 0.17 %, 0.7 dB). The auditions: 3.4 dB (banjo), 2.2 dB (banjo, open G), 0.3 dB (ukulele). It
  is clean (0 clicks) but it flattens the accents. A lower reference level would cure it and leave the
  contract's window; taming each take's click would too, at the price of the banjo's snap. Not done: it needs
  ears.
* **The ukulele is a mono recording** of one small instrument in one room, high-passed at 190 Hz by its maker:
  the body's knock below the lowest note is thin.

## Files

| | |
| --- | --- |
| `instrument.py` | `INSTRUMENTS = {"ukulele", "banjo"}` |
| `ukulele_banjo_takes.py` | the recordings: inventory, what is left out and why, preparation, pitch flattening, measurements |
| `ukulele_banjo_player.py` | strings and fingering, strums, the pluck, stops, limits |
| `ukulele_banjo_common.py` | the force filter, loudness sums over spectra, the limiter, calibration I/O |
| `ukulele_banjo_calibrate.py` | writes `calibration.json`: takes, force fit, levels |
| `calibration.json` | every file's measurements (the excluded ones with the reason), the fit, the gains |
| `test_ukulele_banjo.py`, `test_results.json` | the tests and their numbers |
| `make_audition.py`, `audition/` | auditions (JSON committed) |

Nothing is cached on disk by this folder: preparing the takes costs 9 s (ukulele) and 11 s (banjo) once per
process and is kept in memory. `core.samples` caches the decoded files in `music/.cache/samples` under its own
key.
