# solo_strings: solo cello and solo viola

Two bowed soloists, one player each. `cello_solo` is the Karoryfer x bigcat cello (CC0), `viola_solo` is the viola of
TinySOL (Ircam, CC BY 4.0). Both play sustain, legato, tremolo, staccato and pizzicato. Every recording is first made
into a steady tone exactly on its key (tuning, drift and any recorded vibrato are measured and taken out), so the
vibrato you hear is the engine's and can be shaped or switched off; loudness follows velocity on one law at every
semitone.

```
python music/vo.py test solo_strings                                  # 233 checks, exit 0 = pass (1.5 to 3 min, 2 processes)
python music/instruments/solo_strings/test_solo_strings.py viola_solo # one instrument
python music/instruments/solo_strings/make_audition.py                # audition/<id>_v<N>.* and duet_v<N>.*
python music/instruments/solo_strings/solo_strings_tables.py          # the tables below (tables.json)
python music/instruments/solo_strings/solo_strings_inventory.py       # what the sources hold (inventory.json, ~6 min)
python music/instruments/solo_strings/solo_strings_calib.py           # condition every take (calibration.json, ~6 min)
python music/instruments/solo_strings/solo_strings_levelcal.py        # level tables through the engine (~15 min)
```

| id | articulations | sounding range | polyphony | tail |
| --- | --- | --- | --- | --- |
| `cello_solo` | sustain, legato, tremolo, staccato | C2-C6 (36-84) | 2 (double stops) | 2.5 s |
| | pizzicato | C2-D5 (36-74) | | |
| `viola_solo` | sustain, legato, tremolo, staccato | C3-A6 (48-93) | 2 (double stops) | 2.5 s |
| | pizzicato | C3-D6 (48-86) | | |

Family `strings`. The output is dry and the same on both channels: both sources are mono recordings.

**What is recorded and what is derived.** Say this to anyone who asks how real it is.

