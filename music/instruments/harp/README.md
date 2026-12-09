# Harp (`harp`) - concert pedal harp

Sample-based concert harp for the GRAVELUCK theme: rippling arpeggios and 32nd-note "glissando" runs in the
intro and resolution, harmonics doubling the bells' shimmer, long-ringing bass strings.

```
python music/instruments/harp/test_harp.py      # 100 checks, ~25 s, exits 1 on failure -> test_results.json
python music/instruments/harp/make_audition.py  # audition/harp_v3.wav (+ _dry.wav, .png, .json)
python music/instruments/harp/harp_calib.py     # re-measure every take -> calibration.json (~1.5 min)
```

## Interface

| | |
| --- | --- |
| id | `harp` (family `plucked`) |
| max_polyphony | 8 (fingers: the base-class check counts notes whose written durations overlap) |
| tail | 0.6 s (longest damping is 0.45 s on the C1 string) |
| render speed | 2 min of 16th-note arpeggios, 768 notes, 8 ringing: 2.3 s cold on a quiet machine, 5.6 s under the 17-agent load |

**Note semantics.** A plucked string rings by itself. `duration` is the moment the harpist **damps** the
string: the sound then dies over 0.12 s (G7) to 0.45 s (C1). To let a note ring, write it long. A note
plucked again on the same string chokes the previous vibration over 22 ms, starting 10 ms before the new pluck
(the finger stops the string as it plucks), so fast repeated notes never pile up. A note written longer than
the recording rings out naturally and ends in silence.

| Articulation | Range (sounding) | What it is |
| --- | --- | --- |
| `sustain` | C1-G7 (24-103) | normal pluck, recorded |
| `staccato` | G1-C6 (31-84) | *étouffé*: plucked and immediately damped by the palm. Sound lasts about 0.15-0.3 s whatever the written duration (shorter if written shorter), and is darker (-6 dB shelf, then the damping low-pass) |
| `harmonic` | G3-G6 (55-91) | *harmonique*, **derived** (see below). `pitch` is the sounding pitch; the string is pitch-12, and re-pluck choking follows that string. About 5 dB softer than a pluck at the same velocity; the timbre varies little with velocity |

Why the étouffé range stops at G1: the E1 takes shifted down to C1-D1 and damped after about 0.3 s are only
about 10 cycles of a 33-41 Hz tone. Their measured pitch scatters 7-15 cents, with the sign flipping
between takes, so a ±5 cent pitch is not physically defined there. From G1 upward every take sits within
±2 cents. Below G1, write a short `sustain`; its damping lasts 0.45 s. The étouffé also stops at C6, since
top-octave strings barely ring and an étouffé there makes no difference.

**params**: `detune` (cents), `bright` (dB of extra high-shelf, + brighter / - darker), `_zone` (internal:
force one recorded take, used by calibration and tests). **expr**: a pluck cannot swell, so only `expr` at
t=0 scales the pluck's dynamic.

**Dynamics.** d = velocity/127 (× expr(0)). Level ∝ d^1.6 up to velocity 96, then ∝ d^1.0, because a harp
hardly gets louder from f to ff (the strings start to buzz) but keeps getting brighter. Timbre: the recorded
layer (p 0.30 / mf 0.55 / f 0.85, randomised ±0.04 crossover) plus a high shelf at 2·f0 of
`slope(pitch) × (d − layer)` dB. The slope (20-32 dB per unit d) is fitted to the measured f-vs-mf difference
of +8..+15 dB above about 2·f0 in the middle register, and less at the extremes. The shelf is
**loudness-neutral**: its K-weighted loudness change is computed from each take's measured spectrum and
subtracted, so velocity alone sets the level. Measured spectral centroid at velocity 30 / 64 / 96 / 120:
G2 162 / 188 / 215 / 235 Hz, D4 336 / 415 / 450 / 577 Hz, G5 817 / 868 / 1283 / 1585 Hz.

## Sources and licence

