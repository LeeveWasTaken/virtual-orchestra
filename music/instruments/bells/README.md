# bells: celesta, glockenspiel, music box, coins

The slot-machine bells and coin shimmer of GRAVELUCK: a subtle, musical hint of a payout woven into the
orchestra. The leitmotif's head cell **D A Bb A**, played high and quietly, is the "coin motif" (every audition
plays it, in the 6th and 7th octaves); `coins` adds mark-tree, coin and bell-tree shimmer on accents and
section changes. Everything sits in D minor at A4 = 440 Hz.

```
python music/instruments/bells/test_bells.py          # 202 checks, exit 0 = pass (~50-70 s, 1 process)
python music/instruments/bells/make_audition.py       # audition/<id>_v<N>.wav/_dry.wav/.png/.json
python music/instruments/bells/bells_calibrate.py     # re-measure calibration.json (only after model changes)
```

| id | articulations | sounding range | polyphony | tail | source |
| --- | --- | --- | --- | --- | --- |
| `celesta` | `sustain`, `staccato`, `hit` | C4-C8 (60-108) | 8 | 3.5 s | procedural (our own code) |
| `glockenspiel` | `sustain`, `hit` | G5-C8 (79-108) | 4 | 7.0 s | VCSL samples (CC0) |
| `music_box` | `hit` | C5-C8 (72-108) | 6 | 3.5 s | procedural (our own code) |
| `coins` | `hit` (key map 60-63, `unpitched`) | keys 60-63 | 6 | 8.0 s | VCSL + VSCO 2 CE samples (CC0) and procedural |

All four: velocity 1-127 changes level **and** timbre; `expr` is ignored (struck/plucked sounds cannot swell);
same `(notes, seed)` -> identical output; output dry, centred, with its natural stereo image.

## Articulations and params

**celesta** (a keyboard: every note is struck by a felt hammer)
* `sustain`: the damper falls at note-off (the bar dies within ~0.25-0.45 s). Write the length you want to hear.
* `staccato`: the damper falls after `min(duration, 0.14 s)`.
* `hit`: damper up (sustain pedal): the bar rings out its natural decay (T60 3.3 s at C4 ... 0.9 s at C8),
  duration ignored. `params.pedal = true` does the same on a `sustain` note.
* Re-striking a key that still sounds: its damper touches the bar at the new stroke (pedal notes superpose).
* `params.brightness` (-1..1): softer/harder hammer felt. `params.detune` (cents).
* No `legato`: a struck keyboard cannot slur; overlapping `sustain` notes are keyboard legato.

