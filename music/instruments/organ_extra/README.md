# organ_extra: a drawbar organ and a chamber organ

Two instrument ids, family `keys`, `INSTRUMENTS = {"organ_drawbar": ..., "organ_chamber": ...}` in `instrument.py`.

* **`organ_drawbar`**: a tonewheel organ in the manner of a Hammond with its rotary speaker, by our own synthesis
  (no samples): 91 tonewheels on the generator's gear ratios, nine drawbars, foldback, key click, percussion,
  scanner vibrato and chorus, a two-way rotary speaker with slow and fast speeds and the time it takes to change.
* **`organ_chamber`**: a small pipe organ for chamber and early music from the VCSL "Renaissance Organ" recordings
  (CC0): a stopped 8' flute, a 4' flute and the full organ, tuned, calibrated, looped and released by our own code.

The cathedral organ of The Tithe (`music/instruments/organ/`) is untouched; nothing in `music/core/` changed.

```
python music/vo.py test organ_extra                              # 273 checks, both organs, exit 0 = pass (2.5 to 3.5 min)
python music/instruments/organ_extra/test_organ_extra.py organ_drawbar   # one of them (no test_results.json then)
python music/instruments/organ_extra/make_audition.py            # audition/<id>_v1.wav, _dry.wav, .png, .json
python music/instruments/organ_extra/organ_extra_calibrate.py    # rewrites calibration.json (about 1 min)
```

