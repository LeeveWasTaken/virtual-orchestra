# piano: `piano_concert`, `piano_felt`, `piano_kawai`, `piano_upright`

Four pianos from three sampled instruments. Two from one Steinway B: a full, clear concert grand, and the dark,
intimate "felt piano" derived from the same grand's soft and medium layers with our own processing. Two added on
2026-12-08, described in their own part further down ("The newer pianos"): a second grand with another voice,
and a living-room upright with a honky-tonk setting.

| id | role | character |
| --- | --- | --- |
| `piano_concert` | The Tithe: doubles low octaves and plays the bell-like high register at the climax | Steinway B, close mics, pedal-down sustains, bright at ff |
| `piano_felt` | The Tithe: the leitmotif, quietly, in the mysterious intro and the resolution | felt strip between hammer and strings: soft round onset, very little treble, warm, close, audible action |
| `piano_kawai` | a second concert grand | Kawai from the player's seat: rounder and darker (5 .. 18 dB less above 1.4 kHz), a real recorded pp, quick even dampers |
| `piano_upright` | a living-room upright; `params.honky` makes it a honky-tonk piano | Knight: the box (250 Hz .. 1 kHz), very little above 3 kHz, a bass that rings on after the key is up |

Everything from here to "The newer pianos" is about the two Steinway ids and is as it was.

## Interface

| | |
| --- | --- |
| Articulations | `sustain` (key + implied sustain pedal held for `duration`, then the dampers fall), `staccato` (key released after half the written length, at most 0.18 s, at least 0.06 s; pedal up) |
| Range | A0 (21) .. C8 (108) for both articulations, both instruments (enforced: `PlayabilityError`) |
| `max_polyphony` | 10 (two hands; overlapping notes of the score) |
| `tail` | 3.0 s (bass dampers T60 up to 1.8 s (felt 2.5 s), undamped top strings ring out) |
| velocity | sets the strike: level, velocity layer, brightness (see "Dynamics") |
| `expr` | a volume curve only (CC11): a piano cannot swell a struck note. The timbre comes from velocity |
| `params` | `{"detune": cents}` optional fine tuning (default 0) |
| no `legato` | piano legato is simply overlapping `sustain` notes (write the duration into the next note). A `legato` articulation would re-strike anyway, and every re-strike is a percussive attack that the contract's legato-junction click test would rightly flag |

Notes of the same key never stack: a new strike on a key that is still sounding (overlapping events, or the
release tail) fades the old voice out over 90 ms (one string set, one sound).

## Sources and licence

Samples: **VCSL** (Versilian Community Sample Library, CC0 1.0), folder
`Chordophones/Zithers/Grand Piano, Steinway B/` (resolved with `core.paths.library("vcsl")`):

* `Sus/JHPiano_Sus_Close_<note>_vl{2,3,4}_rr1.wav` - key + sustain pedal down: `sustain`
* `NoSus/JHPiano_NoSus_Close_<note>_vl{3,4}_rr1.wav` - key held, pedal up: `staccato` (first 2.5 s only)
* `Rel/JHPiano_NoSusRel_Close_<note>_vl{2,3,4}_rr1.wav` - release (damper landing / action) noise

Notes every 2 semitones (C D E F# G# A#), A#0 .. G#7 (releases up to D6), 44.1 kHz 24-bit stereo, one round robin.
File names use standard MIDI octaves (C4 = 60), verified by f0 measurement. The Kawai grand and the Knight upright
of the same library are the newer pianos below. Everything else is our own code (procedural processing).

## How it works

* **Cache** (`piano_lib.py`, `music/.cache/piano/`, git-ignored, ~0.8 GB, rebuilt automatically): every sample is
  converted 44.1 -> 48 kHz **and** re-tuned in one windowed-sinc pass (`core.resample`), DC removed, Sus capped at
  16 s (an extra fade from 12 s), memory-mapped at render time (a note reads only what it needs).
* **Tuning** (calibration stage 1+3): each sample's fundamental is measured with `core.analysis.measure_f0` (both
  readings: fundamental peak and h2..h4) and with our own inharmonic partial-series fit (`f_k = k f0 sqrt(1+B k^2)`,
  comb search + weighted least squares; B ~1..3e-4 in the bass rising to ~1e-2 in the top octave, as expected for
  a 2.1 m grand).
  **Decision: equal temperament at the fundamental** (best for blending with the orchestra - the piano's ~+-20
  cent stretch is removed). From A3 up the fundamental is the target. Below A3 the soundboard pulls the
  fundamental 3..10 cents flat of the partial series that carries the perceived pitch of a bass note; there the
  partial series is the target, clamped so that the fundamental stays within +-3.5 cents (contract). Five
  pedal-down samples (G#1, C2, D2, G#2, A#2: 32, 36, 38, 44, 46) have a fundamental **split** into two coupled modes
  9.5..25 cents away from their partials (D2: modes at -29 and +35 cents, beating 2.7 Hz); they cannot satisfy both
  readings and are excluded, those keys are played by the neighbours (max shift 3 semitones: C#2 and A2). Stage 3
  then measures every key exactly as it is played (shifted sample, test window) and adds a correction of at most
  +-5.6 cents where the reading drifted (unison beating, sympathetic undamped strings in the top octave). Result:
  every one of the 88 keys within +-3 cents (measure_f0), the bass's h2..h4 reading within +7.5 cents (that is
  inharmonicity: partials 2..4 of a stiff string are sharp).
* **Dynamics**: the library's layers are normalised (NORMALIZED.txt). Every sample is brought to the same
  momentary loudness; velocity sets the level (`20 g log10(v/96)` dB, g = 1.8 below / 1.3 above 96 for the grand,
  1.45 / 1.1 for the felt) and the timbre:
  * layer choice by velocity (no crossfade: two recordings of a struck string played together comb-filter);
  * inside a layer's zone the layer is darkened toward the layer below with a low-pass (6 dB/oct, 12 dB/oct where
    a gentle slope cannot reach) whose cutoff and make-up gain are **fit per sample in the rendered domain**
    (calibration stage 4: equal brightness - energy above max(3 kHz, 1.5 f0) - and equal loudness at the switch
    point), opening up continuously toward the layer's own position;
  * below the softest layer the darkening continues (pp); above the loudest an ff high shelf (+3.5 dB at 3 kHz at
    velocity 127, fading out over the top two octaves) brightens further;
  * the pedal-down layers were recorded mp / mf / f, the pedal-up ones pp / mp / f (brightness -29/-22/-20 dB vs
    -55/-35/-24 dB): they sit at different velocities (Sus 41 / 76 / 112, NoSus 51 / 104). The NoSus pp layer is
    20..30 dB darker than its mp layer, too far to hand over smoothly, and is not used.
* **Release**: after note-off the damper falls - an exponential decay with T60 by key (1.8 s at A0, 1.2 s A1,
  0.7 s A2, 0.45 s A3, 0.32 s A4, 0.25 s A5, 0.3 s F6; felt x1.4) - plus the recorded damper-landing noise of the
  nearest key/layer (first 0.28 s; its level follows how far the string has decayed). Keys above F6 (89) have no
  dampers on a grand: they ring on (natural decay plus an extra T60 of 1.6 s (felt 2.2 s) to fit the tail).
* **Strike-to-strike variation** (one round robin in the library): each key always uses the same recording (a
  melody keeps each key's voice); every strike gets a deterministic random allpass (150 Hz..3 kHz: the partials'
  relative phases change, the waveform differs, the spectrum does not), two +-1.5 dB peaking filters
  (120 Hz..5 kHz), +-0.3 dB level and +-0.02 of timbre dynamic.
