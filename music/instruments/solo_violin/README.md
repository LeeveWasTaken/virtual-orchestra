# solo_violin: one violinist (`violin_solo`)

One player, close, for solo lines and chamber writing. Built from the VSCO 2 CE "Solo Violin" recordings
(161 files, 141 used) with our own preparation, calibration and engine.

```python
from core.registry import create
vln = create("violin_solo")            # a second player: create("violin_solo", player=2), or a track named ...2
audio = vln.render(notes, seed=0)      # (n, 2) float32, dry, 48 kHz
```

```
python music/vo.py test solo_violin                              # 177 checks, two processes: 2 to 3.5 min
python music/instruments/solo_violin/make_audition.py            # audition/violin_solo_v1.wav, _dry.wav, .png, .json
python music/instruments/solo_violin/solo_violin_calib.py        # re-measure calibration.json (4 to 5 min)
```

## How it differs from `violins`

`violins` plays VSCO's `Strings/Violin Section` (131 files): fourteen players, whose pitch, vibrato and attacks
are already an average. This folder plays `Strings/Solo Violin`; no file is shared. A section may blend two takes
and nobody hears it. One player may not: two takes of one violinist at once are two violins, with two vibratos
beating. So this instrument is built on one rule, **one take sounds at a time**, and everything a section gets
from blending is done another way:

| | `violins` (a section) | `violin_solo` (one player) |
| --- | --- | --- |
| Soft and loud recording of a note | equal-power crossfade over the dynamic | one of the two, chosen by the note's loudest dynamic (change at velocity 66); level, colour and vibrato depth are continuous across the change (measured, below) |
| Vibrato | the section's average (6 cents), as recorded | the player's own, measured per recording (rate, depth, curve) and reshaped: small on short notes, growing inside a note, wider when louder; `params.vibrato` |
| Tuning | one offset per recording | the slow part of each recording's pitch curve (tuning and drift, up to 61 cents inside one take) is taken out while it plays |
| Stereo | as recorded | one microphone in the middle, the other only as a side signal 12 dB down |
| Short strokes at ff | 3.5 dB short of ff | levelled so that a run reaches it (below) |
| Polyphony | 3 (divisi) | 2 (double stops, with the rules of the instrument) |

## Ranges and articulations (sounding MIDI, enforced; `PlayabilityError` outside)

| Articulation | Range | Source | How it plays |
| --- | --- | --- | --- |
| `sustain` | 55-100 (G3-E7) | Arco Vib | bowed, with the player's vibrato; speaks in 40 ms at f (median), 35 ms at p |
| `legato` | 55-100 | Arco Vib | slurred to the note that ended within 40 ms of its start: no new attack, a 35-90 ms finger change with a short slide |
| `marcato` | 55-100 | Arco Vib | the same bow, started on the string: +4.5 dB bite (2.5 dB at fff) that is gone after 0.2 s, the body 1 dB under a sustain |
| `tremolo` | 55-100 | Trem | bowed tremolo, 12-14 strokes a second as recorded; `params.legato` slurs |
| `staccato` | 55-100 | spic | spiccato one-shot, written length ignored; loudest 48 ms after note-on (median) |
| `pizzicato` | 55-93 (G3-A6) | Pizz | one-shot, rings up to 1.6 s (`params.hold`) |

* **G3 to C7 is recorded** (15 pitches: G A C E G A C E G A C E G A C; sustains are 10 to 16 s long). Inside it no
  note is more than 2 semitones from a recording. **C#7 to E7 is stretched**: the C7 recordings played 1 to 4
  semitones faster (6 to 26 %). Their vibrato speeds up with them (6.3 Hz at C7, 7.9 Hz at E7), so its depth is
  taken down there (to 85 .. 40 %); bow noise and body move up by the same interval. The tremolo of the top
  three semitones and the soft tremolo above G6 come from fewer recordings (see Sources).
* **G3 is the open string**: no vibrato (measured: about 1 cent of pitch movement), and it has no second recording.
* Pizzicato stops at A6: the C7 pizzicato recording has no measurable pitch.
* `max_polyphony = 2`: double stops. Two bowed notes together are rejected when both lie below D4 (only the G
  string can play them), when they are more than a tenth apart and the lower one is not an open string, or more
  than two octaves apart. Each note of a double stop is 1.5 dB softer than alone (the bow's force is shared; the
  pair is 0.7 to 1.4 dB louder than one note). A three- or four-string chord is written the way it is played:
  broken (two notes, then two), or as a strummed pizzicato with short written lengths (the strings ring on).