| | cello_solo | viola_solo |
| --- | --- | --- |
| sustain, legato | recorded (bigcat `sus`: four dynamics, a down-bow and an up-bow take of each), keys a minor third apart: two of three semitones are a take moved by one semitone | recorded (TinySOL `ordinario`: pp, mf, ff, every semitone, on one to three strings). Recorded WITH vibrato: the pitch movement and each harmonic's level swing are taken out |
| vibrato | the engine's | the engine's (the player's own is removed) |
| note endings | the engine's (the recordings are cut while the note sounds) | the engine's (the recorded endings are not used) |
| staccato | recorded short strokes (bigcat `staccato`: four dynamics, four takes), started where the tone has formed and lifted to level | **derived**: the first 0.06 to 0.25 s of the sustained takes, started where the tone has formed, lifted to level, then a ring-out made by the engine |
| pizzicato | recorded (bigcat `pizzcato`: four takes, ONE dynamic; velocity is level and brightness) | **derived**: the cello's plucks played an octave up through an EQ measured between TinySOL's viola and cello |
| tremolo | **derived**: bow strokes cut from the down-bow and the up-bow sustained take in turn | **derived**: the same, from the note's take and the take a semitone beside it |

Stretched beyond the recordings: the cello's pizzicato above C5 (the C5 takes moved up one or two semitones); the
viola's pizzicato above C6 (the same two semitones). Nothing else: every other note is a recording of its own key or
of a key one semitone away. Left out although recorded: the viola's A#6, B6 and C7 (above what is written for it).
The lowest note of each instrument is an open string (C2, C3).

## For the lead

* **Nothing outside this folder is touched.** Not refreshed: `music/tools/dynamic_tables.json`,
  `music/perform/instruments.json`, `music/perform/response.json`; `CREDITS.md` already names both libraries.
* **Seats** (not judged by ear). Both are mono sources, so `width` does nothing; a soloist stands in front, so less
  hall than a section. As soloists: `cello_solo` pan +0.30, send -14 dB, high-pass 55 Hz; `viola_solo` pan -0.20,
  send -14 dB, high-pass 110 Hz. In a quartet with the solo violin(s): viola +0.20, cello +0.45. Stems: cello `low`,
  viola `high`. The duet audition uses +0.30 / -0.20 at -12 dB.
* **The app.** Visual kind `section` with `players: 1`, family `strings`, like the piccolo's single light.
* **The cache.** `music/.cache/solo_strings/` holds the conditioned takes: 819 files, 617 MB (built in the main
  checkout's cache). Its key hashes the source of every function that shapes a take, the take's own numbers and the
  size of its file. Without the cache a take is conditioned when first played (0.3 to 0.7 s each), and gives the
  same samples (checked with an empty cache).
* **Two JSON files belong to the code.** `calibration.json` carries the hash of the conditioning code and the engine
  refuses to start on another one (run `solo_strings_calib.py`). `level_calibration.json` is measured THROUGH the
  engine: after any change to the engine, the settings or the takes run `solo_strings_levelcal.py` (the test
  checks that every take the engine chooses has its row, not that the rows are fresh).
* **For the performance engine.** No `marcato`: the short strokes reach the loud end themselves (tables below).
  `staccato` reads the written duration: the stroke's body lasts 0.06 s to about 0.25 s, so a staccato of 0.14 s and
  one of 0.25 s differ. A run of sustained notes shorter than 0.6 s starts each note the way a short stroke does
  (where the tone has formed), so soft short sustains are not late. Double stops are two events; a chord of three or
  four notes must be broken by the writer (polyphony 2).
* `describe()` is the base class's. The engine takes three options that only tools use: `cal=False`,
  `humanize=False`, `speak=False`.

## Writing for them

**`sustain`**: one bow stroke. Notes that follow each other without a slur change the bow (the old note ends under
the new one within 0.09 s); on the cello a re-bowed note alternates between the down-bow and the up-bow take. A note
shorter than 0.6 s speaks at once (it starts where its tone has formed); a longer one has the take's own attack,
which at p blooms over 0.1 to 0.3 s. `expr` shapes the dynamic inside the note (swells, a niente at both ends): the
takes change with it, in phase.

**`legato`** (or `params.legato = True`): a note that starts within 40 ms of the end of the note before, in the same
line, is slurred to it: no new attack.
* up to a minor third the pitch moves continuously to the new note in 45 ms while the two takes crossfade in
  phase (a finger put down or lifted);
* a wider interval is a quick crossfade (20 to 50 ms) with a small scoop: a shift or a string crossing, without a
  slide;
* `params.portamento` (0..1, on the note that is arrived at) slides the whole interval, in 0.06 s (just above 0) to
  0.3 s (1.0), centred on the note's start;
* the same pitch again under one slur gets a small dip (2.5 dB): portato.
The vibrato runs on through a slur.

**`tremolo`**: unmeasured bow tremolo, 12.5 strokes a second (`params.rate`, 6 to 18), each stroke a little
different in length and strength. Two tremolo notes that start together share their strokes (one bow). Slurred
tremolo notes change pitch inside the trembling. `expr` for crescendo.

**`staccato`**: one short stroke whose body lasts the written duration (at least 0.06 s; at most the take's own
length on the cello, about 0.2 to 0.3 s, and 0.25 s on the viola), then the string rings out (20 dB in 0.06 to
0.16 s, longer on low notes). `params.hold` (s) sets the body instead of the duration. The next bowed note of the
line stops the ring. Four takes in turn on the cello; on the viola the note's own take and its neighbours.

**`pizzicato`**: rings out, at most `params.ring` (default 2.0 s) after the written end, and is stopped when the same
pitch is plucked again. One recorded dynamic: velocity sets level and brightness, and above velocity 96 a pluck
gains less than a bowed note (+2.2 dB at 127 against +4.5 dB). Four takes in turn.

**Vibrato** (sustain, legato, tremolo): what TinySOL's own players do, measured (table below).
* `params.vib`: amount, 1.0 by default; 0 = senza vibrato (a straight tone); up to 1.5.
* `params.vib_rate`: Hz, instead of 5.0 to 5.5 by dynamic. `params.vib_delay`: seconds added before it blooms.
* It is smaller at soft dynamics and in the low register, absent on a note under 0.15 s, half way at about 0.45 s
  and full from 0.75 s; on a fresh bow it starts at a quarter of its depth and blooms within half a second, then
  keeps growing slowly while the note is held. Depth and rate wander. Each harmonic's level moves with the pitch,
  as it does when a real vibrato sweeps the body's resonances.
* The mean pitch stays on the note (table below).
* The open low C of each instrument (C2, C3) has none unless `params.vib` is given: there is no finger on it.

**Other params**: `detune` (cents); `attack` (s: a soft start of that length, read from inside the take, for a
dal niente); `release` (s: how long the note takes to die away after its end; default 3 x the ring time of its
register); `string` on the viola (`"C"`, `"G"`, `"D"`, `"A"`, or 1 to 4 with 1 = A): sul G and the like. A pitch that
is not on that string is a `PlayabilityError`. Without it the viola takes the highest string on which the note is
stopped (the lowest position), never an open string except the low C.

**Double stops**: two notes at once, each 1.5 dB softer than alone (the bow is shared). Two lines that start
together share one vibrato.

Same `(notes, seed)`, same samples. Another seed changes the small things: which bow comes first, the wander of the
vibrato, and a scatter of 1.5 cents and 0.3 dB either way per note.

## Auditions

`audition/cello_solo_v1.*`, `audition/viola_solo_v1.*` (74.5 s each): a two-octave scale (up detached, down slurred),
the leitmotif slowly with swells, a fast passage (slurred, short strokes, a run of strokes that grows), pizzicato, one
phrase at pp, mf and ff, a tremolo with a crescendo, a swell from nothing to ff and back, double stops.
`audition/duet_v1.*` (30 s): the viola sings over the plucked cello, the cello sings under the viola's short strokes,
a cadence in sixths. Measured dry: cello -22.2 LUFS integrated, loudest 400 ms -16.4, peak -8.8 dBFS; viola -22.0,
-16.3, -6.1; duet -22.7 LUFS, the viola 0.9 LU under the cello; no isolated clicks in any of the three. The pp, mf
and ff phrases read about -34, -23 and -16 LUFS. The PNGs are spectrograms with the loudness under them.

## What the two sources hold (measured)

`solo_strings_inventory.py` reads every WAV at its own sample rate; `inventory.json` has the numbers per file.
Pitch is in cents against equal temperament at A4 = 440; vibrato is the pitch movement between 3.5 and 9 Hz as a
sine amplitude; "noise" is harmonics against what lies between them (the files have no silence to measure: bigcat's
are cut tight at both ends, TinySOL's lead-in is digital zero).

| | bigcat cello: sustain | TinySOL cello | TinySOL viola |
| --- | --- | --- | --- |
| Format | 24-bit, 44.1 kHz, mono | 16-bit, 44.1 kHz, mono | 16-bit, 44.1 kHz, mono |
| Notes | 17 keys, C2 to C6 in minor thirds | 49 keys, C2 to C6, every semitone | 49 keys, C3 to C7, every semitone |
| Dynamics, takes | p, mp, mf, f; a down-bow and an up-bow each: 136 files | pp, mf, ff; on 1 to 3 strings: 291 files, no second take | pp, mf, ff; on 1 to 3 strings: 309 files, no second take |
| Length | 2.2 to 7.3 s; cut while the note sounds (no ending) | 5.7 to 12.1 s, with the ending | 6.6 to 10.6 s, with the ending |
| Tuning: mean / worst / share beyond 5 cents | 2.9 / 13.2 / 15 % | 3.8 / 12.3 / 28 % (the 53 its makers retuned: 2.3 / 9.6) | 3.6 / 15.6 / 28 % (the 85 retuned: 1.6 / 8.7) |
| Vibrato in the takes | none: 0.5 to 0.7 cents | yes: 9.5 / 12.5 / 15.2 cents at pp / mf / ff, 5.0 to 5.35 Hz (open strings: none) | yes: 7.0 / 10.4 / 12.2 cents, 5.4 to 5.5 Hz (open strings: none) |
| Level (momentary max, median) | -27.0 / -21.3 / -18.2 / -15.6 LUFS | -41.4 / -31.6 / -22.4 LUFS | -46.4 / -37.6 / -27.8 LUFS |
| Harmonics against noise, median | 33 / 39 / 40 / 38 dB | 31 / 33 / 33 dB | 30 / 33 / 33 dB |
| Level drift inside a note, median | 3.5 to 6.0 dB | 3.6 to 4.5 dB | 3.2 to 6.1 dB |

bigcat also holds 270 short strokes (`staccato`: 17 keys, four dynamics, four takes; two files are missing), 52
plucks (`pizzcato`: 13 keys C2 to C5, four takes, one dynamic) and 21 noises (knocks and harmonics, not used). Its
file names are an octave low: "C1" is the open C string, C2.
* The short strokes are slow: the level peaks 0.21 s after the start of the file (median, every dynamic), a loud
  one begins with 50 to 100 ms of bow noise before a pitch forms (the low C string: 200 ms), and the loud ones are
  sharp: +5 cents on average, the worst take +24.
* The plucks: mean 4.8 cents off, worst 11; the low C rings 5.7 s, a C5 0.6 s.
* Something recurs in both libraries at -27 to -35 dB under the loudest harmonic: narrow peaks between the harmonics
  near 210, 345, 455 and 607 Hz (cello) and 345, 450, 730 and 905 Hz (viola). They look like the bodies' own
  resonances ringing in the bow noise. Left alone.
* **The wolf note.** bigcat's forte down-bow on F#3 growls: partials at 0.54, 0.86, 1.14, 1.43 ... times the
  fundamental, the one at 1.14 only 19.5 dB under the loudest harmonic, 14.4 dB of the take's energy between its
  harmonics (the cello's median: 30.8 dB). What lies between its harmonics is turned down by 16 dB when the take is
  conditioned (22.6 dB and 25.9 dB afterwards). Its first second stays a little hollow (the low harmonics 3 to 5 dB
  down): that is the largest colour step in the tables below.
* **A3 on this cello is nearly a bare fundamental** (the second harmonic 20 dB under it, at every dynamic): the note
  sits on a body resonance. G#3 and A#3 are that take moved by a semitone.

**Which cello is better for sustained notes: bigcat.** It has no vibrato to remove (0.5 cents against 9.5 to 15.2),
5 to 7 dB less noise between the harmonics at mp to f, four dynamics instead of three, two bow directions instead
of one take, and it was recorded 7 to 14 dB hotter, at 24 bits. TinySOL has what bigcat lacks, every semitone and
the ends of the notes, but its takes would have to be steadied like the viola's and its cello is another
instrument in another room. TinySOL's cello is therefore used only as a measuring stick: for the vibrato targets,
the ring-out times and the EQ of the viola's plucks.

**TinySOL's attribution** (CC BY 4.0, required): Carmine Emanuele Cella, Daniele Ghisi, Vincent Lostanlen, Fabien
Lévy, Joshua Fineberg, Yan Maresz: "TinySOL: an audio dataset of isolated musical notes" (version 6.0), Zenodo,
doi:10.5281/zenodo.3685367. The recordings are from Ircam's Studio On Line. They are changed here (retuned, their
vibrato removed, levelled, cut): CC BY asks that this be said. The Karoryfer x bigcat cello (Karoryfer Samples and
bigcat instruments, played by Kamila Borowiak) is CC0; no credit is required, it is given anyway. `CREDITS.md`
names both.

**How TinySOL's players vibrate** (what the engine's vibrato aims at; `calibration.json`, `measured.vibrato`):

| | pp | mf | ff | lowest octave | 2nd | 3rd | top |
| --- | --- | --- | --- | --- | --- | --- | --- |
| cello: depth, cents | 9.5 | 12.5 | 15.2 | 7.5 | 12.3 | 13.0 | 16.9 |
| cello: rate, Hz | 5.0 | 5.2 | 5.35 | 4.9 | 5.2 | 5.2 | 5.2 |
| viola: depth, cents | 7.0 | 10.4 | 12.2 | 8.8 | 10.4 | 9.5 | 9.5 |
| viola: rate, Hz | 5.5 | 5.4 | 5.5 | 5.4 | 5.4 | 5.5 | 5.7 |

Their vibrato is there from the start of the note (30 to 70 % of its depth after 0.1 s) and full after 0.3 to
0.7 s; these are single long notes played for a sample library, so the engine adds what a phrase needs (none on
short notes, a slower bloom). Under it each harmonic's level swings by 0.9 to 3.2 dB (medians per harmonic and dynamic; the
fundamental least), with a slope of 0.11 to 0.12 dB per cent (median) whose sign and size differ from note to note: two notes
that share a frequency agree on the sign in only 68 to 71 % of the cases, so no fixed resonance curve could be read
out of it.

## How it is built

**Conditioning** (`solo_strings_cond.py`, cached). Every sustained take: a zero-phase high-pass under its
fundamental; its whole pitch curve is measured (YIN every 5 ms, smoothed at 14 Hz) and read out by resampling, so
vibrato, drift and mistuning become a steady tone exactly on the key; on the viola each harmonic's level movement
at vibrato rates is levelled (the harmonics are split into bands, each band's envelope followed up to 40 Hz and
divided by its own 0.4 s average); the slow level drift is flattened (80 %); the wolf take is combed. Every bowed
take also gets a "speak" point (where its build-up is 13 dB under the tone) and a boost curve that brings it to
level within 30 to 60 ms from there (at most 10 dB, 3 dB while it is still bow noise). Short strokes and plucks are
tuned by one measured number per take.

**The engine** (`solo_strings_engine.py`). Notes are put into at most two lines. A sustained line is a chain of
segments, one per slurred note and one more wherever a note's dynamic crosses into another recorded dynamic. Because
every take is steady on its key, two takes of one pitch can be joined in phase: a segment starts its take at the
shift (within half a period) that correlates best with the segment before, and the crossfade is linear. So a held
note is always ONE take at a time, never two takes of a solo instrument side by side, and a note longer than its
take goes on with slices of the take's own steady part, joined the same way at seeded random places (no loop
period). Colour, loudness, vibrato and note shapes are described under "Writing for them" and in the iterations.