| Id | Articulations | Range (MIDI) | Polyphony | Tail |
| --- | --- | --- | --- | --- |
| `organ_drawbar` | `sustain`, `legato` | 36..96 (C2..C7, the manual's 61 keys) | 10 | 0.4 s |
| `organ_chamber` | `sustain`, `legato` | 36..88 (C2..E6); registration `4` alone: 48..100 | 10 | 1.0 s |

Neither organ has touch. **Velocity x `expr` is level only**, the reference at velocity 96, rising at every step
(tables below). Out-of-range notes, unknown registrations, drawbars or speeds raise `PlayabilityError`.

---

## organ_drawbar

`pitch` is the key (its 8' pitch). A key reaches up to nine tonewheels through the drawbars, so what sounds is a
set of wheels, not the harmonics of the key: the 5 1/3', 2 2/3', 1 3/5' and 1 1/3' are tempered wheels (the 1 3/5'
is 13.7 cents above the pure 5th harmonic), the octaves are locked 2:1. That is the instrument, not an error.

### params (`NoteEvent.params`)

| Key | Values | Effect |
| --- | --- | --- |
| `registration` | `default`, `full`, `jazz`, `gospel`, `flute` | a named setting (table below); a param beside it wins |
| `drawbars` | nine digits 0..8, e.g. `"88 8000 000"` (spaces ignored) or a list | 16', 5 1/3', 8', 4', 2 2/3', 2', 1 3/5', 1 1/3', 1'; one step = 3.00 dB (measured), 0 = off |
| `percussion` | `off` (default), `2nd`, `3rd` | a decaying 4' or 2 2/3' tone. Single-triggered: it strikes when a key goes down while every percussion key is up |
| `perc_decay` | `fast` (default), `slow` | amplitude falls by e in 0.08 s / 0.35 s (-30 dB after 0.28 s / 1.2 s) |
| `perc_volume` | `normal` (default), `soft` | soft is 6 dB under normal; normal also turns the drawbars down 3 dB |
| `vibrato` | `off` (default), `v1` `v2` `v3`, `c1` `c2` `c3` | scanner vibrato (+-8.7 / 16.2 / 24.9 cents at 6.87 Hz, measured) or chorus (vibrato mixed with the straight signal) |
| `click` | 0..1 (default 0.5) | key click: 0 = none, 1 = hard contacts |
| `rotary` | `slow`, `fast`, `stop`, `off`, or `[[seconds after the note's start, speed], ...]` | the speaker is one for the whole instrument: this switches it for everything that sounds from that moment. `off` = no speaker (mono, L = R), only if no note asks for anything else. Aliases: chorale, tremolo, brake |
| `legato` | bool | same as articulation `legato` |

The constructor takes the same keys as defaults for a track: `create("organ_drawbar", rotary="fast", vibrato="c3")`.
The default is registration `default`, no percussion, no vibrato, click 0.5, **rotary `slow`**.

| Registration | Drawbars | With | C4, velocity 96 |
| --- | --- | --- | --- |
| `default` | 88 8000 000 | | **-20.05 LUFS** (the reference) |
| `full` | 88 8888 888 | | -17.89 LUFS (-16.7 / -16.1 / -12.3 min / median / max over the keyboard) |
| `jazz` | 88 8000 000 | percussion 3rd, fast, soft; chorus c3 | -19.24 LUFS |
| `gospel` | 88 8000 008 | chorus c3 | -19.12 LUFS |
| `flute` | 00 8400 000 | | -24.47 LUFS (-27.0 / -24.3 / -23.5) |

`legato` (or `params.legato`) on a note that starts within 40 ms of another note's end: the earlier key stays down
20 ms longer (keys overlap), the percussion does not strike again and the new key's click is a fifth as strong
(CONTRACT section 4: slurred, no re-articulation). For the real thing, a legato line whose every key still clicks,
write `sustain` notes that touch or overlap: the percussion's single trigger follows the keys, not the label.
While percussion is on the 1' drawbar is silent (its contact triggers the percussion), as on the instrument.

### What is modelled, and from what description

No tonewheel organ could be measured: every number comes from the published descriptions of the Hammond B-3/C-3
generator and the Leslie 122-type cabinet (service-manual facts and the accounts that tonewheel emulations are
built on), **written down from memory without network access** (CONTRACT section 1). P = a published figure I am
confident of; E = my estimate of something that is described but for which I have no number. The lead may want to
check the P's against a source and treat the E's as tunable.

| Part | Model | Numbers |
| --- | --- | --- |
| Tonewheels | 91 wheels; twelve gear pairs from a 20 Hz shaft (85:104, 71:82, 67:73, 105:108, 103:100, 84:77, 74:64, 98:80, 96:74, 88:64, 67:46, 108:70 for C..B), 2..128 teeth per octave, the top seven wheels 192 teeth on the gears of F..B | P. Result, measured: wheels 1-84 within 0.71 cents of equal temperament, A = 440.000, octaves exactly 2:1, wheels 85-91 +1.25..+1.98 cents |
| Not perfectly pure | each wheel: sine + 2nd harmonic (-36 dB at wheel 13 falling to -46 at 48, -50 above: the upper wheels sit behind tuned filters) + 3rd (6 dB lower), +-2 dB per wheel; the wheel sharing its compartment (four octaves away, 16:1) leaks in at -42 +-4 dB; levels +-0.4 dB per wheel, 0.2 dB less per wheel above wheel 55 | the structure P, every level E. Fixed for the instrument (not the render seed). Measured as built: wheel 20: 2nd harmonic -39.4 dB, leak of wheel 68 -46.5 dB |
| Foldback | a key's 8' wheel is pitch - 23 (low C = wheel 13); wheels 1-12 are not wired to the manuals, so the 16' of the lowest octave repeats the second; above wheel 91 everything drops an octave, twice if needed | P. The 1' reaches wheel 91 at F#5 and folds from G5 (the 44th key). Measured: low C with the 16' alone has 65 Hz and nothing at 33 Hz (-115 dB); top C with the 1' alone sounds wheel 85 |
| Key click | nine contacts per key that close 0..2.5 ms after the key, each at whatever phase its wheel has; 60 % bounce once (open again after 0.15-0.5 ms for 0.1-0.4 ms). Every edge is a band-limited step. `click` blends these gates with a 4 ms ramp | nine contacts P; timings E. Measured: HF burst above 2.5 kHz re the tone -47.5 / -24.1 / -18.0 dB for click 0 / 0.5 / 1 |
| Key-up | every contact opens within 3 ms through a 1.5 ms raised cosine | deliberately not the instrument: its key-up click is left out, CONTRACT section 5 asks for clean note-offs (measured click score -1.4 dB) |
| Percussion | the 2nd or 3rd harmonic's wheel through a decaying gain shared by all keys; strikes only when all percussion keys were up (recovers with 8 ms time constant); normal lowers the drawbars 3 dB; takes the 1' contact | the logic P; decay 0.08 / 0.35 s, levels (+3 / -3 dB re a drawbar at 8) and the 8 ms E |
| Scanner vibrato | a delay line with nine taps; a scanner turning 6.87 times a second (412 rpm) moves along the taps and back, crossfading from each to the next; chorus adds the straight signal | rate and structure P; total delay 0.35 / 0.65 / 1.0 ms for V1 / V2 / V3 E (they set the depth); chorus gain 0.61 chosen by measurement (below) |
| Rotary speaker | crossover 800 Hz (24 dB/oct); horn: Doppler from a mouth 0.19 m off the axis, level 1 facing .. 0.35 from behind, darker from behind, one cabinet reflection (opposite phase of turn, -10 dB, +2.2 ms), low-pass 7 kHz; drum: +-2.4 dB, effective radius 0.08 m; two microphones 90 degrees apart | speeds P: horn 0.80 / 6.75 Hz, drum 0.67 / 5.70 Hz, crossover 800 Hz. Time constants E: horn 0.45 s up / 0.70 s down, drum 2.0 / 1.6 s. Geometry, directivity and the reflection E |
| Passive mixing | every key down lowers all of them: gain = (keys down)^-0.25 (1.5 dB for two keys, 3 for four, 5 for ten) | the effect is described; the law is E. Off with `create(..., key_compression=False)` |
| Swell pedal | level = (velocity/127 x expr / 0.756)^1.75; below velocity 8 it also fades to nothing | E. The pedal's loudness-compensating tone change is not modelled |

**Not modelled** (an organist would miss them): the amplifier's overdrive (it would be the only waveshaper in the
chain; without it the instrument is alias-free by construction), the pedalboard and its complex-wheel tones, the
second manual and the preset keys, the generator's constant leakage hum, the key-up click, drawbar movement
during a note (write a new note, or two overlapping ones with `click: 0`), the Leslie's cabinet resonances.

### Free of aliasing

Measured as the synth folder measures it (`organ_extra_analysis.partial_floor`: strongest spectral component that
is not an expected partial, Kaiser window beta 20, dB re the strongest partial), with the wheels a key reaches as
the expected partials.

| Stage | Signal | Floor | Limit |
| --- | --- | --- | --- |
| Generator (speaker off, no vibrato) | full drawbars, C2..C7, velocity 96 and 127, click 1 | **-156.4 dB** (float32 rounding) | -80 |
| Scanner v3 / c3 | one wheel at 5925 / 2092 / 262 Hz, beyond 3 kHz of a partial | -109.0 / -95.6 / -141.0 (v3), -117.1 / -103.9 / -146.7 (c3) | -80 |
| Rotary fast | one wheel at 5925 / 2092 / 523 Hz, beyond 60 Hz + 4 % of a partial | -122.1 / -121.0 / -116.2 | -80 |
| Rotary slow | the same | -133.1 / -128.5 / -131.2 | -80 |
| Key click | energy above 16 kHz in the onset, click 1 | -101.8 dB re total | -80 |
| Negative controls | a delay line read with linear interpolation, 5.9 kHz: **-37.9 dB**; a hard-gated sine above 16 kHz: **-32.4 dB** | the measure sees both | |

Why it holds: wheels are sums of three sines below 18 kHz read from 8192-point tables; contact edges come from a
windowed-sinc step (nothing above 15 kHz); the scanner's nine taps are fixed windowed-sinc delays and the scanner
only crossfades; the speaker's delays are read with a 24-tap windowed sinc; nothing shapes the waveform. The
scanner's guard is 3 kHz because its crossfades leave a skirt of side bands (74 dB down 2 kHz from a 5.9 kHz
wheel, gone by 3 kHz): that skirt is the scanner, an alias would land anywhere.

