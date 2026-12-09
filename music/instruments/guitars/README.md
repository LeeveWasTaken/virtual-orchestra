# guitars: guitar_electric, guitar_acoustic, guitar_classical, guitar_overdrive

Three guitars from three free libraries: a clean electric (a Gretsch hollowbody, the pickup signal as recorded),
a steel-string acoustic (an archtop, one microphone) and a nylon-string classical guitar (the University of
Iowa's anechoic recordings, cut into notes here). They are played as guitars: every note lives on one of six
strings, rings until it is stopped or its string is plucked again, chords can be strummed up or down, slurred
notes are hammer-ons and pull-offs, and a part that needs two notes on one string at once is rejected.

A fourth id, `guitar_overdrive`, is the clean electric guitar played through an amplifier that is our own signal
processing: the sound of a rock band's guitar, with three named sounds (crunch, rhythm, lead), power chords, palm
mutes, bends and vibrato. It has its own chapter below ("guitar_overdrive"); everything before that chapter is
about the three guitars as recorded, and is true of the overdriven one too where the chapter does not say
otherwise.

**Pitch is sounding pitch.** A guitar part is written an octave above its sound (treble clef, the low E string
is the E below the staff): a score from an engraving has to come down an octave before it reaches these ids.

```
python music/instruments/guitars/test_guitars.py                    # 546 checks, exit 0 = pass (about 2 min, 2 processes)
python music/instruments/guitars/test_guitars.py guitar_classical   # one id
python music/instruments/guitars/make_audition.py                   # audition/<id>_v<N>.wav/_dry.wav/.png/.json
python music/instruments/guitars/guitars_ampcheck.py                # the amplifier's numbers quoted below (about 2 min)
python music/instruments/guitars/guitars_calibrate.py               # re-measure calibration.json (about 6 min, 2 processes)
python music/instruments/guitars/guitars_iowa.py                    # the cut list of the 45 Iowa runs
python music/instruments/guitars/guitars_strings.py                 # stiffness and damping of the strings (nylon or steel)
python music/vo.py test guitars
```

| id | articulations | sounding range | polyphony | tail | recordings |
| --- | --- | --- | --- | --- | --- |
| `guitar_electric` | `sustain`, `legato`, `staccato`, `mute` | E2-D6 (40-86), 22 frets | 6 | 2 s | Karoryfer Black And Green Guitars, the green Gretsch (CC0) |
| `guitar_acoustic` | `sustain`, `legato`, `staccato`, `mute`, `dead` | E2-C6 (40-84), 20 frets | 6 | 2 s | Karoryfer Shinyguitar, microphone (CC0) |
| `guitar_classical` | `sustain`, `legato`, `staccato`, `mute` | E2-B5 (40-83), 19 frets | 6 | 2 s | University of Iowa MIS guitar (free for any use) |
| `guitar_overdrive` | `sustain`, `legato`, `staccato`, `mute` | E2-D6 (40-86), 22 frets | 6 | 2 s | the green Gretsch of `guitar_electric`, through our own amplifier |

Every range is what the recordings hold: nothing is played above the highest recorded fret. Family `plucked`,
like the harp. Velocity 1-127 sets level **and** colour. The same `(notes, seed)` gives the same samples. The
output is dry and **mono on both channels**: all three sources are mono (a pickup, one microphone, one
microphone in an anechoic room).

Files: `guitars_takes.py` (the recordings, preparation, measurements), `guitars_iowa.py` (cutting the runs),
`guitars_fingering.py` (strings and frets), `guitars_player.py` (the playing), `guitars_calibrate.py` and
`calibration.json` (every take measured), `guitars_strings.py` (string material), `guitars_audition.py`;
for `guitar_overdrive`: `guitars_amp.py` (the amplifier), `guitars_overdrive.py` (the instrument: denoising, the
shared amplifier, levelling, bends), `guitars_ampcheck.py` (its measurements).

## How it is played

**Strings.** Standard tuning E2 A2 D3 G3 B3 E4; string 1 is the high E, as guitarists count. Every note gets a
string and a fret before anything is rendered (`guitars_fingering.py`, no randomness): chords are searched as a
whole (all notes on different strings, at most 5 frets between the lowest and the highest stopped note), open
strings and the first position are home, a line climbs the neck only as far as its notes ask. An E major chord
comes out as 6/0 5/2 4/2 3/1 2/0 1/0, F major as the barre at the first fret, a D minor scale in the first
position. `inst.last_plan` holds string, fret, take and times of every note of the last render.

**A note rings until it is stopped.** `duration` is how long the finger holds the note; at its end the string
is stopped (60 dB down in 0.16 s on the low E, 0.07 s at the top; no click). With `params.ring = True` the
note is left to ring: until its string is plucked again or the sound has died (the render always ends silent).
A pluck on a string that still sounds ends the old note there within 12 ms, as the finger or the pick does;
a pluck on another string leaves it alone. The engine prefers a free string to one that is ringing.

**What a player cannot do is rejected** (`problems()`, `PlayabilityError`): a pitch outside the range, seven
notes at once, two notes that need the same string at the same time (E2 with F#2; or a note whose only strings
still hold written notes: the message names the string and the note), a chord that needs a stretch of more
than 5 frets, a `params.string` that does not have the pitch. Overlaps under 60 ms count as legato fingering,
not as a conflict; a note written with `ring` never blocks its string.

**Articulations**

* `sustain`: a pluck (pick on the electric and the archtop as recorded, fingers on the classical guitar).
* `legato`: a hammer-on (upwards) or pull-off (downwards) from the note before it, on the same string: the
  most recent note still sounding or ended within 40 ms of its start, if the new pitch lies within 5 frets on
  that string or one of the two is the open string. It is 2 dB softer than a pluck at the same velocity and has
  far less pluck noise. The electric guitar plays its **recorded hammer-ons** (for pull-offs too: the library
  has none); the other two play a softer take of the note with the first 30 ms low-passed in (derived, our
  processing). A legato note with nothing to slur from, or out of reach, is an ordinary pluck.
* `staccato`: an ordinary pluck stopped after 0.14 s (low E) to 0.10 s (top), 60 dB down 0.22 s later. The
  written duration does not matter.
* `mute`: palm mute. Darker from the start (8 dB of tilt), everything above 2.5 x the fundamental gone within
  70 ms, the rest decaying in 0.5 s (low E) to 0.16 s (top). Derived from the ordinary takes.
* `dead` (acoustic only): the recorded left-hand-muted strings, one per string, five takes each: a pitchless
  "chk". The pitch only says which string (through the fingering); strummed dead chords use `params.strum`.

**Params**

| param | meaning |
| --- | --- |
| `ring` | `True`: do not stop the note at its end (let ring) |
| `strum` | `"down"` (low string first) or `"up"`: the notes that start together are spread over the strings. The written time is the FIRST string |
| `strum_ms` | time from one string to the next, 1-60 ms. Default by the chord's velocity: 18 ms (pp) to 6 ms (ff), so six strings take 91 ms soft and 40 ms loud; each gap varies by +-25 % with the seed; the last string is 1.2 dB softer than the first |
| `string` | 1-6: play the note on this string (1 = high E) |
| `detune` | cents added to this note |

A chord without `strum` is plucked together (the fingers: 0-4 ms apart, seeded). `expr` cannot shape a plucked
note: only its value at the pluck scales the dynamic.

**A chord shares the stroke.** Each of n notes that start together is lowered by 5 log10(n) dB: two notes by
1.5 dB each, six by 3.9 dB. A six-string strum is then about 4 dB louder than one string at the same velocity,
not 8 (measured: -16.5 to -17.0 LUFS against -20 at velocity 96). This is our model of one stroke spread over
several strings; it is also what keeps ordinary strums out of the limiter (iteration 3).

**Takes.** One pluck is one recorded take, never a mix of two (two plucks of one string beat against each
other). The recorded layer follows the dynamic, with a seeded crossover 0.06 wide (in velocity/127) around
each border. The first pluck of a note is its own first take; repeats go round the takes of that layer, and
never the same take twice in a row.

## What each source really holds (measured)

All files are mono 44.1 kHz. "Prepared" below means: converted to 48 kHz, high-passed (zero phase) at 0.7 x
the fundamental, cut from 2 ms before the pluck to where the decay meets the take's own noise, end faded.
Loudness is the momentary maximum (LUFS, as it sounds on both channels). The median is followed by the range.

### Black And Green Guitars (Karoryfer, CC0): 1,776 WAV, 24 bit

Two hollowbody electrics, the pickup signal: a green Gretsch Anniversary and a black Hofner Club, 888 files
each. Per guitar 47 chromatic notes; **the file names are written pitch** ("e3" sounds E2: measured, and the
library's own SFZ maps it so): E2 to D6 sounding.

| green | files | used | loudness | length (s) | time to -40 dB (s) | tuning (cents) |
| --- | --- | --- | --- | --- | --- | --- |
| ordinary `p` (2 takes per note) | 94 | 75 | -44.0 (-61.5..-30.3) | 3.8 (1.2..5.9) | 3.6 | +5.2 (-11.9..+21.2) |
| ordinary `mf` (4 takes; 2 from C5 up) | 168 | 168 | -30.1 (-41.1..-25.2) | 4.6 (1.9..5.8) | 4.2 | +6.2 (-11.5..+23.6) |
| ordinary `f` (4 takes; 2 from C5 up) | 168 | 168 | -22.4 (-31.2..-17.9) | 5.3 (2.7..6.9) | 4.8 | +7.0 (-13.9..+26.7) |
| hammer-on (2 takes) | 94 | 88 | -29.3 (-46.5..-21.5) | 3.5 (1.9..6.2) | 3.2 | +6.2 |
| staccato (4 takes, one dynamic) | 188 | 0 | -23.0 (-32.4..-16.7) | 0.5 (0.4..1.0) | 0.3 | see below |
| release noises (4 takes) | 188 | 0 | -32.7 | 0.4 | | |

* **The green guitar is `guitar_electric`.** The black one is not offered: its takes are cut off while the
  string still rings (raw files: `mf` 2.6 s median, 2.1 s to -20 dB; `p` 1.9 s; the green `mf` 4.9 s), so a
  note left to ring would end with the file; and it has no hammer-ons (it has plucks behind the bridge
  instead, 66 files). Its other numbers: `f` -20.0, `mf` -23.9, `p` -35.5 LUFS, tuning within +-16 cents.
* **Noise.** The pickup hisses: -78.6 dBFS above 5 kHz in every take, whatever the note. The softest `p` takes
  are recorded at -40 to -61 LUFS, only 19-27 dB over that hiss: **19 `p` takes are not used** (11 notes: A#2
  and ten from E4 up); those notes play their neighbour's `p` take or their `mf` takes darkened instead. In the
  takes that are used, `dehiss` turns the band above 5 kHz down by up to 18 dB wherever it holds only hiss
  (iteration 5).
* **Six hammer-on takes are not used**: both C6 takes sound B5 (-104 and -100 cents), the C#6 and D6 takes
  read 60 to 161 cents off or die away in 0.2 s (every sound hammer-on rings 1 s or more to -20 dB). C6 borrows
  B5's hammer-ons a semitone up; C#6 and D6 are derived like the other guitars' hammer-ons.
* **The 188 staccato takes are not used** (iteration 1): in tune while they sound (within +-33 cents, like
  the ordinary takes), but once the string is stopped what is left wanders: 51 cents from the note in the
  median 0.16-0.30 s after the pluck, 147 cents at the 90th percentile, 214 at most. And they have one dynamic.
* The release noises are not used either (see the self-critique). `fb_bkg` and `fb_micro` (feedback) neither.
* Colour: the tilt (see "Level and colour") from `p` to `mf` is 11.0 dB in the median, from `mf` to `f` 10.6 dB.

### Shinyguitar (Karoryfer, CC0): 846 WAV, 24 bit

An archtop with steel strings, every stroke recorded twice at once: the microphone (`Samples/acoustic`, 423
files, used here) and the magnetic pickup (`Samples/electric`, 423 files, not used: its loudest layer is
clipped, median peak 0.00 dBFS). File names are sounding pitch.

* 17 notes, **not chromatic**: C#2, E2, then every minor third from F#2 to C6 (F#2 A2 C3 Eb3 ... A5 C6).
  The C#2 (the low string tuned down, 16 takes) lies below a guitar's range and is not used.
* Four dynamic layers `vl1`-`vl4` with **four** takes each (the brief said five: the releases and mutes have
  five): 272 ordinary takes, 256 used.

| layer | loudness | peak over loudness (dB) | length (s) | time to -40 dB (s) | tuning (cents) |
| --- | --- | --- | --- | --- | --- |
| `vl1` | -23.8 (-31.4..-19.1) | 6.9 | 5.8 (2.1..7.7) | 3.9 | -2.2 (-9.4..+3.3) |
| `vl2` | -19.1 (-24.1..-16.5) | 9.3 | 6.1 | 3.7 | -1.4 (-7.9..+5.3) |
| `vl3` | -17.6 (-22.1..-15.1) | 11.2 | 6.2 | 3.5 | +0.4 (-5.0..+6.8) |
| `vl4` | -15.7 (-21.7..-11.4) | 14.0 | 6.0 | 3.1 | +0.7 (-9.1..+7.9) |

  The layers are only 8 dB apart in level (the library is levelled) but far apart in colour: the tilt between
  them is 11.4, 10.9 and 2.2 dB. The loudest layer is the peakiest: 14 dB of peak over loudness.
* 30 dead strokes (`mute_string1`-`6`, five takes; string 1 of the library is the low E: its spectrum peaks at
  258 Hz, string 6 at 1,023 Hz) are the `dead` articulation. Not used: 85 release noises, 20 strummed dead
  chords (`mute_strings1`-`4`), 16 knocks on the body (`perc`, clipped: 21 samples at full scale in the first).
* Noise: hiss above 5 kHz -86 to -89 dBFS, 51 dB or more under every take. Nothing excluded for noise.

### University of Iowa MIS guitar (free for any use): 45 AIFF, 16 bit

The zip holds 90 `.aif` entries; 45 are audio (`1644mono/`), the other 45 (`__MACOSX/`) are macOS resource
forks. Each file is a chromatic run on ONE string at one dynamic (`Guitar.<pp|mf|ff>.<string>.<range>.aif`,
6.8 to 131 s): a note is plucked, left to ring, and the recording is gated to digital silence before the next.

* **Cut into 352 notes** by `guitars_iowa.py` (117 `pp`, 118 `mf`, 117 `ff`): a pluck is a 5 ms level step
  of 14 dB or more; the segment's pitch (autocorrelation) says which note of the run it is; anything else only
  ends the note before it. Found on the way: 20 knocks, false starts and stray sounds (11 of them 0.3-0.7 s
  long, nine of those with a pitch near 270 Hz, between notes), one note missing (`pp`, low E string, fret 10), the `ff` run of the high E string
  ends at fret 18, and two `mf` notes are cut short by a noise after 2.1 and 2.6 s (F5 on string 1, G#3 on
  string 5).
* Every fret of every string: strings 6, 5, 2 and 1 to fret 19, strings 4 and 3 to fret 18 (fret 19 there is
  played by the fret-18 take, a semitone up).
* **Infrasound.** The raw files carry rumble below 15 Hz at -40 to -50 dBFS, as loud as the notes' tails: a
  note that seems to ring for 13 s in the raw envelope has left the audible band long before. The high-pass at
  0.7 x the fundamental removes it; prepared takes are 3.1 s long in the median (0.6 to 13.8 s).
* **The guitar is flat**: -20 cents in the median, between -47 and +7; by string (6 to 1): -34, -21, -20, -14,
  -14, -20 cents. Every take is retuned from its measured pitch.
* **The labels pp, mf, ff order the level, not the colour.** Loudness: `pp` -37.5 (-58.8..-19.6), `mf` -28.1
  (-41.7..-18.5), `ff` -22.7 (-39.5..-11.8): each label spans 23-39 dB, and of the three takes of one string
  and fret the `ff` one is not always the loudest. Brightness (energy under the colour ramp against the rest):
  `pp` -19.4, `mf` -19.0, `ff` -17.3 dB in the median, while takes of neighbouring frets differ by 5 dB
  (standard deviation). Of 291 pairs of takes of the same string and fret that differ by 3 dB or more in level,
  the louder one is the brighter one in 50 %: the measured tilt between the layers is 0.0 dB (`pp` to `mf`)
  and 1.2 dB (`mf` to `ff`). Where the player plucked seems to vary more than how hard.
* **12 `pp` takes are not used**: recorded at -52 to -59 LUFS, less than 35 dB over the 16-bit recording's
  noise (-87 dBFS above 5 kHz). Those notes play the neighbouring fret's `pp` take or their `mf` take.
* A dead spot: around G#3-A#3 the notes on strings 5 and 6 die quickly (string 5 frets 11-13: -40 dB in 0.3 to
  1.0 s, against 2-6 s lower down), and the spectral peak of the fundamental is unstable there. The body takes
  the string's energy near its own resonance. Left as recorded.

### Is the Iowa guitar a nylon-strung classical guitar?

The page does not say. The recordings say yes, on three counts (`guitars_strings.py` prints the numbers):

1. **Three wound and three plain strings.** A stiff string's partials run sharp (f_k = k f_1 sqrt(1 + B k^2));
   a plain string is far stiffer than a wound one at the same pitch. The same notes played on string 4 and on
   string 3 (`ff`): G#3 B = 2.4 against 9.4 (x 1e-5), A3 4.6 against 11.6, A#3 3.4 against 9.3, B3 7.6 against
   15.4 (G3 itself: 4.9 against 4.4, the one pair that does not show it). Median over frets 0-4: string 4
   2.7, string 3 9.4. So string 4 is wound and string 3 is plain: the classical set (three wound, three plain).
   A steel-string acoustic set has a wound third string.
2. **The upper partials die like nylon.** On the plain strings the partial near 4 kHz falls by 110 dB per
   second in the median (2 kHz: 38 dB/s); on the steel-strung archtop 27 dB/s (19), on the electric 43 dB/s
   (23): two and a half to four times faster.
3. **19 frets.** The runs end at fret 19 on four strings (18 on the other two). A classical fingerboard has 19
   frets; a steel-string acoustic has 20, an electric 21 or more.

Also: its wound bass strings are far less stiff than steel-cored ones (B = 6.2, 0.6, 2.7 against 34 and 36 on
the archtop's low strings and 18 and 9 on the electric's), as nylon cores are. This is inference from sound,
not documentation; nothing in the recordings contradicts it.

## What is stretched, and by how much

| id | takes | pitch shift | retuning |
| --- | --- | --- | --- |
| `guitar_electric` | chromatic: every note has its own takes | 0. A layer with fewer than three usable takes (always `p`, and `mf`/`f` from C5 up) also draws on the takes a semitone below and above: 36 % of the takes a note can draw on are a semitone away | up to 27 cents |
| `guitar_acoustic` | one sampled note per minor third | at most 1 semitone: a third of the notes are the sample itself, two thirds one semitone from it | up to 9 cents |
| `guitar_classical` | every string and fret | 0 for the first pluck; repeats also use the takes of the fret below and above on the same string, a semitone away (so a repeated note has three takes) | up to 47 cents (the flat guitar) |

Hammer-ons (electric): own takes and those a semitone either side. Nothing is shifted further than a semitone,
and no note lies outside the recorded frets.

## Pitch: measured as a tuner does

Every take's pitch is the **period of its waveform** (`core.analysis.measure_f0(..., method="yin")`), not the
spectral peak of its fundamental, and the tests measure the same way (the battery with `pitch_method="yin"`).
The reason is in the recordings: on the low strings of the two acoustic guitars the fundamental couples with
the body, and its spectral peak wanders with the analysis window while the period does not. One archtop take
(A2, `vl4`): the fundamental's peak reads -1.1, +4.8, -17.1 and -11.8 cents in four windows, the period +1.4,
-0.5 and -1.7 in the three long ones. Over the takes in use the two measures differ by 1 to 2.5 cents in the
median, at the 90th percentile by 5 (electric), 9 (archtop) and 9 (classical), at most by 7, 17 and 27 cents. Where
the fundamental is steady (the electric), the period reads 2 cents sharper than the fundamental in the median
(stiff strings: the upper partials run sharp), up to 7 on the low wound strings: tuned by the period, those
fundamentals sit that much flat. That is how a guitar tuned with a tuner sounds.

A string plucked hard starts sharp: over its first 0.2 s a take reads 2.0 (electric), 3.8 (archtop) and 1.9
cents (classical) higher than over 1.6 s in the median, up to +11 (electric `f`), +20 (archtop `vl4`) and +13
cents (classical `ff`). `staccato`
is tuned by the first 0.2 s, `mute` by the period of the low-passed take, everything else by the first 1.6 s.

Results (worst of all): sustain at every semitone and every recorded layer 2.7 cents (electric, 141 notes), 2.4
(acoustic, 135), 1.2 (classical, 88); every fret of every string of the classical guitar 3.5 (120 places);
staccato 0.6 / 0.9 / 2.3; mute 2.7 / 2.1 / 4.1; hammer-ons 3.4 / 2.0 / 1.1.

## Level and colour

**Level.** Every pluck is brought to its target by measuring the equalised take (momentary max, the contract's
measure): -20 LUFS at velocity 96; below it 26 dB per unit of velocity/127, above it 8 dB. The reference holds
at every semitone (spread 0.0 dB without humanising; with it each pluck varies by 0.25 dB). A single note at
velocity 127 peaks at -5.2 (electric), -3.3 (acoustic) and -3.3 dBFS (classical): the peakiest takes are held
at -3.3 dBFS by a 1.5 ms limiter on the attack alone.

**Colour.** Calibration measures, per pitch, the tilt (dB along a ramp from 2 x the fundamental to four times
that) which turns the average take of one recorded layer into the average take of the next. A take played at
a dynamic between two layers gets its share of that tilt, so the colour does not jump where the layer changes,
and it keeps moving below the softest layer (at most 9 dB) and above the loudest (5 dB). Measured at the
borders: the recorded layers are 3.1 and 2.7 dB apart in brightness on the electric, 3.5, 4.0 and 2.4 dB on
the acoustic; across a border the step is -0.2 and +0.8 dB, and +0.5, +0.7 and +0.8 dB. Loudness steps by
0.25 dB there, the same as anywhere else.

The classical guitar is different: its recorded layers do not differ in colour (above). A tilt of 4 dB per
layer is **our own model** there (a harder pluck excites the upper partials more), about a third of what the
two steel-string guitars measure. Everything else about its dynamics is the recordings.

Measured, three pitches and two takes each, no humanising (brightness: energy under the colour ramp against
the rest, first 0.4 s; higher is brighter):

| velocity | 8 | 20 | 32 | 44 | 56 | 68 | 80 | 96 | 104 | 112 | 120 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `guitar_electric` loudness (LUFS) | -38.0 | -35.6 | -33.1 | -30.6 | -28.2 | -25.7 | -23.3 | -20.0 | -19.5 | -19.0 | -18.5 | -18.1 |
| brightness (dB) | -15.3 | -14.6 | -13.7 | -12.8 | -12.0 | -11.2 | -10.4 | -8.7 | -8.3 | -7.9 | -7.5 | -7.3 |
| `guitar_acoustic` loudness (LUFS) | -38.0 | -35.6 | -33.1 | -30.6 | -28.2 | -25.7 | -23.3 | -20.0 | -19.5 | -19.1 | -18.6 | -18.2 |
| brightness (dB) | -13.0 | -11.7 | -10.3 | -7.3 | -6.3 | -5.6 | -4.9 | -4.3 | -4.3 | -4.0 | -3.8 | -3.5 |
| `guitar_classical` loudness (LUFS) | -38.0 | -35.6 | -33.1 | -30.6 | -28.2 | -25.7 | -23.3 | -20.0 | -19.5 | -19.0 | -18.5 | -18.1 |
| brightness (dB) | -21.9 | -21.4 | -20.9 | -20.5 | -18.9 | -18.4 | -18.0 | -15.8 | -15.4 | -15.1 | -14.8 | -14.5 |

Loudness rises at every step (smallest 0.37 dB), 17 dB from velocity 20 to 120; brightness rises at every
step too (smallest +0.04 dB), +7.1, +8.0 and +6.6 dB from velocity 20 to 120. Above velocity
96 a guitar gains little level and goes on getting brighter. The acoustic's largest brightness step, 3 dB
between velocity 32 and 44, is its softest layer handing over to the second.

Other measurements: a stopped note is more than 100 dB down 0.3 s after its end; a note left to ring has lost
3 to 6 dB by then. Natural decay at velocity 96, seconds to -20 / -40 dB: electric A2 3.8 / 5.1, D#4 2.1 / 4.9;
acoustic A2 0.65 / 2.8, D4 1.1 / 2.6; classical A2 0.17 / 1.5 (the `mf` open A string: a strong snap, then the
ring), C#4 0.73 / 1.8. A string plucked again: its old note is silent within 30 ms; a pluck on another string
costs the ringing note 1.5 to 2.7 dB over the same time (its own decay). Strums: the strings sound 0.4
to 3.7 ms after their planned time, gaps of 12.0 ms exactly without humanising. Hammer-ons: 14.5 (electric,
recorded), 21.5 and 16.9 dB (derived) less energy above 2.5 kHz in the first 12 ms than a pluck. Staccato: 30 dB
down after 0.17 to 0.21 s. Mute: 0.08 to 0.19 s, and 2.2 to 8.6 dB darker than the open note. Hiss above 5 kHz
under a velocity-24 note: -80.6 (electric), -90.7, -92.8 dBFS. Auditions: 308 to 364 notes each, 0 clicks,
limiter idle. Speed: 52 notes of a phrase in 0.12 s once the takes are loaded (a take costs 10-30 ms to load).

## guitar_overdrive

The green Gretsch of `guitar_electric` through an amplifier: what a rock band's guitar sounds like, which the
orchestra could not make. The guitar is the one described above (the same takes, strings, frets, fingering,
strums, let-ring, palm mutes, staccato, and the same things a player cannot do). The amplifier is our own signal
processing (`guitars_amp.py`): no impulse response, no preset and no circuit model from anywhere.

```
python music/instruments/guitars/test_guitars.py guitar_overdrive   # 230 rows, about 2 min
python music/instruments/guitars/make_audition.py guitar_overdrive
python music/instruments/guitars/guitars_ampcheck.py                # this chapter's other tables
```

Sounding pitch E2-D6, six notes at once, family `plucked`, tail 2 s, mono on both channels (one amplifier, one
loudspeaker, one microphone). Articulations `sustain`, `legato`, `staccato`, `mute`.

### How it is played

| param | meaning |
| --- | --- |
| `sound` | `"crunch"`, `"rhythm"` (the default) or `"lead"` |
| `gain` | dB added to the first stage, -18..+6 (0). It changes the distortion, not the level |
| `tone` | -1..1 (0): the treble control, 6 dB of shelf at the tone stack and 2 dB of presence either way |
| `noise` | 0..1 (0): the amplifier's own hiss and 50 Hz mains hum, seeded. At 0 there is silence between notes |
| `bend` | `[[seconds, semitones], ...]` from the note's start: the string is bent up, 0 to 4 semitones, linear between the points, held after the last |
| `vibrato` | a depth in cents, or `{"depth": cents, "rate": Hz, "delay": seconds}` (rate 5.5, delay 0.18): the string is bent up and back, so the pitch swings between the written note and `depth` above it |
| `ring`, `strum`, `strum_ms`, `string`, `detune` | as for the other guitars |

**The amplifier is set by the notes.** `sound`, `gain`, `tone` and `noise` of a stroke hold from that stroke
until the next one. A note that does not say uses the instrument's defaults: rhythm, 0, 0, 0
(`create("guitar_overdrive", sound="lead")` changes the default; the renderer makes instruments without options,
so a part names its sound on its notes). A change between two strokes is a crossfade of 16 ms, centred 10 ms
before the new stroke, like a channel switch. Measured: a crunch note followed by a lead note is, before the
switch, the crunch note alone (-275 dB of difference) and after it the lead note alone (-142 dB).

| sound | what it is | gain of the stages (dB) | bass cut in front | compression at vel 96 | distortion at vel 32 / 96 | A2 holds its level |
| --- | --- | --- | --- | --- | --- | --- |
| `crunch` | a small amplifier turned up until it just breaks: clean when the strings are touched, a bark when they are hit. For full chords | 13, 7 | 110 Hz, -3 dB | 4.5 dB | -23.0 / -7.3 dB | 2.2 s |
| `rhythm` | a rock band's rhythm guitar: a full overdrive. For power chords and palm mutes | 21, 11, 7 | 260 Hz, -9 dB | 14.7 dB | -7.0 / -3.1 dB | 3.3 s |
| `lead` | a pedal with a mid hump (800 Hz, +7 dB) into a high-gain amplifier: every note is held at the limit. For single-note lines | 26, 13, 10 | 300 Hz, -10 dB | 29.9 dB | -3.4 / -2.7 dB | 5.4 s |

Compression: how many dB the amplifier holds a note back (the loudness it would give the note if it stayed
linear, minus the loudness it gives). Distortion: the share of the output that is not the linearly amplified
guitar (-40 dB is clean, above -3 dB most of what sounds is new). "Holds its level": seconds until the note has
fallen 6 dB; the clean guitar's A2 holds 0.73 s.

**Velocity is the pick.** A harder stroke gives the amplifier more signal: 26 dB per unit of velocity/127 below
velocity 96 and 12 above (17.8 dB from velocity 20 to 120), and a brighter one, as the clean guitar's layers
are. So it distorts more. How much louder it comes out is a law of its own for each sound, dB per unit of
velocity/127 below / above velocity 96: crunch 18 / 6, rhythm 11 / 5, lead 6 / 3.5. From velocity 20 to 120 that
is 11.9, 7.5 and 4.3 dB of level against 5.1, 12.4 and 16.4 dB more compression (table below). **This is less
than the contract's 10 dB between velocity 30 and 120** for rhythm (6.7 dB) and lead (3.8 dB); crunch has 10.5.
An amplifier at its limit does not get louder, it distorts more: the brief asks for exactly that, and the
battery's limit is set to 6 dB for this id. The reference (-20 LUFS at velocity 96) and "no step down" hold.

**Every stroke is levelled by measurement.** A saturated amplifier puts out what it likes: over the range the
amplifier alone is 7.6 dB (crunch), 8.5 dB (rhythm) and 3.4 dB (lead) uneven at velocity 96, because the level
depends on each take's spectrum, and the lead sound comes out 2.2 dB louder from velocity 8 to 127 whatever law
is wanted. So each stroke (a note, or the notes struck together) is played alone through the amplifier as open,
plucked strings, 1.5 s of it, and its loudness is measured (momentary max, the contract's measure); the
distance to its target is the stroke's gain, applied after the amplifier. The target: -20 LUFS at velocity 96
in the middle of the range, the sound's law, a little more for high notes (2.5 dB from E2 to D6 for crunch and
rhythm, 1.2 dB for lead: a real amplifier gives high notes more, and following it part of the way keeps the
gains small), and for a stroke of n strings 1.6, 1.2 or 0.4 dB x log2(n) (what the amplifier itself gives a
chord, rounded: A5 +2.6, +1.3, -0.1 dB; A minor on five strings +4.8, +2.7, +0.4 dB). Measured: every note at
velocity 96 within 0.02 dB of its target (the measuring pass runs at 2x oversampling and reads up to 0.025 dB
high). A palm mute, a staccato or a hammer-on gets the gain of its open, plucked twin, so it keeps the level the
amplifier gives it against an open note. Where strokes overlap, the gain at any moment is the average of the
sounding strokes' gains, weighted by their power at the amplifier's input and smoothed over 24 ms: one note at a
time gets exactly its own gain, and a soft note under a ringing chord does not pull the chord down. In the
test phrase the 40 strokes' gains lie between -10.7 and -5.9 dB.

**One amplifier.** All voices are summed and the sum goes through the amplifier, as six strings go through one
cable; the amplifier is never applied per note. An A5 power chord (A2 E3 A3, rhythm): the sum tone A2 + E3 at
275 Hz stands 0.6 dB under the root's fundamental; with the three notes amplified one by one and added it is
-52.9 dB. Of the chord's energy between 50 Hz and 1.5 kHz, -10.5 dB lies between its notes' partials (one
amplifier per note: -46.0 dB). A strummed chord is one stroke: one gain for all its strings.

**Power chords, full chords and mud.** Root, fifth and octave are harmonics 2, 3 and 4 of the note an octave
under the root, and so is every sum and difference of their partials. A power chord's intermodulation is large
(-10 to -12 dB between the partials) but it lands on that one harmonic series: -39.6 (E5), -45.6 (A5), -35.8
(D5) and -37.0 dB (G5) of the energy lies off it. That is why a power chord sounds like one thick note, and
it is what "stays clear" is measured as here. A chord with a third has no such series: E major on six strings
puts -13.4 dB between its partials through rhythm, -13.1 dB through lead and -24.6 dB through crunch, with
-25.1 dB off the series (rhythm). So: **full chords on crunch** (or `gain` down), power chords on rhythm.
What the amplifier does about mud: the bass is cut in front of the stages (`tight`: a low shelf) and again
between them (a 120 Hz coupling high-pass), so that the low strings do not carry everything above them up and
down; restored after the distortion by the tone stack and the cabinet. The difference tone an octave under the
root is the part of the intermodulation that booms: below the root lies -33.4 (A5), -21.1 (D5) and -20.6 dB
(G5) of the energy; without the two cuts -22.5, -14.0 and -13.1 dB.

**Articulations through the amplifier**

* `sustain`: the pluck. With `ring` it holds as long as the take does.
* `mute`: palm-muted chugging. The stroke is dug in (1 dB more into the amplifier than an open one, where the
  clean guitar's is 2 dB less; 6 dB darker, not 8) and pressed harder (60 dB down in 0.38 s on the low E,
  where the clean guitar's takes 0.50 s), so the amplifier lets go of it. Rhythm, E2: the stroke's first 100
  ms are 2.7 dB under the open string's, it is 20 dB down after 0.19 s, and in eighths at 150 bpm the level
  falls 15.9 dB between strokes (crunch: 3.6 dB, 0.14 s, 22.2 dB).
* `staccato`: the stopped pluck.
* `legato`: hammer-ons and pull-offs made from ordinary takes (a softer pluck with the pick noise taken off),
  as on the acoustic and the classical guitar. **The recorded hammer-ons are not used here** (iteration 14).
* A stopped note is 60 dB down 0.21 s (crunch), 0.22 s (rhythm) and 0.25 s (lead) after its end.
* `bend` and `vibrato` exist on this id only. A whole-tone bend on A4, held, reads +0.6 cents against B4; a
  vibrato of 40 cents reads 21.4 cents above the note in the mean with a standard deviation of 13.8 cents (a
  sine of 40 cents peak to peak: 14.1). The bent note still stops at its written end. The take is read on a
  clock that runs with the bent string (`warp`: a 32-tap windowed sinc), so a bent note also decays a little
  faster, as a tighter string does.

### The amplifier: what is modelled, and from what description

A valve guitar amplifier as every block diagram draws it: gain stages in a row, a tone stack, a power stage, a
loudspeaker cabinet. No circuit was simulated and no response was copied; each block is a filter or a curve of
our own that does what the description says the block does.

* **Input.** A first-order low shelf (`tight`) takes the bass out before it is distorted; the lead sound adds
  an overdrive pedal's mid hump; a second-order low-pass at 5.5 to 7.5 kHz (cable and input capacitance).
* **Gain stages**, two or three. Each: a gain, an asymmetric soft clipper, a first-order high-pass (the
  coupling capacitor: it also takes away the DC the asymmetry makes) and a first-order low-pass (the next
  valve's input capacitance, 5.5 to 11 kHz). The clipper follows the description of a triode stage: one
  half-wave runs into grid conduction, a firm limit (`a tanh(x / a)`), the other into cut-off, a gradual one
  (`x / sqrt(1 + (x / b)^2)`, b = 1.4 to 1.7 a), and the stage rests off-centre on that curve (0.3 a towards
  the firm side), so the curve is bent where the signal sits. Each stage inverts, so the two sides change
  places from stage to stage. Measured on a soft 220 Hz sine (-34 dBFS): second harmonic -38 (crunch), -28
  (rhythm) and -26 dB (lead); with both half-waves given the same limit and the stage at rest where they
  meet -58, -43 and -56 dB.
* **Tone stack**: a low shelf, the broad scoop in the middle that a passive bass / middle / treble network
  always has (600 to 700 Hz, 0 to -4 dB), a high shelf that `tone` turns.
* **Power stage**: push-pull, so symmetric (`tanh`); then presence (a high shelf at 3.2 kHz) and the output
  transformer (45 Hz to 9 kHz).
* **Cabinet**: a closed cabinet with 12-inch guitar loudspeakers and a close microphone, as nine second-order
  filters of our own choosing. dB re 800 Hz:

  | Hz | 60 | 82 | 118 | 200 | 420 | 800 | 1250 | 2000 | 2500 | 3700 | 5000 | 6000 | 8000 | 10000 |
  | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
  | dB | -2.1 | +3.2 | +5.1 | +1.6 | -1.8 | 0 | 0.0 | +4.2 | +6.1 | +5.8 | -0.7 | -9.1 | -26.5 | -41.5 |

  The low resonance: a second-order high-pass at 82 Hz with Q 1.15 and a peak at 118 Hz. The presence peak: two
  peaks at 2.5 and 3.7 kHz (the cone breaking up). The roll-off: a sixth-order low-pass at 5 kHz, -36 dB per
  octave. The low mids are 3 dB down at 420 Hz.
* Small-signal gain of the whole chain at 220 / 880 / 3520 Hz: crunch 8.4 / 7.0 / 15.9 dB, rhythm 19.1 / 21.9 /
  30.7 dB, lead 29.7 / 41.4 / 37.5 dB.
* **No delay**: the two oversampling filters are linear-phase and their 40 samples are taken off again; a note
  at 0 s sounds after 0.4 to 2.2 ms (5 % of its peak), which is the take's own 2 ms before the pluck.
* **Long pieces**: the amplifier works in blocks of one second and carries every filter's state across, so
  memory does not grow with the length and the result does not depend on the block size (measured: identical
  samples with blocks of 7001). It runs only where there is signal, and 0.4 s after it. Every stroke is
  measured as it is played and then forgotten, and the gain curve is kept at one value per millisecond. A
  five-minute part of 3,000 notes (2,400 strokes, a minute of rest in it): 87 s, 37 bytes of memory per
  sample of audio at the peak (543 MB), 0 clicks.

**Aliasing.** A clipper makes harmonics without end; at 48 kHz those above 24 kHz fold back as tones that
belong to no note. Everything non-linear runs at 8 x 48 kHz between two linear-phase low-passes (321 taps,
Kaiser, -120 dB from 28.7 kHz); at `gain` above 0 at 16 x. Measured as the synth folder measures it
(`alias_floor`, copied from there): a periodic tone at the level of the hardest pluck (peak 0.7; the green
guitar's loudest note peaks at 0.66) through the amplifier alone; whatever is not one of its harmonics has
folded back. dB re the fundamental, for a sine at the top note D6 / a sine at four times the top note (4.7 kHz,
which no guitar gives at that level) / a string-like tone at D6 with harmonics falling as 1 / k:

| oversampling | 1x | 2x | 4x | 8x (used) | 16x (`gain` > 0) |
| --- | --- | --- | --- | --- | --- |
| crunch | -60 / -42 / -52 | -100 / -55 / -68 | -128 / -99 / -109 | -151 / -124 / -134 | -174 / -143 / -157 |
| rhythm | -39 / -21 / -38 | -61 / -47 / -51 | -96 / -75 / -84 | -126 / -107 / -122 | -151 / -128 / -152 |
| lead | -32 / -17 / -30 | -52 / -41 / -53 | -80 / -60 / -73 | -110 / -94 / -104 | -141 / -115 / -130 |

The tests take the worst of eight probes (sines at E2, A3, E5, D6, twice and four times D6; string-like tones at
E4 and D6) for every sound: -123.7, -107.2 and -94.4 dB at gain 0, and -135.4, -112.6 and -97.2 dB at
gain +6 dB (16x). The limit is the synth folder's: -80 dB.

### Measured

Velocity against loudness and against distortion: three pitches (A2, D#4, F5), no humanising. Loudness is the
momentary max of the rendered note (LUFS); compression and distortion as defined above, over the first 0.4 s.

| velocity | 8 | 20 | 32 | 44 | 56 | 68 | 80 | 96 | 104 | 112 | 120 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| crunch: loudness | -32.6 | -30.9 | -29.2 | -27.5 | -25.8 | -24.1 | -22.4 | -20.1 | -19.7 | -19.3 | -19.0 | -18.6 |
| compression (dB) | 0.2 | 0.4 | 0.6 | 1.0 | 1.6 | 2.3 | 3.3 | 4.5 | 4.8 | 5.1 | 5.5 | 5.8 |
| distortion (dB) | -30.1 | -26.7 | -23.0 | -19.3 | -16.0 | -12.9 | -10.4 | -7.3 | -6.9 | -6.5 | -6.2 | -6.0 |
| rhythm: loudness | -27.7 | -26.7 | -25.6 | -24.6 | -23.6 | -22.5 | -21.5 | -20.1 | -19.8 | -19.5 | -19.1 | -18.9 |
| compression (dB) | 3.0 | 4.2 | 5.6 | 7.1 | 9.4 | 11.3 | 13.2 | 14.7 | 15.4 | 16.0 | 16.6 | 17.1 |
| distortion (dB) | -11.1 | -8.9 | -7.0 | -5.6 | -4.3 | -3.5 | -3.0 | -3.1 | -3.2 | -3.2 | -3.2 | -3.3 |
| lead: loudness | -24.2 | -23.6 | -23.1 | -22.5 | -21.9 | -21.4 | -20.8 | -20.0 | -19.8 | -19.6 | -19.4 | -19.2 |
| compression (dB) | 13.3 | 15.4 | 17.6 | 20.0 | 22.4 | 24.9 | 27.4 | 29.9 | 30.5 | 31.2 | 31.8 | 32.4 |
| distortion (dB) | -4.1 | -3.7 | -3.4 | -3.3 | -2.8 | -2.7 | -2.6 | -2.7 | -2.8 | -2.8 | -2.9 | -3.0 |

Loudness rises at every step (smallest: 0.33, 0.28 and 0.19 dB), and so does the compression (smallest: 0.15,
0.54 and 0.58 dB). The distortion share cannot rise beyond about -3 dB (the note itself is still in there), so
for rhythm and lead it is the compression that shows the pick: from velocity 20 to 120 the amplifier holds back
12.4 and 16.4 dB more while the note gets 7.5 and 4.3 dB louder. Crunch is the one that cleans up: -26.7 dB of
distortion at velocity 20, -6.2 dB at 120.

* **Sustain** (seconds until the note has fallen 6 dB, velocity 96, left to ring): A2 clean 0.73, crunch 2.21,
  rhythm 3.25, lead 5.42; A3 0.47, 0.87, 1.83, 4.09; E4 0.52, 0.72, 2.13, 5.66. The lead sound holds a note 7.4,
  8.7 and 10.9 times as long as the clean guitar. It ends when the take does (the takes are 4 to 7 s long).
* **Reference and range**: -20.05, -20.01 and -20.02 LUFS in the median at velocity 96; spread over the range
  2.43, 2.50 and 1.17 dB (the high notes' share by design).
* **Pitch** (the period, as for the other guitars), worst: sustain -0.9 (crunch), 2.1 (rhythm), 1.5 cents
  (lead); staccato 2.7, 3.1, 1.4; mute -2.7, -3.6, -1.2; legato 1.0, 0.8, 0.7; the battery's 33 probes 4.3.
* **Noise**: between two notes digital silence. Hiss late in a ringing note (1.5 to 5 kHz between its
  partials, 2.5 to 3.5 s in; median / worst of 10 notes, dBFS): crunch -94.1 / -73.8, rhythm -84.0 / -62.9,
  lead -66.5 / -47.7; without the denoising -73.6 / -55.1, -64.2 / -46.6 and -59.1 / -42.9. With `noise` = 1
  the amplifier's own noise between two notes: -72.8 (crunch), -64.6 (rhythm), -55.9 dBFS (lead).
* **Headroom**: a single note at velocity 127 peaks at -15.4 dBFS (a clipped wave has no peaks to speak of), a
  six-string strum at velocity 127 at -10.4 dBTP; the limiter is idle in everything measured.
* **Clicks**: none in the test phrase for any sound, none in chugging, none in the audition; click score at
  note stops -3.0, -1.6 and -0.2 dB at worst.
* **Speed**: 0.13 s per second of audio for the test phrase (52 notes in 1.5 s): about a third each for the
  amplifier at 8x (0.04 s per second), the measuring passes (12.6 ms per stroke) and the guitar's voices.
* **Audition** (`audition/guitar_overdrive_v1`): 91.8 s, 403 notes, 13 sections, integrated -20.4 LUFS, momentary
  max -15.4, peak -8.0 dBFS, 0 clicks, limiter idle. The riff at velocity 40, 80 and 118: -22.9, -19.3 and
  -17.3 LUFS with 6.3, 12.1 and 17.4 dB of compression. The crunch arpeggio touched (velocity 46): 1.8 dB of
  compression; the same chords hit (112): 5.5 dB.

## Iterations

1. **Staccato: the recorded takes out, a stopped pluck in.** v0 played the electric guitar's 188 recorded
   staccato takes. Battery pitch: E2 +20.0, A2 +28.5, D3 +6.4, C4 -52.4, A#4 -9.5 cents (5 of 11 probes over
   the limit), own check -31.6. The takes are in tune while they sound; after the stop the residue wanders (51
   cents in the median, up to 214) and a window that reaches past the stop reads it. v1: an ordinary pluck
   stopped by our own stop. Still G3 +6.2 cents: a hard pluck starts sharp. v2: short notes are tuned by their
   first 0.2 s. Now 0.6 cents worst (electric), 0.9 (acoustic), 2.3 (classical), and staccato has all the
   recorded dynamics instead of one.
2. **Pitch by the period, not by the fundamental's peak.** With every take tuned by the spectral peak of its
   fundamental: acoustic sustain worst +22.5 cents (G#2), classical +90.5 cents at string 6 fret 18 (the peak
   had jumped to another mode of the coupled string), mutes +10.0 and -18.0. Tuned and tested by the period:
   2.4 and 3.5 cents, mutes 2.1 and 4.1.
3. **A chord shares the stroke.** Six open strings strummed at velocity 96: -12.8 LUFS, the limiter taking
   1.32 dB and holding the peak at -1.5 dBFS (electric), because six notes at -20 LUFS each add up. With each
   note of an n-note chord lowered by 5 log10(n) dB: -16.5 LUFS, peak -8.1 dBFS, limiter 0.0 dB; at velocity
   127 the true peak is -6.8 (electric), -2.3 (acoustic), -5.2 dBTP (classical), limiter still idle.
4. **Palm mute.** v0 (8 dB of tilt and a fast decay): brightness against the open note -0.5, -0.6, +0.1 dB at
   B2, D#4, G5 on the electric: not darker, the short note is nearly all attack. With the upper partials taken
   away within 70 ms: -3.6, -3.3, -2.8 dB (acoustic -2.2 to -3.5, classical -3.7 to -8.6). The low-pass also
   changed what the period reads (the sharp upper partials are gone): F#2 -5.8 cents on the electric, G#2 -8.8
   on the classical; tuned by the period of the low-passed take: -2.7 and -4.1.
5. **Hiss.** The green guitar's hiss above 5 kHz, measured in single takes before and after `dehiss`: -73.8 to
   -90.9 dBFS (E2 `p`), -77.8 to -91.8 (E4 `p`), -78.6 to -92.1 (E4 `f`), -70.8 to -80.2 (E4 hammer-on). A
   soft take is raised when it is played (the median `p` take by 9 dB for a velocity-24 note), which put the
   untreated hiss near -69 dBFS under a pianissimo note, switching on and off with it (computed, not rendered);
   measured now under a velocity-24 note: -80.6 dBFS at worst.
6. **Hammer-ons.** First run: -99.3 cents at C6. Both C6 hammer-on takes sound B5; a look at all 94 found the
   C#6 and D6 takes unsteady or dying in 0.2 s. Six takes out; worst hammer-on now -3.4 cents (D5).
7. **Fingering.** v0 followed the hand: after a scale that ended high, a D minor chord came out at the tenth
   position (6/10 5/12 4/12 3/10) and a fingerpicked pattern wandered to frets 12-17, re-plucking strings that
   were meant to ring. With the first position as home and a price on taking a ringing string: 4/0 3/2 2/3 1/1,
   F major as the barre, the pattern on open-position strings; a ringing string plucked again at the same fret
   costs nothing.
8. **Colour across the layers.** Without the tilt a note steps by the distance between two recorded layers
   where the layer changes (3.1 and 2.7 dB of brightness on the electric, 3.5, 4.0, 2.4 on the acoustic); with
   it -0.2 and +0.8, and +0.5, +0.7, +0.8 dB.

`guitar_overdrive` (the numbers of 9, 10 and 16 are printed by `guitars_ampcheck.py`):

9. **Aliasing.** The amplifier at 48 kHz: a sine at the top note D6 through the lead sound leaves -32 dB re
   the fundamental of folded tones, a string-like tone -30 dB. At 4x: -80 and -73 dB. At 8x, with the gain
   spread evenly over the stages (21, 17, 11 dB) and their low-passes at 9, 6.5 and 6 kHz: -94 and -90 dB, a
   4.7 kHz sine -81 dB, one dB inside the limit. What folds at 8x is made above 384 kHz by the LATER stages:
   they clip the wave the stage before left, and how steep that is depends on the low-pass between, not on the
   guitar. With most of the gain in the first stage (26, 13, 10 dB) and the low-passes at 7, 5.5 and 5.5 kHz:
   -110, -104 and -94 dB. Then `gain`: at +12 dB the lead sound's 4.7 kHz sine was back at -47 dB, at +6 dB at
   -66 dB (string-like D6 -79 dB). The range now ends at +6 dB and the oversampling doubles above 0: -97 dB
   worst.
10. **Asymmetry that a soft note has too.** The first clipper had its two different half-waves but rested where
    they meet, and there they agree in slope and curvature: a soft sine (-34 dBFS) got a second harmonic of
    -62 dB (crunch) and -43 dB (rhythm), all of the asymmetry showed only when it clipped. Resting 0.3 of the
    way to the firm limit: -38 and -28 dB.
11. **Level.** v0: one fixed gain per sound. At velocity 96 over the range the output was 7.6 (crunch), 8.5
    (rhythm) and 3.4 dB (lead) uneven, and the lead sound rose by 2.2 dB from velocity 8 to 127, by 0.0 to
    0.1 dB per step above velocity 96 where the tests ask for more than 0.1. With every stroke levelled by
    measuring its first 0.6 s: 0.02 dB from the target, except that the lead sound blooms: in 28 of 282 notes
    its loudest 400 ms lay later, and those came out up to 1.34 dB too loud. Measuring 1.5 s: none. That cost
    75 ms per stroke at 8x oversampling; the measuring pass at 2x costs 12.6 ms and reads 0.000 to 0.025 dB
    higher. Now: smallest velocity step 0.19 dB (lead), every note at velocity 96 within 0.02 dB.
12. **The recordings' noise.** The lead sound amplifies a quiet signal by up to 41 dB, and the green guitar's
    takes carry white noise at -124 dBFS per Hz (-85.5 dBFS between 1.5 and 5 kHz, more once a soft take is
    raised). Late in a ringing note, between its partials in 1.5 to 5 kHz: -64.2 dBFS in the median and -46.6
    at worst through rhythm, -59.1 and -42.9 through lead. With every band of a take turned down as it comes
    within 20 dB of its own noise: -84.0 / -62.9 (rhythm) and -66.5 / -47.7 (lead). A stronger setting (from 24
    dB) took the lead's worst note to -56 dBFS but cost a soft note 4 dB of its level three seconds in.
13. **Palm mutes.** v0 was the clean guitar's mute pressed harder (60 dB down in 0.30 s, 2 dB softer): through
    rhythm the stroke's first 100 ms were 4.6 dB under the open string's and it was 10 dB down after 0.08 s: a
    tick, not a chug. With the clean guitar's own decay (0.50 s) and 1 dB MORE than an open stroke: 2.2 dB
    under, 10 dB down after 0.165 s, but eighths at 150 bpm ran together (the level fell 9.9 dB between
    strokes). With 0.38 s: 2.7 dB under, 0.12 s, 15.9 dB between strokes.
14. **Hammer-ons.** v0 played the recorded hammer-ons as the clean guitar does. The tests read -13.0 cents (F4,
    crunch), +11.3 (B4, crunch), -19.5 (D5, crunch) and +8.2 (B4, rhythm) over the 1.1 s after the hammer. Those
    takes carry other strings ringing along: the F4 take holds a second note at 333 Hz, 2 dB under its own
    fundamental at 352 Hz, the D5 take a tone at 2.78 kHz that is no partial of it. Clean, that sits under the
    note (the clean guitar reads -1.8 and -3.4 cents there); the amplifier makes sum and difference tones of
    it. Now slurs are made from ordinary takes, as on the other two guitars: worst 1.0, 0.8 and 0.7 cents.
15. **In tune through the amplifier.** With hammer-ons fixed, the low strings still read sharp through the
    lead sound: E2 +5.1 cents against the clean guitar in the mean (6.9 at worst, over the limit), the low E
    string +4.5, the A string +2.2, the D string +0.9, from the G string up 0; rhythm +1.7, +1.0, +0.6. The
    amplifier brings up the upper partials, and on wound strings those run sharp (stiffness, as measured
    above), so the period of the amplified note is shorter than the clean note's. The takes are now tuned down
    by those amounts for the sound they are played through: worst sustain 2.1 (rhythm) and 1.5 cents (lead).
16. **Power chords.** Without the bass cut in front and with the stages coupled at 20 Hz, the difference tone
    an octave under the root took -22.5 (A5), -14.0 (D5) and -13.1 dB (G5) of the energy between 50 Hz and 1.5
    kHz. With the cut (260 Hz, -9 dB) and coupling at 120 Hz: -33.4, -21.1 and -20.6 dB. The energy between the
    chord's partials hardly moved (-11.4 to -10.5 dB for A5): that part is the power chord, not the mud.

## Self-critique

**Nobody heard any of this.** What the numbers cannot tell:

* Whether a take with 10 dB of tilt sounds like a softer or harder pluck, or like an equalised one. The tilt
  matches the average spectrum of the next layer, not the pluck noise, the attack or the way the note decays.
* Whether `dehiss` can be heard working: it closes the band above 5 kHz as a soft note's brightness dies.
* The quality of single takes. The Iowa set in particular: buzzes, slaps and uneven plucks pass every
  measurement here. Takes of neighbouring frets differ by 5 dB in brightness, the `mf` open A string is 12 dB
  brighter than its neighbours and starts with a snap, some "ff" takes are softer than their "pp" partners.
  A melody on the classical guitar may sound uneven from note to note; an ear would sort the takes.
* The derived articulations: staccato and mute are envelopes and filters on ordinary takes, the acoustic and
  classical hammer-ons are plucks with the attack taken off. Their timing and spectra are measured; whether
  they convince is not.
* The classical guitar's tilt with velocity is our choice, not the recordings'.
* The stiffness values behind the nylon finding scatter (one of five string-3/string-4 pairs does not show the
  difference); the conclusion rests on the three counts together.

**What a guitarist would miss**

* Slides, bends, vibrato, natural and artificial harmonics, tremolo picking as a technique, rasgueado, tapping.
* The noises of playing: fingers on wound strings, the pick, the release. The recorded release noises of both
  Karoryfer libraries (188 + 85) are not used: a noise burst at every note end is what the contract's click
  check measures as a click, and their right level cannot be set without ears. Stops here are clean fades.
* Pull-offs of their own (the electric uses hammer-on recordings downwards too).
* Where the string is plucked (near the bridge, over the soundhole), fingers against pick, nails against flesh.
* Strings that sing along: open strings resonating with what is played, the body ringing after a stopped chord.
* One timbre per pitch on the electric and the acoustic: the recordings do not say which string a note was
  played on, so the string only decides what rings and what is cut. The classical guitar does have every
  string's own sound.
* Other tunings and a capo. The archtop's C#2 takes (a string tuned down) are there and unused.
* Strummed dead chords as one stroke (the acoustic strums single dead strings), knocks on the body.
* `guitar_electric` is the bare pickup signal, as asked; the amplifier is `guitar_overdrive`. Bends and
  vibrato exist only there.
* Stereo: both channels are the same. The acoustic guitars have no room at all (the Iowa room is anechoic).
* A fingering a player would choose. The model is greedy in time, knows a stretch but not fingers or barres,
  and prefers the first position always; it never plays a melody high on a low string for its tone.
  `params.string` is there for that. A part that is playable only with a cleverer fingering than the model's
  may be rejected: the message names the string.
* The dead spot of the Iowa guitar (G#3-A#3 on the low strings) is left as recorded.

**Other limits.** Chord sharing is a model. Notes ring to the end of the render at most: a render that is cut
into pieces by its caller would cut ringing notes (the renderer renders a track whole). The limiter (-1.5
dBFS) is idle in everything measured here; seven loud voices cannot occur.

### guitar_overdrive

**Nobody heard this amplifier.** The numbers say it behaves like one: it compresses and distorts more the
harder it is played, the three sounds lie 10 and 15 dB of compression apart, a note holds seven to eleven
times as long through the lead sound as clean, nothing folds back, chords intermodulate and single strokes are
level. None of them says it
SOUNDS like one. What they cannot tell:

* **Whether the tone is a guitar amplifier's**, or a guitar through a clipper and an equaliser. The cabinet is
  nine filters chosen from a description (a resonance near 100 Hz, a presence peak, a steep fall above 5 kHz),
  never compared with a recording of a cabinet: the libraries hold no distorted guitar to compare with. If
  one thing is wrong by ear, this is the likeliest: 6 dB of presence at 2.5 to 3.7 kHz may be the harshness
  guitarists call fizz, and the fall above 5 kHz may be too steep or not steep enough.
* **The fallback.** The brief names CC0 recordings of a distorted guitar (FreePats FSBS, not downloaded). The
  measurements give no reason to say the model failed, and they could not give one: every number here
  measures what the amplifier DOES. If the owner's ears say no, those recordings are the way out, either as
  the instrument or, better, as the reference this cabinet and these gains were never fitted to.
* **The guitar is the wrong guitar for the job.** A hollowbody Gretsch with its own pickup: bright, thin, with
  stiff low strings. A rock rhythm sound is usually a solid body with humbuckers (more middle, more output,
  longer sustain). The lead sound's sustain ends with the take, after 4 to 7 s.
* **How much crunch is light.** Crunch at velocity 96: 4.5 dB of compression, -7.3 dB of distortion. That may
  be more than "light"; `gain` -6 is there if it is.
* **The levelling.** The strokes of one phrase get gains nearly 5 dB apart. Between strokes that overlap, the
  gain moves while a note rings: no click is measured, but a held low note may be heard to give way by 1 to 3
  dB when a high note is struck over it. And the dynamics are a law, not the amplifier: the lead sound's 4.3 dB
  from velocity 20 to 120 is 2.7 dB more than the amplifier gives (1.6 dB), crunch's 11.9 dB is 2 dB less
  (13.9 dB); only rhythm's 7.5 dB is the amplifier's own (7.4 dB).
* **The denoising** closes a band as it nears its noise: a soft crunch note loses its top a little sooner
  than the clean guitar's. Through lead the worst note measured (a soft E4, three seconds in) still has hiss
  19 dB under it.
* **An amplifier with no memory.** The clippers are static curves. A real one sags when it is hit (the supply
  drops, the bias moves, the loudspeaker compresses) and recovers: that is much of what players call feel.
* **The derived things**: hammer-ons without their recordings, the palm mute (a filter and an envelope on an
  open take, its numbers set by measurement, never by ear), the tuning by string (an average: single takes
  read up to 2.1 cents off).
* **Bends** are straight lines in pitch, and a vibrato is a sine: no finger, no change of colour as the string
  is pushed.

**What a guitarist would miss on it**

* Feedback: a held note that turns into its own harmonic. Pinch and natural harmonics. A vibrato arm. Slides,
  tapping, pick scrapes, the rattle of muted strings between chords, dead strokes (only the acoustic has them).
* A second guitar: the rhythm sound of records is two takes, left and right. Two tracks of this id are two
  takes (the seed follows the track name), but each is still mono.
* Other tunings: the low E is the bottom, there is no drop D and no seventh string.
* Other amplifiers, loudspeakers and microphones: each sound is one voicing. Effects: no wah, delay or chorus
  (the hall is the mixer's).
* Sustain beyond the take, and a guitar whose volume knob cleans up the amplifier (`gain` does that from
  outside).

## For the lead

* **Family.** `plucked`, as the harp, although the brief said "strings (plucked)": the performance engine
  breaks chords for family `strings` (`perform/settings.py`: bowed sections cannot hold them); a guitar plays
  them whole. Say if the app wants them under Strings; one word in `guitars_player.py`.
* **Seats** (suggestions; `width` does nothing, the instruments are mono): `guitar_classical` pan -0.20, send
  -11 dB (a soloist beside the conductor; it has no room of its own at all); `guitar_acoustic` pan -0.35, send
  -12 dB; `guitar_electric` pan +0.35, send -14 dB (drier, as an amplified instrument sits). High-pass at 70 Hz
  like the harp (the low E is 82 Hz).
* **Visual kind**: `harp` is the nearest existing kind (one player, plucked strings). A `guitar` kind with six
  strings could draw from `inst.last_plan` (string and fret of every note), which the exporter does not see
  today.
* **Scores**: guitar parts sound an octave below written. `params.ring` is how let-ring is written; the
  performance engine does not know `ring`, `strum` or the one-note-per-string rule yet.
* **Tables to refresh after merging**: `music/tools/dynamic_tables.json`, `music/perform/instruments.json`,
  `music/perform/response.json` (not touched here).
* **Credits** (`CREDITS.md`, not touched here): Karoryfer Samples, Black And Green Guitars (CC0; recorded by
  Brian Wood) and Shinyguitar (CC0; played by D. Smolken); University of Iowa Electronic Music Studios, Musical
  Instrument Samples, guitar (Lawrence Fritts; free for any use).
* The core is untouched; `python music/vo.py golden` reports 97/97. No disk cache is written by this folder
  (takes are prepared in memory), so nothing can go stale; `calibration.json` records the hash of the code
  that measured it and the first test compares it.

**`guitar_overdrive`** (added 2026-12-08; nothing outside this folder was touched)

* **The three other guitars are unchanged**: `guitars_player.py`, `guitars_takes.py`, `guitars_iowa.py`,
  `guitars_fingering.py`, `guitars_common.py` and `calibration.json` are byte for byte what they were, and
  their 412 test rows are identical except the three timing rows. The folder's fingerprint changed (new
  files), so their render caches refill once, with the same samples.
* **Family** `plucked`, polyphony 6, tail 2 s, sounding pitch E2-D6, like `guitar_electric`.
* **Seat** (suggestion): `"guitar_overdrive": {"pan": -0.3, "width": 0.3, "send": -17, "stage": -18, "hpf":
  [70, 2]}` and the stem rule `["guitar_overdrive", "keys"]` beside the other guitars. Opposite the clean
  electric guitar; drier than it (-17 against -14): a distorted guitar in a hall smears, and the cabinet is
  its room. The high-pass does little: the cabinet is 2 dB down at 60 Hz already.
* **Visual kind**: `harp`, as the other guitars.
* **Credit**: no new source. The id joins the Guitars row of `CREDITS.md` (Karoryfer Black And Green Guitars,
  CC0); the amplifier is our own code.
* **Tables**: `python music/perform/instruments.py --update`, `python music/tools/dynamic_tables.py`, `python
  music/perform/response.py --update --only guitar_overdrive` (it has sustain and staccato).
* **Dynamics are small by design**: velocity 30 to 120 is 6.7 dB on the default sound (crunch 10.5, lead
  3.8), where the contract asks for 10. The dynamic table will say so; a part that wants a quiet guitar turns
  it down in the mix or plays crunch.
* **The sound is chosen on the notes** (`params.sound`): `music/render.py` makes instruments without options,
  so `sound=` at creation is for scripts and tests. The performance engine does not know `sound`, `gain`,
  `tone`, `noise`, `bend` or `vibrato` yet.
* **Tests**: the suite now runs its ids in two processes (the contract's limit): 546 checks in about 2 minutes;
  `guitar_overdrive` alone takes that long. `python music/vo.py golden`: 97/97 after The Tithe was rebuilt in
  this worktree (`vo build the-tithe --app`), not only compared.
* **Not done, would need the owner**: a recording of a real distorted guitar to hear this against (see the
  self-critique).