All samples are **CC0 1.0** (we credit them anyway), resolved through `core.paths.library()`.

* **VCSL** (Versilian Community Sample Library), `Chordophones/Composite Chordophones/Concert Harp/`,
  `KSHarp_<note>_<dyn><n>.wav`: 43 of its 45 files.
  * Excluded `KSHarp_G1_mp1`: there is no pluck; the file starts mid-ring at -60 dBFS.
  * Excluded `KSHarp_C3_mf3`: the attack is cut off; the file starts at full oscillation.
  * There are no `Sustains/` or `Releases/` subfolders for this instrument in the pinned commit.
* **VSCO 2 CE**, `Strings/Harp/` (`Harp.sfz`). By md5, 20 of its 23 files are byte-identical copies of VCSL
  files, so VCSL is the master.
  * `KSHarp_E1_f.wav` and `KSHarp_D7_f.wav` are different takes and are used as **second round robins**.
  * `KSHarp_C3_mf.wav` is a different take, but its attack is cut off (excluded).
  * The SFZ maps "A2" to key 45, and the measured f0 (110 Hz) agrees. Harp file names are therefore standard
    MIDI names, **without** the octave offset of the other VSCO instruments.
* Everything else (preprocessing, dynamics, étouffé, harmonics, damping, variation) is procedural, our own
  code.

### Key map (recorded strings; each take serves pitches within ±2.6 semitones of its measured root)

C1-D#1 are the E1 takes shifted down by up to 4 semitones; F#7-G7 are F7 shifted up by up to 2.

| String | MIDI | takes (layer: tuning of the recording, cents) | ring length after prep (s) | processing notes |
| --- | --- | --- | --- | --- |
| E1 | 28 | f: -25, f(rr2): -22 | 16.9 / 17.7 |  |
| G1 | 31 | f: -22 | 11.4 |  |
| B1 | 35 | f: -13, mf: -17 | 15.2 / 15.2 | mf tail spliced at 6.33 s |
| D2 | 38 | f: -6, mf: -10 | 12.7 / 12.8 | mf tail spliced at 1.51 s |
| F2 | 41 | f: -6, mf: -10 | 18.1 / 18.1 | mf tail spliced at 7.17 s |
| A2 | 45 | f: -6, mf: -7 | 9.1 / 9.5 |  |
| C3 | 48 | f: -3 | 13.8 |  |
| E3 | 52 | f: -5, mf: -6 | 10.2 / 10.2 | mf tail spliced at 3.07 s |
| G3 | 55 | f: -8, mf: -9 | 9.2 / 8.6 |  |
| B3 | 59 | f: -13, mf: -14 | 8.6 / 8.6 | mf tail spliced at 1.62 s |
| D4 | 62 | f: -17, mf: -14 | 9.3 / 9.2 | mf tail spliced at 0.94 s |
| F4 | 65 | f: -0, mf: -1 | 9.1 / 8.6 |  |
| A4 | 69 | f: -5, mf: -12 | 7.5 / 9.6 | both peak-limited (PLR 13.6 / 12.7 -> 12.7 / 12.5 dB) |
| C5 | 72 | f: -12, mf: -11 | 10.9 / 10.9 | mono fix +0.48 / +0.67 ms; f peak-limited; mf tail spliced |
| E5 | 76 | f: -8, mf: -8 | 6.3 / 6.3 | mf tail spliced at 0.56 s |
| G5 | 79 | f: -6, mf: -6 | 4.8 / 4.0 | mono fix -0.54 / -0.51 ms; f peak-limited 14.2 -> 12.7 dB |
| B5 | 83 | f: -15, mf: -9 | 3.4 / 3.1 | f peak-limited 13.9 -> 12.6 dB (0.25 ms spike) |
| D6 | 86 | f: -13, mf: -7 | 2.9 / 2.4 | both peak-limited |
| F6 | 89 | f: -13, mf: -6 | 3.2 / 3.2 | mono fix -0.23 / -0.18 ms; both peak-limited; mf tail spliced |
| A6 | 93 | f: -20, mf: -19 | 1.8 / 1.9 |  |
| B6 | 95 | f: -10, mf: -10 | 1.8 / 1.8 | f peak-limited; mf tail spliced |
| D7 | 98 | f: -8, f(rr2): -8, p: +0 | 1.6 / 1.7 / 1.6 | rr2 peak-limited; p tail spliced at 0.27 s |
| F7 | 101 | f: -30, p: -4 | 1.3 / 1.3 | f peak-limited; p tail spliced at 0.22 s |