**glockenspiel**
* `sustain`: the player damps the bar with the hand at note-off (0.22 s release).
* `hit`: let ring (up to 6.3 s, the sample's natural decay, then a 0.6 s fade).

**music_box**: `hit` only (a pin plucks a tine; the tine rings out, duration ignored). Re-plucking a tine that
still rings damps it 12 ms before the pin arrives. Option `jitter_ms` (default 1.5: sd of the cylinder's timing
wander, clipped at +-4 ms; `MusicBox(jitter_ms=0)` for a perfect cylinder). `params.detune` (cents).

**coins** key map (CONTRACT section 4), articulation `hit`:

| key | sound | source |
| --- | --- | --- |
| 60 | mark tree sweep **down** | VCSL `Idiophones/Struck Idiophones/Mark Trees/Legacy/windchimes_desc1`, `_slowDesc1` |
| 61 | mark tree sweep **up** | VCSL `.../Mark Trees/Legacy/windchimes_fastAsc1`, `_asc1`, `_slowAsc1` |
| 62 | a few coins on stone, tuned | procedural: 2-5 small coins (more at higher velocity), each a free thin disc (modes 1 : 1.73 : 2.33 : 3.91 : 4.11 : 6.30) whose main mode is tuned to A7/D8/E8/F8/A8, bouncing 2-4 times |
| 63 | bell tree stroke | VCSL `.../Bell Tree/Stroke/BellTree_Stroke_{1,3,4,6,10}_Mid` + VSCO 2 CE `Percussion/BellTree_Stroke4_v1_Sum` (a take not in VCSL) |

* Sweeps (60, 61, 63): **duration selects the take** whose sweep (time to its loudest moment) best matches it,
  rotating between similar takes. If every take is > 1.4 x longer than the event, a **partial sweep** is
  played (the take starts part-way, as a player brushing fewer rods) so the loudest moment lands on the event
  end. Takes: down 2.45 / 4.65 s; up 0.35 / 1.4 / 4.6 s; bell tree 0.25-1.55 s.
* `params.align = "end"`: shift the take so its loudest moment lands on the event end (a shimmer *into* a
  downbeat; it may start before the event's sweep would). Default `"start"`.
* `params.pitches` (key 62): one coin per MIDI pitch, in order of impact, e.g. `[98, 105, 106, 105]` = the head
  cell as a quick coin flourish, or `[98]` for one coin. Default: random coins from the D-minor set.
* Velocity: level (16-20 dB from 30 to 120) and brightness (high shelf -10 dB x (1 - v/127) at 5 kHz; for 62
  also the number of coins and the hardness of the impacts).

## Levels, calibration and one argued exception

`calibration.json` (written by `bells_calibrate.py`, renders made **without** the limiter):
`celesta_gain_db` / `music_box_gain_db` (per pitch, mean of 3 strike seeds, to -20 LUFS M-max at vel 96, 2 s);
`glockenspiel.samples` (per sample: measured f0 -> root, alignment shift to the medium take, loudness),
`glockenspiel.pairs` (layer correlation per bar), `glockenspiel_pitch_trim_db`; `coins_samples` (loudness,
sweep length), `coins_key_trim_db`.

**Exception (headroom of dense fff chords).** A decaying struck tone measured by 400 ms momentary loudness needs
a high peak (crest 6.5-10 dB) and 8 harmonically related notes struck at once add almost coherently (+15 dB).
With the -20 LUFS reference, the battery's 8-note vel-127 celesta chord peaks at about +2 dBFS, and the 4-note
fff glockenspiel chord (hard-mallet transients) likewise. Lowering the reference would break the contract
for every single note, so each instrument ends in a **transparent look-ahead safety limiter**
(`bells_common.safety_limiter`, stereo-linked, 4 ms look-ahead, 100 ms release, ceiling -1.3 dBFS, -1.8 dBFS on
the glockenspiel for inter-sample overs, soft knee 1 dB). It is idle for single notes at vel 127 and for 4-note
vel-100 celesta chords (tested: 0.00 dB), and acts 4.6 dB on the 8-note fff celesta chord, 4.2 dB on the 4-note
fff glock chord, 0.04 dB in the whole celesta audition. The standard battery runs unmodified (no skips).

## Measurements (test_results.json, current versions)

| | celesta v4 | glockenspiel v2 | music_box v2 | coins v2 |
| --- | --- | --- | --- | --- |
| pitch, worst of every semitone | 0.21 c (G#4) | 0.10 c (D#7) | 0.12 c (C5) | coins tuned to +-0.04 c |
| reference level vel 96 (LUFS M-max) | -20.59 | -20.01 | -20.01 | -20.3 (keys 60/63), -19.4 (62) |
| loudness spread across the range | 0.93 dB | 0.60 dB | 0.05 dB | 0.2 dB (keys 60-63: -20.4..-19.4) |
| dynamic range vel 30 -> 120 | 15.6 dB | 14.9 dB | 13.9 dB | 15.9-20.4 dB per key |
| brightness vel 30 -> 120 (centroid) | 1047 -> 1157 Hz (C6, first 0.25 s) | 2782 -> 7604 Hz | 1498 -> 1793 Hz | x1.07-1.27 per key |
| peak, single note vel 127 | -10.9 dBFS | -6.8 dBFS | -7.8 dBFS | -5.7..-8.2 dBFS |
| peak / true peak, max-polyphony fff chord | -1.30 / -1.14 (limiter 4.6 dB) | -1.80 / -1.14 (4.2 dB) | -1.30 / -1.29 | -3.65 / -3.22 |
| clicks (note-off / junctions / audition scan) | 0.28 dB / 0 / 0 | -0.16 dB / 0 / 0 | n/a / 0 / 0 | 0 at buffer ends; 1 natural bell clink in the audition |
| release | damper: -80..-131 dB after 0.5 s | 0.22 s hand damping | tines ring out, end < -170 dBFS | all tails end < -200 dBFS |
| natural decay (T60) | C4 3.34, C5 2.43, C6 1.77, C7 1.20, C8 0.93 s | sample (5-7 s low, ~2.5 s at C8) | 1.7 s at F#6 | samples |
| stereo L/R correlation (200 Hz-16 kHz) / side-mid | 0.88 / -11.7 dB | 0.91 / -13.0 dB (recording) | 0.93 / -14.1 dB | 0.13 (wide recordings) |
| render: 120 s dense part-writing | 1536 notes in 3-6 s | 768 notes in 1.6-2.4 s | 1152 notes in 13.5 s | - |

Other celesta articulations at vel 96 (C6): `hit` -20.7, `staccato` -22.1 LUFS M-max (a 0.14 s note).

## Sources and licences

* **celesta, music_box, coins key 62**: procedural, our own code (`bells_celesta.py`, `bells_musicbox.py`,
  `bells_coins.coin_cluster`, `bells_common.py`). No samples.
* **glockenspiel**: VCSL (Versilian Community Sample Library), `Idiophones/Struck Idiophones/Glockenspiel/`
  `glock_{soft,medium,loud}_{G4,C5,G5,C6,G6,C7}_0N.wav` (file names are one octave low: `C5` sounds C6). CC0 1.0.
  The VSCO 2 CE `Percussion/Glock/glock_medium_*` files are byte-identical to the VCSL medium layer; the single
  `glock_loud_G#6` has no partner takes on its bar and is not used.
* **coins keys 60, 61, 63**: VCSL `Idiophones/Struck Idiophones/Mark Trees/Legacy/` and `.../Bell Tree/Stroke/`
  (CC0 1.0); VSCO 2 CE `Percussion/BellTree_Stroke4_v1_Sum.wav` (CC0 1.0). Libraries are resolved with
  `core.paths.library()`; no other material is used.

## How the models work (short)

**celesta** (`bells_celesta.py`): per note a modal bank (`bells_common.modal_bank`, numba): fundamental + its
coupled bar/resonator partner (0.3-1.2 Hz slow beat, -14 dB), a weak 2nd harmonic that grows with amplitude
(nonlinear radiation, -34 dB at pp -> -20 dB at ff), free-free bar modes 2.88 / 3.9 (torsional) / 5.55 / 8.9 /
13.3 x f1 with per-bar fixed deviations (`bar_rng`), upper modes decaying as T60 x ratio^-0.9. Felt hammer:
contact low-pass `fc = 600 Hz x 2^(3.6 v/127)` plus a velocity-dependent tilt, attack ramp 0.6-2.2 ms, a 1-3 ms
band-limited felt noise and a wooden action "tock" (165 + 400 Hz, 4-8 ms). Resonator bloom: 65 % of the
fundamental is radiated by the box and builds up with tau = Q/(pi f), Q = 16. Damper: decay rate fades in over
12 ms (no click), T60 0.42 s (C4) .. 0.23 s (C8), plus a tiny felt thud. Stereo: bars low-left/high-right
(+-0.18), per-mode microphone level/phase differences (strong modes kept near-coherent for mono), four sparse
cabinet/floor reflections per channel. Per strike: hammer hardness +-5 %, strike-position +-1.2 dB on upper
modes, random phases, level +-0.3 dB (no two strokes identical).

**glockenspiel** (`bells_glock.py`): Sampler zones per bar and layer; each sample high-passed at 0.7 x its bar's
fundamental, onset-trimmed, soft/loud takes aligned to the medium take (cross-correlation within +-0.6 period);
velocity crossfades linearly between the two neighbouring layers of the same bar, normalised by the measured
layer correlation `rho` (constant power); curved velocity-level law; round robin between the nearest and the
second-nearest bar (always within 5.5 semitones); chord notes spread 0-4 ms (mallet asynchrony); per-stroke
level +-0.4 dB.

**music_box** (`bells_musicbox.py`): cantilever tine modes 1 / 6.27-8.5 / 17.5-21.5 x f1 (lead-weighted bass
tines), 2nd/3rd harmonics (comb-base nonlinearity), a partner beat, displacement-release onset (0.12 ms ramp),
pin tick (2.5-9 kHz, 0.6 ms), pin scrape 8 ms before the pluck (-44 dB), damper wire on re-pluck, cylinder timing
wander, box EQ (300 Hz HP, +3 dB at 820 Hz, +2 dB at 2.3 kHz), lid/table reflections. Per-tine fixed character:
decay +-15 %, upper-mode levels, beat rate.

## Iterations (before -> after, measured)

### celesta (4 versions; audition/celesta_v1..v4)
* **v1** (first model). Battery passed, but: velocity barely changed timbre (centroid vel120/vel30 at C6 =
  **1.04**); the safety limiter acted on an ordinary 4-note vel-100 chord (**0.92 dB**); the calibration had
  been measured on uncalibrated renders that already went through the limiter (reference landed at -19.25).
* **v2**: calibration renders without the limiter; 2nd harmonic grows with amplitude; bar mode 2 base -9 -> -7
  dB; limiter ceiling -2.0 -> -1.3 dBFS with a 1 dB knee. Centroid ratio **1.04 -> 1.09**; limiter on the
  4-note vel-100 chord **0.92 -> 0.00 dB**; loudness spread 1.18 -> 0.58 dB.
* **v3** (weakest point: an almost mono image and a low "wash"). Measured against real stereo recordings of
  mallet instruments in VCSL (glockenspiel, vibraphone: L/R correlation 0.73-0.90, side/mid -8..-13 dB): per-mode
  microphone level/phase differences + cabinet/floor reflections. L/R correlation **0.993 -> 0.881**,
  side/mid **-23.8 -> -11.7 dB**. Action thump 95/230 Hz 8-18 ms -> 165/400 Hz 4-8 ms, -4 dB: audition "low"
  band (60-250 Hz) **-36.3 -> -40.5 dB**, "sub" -47.1 -> -52.4 dB. Two side effects were measured and fixed
  inside v3: in-phase reflections raised the chord crest by 0.75 dB (reflection gains cut 40 %), and a large
  phase spread on bar mode 2 cancelled brightness in mono (centroid ratio fell to 1.05; strongest modes kept
  near-coherent -> **1.10**).
* **v4** (weakest point: the attack envelope). The soft-mallet vibraphone in VCSL (bars over tuned
  resonators) reaches its maximum 26-156 ms after the strike; v3 peaked at 2-4 ms with one exponential.
  Resonator bloom (box Q 16, 65 % of the fundamental): time to peak D4 **22 -> 44 ms**, D6 **4 -> 12 ms**, D7 6 ms;
  decay at D4 early/late -20/-21 -> **-19/-21 dB/s** (the beginning of a two-stage decay); crest (peak minus
  M-max) at D4 10.2 -> 9.4 dB, D5 7.3 -> 6.9 dB; 8-note fff chord peak relative to the reference loudness
  25.7 -> 24.5 dB; limiter activity over the whole audition **0.78 -> 0.04 dB**.

### glockenspiel (audition/glockenspiel_v1, v2)
* During v1: the loud layer has no G7 (only an orphan G#7), so crossfades near the top mixed two different
  bars whose identical fundamentals interfered at random phase; per-pitch level trims jumped 2.6-7.1 dB. Fixed
  by crossfading only within one bar (G#7 dropped), aligning takes, and normalising by the measured layer
  correlation: trims **2.6-3.8 dB**, velocity -> level monotonic (vel 20..116: -33.2 .. -16.9 LUFS). Round robin
  at D6 did not alternate (corr 1.00); with a 5.5-semitone span every pitch has two bars (corr -0.20).
* **v2** (weakest point: sympathetic ringing of low bars and rumble below the bar's own fundamental, moved to
  non-D-minor pitches by pitch shifting; visible at 300-900 Hz in v1). High-pass at 0.7 x each bar's f0:
  energy below 0.7 x f0 worst **-40.0 -> -55.1 dB** re total (typical -55..-72 dB). Limiter ceiling -1.8 dBFS:
  true peak of the fff chord -0.64 -> -1.14 dBTP.

### music_box (audition/music_box_v1, v2)
* During v1: velocity changed brightness by only x1.01; harmonics raised (-17 -> -9 dB for 2f, -13 -> -8 dB for
  the second cantilever mode) with an 18 dB pluck-sharpness range: centroid ratio **1.01 -> 1.12** (1.20 now).
* **v2** (weakest point: mono image, L/R correlation 0.996): per-mode microphone differences + lid/table
  reflections: correlation **0.996 -> 0.926**, side/mid **-26.9 -> -14.1 dB**. Voices stop at -100 dB instead of
  -120 dB: 120 s of dense 3-voice writing **23 -> 13.5 s**.

### coins (audition/coins_v1, v2)
* During v1: the calibration measured key 62 through the limiter (3 dB hot); fixed with the other instruments.
* **v2** (weakest point: a short down-sweep had only a 2.45 s take; the random coin count changed the level).
  Partial sweeps and a tighter take match: timing error mean |ln(t_peak / duration)| over keys 60/61/63 and
  durations 0.5-4.5 s **0.49 -> 0.23** (key 60 at 0.5 s: peak 1.95 s late -> on the event end); coin-cluster
  level sd over 12 seeds **0.86 -> 0.72 dB** (range 3.2 -> 2.4 dB).

## Self-critique (I cannot listen; this is reasoned from measurements, spectrograms and acoustics)

**celesta**: likely reads as "a sweet, soft, bell-like keyboard": in tune to 0.3 cents, a pure fundamental-led
tone, register-dependent decays (3.3 s -> 0.9 s), timbre that opens up with velocity, a soft bloom in the low
register, dampers that stop notes cleanly, and a plausible stereo image. In the hall, in a high quiet coin motif,
it should be convincing. Exposed and solo, it may still sound synthetic: (1) there is **no celesta recording to
compare with**; the upper-mode levels and ratios are borrowed from the library's glockenspiel bars and from bar
acoustics, the resonator Q from a reasoned guess - real celesta partial levels may differ by 5-10 dB; (2) decays
are clean sums of exponentials: no recording noise, no sympathetic ringing of other bars with the pedal down,
no case resonance beyond four reflections; (3) the bar/resonator beat is one regular slow beat; (4) the
action noise (felt, tock, damper thud) is generic filtered noise and sines, not a recorded mechanism. A
layered sampled transient (glock/vibraphone/hand chime) was **not** added: without a celesta reference it
could not be shown to help, and the glockenspiel's hard-mallet click is exactly what a felt-hammered celesta
lacks. To improve: fit the mode table to a real celesta recording if one becomes available; sympathetic
resonance of undamped bars in `hit`/pedal passages; a slight random variation of the beat; true two-stage
decay from a coupled bar-resonator model instead of the bloom term.

**glockenspiel**: real recordings, so the timbre is right; three dynamic layers, 6 bars, tuned (the library's
instrument is +8..+24 cents sharp, corrected to +-0.2 cents). Flaws: pitch shifts up to 5.5 semitones stretch
or shrink a bar's decay; only one take per bar and layer (round robin borrows the neighbouring bar); no loud
take on G7 (the loud end of G7-A#7 is the medium take, slightly darker); the recorded bars beat in the free
ring (up to 7.8 dB envelope ripple at C8 - natural, kept, reported); the 4-note fff chord needs 4.2 dB of
limiting. To improve: a second take per bar from VCSL's Tubular Glockenspiel is not suitable (different
instrument); more takes would need new recordings.

**music_box**: in tune (0.12 cents), bright and "tinkly", with tick, scrape, damper and timing wander. It is a
model of the idea of a music box rather than of a specific comb: the box EQ and harmonic levels are guesses, and
a real music box has almost no dynamics (every pin lifts the same amount) - velocity here is a design choice
(pin height / softer comb) so the composer can shape lines. No mechanism/spring/governor noise is added (it would
be a constant hiss in a 2-minute loop). It may sound a little too clean and too even.

**coins**: the mark-tree and bell-tree keys are real recordings, high-passed to remove the rooms' low noise
(mark trees > 1 kHz, bell trees > 700 Hz), normalised and duration-matched; they should sound natural, but a
long bell-tree request (> 1.6 s) cannot be stretched, and the mark tree has only 2 down / 3 up takes (repeats
are audible if used every bar). The coin clinks (62) are procedural and the least verifiable sound here: thin
disc modes with impacts, bounces, a contact tick and a stone tap; tuned to D minor so they shimmer "in key".
They are deliberately sparse and short (no rolling/spinning, no jingle). Risk: they may sound more like small
bells than like coins; keep them low in the mix and on accents.

## Files

| file | content |
| --- | --- |
| `instrument.py` | `INSTRUMENTS = {"celesta", "glockenspiel", "music_box", "coins"}` |
| `bells_common.py` | modal bank (numba), damper curve, early reflections, safety limiter, calibration I/O |
| `bells_celesta.py`, `bells_glock.py`, `bells_musicbox.py`, `bells_coins.py` | the four instruments |
| `bells_audition.py`, `make_audition.py` | audition programmes (standard sections + coin motif + let ring) |
| `bells_calibrate.py`, `calibration.json` | measurement and the measured data |
| `test_bells.py`, `test_results.json` | standard battery + 100+ instrument-specific checks |
| `audition/` | v1..v4 celesta, v1..v2 others: JSON committed, WAVs and PNGs regenerable |

Deviations from core (none edited): the glockenspiel subclasses `core.sampler.Sampler` but has its own
note loop (per-bar crossfade with correlation normalisation, cross-bar round robin, cached resampling, mallet
asynchrony); `Sampler.render_notes` resets its round-robin state per call and loop-extends samples, neither of
which suits decaying bars.