### Measurements

* **Pitch.** Every key, speaker off (spectral): worst 0.71 cents. Under the speaker a spectral peak says nothing
  (its Doppler, +-5 cents at slow and +-40 at fast above 800 Hz, has modulation index 7 at any speed, so the
  carrier nearly vanishes), and YIN cannot follow a 16' + 5 1/3' + 8' registration. Measured instead as the mean
  over whole rotor turns (phase advance of the 8' wheel): worst 1.21 cents (6 keys x 3 seeds x slow/fast); through
  the scanner over 20 turns, 6 modes x 3 keys: 0.58 cents. The battery's pitch rows run with the speaker off.
* **Levels.** Default registration, every key: spread 2.52 dB, median -19.69 LUFS (per-key gains -2.0..+3.5 dB in
  `calibration.json`, a 5-key running mean). Dynamics velocity 30 -> 120: 21.07 dB.
* **Percussion.** Decay 0.080 / 0.350 s (2nd and 3rd, fast / slow); every detached note struck (-32.0 dB, within
  3 dB), slurred notes 30.3 dB quieter than a struck one (no strike); all notes of a chord struck (0.9 dB spread).
* **Scanner.** 6.87 Hz in every mode; +-8.7 / 16.2 / 24.9 cents (model 8.3 / 15.4 / 23.6); chorus c3 swings the
  level of A4 by 13.1 dB (straight and delayed signal cancel in part: deep, see the self-critique).
* **Rotary.** Horn 0.77 / 6.75 Hz, drum 0.67 / 5.69 Hz (measured from the audio); 90 % of the way up in 1.04 s
  (horn) and 4.61 s (drum), down in 1.61 s and 3.68 s; 0.3-0.9 s after the switch the horn is at 5.47 Hz; 9 s after
  `stop` nothing moves (0.4 dB). `off`: L == R. Mono fold-down of a 7-note full chord: 0.82 dB (slow), 0.83 (fast),
  worst octave band 3.25 dB (the horn's band); L/R correlation 0.72.
* **Headroom.** One note at velocity 127: peak -10.2 dBFS. An output leveller (look-ahead 30 ms, recovery 1.5 s,
  threshold -1.5 dBFS, a slow gain that never shapes the waveform) holds the rest: idle for a 4-note default chord
  at 96 and a 6-note one at 110; 2.42 dB for a 5-note full chord at 100; 9.12 dB for ten full notes at 127.
* **Held note** 30 s, speaker off: level within 0.04 dB, no clicks. **Speed**: 120 s of 8-voice full chords with
  chorus and a percussion line in 12.2 s (with twenty other sessions on the machine).
* **The key click is a click**: `core.analysis.find_clicks` reports them (20 listed in the audition's JSON, all at
  note onsets; the test checks that none lies elsewhere and that `click: 0` gives none).

| Velocity (default, C4) | 1 | 16 | 30 | 48 | 64 | 80 | **96** | 112 | 120 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| LUFS (momentary max) | -124.7 | -47.3 | -37.7 | -30.6 | -26.2 | -22.8 | **-20.05** | -17.7 | -16.7 | -15.8 |

Smallest step 0.86 dB, no step down. `expr` 0.2 -> 1 on a held note: 22.1 dB, rising throughout.

---

## organ_chamber

### Source and licence

**Versilian Community Sample Library (VCSL)**, `Aerophones/Edge-blown Aerophones/Renaissance Organ`, **CC0 1.0**
(`core.paths.library("vcsl")`; `calibration.json` stores paths relative to the library root). 81 WAVs, 44.1 kHz
24-bit stereo ("Room"), 5.4-10.2 s each: 27 notes per stop, every second semitone from the keyboard's low C (the
files' "C1" is MIDI 36) to E6, one take per note, held 5-9 s, then the key release.

**The VCSL "Pipe Organ" is not used**: it is the same material as the cathedral organ's. Checked here by md5: all
65 WAVs of VCSL `Pipe Organ` are byte-identical to the 65 of VSCO 2 CE `Keys/Organ` (only the names differ).

| Stop | What the recordings show |
| --- | --- |
| `8` | a stopped flute: fundamental, 3rd harmonic 2..45 dB down, 2nd 35..55 dB down |
| `4` | a flute an octave higher (its fundamental at twice the key's 8' pitch) |
| `full` | 8' + 4' + 2' at similar strength (partials 1x, 2x, 4x), and from E4 up a quint 1 1/3' (6x, 2..12 dB under the strongest) |

Registrations (`params.registration`): **`8`** (default), **`4`**, **`8+4`** (both recordings drawn together),
**`full`**. Aliases: gedackt/flute8, flute4, 84, tutti/plenum. Other params: `legato`, `detune` (cents).

**`pitch` is the sounding pitch of the lowest rank drawn**: the key for `8`, `8+4` and `full`; for `4` alone the
note that sounds (range 48..100; the key an octave lower is pressed for you). `describe()` lists the range of each
registration.

`legato` on a note that starts within 40 ms of another's end: the earlier key stays down 35 ms longer and the new
pipe speaks with its own chiff, as on an organ.

### What our code does to the recordings

1. **Rumble**: zero-phase high-pass at 0.55 x the lowest partial (at least 25 Hz).
2. **The two microphones are brought into phase.** These are near-pure tones recorded with a spaced pair in a
   small room: the phase between the channels is arbitrary from note to note (L/R correlation of the recordings
   -0.86..+1.00, median 0.72). The right channel is flipped where that helps (13 of the 81 files) and shifted by at
   most a quarter period (at most 1.14 ms).
3. **Balance**: the L-R level difference (-13.7..+13.7 dB, standing waves at one microphone) is cut to a quarter,
   at most 1.5 dB.
4. **Tuning** per file from the FFT peak of every rank on the held part (parabolic interpolation). The single
   stops were within 4.7 cents; the Full is tuned to the power-weighted mean of its octave ranks with its 8'
   fundamental kept within 3 cents.
5. **Level**: closed loop through the instrument, one note at velocity 96 on its stop's level (gains -3.4..+15.5 dB:
   the held levels in the files run from -46 to -17 dBFS).
6. **Loop**: 8' and 4' loop 3.5-7.2 s of the held sound with a 0.12 s crossfade (correlation at the seam >= 0.995).
   The Full's ranks drift against each other by fractions of a cent, so their phases never line up twice and the
   mismatch grows with the loop's length: its loop start is searched over the whole held part, the longest loop
   within 0.01 of the best correlation is taken (1.4-4.4 s, median 3.0 s), crossfade 0.6 s.
7. **Release**: at note-off a phase-matched 30 ms crossfade into the file's own key release (the pipe emptying,
   the small room), scaled to the level the pipe has at that moment (a 60 ms note is 4-9 dB quieter than a held
   one), faded out before the file ends and kept falling (the key's return thump, 40-70 dB under the note in
   some files, is turned down).

