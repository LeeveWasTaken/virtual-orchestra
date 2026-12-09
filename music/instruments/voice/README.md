# voice: sung voices (four solo singers, a voice with recorded slurs, a chamber choir of real voices)

Six ids, family `choir`. All of them are recordings of people singing a vowel: nobody sings words. The synthesised
`choir` (`music/instruments/choir/`) is untouched and stays what it was.

| id | what | from | range (sounding) | articulations | polyphony |
| --- | --- | --- | --- | --- | --- |
| `voice_soprano` | a soprano | VocalSet, singer f3 | Bb3-G#5 (58..80) | sustain, legato, staccato | 1 |
| `voice_mezzo` | a mezzo-soprano | VocalSet, singer f5 | Bb3-A5 (58..81); straight tone to G5 (79) | sustain, legato, staccato | 1 |
| `voice_tenor` | a tenor | VocalSet, singer m3 | A2-G#4 (45..68); straight tone Bb2-C#4 (46..61) | sustain, legato, staccato | 1 |
| `voice_bass` | a bass | VocalSet, singer m8 | E2-G4 (40..67); straight tone Bb2-G4 (46..67) | sustain, legato, staccato | 1 |
| `voice_legato` | a low man's voice on "a" whose slurs are RECORDINGS | Karoryfer legato vocal | D2-Bb3 (38..58) | sustain, legato, staccato | 1 |
| `chamber_choir` | twenty singers, straight tone, two to seven to a part | VocalSet, all 20 singers | Bb2-G#5 (46..80): S 58..80, A 58..79, T 46..66, B 46..67 | aah, ooh, sustain, legato | 8 |

`tail` 0.5 s (choir 0.6). The VocalSet recordings are mono: the four solo voices have both channels alike. The legato
voice is a stereo recording of one singer and stays one (channel correlation 0.97). The choir seats its singers.

```
python music/instruments/voice/test_voice.py          # all six ids, 586 rows, about 2 min, 2 processes
python music/instruments/voice/test_voice.py --full   # voice_legato with all 347 recorded slurs instead of every sixth
python music/instruments/voice/make_audition.py       # audition/<id>_v1.wav (+ _dry.wav, .png, .json)
python music/vo.py test voice
```

`params` (all optional):

| key | values | ids | effect |
| --- | --- | --- | --- |
| `vowel` | `"a"` `"e"` `"i"` `"o"` `"u"` (default `"a"`; `"aah"` = a, `"ooh"` = u) | solo voices, choir | which vowel is sung. One vowel per note: there are no recordings of one vowel turning into another. `voice_legato` has "a" only and refuses any other |
| `tone` | `"vibrato"` (default) or `"straight"` | the four VocalSet voices | with the singer's vibrato as recorded, or the takes they sang as straight tone. Outside the straight range (table above) `"straight"` is refused |
| `part` | `"S"` `"A"` `"T"` `"B"` | choir | the section; refused if the pitch is outside the part. Without it the notes of a chord are shared out from the top, a slurred phrase stays with one part |
| `legato` | `True` | all | same as articulation `legato` (CONTRACT 4) |

Articulations `aah` and `ooh` of the choir are `sustain` on "a" and "u". Velocity and `expr` work as everywhere
(velocity 96 is -20 LUFS). Sounding pitch; fractional pitches are played.

## Measured first: what the two libraries hold

### VocalSet (voice_survey.py, voice_cut.py, voice_summary.py -> survey.json)

A research dataset: 20 professional singers, each singing the same exercises from a sheet, one whole exercise per
file. Nothing is labelled beyond singer, exercise, technique and vowel, so the notes had to be found. The survey
pitch-tracked all 3,474 exercise files (474.6 minutes; the 139 files of songs with words were left out) and found
61,541 notes. The plain techniques (long tones forte, pp and straight; slow arpeggios and slow scales forte, piano
and straight) were then measured finely: 10,966 notes with a steady stretch of at least 0.25 s.

What the exercise sheet gives a singer, and therefore an instrument:

| exercise | notes | steady part of a note (median) | what it is good for |
| --- | --- | --- | --- |
| long tones: forte, pp, straight (also messa di voce, trill, trillo, inhaled) | three: C, the C above, the F above that (women C4 C5 F5, men C3 C4 F4) | 1.0 to 2.7 s | the only notes with a recorded onset and ending; the only long ones |
| slow arpeggios, C major and F major: forte, piano | C E G C' and F A C' F': seven pitches | 0.5 to 0.9 s | the body of the instrument: long enough for three or four turns of a vibrato |
| slow scales, C and F major: forte, piano | thirteen pitches, C to the G a twelfth above | 0.3 to 0.5 s (m3: 0.6 to 0.8) | every white key and B flat; too short to hold |
| straight tone, molto vibrato: arpeggios and scales in C only | C to D a ninth above | as above | the straight tone stops at the D; above it there is one long F |
| fast "articulated" exercises | | 0.09 to 0.10 s | not used: the notes are slurred pulses, none has its own onset |
| belt, breathy, vocal fry, lip trill, trill, trillo, inhaled, messa di voce | | | measured (survey.json), not used |

So every singer has only the white keys and B flat, sang them slurred (a note inside an exercise has no beginning and
no end of its own), and has real onsets on three or four pitches. Several singers drifted or started a semitone high
(f2, f3, f7, m1, m3, m5, m6): those have notes on black keys too, which is why the soprano and the tenor reach more
semitones without moving a recording than the mezzo.

The twenty singers (takes that pass the gates of takes.json per layer; how far off pitch a note is as sung, median;
width of the vibrato in cents, the strongest sinusoid in the pitch curve, with its rate; level above the file's
noise floor):