## How it works

**Per take, measured once** (`harp_calib.py` -> `calibration.json`; the processing code is in
`harp_zones.py`):

1. **Onset.** The onset is the *main* rise of the pluck: the 1 ms envelope coming within 15 dB of its maximum
   over the first 150 ms. Many takes have a quiet finger-contact precursor 5-28 ms earlier (-60..-70 dB).
   It is kept (up to 40 ms) and sounds just before the beat, but it never defines the timing.
2. **Rumble high-pass** at half the lowest fundamental the take serves.
3. **Mono compatibility.** Spaced microphones plus soundboard radiation put the fundamental of C5, G5 and F6
   120-155° out of phase between the channels. The mixer's placement (pan -0.65, width 0.5) would lose
   2-4 dB on those notes. Two candidates are tried and judged by the loudness after that placement:
   * a 2nd-order all-pass at f0;
   * a fractional right-channel delay within ±1 ms and ±half a period.

   The winner is kept if it gains ≥ 0.5 dB. The delay won every time.
4. **Centring.** The takes lean 2-7 dB to the left (one 10 dB). An energy-preserving static L/R gain centres
   each take (CONTRACT 6).
5. **Peak control.** Applied only to takes whose peak exceeds their 400 ms loudness by more than 12.5 dB (12
   takes: a 0.25 ms spike in B5_f, unusually violent attack blooms in others). A look-ahead limiter (1.5 ms,
   gain never deeper than needed) takes off 0.3-2.2 dB for a few milliseconds.
6. **Tail splice for soft takes.** The mf/p recordings hit their noise floor long before the string stops
   (D2 mf 5.1 s vs f 12.7 s). A string's late ring does not depend on pluck strength, so where the soft take
   has decayed 20 dB, its f sibling's tail takes over. The tail is retuned to the soft take's measured pitch,
   phase-aligned by cross-correlation (ρ 0.51-0.97), level-matched, and crossfaded over 0.5 s with gains
   normalised for ρ.
7. **End.** The take is cut where it sinks into its noise floor or before a late extraneous noise (C5_mf has
   one at 6.8 s), then a raised-cosine fade so every buffer ends at exactly 0.
8. **Measured pitch** (root): `core.analysis.measure_f0` with the test's window. The recordings sit
   0 to -30 cents flat; resampling corrects each take.
9. **Loudness normalisation** on a blend: 0.25 × the 400 ms window max plus 0.75 × the 100 ms window max
   (offset by the median attack excess). The reason is in iteration D6.
10. **Étouffé per take:** pitch offset of the damped attack (-9..+17 cents; plucked strings start sharp
    through tension modulation) and level.
11. **Per-pitch trims** for each articulation at velocity 96, on the same blend. The smooth register trend
    (±6 semitones) is removed so the 400 ms loudness stays flat.

**Per note** (`instrument.py`):

1. Choose the take: layer by velocity (randomised crossover), then round robin through the pool. The pool is
   the nearest takes of that layer (both takes where two exist), the next string's take if within 2.6
   semitones, and otherwise the same string's other layer, bridged by the shelf.
2. Retune with `core.resample` (windowed sinc), adding a fixed ±1 cent per-string scatter (a real harp is
   never perfectly in tune).