* `tail = 2.0` s (the pizzicato's ring); a bowed note is gone 0.27 s after its end.
* Dynamic `d = velocity / 127 x expr(t)`. Loudness law for a held note: -20 LUFS at velocity 96, `36 log10(d / d96)`
  dB below, `40 log10(d / d96)` above: velocity 20 is -44.5, 127 is -15.1 LUFS.

### params (all optional)

| Key | Default | Meaning |
| --- | --- | --- |
| `vibrato` | 1.0 | depth of the vibrato: 0 = senza vibrato (the recorded vibrato is taken out, 3.8 cents remain at most), 1 = the player's, up to about 1.5 |
| `legato` | False | same as articulation `legato` (for `tremolo` the only way to slur) |
| `portamento` | 0.35 (0 on a repeated note) | slide of a slur: the new note comes in from `portamento x interval`, at most 1 semitone at the default (more with a larger value), the old one bends half as far |
| `glide` | 1.0 | scales the time of a slur's finger change (35 ms + 5 ms per semitone, at most 90 ms) |
| `attack` | take's own at f; 30-100 ms fade at p | s, fade-in of a bowed note |
| `release` | 0.18 (tremolo 0.14) | s, after note-off |
| `hold` | 1.0 (staccato) / 1.6 (pizzicato) | s, longest ring of a one-shot |
| `detune` | 0 | cents, whole note |
| `player` | 1 | 2 = the second violinist (see "For the lead") |

Per note the engine adds +-1.5 cents, +-0.3 dB and, for one-shots, 0-2 ms (seeded: the same notes and seed give
the same samples).

## For the lead

* **Seat** (a soloist stands in front, left of the conductor): `{"pan": -0.12, "width": 0.35, "send": -15, "stage":
  -20, "hpf": [150, 2]}`: 2 dB drier than the violin sections, narrow like the solo woodwinds. In a quartet: violin I
  pan -0.45, violin II -0.15, both width 0.35, send -14. The mixer's mid signal is exactly one microphone
  (below), so any `width` is safe.
* **App**: visual kind **`section`** with `"players": 1`, family **`strings`**.
* **A second player.** `create("violin_solo", player=2)`, a track whose name ends in `2`, `ii` or `_b`, or
  `params.player = 2`: plays the other recording of every pitch that has one (40 of the 46 pitches; G3, G#3 and
  C#7-E7 have none and share the first player's recording, read from another place) and starts the one-shots'
  cycle one take later, so two solo violins in unison are two violins (measured, below).
* **Tables to refresh after merging** (not touched here): `python music/perform/instruments.py --update`,
  `python music/perform/response.py --update`, `python music/tools/dynamic_tables.py`. `dynamic_tables.py --only
  violin_solo` prints both tables as monotonic (the numbers are below). `music/CONTRACT.md` (ids, ranges, seating)
  and the stream mixer's config do not know the id yet.
* **For the interpreter**: unslurred short notes can stay `staccato` at every dynamic (a run lands +1.2 / -0.8 dB
  from the mark, the same from p to fff); `marcato` for accents and for on-the-string strokes (runs of short
  marcato notes: mean within 0.7 dB of the mark at f, ff and fff). Short `sustain` notes come out 1.1 to 1.7 dB
  under the mark (the bow needs 40 ms). Previewed with `response.py`'s own measure on a temporary table (nothing
  written): `short_below_s` 0.0 (sustain runs stay within 2.0 dB of the mark down to 0.10 s notes, at p and f),
  `staccato_offset_db` -0.3, `marcato_offset_db` +0.5; ff (+3 dB) is velocity 110 staccato and 116 sustain with
  nothing clamped, a sustained fff (+5 dB) is clamped by 0.4 dB.
* **A finding for other folders**: these VSCO recordings are a spaced pair in a room. Left and right differ by -6 to
  +8 dB from file to file and their partials are in arbitrary phase (correlation -0.5 to +1). `core.dsp.pan_stereo`
  pans the MID signal, so an instrument that passes such files through loses different partials on every note once
  `width` is under 1 (the trombones session measured 3 to 8 dB above 2 kHz). Balancing the two channels does not
  cure it; taking one microphone does.

## Sources and licence

VSCO 2 Community Edition (Versilian Studios), **CC0 1.0**, found with `core.paths.library("vsco2ce")`:
`Strings/Solo Violin/Arco Vib` (30 files: 15 pitches x soft/loud), `Trem` (27), `spic` (60: 15 pitches x 2 dynamics
x 2 round robins), `Pizz` (44), read through `SViolinVib.sfz`, `SViolinTrem.sfz`, `SViolinSpic.sfz`,
`SViolinPizz.sfz` (`SViolin-KS.sfz` and `SViolinVib-Quiet.sfz` hold no other recordings). Nothing from VCSL.
All processing is our own code.

* The `Trem` and `spic` files are **named an octave low** (`LLVln_spic_G2_...` sounds G3; the SFZ maps them right).
* **Not used (20 files)**: all 19 soft pizzicato takes (9 of them peak under -30 dBFS in 16-bit files, two at
  -50; against the loud takes their colour is erratic, -10 to +10 dB above the 8th harmonic), so pizzicato plays
  the loud takes at every dynamic; `LLVln_Pizz_C7_f.wav` (periodic in 6 % of its frames: a click). Pizzicato has no
  recording of C6 and G6 (the neighbours play them).
* Tremolo: 13 pitches soft and loud, C7 loud only (it plays the soft dynamics of A#6-E7 too, with the colour law).
* What the recordings are like, measured (`calibration.json`):

| | Arco Vib | Trem | spic | Pizz (loud) |
| --- | --- | --- | --- | --- |
| Tuning against the name (mean) | -8.3 .. +21 cents | -2.0 .. +0.6 | -5.4 .. +6.9 | -22.6 .. +6.4 |
| Slow pitch movement inside a take | 6 .. 61 cents | | | |
| Vibrato, half width (soft / loud takes) | 3.8-10.9 / 4.5-18.0 cents (medians 6.3 / 13.5), 4.3-6.5 Hz | none | | |
| Loudness (prepared take, LUFS) | soft -39.4 .. -26.4, loud -23.9 .. -15.5 | -36.0 .. -17.7 | -46.5 .. -20.6 | -40.7 .. -18.5 |
| Left - right level | -4.5 .. +8.0 dB | -5.7 .. +3.0 | -6.0 .. +5.3 | -1.4 .. +4.1 |
| Left / right correlation | -0.33 .. +0.78 | -0.09 .. +0.81 | -0.49 .. +0.79 | +0.24 .. +0.96 |
| Loudest moment after the start | soft takes swell for 0.1-0.9 s | 7-18 dB hot for 0.35 s | 62 ms (median) | 15 ms |

## How it works

| File | What |
| --- | --- |
| `instrument.py` | `INSTRUMENTS = {"violin_solo": ...}`: takes, lines, vibrato, dynamics, one-shots, double stops |
| `solo_violin_takes.py` | the inventory and the preparation of every recording |
| `solo_violin_engine.py` | variable-rate resampler, pitch tracker, the colour shelf, the safety limiter |
| `solo_violin_calib.py`, `solo_violin_trims.py` | measure the recordings and the rendered instrument, write `calibration.json` |
| `test_solo_violin.py`, `test_results.json` | the tests and their last results |
| `make_audition.py`, `audition/` | the audition |

**One microphone.** The left channel is the signal. What the right channel has that the left has not (the right
minus its projection on the left, followed over 0.4 s) is the side signal, 12 dB down: left = signal + side,
right = signal - side. Left and right are equally loud by construction (measured: within 0.26 dB on every note,
correlation 0.78 .. 0.93), and the mono sum is the one microphone, whatever `width` the mixer sets.

**Preparation of a take** (in memory, when first used): high-pass at 0.72 x its fundamental (at most 180 Hz: some
takes carry rumble at 110-130 Hz), the silence before the onset cut. Bowed takes: cut before the recorded release;
the loudness (1 s mean) and the colour (band above the 8th harmonic against the rest, 0.4 s mean) are held at
their steady values from the end of the attack on. The soft takes swell for up to a second and wander by 10 dB in
colour; the loud tremolo takes start 7 to 18 dB hot. Faster movement (the bow, the vibrato's own amplitude swing)
is untouched. One-shots start 6 ms before they are 9 dB under their peak and end where their decay ends.

**Pitch and vibrato.** Every bowed take's pitch is tracked (YIN, 5 ms) and split at 2 Hz: the slow part is the
player's tuning and drift, the fast part the vibrato. Both curves are stored in `calibration.json` (10 and 50
points a second). While a note plays, one variable-rate resampling pass reads the take so that the slow part
vanishes (every note sits on its pitch wherever in the take it is read) and the vibrato is scaled to the width it
should have:
* the player's own width at this pitch and dynamic: a line through the soft takes (5 cents at A3, 7.6 at A6) and
  one through the loud takes (8.7 to 14.4), interpolated by the dynamic. So the vibrato is the player's, but even
  from note to note (the recordings run from 4 to 18 cents at random);
* x 0.2 at the start of a note, full after 0.45 s (x 0.5 and 0.3 s inside a slur: the hand keeps moving), x 1.15
  late in a long note;
* x 0.1 for a note of 0.12 s, full for one of 0.62 s: a fast passage has almost none;
* x `params.vibrato`. The rate is the recording's (4.3 to 6.5 Hz), and so is the vibrato's swing in loudness and
  colour, which stays when the pitch movement is taken out.

**Dynamics.** The note's loudest dynamic picks the take: soft under velocity 66, loud from there. Then, per
sample: the loudness law; a shelf above the 8th harmonic (48 dB per octave, `10 dB x (d - d of the take)`: the
sustain recordings show 10.4 dB per unit dynamic between their soft and loud takes, the other articulations show
none, so there the slope is ours); the loudness that shelf adds is taken off again (K-weighted share of the band).
Two sets of measured trims per semitone, take and recording put the rendered note on the law: the colour at the
take change (each recording's upper band is moved to the mean of the pitch's soft and loud take, four rounds),
then the level at two or three dynamics. A crescendo on one note (`expr`) stays in one take.

**Lines.** A legato note continues the line: the old note fades into the new one over 35-90 ms (equal power, a dip
of 0.3-1.2 dB), the new note read from inside its sustain and sliding in from up to a semitone away while the old
one bends half as far (they never sit on one pitch: two takes on one pitch would beat). A note repeated within
0.6 s plays the pitch's other recording (the bow's other direction); a pitch that comes back later plays its
nearest one again. A note longer than its recording changes the bow: an 80 ms crossfade to another place of the
take, at least 1.5 s away, where the vibrato is at the same point of its swing.

**One-shots.** A cycle over the two round robins of the nearest recorded pitch and the two of the second nearest
(when within 3.5 semitones), never the same take twice running. Each take is tuned by its measured pitch. A
single one-shot never peaks above -3.5 dBFS (soft knee over the last 3 dB): the peakiest takes flatten at fff.

**Safety limiter** on the sum (-1.5 dBFS, 4 ms look-ahead): idle for single notes and double stops at every
dynamic (tested); it works on four plucked strings ringing together at fff (2.1 dB).

### Copied functions (core is read-only, folders import nothing from each other)

* `solo_violin_engine._vcore / vresample`: `core.resample._core` with one read position per output sample, as the
  violins folder has it (uses `core.resample._TABLE`).
* `solo_violin_engine.yin_track`: `core.analysis.pitch_track_yin`, but every frame is returned with its centre time
  (the core version drops quiet frames, which loses the time axis a vibrato curve needs).
* `solo_violin_takes.flatten_gain`: the idea of `violins_engine.conditioned` (hold the slow level).
* `core.analysis._kweight` (private) is imported for K-weighted levels.

## Pitch measurement

The battery measures the bowed articulations with `pitch_method="yin"` (the mean through the vibrato; the
spectral arg-max follows the vibrato's sidebands). The one-shots are not in the battery's `pitched` list: their
0.03-0.6 s window ends in digital silence, where plain YIN averages arbitrary lags. They are measured at EVERY
semitone and every take of the cycle with `solo_violin_engine.gated_pitch` (the same YIN, only frames within 30 dB
of the loudest) at the contract's +-5 cents.

## Measurements (`test_results.json`: 177 rows, 0 failures; 112 to 136 s on a quiet machine, 176 to 213 s while two other sessions were rendering)

| What | The recordings | Rendered |
| --- | --- | --- |
| Mean pitch, sustain, EVERY semitone, both takes | -8.3 .. +21 cents | worst -1.45 (soft) / -1.61 (loud) cents, mean 0.8 |
| Mean pitch, tremolo / staccato / pizzicato, every semitone (and take) | see above | worst +3.28 / +3.91 / -3.95 cents |
| Velocity 96, sustain, every semitone | loud takes spread 8.4 dB | worst error +0.13 dB, spread 0.02 dB |
| Loudness against the law, every semitone x 11 velocities | | worst +0.20 dB; smallest step +0.86 dB (never down) |
| Take change (vel 64 -> 68), every semitone: level step / colour step | | 0.86 .. 1.03 dB (law 0.95) / worst +0.43 dB, median 0.24 (law 0.31) |
| Velocity 30 -> 127: level / colour | soft to loud take: 8-17 dB / 4.9 dB | 23.0 dB (20 -> 127: 29.4) / median 5.8 dB, smallest 3.5 |
| Vibrato half width, long note at f | 4.5 .. 18 cents | 8.3 .. 14.8 cents, 4.8 .. 6.6 Hz |
| ... first 0.3 s / later | | 5.8 / 10.3 cents |
| ... by velocity 35 / 64 / 68 / 100 / 125 | soft 6.3 / loud 13.5 | 5.6 / 7.8 / 8.8 / 11.4 / 13.0 cents |
| Pitch range inside a note of 0.15 / 0.25 / 0.625 / 2 s | | 3.8 / 4.8 / 20.5 / 26.7 cents |
| Legato join: click score / level dip (mean, worst) / new pitch after 60 ms | | <= 0.9 dB / 2.4 / 7.5 dB / 2.9 cents |
| Repeated notes: similarity of successive attacks | | sustain 0.56, marcato 0.57, tremolo 0.54 |
| 30 s notes: short-term loudness range / clicks / pitch of 2 s windows | takes are 10-15 s | 0.3-0.5 dB / 0 / within 1.3 cents |
| Peaks at velocity 127: one note / double stops (27 cases) / one-shots | | -6.8 / -4.00 dBFS (limiter idle) / -3.8, -3.6 dBFS |
| Left - right / correlation | -6.0 .. +8.0 dB / -0.49 .. +0.98 | within 0.26 dB / 0.78 .. 0.93 |
| Attack: sustain f / p to within 3 dB; one-shots' loudest 10 ms | soft takes 0.1-0.9 s; spiccato 62 ms | 40 / 35 ms; staccato 48 ms, pizzicato 15 ms |
| Release t60 | | 0.27 s (tremolo 0.23) |
| Speed | | 2 minutes of mixed writing (480 notes) in 8.5 s |

### Velocity to loudness (momentary max, LUFS; one dry note; `python music/tools/dynamic_tables.py --only violin_solo`)

| Articulation | Pitch | vel 20 | vel 36 | vel 50 | vel 64 | vel 78 | vel 92 | vel 108 | vel 127 | monotonic |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `sustain` | F#4 (66) | -44.8 | -35.6 | -30.4 | -26.6 | -23.5 | -20.9 | -18.2 | -15.4 | yes |
| `sustain` | F#5 (78) | -44.8 | -35.6 | -30.5 | -26.6 | -23.5 | -20.9 | -18.2 | -15.4 | yes |
| `sustain` | F6 (89) | -44.8 | -35.6 | -30.4 | -26.6 | -23.5 | -20.9 | -18.2 | -15.4 | yes |
| `staccato` | F#4 (66) | -48.0 | -38.8 | -33.6 | -29.8 | -26.7 | -24.1 | -21.4 | -18.6 | yes |
| `staccato` | F#5 (78) | -48.0 | -38.8 | -33.6 | -29.8 | -26.7 | -24.1 | -21.4 | -18.6 | yes |
| `staccato` | F6 (89) | -48.0 | -38.8 | -33.6 | -29.8 | -26.7 | -24.1 | -21.4 | -18.6 | yes |

The law gives -44.5 / -20.7 / -15.1 LUFS at velocity 20 / 92 / 127; this table sits 0.25 dB under it because its
seed draws -0.25 dB of the +-0.3 dB each note varies by (the tests use another seed and `humanize=False` where
it matters). One staccato note alone is 3.5 dB under a held one by design (next table).

### Short notes: where a run lands (momentary max of a 1.7 s run minus the law for a held note at that velocity, dB; mean and range over 6 pitches A3..G#6)

| Articulation | Notes every | p (vel 45) | f (96) | ff (112) | fff (127) |
| --- | --- | --- | --- | --- | --- |
| `staccato` | 159 ms | +1.2 (+1.0..+1.3) | +1.2 (+0.9..+1.5) | +1.2 (+0.9..+1.5) | +1.1 (+0.9..+1.3) |
| `staccato` | 318 ms | -0.7 (-0.8..-0.7) | -0.7 (-1.1..-0.5) | -0.8 (-1.1..-0.5) | -0.8 (-1.1..-0.5) |
| `marcato` | 159 ms | +1.2 (+0.5..+2.5) | +0.7 (+0.1..+1.4) | +0.1 (-0.4..+0.9) | -0.3 (-0.9..+0.4) |
| `marcato` | 318 ms | +0.6 (-0.1..+1.6) | +0.1 (-0.4..+0.7) | -0.3 (-0.9..+0.3) | -0.6 (-1.2..-0.0) |
| `sustain` | 159 ms | -1.5 (-2.1..-0.2) | -1.7 (-2.6..-0.7) | -1.7 (-2.6..-0.8) | -1.7 (-2.6..-0.8) |
| `sustain` | 318 ms | -1.1 (-1.6..-0.6) | -1.1 (-1.5..-0.5) | -1.1 (-1.5..-0.5) | -1.1 (-1.5..-0.5) |
| `pizzicato` | 159 ms | +1.0 (+0.8..+1.5) | +1.0 (+0.8..+1.5) | +1.0 (+0.4..+1.4) | +0.4 (-1.2..+1.2) |
| `pizzicato` | 318 ms | -1.2 (-1.9..-1.0) | -1.2 (-1.8..-1.0) | -1.3 (-1.9..-1.0) | -1.8 (-3.2..-1.1) |

A run of staccato sixteenths at velocity 127 reads -14.0 LUFS (quietest pitch -14.3); a held note at 127 is
-15.1, and ff (reference + 3 dB) is -17. So the loud end is reachable with the short stroke itself; the section's
spiccato stopped 3.5 dB under ff. One staccato note alone reads 3.5 dB under the law on the 400 ms meter (a
pizzicato 4 dB): that is where the single-note table above sits, by design, so that runs land on the mark.

## Iterations (before -> after, measured)

**First engine** (takes prepared, pitch curves, one take per note, level trims): level and pitch were right at once
(velocity 96 within 0.13 dB at every semitone, mean pitch within 1.7 cents, smallest velocity step +0.38 dB).
What was not right, and what was done:

1. **Colour jumped at the take change.** Level of the band above the corner, velocity 64 against 68, every
   semitone: worst **+6.8 dB**, median +2.1 dB, always the loud take brighter. Cause 1: inside one soft take the
   colour wanders by 10 dB with the bow's pressure, so a note's colour depended on where the take was read
   (holding the colour's slow level: worst 5.0 dB). Cause 2: the shelf was a 24 dB-per-octave split at the 6th
   harmonic, and a violin's spectrum falls so steeply there that the band it moved was mostly the skirts of
   harmonics 5 to 7: a gain of 4.8 dB moved the measured colour by 1.9. With a 48 dB-per-octave split at the
   7.5th harmonic, a sharp spectral measure and colour trims measured on the rendered notes in four rounds:
   worst **+0.43 dB**, median 0.24 dB (the law itself gives 0.31 dB for those four velocities). The sharp measure
   also showed what the recordings really do: 10.4 dB per unit dynamic (the first, leaky measure said 5.4), which
   is the slope the law now uses.
2. **Pizzicato.** With the soft takes: pitch worst -6.6 cents, colour at the take change -12.4 dB. The soft
   takes were dropped (above): pitch worst **-3.95 cents**, no change of take, colour step 0.3 dB.
3. **Short notes on the string landed low and uneven.** Run of marcato sixteenths (114 ms) at f against the law:
   **-1.6 dB, from -4.0 to +0.5 by pitch**; at fff -2.5 dB (-4.9 .. -0.4): some loud takes take 60-140 ms to
   speak. Every bowed note now starts where its take has come within 14 dB of its level (marcato: 6 dB), the
   attack's level is held from 0.15 s on, the accent is 4.5 dB: f **+0.9 dB (-0.2 .. +1.8)**, fff -0.3 (-1.3 ..
   +0.6). Sustain runs at f: -2.8 (-5.0 .. -0.6) -> -2.2 (-4.0 .. -0.8). (A bug on the way: a smoothed dB envelope
   padded with zeros read as "loud at once" and put every start point at 0.)
4. **Staccato runs centred.** One note at the law -2.5 dB put a run of sixteenths 2.1 dB over the mark and
   eighths 0.2 dB over; at -3.5 dB: +1.2 / -0.8 dB, the same from p to fff.
5. **Stereo, headroom, timing** (first full test run: 170 rows, 5 failures). Left / right balance worst 1.37 dB
   (the two channels were made uncorrelated over the whole take only) -> **0.26 dB** (followed over 0.4 s). A
   strummed four-string pizzicato at fff peaked at **+1.35 dBFS** -> -1.5 dBFS (safety limiter, idle otherwise).
   The spiccato's loudest 10 ms came 65 ms after note-on in the median (latest 100) -> **48 ms** (latest 90):
   the take starts 6 ms before it is 9 dB under its peak instead of 10 ms before 14 dB.
6. **Rumble.** The first audition's spectrogram showed patches at 110-130 Hz under some notes (below the lowest
   string), lifted with the soft takes' gain: the high-pass went from 110 Hz to 0.72 x the take's fundamental (at
   most 180 Hz). Legato dips eased from 0.4-1.5 to 0.3-1.2 dB (mean dip at a join 2.5 dB -> 2.4 dB; a held
   note moves 1.1 dB by itself).

## Self-critique: what could not be judged by ear, and where it may sound synthetic

Nobody has heard this. From the measurements and from how a violin works:

1. **Legato is a crossfade, not a recorded transition.** 35-90 ms with a short slide. Stepwise slurs should read
   as connected; a wide leap is a quick smear, not a shift of position with its own sound. There is no
   portamento recording, and string crossings sound like finger changes.
2. **The vibrato is reshaped by resampling.** Its pitch movement is the player's curve scaled, so widening it (up
   to 1.8 x where a take is narrow) or removing it leaves the take's own swing in loudness and colour, which a
   player's wider or absent vibrato would not have. `params.vibrato = 0` is a flat pitch with a faint 5 Hz
   shimmer, not a recording of senza vibrato. Every take's rate differs (4.3 to 6.5 Hz), so the vibrato's speed
   changes from note to note; a player's changes too, but with the music.