| singer | voice | takes f / p / s | off pitch | vibrato: arpeggio f, p; scale f; straight | SNR f / p / s | used as |
| --- | --- | --- | --- | --- | --- | --- |
| f1 | soprano | 191 / 221 / 130 | 14.2 | 138, 120; 120; 31 (5.8 Hz) | 46 / 42 / 42 | choir S |
| f2 | soprano | 233 / 242 / 131 | 26.8 | 109, 121; 82; 13 (5.3 Hz) | 44 / 35 / 35 | choir S |
| f3 | soprano | 188 / 237 / 134 | 33.6 | 99, 91; 96; 8 (4.8 Hz) | 47 / 44 / 43 | **soprano**, choir S |
| f4 | soprano | 149 / 168 / 59 | 29.5 | 75, 64; 77; 8 (6.0 Hz) | 43 / 33 / 40 | choir S |
| f5 | mezzo-soprano | 223 / 240 / 128 | 17.3 | 113, 89; 12; 9 (5.3 Hz) | 52 / 48 / 46 | **mezzo-soprano**, choir A |
| f6 | soprano | 183 / 234 / 56 | 18.8 | 86, 82; 53; 7 (5.6 Hz) | 46 / 46 / 39 | choir S |
| f7 | soprano | 188 / 216 / 131 | 24.2 | 90, 75; 82; 8 (4.9 Hz) | 41 / 37 / 38 | choir S |
| f8 | mezzo-soprano | 220 / 251 / 114 | 16.4 | 105, 70; 73; 6 (5.4 Hz) | 44 / 38 / 35 | choir A |
| f9 | soprano | 198 / 188 / 66 | 31.0 | 111, 82; 99; 10 (5.2 Hz) | 40 / 32 / 31 | choir S |
| m1 | baritone | 115 / 221 / 130 | 33.4 | 77, 70; 73; 8 (4.7 Hz) | 46 / 32 / 35 | choir B |
| m2 | tenor | 187 / 218 / 123 | 19.2 | 59, 56; 42; 15 (4.7 Hz) | 42 / 30 / 32 | choir T |
| m3 | tenor | 214 / 216 / 116 | 29.8 | 56, 59; 44; 7 (5.7 Hz) | 45 / 37 / 43 | **tenor**, choir T |
| m4 | bass (?) | 153 / 170 / 65 | 20.6 | 89, 74; 68; 6 (5.0 Hz) | 40 / 28 / 40 | choir B |
| m5 | baritone | 209 / 186 / 55 | 27.8 | 57, 38; 35; 14 (5.0 Hz) | 35 / 28 / 31 | choir B |
| m6 | baritone | 194 / 229 / 67 | 32.6 | 9, 39; 59; 7 (6.1 Hz) | 37 / 30 / 28 | choir B |
| m7 | tenor (?) | 143 / 131 / 101 | 19.4 | 98, 91; 81; 16 (5.4 Hz) | 33 / 23 / 33 | choir T |
| m8 | bass | 178 / 148 / 103 | 23.1 | 42, 22; 14; 9 (5.4 Hz) | 36 / 27 / 40 | **bass**, choir B |
| m9 | countertenor | 206 / 137 / 78 | 19.3 | 27, 27; 24; 12 (5.0 Hz) | 31 / 22 / 24 | choir A |
| m10 | bass-baritone | 37 / 139 / 116 | 20.2 | 93, 99; 74; 17 (4.5 Hz) | 38 / 32 / 34 | choir B |
| m11 | tenor | 162 / 170 / 105 | 23.3 | 61, 67; 23; 11 (5.2 Hz) | 38 / 35 / 33 | choir T |

What that table decided:

* **Nobody is in tune by a tuner.** They sang without accompaniment: a note is 14 to 34 cents from its semitone in
  the median, up to 50 by the way the semitone is assigned. Every take is put on pitch (at most 50 cents: 3 % on
  the formants).
* **The vibrato is wide.** The women swing 64 to 138 cents to either side on a held note, the men 9 to 99. That is
  what "with vibrato as recorded" means here: an opera singer's vibrato, not a pop singer's. On the short notes of
  a scale some of them (f5, m8, m11) sing nearly straight, others (f3, f1) do not. Their straight tone has 6 to 31
  cents left.
* **The four soloists.** Soprano f3: of the seven sopranos the one with the cleanest recordings (SNR 47 / 44 / 43
  dB) who also sang a full set of straight-tone scales (f6 sang hers too fast to cut, f4 and f9 have half as many).
  Mezzo f5: the cleanest of all (52 / 48 / 46), best loops (correlation 0.98), in tune (17 cents). Tenor m3: clean,
  sang his scales slowly (steady parts of 0.6 to 0.8 s where others have 0.35) and in several keys, so 83 % of his
  notes are a recording of that very pitch. Bass m8: the one man who sang the exercises a fifth lower (down to F2).
  His piano takes are the noisiest of the four (27 dB): takes under 20 dB are out, noisier takes cost more when a
  take is chosen.
* **No baritone and no countertenor as soloists.** m1 has 115 forte takes against 221 piano, m9's recordings are
  the noisiest of the set (31 / 22 / 24 dB). Both sing in the choir, where only the straight takes are used.

A tracker's trap worth knowing elsewhere: a soprano's "i" and "u" are nearly a sine (the first formant sits on the
fundamental: second harmonic 17 to 22 dB down, third 45 dB). YIN's usual rule, the shortest period under a
threshold, then stops up to 140 cents sharp, because a sine's difference function is under any threshold well before
its period. `voice_track.track_near` takes the deepest minimum within 3.5 semitones of the known note instead
(checked on synthetic vibrato tones: mean within 0.3 cents, 1 to 4 cents rms).

### Karoryfer's legato vocal (voice_legato_cal.py -> legato_takes.json)

One man's voice on "a": 23 sustains of 4.5 to 8.5 s, 92 short notes (four takes of each note, 0.3 s), 396 recorded
transitions from one note to another, 44.1 kHz stereo 24-bit. The `.sfz` files were read as text.

* **Everything sounds an octave under its file name.** `vowel_a_c4.wav` is 129.5 Hz, the C below middle C. The
  voice is a bass-baritone: C2 to B-flat 3.
* **The lowest two recordings are vocal fry**: 41 % and 71 % of their frames are periodic at all, and the "C2"
  wanders by 201 cents. Left out; the range begins at D2.