## Measured

`solo_strings_tables.py` writes `tables.json`; the test suite repeats the claims that matter at every semitone.

**cello_solo**: momentary-max loudness (LUFS) of one note by velocity

| articulation | note | v20 | v36 | v50 | v64 | v78 | v92 | v108 | v127 | range |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| sustain | C3 | -38.2 | -34.3 | -30.9 | -27.5 | -24.1 | -20.7 | -17.9 | -15.2 | 23.0 dB |
| sustain | C4 | -38.2 | -34.3 | -30.9 | -27.5 | -24.1 | -20.7 | -18.0 | -15.2 | 22.9 dB |
| sustain | C5 | -38.2 | -34.3 | -30.9 | -27.5 | -24.1 | -20.7 | -18.0 | -15.2 | 22.9 dB |
| staccato | C3 | -39.6 | -35.7 | -32.3 | -28.9 | -25.5 | -22.1 | -19.4 | -16.6 | 22.9 dB |
| staccato | C4 | -39.6 | -35.7 | -32.3 | -28.9 | -25.5 | -22.1 | -19.4 | -16.6 | 22.9 dB |
| staccato | C5 | -39.6 | -35.7 | -32.3 | -28.9 | -25.5 | -22.1 | -19.4 | -16.6 | 22.9 dB |
| pizzicato | A#2 | -41.1 | -37.2 | -33.8 | -30.4 | -27.0 | -23.6 | -21.8 | -20.4 | 20.7 dB |
| pizzicato | G3 | -41.3 | -37.2 | -33.9 | -30.4 | -27.1 | -23.6 | -21.8 | -20.4 | 20.9 dB |
| pizzicato | E4 | -41.6 | -37.3 | -33.9 | -30.4 | -27.1 | -23.6 | -21.8 | -20.4 | 21.1 dB |
| tremolo | C3 | -38.4 | -34.6 | -31.2 | -28.1 | -24.7 | -21.3 | -18.6 | -15.8 | 22.6 dB |
| tremolo | C4 | -38.4 | -34.5 | -31.1 | -27.7 | -24.4 | -21.0 | -18.6 | -15.8 | 22.6 dB |
| tremolo | C5 | -38.2 | -34.4 | -31.0 | -27.7 | -24.4 | -20.9 | -18.5 | -15.7 | 22.6 dB |

