# violas: the viola section

One instrument id, `violas`: a viola section (VSCO 2 CE ensemble recordings, about 4-6 players), calibrated
per sample and rebuilt where the raw library was uneven. In the GRAVELUCK theme it fills the inner harmony,
doubles the cellos' spiccato ostinato in the build and sings counter-lines in the dark middle register.

```
python music/instruments/violas/test_violas.py      # contract battery + viola checks (about 2 min), writes test_results.json
python music/instruments/violas/make_audition.py    # audition/violas_v5.wav, _dry.wav, .png, .json
python music/instruments/violas/violas_calib.py     # re-measure every sample -> calibration.json (about 15 s)
```

## Articulations and ranges (sounding MIDI, inclusive, enforced)

| Articulation | Range | Built from | Behaviour |
| --- | --- | --- | --- |
| `sustain` | 48-88 (C3-E6) | susvib, 2 dynamics | held for the duration, 0.45 s release, extends past the recordings |
| `legato` | 48-88 | susvib | like sustain. Slurs from a note ending within 40 ms: no new attack, short portamento |
| `marcato` | 48-88 | spic head + susvib body | accented bow stroke, then the sustained body |
| `tremolo` | 48-88 | trem, 2 dynamics | held, accented start, 0.40 s release |
| `staccato` | 48-88 | spic, 2 dynamics x 2 round robins | spiccato. A one-shot: the written duration does not lengthen it (capped at 1.6 s) |
| `pizzicato` | 48-86 (C3-D6) | pizz, 2 dynamics x 2 round robins | plucked one-shot that rings naturally (open C up to about 2 s) |

C3 is the open C string and the lowest note of the samples. The highest recorded note is D6 (86). Bowed notes
and spiccato go up to E6 (+2 semitones from the D6 recording, as the contract suggests). Pizzicato stops at
D6: above that the recordings get very short and thin. `max_polyphony = 3` (divisi), `tail = 2.0 s`, family
`strings`.

### Params (`NoteEvent.params`)
* `legato: True` does the same as the `legato` articulation.
* `glide: float` (default 1.0) scales the legato portamento. 0 gives a clean finger change.
* `detune: cents` is a static detune, as in the core Sampler.

### Dynamics: velocity and `expr` change the timbre as well as the level
`d(t) = velocity/127 * expr(t)`. Three things follow from `d`:
1. **Layers.** The two recorded dynamics sit at d = 0.40 (v1, soft) and d = 0.85 (v2, loud). Bowed notes
   crossfade between them continuously with equal power, so a crescendo written with `expr` morphs the tone.
   One-shots switch between the layers instead: summing two different plucks would flam and blur the pitch.
   The switch point moves by up to 0.08 either way from note to note, so on average the change is gradual.
2. **Level** = `20*gamma*log10(d)` dB, with gamma 1.7 for bowed notes and 1.5 for strokes. All samples are
   normalised to the same loudness first, so velocity alone sets the level.
3. **Tone filters.** These go beyond the two recordings. Below d = 0.40 (bowed) or 0.85 (strokes) a darkening
   filter is mixed in: a -9 dB shelf at 1.3 kHz plus a 5.5 kHz low-pass for the bow; a -9 dB shelf at 550 Hz
   plus 3.5 kHz for plucks. Above d = 0.80 a bite filter is mixed in: +3 dB at 2.8 kHz plus a +2 dB shelf for the
   bow; a +3.5 dB shelf at 1.2 kHz for plucks.

| velocity (sustain) | 30 | 40 | 64 | 96-100 | 120-127 |
| --- | --- | --- | --- | --- | --- |
| spectral centroid, first 2 s (G3/D4/A4/E5 mean) | 687 Hz | | 816 Hz | 1013 Hz | 1193 Hz |
| time to -6 dB / -3 dB of steady level (median over the range) | | 0.16 / 0.27 s | 0.12 / 0.18 s | 0.07 / 0.10 s | 0.07 / 0.10 s |

The dynamic range from vel 30 to vel 120 is 22.6 dB.

## How it is built (instrument.py, violas_engine.py, violas_calib.py)
`Violas` subclasses `core.sampler.Sampler` for its zone and layer helpers but has its own `render_notes`. The
additions are listed below.
* **Per-sample calibration** (`calibration.json`, see "Calibration"): tuning, loudness, onset, steady and
  legato points, end of bow, loop region, brightness. Stray transients are cut off and dud takes are dropped.