* **Tuning.** Sustains: 59 cents flat to 8 sharp, and each wanders by 14 to 79 cents within the note (0.5 s
  averages). Short notes: up to 156 cents from the note they are named for; 39 of 91 are nearer to another semitone,
  and they bend. Transitions: the take starts -62 to +85 cents (5th to 95th percentile) from the old note and
  arrives -58 to +38 from the new one.
* **Transitions.** Usable: 384 of the 393 that could be tracked, 347 of them between the 21 notes kept. Every
  ordered pair within an octave is there except C3 to D2. The singer holds the old note for 0.12 to 0.27 s (median
  0.20), then glides in 0.12 s (10 to 90 % of the interval), and is 3 to 6 dB louder on the higher of the two notes.
  In the raw takes the level dips by 0 to 1.4 dB (median) during the glide, 7.1 dB at worst.
* One dynamic, no vibrato to speak of (3 to 12 cents), no recorded ending (the files are cut while he sings).

## How it is built

### The four VocalSet voices (voice_prep.py, voice_engine.py)

`takes.json` (committed, 1.5 MB) is the cut table: 3,652 takes, each with its file, its first sample, its steady
core, a loop, the semitone it is nearest to and its distance from it, level, noise floor, vibrato, and the energy in
six bands. A build never runs the analysis again. For each soloist it holds the forte (`f`), piano (`p`) and
straight (`s`) takes that pass three gates (20 dB above the file's noise floor; loop correlation 0.70; at most 3 dB
of level between the loop's two ends); for the other sixteen singers the straight takes, for the choir.

**Preparing a take** (once, cached in `music/.cache/voice/<key>/`; the key is a hash of voice_prep.py, voice_dsp.py
and voice_track.py, the file name carries a hash of the take's row):
1. its samples are read from the exercise, with a zero-phase high-pass at 0.6 x the fundamental (room rumble);
2. it is resampled to 48 kHz and onto its semitone in one step;
3. the loop: two points inside the steady core with the same pitch, the same direction of the vibrato and the same
   level, as far apart as the core allows (so a loop holds whole turns of the vibrato), moved by less than a period
   until the 30 ms before them lie on each other; those 30 ms are crossfaded; the level difference that is left
   comes out as a ramp over the loop;
4. the pitch curve of the result is measured (every 5 ms, four seconds), the take is read a second time so that
   its loop averages on its semitone to a fraction of a cent;
5. every take is scaled to one K-weighted level (its steady part; its loudest 400 ms less 1.5 dB if those are
   louder), so velocity 96 is -20 LUFS on every note.

**Choosing a take for a note**: by pitch, length and dynamic.
* Pitch: a take of the note itself if a good one exists, else a neighbour read faster or slower. Never more than
  two semitones (tested on every semitone and vowel).
* Length: a note that fits into a take without its loop takes such a take; a long note takes the longest and
  cleanest loop (a long tone if one is within reach, then an arpeggio note). Scale notes, with loops of 0.2 s,
  are held only where nothing else is near.
* Dynamic: below velocity 72 the piano takes, above it the forte takes. Within a layer velocity is gain (26 dB per
  decade up to velocity 96, 1.5 dB more at 127) and colour: every take is tilted (a shelf above 1.5 kHz) to the
  brightness the singer has at that dynamic on that vowel around that note (the share of energy between 2 and 4
  kHz: piano at velocity 45, forte at 105, a line between). So the layers meet where they hand over, a crescendo
  on one note opens up, and a take that is duller than its neighbours is evened. What forte has more than piano:
  soprano 5.0, mezzo 7.0, tenor 8 (measured 9.6, capped), bass 4.2 dB.
* `tone: straight` takes the straight-tone takes only (one recorded dynamic: gain and the same tilt).
* A note sung again takes the next take of the pool; where the pool is one take, the note begins 70 or 140 ms
  further into it.

**A note's pitch.** A take's loop is on pitch, but a note is not its loop: a 0.6 s note cut from a vibrato of
100 cents has the mean of whatever part of the swing it holds. Every note is therefore put on ITS mean, read from
the take's pitch curve over exactly the stretch the note plays (from 120 ms after its start, where CONTRACT 5
begins to measure and an onset's scoop is over).

**Short notes** (under 0.35 s, and every staccato) are different: nobody sings a sixteenth with a vibrato of a
semitone, and a slice of one is simply out of tune. They are cut where a take's pitch stands stillest for the
note's length (the straight takes usually win; the choice is by measurement, any layer may), and read against
their own pitch curve, so they stand on their pitch. Their colour still follows the velocity.

**Onsets and endings.** Only long tones and the first note of an exercise have a recorded onset (72 to 87 takes
per singer, 37 for the bass); a note that takes such a take and is at least 0.35 s long keeps it. Every other
note begins inside a take's steady core with a raised-cosine fade of 40 ms (ff) to 90 ms (pp). Every note ends with
a fade of 100 to 160 ms; staccato sounds for at most 0.16 s and fades in 60 ms. **These are not recordings of a
singer beginning and ending a note**, and they are the first thing to listen for.

**Slurs.** `legato` has no new onset. The old note glides up to two semitones towards the new one while it fades,
the new one (from its core) arrives from the old one's side, 80 ms, equal power. This is a sampler's slur, not the
singer's: VocalSet's own slurs are in the exercises, between notes of a scale, and are not used.

### The legato voice (voice_legato.py)

* A **sustain** is read against its own slow pitch curve (0.4 s average, then a second pass at 0.25 s): that puts
  it on its semitone and takes the wander out, and leaves what is faster (jitter, the little vibrato there is).
  It loops over 2.6 to 6.5 s between two points of equal level, in phase.
* A **slur** is the recording of that slur. The take is read so that it starts exactly on the old note and arrives
  exactly on the new one (the correction follows the glide, and what a 0.15 s average still shows beside the two
  notes comes out too); its level is led to the sustains' level by its own slow envelope (150 ms), which follows
  the 3 to 6 dB between the two notes and leaves the short dip of the glide in. The old note's sound is crossfaded
  into the take's beginning (60 ms, the take moved by up to a period so the waveforms lie on each other), and
  0.15 s after the glide the take is crossfaded into the new note's long sustain (100 ms, in phase).
  **The glide's middle is put 30 ms after the new note's start.** A live sampler cannot do that: the singer holds
  the old note for 0.12 to 0.27 s in every take, so a played slur arrives that much late. Offline the take simply
  starts earlier.
* Slurs that were not recorded (more than an octave; C3 to D2) are a crossfade like the VocalSet voices'. The same
  note again under a slur joins its sustain in phase.
* A **staccato** note is one of the four recorded short takes of the semitone it is nearest to, read against its own
  pitch curve (a short sung note bends by tens of cents; where it is "on pitch" then depends on who measures what).
* One recorded dynamic: velocity is gain and a tilt of +-3 dB above 1.5 kHz. This is the one voice here whose soft
  and loud are NOT different recordings.

### The chamber choir (voice_choir.py)

A note of a part is sung by every singer of that part who recorded that vowel as straight tone within two semitones
(the engine above, straight takes only). Twenty soloists recorded one at a time become a section by four things:
each singer is put off pitch for each entry (a fixed lean plus a change from note to note, about 5 cents sd, zero
over the singers of the note, weighted by their power), enters up to 45 ms late, is up to 1 dB louder or softer,
and stands at a place of their own (the part's side: S -0.30, A +0.30, T -0.15, B +0.15, 0.7 wide, with a level
and a time difference of up to 0.6 ms between the channels). A part is as loud as ONE solo voice at the same
velocity however many sing (the sum is divided by the square root of their number).

**A part that divides shares its singers out, and its notes share the part's power**: two notes sung at once by
one part have 3 dB less each, three 4.8 dB (notes that overlap by no more than 40 ms follow each other and are not
"at once"; a note keeps its share for its whole length). That is what the halves of a divided section do, and it
is what lets the choir get louder to the top: twenty singers are twenty singers whether they sing four notes or
eight, so the whole choir is never louder than its four parts (-12.5 LUFS at velocity 127), and velocity raises
the level to 127 by the same law as for the solo voices (26 dB per decade to velocity 96, 1.5 dB more at 127).
As first merged, every note of a divided part was a full voice, eight notes at ff would have left full scale
(+0.3 dBFS at worst with that law), and the choir's gain was therefore held 1 dB DOWN at 127: it gained nothing
from velocity 92 to 108 and lost 0.6 dB from 108 to 127 (iteration 11).

## Where a pitch is a neighbour read faster or slower

Reading a recording one semitone faster moves its formants up by 5.9 %, two semitones by 12.2 %: the vowel is a
little smaller or larger, as if sung by a slightly different person. Putting a take on pitch moves them by at most
2.9 %. Share of (note, vowel) pairs by distance to the nearest recording:

| voice | tone | on the note | 1 semitone | 2 semitones | which notes are never a recording of themselves |
| --- | --- | --- | --- | --- | --- |
| soprano | vibrato | 81 % | 15 % | 4 % | Bb3, B3 (her lowest note is C4) |
| soprano | straight | 55 % | 36 % | 10 % | Bb3, B3, F5 (one vowel short), G5, G#5 |
| mezzo | vibrato | 62 % | 32 % | 7 % | Bb3, D#4, C#5, F#5, G#5, A5 |
| mezzo | straight | 45 % | 45 % | 9 % | every black key but one, Bb3, E5, G5 |
| tenor | vibrato | 83 % | 11 % | 6 % | A2, Bb2 |
| tenor | straight | 72 % | 24 % | 4 % | Bb2 |
| bass | vibrato | 69 % | 29 % | 2 % | G#3, Bb3, D#4, E4 |
| bass | straight | 42 % | 43 % | 15 % | most black keys, Bb2, B2, E4, G4 |

That is the best case (the nearest take). A long note may prefer a neighbour with a long loop to its own scale
note with a loop of 0.2 s: of 2 s notes on every semitone and vowel the soprano plays 39 % / 45 % / 16 % at 0 / 1 /
2 semitones, the mezzo 38 / 47 / 16, the tenor 46 / 45 / 9, the bass 33 / 46 / 21 (test_results.json has the rows).
The choir: per singer the same rule, at most two semitones.

The ranges end where a vowel has no take within two semitones. The soprano's stops two semitones earlier: A5 and
Bb5 would be her G#5 raised, scale notes of 0.2 s with a vibrato of 90 cents, and the only notes of the four voices
whose short notes measured more than 5 cents off.

**Vowels between singers.** Third-octave spectra (200 Hz to 8 kHz, level taken out) of straight takes on C, E, G
and C: two singers of one part on the same vowel and pitch are 6.9 to 7.9 dB apart (rms, median), one singer's two
vowels 9.7 to 11.0 dB. So one singer's "a" is nearer to another's "a" than to their own "e", but not by much: the
soprano's "o" and the mezzo's are two different "o". A solo voice's five vowels are at least 2.5 dB apart (tested);
the choir's are the average of its singers.

## Measurements (test_results.json: 586 rows, 0 failures; every number is from the final state)

Per id the standard battery passes: reference level, spread over the range, velocity 30 against 120, headroom,
DC, clicks at every note-off and slur, releases (the buffer ends in digital silence, t60 0.21 to 0.25 s),
determinism, range.

| | soprano | mezzo | tenor | bass | legato | choir |
| --- | --- | --- | --- | --- | --- | --- |
| level at velocity 96, median over the range (LUFS) | -20.0 | -20.0 | -20.0 | -20.0 | -20.0 | -20.0 |
| spread over the range (dB) | 1.5 | 1.0 | 1.4 | 1.1 | 0.5 | 1.5 (ooh 2.8) |
| velocity 30 -> 120 (dB) | 14.1 | 13.8 | 14.7 | 14.0 | 15.2 | 13.9 |
| the engine's table, velocity 20 -> 127 (dB, three registers) | 19.0 to 19.2 | 18.5 to 19.1 | 19.0 to 19.6 | 18.6 to 19.4 | 20.1 to 20.4 | 19.0 to 19.3 |
| the table's smallest step; 92 -> 108; 108 -> 127 (dB) | 0.92; 1.01; 0.92 | 0.92; 0.97; 0.92 | 0.92; 0.97; 0.92 | 0.92; 0.96; 0.92 | 1.17; 1.26; 1.17 | 0.92; 1.01; 0.92 |
| peak, one note at velocity 127 (dBFS) | -12.9 | -14.8 | -12.0 | -12.5 | -11.4 | -11.2 |
| pitch, 2 s notes, every semitone and vowel, worst (cents) | 0.4 vibrato, 0.1 straight | 1.3, 0.2 | 1.8, 0.1 | 0.5, 0.1 | 0.7 (21 notes) | 4.9 (a unison of four) |
| pitch, notes of 0.15 / 0.3 / 0.6 s, worst (cents) | 0.5 / 0.1 / 1.3 | 0.4 / 0.3 / 2.8 | 0.7 / 0.4 / 1.6 | 1.3 / 0.5 / 1.2 | | |
| pitch, staccato, worst (cents) | 0.2 | 0.4 | 0.2 | 0.6 | 4.0 (84 short takes) | |
| pitch, 8 s notes on their loop, worst (cents) | 0.5 | 1.1 | 0.4 | 0.6 | 0.2 (12 s) | |
| vibrato as recorded on held notes: width, rate | 90 cents, 4.9 Hz | 93, 5.2 | 42, 5.8 | 46, 5.1 | none | none |
| straight tone: vibrato left, median (cents) | 5.7 | 6.3 | 4.3 | 6.2 | | |
| slurs: worst click score (limit 12 dB) | 3.4 | 2.1 | 2.4 | 2.2 | 5.4 | 1.4 |
| slurs: level under the quieter note, median / worst (dB) | 2.1 / 6.6 | 2.5 / 5.8 | 1.1 / 4.3 | 1.4 / 2.9 | 0.5 / 2.8 | worst 6.5 |
| slurs: the pitch is halfway after the note's start (ms) | 40 | 39 | 44 | 45 | 18 (set to 30; -3 to 41) | |
| clicks in 8 s notes and in a minute of singing | 0 | 0 | 0 | 0 | 0 (12 s notes) | 0 (30 s of chords) |
| a minute of singing renders in (s) | 1.1 | 1.0 | 1.4 | 0.8 | | 5.0 for 30 s of six parts |

The pitch rows are measured with `voice_track.track_near` over the stretch named (a held note from 120 ms after
its start). The battery's own probes (YIN, five semitones apart) read 1.6 / 1.4 / 1.4 / 0.7 / 2.0 / 4.9 cents at
worst.

* **Velocity.** At three pitches per voice and ten velocities loudness rises with every step (at least 0.46 dB);
  across the hand-over from the piano to the forte takes (velocity 70 to 74, 0.6 dB of gain) the step is between
  -0.4 and +1.0 dB: two different recordings, each levelled to about 1 dB. Velocity 20 to 127 spans 18.6 to 19.7
  dB; above 2 kHz velocity 108 is 3.0 to 10.7 dB brighter than velocity 36 (soprano 3.0 to 5.4, mezzo 8.2 to 10.7,
  tenor 5.2 to 8.9, bass 3.0 to 4.4). A crescendo on one note (expression 0.15 to 1.0) rises by 13.4 to 13.8 dB
  between its first and its last 400 ms and never falls by more than 0.8 dB on the way.
* **Loops.** 8 s notes: no click, pitch within 1.1 cents, loudness of 400 ms windows within 1.9 to 2.6 dB (soprano
  4.9: a long straight F5 that swells by itself). Notes that reach their loop within 2 s: soprano 102 of 115, mezzo
  80 of 120, tenor 120 of 120, bass 100 of 140.
* **Vowels.** The nearest two vowels of a voice are 2.5 to 7.6 dB apart (third-octave spectra, rms), the median
  pair 7.1 to 12.1 dB.
* **A note repeated at once** is another take, or the same take from 70 or 140 ms further in: of nine or ten
  tested pitches per voice, two to five played the same take twice.
* **Legato voice.** Sustains: within 0.7 cents over 2 s and 0.2 over 12 s; pitch sd within a note 6.0 cents in
  the median, 20 at worst (as recorded 10 to 26, with a wander of 14 to 79). Loudness of the 21 notes within
  1.7 dB. Short notes: all 84 within 4.0 cents (as recorded up to 156, and bending). Recorded slurs, all 347
  (`--full`; the default run takes every sixth): the old note within 1.5 cents, the new one within 1.2 from 350 ms
  on (as recorded -58 to +38); no click (worst score 5.5 of 12); the level falls 0.5 dB under the quieter of the
  two notes in the median and 2.8 at worst, and rises 1.8 over the louder at worst; the glide takes 100 ms from
  10 to 90 % of the way (median).
  A transition take is within 3.6 cents (median; 12 at the 90th percentile) of the new note 160 ms after the
  glide's middle. A line of half-second notes: each note within 3.8 cents between its two glides. A line of
  quarter-second notes: 5.9 cents (median) and 20 (worst) in the 50 ms between the glides; at that speed a note
  is hardly more than its two glides, as it is for the singer. The test reports that row, it does not judge it.
* **Choir.** Each of the twenty singers alone, straight tone, is within 2.7 cents (mean within 0.4). The unison of
  a part, by YIN (which weighs the singers by power and is moved by the beating): worst note S 2.6, A 2.9, T 4.9,
  B 3.6 cents; with seeds 1, 2 and 3 the worst note of all is 3.3, 3.9 and 4.8. Pitch sd of the unison 5.9 to
  10.8 cents; its loudness over 50 ms windows moves by 1.5 to 2.0 dB sd (one voice alone 0.2 to 0.6; the
  synthesised choir 1.5 to 4.3). Seven sopranos and three altos on G4 are 1.1 dB apart. A chord on the five
  vowels: the nearest two are 5.8 dB apart. Eight notes: the two channels correlate at 0.55 (parts alone 0.58 to
  0.81; the synthesised choir 0.31), a mono sum loses 1.1 dB.
* **Choir, loudness and headroom.** The table `music/tools/dynamic_tables.py` measures (one dry note of 2 s,
  momentary-max LUFS, velocities 20 36 50 64 78 92 108 127) rises with every step for all six ids; for the choir at
  F#3, D#4 and C5: -38.0 -31.3 -27.6 -24.8 -22.7 -20.9 -19.8 -18.9 / -37.5 -30.9 -27.2 -24.4 -22.2 -20.5 -19.4
  -18.5 / -36.4 -29.8 -26.0 -23.2 -21.0 -19.1 -18.0 -17.1 (19.0 to 19.3 dB; as first merged 16.5 to 16.8, with the
  last two steps +0.04 to +0.10 and -0.61). The sopranos divided on E4 and G4 are 0.7 dB softer than the sopranos
  on G4 alone; eight notes at velocity 127 are 0.3 dB softer than four (-12.9 and -12.5 LUFS). The highest peak
  at velocity 127 over five chords (eight notes in two voicings, six notes, four parts low and high) and three
  seeds is -2.3 dBFS (true peak -2.3 dBTP; the lowest of the fifteen -4.6): 1.3 dB under the limit of CONTRACT 5.

## Auditions (audition/<id>_v1.wav with the hall, _dry.wav, .png, .json; the WAVs and PNGs are not committed)

`python music/instruments/voice/make_audition.py` writes them (about a minute). No click in any of the six
(core.analysis.find_clicks on the dry render). Seconds are from the start of the file.

The four VocalSet voices share one plan (118 s each):

| s | section | what to listen for |
| --- | --- | --- |
| 0.3 | scale (new onset on every note, "a") | **first**: do the onsets pass? They are fades into a held vowel, not a singer starting a note |
| 8.6 | the same staccato | short notes are cut where a take's pitch stands still, mostly from the straight takes: do they sound like the same singer as the scale before? |
| 14.1 | a e i o u on one note, 2.1 s each | are these five vowels, and is the vibrato (soprano 105, mezzo 112, tenor 81 cents on these notes; the bass sings these almost straight) bearable; a loop is running under every one of them |
| 26.7 | a slow slurred phrase | the slurs (crossfades with a glide of up to two semitones); the last note is 3.6 s on its loop |
| 45.2 | the same phrase, straight tone | the other tone: 4 to 11 cents of vibrato left. Is it the same person? |
| 63.6 | a fast slurred line (0.22 s notes) | short slurred notes are flattened: does the line run, or does it sound like a keyboard? |
| 71.0 | crescendo on one note, pp to ff in 5 s | -35 to -19 LUFS; the forte take is darkened at the start and opens up (above 2 kHz: +4 dB soprano, +3 mezzo, +4.5 tenor, +1.4 bass) |
| 78.2, 84.7, 91.1 | one phrase at pp, mf, ff | pp is the piano takes (-32 LUFS), mf and ff the forte takes (-22, -19): one voice at three dynamics, or three voices? |
| 97.6 | the leitmotif on "o" | |
| 109.7 | the four lowest and the four highest notes | the ends: recordings moved by two semitones (four of the eight notes for the soprano) |

`voice_legato` (97 s): scale 0.3, staccato 8.6 (the recorded short takes), slow slurred phrase 14.1 (nine recorded
slurs), fast slurred line 32.6 (28 recorded slurs in 6.4 s: all glide), leaps 40.0 (a fifth, an octave, a sixth, an
octave again, each up and down: **the recorded slurs at their largest: listen here first**), crescendo 50.0, the
phrase at pp, mf, ff 57.1, 63.6, 70.1 (gain and tilt only), leitmotif 76.5, the ends of the range 88.6 (D2 is rough).

`chamber_choir` (99 s): each part alone 0.3 (S), 6.5 (A, three singers), 12.8 (T), 19.1 (B): **first**, is a part
a section or a few soloists? Chorale on "aah" 25.3, on "ooh" 44.7; a swell 64.1 (-27 to -13 LUFS and back); one
chord on a e i o u 71.3; the leitmotif in octaves, sopranos and tenors, slurred 83.1; eight parts at ff 95.2
(-12.4 LUFS; the file's highest peak, -2.9 dBFS dry).

## The choir: do twenty soloists sum to a choir?

Measured, and the answer is yes with four reservations.

* **Pitch.** As recorded, the singers of a part are 5.8 (sopranos), 11.2 (altos), 16.1 (tenors) and 21.1 cents
  (basses) apart (sd of their means on one note; 15 to 55 cents from the flattest to the sharpest). A choir's
  sections are reported at 10 to 15. Here every take is first put on pitch and the scatter is then given back at
  about 5 cents: tighter than these people sang, tighter than most choirs.
* **Vibrato.** Their straight tone has 6 to 17 cents left (table above). With their solo vibrato (64 to 138 cents)
  seven sopranos would be a cluster a third wide: that is why the choir sings straight only.
* **Vowels.** Two singers' same vowel is 7 to 8 dB apart, two vowels of one singer 10 to 11. The sum is a vowel,
  blurred: a real choir is coached to match; these twenty never heard each other.
* **Beating.** The sum breathes like an ensemble (0.9 to 2.2 dB against 0.2 to 0.6 for one voice).

The reservations: (1) **small sections**: three altos (two mezzos and a countertenor, whose recordings are the
noisiest), four tenors; at the top of each part only two sing (the test prints the count per note). (2) **No low
basses**: straight tone was sung from C3; the choir stops at B-flat 2, a fourth above where a choir's basses end.
The synthesised `choir` goes to E2. (3) **One dynamic**: soft and loud are gain and tilt (19 dB of it between
velocity 20 and 127, rising to the top). (4) **Soloists,
close-miked and dry**: twenty individual voices rather than a blended choral sound; the hall has to do the
blending. Whether it is convincing is exactly what cannot be measured.

## Iterations (before -> after, measured)

1. **Finding the notes.** A shortest-path assignment of pitch frames to semitones split a slow scale into 105
   "notes": the soprano swings a semitone to either side. Averaging the pitch over one vibrato period first (180 ms;
   50 ms in the fast exercises): 28 notes for 17 written ones, the extra ones being the slides, which the minimum
   steady length removes.
2. **Loops.** The first search took the first pair of points that matched closely, usually one turn of the
   vibrato (0.17 s in a core of 0.57). Scoring length against mismatch: 0.37 to 0.55 s in the same takes, 2.9 s in
   long tones.
3. **The tracker on nearly sinusoidal vowels** (above): notes up to 21 cents off and a pitch curve with jumps of
   +140 -> every 2 s note within 9 cents.
4. **A note is not its loop.** Two-pass reading of each take and putting each note on its own mean, with the read
   speed of a moved take taken into account (a take read two semitones slower passes through its vibrato 12 %
   slower: 17 cents on a 0.6 s note until that was fixed): worst 2 s note 14 -> 3.6 cents, 0.6 s notes 17 -> 2.8.
5. **Short notes.** Cut from wherever the take began: 28 cents off (0.15 s notes, tenor), staccato 24. Cut where
   the pitch stands stillest and read against their own curve: 0.7 and 0.2 cents (tenor), 4.1 and 4.7 at worst
   (soprano). Slurred notes under 0.35 s get the same treatment (the audition's fast line was 18 to 21 cents off
   in the mean before).
6. **Colour across the hand-over.** A fixed tilt per layer assumed forte is brighter than piano everywhere; where
   it is not (tenor D#4), brightness fell by 3 dB at velocity 72. Leading every take to the singer's local
   brightness: no fall at any tested pitch.
7. **Legato voice, sustains joining a transition**: the phase search read past the end of an array and silently
   did nothing: dips of up to 8.5 dB in the crossfade -> worst 2.8 dB in the tested slurs. Its levels: plateaus
   scaled by pitch progress pumped (bump 8.6 dB) -> the take's own slow envelope (1.9 dB).
8. **Legato voice, short notes**: retuned by their loud middle they read up to 19 cents off by any measure that
   includes their edges -> read against their own pitch curve.
9. **Choir**: seating by level alone gave a channel correlation of 0.97 -> wider seats and a time difference: 0.34
   to 0.82 per part. Eight notes at ff peaked at +0.2 dBFS -> -2.9. A chord without parts put two notes in the
   basses and none in the tenors -> chords are shared out from the top.
10. **Levels**: takes levelled by their loop alone were up to 3.6 dB louder at their beginning (long tones) ->
    levelled by their steady part and capped by their loudest 400 ms: spread over the range 0.5 to 1.5 dB.
11. **The choir's top (after the merge; the lead's velocity table found it).** Iteration 9's cure for eight notes
    at ff was a gain that FALLS above velocity 96 (-1 dB at 127), and no row of the test looked at loudness
    against velocity for the choir: from velocity 92 to 108 it gained 0.04 to 0.10 dB, from 108 to 127 it lost
    0.61, so ff was no louder than f and fff softer. The headroom was needed only because every note of a
    divided part was a full voice (eight notes: 3 dB more than four, as if forty sang). Now the notes a part
    sings at once share the part's power and the gain follows the solo voices' law: 92 -> 108 +1.0 dB, 108 -> 127
    +0.9, velocity 20 -> 127 16.5 -> 19.0 dB, velocity 30 -> 120 11.9 -> 13.9; the highest peak at velocity 127
    over seven chords and six seeds was -2.16 dBFS and is -2.30, with 2.5 dB more gain on every note.
    What changed in the samples: the choir above velocity 96 (+0.97 dB at 108, +2.50 at 127) and the notes of
    a divided part (-3.0 dB each for two). 177 of 190 reference renders are the same samples before and after:
    all 140 of the five solo ids, and the choir's single notes, four-part chords, slurred phrase and swell up to
    velocity 96. The new row (the table's own measure, every step at least +0.5 dB, for all six ids) fails on
    the old law with -0.61.

## What no measurement here can tell

* **Whether the made onsets and endings pass for a singer's.** Most notes begin with a fade inside a sustained
  vowel. There is no breath, no consonant, no glottal attack except on the few notes with a recorded onset, and a
  staccato note is a short slice with two fades.
* **Whether a loop is heard.** Loops are whole turns of the vibrato, in phase, levelled, and no test finds a seam;
  but a held D4 of the mezzo is 0.29 s of her voice again and again, and an ear may hear the pattern. Notes that
  need a loop within 2 s: soprano 102 of 115 (her arpeggio notes are 0.6 s), mezzo 80 of 120, tenor all, bass 100
  of 140.
* **Whether the vibrato is too much.** It is the singers' own (90 and 93 cents for the women). `tone: straight` is
  the alternative; there is nothing in between, and no way to ask for less.
* **Whether neighbours two semitones away sound like the same person**, and whether the tilt that evens the
  colour of the takes makes anything dull.
* **Whether the noise is heard.** Takes are 36 to 52 dB above their file's floor in the median, the bass's piano
  takes 27; a quiet low note of the bass may hiss. Nothing was denoised.
* **Whether the choir blends** (above), and whether five of its sopranos at G5 are pleasant.
* **The legato voice's character**: a rough, folk-like low voice (Karoryfer recorded it for a library of that
  kind), dead straight. Whether its recorded slurs survive being retuned by up to 85 cents at one end and 58 at the
  other with their dignity is for an ear.

## For the lead

* **Seats** (nothing outside this folder was touched; not judged by ear). The solo voices are close, dry, mono
  recordings: as soloists in front.

  | id | pan | width | send | stage | hpf | stem | why |
  | --- | --- | --- | --- | --- | --- | --- | --- |
  | `voice_soprano` | -0.10 | 0.0 | -10 | -18 | [185, 2] | choir | lowest note Bb3 = 233 Hz; mono |
  | `voice_mezzo` | 0.10 | 0.0 | -10 | -18 | [185, 2] | choir | as the soprano |
  | `voice_tenor` | -0.05 | 0.0 | -10 | -18 | [88, 2] | choir | lowest note A2 = 110 Hz |
  | `voice_bass` | 0.05 | 0.0 | -10 | -18 | [65, 2] | choir | lowest note E2 = 82 Hz |
  | `voice_legato` | 0.0 | 0.5 | -10 | -18 | [58, 2] | choir | lowest note D2 = 73 Hz; a stereo recording of one singer |
  | `chamber_choir` | 0.0 | 1.0 | -6 | -14 | [95, 2] | choir | the synthesised choir's seat; lowest note Bb2 = 117 Hz |

  Stem `choir` for all six (it is the voices' stem). If a piece has a soloist against the choir, the soloist may
  want the `high` or `low` stem's lighter compression instead; I could not judge that.
* **App**: family `choir`. Visual kind `choir` for `chamber_choir`. The five solo voices are one person each:
  `choir` if the stage can draw a single singer, else `section` with `players: 1` like the solo strings.
* **After merging**: `python music/perform/instruments.py --update`, `python music/tools/dynamic_tables.py`,
  `python music/perform/response.py --update --only voice_soprano voice_mezzo voice_tenor voice_bass voice_legato`
  (these five have both sustain and staccato; `chamber_choir` has no staccato), the id table of
  `music/CONTRACT.md`, and the `CREDITS.md` row below. After the change to the choir's top (iteration 11) only
  `python music/tools/dynamic_tables.py --only chamber_choir` needs running again: ranges, polyphony and the
  five other ids are as they were.
* **A divided choir part is softer per note** (3 dB for two notes at once): an interpreter that balances a
  six-part chord should know that its doubled parts are halves of a section, as in a real choir. Give the two
  halves to two instances if each should have a full section's weight.
* **Libraries**: the four VocalSet voices and the choir need `vocalset`, `voice_legato` needs `legato_vocal`.
  Creating an instrument reads only the committed JSON; the first note needs the library.
* **Cache**: `music/.cache/voice/<key>/`, one file per take that has been played (about 100 kB to 1 MB each). A
  cold cache prepares a take in about 50 ms (the test suite then takes about 2.5 min instead of 2; after the
  tests the cache holds 1,342 takes and 456 files of the legato voice, 434 MB). The key follows the code;
  folders of earlier keys are dead weight and can be deleted.
* **For an interpreter**: send sounding pitch. Notes under 0.35 s are sung straight whatever the tone. A slurred
  note of the VocalSet voices is halfway 39 to 45 ms after its start; `voice_legato`'s 18 ms. `voice_legato`
  needs about 0.15 s to arrive: lines faster than eighths at 120 are glides. The choir chooses parts itself; give
  `part` when a line must stay with one section.
* A worktree needs `music/libraries.local.json` copied from the main checkout. Golden (The Tithe's outputs): 97/97
  after `vo build the-tithe --app` in the worktree.

**Credits row** (for `CREDITS.md`):

> | Sung voices (`voice_soprano`, `voice_mezzo`, `voice_tenor`, `voice_bass`, `chamber_choir`; `voice_legato`) | VocalSet 1.1 (Wilkins, Seetharaman, Wahl, Pardo; Northwestern University); Karoryfer legato vocal tutorial samples | CC BY 4.0; CC0-1.0 | attribution below; the recordings are changed (notes cut out of exercises, put on pitch, levelled, looped). `music/instruments/voice/README.md` |

and under "Attributions the CC BY sources ask for":

> - Solo voices and chamber choir: Julia Wilkins, Prem Seetharaman, Alison Wahl and Bryan Pardo, "VocalSet: A
>   Singing Voice Dataset", Proc. ISMIR 2018, doi:10.5281/zenodo.1442513 (CC BY 4.0). Notes were cut from the
>   exercises, retuned, levelled and looped; the singers are anonymous in the dataset.

## Sources and licence

| library | what is used | licence |
| --- | --- | --- |
| VocalSet 1.1 (`vocalset`) | `FULL/<singer>/long_tones/{forte,pp,straight}`, `arpeggios/` and `scales/{slow_forte,slow_piano,straight}`: 3,652 notes of 20 singers. Not used: `excerpts` (songs with words), the fast exercises, belt, breathy, vocal fry, lip trill, trill, trillo, inhaled, messa di voce, molto vibrato | CC BY 4.0 |
| Karoryfer legato vocal tutorial samples, commit fac6461 (`legato_vocal`) | 21 sustains, 91 short notes, 347 transitions. Not used: the two lowest notes and the transitions to and from them | CC0 1.0 |

Both are pinned in `music/libraries.json`. No other sample, impulse response or preset. `voice_dsp.varispeed` is
`core.resample`'s windowed-sinc kernel with a position per output sample (copied, CONTRACT 1; the core is not
changed). Everything else is this folder's code.

## Files

| file | |
| --- | --- |
| `instrument.py` | the six ids |
| `voice_engine.py` | one VocalSet singer singing one line: choosing takes, pitch, dynamics, slurs |
| `voice_prep.py` | a take from the exercise to a looped, levelled note on pitch; the cache |
| `voice_legato.py` | the legato voice: sustains, recorded slurs, short notes |
| `voice_choir.py` | parts, lines, singers, seats |
| `voice_dsp.py`, `voice_track.py`, `voice_metrics.py` | reading at a varying speed and small filters; the two pitch trackers; what tests and auditions measure |
| `voice_survey.py`, `voice_cut.py`, `voice_tables.py`, `voice_summary.py`, `voice_legato_cal.py` | the analysis, run with `python -I` (the libraries are data: nothing in them is imported or executed). Needed only to rebuild the JSON |
| `takes.json`, `legato_takes.json`, `survey.json` | cut points and labels; the legato voice's labels and tuning; the survey of all twenty singers (committed) |
| `test_voice.py`, `test_results.json`, `make_audition.py`, `audition/*.png`, `audition/*.json` | tests and auditions |
