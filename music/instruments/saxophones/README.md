# saxophones: soprano, alto, tenor and baritone saxophone, and a saxello

Five solo saxophones, one player each, on one engine. The tenor and the saxello (a curved soprano) come from the CC0
VCSL library and were built first; the alto (Karoryfer Weresax, CC0), the baritone (Karoryfer Bear Sax, CC0, a 1926
Conn) and the soprano (MTG Solo Saxophones, CC BY 4.0) were added to the same folder. Tongued, slurred, accented
and staccato notes; a vibrato modelled on VCSL's vibrato takes; velocity as loudness and as colour, continuous from
the softest to the loudest note although no library holds more than two dynamics of a held note; for the baritone
also its recorded subtone. **The tenor and the saxello render sample for sample as they were first committed** (76
renders hashed before the work and compared after every change to the engine).

```
python music/instruments/saxophones/test_saxophones.py            # 646 checks, exit 0 = pass (about 3 min, 2 processes)
python music/instruments/saxophones/test_saxophones.py alto_sax   # one id; `section` = the four-part passage alone
python music/instruments/saxophones/make_audition.py              # audition/<id>_v1.wav, _dry.wav, .png, .json; sax_section_v1.*
python music/instruments/saxophones/saxophones_calib.py alto      # re-measure one instrument's recordings into calibration.json
python music/instruments/saxophones/saxophones_levelcal.py alto_sax baritone_sax soprano_sax    # level_calibration.json (5 min)
python music/vo.py test saxophones
```

| id | articulations | sounding range | written | polyphony | tail |
| --- | --- | --- | --- | --- | --- |
| `soprano_sax` | `sustain`, `legato`, `marcato`, `staccato` | Ab3-E6 (56-88) | Bb3-F#6, a major second higher | 1 | 1 s |
| `alto_sax` | `sustain`, `legato`, `marcato`, `staccato` | Db3-Ab5 (49-80) | Bb3-F6, a major sixth higher | 1 | 1 s |
| `tenor_sax` | `sustain`, `legato`, `marcato`, `staccato` | Ab2-E6 (44-88) | Bb3-F#7, a major ninth higher | 1 | 1 s |
| `baritone_sax` | `sustain`, `legato`, `marcato`, `staccato`, `subtone` (Db2-E3, 37-52) | Db2-Ab4 (37-68) | Bb3-F6, an octave and a major sixth higher | 1 | 1 s |
| `saxello` | `sustain`, `legato`, `marcato`, `staccato` | Ab3-E6 (56-88) | Bb3-F#6, a major second higher | 1 | 1 s |

**Pitches are sounding pitch.** Saxophones are transposing instruments: the soprano and the saxello sound a major
second (2 semitones) below their written part, the alto a major sixth (9), the tenor a major ninth (14), the
baritone an octave and a major sixth (21). A part taken from a transposed score has to be moved down first.

**Range, and what is stretched.**
* Soprano: every semitone from Ab3 to E6 is its own recording (the top three notes are above the keyed range).
* Alto: every semitone from Db3 to Ab5, the keyed range (written low Bb to high F). No altissimo was recorded.
* Tenor: the library's player recorded every whole tone from Ab2 to E6, so every note is its own recording or one a
  semitone away. Ab2-E5 (44-76) is the keyed range; **F5-E6 (77-88) is altissimo**: recorded, in tune and enforced
  as playable, but thin, and to a real player hard. Write above E5 for effect, not for melody.
* Baritone: every semitone from Db2 to Ab4, the keyed range of a horn without a low A: **the lowest note is Db2,
  not C2**. The subtone is recorded for Eb2-E3; Db2 and D2 are the Eb2 recording played down.