* **Levelled sustain sources** (`violas_engine.level_source`, cached per sample):
  * The onset accent is clamped to +2.5 dB (v2) or +1.5 dB (v1) above the steady level. In the raw takes the
    onset overshoot varied from none to +8.5 dB (sustain) and +12.8 dB (tremolo) from one note to the next.
  * The slow loudness trend (1 s window) is pulled toward the steady level by at most +-3 dB. Vibrato and bow
    texture are untouched.
  * The soft takes swell in slowly. They now start 0.1 s before their *speak point* (-9 dB) and their rise is
    lifted onto a 0.15 s exponential (0.12 s for tremolo, at most +8 dB).
  * Tone matching. A 1.2 kHz shelf moves each sample's brightness 75 % of the way onto a straight trend across
    the keyboard, with the soft layer held at least 2 dB darker than the loud one. The shelf is compensated in
    loudness.
* **Long notes** (`violas_engine.sustain_source`). Up to the end of the bow, a note plays the untouched
  recording. Beyond it the note continues with random 2.5-4.5 s segments of the steady region. Each segment is
  level-flattened and joined with a 0.6 s equal-power crossfade. Segment starts and lengths are deterministic
  per note but not periodic, so there is no loop to hear.
* **Legato.** A note slurs from the nearest-pitched note that ends within 40 ms of its start; each earlier note
  can be slurred from only once, which handles divisi.
  * The earlier note sounds for another 60 ms, then releases over 0.18 s.
  * The new note enters its sample at the legato point, after the onset accent has settled, with a 60 ms fade-in.
  * A raised-cosine portamento starts 30 % of the interval away (at most 1.5 semitones) and arrives after 90 ms.
    The portamento is reduced to 30 % for fast notes (under 0.3 s) and is full from 0.6 s up.
  * The glide needs a variable-rate resampler. `violas_engine.read_at` is a copy of the `core/resample.py`
    kernel (same Kaiser table) generalised to a position track. The core is unchanged.
* **Sample QA detector.** `violas_calib.stray_transients` is a copy of the first version of
  `core.analysis.find_clicks`, which compared each frame with the median of +-25 ms. The core version now compares
  with the loudest frame nearby. That is right for judging renders, but it no longer sees the knocks in these
  recordings' decays: one came back as a 15.7 dB click in audition v5 until the copy was restored.
* **Marcato** = the spiccato stroke at the same dynamic (-2.5 dB), plus the sustain sample entered at its legato
  point with a 0.1 s fade-in, so that the bow stroke is the attack and the sustain is the body.
* **One-shots.**
  * Round robin advances once per note per (articulation, pitch). Each layer has 2 takes, and the takes of the
    second-nearest sample (up to 3 semitones away) are added, giving 4 variants per note.
  * Each note gets a +-0.3 dB level variation (deterministic).
  * The last 60 ms of a recording, or of a trimmed one, is faded.
  * A one-shot is cut so that it ends inside the render buffer.
* **Determinism.** A fixed six random draws per note come from the render's seed.
  The same notes and seed give a bit-identical result; a different seed gives different round robins and splices.

## Sources and licence
* **VSCO 2 Community Edition** (Versilian Studios, CC0 1.0), resolved with `core.paths.library("vsco2ce")`.
  * SFZ files: `ViolaEnsSusVib.sfz`, `ViolaEnsTrem.sfz`, `ViolaEnsSpic.sfz`, `ViolaEnsPizz.sfz`.
    `ViolaEnsSusVib-Quiet.sfz` and `ViolaEns-KS.sfz` were read but add no samples: Quiet is the v1 layer over
    all velocities, KS is a keyswitch wrapper.
  * WAVs: `Strings/Viola Section/susvib/` (13 notes x v1/v2), `trem/` (12 x v1/v2), `spic/` (12 x v1/v2 x rr1/rr2),
    `pizz/` (12 x v1/v2 x rr1/rr2, plus D6 with v1 only).
  * Sample roots are every 2-4 semitones from C3 to D6. File names are one octave low ("C2" = key 48). Only the
    SFZ key mapping was used.