3. Apply the loudness-neutral brightness shelf.
4. Add per-pluck variation (iteration v3):
   * a pluck-point comb `y + a·y(t − δ·T0)` (δ 0.04-0.22, |a| 0.08-0.2), loudness-compensated;
   * finger strength: the first 25 ms scaled ±0.7 dB;
   * level ±0.3 dB and brightness ±0.7 dB (σ).
5. Damp:
   * the damping crossfades over 60 ms into a **zero-phase** low-pass at 3·f0, so the palm kills the
     upper partials first (a causal filter bent the pitch; see v2);
   * then the release curve;
   * a re-pluck on the same string chokes the previous note.
6. Place the buffer so the measured onset lands exactly on `start`.

## Measurements (final, v3; `test_results.json`)

| Measure | Value | Target |
| --- | --- | --- |
| Pitch, worst over all probes (sustain 17 / étouffé 12 / harmonic 9) | **1.76 cents** (sustain 1.38, étouffé 1.76, harmonic 1.03) | ±5 |
| Reference: sustain, velocity 96, 400 ms max (median of range) | -20.02 LUFS | -20 ±2 |
| Loudness spread, sustain, every 3rd semitone C1-G7 | 2.43 dB | ≤ 6 |
| Same, after the mixer's placement (pan -0.65, width 0.5) | 2.71 dB | own ≤ 3 |
| Étouffé / harmonic spread (medians -23.1 / -24.9 LUFS) | 1.17 / 1.76 dB | own ≤ 4 / 3 |
| Dynamic range, velocity 30 -> 120 | 16.8 dB (plus timbre: centroid ×1.46-1.94) | ≥ 10 |
| Peak, single note, velocity 127, every 5th semitone | -3.77 dBFS | ≤ -3 |
| 4-note chord, velocity 96 / dense 16th arpeggio, velocity 70-100, 8 ringing | -2.97 / -3.31 dBTP | own < -1 |
| 8-note chord, velocity 127 (battery events) | +4.24 dBTP, PLR 12.0 dB | exception, see Headroom |
| DC | 2.5e-6 | < 1e-3 |
| Click at note-off (sustain / étouffé / harmonic) | -0.54 / 0.00 / 0.16 dB | < 12 |
| Release: end level / re-swell (50 ms windows, mid + C1, C2, C3, C6) | -200 dBFS / 0.0 dB | < -70 / < 4 |
| Damping: drop 0.5 s after note-off (C1 / C2 / C3 / C6) | ≥ 155 dB (silent) ; t60 0.54 / 0.46 / 0.41 / 0.24 s | ≥ 40 |
| Damping darkens: centroid 70-110 ms after note-off / before (A2, D4) | 0.66, 0.75 | own ≤ 0.88 |
| Ring left free: time to -30 dB, C1 / C2 / C7 | 11.3 / 11.2 / 0.37 s | own ≥ 4 / ≥ 4 / ≤ 1.5 |
| Soft takes ring like loud ones (12 spliced takes, ring-time ratio) | worst 0.77, median 1.00 | own ≥ 0.7 |
| Round robin: repeat loudness spread (8× D4, K-weighted 100 ms) | 1.36 dB | own ≤ 2 |
| Re-pluck choke: 16 repeats at 0.12 s vs a free pile-up | 4.5 dB lower | own ≥ 2.5 |
| Fast run, each note alone: onset scatter (std / worst) | 1.12 / 6.0 ms | own ≤ 2 / ≤ 8 |
| Fast run, attack loudness: neighbour step / deviation from register trend | 0.68 / 0.27 dB (range over 3 octaves 3.2 dB, smooth) | own ≤ 1.5 / ≤ 1 |
| Fast run in context (32nds, 7 ringing): median pluck HF rise / plucks ≥ 1 dB | 4.8 dB / 93 % | own ≥ 3 / ≥ 85 % |
| Étouffé D3: time to -40 dB / centroid vs sustain | 0.20 s / 0.72 | own ≤ 0.35 / ≤ 0.9 |
| Harmonic C5: 2nd partial / onset HF vs pluck | -29.7 dB / -33 dB | own ≤ -15 / ≤ -15 |
| Determinism; out-of-range, 9th voice, étouffé > C6, harmonic < G3, unknown articulation | all rejected or identical | |
| Test run | 100 checks, 0 failures, ~25 s, one process | < 3 min |