3. **Two dynamics recorded.** pp and ff are the soft and the loud take with level and a shelf. The law's colour
   slope is what the two takes show (10 dB per unit), but the rendered colour moves less than the shelf's gain
   (median 5.8 dB from velocity 30 to 127, 3.5 dB at the top): a real ff has more bite and noise than this.
4. **Attacks are cut to speak evenly.** Loud takes start where they have come within 14 dB of their level and
   soft takes start inside their tone with a 30-100 ms fade: tidy, but a soft bow's own breath at the start of a
   note is gone, and all soft notes begin alike.
5. **The top fourth of a tone.** C#7-E7 is one recording played up to 26 % faster; the E7's vibrato runs at
   7.9 Hz. Lines should stay at or below C7 when they are exposed.
6. **Pizzicato**: loud takes only, tuned by their mean pitch (a plucked string starts sharp and settles; the
   recordings run -23 to +6 cents); C6 and G6 are neighbours shifted by up to 3 semitones; above E6 the notes are
   short clicks with little pitch, as on the instrument. At fff the peakiest takes are held back (up to
   2.46 dB under the law).
7. **Repeated notes** alternate between two recordings up to 3.5 semitones apart. Level, pitch and colour above
   the 8th harmonic are matched (median 0.2 dB), the rest of the timbre is not: fast repeated notes may limp
   between two tone colours. Staccato has four takes per pitch at best.
8. **Releases are one synthetic fade** (0.18 s); the room of the recordings is cut off with it. Open strings do
   not ring on.
9. **One microphone**: no stereo picture of the instrument beyond a little air; the room comes from the mixer's
   hall. This is a choice (above), but it is drier than the other VSCO instruments at the same send.
10. **The spiccato lands softly**: its loudest moment is 48 ms after note-on (some takes 90 ms). Against a
    section whose shaped spiccato peaks after 25 ms a fast unison may sound a little late.

Not there at all: sul ponticello, harmonics, con sordino, col legno, trills as such, recorded portamento.
