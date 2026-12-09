# harpsichord

A plucked keyboard from the CC0 VCSL recordings: five octaves, every key its own recorded string and its own
recorded release. The note speaks at once and decays on its own; when the key comes back the damper stops the
string. A second instrument, a Flemish harpsichord with an 8' and a 4', is reached through `params`. Every string
is tuned to A4 = 440, equal temperament, by measurement.

```
python music/instruments/harpsichord/test_harpsichord.py        # 135 rows, exit 0 = pass (about 35 s, 1 process)
python music/instruments/harpsichord/make_audition.py           # audition/harpsichord_v1.wav/_dry.wav/.png/.json
python music/instruments/harpsichord/harpsichord_calibrate.py   # re-measure calibration.json, rebuild the cache (1 min)
python music/instruments/harpsichord/harpsichord_survey.py      # the five VCSL harpsichords -> survey.json
python music/vo.py test harpsichord
```

| id | articulation | keys | polyphony | tail | family |
| --- | --- | --- | --- | --- | --- |
| `harpsichord` | `sustain` | F1-F6 (29-89), 61 keys | 10 | 1.0 s | `keys` |

One articulation. A harpsichord has no other touch: the key is down for `duration`, then the damper falls. A short
note is a short duration (`staccato` is rejected with that message; the performance engine falls back to `sustain`
and shortens the note itself).

## params

Per note in `params`, or once for the whole instrument as options (`create("harpsichord", model="flemish",
register="8+4")`). A combination the recordings do not have is a `PlayabilityError` that names what exists.

| key | values | meaning |
| --- | --- | --- |
| `model` | `"main"` (default), `"flemish"` | which harpsichord |
| `register` | `"8"` (default), `"4"`, `"8+4"` | the stops drawn. `main` has one 8'. `flemish` has `8`, `4` and `8+4` |
| `release` | `True` (default), `False`, or a gain 0..4 | the recorded release sound; `False` leaves it out |
| `detune` | cents, default 0 | fine tuning; a fractional `pitch` does the same |

| model | registers | keys | level at velocity 96 | recorded |
| --- | --- | --- | --- | --- |
| `main` | `8` | F1-F6 (29-89) | -20.0 LUFS on every key | every key (61 strings), 61 releases |
| `flemish` | `8` | F#1-C6 (30-84) | -20.0 LUFS on every key | every whole tone (28 strings), other keys 1 semitone away |
| `flemish` | `4` | F#1-C6, sounds an octave higher | -21.8 LUFS (median), the top seven keys 3..9 dB under it | 26 strings, other keys up to 2 semitones away |
| `flemish` | `8+4` | F#1-C6 | -17.8 LUFS (median): +2.2 dB over the 8' | both choirs; the 4' plucks 6 ms (+-2) after the 8' |

**The pitch always names the key.** Register `4` sounds an octave above the note you write, as when the 4' stop
is drawn on the instrument, so a passage can change registration without being rewritten. (This is the one place
where `pitch` is not the sounding pitch.)

**Registration is the harpsichord's real dynamic.** Drawing the 4' adds 2.2 dB and brilliance; the 4' alone is
1.8 dB softer than the 8', which is the level it was recorded at against its own 8'. For terraced dynamics inside
one piece stay on the `flemish` model: its 8' and 8'+4' are one instrument in one room. `main` is the better
single 8' (see below) and a different instrument in a different room.

## For the lead

* **Seat** (suggestion, not judged by ear): continuo position, front and centre: pan **-0.10**, width **0.5**,
  hall send **-12 dB** (like the piano: close, dry, articulate). As a solo instrument: pan 0, width 0.8, send
  -10 dB. Stem `keys`. Measured with the mixer's own `pan_stereo` at pan -0.3, width 0.6: the level a key keeps
  spreads over 1.0 dB across the 61 keys (3.9 dB before the stereo conditioning below).
* **Visual kind**: **`piano`** is the nearest kind the app has (a keyboard instrument, keys lit by the notes). A
  kind of its own (`harpsichord`: the narrow wing, two manuals) would be a schema change and is yours to decide.
  Family **`keys`**.