Runs of short strokes on C4. First the velocity at which ONE stroke reads the mark (how the performance engine
chooses it; one stroke at velocity 127 reads -16.6 LUFS) and where a run at that velocity lands against the mark;
then runs at fixed velocities beside a held note (LUFS):

| mark | target | velocity for one stroke | run of 0.14 s notes | run of 0.28 s notes |
| --- | --- | --- | --- | --- |
| p | -31.0 LUFS | 55 | +1.2 dB | +1.6 dB |
| f | -21.0 LUFS | 97 | +1.0 dB | +1.6 dB |
| ff | -17.0 LUFS | 125 | +1.3 dB | +1.3 dB |

| velocity | held note | run of 0.14 s notes | run of 0.28 s notes |
| --- | --- | --- | --- |
| 50 (p) | -30.9 | -31.2 | -30.7 |
| 100 (f) | -19.2 | -19.3 | -19.2 |
| 127 (ff) | -15.3 | -15.4 | -15.3 |

Runs of SUSTAINED notes minus their mark (dB), by the length of the notes (s):

| | 0.10 | 0.14 | 0.20 | 0.28 | 0.40 | 0.56 | 0.80 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| p | -1.8 | -1.7 | -1.7 | -1.5 | -1.4 | -1.0 | -0.3 |
| f | -2.4 | -2.2 | -1.8 | -1.8 | -1.9 | -1.4 | -0.1 |