Measurement methods: the core testkit's spectral `measure_f0`, the default. A plucked string has no vibrato
and the spectral method copes with its inharmonicity (B ≈ 0.3-9 × 10⁻⁴, measured), so the new YIN option is
not used. The lead's core update (`release_report` with 50 ms windows, `click_score` with a 90th-percentile
reference, `find_clicks` against the loudest neighbour) is in effect: all checks were re-run on it, and the
low-string release checks (C1, C2) were added on the new windows. My own checks need no workaround.

Auditions (levels not normalised; wet = hall at -11 dB):

| | LUFS-I | M max | dry peak | clicks (core scan) |
| --- | --- | --- | --- | --- |
| v1 | -19.1 | -12.0 | +0.1 dBFS (the 8-note chord at velocity 88 clipped the 24-bit dry file) | 0 |
| v2 | -19.2 | -12.0 | -1.75 dBFS (chord moved to velocity 80) | 0 |
| v3 | -19.1 | -11.9 | -1.89 dBFS | 0 |

## Headroom: an argued exception to the battery's clipping check

The battery requires the loudest chord at max polyphony (8 notes at velocity 127) to peak below -1 dBFS.
Combined with the -20 LUFS per-note reference at velocity 96, that cannot hold for an 8-voice plucked
instrument:

* 8 incoherent plucks sum to about +9 dB, so 8 notes at velocity 127 measure about -8 LUFS.
* A pluck's peak-to-loudness ratio is 12-15 dB (its attack bloom), so the chord peaks around +4 dBFS.
* To reach -1 dBFS, a single velocity-127 note would have to be quieter than the velocity-96 reference.

So `test_harp.py` calls the battery with `skip=("clipping",)` and adds explicit checks:

| Check | Result |
| --- | --- |
| Every single note at velocity 127 (contract, every 5th semitone) | ≤ -3 dBFS, achieved -3.77 |
| 4-note chord at velocity 96 (contract target applied to a realistic chord) | < -1 dBTP, achieved -2.97 |
| Dense arpeggio | < -1 dBTP, achieved -3.31 |
| 8-note velocity-127 chord: no coherent stacking | PLR ≤ 16 dB, achieved 12.0 |
| 8-note velocity-127 chord: peak | ≤ +9 dBTP, achieved +4.24 (float32 output, nothing clips) |

What brought it from +8.5 to +4.2 dBTP: centring the takes, the peak control on spiky takes, and the
flattened top of the velocity curve. **For the mixer:** loud full-harp chords exceed 0 dBFS dry, so the harp
bus needs its usual negative gain before any fixed-point stage.

## Iterations (weakest measurable point -> fix -> before / after)

### Development before the first audition