* Nothing outside this folder is changed. The shared tables (`dynamic_tables.json`, `perform/instruments.json`,
  `perform/response.json`) are not refreshed. `describe()` carries an extra `params` entry (models, registers and
  their key ranges).
* The cache (`music/.cache/harpsichord/`, 230 files, 389 MB) is built on first use from `calibration.json`; its
  key hashes `harpsichord_cache.py` and `core/resample.py`.

## The choice of instrument

VCSL `Chordophones/Zithers` has five harpsichords. `harpsichord_survey.py` measures every recording (pitch that
really sounds, tuning, level, noise, decay, brightness, stereo image) and writes `survey.json`.

Facts that hold for all five: the file names are **one octave low** (`..._A3` sounds A4 = 440 Hz); all are tuned
to A4 = 439.2..440.2 Hz in equal temperament (no 415, no historical temperament: on the chromatic instrument the
medians of the twelve pitch classes lie within 2.2 cents of each other); one take per key (four stray second
takes in the whole set); every one has release recordings.

| instrument | recordings (notes + releases) | sounds | recorded keys | tuning as recorded: median, range, sd (cents) | level sd / step between neighbours (dB) | brightness step between neighbours (dB) | quietest 100 ms under the loudest (dB) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Unk** (maker unknown) | 61 + 61 | F1-F6 | **every key** | -2.5, -15.9..-1.2, 2.2 | **1.45 / 1.9** | 3.5 | **72** |
| Flemish "Low" = 8' | 28 + 28 | F#1-C6 | whole tones | -1.4, -3.4..+0.8, **0.8** | 1.7 / 2.4 | 4.3 | 50 |
| Flemish "High" = 4' | 26 + 26 | F#2-C7 | whole tones, gaps to 4 | -3.2, -9.4..-1.0, 2.1 | 4.6 / 3.4 | 3.3 | 49 |
| French | 30 + 28 | D1-C6 | whole tones, gaps to 6 | -2.9, -6.6..-0.2, 1.2 | 2.4 / 2.4 | 4.9 | 55 |
| Italian | 32 + 31 | F#1-B5 | 1-2 semitones | -1.5, -4.0..-0.1, 0.9 | 3.2 / 2.9 | 5.6 | 63 (16-bit files) |
| English (Zuckermann kit) | 28 + 28 | A#1-E6 | whole tones | -1.5, -8.6..+8.6, 3.8 | 3.9 / 4.1 | 4.9 | 50 |
| English "Lute" = buff stop | 28 + 26 | A#1-E6 | whole tones, gaps to 4 | +0.7, -10.4..+11.0, 4.6 | 4.7 / 5.2 | 7.4 | 56 |

Registers found: an 8' on all five; a **4'** only on the Flemish (its "High" files: the same keys, named and
sounding an octave higher); a **buff stop** only on the English kit instrument (its "Lute" files decay in
0.9..6 s against 3.6..13 s with half the spectral centroid: leather against the strings, not a nasal lute register); no
coupled registration was recorded anywhere.