* **Excluded or trimmed** (detected automatically, recorded in calibration.json):
  * `ViolaEns_pizz_B2_v1_rr1`: a transient 136 ms into the pluck.
  * `ViolaEns_pizz_E2_v1_rr1`, `ViolaEns_pizz_E4_v2_rr1`: dud takes, 11.6 and 12.2 dB quieter than their round
    robin.
  * `pizz_E2_v2_rr1` cut at 0.86 s, `pizz_G2_v2_rr1` at 1.75 s, `spic_C2_v1_rr2` at 1.65 s: knocks or ticks
    in the decay.
* Everything else (levelling, tone matching, splicing, glide, filters) is procedural, our own code.

## Calibration (violas_calib.py -> calibration.json)
The raw library is uneven, as expected. The table is per layer, after dropping dud takes.

| | tuning error (mean pitch) | loudness spread across the keyboard |
| --- | --- | --- |
| sustain v1 / v2 | -2.9..+3.1 / -3.5..+2.6 cents | 8.5 / 5.4 dB |
| tremolo v1 / v2 | -6.2..+1.9 / -3.5..+0.8 cents | 15.7 / 6.5 dB |
| spiccato v1 / v2 | -11.1..+8.7 / -8.5..+5.8 cents | 13.2 / 12.7 dB |
| pizzicato v1 / v2 | -17.8..+18.9 / -15.5..+17.9 cents | 18.0 / 10.9 dB |

By a mean-pitch meter the sustained takes are well tuned: the 10-17 cent "errors" a spectral-peak probe
reports are mostly the peak picker. The plucked and spiccato strokes really are off by up to 19 cents.

* **Tuning.** Each zone's root is corrected by its measured error, taken on the windows notes actually play:
  sustained samples use 0.6 x the note-start window (0.12-2.0 s after the play start) + 0.4 x the long
  window; strokes use 0.03-0.6 s. The estimator depends on the articulation:
  * Sustain: the average of two mean-pitch estimators that weight time differently. One is `f0_centroid`, the
    energy-weighted mean frequency of harmonics 1-8 within +-60 cents (the intensity-weighted mean
    instantaneous frequency). The other is core `measure_f0_yin`, the mean of a YIN track with every frame
    alike. They agree within 5.6 cents on every sustain take.
  * Tremolo: YIN alone. The bow's 8 Hz modulation and its noise floor pull the centroid. On C3 the centroid
    reads -13/-11 cents against -5/-3 from YIN and -6/+3 from a harmonic-sum probe.
  * Spiccato and pizzicato: the centroid alone. YIN averages every frame alike, so a stroke's quiet, noisy
    decay counts as much as the stroke. On the pizz G5 v1 rr2 take, its track jumps by hundreds of cents in
    the tail and its mean reads -48 cents, where the centroid reads -5.
  * Until v4, sustain roots were set to the midpoint between the centroid and the spectral peak whenever they
    disagreed by more than 4 cents (8 samples). That compromise only served the spectral meter, so it was
    dropped when the battery moved to YIN.
* **Loudness.**
  * Sustained samples are normalised on the integrated loudness of the body (0.5-6 s).
  * Strokes are normalised on the mean of the 400 ms momentary maximum and the 100 ms maximum minus 4.8 dB, so
    a long open-string ring does not count more than the stroke itself.
  * Articulation trims then set the levels at vel 96, measured as momentary-max loudness of a 2 s note:

    | sustain | tremolo | marcato | spiccato | pizzicato |
    | --- | --- | --- | --- | --- |
    | -20 LUFS (contract reference) | -20 | -20.7 | -22.2 | -25.0 |

    Pizzicato is acoustically weaker than arco. The stroke trims are also what keeps a single vel 127 stroke
    under -3 dBFS: the crest factor of a pluck is about 16 dB.

## Measurements (final, v5, with the updated core meters; from test_results.json and the audition JSON)