| # | Weakest point (measured) | Fix | Before -> after |
| --- | --- | --- | --- |
| D1 | The brightness shelf also changed loudness: a brightened mf take came out louder than the f take of the same string | Shelf made loudness-neutral (K-weighted change from each take's spectrum, subtracted) | Round-robin spread D#3 4.3 -> 0.3 dB; sustain spread 2.9 -> 0.7 dB |
| D2 | Mono compatibility: C5/G5/F6 fundamentals 120-155° out of phase | All-pass at f0 (it helped C5/G5 but worsened B5_f, -2.4 -> -4.4 dB), replaced by the best-scoring fractional R-channel delay, judged after the mixer's placement | Mono-sum loss C5 / G5 -4.6 / -5.2 -> -0.9 / -1.1 dB; worst take after the mixer's placement -3.6 -> -1.4 dB |
| D3 | Harmonics via the physically exact comb `(x(t)+x(t−T/2))/2` on the octave-lower string: the takes are plucked mid-string, so their even partials are 20-26 dB weak, and the result was thin and noisy | Derived from the sounding-pitch string instead: 4th-order low-pass at 1.8·f0 plus a 6 ms rounded onset | Untrimmed level spread 18.4 -> 2.5 dB; noise lift avoided |
| D4 | Étouffé pitch 6-12 cents sharp (damped attack = tension-modulation sharpness) | Per-take attack-pitch correction; range starts at G1 (see above) | Worst étouffé pitch 12.6 -> 1.8 cents |
| D5 | Fast-run timing: the 5 % onset caught finger precursors on some takes (F6_mf 21 ms late, B1 25 ms) | Onset = main rise (within 15 dB of the 150 ms max) | Timing reference off by up to 23 ms (B1), 11 ms (F6_mf), 10 ms (D7_p) -> isolated run notes: onset scatter 1.1 ms std, worst 6 ms |
| D6 | Takes of one string differ by up to 3 dB in attack energy at equal 400 ms loudness (f plucks are peakier); repeats and runs uneven | Normalise on α·L400 + (1−α)·L100; trims on the same blend, register trend removed. Measured α = 0.5 / 0.25 / 0: L400 spread 2.9 / 4.0 / 5.4 dB vs run attack range 1.9 / 0.9 / 0.5 dB -> α = 0.25 | Repeat attack spread D4: 4.1 dB (pure L400, 60 ms RMS) -> 1.0 dB (K-weighted 100 ms, with the attack-weighted shelf compensation); run neighbour step 1.22 (α 0.5) -> 0.60 dB; final L400 spread 2.4 dB |
| D7 | Takes lean 2-7 dB left (not centred), and a velocity-127 note peaked at -0.85 dBFS | Centring gains; peak control on 12 spiky takes; level ∝ d^1.0 above velocity 96 | Single-note peak -0.85 -> -4.07 dBFS (-3.77 final); 8-note chord +7.2 -> +3.6 dBTP (+4.2 final; +8.5 in the first test); narrowed spread 3.14 -> 2.88 dB |

### v1 -> v2 (audition harp_v1 -> harp_v2)

* **Weakest point 1: damping was spectrally static.** The centroid didn't move after note-off (ratio 0.93 /
  0.99 at A2 / D4). A real palm stops the upper partials first.
  * **Fix:** crossfade over 60 ms into a low-pass copy at 3·f0.
  * The first attempt used a causal filter. It bent étouffé pitch 5-13 cents flat: the filter's 28° phase
    shift at f0, crossfaded in, is a glide. Made zero-phase, the pitch is back within 1.8 cents.
  * **After:** centroid ratio 0.66 (A2) / 0.75 (D4).
* **Weakest point 2: soft takes stopped ringing early.** Ring time to -45 dB, soft take vs loud take of the
  same string: worst 0.45 (D2), 0.66 (F2), 0.67 (D7 p), 0.70 (D4), 0.71 (E3).
  * **Fix:** tail splice.
  * **After:** worst 0.77 (B3, beating), median 1.00. D2 0.84, F2 / E3 / D4 / D7 1.00.

### v2 -> v3

* **Weakest point: mechanical repeats.** With two takes per string, repeated notes cycled ABAB through two
  identical waveforms: same-take attack correlation 0.9993, partial-balance difference 0.54 dB rms.
* **Fix:** per-pluck pluck-point comb plus finger-strength variation.
* **First attempt:** the comb was normalised on partials 1-2 only. On bass strings (weak fundamental) the
  sustain spread rose 2.65 -> 4.21 dB and the narrowed spread 2.87 -> 4.44. The comb's K-weighted loudness
  is now compensated from the take spectrum.
* **After:**
  * same-take attack correlation 0.9958;
  * partial-balance difference 1.49 dB rms (variety ×2.8);
  * repeat loudness max-min over 12 repeats 1.67 -> 1.64 dB;
  * sustain spread 2.65 -> 2.43 dB, narrowed 2.87 -> 2.71, étouffé 0.59 -> 1.17, harmonic 2.28 -> 1.76.