* **Output safety limiter** (`piano_dsp.safety_limiter`): the contract calibration (-20 LUFS per note at velocity
  96) gives single notes a peak around -10 dBFS (a piano's crest factor is ~10 dB, 15..25 dB in the top octave), so
  chords add up: a 7-note mf chord reaches -1.5 dBFS, a 10-note ff chord would reach +5 dBFS. A look-ahead (5 ms,
  zero latency offline) peak limiter at -1.4 dBFS with 250 ms recovery keeps the contract headroom. Measured: 0 dB
  gain reduction for single notes at any velocity and for a 4-note chord at velocity 100; 0.2 dB in the audition
  (a 7-note chord at 88); 6.4 dB (concert) / 4.8 dB (felt) on the 10-note velocity-127 test chord. The mixer can
  read `inst.last_gain_reduction_db` after a render.

### piano_felt processing (on top of the grand's chain)

| stage | value | why |
| --- | --- | --- |
| layers | pedal-down mp (velocity <= 53) and mf (up to 104, then mf with the felt opening) | the felt piano is built from the soft layers |
| felt low-pass | 2nd-order (Q 0.6) + 1st-order at 1.6x, cutoff 700..1500 Hz at middle C for velocity 0..127, x (f0/262)^0.25 across the range, at least 1.1 f0, at most 4.5 kHz | felt lengthens the hammer contact: high partials are not excited; cutoff tracks the dynamic (harder strike compresses the felt) |
| onset | 3..9 ms raised-cosine ramp and the first ~30 ms held back by 5 dB (pp) .. 2.5 dB (ff) | soft impact, the tone blooms out of it |
| warmth | +2.5 dB low shelf at 220 Hz | close, intimate microphone, dark wood |
| action noise | damper-landing noise +5 dB | "close and slightly mechanical" - real recorded mechanism noise, not synthesised |
| dampers | T60 x1.4, undamped ring x1.4 | long gentle decays |

## Key measurements (final state, v5; `test_results.json`)

| | piano_concert | piano_felt | target |
| --- | --- | --- | --- |
| tests | 186 rows (both instruments), **0 failures** | | exit 0 |
| pitch, battery probes (sustain + staccato) worst | 2.92 c | 2.71 c | +-5 |
| pitch, all 88 keys (sustain vel 96) worst | -2.51 c (A2) | -2.73 c (G#1) | +-5 |
| pitch, velocity layers 40/70/122, every 5th key | 2.51 c | -2.72 c | +-5 |
| bass A0..B2: h2..h4 reading worst | +7.5 c (A2) | +7.3 c | info (inharmonicity) |
| reference level (median, vel 96, 2 s) | -20.1 LUFS | -20.4 LUFS | -20 +-2 |
| loudness spread (every 3rd key) | 5.27 dB (C8 lowest) | 4.01 dB | <= 6 |
| dynamic range vel 30 -> 120 | 20.8 dB | 17.6 dB | >= 10 |
| loudness vel 15 -> 127 (D4) | 32.5 dB | 27.1 dB | |
| brightness vel 15 -> 127 (energy > 3 kHz, D4 / C2) | +11.7 / +14.0 dB | +22.0 / +23.9 dB | timbre changes |
| layer switch jumps: brightness mean / worst, loudness worst | 0.26 / 0.63 / 0.74 dB | 0.41 / 0.53 / 0.44 dB | |
| single note vel 127 peak (every 4th key) | -4.75 dBFS | -4.34 dBFS | <= -3 |
| 10-note ff chord: peak / true peak | -1.40 / -1.36 | -1.40 / -1.39 | < -1 / < -0.5 |
| DC | 5e-6 | 8e-6 | < 1e-3 |
| click score at note-offs (battery; scales in 3 registers) | -1.5; 0.35 | -0.7; 0.03 | < 12 dB |
| release T60 at E4 (battery) | 0.44 s | 0.58 s | |
| damper T60 E1 / A2 / E4 / A5 | 1.38 / 0.59 / 0.35 / 0.28 s | 1.78 / 0.72 / 0.47 / 0.37 s | bass slower |
| repeated strikes: waveform correlation (max) / partial balance change | 0.39 / 0.41 dB | 0.64 / 0.46 dB | differ / same voice |
| render 2 min, 960 notes | 7.7 s | 8.2 s | < 30 s |
| full test run | 54..95 s (machine load), 1 process | | < 3 min |

### Felt vs concert (same key and velocity, `_work/table.py`)

| key | vel | spectral centroid 0-0.3 s (Hz) | brightness (dB) | hammer knock (dB) | attack crest (dB) |
| --- | --- | --- | --- | --- | --- |
| C2 | 40 | 628 / 230 | -29.9 / -69.0 | -9.5 / -33.2 | 10.0 / 7.6 |
| C2 | 96 | 726 / 270 | -22.4 / -56.9 | -6.2 / -24.8 | 10.0 / 8.5 |
| D3 | 96 | 492 / 330 | -26.6 / -52.2 | -10.9 / -22.7 | 9.6 / 6.6 |
| D4 | 40 | 409 / 330 | -26.5 / -54.5 | -15.1 / -31.2 | 7.6 / 4.7 |
| D4 | 96 | 456 / 346 | -20.5 / -43.4 | -11.1 / -25.3 | 9.1 / 4.8 |
| D5 | 96 | 821 / 652 | -21.3 / -45.7 | -14.5 / -32.8 | 11.0 / 7.0 |
| D6 | 96 | 1221 / 1135 | -24.9 / -45.9 | -26.7 / -50.1 | 18.7 / 15.1 |
| D7 | 96 | 2278 / 2131 | -26.9 / -40.7 | -53.2 / -89.1 | 25.1 / 22.9 |

concert / felt. Brightness = energy above max(3 kHz, 1.5 f0) in the first 0.3 s relative to all; knock = energy
above max(1.5 kHz, 4 f0) in the first 25 ms; attack crest = peak of the first 30 ms over the RMS of 30..300 ms. The
centroid moves little in the mid/treble because the fundamental dominates both; the felt removes 14..35 dB of
upper partials and 12..36 dB of hammer knock and lowers the attack crest by 1.5..4.3 dB.

## Iterations (before -> after, measured with the final metrics)

**v1** - the design above without layer matching (layer darkening from an octave-band fit, smoothed across keys,
no gain match), odd keys alternating their two neighbour samples, no strike variation, felt cutoff >= 1.6 f0 and
<= 7 kHz, undamped ring extra T60 2.6 s, limiter at -2 dBFS. Tests: 2 failures of my own checks.

1. **v1 -> v2: the felt was not felt-like in the treble, and undamped top notes re-swelled.** In the top two
   octaves the felt cutoff was clamped above the second partial. New clamp (>= 1.1 f0, <= 4.5 kHz, gentler
   register tilt): felt-minus-concert brightness at D7 -10.1 -> -13.9 dB, at G#7 -6.2 -> -10.9 dB, knock at D7
   -29.0 -> -35.9 dB. Undamped ring-out extra T60 2.6 -> 1.6 s: re-swell after note-off (beating unisons, 50 ms
   envelope) at E7 5.5 -> 0.9 dB. Limiter threshold -2.0 -> -1.4 dBFS (contract allows -1): audition gain reduction
   0.8 -> 0.2 dB.
2. **v2 -> v3: audible timbre steps at velocity-layer switches.** Replaced the octave-band fit by a per-sample,
   per-instrument fit in the rendered domain (equal brightness and loudness at the switch, 2-pole fallback where
   1-pole cannot reach), separate layer positions for the pedal-down and pedal-up sets (and the NoSus pp layer
   dropped). Brightness jump at layer switches, mean / max: concert 2.22 / 5.61 -> 0.22 / 0.45 dB, felt 3.26 / 5.05
   -> 0.41 / 0.50 dB; loudness jump max 1.69 -> 0.74 dB (concert), 1.92 -> 0.46 dB (felt). Also: the grand did not
   get brighter above velocity ~105 (only three layers): ff shelf, brightness velocity 105 -> 127 at C2 / D4 / C6
   +0.0 -> +2.0 / +1.8 / +1.8 dB; per-key trims now capped from the actual velocity-127 peak.
3. **v3 -> v4: machine gun.** Repeated strikes of a sampled key were identical (waveform correlation 1.000,
   partial balance difference 0.00 dB), while keys between two samples alternated two different strings (correlation
   0.35, partial balance 7.3 dB rms - two voices). Now one recording per key plus the strike variation (allpass,
   EQ): correlation 0.39 (max over 5 keys), partial balance 0.41 dB rms (concert) / 0.64 and 0.46 dB (felt).
4. **v4 -> v5: the felt onset was as hard as the grand's** (attack crest equal; only the spectrum was softened).
   Onset softening (first ~30 ms held back 2.5..5 dB): felt attack crest at C2 / D3 / D4 / D5 / D6
   9.9 / 8.6 / 6.1 / 8.1 / 17.1 -> 8.5 / 6.6 / 4.8 / 7.0 / 15.1 dB (grand: 10.0 / 9.6 / 9.1 / 11.0 / 18.7).

Auditions: `audition/piano_concert_v1..v5`, `audition/piano_felt_v1..v5` (.json of every version kept, .png git-ignored;
WAVs regenerable with `python music/instruments/piano/make_audition.py`). Sections: scale, staccato, chord,
crescendo (rising velocity on one key), leitmotif; grand: low octaves ff, bell register (leitmotif head in
octaves 6-7); felt: the pp intro statement over a low D, and a soft i - iv - V - i resolution.

## Core updates

* `core.analysis.release_report` now uses 50 ms windows (lead's fix). I keep my own `piano_metrics.reswell_db`
  for the extreme keys (also 50 ms, but only while the envelope is within 40 dB of the note-off level and above
  -75 dBFS: undamped top strings beat 60+ dB down, which core's report counts as a rise - e.g. 4.8 dB at E7 - and
  which is part of their natural ring). The battery's own release check (E4) passes with core's function: 0.0 dB.
* New `find_clicks` / `click_score`: used as provided; the v4/v5 auditions report 0 clicks (v1..v3 JSONs, written
  with the older function, flagged the genuine hammer knock of A7/A#7).
* Pitch: the spectral `measure_f0` (default) - right for a piano (no vibrato; inharmonic partials).

## Calibration (`calibration.json`, committed)

`python music/instruments/piano/piano_calib.py` runs all stages (~2.5 min, 2 processes): 1 measure (per sample:
f0 readings, partial fit, B, tuning decision, exclusion), 2 cache + per-sample loudness normalisation, 3 fine tuning
per (key, sample) as played, 4 layer-switch matching per instrument, 5 per-key trims to -20 LUFS (capped so a
velocity-127 single note peaks <= -3.5 dBFS: the top five keys G#7..C8, all played from the G#7 recording with its
17 dB crest, end up 4.7 dB (concert) / 3.4 dB (felt) below -20 LUFS - the top of a real grand is also its weakest). Re-run stages 4-5 after changing the
voicing in `instrument.py`.

## Self-critique: how real does it sound?

I cannot hear it; this is reasoning from measurements and from how a grand behaves.

**Likely convincing.** These are real Steinway B recordings with their own attack, soundboard bloom, pedal-down
sympathetic resonance, unison beating and inharmonicity, so single notes and chords should sound like a real grand
in a close, slightly dry room. Velocity changes timbre continuously (6..14 dB more energy above 3 kHz from pp to ff,
no measurable step at layer switches), pitch is within 3 cents everywhere, dampers behave like a grand's (slow in
the bass, fast in the middle, none above F6), damper noise is a real recording, and the level is even across the
keyboard. The felt is built the way the real thing works (less high-partial excitation, softer impact) and is
strongly differentiated from the grand (14..35 dB less upper-partial energy, 12..36 dB less knock), while still
brightening with velocity (12..24 dB from pp to ff), which keeps it alive.

**Known flaws, most important first.**

1. **Only three recorded dynamics (mp/mf/f) and one round robin.** pp is a darkened mp and ff a brightened f; a
   real pp has a different attack (much less hammer noise relative to tone, not just less treble), and a real ff
   adds longitudinal "zing" and pitch glide that a shelf cannot create. Strike variation is synthetic (phase/EQ),
   so very fast repeated notes may still sound more uniform than a pianist's.
2. **The felt piano is a filter model, not a recording of a felt piano.** The real effect of felt is
   frequency- and time-dependent (the felt compresses during contact), and real felt pianos have a characteristic
   "breathy" key/hammer noise at the onset; I only added the recorded damper noise at note-off (no synthetic onset
   thump - I could not make one I would trust). In the top two octaves the felt removes far less (it must keep the
   fundamental), so the very top still "pings" (crest 15..23 dB).
3. **Headroom by limiting.** Dense ff chords are limited at the instrument output (6.4 dB on the 10-note ff test
   chord): ff chord attacks are slightly flattened. In normal writing (up to ~6 notes at mf-f) it is inactive or
   below 0.5 dB.
4. **Sample shifts in the low bass.** Five split-fundamental samples are excluded, so C#2 and A2 are played 3
   semitones away from their recording (formant shift ~19 %, decay 19 % longer/shorter); D2 (the tonic!) comes from
   E2 two semitones down. The trade was clean pitch over the most exact timbre.
5. **The top five keys are 3.4..4.7 dB quieter** (G#7's huge strike transient caps them); the top octave's short
   "plink" also reads quieter on a 400 ms loudness meter than it sounds.
6. **Pedal model is "pedal = duration".** No half-pedalling, no pedal held across notes (write longer durations),
   no sympathetic resonance between separately written notes beyond what each recording contains.

**Next steps if there is time**: synthesise an onset-noise layer for the felt from the release recordings' action
noise (time-reversed decay, high-passed); a soft-knee velocity curve fit to measured grand SPL data; a pedal-up
`params` option for `sustain` using the full NoSus recordings (needs a longer NoSus cache).

# The newer pianos: `piano_kawai`, `piano_upright` (2026-12-08)

Everything above is the Steinway B and is unchanged: `piano_concert` and `piano_felt` render the same samples as
before (64 frozen renders compared sample by sample, their 186 test rows identical apart from three timing rows, `vo
golden` 97/97 after The Tithe was rebuilt with this folder). The two pianos below are built the same way, from
recordings of another kind: made with the pedal up and kept at their natural level.

## Interface

Same as the Steinway ids: `sustain` and `staccato`, A0 (21) .. C8 (108), `max_polyphony` 10, `tail` 3.0 s, `expr` is
a volume curve, same-key strikes never stack. `describe()` also lists the params.

| `params` | default | |
| --- | --- | --- |
| `detune` | 0 | cents |
| `pedal` | 1 | 0 .. 1.5: the sympathetic ring of a `sustain` note (the other strings answering the strike). 0 = key held with the pedal up, which is what the recordings are. `staccato` never has it. Like the Steinway ids, the pedal lasts as long as the note: write the duration |
| `honky` | 0 | 0 .. 2: the unison strings of each key out of tune with each other (1 = a honky-tonk piano: the widest string of a key is 5.9 cents out on the median key, 10.4 on the worst). The 10 lowest keys have one string and only drift (up to 1.8 cents). Meant for `piano_upright`; works on both |
| `honky_seed` | 0 | which strings are how far out. One seed is one piano: the same sour keys every time |

`core.registry.create("piano_upright", honky=1.0, honky_seed=3, pedal=0.5)` sets the defaults for a whole track.

## What the sources hold

Measured on all 795 files (`_work/survey.py`: format, onset, pitch by `measure_f0` and by the inharmonic partial
fit, loudness of the first 2 s, noise in the tail, decay, inter-channel correlation). File names in all of these
sets are an octave under the standard names (their C4 sounds C5); keys below are sounding keys.

| set (library) | sustains / other | keys, widest gap | dynamics x takes | format | loudness of the layers (LUFS, median) | tuning: sd of the partial fit, range of `measure_f0` (cents) | stereo: correlation median / lowest | noise in the tail (dBFS) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Grand Piano, Kawai** (VCSL) | 144 / 84 releases | 38: A0..C8, minor thirds, whole tones C3..B5 | 4 x 1 | 16-bit | -54.9 / -40.5 / -26.1 / -20.9 (natural) | 7.3, -23 .. +12 | 0.42 / -0.73 | -86 |
| Grand Piano, Kawai - Legacy (VCSL) | 74 / 60 releases | 19: C1..C8, gaps up to a fifth | 4 x 1 | 16-bit | -11.2 / -11.7 / -11.8 / -13.3 (normalised) | 7.7, -27 .. +8 | 0.44 / -0.53 | -73 |
| **Upright Piano, Knight** (VCSL) | 90 / 45 releases, 8 pedal noises | 45: every whole tone A0..B7, C8 | 2 x 1 | 24-bit | -30.3 / -20.8 (natural) | 5.3, -25 .. +64 | 0.67 / -0.72 | -79 |
| **Keys/Upright Piano** (VSCO 2 CE) | 69 / 0 | 23: every major third | 3 x 1 | 24-bit | -41.0 / -30.4 / -20.5 (natural) | 6.1, -23 .. +60 | 0.70 / -0.72 | -80 |
| Upright Piano, Yamaha (VCSL) | 71 / 71 releases | 13: C1..C7 in fourths and fifths | 3 x 1-3 | 24-bit | -41.2 / -23.2 / -14.8 | 11.0, -38 .. +7 | 0.14 / -0.90 | -101 (gated) |
| Keys/Upright Nr1 (VSCO 2 CE) | 79 / 0 | 14: C1..G7 in fourths and fifths | 3 x 2 | 16-bit | -38.9 / -20.1 / -10.2 | 7.8, -43 .. +12 | 0.13 / -0.88 | -67 |

* **All of them were recorded with the pedal up.** Energy between a note's own partials (200 Hz..6 kHz, 0.4..2.4 s),
  against all of it: Steinway pedal-down set -19 .. -26 dB, Steinway pedal-up set -43 .. -50 dB; Kawai -36 .. -51
  dB, Knight -24 .. -35 dB (a noisier box), Yamaha -36 .. -48 dB. None has pedal-down recordings.
* **The two Kawai sets are different sessions** of what is presumably one piano (the same notes correlate 0.17 ..
  0.64, lengths differ). The newer one has twice the keys and its true levels; the Legacy one is normalised and its
  own note says "apologies for funky tuning". The newer one is used. Its softest layer (v1, ppp) is not: it peaks at
  -44 dBFS in a 16-bit file (8 bits) with the noise 30 dB under the note. The file named `A#-1` sounds A0.
* **The two Knight sets are one session** (a Knight upright sampled by Simon Dalzell of Ivy Audio): VSCO's dyn2 and
  dyn3 files measure identically to VCSL's vl1 and vl2 on every shared key. VCSL has twice the keys but only those
  two dynamics; VSCO has a third, softer one on every other key. Both are used: 45 keys x 2 dynamics from VCSL, the
  soft layer on 22 keys from VSCO.
* **The Yamaha and "Upright Nr1" are one piano too** (VCSL's note: a recut of Nr1). Thirteen keys.

### The upright: the Knight, and why

| | Knight (VCSL + VSCO) | Yamaha (VCSL) / Upright Nr1 (VSCO) |
| --- | --- | --- |
| keys recorded | 45 (a key is at most 1 semitone from its recording; 44 keys play their own) | 13 / 14 (up to 3 semitones: the formants move 19 %, the decay with them) |
| dynamics | 3 (the softest on every other key) | 3 |
| takes | 1 | 2 on most notes |
| stereo pair | correlation 0.67, 25 of 90 files anti-correlated | 0.14, 30 of 71 anti-correlated, down to -0.90; a key loses up to 12 LU in mono |
| tuning | sd 5.3 cents, a clean stretch curve | sd 11 cents |
| releases | one per recorded key | one per recording (Yamaha) / none (Nr1) |
| noise | -79 dBFS | gated (Yamaha) / -67 dBFS and 27 of 79 files peaking at 0 dBFS (Nr1) |

The Yamaha's second take and its real fortissimo are what the Knight lacks (its loudest layer is a forte at most:
the energy above 3 kHz is -41 dB on its median key, the Yamaha's loudest -23 dB). But thirteen keys cannot carry
"every note even": six of every seven keys would be a neighbour's recording moved up to a minor third, and its
stereo pair loses up to 12 LU of a key in mono. The Knight is the upright.

## How they are built (what differs from the Steinway chain above)

`piano_models.py` (what is in the sets), `piano_cache.py` (the cache, keyed by a hash of its own code and of
`core/resample.py`), `piano_calib2.py` (five stages -> `calibration_kawai.json`, `calibration_upright.json`),
`ModelPiano` in `instrument.py`. Level curve, layer choice without crossfades, damper envelope, recorded release,
strike variation, the ff shelf and the output limiter are the Steinway classes' own.

* **Tuning.** Each recording is re-tuned in the cache (one resampling pass with the rate conversion): from A3 up to
  its first partial, below A3 to its partial series (`piano_lib.partial_fit`), clamped so that `measure_f0` reads
  within +-3.5 cents, as for the Steinway. Then each key, as it is played, is measured again and corrected where it
  reads more than 2.5 cents off (131 and 96 corrections of up to 8.8 cents: unison strings beating). **Stretch**:
  both pianos were tuned with a strong one (Kawai: bass -7 .. -24 cents, treble 0 .. +12; Knight: bass -7 .. -25,
  top octave +27 .. +64). The contract's +-5 cents at the fundamental has to win, because the piano plays with an
  orchestra in equal temperament; what is kept is a **2-cent echo** of it (`2 tanh((key - E4) / 18)`: -2 cents at
  A0, 0 at E4, +2 at C8: measured mean -1.9 / +0.2 / +1.7 cents over the low / middle / high third of the Kawai,
  -1.0 / +0.4 / +1.5 cents over the low / middle / high third of the upright) and the inharmonicity itself, which
  resampling does not touch: the partials 2..4 of the bass read up to 4.2 cents sharp of the fundamental on both
  pianos.
* **The upright's bass: first partial moved onto its series.** On 16 of its recordings between B0 and B2 the first
  partial sits 5 .. 16 cents under the series `k f0 sqrt(1 + B k^2)` of all the other partials (short strings on a
  small soundboard; on A2 it is the strongest partial, on F2 within 2.3 dB of it and 16 cents flat of the rest).
  Tuned by the series the note is right and a meter that reads the first partial calls it flat; tuned for the meter
  it sounds 12 cents sharp. The Steinway chain excludes such recordings (5 of them); here that would have taken 10,
  among them B0, C#1, D#1 and F1 of the loud layer in a row. Instead the band around the first partial (0.62 .. 1.45
  f0) is turned by a fraction of a hertz (single-sideband, zero at the onset) so that it lands on the series;
  magnitudes and envelopes do not change. The Kawai needed none.
* **C8 of the upright is played from B7.** Its three strings are 19 .. 36 cents apart in every layer (four peaks
  within 6 dB around the first partial): there is no pitch to tune.
* **Dynamics from recorded loudness.** The recordings kept their natural level. The loudest layer plays as it is at
  velocity 112 (Kawai) / 102 (upright: its loudest layer is a forte) on every key; a softer recording is placed at
  the velocity at which the level curve gives back its recorded loudness under the loud recording OF ITS OWN KEY
  (what the key itself adds to the level, a resonance or a weak string, is in both and cancels). The places where
  one recording hands over to the next therefore differ from key to key:

  | velocity at which a recording plays as it is: median (range) | soft | middle | loud |
  | --- | --- | --- | --- |
  | `piano_kawai` (v2 / v3 / v4) | 31 (22 .. 43) | 77 (57 .. 96) | 112 |
  | `piano_upright` (VSCO dyn1 / VCSL vl1 / vl2) | 27 (17 .. 44) | 57 (34 .. 76) | 102 |

  Level: `20 g log10(v / 96)` dB with g = 1.8 below / 1.3 above 96 (Kawai, as the Steinway) and 1.6 / 1.2 (upright:
  a smaller instrument with a smaller range). Every recording is normalised to the same loudness first.
* **Colour between two recordings.** Inside a zone the louder recording is darkened toward the softer one, as in the
  Steinway chain, but the low-pass is fit to the whole spectrum (octave bands 250 Hz .. 8 kHz and the energy above 3
  kHz) with its slope free (6 .. 36 dB/oct, never more than 9 dB off the first partial), not to the energy above 3
  kHz with a 6 dB/oct slope: a pp piano tone falls away far faster than a one-pole filter makes an mf one fall. The
  gain that keeps the loudness on the velocity curve is calibrated at four places inside each zone, and the
  darkening opens along the square of the place in the zone (slowly at first). A hand-over that still leaves more
  than 3.5 dB rms or 6 dB in one band is not made: on those keys the softer recording is not used and the zone below
  is the louder one, darkened (a 12 dB/oct low-pass from max(300 Hz, 1.6 f0) at velocity 0, which is also what every
  key does under its softest recording). Recordings that would sit under velocity 17, or within 9 velocities of the
  next one, are not used either.

  | recordings in use per key | 3 | 2 | 1 |
  | --- | --- | --- | --- |
  | `piano_kawai` | 80 keys | 8 | 0 |
  | `piano_upright` | 43 keys | 31 | 14 (G5..F#6, A6, D#7: its two VCSL layers differ there in a way no low-pass makes) |

* **Soft recordings are noisy; they are cleaned where they are empty.** A pp recording is played 15 .. 30 dB up.
  Above the last third-octave in which the strike rises 10 dB out of the recording's own noise (30th percentile over
  time of the second half of the file) a zero-phase 24 dB/oct low-pass removes what is only hiss: 11 of the Kawai's
  36 soft recordings (2.9 .. 9.3 kHz), 20 of the upright's 22 softest (2.3 .. 11.7 kHz) and 33 of its 44 middle ones
  (4.6 .. 11.7 kHz); 9 bass recordings of the louder layers, above 9 kHz.
* **Stereo.** Both sets are spaced pairs from the player's side. On some keys the strongest partial reaches the two
  microphones out of phase: 34 of the Kawai's 144 and 25 of the Knight's 90 sustains are anti-correlated (down to
  -0.73), such a key loses up to 6.3 / 8.3 LU in mono and up to 3.7 LU at the mixer's seat, key by key. (The
  Steinway's close pair is the same: 4.4 LU.) Per recording the side signal is scaled until the correlation of the
  first 2 s is 0.30 (47 of 109 and 37 of 110 sustains; smallest gain 0.43 and 0.30).
* **Onsets.** The files start 2 .. 13 ms (Kawai) and 0.5 .. 15 ms (Knight) before their strike. Each is cut so that
  its strike (10 % of its peak) sits 3 ms after the start.
* **Pedal** (`params.pedal`). `sustain` means key and pedal, as above, but these recordings have no other strings
  ringing. The ring is made: the strike of each recording (the recording times `exp(-t / 50 ms)`) through a bank of
  all 88 open strings (their partials up to 7 kHz with the piano's own measured inharmonicity, a few cents of
  mistuning, 9 .. 0.8 s decay on the grand and 6 .. 0.6 s on the upright; our own synthesis, seeded), cached at 24
  kHz. It keeps clear of the note's own first four partials (+-130 cents), is added before the envelope and the tone
  filters (the damper stops it with the note, a soft strike has a dark ring), and its level is set so that the
  energy between the partials comes close to what the Steinway's pedal-down recordings have from C3 up (table below;
  on C2 the Kawai stays 13 dB short of it).
* **Release and dampers.** The damper curve of each piano is measured on its release recordings (the band 0.7 .. 6
  f0, slope between -3 and -23 dB): the Kawai's dampers are quick and even (0.43 s in the lowest octave, 0.32 ..
  0.37 s in the middle), the Knight's bass and middle ring on after the key is up (6.5 s in the lowest octave, 2.9 s
  in the next, about 1 .. 1.5 s up to G#4, 0.4 s above). The upright's lowest octave is held to 2.4 s: the tail has
  to fit in 3 s. The recorded release (first 0.28 s) is added as in the Steinway chain, with two changes: from C3 up
  each release is tuned by its own damped string (tuned like the note it ends, the Kawai's releases read 14 cents
  sharp of their notes on average, -26 .. +67), and under C3, where that cannot be read, the release is high-passed
  (at six times the note's fundamental up to C2, falling to nothing at C3: the damped note itself is already there).
  Keys above F6 are undamped, as on the Steinway.
* **Honky-tonk** (`params.honky`). The recording is read once per unison string (1 string up to F#1, 2 up to A2, 3
  above), each at its own pitch, seeded per key; their mean is the key's own small drift. The strings leave the
  hammer in step and then beat. Costs one resampling pass per string.

## Measurements (`test_results.json`: 396 rows, 0 failures; 98 rows `piano_kawai`, 107 `piano_upright`, 186 the Steinway ids' as before)

| | piano_kawai | piano_upright | target |
| --- | --- | --- | --- |
| pitch, sustain, all 88 keys (velocity 96), worst | -2.51 c (D3) | -3.25 c (A#0) | +-5 |
| pitch, velocities 40 / 70 / 122, every 5th key, worst | -2.50 c | -3.20 c | +-5 |
| bass A0..B2, reading on partials 2..4 (sustain), worst | 4.20 c | 4.20 c | +-9 (inharmonicity) |
| staccato C3..C8, every key (centre of the first partial's strings), worst | 4.81 c | 4.46 c | +-5 |
| staccato A0..B2, every key (partials 2..4), worst | 2.61 c | -2.49 c | +-9 |
| reference level (median, velocity 96) | -20.3 LUFS | -20.6 LUFS | -20 +-2 |
| loudness spread, every 3rd key / all 88 keys, velocity 96 | 4.62 / 4.38 dB | 5.52 / 5.14 dB | <= 6 |
| loudness spread, every 2nd key, velocity 40 / 120 | 4.34 / 4.36 dB | 4.94 / 5.42 dB | |
| dynamic range velocity 30 -> 120 | 20.8 dB | 18.4 dB | >= 10 |
| loudness against velocity, steps of 3 from 4 to 127, seven keys | 0 steps down | 0 steps down | none |
| hand-over colour step (octave bands): mean / worst band | 0.90 / 4.52 dB | 1.07 / 4.99 dB | <= 2.5 / 8 |
| hand-over loudness jump beside the velocity curve, worst | 0.09 dB | 0.10 dB | <= 1 |
| largest colour step between velocities 3 apart (16..127, any band) | 5.12 dB | 5.19 dB | <= 8 |
| single note velocity 127, peak | -3.36 dBFS | -3.58 dBFS | <= -3 |
| 10-note ff chord: peak / true peak (limiter) | -1.40 / -1.36 (7.1 dB) | -1.40 / -1.38 (8.0 dB) | < -1 / < -0.5 |
| limiter on a 4-note chord at velocity 100, 12 seeds: worst | 0.79 dB (touched on 3 of 12 seeds) | 0.70 dB (touched on 1 of 12 seeds) | median 0, <= 1 (Steinway: never) |
| lost at the mixer's seat (pan -0.3, width 0.7): spread over 88 keys | 1.72 dB | 1.58 dB | (sources: 3.4 / 3.6) |
| lost in mono, worst key | -2.33 dB | -2.24 dB | (sources: -6.3 / -8.3) |
| strike arrival (above 400 Hz), spread over 88 keys | 4.54 ms | 2.92 ms | <= 5 (sources: 11 / 14) |
| damper T60 after note-off, E1 / A2 / E4 / A5 | 0.59 / 0.42 / 0.37 / 0.34 s | 1.90 / 1.25 / 0.72 / 0.63 s | |
| undamped top (D7, 0.5 s note), T60 | 1.15 s | 0.97 s |  |
| repeated strikes: waveform correlation (max) / partial balance change | 0.37 / 0.43 dB | 0.47 / 0.54 dB | differ / same voice |
| clicks at note-offs (scales in 3 registers), worst score | 0.00 dB | 0.03 dB | < 12 |
| render 2 min, 960 notes (Steinway in the same run: 6.5 s) | 10.1 s | 11.9 s | < 30 |

### Velocity to loudness (measured: one note, 2 s, momentary max, LUFS; strike variation off)

| velocity | 16 | 32 | 48 | 64 | 80 | 96 | 112 | 127 | 16 -> 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `piano_kawai` C2 | -48.0 | -37.1 | -30.7 | -26.1 | -22.7 | -19.9 | -18.1 | -16.6 | 31.4 dB |
| `piano_kawai` C4 | -48.1 | -37.0 | -30.7 | -26.1 | -22.7 | -19.9 | -18.1 | -16.5 | 31.5 dB |
| `piano_kawai` C6 | -48.1 | -37.0 | -30.7 | -26.0 | -22.7 | -19.9 | -18.1 | -16.4 | 31.7 dB |
| `piano_upright` C2 | -44.7 | -35.0 | -29.4 | -25.5 | -22.4 | -19.9 | -18.3 | -16.9 | 27.8 dB |
| `piano_upright` C4 | -44.6 | -35.1 | -29.6 | -25.5 | -22.3 | -19.9 | -18.3 | -16.9 | 27.7 dB |
| `piano_upright` C6 | -46.0 | -35.7 | -29.7 | -25.6 | -22.4 | -19.9 | -18.2 | -16.7 | 29.3 dB |

The curve is the same on every key by construction (every recording normalised, the gain calibrated inside each
zone); what differs from key to key at the soft end is how much the darkening under the softest recording takes. In
steps of 3 from velocity 4 to 127 on seven keys (294 notes per piano) the loudness never steps down.

### The same chord at five velocities (D3 A3 D4 F4 A4, from the auditions)

| velocity | 25 | 50 | 75 | 100 | 125 |
| --- | --- | --- | --- | --- | --- |
| `piano_kawai`: LUFS (momentary max) | -35.2 | -24.1 | -17.2 | -12.6 | -11.6 |
| `piano_kawai`: energy above 3 kHz (dB re all) | -45.5 | -31.2 | -26.2 | -24.8 | -21.9 |
| `piano_kawai`: spectral centroid of the strike (Hz) | 377 | 479 | 574 | 575 | 600 |
| `piano_upright`: LUFS (momentary max) | -31.7 | -21.5 | -16.8 | -13.0 | -11.8 |
| `piano_upright`: energy above 3 kHz (dB re all) | -69.2 | -52.1 | -40.2 | -30.1 | -28.4 |
| `piano_upright`: spectral centroid of the strike (Hz) | 329 | 399 | 413 | 438 | 444 |

At 125 the limiter holds the five notes' peak at -1.4 dBFS, which is why the last step is the smallest.

### What makes them three instruments (same chords in four octaves at velocity 96 and 50, pedal ring off)

| octave band (dB re sum) | 125 | 250 | 500 | 1k | 2k | 4k | 8k |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `piano_concert` | -17.3 | -10.3 | -3.5 | -9.4 | -13.4 | -24.0 | -43.1 |
| `piano_kawai` | -14.3 | -10.1 | -5.0 | -9.7 | -18.7 | -33.5 | -60.8 |
| `piano_upright` | -18.7 | -5.9 | -6.7 | -14.9 | -25.7 | -46.7 | -67.1 |

The Kawai against the Steinway: +3.1 / +0.2 / -1.6 / -0.3 / -5.3 / -9.5 / -17.7 dB per band (3 dB more below 180 Hz,
5 .. 18 dB less above 1.4 kHz: a rounder, darker grand from the player's seat, where the Steinway's close
microphones are bright and present). The upright: 250 Hz .. 1 kHz stand 22.7 dB over 2 .. 8 kHz (Steinway 11.2,
Kawai 15.7): the box. Nothing was equalised toward anything.

| sustain with the key held: s to -20 / -40 dB (velocity 96, pedal ring off, mean of 4 to 6 keys) | A0..E2 | A2..G3 | C4..G5 | C6..C7 | E7..C8 |
| --- | --- | --- | --- | --- | --- |
| `piano_concert` (pedal-down recordings) | 6.18 / > 9 | 3.52 / > 9 | 1.20 / 5.98 | 0.40 / 1.88 | 0.18 / 1.86 |
| `piano_kawai` | 3.73 / > 9 | 2.00 / 8.36 | 0.94 / 4.85 | 0.38 / 0.95 | 0.15 / 0.41 |
| `piano_upright` | 4.47 / > 9 | 2.83 / 8.01 | 1.05 / 4.33 | 0.73 / 1.90 | 0.19 / 0.49 |

**An upright is expected to have the shorter sustain. This one has not.** With the key held the Knight rings as long
as the Kawai in the bass and the middle and twice as long from C6 to C7; both are shorter than the Steinway's
pedal-down recordings. Nothing was shortened to fit the expectation. What sets the upright apart is the box and what
happens when the key is let go (dampers: table above).

### Pedal ring: energy between the note's own partials (dB re all, 0.4 .. 2.4 s, velocity 96)

| | C2 | C3 | C4 | C5 | C6 | adds to the momentary max |
| --- | --- | --- | --- | --- | --- | --- |
| Steinway, pedal-up recordings | -49.7 | -42.9 | -44.6 | -43.9 | -28.7 | |
| Steinway, pedal-down recordings | -25.6 | -23.3 | -22.0 | -19.6 | -19.0 | 1.4 .. 3.7 dB (not the same strikes) |
| `piano_kawai`, `pedal` 0 | -43.4 | -35.7 | -43.0 | -51.5 | -44.2 | |
| `piano_kawai`, `pedal` 1 | -38.3 | -25.6 | -27.1 | -20.4 | -19.4 | 0.05 dB at most |
| `piano_upright`, `pedal` 0 | -32.3 | -35.0 | -36.0 | -35.2 | -32.8 | |
| `piano_upright`, `pedal` 1 | -25.2 | -26.0 | -26.6 | -25.7 | -22.4 | 0.14 dB at most |

## Auditions

`audition/piano_kawai_v1`, `audition/piano_upright_v1` (.png spectrogram with the sections marked, .json
measurements; the WAVs are regenerable: `python music/instruments/piano/make_audition.py piano_kawai
piano_upright`). Sections: a scale over the whole keyboard (white keys A0..C8), soft chords with the pedal, a fast
passage (broken chords in sixteenths, then a staccato run), a loud chordal passage, one chord at five velocities;
the upright then plays eight bars of our own in ragtime style with `honky` = 1 (stride left hand, syncopated right
hand). Measured dry: `piano_kawai`: 59.3 s, -17.1 LUFS integrated, peak -1.4 dBFS (limiter 5.2 dB, in the loud
chords), 0 clicks; `piano_upright`: 71.5 s, -16.9 LUFS integrated, peak -1.4 dBFS (limiter 6.8 dB, in the loud
chords), 0 clicks.

## Iterations (before -> after, measured)

1. **The upright's bass was untunable; now nothing is excluded.** First calibration, the Steinway's rule: 10 of the
   upright's recordings excluded (first partial 9.5 .. 16 cents from the partial series), keys B0..F1 would have
   been played from recordings up to 5 semitones away. With the first partial moved onto the series on 16
   recordings: 0 excluded for pitch, every key at most 1 semitone from a loud recording, worst reading -3.25 cents.
2. **Hand-overs fit to the energy above 3 kHz said they were smooth and were not.** Fit the Steinway's way, the
   energy above 3 kHz agreed within 0.44 dB on average at the Kawai's hand-overs, but the octave bands did not: at
   pp -> mf the 2 kHz octave jumped by 15 .. 24 dB, rms 5.6 dB over all bands (upright: 10.0 dB rms, 28 dB worst),
   and the make-up gain reached +17.7 dB. Soft recordings read "bright" above 3 kHz only because of their noise
   (upright B3: soft -47.7 dB, middle -65.4 dB), so the fit either could not darken at all or chased hiss. After the
   noise low-pass, the whole-spectrum fit with a free slope, and the rule that a hand-over leaving more than 3.5 dB
   is not made: mean colour step 0.90 dB (Kawai) and 1.07 dB (upright), worst band 4.52 / 4.99 dB, make-up gain at
   most +8.7 / +7.9 dB.
3. **Loudness stepped down inside zones.** With the Steinway chain's straight-line make-up gain: 12 steps down
   (worst -0.30 dB) on the Kawai and 1 on the upright in 6 keys x 42 velocities; the low-pass gives its loudness
   back early in a zone and the gain was still falling. With the gain calibrated at four places: 0 steps down, and
   the loudness jump beside the velocity curve at a hand-over is 0.09 / 0.10 dB at worst.
4. **The darkening opened in the first third of a zone.** A 24 dB/oct low-pass sweeping from 660 Hz to 30 kHz along
   the zone let go of the 2 kHz octave within 11 velocities: 7.8 dB per 3 velocities (Kawai E1, 28 -> 31). Opening
   along the square of the place: 5.12 dB (Kawai) and 5.19 dB (upright) at worst.
5. **Where a soft recording sits: three ways, measured.** Colour across the keyboard = how far each key's energy
   above 4 f0 is from its neighbours' (sd in dB over A0..C7, mean of velocities 24 36 48 60 75 90). (a) First
   version, against the loud layer's loudness smoothed over the keyboard: 4.46 dB (Kawai) / 4.90 dB (upright). (b)
   One place per layer, the Steinway's way: 4.17 / 4.75 dB. (c) Against the loud recording of its own key: 4.11 /
   4.64 dB. (a) was simply worse: a key that is loud because of a resonance was treated as struck harder. Between
   (b) and (c) there is nothing to hear in these numbers; the premise that a softer-struck recording is darker does
   not hold here (correlation between a soft recording's level under its key's loud one and its brightness: -0.34 ..
   +0.38 over the four soft layers). (c) is kept for the level: every recording is played at the loudness it was
   recorded at, where (b) plays a pp taken 28 dB under its forte 10 dB up.
6. **The pedal ring pulled the pitch.** First version: the whole recording through the string bank, 12 dB under the
   string. It piled up on string partials beside the note's own (the bank is in equal temperament, its upper
   partials are sharp) and outlasted soft notes: C#3 of the upright's soft layer read +16.8 cents with it, D#7 of
   the Kawai +12.1, and the ring added almost nothing between the partials (C4: -43.0 -> -38.0 dB; Steinway
   pedal-down: -22). Now the strike only, clear of the note's first four partials: the pitch of C4 moves by 0.00
   cents with the pedal, no reading is refused, and the energy between the partials is where the table above has it.
7. **Releases were out of tune with their notes.** Tuned like the note they end, the Kawai's releases sat +14.3
   cents off on average (-25.9 .. +66.5), and a staccato F#3 read -14.8 cents with its release, -7.4 without. Tuned
   by their own damped string (56 Kawai and 29 Knight releases from C3 up) and high-passed under C3: staccato pitch
   within 4.81 / 4.46 cents from C3 up.
8. **Stereo pair.** Sources: a key loses up to 3.7 (Kawai) / 3.7 (Knight) LU at the mixer's seat and 6.3 / 8.3 LU in
   mono, spread over the keys 3.4 / 3.6 LU. Rendered, with the side gain: spread 1.72 / 1.58 dB, worst mono loss
   -2.33 / -2.24 dB.
9. **Dampers measured twice.** A first reading (broadband, first 20 dB of the release recordings) gave the Kawai's
   bass 0.9 .. 1.1 s and the Knight's treble 0.7 .. 1.8 s: it measured the key's knock. In the band of the string
   (0.7 .. 6 f0): Kawai bass 0.43 s, Knight treble 0.36 .. 0.41 s, Knight bass 6.5 s. The Knight's release
   recordings in the treble carry a knock 0.3 .. 0.44 s after the key is let go; with 0.55 s of each release in use
   it came after the damped string was gone and read as a 1.9 s decay on A5. Back to the first 0.28 s: 0.63 s.
10. **Honky-tonk level.** Three out-of-tune strings at a third each: -2.2 dB on average against the piano in tune,
    -4.2 dB at worst (they add in step at the strike and out of step after). With `n ** 0.25` over the mean: -0.38
    dB on average, -2.0 .. +0.8 dB.
11. **Speed.** 30 s of dense writing: Steinway 3.9 s, Kawai 6.0 s, upright 8.3 s (the ring through the sinc
    resampler, release tails read to -96 dB). Ring by straight-line interpolation (it has nothing above 7 kHz),
    tails read to -69 dB: 2 minutes in 10.1 / 11.9 s where the Steinway takes 6.5 s (another hour on a shared
    machine, so only the ratios compare: the upright 2.1 times the Steinway before and 1.8 after; the Kawai, whose
    tails were short already, 1.5 before and after).
12. **Tried and removed: each key's hammer a little late.** With every recording cut to the same onset I expected
    chord strikes to pile up, and gave each key a fixed lateness of 0 .. 2.5 ms. Measured without the limiter on
    four 4-note chords at velocity 100: a chord peaks 6.5 dB (Kawai) / 6.4 dB (upright) over a single note with the
    onsets as cut, the Steinway 6.8 dB; with the lateness 5.8 / 8.5 dB. Nothing was piling up, and the upright got
    2.1 dB worse. Removed.

## Self-critique (I cannot hear any of it: this is measurement and how pianos work)

**Probably right.** These are real recordings of a grand and of an upright, each key within a semitone of a loud
recording (the upright's soft layer: within 3), sustain tuned within 3.3 cents, level within 5.5 dB over the
keyboard with the top the weakest part (as on the instruments). Loudness follows velocity without a step down; the
colour between recordings moves in steps of at most 5.12 / 5.19 dB per 3 velocities in any octave band. The three
pianos measure as three instruments, and the upright was not equalised: its box and its slow dampers are its own.

**Could not be judged, most important first.**

1. **Whether a darkened mf recording sounds like a soft strike.** Between the soft and the middle recording (about
   velocity 30 to 75 on the Kawai) every note is the middle recording through a low-pass of up to 36 dB/oct. The
   octave bands agree with the soft recording at the hand-over within 0.90 dB on average; what a real mp strike has
   besides (less hammer noise for its tone, a different decay of each partial) no static filter gives. On 14 treble
   keys the upright has one recording for all dynamics.
2. **The pedal ring is a wash, not a piano's.** A real pedal-down note also gets longer: strings an octave and a
   twelfth away ring on at the note's own partials. That part is left out on purpose (it pulled the pitch through an
   equal-tempered bank). The level is matched to the Steinway's pedal-down recordings by one number per key; its
   colour and decay are a model with assumed decay times. Half-pedalling and a pedal held across notes do not exist.
3. **Moving the first partial of 16 upright bass recordings** changes what was recorded. On eleven of them it is 6
   .. 28 dB under the strongest partial, but it is the strongest on the three A2 recordings and within 5 dB of it on
   two of F2. Tuned by the partials the notes should sound right either way; whether the moved partial is heard as
   "cleaner than this piano was" I cannot say.
4. **The noise low-pass and the bass release high-pass** remove what a meter says is only noise or only the damped
   string again. If the Knight's soft layer had audible air above 3 kHz, or the bass dampers an audible thump under
   250 Hz, they are gone.
5. **Honky-tonk is copies of one recording**, not strings: the recording already holds the unison in tune, so each
   out-of-tune "string" is the whole unison. The beating measures right (width 2.0 -> 4.7 -> 8.8 cents for honky 0 /
   1 / 2); the strike is 2.4 dB hotter and the sustain thinner than three true strings. No tack sound.
6. **Staccato pitch cannot be read the contract's way on these recordings.** Under C3 a 0.6 s window does not
   resolve the first partial (off by up to 45 cents here, and by 28 on the raw recordings with the key held); above,
   `measure_f0` flips between two unison strings (worst -8.0 / -5.5 cents). The test reads partials 2..4 below C3
   and the centre of the strings above, and says so in its rows. Sustain is read the contract's way.
7. **Top octave**: up to 4.3 dB (Kawai) and 5.2 dB (upright) under the rest at velocity 96 (peak-capped, as on the
   Steinway), and the upright's C8 is a B7.
8. **One take per note.** Strike variation is the Steinway chain's (phase, two gentle EQ peaks, level): repeated
   notes differ in waveform (correlation 0.37 / 0.47) and keep their partial balance within 0.43 / 0.54 dB.
9. **The limiter** takes 7.1 dB (Kawai) and 8.0 dB (upright) from ten notes at velocity 127 (Steinway 6.4 dB), and
   up to 0.8 dB from a 4-note chord at velocity 100 on 3 (Kawai) and 1 (upright) of 12 seeds, where the Steinway's
   never moves: the strike variation shifts a note's peak more on these recordings.

## For the lead

* **Seats (not judged by ear; from the stereo measurements).** `piano_kawai`: the contract's piano seat, pan -0.30,
  width 0.7, send -12 dB; it is recorded from the player's seat (bass 1.6 dB to the left, the octaves above A4 5 dB
  to the right) and is 5 .. 18 dB darker than the Steinway above 1.4 kHz: where both grands play, give it the seat
  and move `piano_concert` to +0.25. `piano_upright`: pan -0.35, width 0.45, send -14 dB (a small instrument close
  by; the pair has no left-to-right keyboard layout, L-R within 1.4 dB in every register); for a saloon honky-tonk
  width 0.35, send -17 dB. Both: stem `keys`, visual kind `piano`. At the contract's seat a key loses up to 2.1 dB
  (Kawai) / 1.7 dB (upright), spread over the keys 1.72 / 1.58 dB.
* **Not done here** (yours after merging): `music/tools/dynamic_tables.json`, `music/perform/instruments.json`,
  `music/perform/response.json`, `CREDITS.md` (new: the Knight upright was sampled by Simon Dalzell of Ivy Audio;
  VSCO 2 CE's `Keys/Upright Piano/Info.txt` encourages credit to him and to Versilian Studios; both libraries are
  CC0 and already pinned).
* **Cache.** `music/.cache/piano/kawai_*.npy` and `upright_*.npy` (573 files, 1.27 GB) were built in the main
  checkout's cache by this session. Their names hash `piano_cache.py` and `core/resample.py`; calibration removes
  stale ones. The Steinway's files (version tag `p3`) were not touched. `python
  music/instruments/piano/piano_calib2.py` rebuilds everything in about 10 minutes (2 processes).
* `describe()` of the two new ids has one extra key, `params`.
* `python music/vo.py test piano`: 396 rows, about 180 s for the four ids on a loaded machine (the two Steinway ids'
  186 rows are the first third of it). The new ids' staccato pitch rows are their own, not the battery's
  (Self-critique 6).
* `make_audition.py` with no arguments renders all four ids; the Steinway's `v5` pictures were not re-rendered.

## Files

`instrument.py` (the four instruments; `ModelPiano` is the newer pianos' class), `piano_dsp.py` (filters,
limiter), `piano_metrics.py` (piano measurements), `test_piano.py`, `make_audition.py`, `test_results.json`,
`audition/`. The Steinway: `piano_lib.py` (inventory, partial fit, cache), `piano_calib.py`, `calibration.json`.
The newer pianos: `piano_models.py` (what is in the sets), `piano_cache.py` (their cache and the pedal ring),
`piano_calib2.py`, `calibration_kawai.json`, `calibration_upright.json`. Scratch scripts in `_work/` (git-ignored).