**Nothing is denoised.** The sound between the harmonics (22..38 dB under the tone) is not hiss: its spectrum is
a row of narrow side bands around each partial (8' C5: -32 dB at +21 Hz, -40 at +38, -43 at -16 Hz), the pipe's
breath. A comb filter was written, measured against this and removed.

Left out, with the measured reason (`use: false` in `calibration.json`); neighbours play those keys:

| Recording | Reason | Played by |
| --- | --- | --- |
| 8' C6, D6, E6 | held level -43..-46 dBFS (the rank's median: -29), 15..21 dB above their noise | the 4' rank an octave lower in key (the same sounding pitch: an organ builder's extension) |
| 4' D7 (sounding) | held level swings by 6.1 dB | C7 +1, +2; E7 -1 |
| Full D2 | ranks 27 cents apart (8' -16.6, 4' -18.7, 2' +8.0) | C2 +1, +2; E2 -1 |
| Full C4 | ranks 17 cents apart (8' +15.9, the others -1.4) | A#3 +1, +2; D4 -1 |
| Full A#5 | its quint is 36 cents from the 8' | G#5 +1..+3 |
| Full C6 | held level swings by 6.5 dB (two pipes beating) | D6 -1, -2 |

76 of 84 zones are used (81 recordings + the three borrowed ones). Everything else is at most one semitone from
its recording; the Full's B5 is three.

### Measurements

| | `8` | `4` | `8+4` | `full` |
| --- | --- | --- | --- | --- |
| Pitch, every key: worst (cents) | 1.03 | 0.92 | 1.04 | 3.41 |
| Level, velocity 96 (median LUFS, momentary max) | **-20.00** | -23.00 | -18.25 | -17.00 |
| Spread over every key (dB) | 0.19 | 0.39 | 0.34 | 0.27 |
| Release: 20 dB down within (s) | 0.08..0.33 | 0.07..0.21 | 0.09..0.31 | 0.07..0.27 |
| Release: 60 dB down within (s) | 0.44..0.81 | 0.38..0.64 | 0.44..0.80 | 0.37..0.64 |
| Release: worst re-swell (dB, limit 4) | 2.90 | 2.56 | 2.82 | 1.86 |
| Mono fold-down, worst single note (dB) | 0.76 | 0.84 | | 1.03 |
| Tone above breath (dB, min / median / max) | 24.3 / 31.0 / 38.5 | 23.9 / 29.9 / 37.9 | | 22.5 / 32.9 / 37.1 |

* **The Full's ranks** after tuning: median 0.9 cents from equal temperament, worst 7.1 (the quint of C5), 6.2
  (the 2' of low C). "Every note within 5 cents" holds for the fundamental the test measures (3.41) and for the
  single stops; in four of the Full's 23 recordings one rank lies 3.7 to 7.1 cents away. That is how the organ
  was tuned on the day.
* **Sustain.** 30 s notes on every stop (nine notes): level within 0.08..0.62 dB, no click at a loop seam, pitch
  drift between the first and the last 5 s at most 0.8 cents (Full G2: +1.1 -> +0.4, its ranks drifting).
* **Dynamics.** Velocity 30 -> 120: 14.88 dB (21 dB from d = 0 to 1, linear in dB). No filter: a pipe sounds the
  same soft or loud; the organ's dynamics are its stops.
* **Headroom.** One note at 127: peak -10.8 dBFS; a 4-part chord on 8+4 at 96 leaves the leveller idle; ten full
  notes at 127: 8.91 dB of levelling, peak -1.5 dBFS.
* **Mono**: a scale over the whole range on 8+4 loses 0.15 dB; L/R correlation 0.94.
* **Speed**: 60 s of four-part writing on 8+4 (eight pipes at a time) in 13.4 s; the time is `core.resample`'s
  (every pipe is resampled by its tuning correction).
* The same samples for every seed: a pipe speaks the same way each time.

| Velocity (D4) | 1 | 16 | 30 | 48 | 64 | 80 | **96** | 112 | 120 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `8`, LUFS (momentary max) | -71.0 | -33.2 | -30.9 | -27.9 | -25.3 | -22.6 | **-20.00** | -17.4 | -16.0 | -14.9 |
| `full` | -68.0 | -30.2 | -27.9 | -24.9 | -22.3 | -19.6 | **-17.00** | -14.4 | -13.0 | -11.9 |

Smallest step 1.16 dB, no step down.

---

## Iterations (before -> after, measured)

**organ_chamber**

1. **The two microphones.** As recorded: a single note loses up to 3.17 dB (`8`), 8.86 dB (`4`, A6) and 6.88 dB
   (`full`, C#6) when folded to mono; a scale on 8+4 loses 1.12 dB (worst octave band 4.12 dB, L/R correlation
   0.61); the 8' notes sit -9.3..+6.9 dB left or right. After phase and balance: 0.76 / 0.84 / 1.03 dB; the scale
   0.15 dB (band 2.01 dB, correlation 0.94); -1.5..+1.1 dB.
2. **Release.** First version: the release as recorded: re-swells of 24.1 dB (`8`) and 19.1 dB (`4`) by the
   contract's measure (the key's return thump and room noise, 40-70 dB under the note, far below the note's own
   decay). A limiter that spread each cut over the neighbouring windows made new dips before the thumps: 19.2 /
   14.6 dB. Rewritten to follow a target (running minimum + 1.5 dB) and repeated until under 0.5 dB remains:
   2.90 / 2.56 dB.
3. **The Full's ranks.** Measuring only the octave ranks (1x, 2x, 4x) passed A#5 as 6 cents wide; a check of how
   much sound lay between the harmonics then gave 5.3 dB for that file (everything else: above 22): a quint rank
   at 6x, 36 cents off. All partials 1, 2, 3, 4, 6, 8 are now measured; three recordings are left out for their
   tuning, and worst pitch of the Full over every key is 3.41 cents.
4. **The Full's loop.** A long loop (rho as low as 0.71) with a 0.12 s crossfade left one rank up to 10.45 dB
   down for the length of the crossfade at every pass of the seam (F#3, the 4' rank, out of phase there). A
   0.6 s crossfade: 7.12 dB. Searching the loop start over the whole held part and taking the longest loop within
   0.01 of the best correlation (loops 1.4-4.4 s): **1.89 dB**; what the ranks do on their own in the recordings
   (beating) is 0.50 dB at the median, 4.54 at worst.
5. **Unsteady recordings.** The before/after measurements of (4) showed two files whose held level itself swings
   by 6.1 and 6.5 dB: left out (rule: more than 4 dB in 100 ms windows); the rest swing by at most 2.55 dB.
6. **Denoising, rejected.** Planned for files 22-25 dB above their noise; the spectrum showed the pipe's breath
   (narrow bands at the partials), which a comb would have removed. Not done; the three weakest 8' notes are
   played by the 4' rank instead (15-21 dB -> 27-30 dB above their noise).

**organ_drawbar**

1. **Pitch under the speaker.** First render: C7 read -4.94 cents (slow) and +16.10 (fast) with the spectral
   method, C2 +35 and NaN with YIN. The instrument was in tune (0.58 cents flat, the C gear); the measures were
   wrong for it (above). Mean pitch over whole turns: 1.21 cents worst.
2. **Chorus level.** Straight + vibrato divided by sqrt 2 made low notes 2.93 dB louder with chorus (C2) and high
   ones 0.57 dB quieter (C7); divided by 2: -0.08 dB at C2 but -3.58 at C7. Gain 0.61: within +-1.8 dB.
3. **Big chords.** Ten full notes at 127 needed 14.12 dB of levelling, five at 100 5.92 dB, six default notes at
   110 1.62 dB. With the mixing network's key compression: 9.12 / 2.42 / 0 dB.
4. **Microphones 110 -> 90 degrees apart.** Mono fold-down of a 7-note full chord 0.94 -> 0.82 dB, worst octave
   band 3.58 -> 3.25 dB, L/R correlation 0.68 -> 0.72. A small gain; the horn's band stays wide.
5. **The scanner's alias limit.** With a 2 kHz guard a 5.9 kHz wheel showed -74.2 dB at 3.9 kHz. Not an alias: the
   skirt of the tap crossfades' side bands (it follows the partial; -109 dB beyond 3 kHz). The guard is 3 kHz.
6. **A wrong test of mine**: I expected the 1' to fold back from G#5; the wiring gives G5 (the 44th key). The
   code was right, the test was corrected.

## Self-critique

Nobody has heard either organ. What the measurements cannot tell:

* **organ_drawbar is a model built from descriptions, never set beside a recording of the instrument.** Its
  structure is the instrument's; its estimates (the table's E's) decide whether it sounds like one: how loud
  the click is against the tone (-24 dB at the default), how long the percussion rings, how deep the vibrato is,
  how the speaker's level and Doppler combine. Each is one constant and each could be off by a factor of two.
* The chorus c3 swings A4 by 13 dB. With a 1 ms line the straight and the delayed signal are in opposite phase at
  500 Hz; if the real line is shorter the chorus is gentler than ours. Not verified.
* The speaker is geometry: a point source on a circle, one reflection, two microphones. A real cabinet smears
  this with its louvres and walls. Ours may sound more like a clean vibrato plus tremolo than like a Leslie,
  above all at `fast`, where the horn's Doppler is +-40 cents. Without the amplifier's overdrive the organ is
  cleaner than the instrument people know from rock and gospel records.
* An organist would miss: the pedals, a second manual, pulling drawbars during a note, the key-up click, the
  half-pressed key (contacts closing one by one under the finger), the swell pedal's change of tone.
* **organ_chamber is one take per note of a small organ in a small, fairly dry room**, played two keys at a
  time at most by our interpolation (every second semitone was recorded). Its chiff and breath are the
  recordings'; they repeat exactly, every time (no round robin exists). Fast repeated notes are identical.
* The Full is three or four ranks that were not perfectly in tune that day. We left out the worst four
  recordings; some keys of the Full therefore sound up to three semitones away from their pipes, and the
  tuning between its ranks still varies from key to key (up to 7 cents). An organist would call that a
  positive organ in need of a tuner; whether it reads as alive or as sour cannot be judged by measurement.
* The top three 8' keys borrow the 4' rank: an extension, as small organs have, but not this organ's own pipes.
* A velocity or `expr` change is a volume knob (no swell box, no doors). Soft and loud on this organ are
  registrations. A real continuo player would also want a 2' alone and a regal; the recordings have neither.
* The loop of a held note is 3.5-7 s (single stops), 1.4-4.4 s (Full): the breath's pattern repeats at that period.
  No click, no level step, but a listener holding one note for 30 s might hear the cycle.
* `vo test organ_extra` took 152 s and 200 s in two runs on the shared machine: at the contract's 3 minutes, not
  under them. The chamber organ's every-key loops (about 370 renders) are most of it.

## Note for the lead

* **Seats** (suggested; `music/mix/stream_config.json` has none for these names; the stem glob `organ*` already
  sends both to `keys`):
  * `organ_chamber`: pan -0.20 (left of centre, beside the continuo), width 0.5 (two microphones, in phase:
    mono-safe), send -9 dB (a small instrument that should sit IN the hall, unlike the cathedral organ at -5 which
    is the room), `hpf` [50, 2]. For the `4` alone the high-pass may go to 100 Hz.
  * `organ_drawbar`: pan +0.30, width 0.7 (the speaker's two microphones; mono fold-down costs 0.8 dB, 3.3 dB in
    the horn's octave band), send -14 dB (a combo instrument: dry, the speaker is its room), `hpf` [40, 2].
    With `rotary: "off"` it is mono: width is then irrelevant.
* **Visual kind**: `organ_chamber` -> `organ` (a pipe façade; a small one would be right). `organ_drawbar` ->
  `piano` for now (a keyboard on the floor): it has no pipes, and a console with a turning speaker would be a new
  kind. Family `keys` for both.
* **Not done, as the brief says**: the shared tables (`music/tools/dynamic_tables.json`,
  `music/perform/instruments.json`, `music/perform/response.json`) and `CREDITS.md` are untouched. For CREDITS:
  the chamber organ adds "Renaissance Organ" to the VCSL row; the drawbar organ is procedural (our own code).
  `describe()` of both adds a `registrations` key (and `drawbars` for the drawbar organ) to the standard fields.
* **For the performance engine and composers**: `organ_drawbar`'s speaker and percussion are shared by the
  whole track: a `rotary` param on any note switches the speaker for everything from that moment; two parts that
  need different speakers are two tracks. Velocity is level on both organs: an imported score's dynamics should
  rather choose registrations (chamber: 8 -> 8+4 -> full; drawbar: flute -> default -> full).
* **Golden**: `python music/vo.py golden` reports 97/97 identical after a from-scratch `vo build the-tithe --app`
  in this worktree with this folder present.

## Files

| File | |
| --- | --- |
| `instrument.py` | `INSTRUMENTS` (lazy imports) |
| `organ_extra_drawbar.py` | the drawbar organ: settings, percussion plan, voices, levels |
| `organ_extra_tonewheel.py` | generator, wiring, contacts, voice kernel, scanner, rotary speaker |
| `organ_extra_chamber.py` | the chamber organ: zones, loop, release, registrations |
| `organ_extra_prep.py` | what is done to each recording before it is played (`PREP_VERSION` is recorded in `calibration.json`; a mismatch raises) |
| `organ_extra_calibrate.py` | measures the recordings and the drawbar organ's key levels, writes `calibration.json` |
| `organ_extra_common.py` | crossfades, template matching, the release limiter, the output leveller, legato links |
| `organ_extra_analysis.py` | the measurements (alias floor for a list of partials, mean pitch, rates, mono) |
| `organ_extra_audition.py`, `make_audition.py` | audition content and renderer |
| `test_organ_extra.py`, `test_results.json` | 273 checks |
| `calibration.json` | 84 zones of the chamber organ (every measurement, reasons for the eight left out) and the drawbar organ's 61 key gains |
| `audition/*.png`, `*.json` | spectrograms and measurements of the auditions (the WAVs and PNGs are git-ignored) |

No disk cache of its own: the chamber organ prepares a recording in memory in about 60 ms; only
`core.samples`' 48 kHz conversion is cached (keyed by the file).