**viola_solo**

| articulation | note | v20 | v36 | v50 | v64 | v78 | v92 | v108 | v127 | range |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| sustain | B3 | -38.1 | -34.2 | -30.8 | -27.4 | -24.0 | -20.6 | -18.0 | -15.3 | 22.9 dB |
| sustain | A#4 | -38.2 | -34.3 | -30.9 | -27.5 | -24.1 | -20.7 | -18.0 | -15.2 | 23.0 dB |
| sustain | A#5 | -38.1 | -34.3 | -30.9 | -27.6 | -24.2 | -20.8 | -17.8 | -15.1 | 23.0 dB |
| staccato | B3 | -39.6 | -35.7 | -32.3 | -28.9 | -25.5 | -22.1 | -19.4 | -16.6 | 22.9 dB |
| staccato | A#4 | -39.6 | -35.7 | -32.3 | -28.9 | -25.5 | -22.1 | -19.4 | -16.6 | 22.9 dB |
| staccato | A#5 | -39.6 | -35.7 | -32.3 | -28.9 | -25.5 | -22.1 | -19.4 | -16.6 | 22.9 dB |
| pizzicato | A#3 | -41.2 | -37.2 | -33.8 | -30.4 | -27.1 | -23.6 | -21.8 | -20.4 | 20.8 dB |
| pizzicato | G4 | -41.4 | -37.2 | -33.9 | -30.4 | -27.1 | -23.6 | -21.8 | -20.4 | 21.0 dB |
| pizzicato | E5 | -41.6 | -37.3 | -33.9 | -30.4 | -27.1 | -23.6 | -21.8 | -20.4 | 21.2 dB |
| tremolo | B3 | -38.5 | -34.6 | -31.2 | -27.9 | -24.5 | -21.1 | -18.5 | -15.8 | 22.7 dB |
| tremolo | A#4 | -38.4 | -34.5 | -31.1 | -27.9 | -24.5 | -21.1 | -18.2 | -15.5 | 22.9 dB |
| tremolo | A#5 | -38.2 | -34.3 | -30.9 | -27.3 | -23.9 | -20.6 | -17.6 | -14.9 | 23.3 dB |

Runs of short strokes on A#4, as above:

| mark | target | velocity for one stroke | run of 0.14 s notes | run of 0.28 s notes |
| --- | --- | --- | --- | --- |
| p | -31.0 LUFS | 55 | +0.8 dB | +1.3 dB |
| f | -21.0 LUFS | 97 | +1.1 dB | +1.2 dB |
| ff | -17.0 LUFS | 125 | +1.1 dB | +1.2 dB |

| velocity | held note | run of 0.14 s notes | run of 0.28 s notes |
| --- | --- | --- | --- |
| 50 (p) | -30.9 | -31.4 | -31.2 |
| 100 (f) | -19.1 | -19.5 | -19.4 |
| 127 (ff) | -15.2 | -15.6 | -15.5 |