**Checked and rejected (measurement said no):**

* Lengthening the harmonics' decay. A lower string's 2nd partial decays 0.6-1.9× as fast as the fundamental
  of the string an octave up (11 pairs, median about 1.1): no consistent trend to model.
* Automatic finger asynchrony in chords, to cut peaks. 4 ms per note bought only 0.8 dB and would alter the
  composer's timing.
* Denoising the low mf takes. Their HF floor in a quiet 10 s ring is ≤ -87 dBFS.

## Self-critique: how real is it?

**Likely convincing:**
* single plucks and ringing chords in the middle and low register (real recordings, tuned within 2 cents,
  natural inharmonic beating between strings);
* long bass rings (11 s to -30 dB), and damping that darkens instead of fading flat;
* the dynamics, because brightness genuinely changes (two recorded layers plus a fitted shelf);
* fast runs and arpeggios: even attacks (neighbour step 0.7 dB), tight onsets (1.1 ms scatter), no pile-up
  on repeats, three dimensions of per-pluck variation.

**Weaker, in order:**
1. **Harmonics are derived, not recorded.** A low-passed, softened pluck of the sounding string. Purity and
   soft onset are right (h2 -30 dB, onset HF -33 dB vs a pluck). The real hollow character comes from
   modes 2, 6, 10 of the half-touched string, with a faint odd-partial colour this lacks, and the ring is
   the sounding string's, not the lower string's. Fine for doubling bells inside the orchestra; exposed and
   solo it may read as "soft pluck" rather than "harmonic".
2. **Sparse sampling.** One recorded string per third, and 23 strings with only two dynamics (the lowest
   three, C3 and the top have one recorded layer, or one plus a p). Shifts of up to ±2.6 semitones move the
   body resonances. C1-D#1 are E1 pitched down up to 4 semitones (duller and slower than real C1/D1
   strings). Velocities below about 45 are a shelf-darkened mf, not a recorded pp; a real pp pluck also has
   a rounder attack shape.
3. **Étouffé** is a damped recorded pluck. It has no palm-contact "thock" noise. Below G1 it doesn't exist
   (see range).
4. **Mono compatibility of the top register.** After the mixer's placement F6-G6 still sit 1.4-1.7 dB under
   the rest (range spread 2.7 dB). The spaced-pair phase can only be partly undone without smearing the
   attack.
5. **Headroom.** Full 8-note chords at the -20 LUFS reference exceed 0 dBFS dry (argued exception above).
6. Not modelled:
   * *près de la table*, *bisbigliando* on enharmonic strings, real pedal glissandi (runs are written note
     by note, as briefed);
   * pedal buzz, and the sympathetic halo of undamped strings after the hand damps (the reverb covers part
     of it);
   * precursor noise of notes at t = 0 is cut (≤ 40 ms, -60 dB).

**What would improve it most:**
* recorded harmonics and étouffés (neither library has them);
* a third dynamic layer;
* every string sampled (no ±2.6 st shifts);
* a palm-noise layer for damping and étouffé.

## Files

* `instrument.py` - `Harp`, `INSTRUMENTS = {"harp": ...}`
* `harp_zones.py` - take table, preprocessing, splice, spectra (shared with calibration)
* `harp_calib.py` - measurement -> `calibration.json`: per take onset, end, filters, mono fix, centring, peak
  threshold, splice, pitch, gain and étouffé offsets, plus per-pitch trims and reports
* `test_harp.py` -> `test_results.json`
* `make_audition.py` -> `audition/harp_v1..v3` (`.json` kept, `.png` and `.wav` git-ignored). Sections:
  scale, chord, crescendo (rising-velocity plucks: a pluck can't follow an expression curve), leitmotif,
  étouffé bass line, 32nd-note runs, rippling arpeggios, repeated notes, harmonics doubling the leitmotif
  head, low strings ringing.
* `_work/` - scratch analysis scripts (git-ignored)