| Measure | Value | Target |
| --- | --- | --- |
| pitch, worst, battery YIN (`pitch_method="yin"`): sustain / legato / marcato / tremolo | 2.6 / 2.6 / 3.0 / 1.4 cents | +-5 |
| pitch, worst, centroid estimator: spiccato / pizzicato (checks) | 0.9 / 1.5 cents | +-5 |
| pitch, worst, centroid on bowed (info) / spectral peak on all (info) | sustain 2.5, marcato 3.8, tremolo 10.2 / sustain 9.8, marcato 12.7, tremolo 24, strokes 15-17 cents | |
| reference level, sustain vel 96 (median over the range) | -19.8 LUFS(M) | -20 +-2 |
| loudness spread, 3-semitone probes: sustain / tremolo / marcato | 1.4 / 1.6 / 3.2 dB | <= 6 |
| loudness spread, chromatic: sustain / tremolo / spiccato / pizzicato | 1.5 / 1.6 / 2.7 / 3.0 dB | <= 4 (own) |
| C string vs A string (mean C3-B3 vs A4-G#5): sustain / tremolo / spiccato / pizzicato | +0.8 / +0.3 / -0.9 / -1.2 dB | +-2 (own) |
| dynamic range vel 30 -> 120 | 22.6 dB | >= 10 (15-25 for strings) |
| centroid ff/pp: sustain / tremolo / marcato / spiccato / pizzicato | 1.74 / 1.46 / 1.71 / 1.60 / 1.51 | >= 1.2, monotonic |
| brightness evenness, rms deviation from trend: sustain / tremolo | 2.5 / 1.5 dB | <= 2.5 (own) |
| headroom, single note vel 127, worst: sustain / marcato / tremolo / spiccato / pizzicato | -6.6 / -3.5 / -5.9 / -4.1 / -4.1 dBFS | <= -3 |
| 3-note chord at ff, peak / true peak | -2.0 dBFS / -2.0 dBTP | < -1 / < -0.5 |
| DC | 5e-8 | < 1e-3 |
| note-off click score (core v2 meter): sustain / legato / marcato / tremolo / spiccato / pizzicato | -3.4 / -3.4 / -0.4 / -1.4 / 0.0 / 0.0 dB | < 12 |
| legato junctions: worst dip / bump (6 intervals) | 0.8 / 2.9 dB (the bump is the A4 take's own swell just before the junction) | <= 3 |
| release t60 (core v2, 50 ms windows): sustain / tremolo / marcato | 0.53 / 0.49 / 0.48 s, no re-swell, ends < -70 dBFS | |
| 30 s held note: slow level deviation, worst of 12 | 1.9 dB (C3; recording 1.2 dB std) | <= 2.5 |
| 30 s held note: envelope autocorrelation beyond 1.5 s, worst | 0.31 | < 0.5, no periodic pulse |
| spiccato ostinato: consecutive-stroke correlation / stroke level spread | 0.08 / 2.9 dB | < 0.98 / <= 3 |
| marcato: accent over its body (median, min) / head peak time (median, worst) | 4.5, 2.5 dB / 0.12, 0.19 s | |
| layer beating at mf (v1 + v2 summed vs their power sum), 100 ms windows | rms 1.0 dB median, worst 5.3 dB (G#4) | |
| render 2 min of dense 3-part writing (589 notes) | 17-22 s (16 cores shared) | well under 60 |
| composite vibrato (measured from the recordings): rate / depth | 5.1 Hz / +-11 cents (v1 +-9, v2 +-13) | |

Test status: 194 checks, 194 passed, 0 failed, plus 69 info rows (`test_results.json`), against the updated core
(50 ms release windows, the new click meters, YIN). The run takes about 2 min.

### Pitch measurement: which meter for which articulation
The tolerance is +-5 cents for every articulation. The core now offers YIN (`measure_f0(..., method="yin")`,
the mean pitch through vibrato), and **the battery uses it for all four bowed articulations**: sustain,
legato, marcato and tremolo (worst 3.0 cents). For spiccato and pizzicato my own energy-weighted centroid
estimator stays the check (worst 1.5 cents). The other meters are reported in test_results.json as info. The
evidence for each choice:
* **Spectral peak (core default), not used.** It is the mode of the pitch distribution, a noisy estimate on a
  vibrato ensemble. On tremolo it reads the bow's ~8 Hz AM sidebands, up to +43.5 cents on a note whose mean
  pitch is about 0. On marcato C#5 it read -18.7 cents over 0.12-2.0 s, but -1.4, -2.5 and +0.2 on the three
  sub-windows of the same note. On the final renders it still reads up to 9.8 (sustain), 24 (tremolo) and
  15-17 (strokes) cents.
* **Centroid on tremolo, info only.** It reads 10.2 cents on C3, where YIN and a harmonic-sum probe agree on a
  much smaller error. The modulation and the noise floor in its +-60 cent bands bias it.
* **YIN on strokes, info only.** A stroke decays, and every YIN frame counts alike, so the noisy tail weighs as
  much as the pluck. Chromatic renders read up to 85 cents (spiccato) and 120 cents (pizzicato), where the
  centroid reads under 3.5 cents.

## Iterations: the weakest measurable point each time, before -> after

**v0 -> v1. Consistency and headroom.** v0 was the first working build. Audition v1 was rendered after these
fixes.
* Loudness spread at vel 96 (battery probes): sustain 3.5 -> 1.2 dB, tremolo 6.1 -> 1.3 dB. The cause was the
  onset accent varying from note to note; fixed by the accent clamp and slow leveller.
* Pitch, battery (spectral meter then): sustain D#4 at -6.9 -> 3.0 cents worst, by a mean/mode midpoint for
  8 samples. This was superseded in v5.
* Single vel 127 strokes:

  | | v0 | v1 |
  | --- | --- | --- |
  | spiccato | -2.7 dBFS | -4.1 dBFS |
  | pizzicato | -1.6 dBFS | -4.1 dBFS |
  | marcato | -1.6 dBFS | -3.4 dBFS |

  Fixed with stroke trims. The dense 2-minute passage peak went from -0.7 to -2.9 dBFS.
* Marcato, first version (sustain from the top plus the spiccato head): the accent was -0.3 to 4.4 dB and the
  sustain's own swell peaked at 0.29 s. The rebuild has the body enter at the legato point. The accent is now
  4.4 dB median and peaks at 0.12 s.
* Raw-sample defects: 4 found and trimmed or excluded, as listed under Sources.

**v1 -> v2. Repetition and short-note pitch.**
* The round-robin counter never advanced (a bug): every spiccato stroke at one pitch was the same take.
  Consecutive-stroke correlation 0.99 -> 0.08.
* One-shot layers are switched, not crossfaded. Worst pizzicato pitch over all pitches x 6 seeds went from
  7.3 to 4.9 cents (later 1.5, see v3).
* Pluck tone filters: pizzicato centroid ff/pp 1.11 -> 1.23 (first 0.25 s).
* Legato crossfade: overlap 35 -> 60 ms, release 0.12 -> 0.18 s. Junction dip (60 ms windows, 6 intervals x
  3 seeds): mean 2.5 -> 2.1 dB, worst 4.4 -> 3.5 dB.

**v2 -> v3. Soft notes spoke late and unevenly.** The v1 samples swell in over 0.5-1.2 s.
* Soft-layer speak point and reshaped rise. Vel 40, time to -6 dB: median 0.32 -> 0.17 s, worst 0.84 -> 0.23 s.
  Time to -3 dB: median 0.78 -> 0.28 s, worst 1.31 -> 0.38 s.
* Dud takes excluded, so pizzicato centroid ff/pp went 1.23 -> 1.51.
* Pitch windows were made relative to the new play start. Without that, sustain B5 read -5.8 cents; it now
  passes (worst 3.3).

**v3 -> v4. Tone jumped at sample boundaries.** Measured as brightness (upper partials vs partials 1-2)
across all chromatic notes.

| | vel | rms deviation from trend | largest neighbour jump |
| --- | --- | --- | --- |
| sustain | 96 | 3.7 -> 2.3 dB | 8.3 -> 6.3 dB |
| sustain | 50 | 3.4 -> 2.1 dB | 10.4 -> 5.9 dB |
| tremolo | 96 | 2.4 -> 1.7 dB | 8.0 -> 5.2 dB |
| tremolo | 50 | 3.5 -> 2.3 dB | 11.6 -> 7.8 dB |

The worst case, A#4 -> B4 soft, was the C5 v1 take being 8-12 dB brighter than its neighbours. Holding the
soft layer darker than the loud one also widened the timbre range: centroid ff/pp went 1.68 -> 1.74 (sustain)
and 1.32 -> 1.46 (tremolo). In v3 the soft tremolo was 2.6 % brighter than mf. Pace-dependent portamento was
added in v4: fast notes slide less.

**v4 -> v5. Core meter update** (lead: 50 ms release windows, click meters against the loudest/90th-percentile
context, YIN mean pitch).
* The battery's pitch meter for the bowed articulations went from spectral to YIN. The tuning was re-derived
  as described under Calibration and the mean/mode midpoint was dropped.
* Before re-tuning, YIN read the v4 build at up to 5.4 cents (sustain D#4) and 6.4 cents (tremolo G#4).
  After: 2.6 and 1.4 cents worst.
* With the new core `find_clicks`, the sample QA stopped flagging the 4 known knocks. Audition v5 showed one
  15.7 dB click (a pizz knock 136 ms after the pluck) until the old detector was copied back for sample QA
  (`stray_transients`); it now shows 0 clicks.
* Release t60 now reads 0.53 s instead of 0.44 s (50 ms windows). No re-swell either way.

## Self-critique: how real is it, and what is still wrong
I cannot hear the result, so everything below is reasoned from measurements and from how a real section
behaves.

The sustained articulations should be convincing. They are real section recordings with natural ensemble
detuning and vibrato (composite about 5 Hz, +-11 cents, more vibrato when loud), bow noise and a room. After
calibration the tuning is within +-3 cents (YIN), the loudness is even across the strings to within 2 dB, the soft
notes speak in 0.2-0.3 s, and long pedals have no loop period.

Spiccato has 4 variants per note and real recorded strokes, so ostinatos should not sound machine-gunned.

The weakest parts, in order:
1. **Legato is synthetic.** VSCO has no recorded transitions. A slur is a crossfade between two sustain samples
   plus a 90 ms raised-cosine glide. A real section's legato has a bow-continuous transition with a brief
   bow-noise and timbre dip, and players arrive at slightly different times. Ours is smooth and level (dip at
   most 1.3 dB), but at large intervals it will sound more like a "scoop + crossfade" than a slur, and in fast
   runs like re-articulated notes with soft starts. To improve: per-voice staggered glides (2-3 detuned copies
   with 10-30 ms offsets), and a short bow-noise layer from the sample's own attack at the junction.
2. **Only two recorded dynamics.** Between and beyond the layers, the timbre comes from crossfades and
   filters. The ff bite is a +3 dB EQ at 2.8 kHz, not real heavy bow pressure, and pp is a darkened v1, not a
   real flautando. The crossfade between v1 and v2 at mf sums two different takes, which sounds like a larger
   section with slight chorusing. Spiccato and pizzicato switch takes instead, so a velocity ramp has an audible
   (though randomised) change of take near vel 80.
3. **Marcato is layered.** A spiccato head over a sustain entered mid-note. The accent and timing measure
   right (4.4 dB, 0.12 s), but two different recordings overlap for about 0.2 s. A sharp ear may hear a
   doubled or flammed onset, especially on the C string, where the head peaks at 0.18 s. Use it for accents
   inside textures rather than for exposed solo stabs.

Other known flaws:
* The bright/dark filters are static shelves, applied after the layer mix. They do not model how real bowing
  brightens: pressure adds partials non-uniformly, and noise rises with them.
* At mf the two dynamic layers sound together. Two takes of the same note beat slowly against each other:
  the level wobbles by 1.0 dB rms on top of the recordings' own fluctuation, and up to 5.3 dB at G#4. It may
  read as a slight chorus or swell on held mf chords. Possible fixes: detune one layer by a few cents (faster,
  chorus-like beating), or favour a single layer for long held notes.
* The release is an envelope (t60 0.5 s), not a recorded release. The hall reverb hides most of this.
* Memory: each sustained sample a render touches is kept levelled in memory (about 4 MB each). With all 50 in
  use that is about 210 MB, on top of the core's raw-sample cache.
* Tone matching corrects 75 % of each sample's deviation, so up to 6.3 dB brightness jumps remain between some
  neighbouring notes (C6 -> C#6, F3 -> F#3 in tremolo).
* Tremolo is 1 take per dynamic, so repeated tremolo notes on one pitch are identical apart from splices.
* Pizzicato above C6 uses one dynamic (D6 v1).
* The soft tremolo recordings are brighter than the loud ones in the 1-3 kHz rustle at several pitches (E5,
  A4, F4). The layer-order shelf compensates on average (tremolo centroid now rises monotonically: 747 / 876 /
  934 / 1093 Hz). Per note, a soft tremolo can still be airier than a loud one.

Not attempted: con sordino, harmonics, sul ponticello, recorded portamento.