Runs of SUSTAINED notes minus their mark (dB), by the length of the notes (s):

| | 0.10 | 0.14 | 0.20 | 0.28 | 0.40 | 0.56 | 0.80 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| p | -3.2 | -2.6 | -2.0 | -1.9 | -1.7 | -1.0 | -1.0 |
| f | -3.5 | -3.1 | -2.6 | -1.9 | -1.4 | -0.4 | -0.3 |

**Every semitone at velocity 96** (both instruments; pitch in cents, the scatter of 1.5 cents per note included):

| | notes | level: spread | pitch: mean of the absolute error | pitch: worst |
| --- | --- | --- | --- | --- |
| cello_solo sustain | 49 | 1.27 dB | 1.19 | 1.46 |
| cello_solo staccato | 49 | 0.01 dB | 1.30 | 3.39 |
| cello_solo pizzicato | 39 | 0.01 dB | 1.12 | 2.59 |
| cello_solo tremolo | 49 | 1.73 dB | 0.61 | 1.53 |
| viola_solo sustain | 46 | 0.65 dB | 1.08 | 1.58 |
| viola_solo staccato | 46 | 0.05 dB | 1.15 | 2.80 |
| viola_solo pizzicato | 39 | 0.00 dB | 1.11 | 2.05 |
| viola_solo tremolo | 46 | 2.20 dB | 0.85 | 1.86 |

The sustained notes' spread is what the vibrato's level swing does on a 400 ms meter; the tremolo's is its strokes.

**Colour by velocity**: centroid of the whole spectrum (Hz), vibrato off, at the velocities of the tables above:

| | v20 | v36 | v50 | v64 | v78 | v92 | v108 | v127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| cello_solo C3 | 399 | 400 | 401 | 430 | 455 | 475 | 521 | 543 |
| cello_solo C4 | 864 | 890 | 915 | 978 | 1081 | 1139 | 1401 | 1462 |
| cello_solo C5 | 950 | 959 | 968 | 1035 | 1061 | 1145 | 1160 | 1190 |
| viola_solo B3 | 510 | 520 | 534 | 588 | 625 | 665 | 766 | 825 |
| viola_solo A#4 | 888 | 919 | 943 | 985 | 1037 | 1098 | 1216 | 1309 |
| viola_solo A#5 | 1758 | 1751 | 1674 | 1815 | 1817 | 1877 | 1813 | 1885 |

The top of the viola hardly changes colour with the dynamic: its three recorded dynamics do not either up there.

**Loudness** follows one law: velocity 96 is -20 LUFS (momentary max of a held note), 30.8 dB per unit of
velocity/127 below it and 18.4 dB above it, so velocity 30 is 16 dB under and 127 is 4.5 dB over. One short stroke
of 0.25 s reads 1.5 dB under a held note of its velocity on the 400 ms meter, one pluck 3 dB under (and less above
velocity 96). At every semitone and thirteen velocities the smallest step upwards is +1.0 dB (sustain and
staccato) and +0.5 dB (pizzicato); velocity 30 to 120 is 18.9 to 20.7 dB for sustained notes, 19.5 dB for short
strokes and 17.7 to 18.0 dB for plucks, at every semitone.

**A run of short strokes** lands where a held note of the same velocity does, at p, f and ff (the second table of
each instrument): this is what the violin section's short strokes could not do (3.5 dB under ff). One stroke at
velocity 127 reads -16.6 LUFS, above the performance engine's ff mark (-17). **Runs of sustained notes** stay
within 2.4 dB (cello) and 3.5 dB (viola) of their mark down to 0.10 s, because a note under 0.6 s starts where its
tone has formed (the violin section: 15.5 dB under at 0.10 s, p).

**Pitch.** Every semitone of every articulation, at four velocities and after a slur: worst 3.5 cents, of which up
to 1.5 is the scatter each note is given on purpose. The mean of a sustained note through its vibrato is within 1.5
cents on the cello and 1.6 on the viola. A 20 s note is within 0.3 cents in its extended part.

**Legato.** Click scores at slurs, leaps, repeated notes, portamento, fast sixteenths, double stops and bow changes:
all under 1 dB (limit 12). Level at slurs against points inside held notes: the mean dip is 1.1 dB at a slur and
0.6 dB inside a note (cello), 0.9 and 0.6 dB (viola); the worst dip at a slur 2.7 and 3.1 dB. 80 ms after its start a
slurred note is within 1.5 cents of its pitch. A swell from nothing to ff and back changes take six times on the
cello and four times on the viola without a click; without vibrato its loudness never falls by more than 0.6 dB
while it rises.

**Headroom.** At velocity 127 a bowed note peaks at -6.7 dBFS or lower and a bowed double stop at -5.1 dBFS or lower;
one pluck at -6.0 (cello) and -3.6 dBFS (viola), two plucks at once at -3.6 and -2.9 dBFS.