**The instrument is "Unk"** (`model = "main"`):
* It is the only one recorded at **every key**: 61 strings for 61 keys, the standard five octaves FF-f''' of a
  late harpsichord. No key is a neighbour's string played faster, and every key has its own release recording.
  The others were recorded every whole tone or wider, so half of their keys are transposed.
* It is the **most even**: level 1.45 dB (sd) from string to string as recorded (the others 1.7..4.7), steps
  between neighbours 1.9 dB (2.4..5.2), brightness steps 3.5 dB (3.3..7.4).
* It is the **cleanest**: the quietest 100 ms inside a file lie 72 dB under the loudest (the others 49..63).
* Its weak point is tuning: 8 of 61 strings were more than 5 cents off (F#1 by -15.9). That is the one fault a
  renderer removes completely.

**The second instrument is the Flemish** (`model = "flemish"`), because it is the only one with a second choir of
strings: without it the harpsichord would have no registration at all. Its 8' is the best-tuned set of the five
(sd 0.8 cents) and nearly as even as the main one (1.7 dB); its 4' is real 4' strings, weak at the very top like
any 4'. Costs: far microphones (more room), whole-tone sampling, room rumble at 35..47 Hz.

**Not built**: the English buff stop. It is a colour worth having, but its recordings are the worst of the set
(level 4.7 dB sd, brightness steps 7.4 dB, tuning to +-11 cents, the pluck up to 48 ms into the file, one of its
two C5 takes 14 dB down and 1.1 s long). It would be a third instrument in a third room for one stop. French
and Italian add no register the main instrument lacks and are sampled more coarsely.

## How it is built

**Tuning** (`harpsichord_calibrate.py`, stages 1 and 3). Each recording's fundamental and inharmonicity come from
a fit of its partial series (f_k = k f0 sqrt(1 + B k^2); B is 7e-6..4e-4, the fundamental of the bass strings up to
20 dB under their strongest partial). The cache re-tunes the string in the same windowed-sinc pass that converts
44.1 to 48 kHz. Then every key is rendered and read with the contract's own measure (`core.analysis.measure_f0`,
0.12..2 s); what is left is baked into the recording (two passes). Keys between two recorded strings (Flemish)
play the nearer string shifted (a tie takes the lower one) and keep their own `fine_cents`. A release recording
takes the tuning of its string.

| | as recorded | as played |
| --- | --- | --- |
| main 8', 61 keys | median -2.5 cents (A4 = 439.4 Hz), -15.9..-1.2, 8 strings outside +-5 | worst **0.29** cents |
| Flemish 8', 55 keys | median -1.4, -3.4..+0.8 | worst 0.22 |
| Flemish 4', 55 keys | median -3.2, -9.4..-1.0, 4 strings outside +-5 | worst 0.21 |

**Level and velocity.** A harpsichord's pluck does not get louder with the finger: the jack lifts the quill past
the string the same way however the key is struck. Here **velocity is a fader, not a finger**: amplitude is
proportional to velocity (`20 log10(v / 96)` dB), so the reference is at velocity 96, halving the velocity is
-6 dB and no velocity is ever softer than the one below. **The colour does not change at all** (third-octave
bands at velocity 20 and 127 differ by 16.06 dB in every band, within 0.00 dB): that is how little the real
instrument changes, rounded down from "barely" to "not". What is lost: a harder touch on a real harpsichord
makes more key noise; that is not modelled. `expr` is a volume curve, nothing more.

Every 8' string is brought to -20 LUFS (momentary max, velocity 96, 2 s) at every key: the string-to-string
unevenness as recorded (6.2 dB between the loudest and the softest string of the main instrument) is the
regulation a harpsichord maker would have voiced away. A 4' keeps the level it was recorded at against its own 8'.
A correction is limited to +-6 dB around its choir's median, so the top seven keys of the 4' (F#5..C6) stay 3.1..9.2 dB
weaker than the rest, as recorded.

**Velocity to loudness** (momentary-max LUFS of one 2 s note, dry, `main` 8'; the same table is in
`audition/harpsichord_v1.json` and `test_results.json`):

| velocity | 1 | 16 | 32 | 48 | 64 | 80 | 96 | 112 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C2 (36) | -59.7 | -35.6 | -29.6 | -26.0 | -23.5 | -21.6 | -20.0 | -18.7 | -17.6 |
| C4 (60) | -59.3 | -35.2 | -29.2 | -25.7 | -23.2 | -21.2 | -19.7 | -18.3 | -17.2 |
| C6 (84) | -59.5 | -35.4 | -29.4 | -25.9 | -23.4 | -21.4 | -19.8 | -18.5 | -17.4 |
| law 20 log10(v/96) | -39.6 | -15.6 | -9.5 | -6.0 | -3.5 | -1.6 | 0 | +1.3 | +2.4 |

All 127 velocities rise (smallest step 0.07 dB, 126 to 127); 30 to 120 is 12.04 dB on every register. The three
rows differ by 0.4 dB because every pluck is varied a little (next but one paragraph).

**Damper and release.** When the key comes back the string decays with a T60 of 0.55 s (F1), 0.60 (F2), 0.50
(F3, F4), 0.43 (F5), 0.34 (F6); the decay rate fades in over 6 ms so neither the level nor its slope jumps. The
times are the decays measured in the main instrument's 61 release recordings (medians per octave 0.52, 0.61, 0.49,
0.52, 0.43, 0.34 s): string, soundboard and room together. On top of it sounds the **recorded release** of that
key: the first 0.35 s (97 % of its energy; it fades from 0.15 s). On the main instrument it has the level it was
recorded at against its note (median: its 20 ms RMS peaks at -45.7 dBFS for a note of -20 LUFS); single keys are
pulled into -6..+2 dB of the median so one clattering key does not stick out. The Flemish releases were recorded
6.8 dB (8') and 10.6 dB (4') louder against their notes and are lowered to the main instrument's balance
(iteration 3). The release's level follows, by half in dB and by 12 dB at most, how far the string had died away:
part of that sound is cloth stopping a moving string, part is wood. In `8+4` one key comes back, so one release
sounds. `release: False` leaves it out; a number scales it.

**Repeated notes.** There is one take per string, so every pluck is varied, deterministically per seed and note:
two allpasses (one placed among the string's own low partials, 0.6..4 x f0, one between 150 Hz and 3 kHz) turn the
phases of the partials, two peaking filters (150 Hz..6 kHz, +-1 dB) move their balance a little, the level moves
by +-0.3 dB. Measured on six plucks each of five keys: the waveform correlation of successive plucks is 0.43 (median),
0.82 at most (a sample fired twice reads 1.000), while the balance of the partials differs by 0.32 dB rms (the
string keeps its voice) and the level stays within 1.4 dB. A key plucked again takes its string over: what is left
of the old note stops in 8 ms. Every note has its own random stream (seed, key, start time), so removing one note
leaves all others bit-identical.

**Stereo.** The recordings are a spaced pair. Single strings sat up to 7 dB to one side with no order from bass
to treble (trend 0.02 dB per octave), and on 20 of the main instrument's 61 strings the two channels were
anti-correlated (down to -0.67): summed to mono those keys lost up to 7.3 dB, and narrowed by a mixer seat up to
4.4 dB, more than their neighbours. Each sustain therefore gets three fixed gains in the cache
(`harpsichord_cache.condition`): both channels to the same energy (the string is centred); the right channel's
polarity inverted where the correlation was negative; the side signal turned down (by 2.7 dB at most) where the
K-weighted correlation was under 0.30. The image keeps the room and the width of the recording.

| main 8', all 61 keys | as recorded | conditioned |
| --- | --- | --- |
| left minus right, per key | -5.5..+7.0 dB | within 1.1 dB |
| mono sum minus stereo | -7.3..-0.6 LU (spread 6.7) | -2.1..-0.6 LU (spread **1.5**) |
| pan -0.3, width 0.6 minus stereo | -4.4..-0.5 LU (spread 3.9) | -1.5..-0.5 LU (spread **1.0**) |

**Headroom.** One note at -20 LUFS peaks around -10 dBFS (-9.0 at velocity 127; the peakiest string of any
register -3.3). Plucks that start on the same sample add: four notes at velocity 100 reach -3.8 dBFS, six at 96
reach -2.1, and from six to eight notes at 96 (depending on the chord) the output limiter starts to work
(look-ahead 4 ms, threshold -1.5 dBFS, 0.2 s recovery; `inst.last_gain_reduction_db`). Measured: 0 dB for single
notes, a 4-note chord at 100 and an arpeggio of 24 held-over notes at 96; 0.7 dB on eight notes at 96, 2.4 dB on
ten; 2.7 dB in the audition's nine-note chords at 92; 3.7 dB on nine notes at velocity 127, 6.1 dB on ten coupled
notes at 127. Rolling a chord helps: ten notes at 92 take 1.6 dB as a block and 0.35 dB rolled at 35 ms a key.

**Cache.** `music/.cache/harpsichord/` holds every recording once: 48 kHz, tuned, conditioned, float32,
memory-mapped (a note reads only what it sounds). A file's name hashes the recording's path and size, its tuning
and gains, and the source of `harpsichord_cache.py` and `core/resample.py`: change the code and every file gets a
new name. Calibration deletes the files nobody refers to any more.

## Key measurements (`test_results.json`: 135 rows, 0 failures)

| | value | limit |
| --- | --- | --- |
| pitch, battery probes | worst 0.29 cents | +-5 |
| pitch at every key: main 8' / Flemish 8' / Flemish 4' (61 / 55 / 55 keys) | 0.29 / 0.22 / 0.20 cents | +-5 |
| short notes (0.25 s), pitch of the partial series: main / Flemish 8' / Flemish 4' | +4.7 / +4.7 / +5.3 cents worst, median +1.0 / +0.6 / +0.4 | 5 / 6 / 6 |
| reference level (velocity 96, 2 s) | -20.15 LUFS battery; -20.0 median of 61 keys | -20 +-2 |
| loudness spread | 0.92 dB battery (every 3rd key); 1.3 dB over all 61 keys | <= 6 |
| dynamic range velocity 30 to 120 | 12.04 dB | >= 10 |
| peak: one note at 127 / nine notes at 127 / true peak | -9.0 / -1.5 dBFS / -1.3 dBTP | -3 / -1 / -0.5 |
| click score at note-offs (battery; every 4th key x four lengths; detached runs) | 0.2; 0.8..1.3; 0.9 dB | < 12 |
| re-swell after the note-off, notes of 0.12..1 s, every 4th key, all registers | 1.3 dB worst (main), 1.0 (4') | < 4 |
| tail | ends on digital silence | < -70 dBFS |
| release sound under the note | 50 ms RMS -53 dBFS median (main), -47 at most | info |
| repeated plucks: correlation median / max, voice, level | 0.43 / 0.82, 0.32 dB, 1.4 dB | < 0.8 / < 0.99, 0.1..2, <= 2.5 |
| determinism; a note keeps its pluck when another is removed | identical samples | |
| 2 minutes of dense two-hand writing (1407 notes) | 2.5 s | < 30 s |

## Iterations

Measured states, oldest first. The audition is `v1`: the versions below were test runs before it.

1. **As recorded** (the cache held the files converted to 48 kHz, nothing else). Main 8': 8 of 61 strings outside
   +-5 cents (worst -15.9); level -24.5..-18.4 LUFS, a spread of 6.2 dB; left minus right -5.5..+7.0 dB; mono sum
   up to 7.3 LU under stereo.
2. **Tuned by the partial fit, levelled.** Pitch as the contract reads it: worst 4.98 cents (the fit follows the
   whole partial series, the contract's reading the fundamental). After baking the remainder in: **0.29**. Level
   at every key -20.0 LUFS, 1.3 dB spread with the pluck variation.
3. **Release.** With 0.9 s of every release recording at its recorded level: a re-swell of 14.2 dB (C4) and 15.9 dB
   (C5) one second after the release (late knocks at -75 dBFS over a string that had gone), 5.9 dB on the lowest 4'
   keys at any length (Flemish releases recorded 7 and 10 dB louder against their notes than the main ones). With
   the first 0.35 s, the level following the string and no choir above the main instrument's balance: **1.3 dB**
   worst over every 4th key, four lengths, four registers. Coupled keys: two releases became one.
4. **Stereo conditioning.** Mono minus stereo over the 61 keys: spread 6.7 -> **1.5** LU. A seat at pan -0.3, width
   0.6: 3.9 -> **1.0** LU.
5. **Pluck variation.** First version (one allpass anywhere between 150 Hz and 3 kHz): successive plucks of some
   keys correlated at 0.98, the phases of their few strong partials were not touched. An allpass among the
   string's own partials: 0.82 at most, 0.43 median. Peaking filters of +-1.5 dB made six plucks of a key range
   over 2.1 dB in level and widened the Flemish 8' to a 2.1 dB spread: back to +-1 dB (1.4 dB, 1.5 dB).
6. **`staccato` removed.** As an articulation (key released after 0.18 s at most) it read +43.6 cents at C#3 and
   -73 cents at the Flemish F#1 in the contract's short window: the release knock has a resonance near 140 Hz
   that out-weighs the weak fundamental of a damped bass string. Without the release it still read up to
   +17.5 cents (A1, fundamental 29 dB down). The partial series of those notes is within +4.7 cents. A
   harpsichord has no staccato touch, so the articulation went and the short-note pitch is tested by its partials.
7. **Rumble.** Flemish recordings: energy below 0.75 f0 up to -5 dB re the note on the top 4' keys, strongest at
   35..47 Hz. A 2nd-order high-pass at min(f0 / 2, 80 Hz) on that model's sustains: -16 -> -18 dB at C5, -10 ->
   -12 at D#5, -9 -> -11 at F#5. The top key (C6, sounding C7) stays at -4 dB: what is left there is the key's
   knock at 146 Hz under a string 10 dB weaker than its neighbours.

## Self-critique

**Nobody has heard this instrument.** Everything above is measurement. What measurement cannot tell me:

* **Whether it sounds like a good harpsichord.** "Unk" won on coverage, evenness and noise. Whether its voicing is
  beautiful, nasal or dull I cannot say; the Flemish may well be the nicer sound.
* **Whether the levelling is musical.** Every 8' string sits at the same momentary loudness. A real instrument has
  a shape across the keyboard; I removed whatever shape was there together with the unevenness.
* **The pluck variation.** Allpasses and +-1 dB filters make repeated notes measurably different. Whether they
  sound like a string plucked twice or like a sample with a phaser on it, only ears can say. The values are the
  piano folder's, reduced.
* **The polarity inversion** on 21 strings changes which partials sum and which cancel between the speakers. The
  mono sum and a narrow seat are measurably more even; the wide stereo image of those keys may sound different
  from what the microphones heard.
* **The release.** Its level is what was recorded for the main instrument, and what I chose for the Flemish
  (lowered by 6.8 and 10.6 dB to pass the re-swell limit). Too loud it clatters, too soft the instrument sounds
  like a sampler: not judged.
* **`8+4`** adds two choirs recorded separately, 6 ms apart. On a real instrument both strings share one bridge
  region and one soundboard and couple; the sum of two recordings does not.

Known weaknesses, measured:

* **A long-held note's release is a new sound.** After 3 s a D5 string is 40 dB down and the key's return then
  reads as a 6.6 dB rise (the contract's limit of 4 dB holds for notes up to about 1 s on every key, and for
  longer ones in the bass and middle). That is what the instrument does; `release: False` removes it.
* **Short notes are sharp by up to 4.7 cents** (median +1.0): a plucked string starts sharp and settles within
  about 0.1 s, and the tuning is set on the settled part. The Flemish 4' reaches +5.3 at one key.
* **Chords plucked on one sample are limited**: from six to eight notes at velocity 96 (up to 0.7 dB), 2.4 dB for
  ten, 6.1 dB for ten coupled notes at 127. A player never lands ten quills on one sample; a rolled chord (35 ms
  a key) of ten notes takes 0.35 dB instead of 1.6.
* **Flemish model**: half its keys are a neighbouring string shifted by a semitone (two on some 4' keys); the top
  of its 4' is weak and knocky (C6: -31.0 LUFS against -21.8); its room is audibly not the main instrument's room,
  I assume, from its release decays (0.9..1.0 s against 0.5 s).
* **No buff or lute stop, no second 8', no 16'.** The recordings of the main instrument have one choir.
* **Sympathetic resonance** of undamped strings and the coupling between notes of a chord are only what each
  single-note recording contains.
* **Bass notes beat** by up to 6 dB inside a second while held (two polarisations of the string, as recorded).
* A note held longer than 14 s ends there (the recording is capped; the level is then below -98 dBFS).

## Files

`instrument.py` (the instrument), `harpsichord_lib.py` (models, inventory, partial fit, calibration loader),
`harpsichord_cache.py` (the disk cache and the stereo conditioning), `harpsichord_dsp.py` (damper, filters,
limiter), `harpsichord_calibrate.py` -> `calibration.json`, `harpsichord_survey.py` -> `survey.json`,
`test_harpsichord.py` -> `test_results.json`, `make_audition.py` -> `audition/harpsichord_v1.png`, `.json`.

Sources: VCSL (Versilian Community Sample Library, CC0 1.0), `Chordophones/Zithers/Harpsichord, Unk` (122 files)
and `Chordophones/Zithers/Harpsichord, Flemish` (108 files). Nothing else: no other samples, impulse responses or
presets. Nothing is imported from another instrument folder; `music/core/` is not changed.