* Saxello: recordings a major third apart (Bb3, D4, F#4, Bb4, D5, F#5, Bb5, then E6). A note is up to two
  semitones from its recording; C#6 (85) is three; the two lowest notes, Ab3 and A3, are the Bb3 recording played
  down. The staccatos stop at D6: Eb6 and E6 are that recording played one and two semitones up.
* Anything outside the range, two notes at once and unknown articulations raise `PlayabilityError`.

**Family** `woodwinds`. The output is a **centred mono source** (both channels identical): see "The recorded pair".

## Articulations and params

* **`sustain`**: tongued. The recorded attack of the take, then its steady tone for as long as written (notes
  longer than the recording loop its steady part), a 0.14 s release when nothing follows.
* **`legato`**: slurred to the previous note of the line if it starts within 40 ms of that note's end; otherwise it
  is tongued like a sustain. A slur is no second attack: the two notes crossfade over about one beat period of
  their fundamentals (20-60 ms), the new note enters its recording in the steady tone, phase-aligned to the old one
  at the middle of the crossfade, with a short glide (8 % of the interval, 15 cents at most).
* **`marcato`**: a tongued sustain with an accent: level +4 dB and colour half a recorded dynamic brighter at the
  start, both falling to the note's own dynamic with a time constant of 0.1 s. The recordings hold no accented
  takes; the accent is the engine's, on the recorded tongue. It reads +2.0 to +2.5 dB over a sustain in its first
  100 ms and 0.0 dB after 0.8 s.
* **`staccato`**: short notes. The tone lasts as long as written, at most 0.14 s, then stops with a 30 ms decay; the
  next note of the line cuts it. Tenor, saxello and baritone play recorded short notes (the baritone in four
  recorded dynamics); **the alto's and the soprano's are derived**: the tongued attack of a sustain, cut short.
* **`subtone`** (baritone, Db2-E3): the recorded subtone, a soft, breathy low register with little above the
  fundamental (its centroid is 0.44 to 0.67 of the sustain's at velocity 60). Held like a sustain, with vibrato;
  `params.legato` slurs it. It is a soft colour: velocity moves its level like any note's, but a real subtone does
  not exist at forte. Write it at velocity 30-75.

`expr` (the contract's expression curve) moves loudness and colour together along a held note.

| param | |
| --- | --- |
| `vib` | vibrato amount 0..1.5. Default 1 = VCSL's vibrato takes; 0 = straight tone |
| `vib_rate` | Hz (default: tenor 4.93, baritone 4.9, alto 5.1, soprano and saxello 5.21) |
| `vib_delay` | seconds before the vibrato begins on a note (default 0.15) |
| `attack` | seconds: a breath entry, no tongue, the tone fades in over this time |
| `accent` | dB of the marcato accent (default 4) |
| `detune` | cents |
| `legato` | `True` = the same as articulation `legato` |

`_take` and `_s` (a recording's name, a colour) force a take and a colour; they exist for the level calibration and
the tests.

**Vibrato behaves like the player's.** Whatever the amount: a note under 0.25 s carries none, a note of 0.85 s or
more carries all of it; it starts 0.15 s after a note's start and reaches half depth after 0.45 s, full depth after
0.75 s; soft notes carry 60 % of it; rate and depth wander by 5 and 12 %. It is symmetric about the pitch, so a note
stays in tune under it. Each note of a slurred line blooms anew.

Writing tips: slur lines with `legato` (tongue the first note of a phrase with `sustain`); use `staccato` for
detached notes under a quarter of a second and `marcato` for loud short strokes; velocity 96 is forte (-20 LUFS),
velocity 127 fortissimo (-15.5 LUFS); `vib: 0` for a straight classical tone, and `vib` 0 to 0.3 for several
saxophones playing as a section (four vibratos of one model at nearly one rate do not sound like four players).

## What the libraries hold (measured first: saxophones_calib.py, calibration.json, 1072 recordings)

| | tenor, saxello | alto | baritone | soprano |
| --- | --- | --- | --- | --- |
| library | VCSL | Karoryfer Weresax 1.003 | Karoryfer Bear Sax 1.004 | MTG Solo Saxophones |
| licence | CC0 | CC0 | CC0 | CC BY 4.0 |
| files, format | 144 used, 48 kHz 24 bit stereo | 256 WAV, 44.1 kHz 24 bit mono; the condenser microphone's 128 are used | 755 WAV, 44.1 kHz float mono; 540 are read | 737 FLAC (four saxophones), 48 kHz 24 bit mono; the soprano's 66 are used |
| recorded | from far, in a room | close, dry | close, dry | close, dry, trimmed and looped |
| held notes | two dynamics, one take each | **p and f, two takes each**, 32 keys, 4.4-8.4 s | **p and f, one take each**, 32 keys, 4.2-11.7 s | **one dynamic, two takes**, 33 keys, 3.0-5.2 s |
| short notes | two dynamics, one take | none | **four dynamics, three or four takes each** (448), tone 0.09-0.30 s | none |
| else | vibrato takes (measured, not played) | | subtone Eb2-E3, two takes (28); growl (28) | |

### VCSL: tenor and saxello

VCSL `Aerophones/Reed Aerophones`, 144 files ("Main": one widely spaced pair), one player.

| | tenor | saxello |
| --- | --- | --- |
| non-vibrato sustains | 46: 23 keys Ab2-E6, every whole tone, two dynamics (`vl2`, `vl3`), one take each, 5.5-11.1 s | 16: 8 keys Bb3-E6, two dynamics, one take each, 4.4-6.0 s |
| staccatos | 40: 23 keys, `vl1` and `vl2` (six keys only `vl2`), one take each, tone 0.17 s | 15: 8 keys Bb3-D6, `vl1` and `vl2` (D6 only `vl1`), tone 0.14 s |
| vibrato sustains | 19: one dynamic | 8: one dynamic |

* **Every file sounds one octave above the note in its name** (measured without assuming an octave, with a check
  that nothing sounds at half the measured frequency: all 144). The tenor's lowest file, "G#1", is its lowest
  note, Ab2.
* **Tuning.** Tenor sustains: -0.2..+0.9 cents from equal temperament over their first second, and 0.7 cents
  steady in the median; over a whole take they then wander by 3.1 cents in the median and up to 24. Saxello
  sustains: -4.1..+4.1 cents, wandering by 4.6 (median) to 8.2. The tongue scoops: the first 80 ms of a tenor
  sustain are 3 cents flat in the median and up to 39; of a saxello sustain 16 cents flat in the median, up to 42.
  Staccatos are -13.5..+8.7 cents off as a whole (tenor) and move by 7.5 cents inside the note.
* **In a staccato the partials do not move together.** The fundamental alone is -7..+10 cents from the tone as a
  whole on the tenor (5th-95th percentile; extremes -44 and +13), -7..+6 on the saxello: the library was recorded
  from far, in a room, and a note that is still settling arrives smeared. This decided iterations 5 and 7.
* **Dynamics.** The two sustain layers are 5.1 dB (tenor) and 4.9 dB (saxello) apart in the median: mezzo-forte and
  forte, no piano, no fortissimo. Between them the spectrum tilts: the tenor's harmonics gain 7.5 dB over the three
  octaves above 300 Hz and keep that above; the saxello's 12.5 dB over the 2.5 octaves above 450 Hz (a fit over
  814 and 225 harmonics, each weighted by its amplitude; the scatter around it is 4.2 and 4.8 dB, median).
* **Vibrato in the vibrato takes.** Tenor: 4.93 Hz (4.6-5.4), 9.3 cents sine amplitude in the median (low register
  8.2, middle 7.9, high 10.0; one altissimo take 37), half depth 0.49 s and 90 % of it 0.77 s after the start,
  level modulation 0.9 dB, brightness 1.3 dB and brightest at the BOTTOM of the pitch in 14 of 19 takes. Saxello:
  5.21 Hz, 11.1 cents (4-20), level 0.55 dB, brightness 1.0 dB.
* **Noise.** File ends at -94..-70 dBFS (tenor sustains), -78..-69 (saxello), -76..-50 (staccatos: the room is
  still ringing). The harmonics carry the loudness: the K-weighted level of the harmonics alone is within
  -0.6..+1.2 dB of the whole (tenor), -1.4..+0.7 (saxello).
* **Evenness.** Levels as recorded span -34..-15 LUFS between takes (tenor), -26..-12 (saxello); the harmonics
  of one take wander by 2-8 dB against each other over the note (range per harmonic, median over takes).
* **One take cracks**: the tenor's soft A#5 flips between its first and second partial (the fundamental's share
  of the tone moves by 14.6 dB over the note; every other take 0.0-5.7). It is not used: A#5 plays its loud take
  at every dynamic, and A5 and B5 take their soft notes from G#5 and C6.

### Weresax: alto

* 32 keys Db3-Ab5, chromatic; p and f; two takes of each (the library's alternates); two microphones, of which the
  condenser is used. The takes are tuned as delivered: -0.4..+1.4 cents, wandering by 1.1 cents in the median
  (4.3 at most). The tongue scoops by 18 cents in the median in the first 80 ms, 114 at most.
* **Dynamics**: f is 4.0 dB over p in the median; between them the harmonics gain 8.0 dB over the 2.5 octaves above
  500 Hz (1401 harmonics, scatter 3.4 dB). The centroid of f is x1.33 that of p.
* **The two takes of a note are nearly one waveform**: over their first 0.3 s, aligned, they correlate to
  0.95-0.99 (the same take played twice: 0.996 and more). A saxophone recorded dry and close is a train of pulses
  whose harmonics are locked in phase; the same player on the same note makes the same wave. See iteration 16.
* **Left out**: both f takes of Db3 crack (the fundamental's share moves by 13.9 and 6.5 dB over the note; every
  other take under 6). Db3 plays D3's f takes above the hand-over.
* No short notes, no vibrato takes.

### Bear Sax: baritone

* 32 keys Db2-Ab4, chromatic. **Sustains**: 64 looped takes, p and f, one of each; -1.1..+2.5 cents as delivered,
  wandering by 1.8 cents (median; 4.6 at most). **f is 7.5 dB over p** in the median (3.7 to 10.8 by key); between
  them the harmonics gain 11.5 dB over the 3.5 octaves above 450 Hz (1679 harmonics, scatter 3.3 dB); the centroid
  of f is x1.88 that of p. The widest step between two dynamics of the five instruments.
* **A soft attack rises from far below**: the first 80 ms of a sustain are 53 cents from its pitch in the median
  and up to **309** (the soft A#3 comes up from three semitones below within 50 ms). See iteration 18.
* **The waveform is a pulse**: the loud takes peak 12.7 dB over their RMS in the median, 17.1 dB at most (the VCSL
  tenor, recorded in a room: 6 dB). See iteration 12.
* **Short notes**: 448 files, four dynamics (`vl1`-`vl4`), three takes of the two soft ones and four of the two
  loud ones; 0.09-0.30 s of tone (median 0.16). They are -24.8..+91.3 cents off as a whole (12.7 in the median),
  and their attack is brighter than their body by a factor that differs from take to take (centroid as played over
  the centroid of the whole: x0.87 to x2.41, median x1.10). **Ten** between A3 and C4 speak an octave low before
  they settle (more than -15 dB at half their pitch) and are left out.
* **Subtone**: 28 takes, Eb2-E3, two of each key, 2.5-7.7 s, -1.6..+2.1 cents, wandering by 4.2 cents in the
  median. Many are nearly their fundamental (at D3-E3 the harmonic centroid is 1.2 times the fundamental).
* **Growl: 28 takes, measured and left out.** The library maps them to the keys Db2-D3 without transposition. With
  no assumption about the octave they sound between G#2 and C4 (44.25 to 59.55), a fifth and more above their
  keys, 20 to 65 cents from any note, they move by 10 to 45 cents inside a take, and they last 1.15 to 2.25 s. A
  growl that is neither at the pitch asked for nor at any pitch is an effect, not an articulation of a pitched
  instrument; re-tuning each by up to half a semitone and looping 1.2 s of a moving tone did not look like something
  that would hold up unheard. `python saxophones_calib.py --growl` prints the table.
* **Left out besides**: the f take of F3 and the p take of F4 crack (6.8 and 9.3 dB); those notes take that
  dynamic from E and F#. One subtone take of F#2 (8.5 dB). The library's other 187 files (key noises, single
  cycles, breath loops) are not read.

### MTG Solo Saxophones: soprano (and three more as a reference)

* Samples of the Music Technology Group (Universitat Pompeu Fabra), trimmed, looped and mapped by kinwie. The
  soprano: 33 keys Ab3-E6, each in a file named "p" and one named "f".
* **"p" and "f" are one dynamic**: 0.58 dB apart in level in the median, the centroid of "f" x1.01 that of "p", a
  tilt fit of 1.0 dB (the other instruments: 7.5 to 12.5). They are treated as what they measure as: two takes of
  one dynamic. See iteration 11.
* **Tuning as delivered**: -0.9..+42.5 cents, 17.7 sharp in the median (the pack's SFZ does not correct it either).
  Every take is re-tuned by its measured pitch; they wander by 4.8 cents in the median, 27.6 at most (taken out).
* No short notes, no vibrato takes.
* **The pack's alto, tenor and baritone were measured as a second source and are not mixed in** (`python
  saxophones_calib.py mtg_alto mtg_tenor mtg_baritone --out FILE`; 66, 66 and 100 held notes). Each is one dynamic
  too: their layers are -0.03, 0.28 and 0.38 dB apart, centroid x0.99, x1.14 and x1.25. In brightness they stand
  between the two dynamics of the sources used (MTG alto: x1.25 the Weresax p, x0.94 its f; tenor: x1.17 and x0.80
  of VCSL's two; baritone: x1.25 and x0.65 of Bear Sax's), so they would add neither a softer nor a louder
  recording; they are 10 to 15 cents off in the median and the baritone's last 2.3 s; and a second take from
  another player, horn and microphone would change the instrument from one repeated note to the next. The MTG
  baritone reaches C2 and A4, one semitone beyond Bear Sax at each end, but two of its soft files (the ones on
  C2 and D2) measure a semitone above their keys.

### What is derived, not recorded

| | derived from |
| --- | --- |
| alto and soprano `staccato` | the tongued attack of a sustain, at most 0.16 s of it, levelled as a short note |
| the soprano's dynamics, all of them | its one recorded dynamic, placed at velocity 86, moved along the SAXELLO's measured tilt |
| every dynamic softer than the soft recording and louder than the loud one, all five | the measured tilt of the instrument |
| vibrato of alto, baritone and soprano | VCSL's vibrato takes (the tenor's shape; alto 5.1 Hz and 9-11 cents, baritone 4.9 Hz and 8-10 cents, soprano as the saxello) |
| `marcato` | an envelope on the recorded tongue |
| baritone subtone Db2, D2 | the Eb2 takes played one and two semitones down |
| the baritone's waveform | its recordings with the partials spread over one period (same harmonic levels) |
| a note's second and third take: tenor, saxello, baritone sustains | the neighbouring keys' recordings |

### The recorded pair

VCSL's two microphones are far apart and the player is in a room. Per note, the two channels are anything from in
phase to in antiphase (correlation -0.86..+0.97 tenor, **-0.89**..+0.94 saxello) and up to **9.7 dB** apart in
level, differently for every note. The mixer narrows woodwinds to width 0.3, that is, it nearly sums the channels:
a note recorded at correlation -0.89 would lose 8.5 dB there (12.6 dB in mono) while the dry test still read it
at full level.
The instrument therefore plays ONE channel of each take (the one with the stronger harmonics; 47 takes left, 70
right) into both outputs. It is a centred mono source: the mixer's width does nothing to it, its stage and hall
give it its space. The other three libraries are mono files and come out the same way.

## How it is built

`saxophones_engine.py` (the playing), `saxophones_timbre.py` (the colour), `instrument.py` (the five instruments).

* **Preparing a take** (once, in memory): one channel; read along the inverse of its measured pitch curve (the
  tongue's scoop of the first 0.4 s every 10 ms, a sustain's slow drift every 50 ms; a tenth is left in); the swell
  or sag of a held take removed from 50 ms after the tone is up.
* **Dynamic.** d = velocity / 127 x `expr`. Level: 32 dB per unit of d up to velocity 96, 55 % of that slope above
  (fortissimo is a few dB over forte). Colour: a coordinate s that is 0 at velocity 70, where the soft recorded
  layer is placed, and 1 at velocity 102, the loud layer; it runs on below (softer than recorded = darker) and,
  at three quarters of the slope, above (to 1.6 at velocity 127).
* **Colour = the measured tilt, and nothing else.** Every take has a *place* on the s axis for every pitch it can
  play: the tilt at which its harmonic centroid equals the *centre* of that pitch (the centroid half way between
  the layers: per key the geometric mean of its two takes, smoothed over the neighbouring keys). To play colour s,
  a take is moved by (s - place) units of tilt. So the two takes of a key meet at the hand-over with the same
  centroid, a key whose takes differ little is spread less, and a neighbour's take borrowed as a second take lands
  on the key's brightness. In the median the soft takes stand at -0.08 and the loud ones at 1.00 (tenor), 0.15
  and 1.12 (saxello): one unit of s is one recorded layer.
* **The filter** is a zero-phase FIR with those gains in a narrow band (Gaussian, sigma 0.2 f0) around each
  harmonic of the RECORDING. It is applied before the pitch is set, where the harmonics stand still. The breath
  between the harmonics is not lifted with them; a cut takes half of itself off the noise. Harmonics that a take
  does not show 8 dB above its noise are never boosted.
* **One take per note.** Nothing is crossfaded between two recordings (their phases drift). A note takes the loud
  take if its dynamic reaches the hand-over (s = 0.5, velocity 86; earlier where the soft take cannot be brightened
  by more than 1.5 units), else the soft one. A dynamic that moves inside a note blends filtered versions of the
  same take, 0.25 apart on the s axis, which stay in phase with each other.
* **Level** in three steps: the loudness of the filtered take is predicted from its harmonics (within -0.3..+0.6 dB,
  5th-95th percentile); a gain curve per filtered version holds it steady over the note (the filter weighs the
  harmonics anew and they wander); what remains was measured on renders for every take, pitch and colour and is in
  `level_calibration.json` (`takes`: 33 303 numbers, as many in `tune`).
* **Pitch of short notes.** The mean pitch of every staccato, and of the first tenth of a second of every tongued
  sustain, was measured on renders for every take, pitch and colour (`tune`) and is played the other way: all of
  it for a staccato; for a sustain in full for 60 ms and fading out by 160 ms.
* **Round robin.** A repeated note cycles through the key's take and its neighbours' (tenor: two semitones away
  at most; saxello: four), all placed at the key's brightness. At the saxello's bottom, where one recording is in
  reach, its other dynamic is the second take.
* **Vibrato**: a sine on the pitch with the level in quadrature (0.9 dB tenor, 0.55 dB saxello) and the colour
  against the pitch (0.3 and 0.2 units of s), as measured.
* A zero-phase high-pass at 0.65 f0 per note (nothing of a reed's tone lies below its fundamental).

**What the later three needed** (switches of the engine, all off for the tenor and the saxello):

* **Where the recorded dynamics sit.** Alto: as the tenor (p at velocity 70, f at 102). Baritone: its dynamics are
  7.5 dB apart, so p sits at velocity 54 and the hand-over at 78. Soprano: its one dynamic at s = 0.5, velocity 86.
  Their takes stand where the tenor's do: soft at -0.06 and loud at 1.05 (alto), -0.05 and 1.03 (baritone).
* **More than two recorded dynamics** (the baritone's four staccato layers, at s = -0.5, 0.17, 0.83, 1.5): a note
  plays the layer its colour falls to; layers hand over half way between where their takes measure, in their
  recorded order, and the takes of the layer cycle.
* **An articulation with its own recordings** (`subtone`): its own takes and its own colour model on the
  baritone's tilt; a take is moved at most half a layer towards the common colour (iteration 15).
* **Dispersion** (baritone): an all-pass over each take that delays a partial the more the higher it is, by up
  to one period of the note at its 30th harmonic (or 5 kHz). No harmonic's level changes (iteration 12).
* **Staccato brightness measured on the render** (`bright`), and for the baritone the sustains' too (iterations
  13 and 19).
* **Level by the held tone, the attack's bump brought to one size** (`att`, iteration 14).
* **The attack's pitch contour** measured on the prepared take and taken out (`scoop`, baritone, iteration 18).
* **Second takes.** Alto: the key's own two. Soprano: its two and the semitone neighbours' four. Baritone
  sustains: the semitone neighbours of the same dynamic (a neighbour that would have to be moved by more than two
  recorded dynamics is refused); baritone subtone: the key's own two.

The variable-rate resampler is `core.resample`'s windowed-sinc kernel with a read position per sample; the slur
(crossfade length, phase alignment) follows the woodwinds engine. Both are written out here: no code is imported
from another instrument folder, and `music/core/` is untouched.

## Measurements (test_results.json: 646 checks and 147 measured rows, 0 failures; every number is from the final state)

### Velocity to loudness and colour

Momentary-max loudness of one dry note (LUFS; sustain 2 s, staccato 0.25 s), the CONTRACT's measure. Five
registers were measured (10, 25, 50, 75, 90 % of the range); at every velocity they agree within 0.03 dB (tenor,
saxello), 0.23 dB (alto), 0.32 dB (soprano) and 0.30 dB (baritone), so one column each (the median). Centroid:
harmonic centroid in Hz, vibrato off.

**`soprano_sax`**

| velocity | sustain | staccato | centroid B3 | E4 | C5 | G#5 | C#6 | harmonics above 1.5 kHz at C5 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | -44.0 | -47.0 | 345 | 419 | 572 | 838 | 1127 | -25.7 dB |
| 20 | -39.2 | -42.2 | 379 | 457 | 608 | 846 | 1145 | -25.7 |
| 36 | -35.2 | -38.2 | 420 | 499 | 656 | 858 | 1174 | -24.1 |
| 50 | -31.6 | -34.6 | 468 | 545 | 713 | 876 | 1218 | -22.0 |
| 64 | -28.1 | -31.1 | 529 | 599 | 781 | 906 | 1287 | -19.3 |
| 78 | -24.6 | -27.6 | 604 | 661 | 856 | 954 | 1396 | -16.7 |
| 86 | -22.5 | -25.6 | 654 | 700 | 898 | 994 | 1483 | -15.3 |
| 92 | -21.0 | -24.1 | 695 | 732 | 930 | 1032 | 1561 | -14.3 |
| 96 | **-20.0** | -23.1 | 724 | 755 | 951 | 1061 | 1620 | -13.7 |
| 108 | -18.4 | -21.4 | 805 | 821 | 1006 | 1154 | 1785 | -12.0 |
| 118 | -17.0 | -20.0 | 870 | 878 | 1047 | 1238 | 1892 | -10.9 |
| 127 | -15.8 | -18.8 | 935 | 937 | 1086 | 1327 | 1967 | -9.9 |

**`alto_sax`**

| velocity | sustain | staccato | centroid E3 | A3 | E4 | C5 | F5 | harmonics above 1.5 kHz at E4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | -43.9 | -47.0 | 428 | 424 | 383 | 532 | 706 | -27.9 dB |
| 20 | -39.1 | -42.2 | 438 | 432 | 395 | 538 | 715 | -24.7 |
| 36 | -35.1 | -38.2 | 450 | 444 | 409 | 548 | 729 | -21.9 |
| 50 | -31.5 | -34.6 | 464 | 458 | 425 | 565 | 753 | -19.5 |
| 64 | -28.0 | -31.1 | 483 | 480 | 449 | 593 | 799 | -17.2 |
| 78 | -24.5 | -27.6 | 509 | 513 | 483 | 644 | 883 | -14.8 |
| 86 | -22.5 | -25.6 | 537 | 527 | 508 | 761 | 1050 | -14.4 |
| 92 | -21.0 | -24.1 | 557 | 543 | 538 | 816 | 1121 | -13.3 |
| 96 | **-20.0** | -23.1 | 573 | 556 | 562 | 858 | 1173 | -12.6 |
| 108 | -18.4 | -21.4 | 624 | 594 | 639 | 990 | 1328 | -10.8 |
| 118 | -17.0 | -20.0 | 672 | 629 | 714 | 1105 | 1456 | -9.6 |
| 127 | -15.7 | -18.8 | 725 | 666 | 796 | 1221 | 1579 | -8.5 |

**`tenor_sax`**

| velocity | sustain | staccato | centroid C3 | G3 | F#4 | F5 | C6 | harmonics above 1.5 kHz at F#4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | -43.7 | -47.0 | 378 | 363 | 384 | 824 | 1071 | -28.5 dB |
| 20 | -38.9 | -42.2 | 387 | 384 | 395 | 873 | 1082 | -24.8 |
| 36 | -34.9 | -38.2 | 397 | 410 | 410 | 926 | 1095 | -21.7 |
| 50 | -31.4 | -34.6 | 409 | 445 | 433 | 984 | 1110 | -19.1 |
| 64 | -27.8 | -31.1 | 427 | 497 | 468 | 1051 | 1130 | -16.5 |
| 78 | -24.3 | -27.6 | 453 | 577 | 523 | 1128 | 1156 | -14.0 |
| 86 | -22.3 | -25.6 | 473 | 627 | 577 | 1357 | 1186 | -12.6 |
| 92 | -20.8 | -24.1 | 494 | 677 | 617 | 1422 | 1202 | -11.6 |
| 96 | **-19.8** | -23.1 | 510 | 715 | 647 | 1467 | 1213 | -11.0 |
| 108 | -18.1 | -21.4 | 564 | 829 | 739 | 1586 | 1245 | -9.5 |
| 118 | -16.7 | -20.0 | 616 | 926 | 818 | 1673 | 1272 | -8.4 |
| 127 | -15.5 | -18.8 | 673 | 1024 | 897 | 1752 | 1299 | -7.5 |

**`baritone_sax`** (and its subtone: loudness, then the centroid at D#2, G#2, D#3)

| velocity | sustain | staccato | centroid E2 | A2 | E3 | C4 | F4 | harmonics above 1.5 kHz at E3 | subtone | D#2 | G#2 | D#3 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | -43.8 | -47.0 | 334 | 306 | 279 | 472 | 981 | -20.7 dB | -43.6 | 253 | 279 | 194 |
| 20 | -38.9 | -42.2 | 377 | 341 | 302 | 545 | 1115 | -17.8 | -38.8 | 259 | 290 | 194 |
| 36 | -34.9 | -38.2 | 427 | 387 | 335 | 628 | 1234 | -15.4 | -34.8 | 266 | 303 | 194 |
| 50 | -31.3 | -34.7 | 484 | 447 | 382 | 722 | 1343 | -13.3 | -31.3 | 274 | 317 | 194 |
| 64 | -27.8 | -31.1 | 558 | 531 | 455 | 837 | 1439 | -11.3 | -27.8 | 285 | 335 | 194 |
| 78 | -24.3 | -27.6 | 623 | 695 | 492 | 967 | 1375 | -9.8 | -24.3 | 300 | 356 | 195 |
| 86 | -22.3 | -25.6 | 691 | 779 | 574 | 1068 | 1524 | -8.7 | -22.2 | 312 | 368 | 195 |
| 92 | -20.7 | -24.1 | 747 | 850 | 646 | 1149 | 1639 | -7.9 | -20.7 | 322 | 377 | 195 |
| 96 | **-19.7** | -23.1 | 786 | 900 | 702 | 1205 | 1715 | -7.4 | -19.7 | 331 | 384 | 195 |
| 108 | -18.0 | -21.4 | 898 | 1044 | 875 | 1358 | 1912 | -6.1 | -18.1 | 355 | 403 | 195 |
| 118 | -16.7 | -20.0 | 988 | 1159 | 1026 | 1473 | 2051 | -5.2 | -16.7 | 377 | 418 | 196 |
| 127 | -15.4 | -18.8 | 1074 | 1268 | 1182 | 1576 | 2168 | -4.5 | -15.4 | 395 | 433 | 196 |

**`saxello`**

| velocity | sustain | staccato | centroid B3 | E4 | C5 | G#5 | C#6 | harmonics above 1.5 kHz at C5 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | -43.7 | -47.0 | 497 | 366 | 527 | 881 | 1135 | -25.2 dB |
| 20 | -38.9 | -42.2 | 504 | 382 | 534 | 926 | 1161 | -20.5 |
| 36 | -34.9 | -38.2 | 513 | 402 | 549 | 986 | 1199 | -16.6 |
| 50 | -31.4 | -34.7 | 524 | 428 | 577 | 1062 | 1253 | -13.3 |
| 64 | -27.8 | -31.1 | 538 | 471 | 634 | 1157 | 1333 | -10.1 |
| 78 | -24.3 | -27.6 | 557 | 550 | 739 | 1265 | 1448 | -7.1 |
| 86 | -22.3 | -25.6 | 572 | 621 | 817 | 1347 | 1437 | -6.8 |
| 92 | -20.8 | -24.1 | 609 | 736 | 906 | 1390 | 1458 | -5.6 |
| 96 | **-19.8** | -23.1 | 642 | 832 | 974 | 1418 | 1473 | -4.9 |
| 108 | -18.1 | -21.4 | 777 | 1162 | 1182 | 1487 | 1513 | -3.4 |
| 118 | -16.7 | -20.0 | 935 | 1455 | 1301 | 1533 | 1547 | -2.5 |
| 127 | -15.5 | -18.8 | 1130 | 1731 | 1359 | 1573 | 1573 | -2.0 |

Where a soft take hands over to a loud one the colour may step: between velocity 78 and 86 the tenor's F5 goes from
1128 to 1357 Hz (x1.20, the largest step of its columns), the alto's C5 from 644 to 761; between 64 and 78 the
baritone's F4 goes from 1439 to 1375 (its hand-over is at 78). The soprano has no hand-over: one dynamic. The
subtone's D#3 does not move: that tone is nearly its fundamental (156 Hz), there is nothing above it to lift.

At every semitone, 13 velocities from 20 to 127 (per articulation 429 notes soprano and saxello, 416 alto and
baritone, 585 tenor):

| sustain | soprano | alto | tenor | baritone | saxello |
| --- | --- | --- | --- | --- | --- |
| smallest loudness step between two velocities | +0.97 dB | +0.61 | +0.97 | +0.98 | +0.91 |
| level at velocity 96 over the semitones: median, spread | -20.19, 0.57 dB | -20.21, 0.88 | -19.95, 0.49 | -20.01, 0.69 | -19.96, 0.48 |
| velocity 20 to 127 | 23.5 dB | 23.4 | 23.4 | 23.5 | 23.4 |
| centroid, largest drop per 4 velocities | none (x1.00) | none (x1.00) | x0.97 | none (x1.01) | x0.90 |
| centroid, largest rise per 4 velocities | x1.06 | x1.08 | x1.26 | x1.22 | x1.14 |
| centroid velocity 118 / 36: lowest semitone, median | 1.36, 1.54 | 1.23, 1.81 | 1.11, 1.79 | 1.58, 2.50 | 1.13, 2.07 |

| staccato | soprano | alto | tenor | baritone | saxello |
| --- | --- | --- | --- | --- | --- |
| smallest loudness step between two velocities | +1.00 dB | +1.00 | +1.00 | +1.00 | +0.99 |
| level at velocity 96 over the semitones: median, spread | -23.08, 0.60 dB | -23.02, 0.60 | -23.04, 0.60 | -22.98, 0.58 | -23.08, 0.59 |
| velocity 20 to 127 | 23.4 dB | 23.4 | 23.4 | 23.4 | 23.4 |
| centroid, largest drop per 4 velocities | none | none | x0.78 | x0.96 | x0.99 |
| centroid, largest rise per 4 velocities | x1.05 | x1.21 | x1.33 | x1.14 | x1.27 |
| centroid velocity 118 / 36: lowest semitone, median | 1.38, 1.53 | 1.23, 1.81 | 1.32, 1.81 | 1.47, 2.27 | 1.53, 2.24 |

No velocity step goes down in loudness anywhere, on any of the five (the subtone: smallest step +1.00 dB, level at
velocity 96 -20.07 LUFS with 0.78 dB between its semitones). The colour rises with velocity at every semitone;
where it steps, it is at a hand-over between recorded dynamics. Dynamic range velocity 30 to 120: 19.9 to 20.1 dB.
Peak of one note at velocity 127: -12.1 dBFS (soprano), -13.8 (alto), -11.9 (tenor), **-7.4 (baritone)**, -7.4
(saxello). `music/tools/dynamic_tables.py --only alto_sax baritone_sax soprano_sax`: monotonic, range 23.2 to
23.7 dB, register spread 0.0 to 0.1 dB (tenor and saxello: 23.4 dB, 0.0 dB).

### Runs of short notes at p, f and ff

Momentary-max loudness of a run of repeated notes that fills the meter (onsets length / 0.88 apart, as
`music/perform/response.py` measures), against one held note at the same velocity. p = velocity 45, f = 96,
ff = 127. Three registers each; the table gives the middle one, the ranges cover all three.

| LUFS | held | staccato 0.14 s | 0.28 s | tongued sustain 0.14 s | 0.20 s | 0.28 s | marcato 0.14 s | 0.28 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| soprano C5 p | -32.8 | -31.5 | -33.5 | -33.0 | -32.7 | -33.2 | -31.2 | -32.0 |
| soprano C5 f | -20.0 | -18.7 | -20.7 | -20.9 | -20.4 | -20.6 | -19.1 | -19.5 |
| soprano C5 ff | -15.7 | -14.4 | -16.5 | -16.8 | -16.3 | -16.4 | -15.0 | -15.2 |
| alto E4 p | -32.8 | -31.5 | -33.5 | -33.8 | -33.6 | -33.5 | -32.0 | -32.2 |
| alto E4 f | -20.0 | -18.7 | -20.7 | -20.8 | -20.6 | -20.6 | -18.9 | -19.2 |
| alto E4 ff | -15.7 | -14.4 | -16.3 | -16.4 | -16.2 | -16.3 | -14.6 | -14.8 |
| tenor F#4 p | -32.6 | -31.4 | -33.4 | -34.0 | -33.5 | -33.4 | -32.4 | -32.2 |
| tenor F#4 f | -19.7 | -18.5 | -20.4 | -20.4 | -20.3 | -20.3 | -18.5 | -18.9 |
| tenor F#4 ff | -15.4 | -14.2 | -16.1 | -15.9 | -15.8 | -15.9 | -14.0 | -14.3 |
| baritone E3 p | -32.7 | -31.3 | -33.1 | -31.9 | -32.4 | -32.4 | -29.8 | -30.6 |
| baritone E3 f | -19.8 | -18.6 | -20.6 | -19.5 | -19.7 | -19.8 | -17.3 | -18.0 |
| baritone E3 ff | -15.4 | -14.3 | -16.2 | -14.8 | -15.2 | -15.2 | -12.6 | -13.4 |
| saxello C5 p | -32.6 | -30.9 | -32.9 | -33.7 | -33.4 | -33.3 | -31.9 | -31.9 |
| saxello C5 f | -19.8 | -18.2 | -20.1 | -20.0 | -20.2 | -19.9 | -17.6 | -18.3 |
| saxello C5 ff | -15.5 | -13.9 | -15.8 | -15.6 | -15.9 | -15.5 | -13.2 | -13.9 |

* **A run of staccato notes reads what a held note reads at the same velocity**: -0.8..+1.5 dB (soprano),
  -0.7..+1.4 (alto), -1.1..+1.3 (tenor), -0.9..+1.5 (baritone), -0.6..+1.7 (saxello), at p, f and ff alike. This
  is by calibration: one isolated staccato note is set 3 dB under the held note on the 400 ms meter (`STAC_REL`),
  which puts the run on it.
* **The loud end is reachable in short notes.** Staccato runs at velocity 127 read -13.9 to -16.5 LUFS on all
  five (the lowest: soprano -16.5, alto -16.4, baritone -16.2, tenor -16.5, saxello -15.9); fortissimo in the
  loudness model is the reference + 3 dB = -17 LUFS. Runs of short marcato notes at velocity 127 read 0.4 to 2.3 dB
  over the held note (tenor, saxello), 0.6 to 1.8 (alto), 1.8 to 2.8 (baritone), -0.1 to +1.8 (soprano).
* Short tongued sustains speak: a run of 0.14-0.28 s notes lands within 2.0 dB of the held note (at worst 1.9 dB
  under on the soprano's E4, 1.0 on the alto; the baritone's runs read 0.2 dB under to 0.8 dB over it). The tenor's
  low register is slower: at G3 a run of 0.14 s notes is 3.2 dB under at p (1.3 at f, 1.4 at ff): there the
  staccato is the short note.

### Pitch (cents from equal temperament, mean over the note; the number of notes in brackets)

| | soprano | alto | tenor | baritone | saxello |
| --- | --- | --- | --- | --- | --- |
| sustain: every semitone, both dynamics, every take a repeated note cycles through, 0.45 s and 2 s notes | 1.92 (297) | 1.01 (288) | 1.16 (405) | 1.31 (288) | 1.20 (297) |
| tongued notes of 0.15, 0.2 and 0.3 s: every semitone, velocity 45, 75, 104, every take | 2.31 (1188) | 1.49 (1152) | 2.21 (1620) | 1.64 (1152) | 2.16 (1188) |
| staccato: every semitone, two dynamics, every take | 1.02 (264) | 1.06 (256) | 1.02 (360) | 1.46 (256) | 1.06 (264) |
| fast tongued line, sixteenths of 0.105 s through every semitone, velocity 60 and 100 | 1.28 (88) | 1.31 (84) | 1.80 (120) | 1.31 (84) | 1.55 (88) |
| slurred line through every semitone, 0.32 s notes, from 60 ms after each junction | 1.59 (52) | 1.01 (52) | 1.42 (72) | 1.59 (52) | 1.35 (52) |
| a 3.5 s note under full vibrato (two registers) | 0.66, 0.77 | 0.92, 1.09 | 0.87, 0.99 | 0.99, 1.10 | 0.62, 1.08 |
| the second half of a 14 s note | 0.27 | 0.48 | 0.53 | 0.42 | 0.60 |
| standard battery (core YIN mean; sustain, legato, marcato) | 0.71 | 0.52 | 0.80 | 0.84 | 0.89 |
| baritone subtone: every semitone, both takes, velocity 40 and 80 | | | | 1.27 (128) | |

### The rest

| | soprano | alto | tenor | baritone | saxello |
| --- | --- | --- | --- | --- | --- |
| slur: level dip at a junction (worst), old pitch left 60-120 ms after it (worst) | 3.40 dB, -36.7 dB | 1.82, -33.2 | 2.35, -20.8 | 1.43, -28.5 | 3.41, -30.9 |
| slur: click score at a junction (worst; a click is 12+) | 1.11 | 1.04 | 0.77 | 2.93 | 1.45 |
| level between two tongued notes / two slurred notes, against the tone | -14.3 / -0.2 dB | -14.3 / 0.0 | -14.2 / 0.0 | -14.0 / -0.2 | -14.2 / -0.3 |
| vibrato depth of a long note at velocity 92 (low, high register) | 9.5, 10.8 cents | 8.7, 9.6 | 8.1, 9.4 | 8.0, 8.7 | 9.7, 11.1 |
| vibrato rate (set; the analysis steps 0.02 Hz) | 5.30 Hz (5.21) | 5.18 (5.1) | 5.00 (4.93) | 4.98-5.00 (4.9) | 5.30 (5.21) |
| what the vibrato adds in the first 0.4 s of a long note / in a 0.5 s note (over the same note without it) | 0.1-0.3 / 0.2 cents | 0.3 / 0.0-0.2 | 0.2-0.3 / 0.1-0.2 | none / 0.0-0.2 | 0.0-0.2 / 0.0-0.1 |
| vibrato at velocity 36; level modulation | 6.1-6.9 cents; 0.53-0.54 dB | 5.6-6.0; 0.65-0.67 | 5.3-5.9; 0.83-0.96 | 4.9-5.7; 0.86-0.88 | 6.1-7.0; 0.49-0.57 |
| `vib: 0` / `vib: 1.5` | 0.2-0.5 cents / x1.50 | 0.2-0.4 / x1.50 | 0.3-0.6 / x1.50 | 0.3-1.2 / x1.49 | 0.8-0.9 / x1.50 |
| marcato over sustain: first 100 ms / after 0.8 s | +2.0 / 0.0 dB | +2.1 / 0.0 | +2.1..+2.3 / 0.0 | +2.3..+2.4 / 0.0 | +1.5..+2.5 / 0.0 |
| marcato: centroid 50-200 ms over the sustain's at velocity 96 (median of three registers) | x1.03 | x1.06 | x1.06 | x1.12 | x1.09 |
| crescendo on one note (`expr` 0.12 to 1 at velocity 127): rise, smallest 100 ms step | 22.0 dB, +0.13 dB | 22.0, +0.12 | 22.0, +0.12 | 22.1, +0.12 | 22.1, +0.12 |
| crescendo: centroid at 0.5, 1.5, 2.5, 3.5, 4.4 s (Hz) | 641 745 806 986 991 | 391 426 487 605 733 | 409 466 556 723 845 | 278 406 575 921 1247 | 547 606 751 1130 1482 |
| release: falls 60 dB within; re-swell; click at note-off (worst) | 0.23 s; 0.0 dB; 0.7 | 0.23; 0.0; 0.9 | 0.23; 0.0; 2.0 | 0.24; 0.0; 1.2 | 0.23; 0.0; 1.6 |
| staccato falls 40 dB within; old note 60-120 ms after the next | 0.28 s; -44.7 dB | 0.28; -31.8 | 0.21; -35.4 | 0.22; -26.8 | 0.16; -35.0 |
| sustain onset (-20 dB point, worst) | 10 ms | 10 ms | 20 ms | under 10 ms | 10 ms |
| repeated notes: what differs between consecutive attacks, over one take replayed (smallest), sustain / staccato | 14.2 / 43.8 dB | 11.9 / 39.9 | 20.7 / 53.0 | 21.0 / 45.9 | 24.3 / 54.7 |
| repeated notes: similarity of consecutive notes (worst), sustain / staccato | **0.99 / 0.98** | **0.99 / 0.99** | 0.88 / 0.87 | 0.81 / 0.96 | 0.90 / 0.84 |
| repeated notes: centroid spread of the takes, median (worst), sustain / staccato | 6.5 % (28) / 4.0 % (7) | 1.4 % (13) / 1.0 % (2) | 5.3 % (12) / 7.1 % (22) | 11.9 % (45) / 2.8 % (20) | 9.1 % (22) / 9.1 % (22) |
| 14 s note: loudness swing, clicks | 0.06 dB, 0 | 0.09, 0 | 0.19, 0 | 0.09, 0 | 0.67, 0 |
| 4 s notes at velocity 30 and 110, every 3 semitones: loudness swing (worst) | 0.66 dB | 0.14 | 0.25 | 0.25 | 0.69 |
| energy below 0.6 f0 (worst) | -75.0 dB | -64.1 | -60.7 | -73.3 | -58.6 |
| 120 s of dense solo writing (315 notes) renders in | 3.5 s | 3.0 s | 6.9 s | 3.0 s | 7.5 s |
| standard battery: reference level, spread over the range | -20.42 LUFS, 0.33 dB | -20.43, 0.35 | -20.15, 0.10 | -20.24, 0.32 | -20.20, 0.06 |
| a tongued attack over the held level (largest of the takes tried) | 0.27 dB | 0.36 | | 0.40 | |

**Baritone subtone**: against the sustain at velocity 60 its centroid is x0.44 (lowest semitone), x0.55 (median),
x0.67 (highest); slurred with `params.legato`: dip 0.95 dB, click score 2.6, worst pitch 1.10 cents; a 9 s note
swings by 0.22 dB with no click; a subtone above E3 is rejected.

Same notes and seed give identical samples (checked on slurs, staccato and vibrato together, and on the section);
another seed gives another performance. `level_calibration.json` is checked against the code on every test run
(20 or 30 random takes, pitches and colours per id: 0.00 to 0.02 dB off; the attack table: within 0.40 dB).

The standard battery's reference level reads -20.4 for the soprano and the alto and -20.2 for the baritone where
the tenor reads -20.15: their level is set on the held tone 0.3 dB under the reference and the attack adds up to
0.3 dB (iteration 14); the table of single notes above reads -20.0 to -19.7 at velocity 96 on all five.

### The four as a section (saxophones_section.py; audition/sax_section_v1.json)

Soprano, alto, tenor and baritone, D minor, sounding pitch, 42 s: a chorale (slurred, `vib` 0.3), six staccato
hits and an accented chord, the leitmotif in four octaves, one chord from pp to ff and back. The mix is this file's
own (equal gains, pans -0.25, -0.10, +0.10, +0.25), for measuring and listening; the real seats are the mixer's.

| | |
| --- | --- |
| worst note of the four parts, any section | 1.85 cents (the soprano, in the octaves; alto 0.68, tenor 0.74, baritone 0.79) |
| chorale, the four parts at one velocity: loudness of each, spread | soprano -25.0, alto -24.7, tenor -24.6, baritone -24.8 LUFS: 0.49 dB |
| hits: the four attacks' -20 dB points lie within | 19.2 ms (worst hit) |
| the swell: mix at 0.5, 2, 4, 5.5, 6.7 s | -30.0, -20.0, -10.7, -20.2, -28.9 LUFS |
| mix: loudest section (momentary), peak, integrated, isolated clicks | -10.7 LUFS (the swell), -1.78 dBFS (the hits), -16.7 LUFS, 0 |

Four parts at one velocity are within half a dB of each other without any balancing: each instrument is levelled
to the same reference. Whether they BLEND is another matter (self-critique 2).

### Auditions (audition/<id>_v1.json, `sections`)

82.5 s each (the baritone 97.4 s with its subtone phrase): a scale tongued and staccato, a ballad phrase with long
notes, a fast line slurred (0.11 s notes) and tongued (0.105 s), a crescendo on one note, one phrase at pp, mf and
ff, accents, the top of the range.

| | soprano | alto | tenor | baritone | saxello |
| --- | --- | --- | --- | --- | --- |
| worst note of any section, cents | 2.40 (fast slurred) | 2.39 (fast slurred) | 2.19 (fast slurred) | 2.17 (fast slurred) | 2.75 (fast slurred) |
| ballad, longest note: vibrato, in its first 0.4 s | 11.6 cents at 5.08 Hz, 0.5 | 10.3 at 4.98, 0.5 | 9.2 at 4.81, 0.4 | 9.5 at 4.79, 0.4 | 11.7 at 5.08, 0.6 |
| the phrase at pp / mf / ff: loudness (LUFS) | -36.6 / -25.0 / -16.2 | -36.7 / -25.1 / -16.1 | -36.4 / -24.8 / -15.8 | -36.4 / -24.8 / -16.1 | -36.4 / -24.8 / -15.9 |
| the phrase at pp / mf / ff: centroid of its longest note (Hz) | 706 / 772 / 1212 | 540 / 638 / 821 | 509 / 734 / 1282 | 477 / 787 / 1490 | 727 / 918 / 1859 |
| crescendo (6 s): loudness at 0.5, 1.5, 2.5, 3.5, 4.5, 5.5 s | -38.4, -32.5, -26.9, -21.1, -17.5, -16.0 | -38.3, -32.5, -26.7, -21.1, -17.6, -15.9 | -38.1, -32.3, -26.5, -20.8, -17.3, -15.8 | -38.4, -32.6, -26.8, -21.1, -17.6, -15.9 | -38.7, -33.0, -27.4, -21.8, -18.4, -16.7 |
| crescendo: centroid at 0.5, 2.5, 5.5 s (Hz) | 623, 883, 1207 | 424, 500, 1053 | 489, 539, 618 | 254, 435, 1134 | 515, 489, 1115 |
| integrated loudness, peak (dry), isolated clicks | -22.0 LUFS, -8.9 dBFS, 0 | -21.9, -9.9, 0 | -21.6, -7.4, 0 | -22.2, -7.7, 0 | -21.6, -7.9, 0 |

The baritone's subtone phrase: -29.6 LUFS at velocity 60, centroid of its longest note 233 Hz, worst note 0.9 cents.
Its scale reads 1.37 cents at worst and its accents 1.19 (before iteration 18: 5.7 and 6.95).

## Iterations (before -> after, measured)

Tenor and saxello:

1. **A target for every harmonic -> the tilt alone.** The first colour model set every harmonic of a take to a
   target envelope (the key's mean, tilted). The level calibration showed residuals down to -6.3 dB and a 4 s note
   whose loudness swung by **6.8 dB** (the tenor's soft A#5; median of the worst swing per take 0.72 dB): the
   harmonics of a take wander by 2-8 dB against each other over the note, and gains that differ from harmonic to
   harmonic turn that into pumping. Now a take is only moved along the tilt, and each filtered version has its own
   gain curve from the take's harmonic tracks. Worst swing of a 4 s note at any colour: **0.54 dB** (tenor), 0.97 dB
   (saxello); in the test (velocity 30 and 110, every 3 semitones) 0.25 and 0.69 dB.
2. **The tilt, fitted with every harmonic counting the same -> weighted by amplitude.** Unweighted, the fit put the
   pivot at 850 Hz (2.2 dB per octave): the many faint harmonics at the top decided, and the strong ones between
   400 and 1700 Hz were left without their rise. Placed on that axis, the two takes of a key stood up to four
   layers apart instead of one (D3 at -1.43 and +1.33; C4's forte take at +2.5, above the 1.6 of a fortissimo, which
   was therefore played darker than the forte recording). Weighted: pivot 300 Hz, 7.5 dB over three octaves; the
   takes stand at -0.08 and 1.00 in the median.
3. **A take's place by its share of energy in the tilted harmonics -> by its harmonic centroid.** With the first
   measure the two takes of a key did not meet where they hand over: the centroid stepped by **x0.59** (C#4) and
   x0.68 (D4) downwards and the harmonics above 1.5 kHz by up to +10 dB (C4, F#4) between velocity 84 and 88. With
   places by centroid, and the loud take taking over earlier where the soft one cannot be brightened by more than
   1.5 units (E4-F#4 stepped x1.23-1.30 until then): **x0.97..x1.26** (tenor sustain), x0.90..x1.14 (saxello).
4. **The swell after the attack.** With the level flattened from 0.17 s after the tone is up, a take's momentary
   maximum stood 0.35 dB over its steady level in the median, 1.3 dB at the 90th percentile; from 0.05 s on: 0.24
   and 0.86 dB. (The one take at 3.7 dB was the cracking A#5, since left out.)
5. **Staccato pitch.** As first rendered, staccatos were up to **5.6** (tenor) and **7.5 cents** (saxello) off
   (95th percentile 2.4 and 4.4), most when darkened: the filter leaves the lower partials, and they sit elsewhere
   than the tone as a whole. A first remedy, tuning a darkened note by its fundamental alone, made it worse (up to
   42.9 cents: on low notes the fundamental is not what is left). The mean pitch of every staccato is now measured
   on renders and played the other way: worst of every semitone, layer and take **1.02** and **1.06 cents**.
6. **The slow drift of a held take.** A 14 s saxello note read +2.7 cents (the loop sits later in the take than the
   stretch the take is tuned on). With the drift read out of every take: 0.60 cents; tenor 0.53.
7. **The pitch of a short tongued note.** In the first audition the fast tongued line (0.105 s notes) had notes
   **4.0** (tenor) and **7.6 cents** (saxello) off; measured for every take, pitch and colour, a tongued tenth of a
   second was up to 8.6 and 15.3 cents off (95th percentile 3.8 and 6.3). Removing the measured scoop completely
   brought the saxello to 2.3 but left the tenor at 5.6 (takes that are heavily darkened, as in iteration 5). The
   attack's measured residual is now taken out for 60 ms and fades by 160 ms: fast tongued line **1.80** and
   **1.55 cents** worst, 1.36 and 1.38 in the auditions.
8. **Which second a take is measured on.** Colour was first measured over two seconds of a take. A take's colour
   moves on over its 5-10 s, and most notes are shorter: the takes of one pitch then differed by 8.2 % in
   centroid in the median, 33 % at the 90th percentile and 41 % at most (tenor, velocity 92, first half second).
   Measured on the first second: **7.1 %, 18 %, 30 %**; saxello 12.3 / 35 / 43 % -> 8.1 / 28 / 38 %.
9. **One take at the saxello's bottom.** Ab3 and A3 have one recording in reach: four repeated notes were the same
   take four times (similarity 1.00). The key's other dynamic, placed on the same colour, is now the second take:
   0.90.

Alto, baritone and soprano:

10. **The growl, measured before it was mapped.** The library's mapping puts growl N on key 36 + N. Measured, the
    takes sound a fifth and more above that, 20-65 cents from any note, and move by 10-45 cents within 1.2-2.3 s.
    An `articulation` that plays F3 a quarter-tone flat when asked for Db2 is not one. Left out; the table stays
    reproducible (`--growl`).
11. **The soprano's two velocity layers are one dynamic.** Read as p and f they would have been placed at s = 0
    and 1 and a tilt fitted between them: 1.0 dB (its "layers" are 0.58 dB apart in level and x1.01 in centroid).
    Loudness would have risen with velocity and the colour not at all. Both are now takes of one dynamic at
    s = 0.5, and the dynamic's colour is the saxello's measured tilt, the nearest instrument with two real
    dynamics (the soprano's one dynamic is as bright as the saxello half way between its two: x1.04 in the
    median, x0.72 to x1.21 by pitch). The
    centroid at velocity 118 is x1.54 that at velocity 36 in the median (saxello x2.07, tenor x1.79).
12. **The baritone was over full scale.** One note at velocity 127 peaked at **+0.5 dBFS** (Db2) and **+1.4 dBFS**
    (E3): the takes' crest factor was 12.7 dB in the median and 17.1 dB at most. With each take's partials spread
    over one period of its note (an all-pass: no level changes): crest **8.9 dB** in the median, 12.3 at most; one
    note at velocity 127 peaks at **-7.4 dBFS**, the whole audition at -7.7.
13. **The baritone's staccato colour jumped** by x0.65 to x2.37 between neighbouring velocities, and its four
    recorded dynamics were not in order at every key (a "louder" layer measured darker than the one under it).
    Two causes: a short note is brighter at its attack than over the body its harmonics were measured on, by a
    factor between x0.87 and x2.41 from take to take; and layers were chosen by nearness alone. With the brightness
    of every short note measured as rendered, and layers handing over in their recorded order: **x0.96 to x1.14**
    per four velocities at every semitone.
14. **The attack's bump.** The baritone's E3 at f stood 2.4 dB over its held level in the first 400 ms: levelled by
    its momentary maximum, the held tone was 2.4 dB too soft, a crescendo on that note ended at -17.9 instead of
    -15.5 LUFS, and a note slurred into (no attack) read louder than the same note tongued. The three later
    instruments are levelled by the HELD tone (the median of the 400 ms loudness 0.7-1.7 s in), and a gain on the
    tongued attack brings its bump to 0.3 dB: needed for 33 % of the baritone's takes, pitches and colours (median
    -0.6 dB, largest -5.6), 2 % of the alto's and the soprano's (largest -1.1). The auditions' crescendo ends at
    -15.9 to -16.0 LUFS on all three.
15. **The subtone, twice.** First its takes were not treated as held (not levelled over their length, not looped):
    a bump of up to 12 dB. Then, held, the takes at D#3 and E3 came out with everything above 450 Hz cut by 30 dB
    at every velocity: a tone that is nearly its fundamental has a centroid that hardly moves with the tilt, so a
    few Hz of difference between two takes asked for more than four layers of tilt. A subtone take is now moved at
    most half a layer towards the common colour. Level over the semitones 0.78 dB, residual -0.31..+0.29 dB.
16. **"Not one take replayed", measured where it shows.** The check of the tenor (similarity of consecutive
    repeated notes over 0.3 s at most 0.97) failed for the alto and the soprano at **0.99** although no take was
    replayed: their takes of one note are that alike (0.95-0.99; the same take twice: 0.996 and more). The suite
    now measures the ATTACKS (80 ms) of consecutive notes against the same line with one take forced: what differs
    is 11.9 dB (alto sustain) to 54.7 dB more than with one take replayed, at least 6 dB demanded, on all five. The
    0.97 limit stays where a second take is another key's (tenor, saxello, baritone); for the other two the number
    is reported (self-critique 4).
17. **Takes that crack**, found by the measure that found the tenor's A#5: both f takes of the alto's Db3, the
    baritone's F3 f and F4 p, one subtone take; and by a new one (energy at half the pitch) ten baritone short
    notes between A3 and C4 that start an octave low.
18. **The baritone's attack was out of tune, and the check that should have seen it did not exist.** The first
    audition's scale had notes **5.7 cents** off (2.6 in the mean), its accents **6.95**. Measured by note length:
    a tongued note of 0.2 s was up to **10.2 cents** off, of 0.3 s 6.0 (the suite checked 0.105 s, 0.45 s and 2 s).
    Cause one: the soft takes rise from as far as three semitones below within 50 ms; the 10 ms curve read off the
    raw recording leaves 20-40 cents of that in the first 60 ms, and iteration 7's remedy, one number held for 60 ms
    and faded by 160, then pushes the note 10-18 cents sharp between 60 and 120 ms. The attack's contour is now
    measured on each prepared take, taken out, and measured again, three times (89 takes; 6 cents flat in their
    first 60 ms in the median, single takes 65 flat to 97 sharp). Cause two: with one take per key and dynamic, the
    second take of a repeated note was the key's OTHER dynamic, filtered across a whole layer: a forte tongue on a
    piano note, which read up to 170 cents flat in its first 40 ms once darkened. The second takes are now the
    semitone neighbours of the same dynamic. Tongued notes of 0.15, 0.2 and 0.3 s, every semitone, three
    velocities, every take: **1.64 cents** at worst of 1152 (a new check, for all five: 1.49 to 2.31).
19. **A neighbour has to sound like the key.** Borrowed as a second take, F3's soft recording at E3 came out with
    -35 dB above 1.5 kHz and a colour that no longer moved with velocity: its second and third harmonics, below the
    tilt's pivot, are stronger than the whole of E3's tone is bright, and no tilt reaches that. A neighbour that
    would have to be moved by more than two recorded dynamics is refused, and the baritone's sustains have their
    brightness measured on renders like its staccatos (rendered over predicted: x0.87 to x1.15). The takes of one
    key and dynamic then differ in centroid by x1.09 in the median, x1.25 at the 90th percentile, x1.67 at worst
    (tenor, by the same survey: x1.085, x1.22, x1.63; alto x1.02, x1.06, x1.11; soprano x1.08, x1.22, x1.33;
    saxello x1.08, x1.43, x2.40).
20. **Two checks that measured something else on the baritone.** "The vibrato grows" read the pitch movement of
    the first 0.4 s: the baritone's attack then moved by 2.5 cents with the vibrato switched off. The check now
    takes the same note without vibrato as its reference (what the vibrato ADDS: 0.0 to 0.3 cents on all five).
    "The accent is brighter" read the first 120 ms of the middle note: a low baritone attack is a transient with
    no harmonics to weigh yet. It now reads 50-200 ms in three registers (x1.03 to x1.12).

## Self-critique: what could not be judged by ear, and where it may sound synthetic

Nobody has listened to this. Everything above is measured; none of it says whether it sounds like a saxophone
played by someone. In the order in which I would listen:

1. **The dynamics are two recordings and a tilt** (the soprano's: ONE recording and another instrument's tilt).
   Piano and pianissimo are the soft take with its upper harmonics taken down, fortissimo the loud take with them
   lifted (by 4.5 dB on the tenor's plateau at velocity 127). A real saxophone does more at the edges: a subtone
   at pp is mostly breath with a nearly pure fundamental (the baritone has a real one, as an articulation; the
   others have none), and a real ff has a beating reed, edge and often a growl. Neither is here. The breath is
   each take's own and is only half followed down, so a soft note may sound cleaner or airier than its neighbour
   depending on the take. In the saxello's audition the crescendo note is 5 % DARKER at 2.5 s than at 0.5 s before
   it brightens (515, 489, 1115 Hz): the take's own colour moves over its first seconds, and at the soft end that
   is larger than the tilt. First listen: `phrase pp` and `phrase ff` in the auditions, and the `crescendo`; on the
   soprano above all, whose pp and ff are the same recording.
2. **Five instruments from four rooms.** The tenor and the saxello carry the room they were recorded in (one
   channel of it); alto, baritone and soprano are dry and close, from three other players, horns and microphones,
   one of them a 1926 Conn. As a section the four are in tune (1.85 cents) and in balance (0.49 dB) and their hits
   land within 19 ms, and none of that says they sound like one section in one place. First listen:
   `sax_section_v1`, the chorale. If the tenor stands apart, it is the room in it.
3. **Mono.** A solo saxophone as a point source is not wrong, but the natural width of a recording is gone. If it
   sounds boxy or doubled in a mix, a little more stage (early reflections) may help.
4. **Repeated notes on the alto and the soprano are nearly one recording.** Their alternate takes are real, but
   they are the same player on the same note at the same dynamic, dry: 0.95-0.99 alike over 0.3 s, attack
   included. What varies beyond that is the engine's chance in level (0.5 dB) and pitch (1.6 cents). A row of
   repeated notes will sound more uniform than on the tenor, whose second takes are other keys. Whether that reads
   as a steady player or as a machine I cannot say. A wider pool (the semitone neighbours, as the soprano already
   has: 0.86-0.99) is one line in `instrument.py` (`rr_reach`).
5. **Derived staccatos (alto, soprano).** A sustain's attack cut after at most 0.14 s and stopped by an envelope
   is not a staccato tongue, which starts harder and ends with the tongue on the reed. Levels, pitch and decay
   measure like the recorded staccatos of the other three; the gesture is not recorded.
6. **The baritone is the most worked-on of the five, which is a warning.** Its waveform is dispersed (the slap of
   the tongue is spread over one period, 2 to 14 ms; it may have lost bite), its attacks have had
   a scoop of up to three semitones removed and their level bump evened (a real baritone attack scoops and
   barks), a third of its attacks are turned down by a table. Every one of these was done to pass a measure. First
   listen: `scale`, `accents` and `fast tongued` of its audition, against any recording of a baritone.
7. **Second takes that do not match** (tenor, saxello, baritone, soprano): a neighbour's recording placed at the
   key's brightness agrees in centroid to 5-12 % in the median, but 45 % at worst in the baritone's test and x1.67
   in the survey (its soft Ab4 take swells in over 1.4 s, is entered late and is darker than its neighbours when
   soft; G4 and Ab4 below velocity 60 are where to hear it). The placing matches the takes at ONE colour; they
   respond differently to the tilt away from it. Their formants are shifted by 6 % (saxello 26 %).
8. **The slur is a crossfade.** 20-60 ms, phase-aligned, with a glide: clean by every measure (dip 1.4 to 3.4 dB,
   nothing of the old note after 60 ms). A real slur has the fingers' transient, and a leap across the break does
   not sound like a step. First listen: `fast slurred`, and the octave leap in the ballad.
9. **The vibrato is one sine, and for three of the five not their player's.** Rate, depth, bloom and brightness
   follow VCSL's tenor and saxello takes, with a little wander; the alto, the baritone and the soprano have no
   vibrato recordings, so theirs is that model with the rate and depth of their register. A player's vibrato
   changes shape and speed inside a phrase, jazz players save it for the end of a note, and (the Weresax notes say
   so) a saxophone's vibrato mostly dips BELOW the pitch; this one is symmetric, so that notes stay in tune under
   it. `vib_delay` and `vib` per note let a composer shape it; nothing does it by itself.
10. **The subtone is one colour.** It gets louder with velocity and barely brighter (centroid velocity 118 over
    20: x1.01 at D#3, x1.44 at G#2, x1.46 at D#2): there is little in it to lift. Above velocity 75 it is a loud
    subtone, which no player produces.
    Db2 and D2 are stretched from Eb2.
11. **The altissimo (tenor F5-E6)** is recorded and in tune, but thin: nearly a sine at every dynamic, so the
    colour has little to move (centroid at C6: 1071 Hz at velocity 1, 1299 at 127), and one of its takes had to be
    dropped. The alto and the baritone have no altissimo at all, and **the baritone has no low A** (C2).
12. **The saxello** rests on eight recordings per style. It passes every check the tenor passes, and I kept it for
    that reason, but a note is up to two semitones from its recording and the low two are stretched below the
    lowest one. Its staccatos are short (0.09-0.15 s of tone as recorded). If it sounds like a pitched-up sample
    between its keys, that is the reason. The soprano saxophone is now the better instrument for a soprano line.
13. **Intonation is very exact.** Every note within 3 cents, attacks flattened to a tenth of their scoop (the
    baritone's to less). Real saxophone intonation is looser, and a tongued attack scoops. If the lines sound
    sterile, `pitch_keep` in the engine is the share of the recorded scoop that stays.
14. **The accent is an envelope**, +4 dB and brighter for a tenth of a second, on the recorded tongue. There are no
    recorded accents, no fall-offs, bends, ghost notes, flutter or key noise, and the one recorded growl could not
    be used: the jazz vocabulary of the instrument is missing, and so is anything between slurred and tongued (a
    soft legato tongue). Bear Sax's key noises are in the library and unused.
15. **Short-note pitch is measured, then cancelled.** That makes the meter right. Whether the ear hears the pitch
    where the meter does, on notes whose partials do not agree with each other or whose first periods are still
    forming (a 70 Hz baritone note has seven periods in a tenth of a second), I cannot say.
16. **The soprano's samples were trimmed and looped by their packager** and are 18 cents sharp in the median as
    delivered; each is re-tuned by resampling (up to 42 cents: 2.5 % in its formants) and I measure their pitch,
    not what was cut from their attacks.

## For the lead

* **Seats** (not in `music/mix/stream_config.json`; nothing outside this folder was touched). As soloists: pan 0,
  send -13 dB. In the woodwinds: `tenor_sax` pan +0.05 (between clarinet and bassoon), `saxello` and `soprano_sax`
  pan -0.12 (with the flute and oboe), `alto_sax` pan -0.04, `baritone_sax` pan +0.14; as a section of four next
  to each other, as in the audition: -0.25, -0.10, +0.10, +0.25. Width 0.3 (it has no effect: the sources are
  mono); send -11 dB; stage -18 dB. High-pass: 170 Hz soprano and saxello (lowest note 208 Hz), 110 Hz alto
  (139 Hz), 80 Hz tenor (104 Hz), 55 Hz baritone (69 Hz). Alto, baritone and soprano are DRY recordings: they may
  want 1-2 dB more stage than the tenor, which has a room in it; I could not judge that.
  Stem: with the woodwinds (`high` in the stream mixer's table; the baritone perhaps `low`, with the bassoon).
* **App**: family `woodwinds`, visual kind `section` with `players: 1`, like the piccolo.
* **After merging**: `python music/perform/instruments.py --update` (the snapshot knows none of the five ids),
  `python music/tools/dynamic_tables.py`, `python music/perform/response.py --update --only soprano_sax alto_sax
  tenor_sax baritone_sax saxello` (all five are monotonic in `dynamic_tables.py --only ...`; they have a `marcato`,
  so response.py will measure a marcato offset), the id table and practical ranges of `music/CONTRACT.md`, and
  three rows in `CREDITS.md` (below). `baritone_sax` has a fifth articulation, `subtone` (37-52): an interpreter
  will not choose it by itself.
* **Libraries**: `tenor_sax` and `saxello` need VCSL; `alto_sax` needs `weresax`, `baritone_sax` `bear_sax`,
  `soprano_sax` `mtg_solo_sax` (each instrument loads only its own). A machine with only the two required
  libraries can create the tenor and the saxello; creating one of the other three raises on the missing path, and
  `vo test saxophones` needs all four.
* **For an interpreter**: send sounding pitch. A run of staccato notes lands within 1.7 dB of a held note at the
  same velocity, and the table of one isolated staccato is the sustain's table less 3.0 to 3.3 dB at every
  velocity, so the staccato offset should come out within a dB of zero. Unslurred notes under 0.2 s in the tenor's
  low register at p are better staccato. For several saxophones together, `vib` 0 to 0.3.
* **The tenor is untouched**: 76 renders of `tenor_sax` and `saxello` (every articulation, slurs, vibrato, runs,
  three seeds) were hashed at the first commit's state and are identical now; their 144 entries in
  `calibration.json` and 116 in `level_calibration.json` are the committed ones, in the committed order.
* A worktree needs the libraries' paths (`music/libraries.local.json` copied from the main checkout). Golden (The
  Tithe's outputs, copied in): 97/97.

## Sources and licence

| library | what is used | licence |
| --- | --- | --- |
| VCSL, the Versilian Community Sample Library (Versilian Studios) | `Aerophones/Reed Aerophones/Tenor Saxophone` and `.../Saxello`: Non-Vibrato, Staccato; Vibrato only measured | CC0 1.0 |
| Weresax 1.003 (Karoryfer Samples, D. Smolken) | the condenser microphone's sustains | CC0 1.0 |
| Bear Sax 1.004 (Karoryfer Samples, D. Smolken) | looped sustains, short notes, subtone | CC0 1.0 |
| MTG Solo Saxophones | the soprano's sustains (alto, tenor, baritone only measured) | CC BY 4.0 |

All four are pinned in `music/libraries.json`. No other sample, impulse response or preset. Everything else is this
folder's code.

**The attribution CC BY 4.0 asks for** (for `CREDITS.md` and wherever the soprano is heard in something shared):

> Soprano saxophone samples: "MTG Solo Saxophones" (https://github.com/sfzinstruments/MTG.SoloSax), from the
> Freesound packs of the Music Technology Group, Universitat Pompeu Fabra (freesound.org/people/MTG/packs/20251,
> 20239, 20247, 20253), trimmed, looped and mapped by kinwie. Licensed under Creative Commons Attribution 4.0
> International (https://creativecommons.org/licenses/by/4.0/). Changes made here: re-tuned, loudness-normalised,
> filtered for dynamics, looped and enveloped by this project's engine.

(The licence asks for credit, a link to the licence and a note of changes; the two Karoryfer libraries and VCSL are
CC0 and ask for nothing, a credit row is courtesy.)

## Files

| | |
| --- | --- |
| `instrument.py` | the five instruments, their takes from calibration.json, the takes left out |
| `saxophones_engine.py` | the playing: line, slurs, vibrato, dynamics, staccato, round robin, and the later switches |
| `saxophones_timbre.py` | the colour: tilt, centre, place, gains, filter kernels |
| `saxophones_calib.py` | measures the recordings of the four libraries -> `calibration.json` (per take; the tilt per instrument) |
| `saxophones_levelcal.py` | measures renders -> `level_calibration.json` (`takes`, `tune`, and for the later three `bright`, `att`, `scoop`) |
| `saxophones_metrics.py` | the measures the tests, the auditions and this file use |
| `saxophones_section.py` | the four-part passage, its mix and its measures |
| `test_saxophones.py` | the test suite -> `test_results.json` |
| `make_audition.py` | the auditions -> `audition/<id>_v1.png`, `.json`, `audition/sax_section_v1.*` (WAVs and PNGs git-ignored) |