**Speed.** One minute of dense writing (272 notes) renders in about 2 s.

## Iterations

Each one was found by a measurement; "before" is the state the measurement was taken in.

1. **Steady takes.** Before: the takes as recorded. Cello: mean 2.9 cents off, worst 13.2, the pitch moving by 1.0
   to 2.5 cents (std) inside a note. Viola: mean 3.6, worst 15.6, 28 % of the takes more than 5 cents off, and a
   vibrato of 7 to 12 cents in every stopped note. After reading out each take's measured pitch curve: 0.02 cents
   mean (worst 0.30) and 0.12 cents of movement on the cello; 0.10 (worst 0.77) and 0.58 on the viola (A4 mf: 8.1 ->
   0.45 cents std). Rendered notes: the pitch table above.
2. **The viola's harmonics after that.** The pitch was steady but each harmonic still swung at 5.4 Hz: A4 mf,
   harmonics 1 to 10: 1.2 1.5 1.1 2.4 4.9 3.2 5.3 3.7 1.9 4.5 dB. First levelling (envelope follower to 16 Hz, at
   most 6 dB, 85 %): 0.4 0.6 0.4 1.3 2.3 1.3 2.4 1.5 0.7 2.2 dB: half of it was left, the follower was too slow for a
   5.4 Hz swing. Second (to 40 Hz, 8 dB, 90 %): 0.2 0.2 0.2 0.8 1.0 0.5 1.0 0.7 0.3 1.3 dB, what bigcat's
   vibrato-free cello takes show by themselves (0.1 to 1.9 dB).
3. **Loudness measured through the engine.** Before (every take normalised to its own steady level): velocity 96
   over the semitones spread by 3.8 dB (cello, sustain), 5.6 dB (cello, staccato), 3.0 and 5.7 dB
   (viola). After 20,154 notes were rendered and their distance from the law
   stored per take, pitch and dynamic (`level_calibration.json`): 1.3 and 0.01 dB (cello), 0.65 and 0.05 dB (viola); every sustained semitone
   within 0.97 dB (cello) and 0.50 dB (viola) of -20 LUFS. What is left on sustained notes is
   the vibrato's own level swing on a 400 ms meter.
4. **Colour across the recorded dynamics.** First version: an EQ from the difference of the two takes' harmonic
   levels, smoothed over three harmonics and held within 10 dB, each take going half way. The test failed: largest
   step between velocities 4 apart x1.26 (cello) and x1.47 (viola), always at a change of take. The two takes of a
   pair differ by up to 36 dB on single harmonics (where the bow sat), which a smoothed, limited EQ cannot bridge.
   Second version: one narrow band per harmonic, applied to the take itself before it is resampled (its harmonics
   stand still there), each take going half way, and where one cannot be lifted (a harmonic that is hardly there)
   the other is cut the whole way. The two takes at their boundary, ratio of the harmonics' centroids: median x1.13
   -> x1.035 and worst x1.58 -> x1.26 (cello, 75 boundaries); x1.19 -> x1.045 and x1.53 -> x1.22 (viola, 46). In the
   velocity sweep of the test: median step x1.010, 95 % of the steps under x1.077, the largest x1.38 (cello: the
   wolf take on F3); x1.011, x1.057 and x1.17 (viola). A shelf of 8 dB per unit of dynamic, the same for every take, keeps
   louder brighter: the louder take of a pair is the brighter one in 99 % (cello) and 98 % (viola) of the pairs.
5. **Colour from semitone to semitone.** The cello is recorded every minor third, so a chromatic line changed
   colour every three notes: step of the harmonics' centroid between adjacent semitones, 90 % of them under x1.45,
   the worst x3.82. Now a take moved to another semitone goes a third of the way (in dB, per harmonic) to the next
   recorded key: 90 % under x1.27, worst x2.43 (A#3 to B3: the A3 take is a bare fundamental and its missing
   harmonics cannot be lifted). The same mechanism puts a viola take borrowed from the next semitone (for a
   repeated note) on the colour of the played note's own take. The viola itself, every semitone its own recording,
   steps by x1.20 (median), x1.67 (90 %), x2.22 (worst): that is the instrument, and it is left alone.
6. **Short notes that speak** (the violin section's lesson). Before (takes played from their start): a stroke came
   within 3 dB of its peak after 98 ms on the cello (median; the slowest 130 ms) and 74 ms on the
   viola (135 ms); a run of 0.14 s strokes at velocity 127 read 3.7 dB under a held note on the cello, and at
   velocity 50 on the viola 12.7 dB under (its soft takes take 0.3 s to bloom). After (speak point and boost): 41 ms (slowest 60) and
   40 ms (72); the same runs 1.1 dB and 0.1 dB over the held note (mean of three registers).
7. **A vibrato that moves the colour.** Before: pitch, a little level and brightness. Each harmonic's level swing
   under the engine's vibrato (median of harmonics 2 to 10, four notes): 1.0 dB (cello), 0.9 dB (viola), of which
   0.3 to 0.4 dB is the floor of the measurement; TinySOL's players: 1.2 to 3.2 dB. After (a fixed jagged slope
   curve over frequency with the measured median slope, times the vibrato's cents, added to the note): 2.1 and
   1.75 dB. The level of the whole note then swings by 0.80 dB per 10 cents on the cello (median over the range; the
   players: 0.68) and 0.82 dB on the viola (0.89); the 90th percentiles are 1.46 (1.22) and 2.05 (1.90).
8. **What the tests found.** The viola's repeated notes played the same take twice in a row at pitches with one
   neighbouring take (a cycle of three): fixed. A viola pluck at velocity 127 peaked at -1.3 dBFS and a plucked
   double stop at -0.6: plucks now gain less above velocity 96 (-3.6 and -2.9 dBFS). The tremolo's strokes went on
   through the release (a re-swell): the bow now stops with the note. Its first stroke was late at soft dynamics
   (the take's slow attack): a tremolo now speaks like a short note. The open low C took vibrato: not any more.

## Self-critique

Nobody has heard any of this. The numbers say the notes are in tune, even, continuous and free of clicks; they do
not say that it sounds like a cellist.

* **Not judged by ear, and the places to listen first:** whether the steadied viola takes still sound like a bowed
  string (their harmonics were levelled one by one); whether the engine's vibrato convinces, above all the made-up
  resonance curve that moves the harmonics (its statistics are measured, its shape is not the instrument's);
  whether a slur of a second really sounds like a finger and a leap like a shift; whether changes of take inside a
  crescendo are inaudible (they are level and click free, and the harmonics meet, but the grain of two takes
  differs).
* **The viola's staccato is derived** and may sound like a cut-off sustained note: it has the attack of an
  on-the-string stroke lifted by up to 10 dB and a ring-out that is an envelope, not a string left by the bow. No
  bounce, no stroke noise, and no second take of its own (the neighbours a semitone away stand in).
* **The viola's pizzicato is derived** from another instrument: a cello pluck an octave up decays twice as fast (20 dB
  in 0.09 to 0.54 s above the open C, most notes around 0.2 s) and the EQ that turns it into a viola hits its limit of 9 dB below
  200 Hz and above 5 kHz. It may sound small and dry, or like a toy cello.
* **The tremolo is derived**: real takes cut into strokes by an envelope (16 dB dips, 12.5 a second). There is no
  noise of the bow turning. It may sound like a tremolo effect on an organ-like tone.
* **Note endings are an envelope** on both instruments (20 dB in 0.1 to 0.26 s by register): no bow leaving the
  string. bigcat has no endings; TinySOL's are not used, to keep the two alike.
* **The cello's colour is uneven around A3 and F#3** (the bare fundamental, the wolf note), and two of three
  semitones are a take moved by a semitone. Its soft sustained notes bloom over 0.1 to 0.3 s when they are longer
  than 0.6 s; shorter ones speak at once, and the change between the two at 0.3 to 0.6 s is a blend of boost, not
  of bowing.
* **The cello's pizzicato has one recorded dynamic**: soft and loud plucks differ by level and a shelf only.
* **Double stops** are two separate lines 1.5 dB down each; nothing rings in sympathy, and the 1.5 dB is a guess.
* **TinySOL is 16-bit and quiet** (pp takes peak 40 to 49 dB under full scale): its noise between the harmonics is
  30 dB under them at pp and comes up with the take.
* **The level tables hold only for the code they were measured with**, and nothing but the hash of the conditioning
  code is checked automatically.
* **Polyphony 2 is a decision**, made without knowing what `violin_solo` does: the lead may want the three alike.

## Copies of core functions (core is read-only)

`solo_strings_dsp.py`: `vresample` is `core.resample._core` for mono with one read position per output sample (the
same Kaiser-windowed sinc table); `yin_track` is `core.analysis.pitch_track_yin` returning frame times and energies
as well (the core function drops quiet frames, so its frames cannot be placed in time).

## Files

| | |
| --- | --- |
| `instrument.py` | the two instruments: ranges, recorded dynamics, which take plays what |
| `solo_strings_engine.py` | lines, segments, phase-aligned joins, colour, vibrato, strokes, plucks, tremolo |
| `solo_strings_cond.py` | conditioning of every take and its disk cache |
| `solo_strings_dsp.py` | resampler, pitch tracker, devibrato, harmonic levelling, filters, joins |
| `solo_strings_inventory.py`, `inventory.json` | what the sources hold, per file |
| `solo_strings_calib.py`, `calibration.json` | the takes, conditioned and measured; what was measured on TinySOL |
| `solo_strings_levelcal.py`, `level_calibration.json` | the level of every take at every pitch and dynamic, through the engine |
| `solo_strings_tables.py`, `tables.json` | the tables above |
| `test_solo_strings.py`, `test_results.json` | the checks |
| `make_audition.py`, `solo_strings_audition.py`, `audition/` | auditions: JSON committed, WAV and PNG not |
