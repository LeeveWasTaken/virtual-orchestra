# choir: procedural mixed choir (SATB)

Id `choir`. Family `choir`. **Sources: procedural, our own code** (no samples, no third-party IRs or
presets). Formant data from published tables (see "Model"), everything else written here.

```
python music/instruments/choir/test_choir.py        # 230 checks, 0 failures, ~26 s, 1 process
python music/instruments/choir/make_audition.py     # audition/choir_v4.wav (+ _dry.wav, .png, .json)
python music/instruments/choir/choir_report.py v4   # the measurement table below (_work/report_v4.json)
python music/instruments/choir/choir_calibrate.py   # re-measures calibration.json (~70 s)
```

## Ranges, articulations, params

| Articulation | Range (sounding MIDI) | What it is |
| --- | --- | --- |
| `aah` | 40..83 (E2-B5) | open vowel: a tall, slightly rounded choral "ah" (85 % a + 15 % o) |
| `ooh` | 40..83 | closed rounded vowel, sung dark |
| `mmm` | 40..79 (E2-G5) | hum, lips closed (nasal murmur); humming above G5 is not allowed |
| `legato` | 40..83 | slurred line on "ah" (or `params.vowel`) |

Parts (enforced when `params.part` is given): **B 40-64 (E2-E4), T 48-69 (C3-A4), A 53-74 (F3-D5),
S 60-83 (C4-B5)**; hum tops B 62, T 67, A 72, S 79. Without `part`, the part is chosen once for a whole
slurred phrase (every note in range, tessitura centre nearest the phrase median: B 50, T 58, A 65, S 72),
so a legato line never switches part in the middle. `max_polyphony` 8 (eight lines, e.g. SSAATTBB),
`tail` 1.6 s (the voice stops within 0.2-0.5 s; the hall in the mix provides the long tail).

`params` (all optional):

| key | values | effect |
| --- | --- | --- |
| `part` | `"S"` `"A"` `"T"` `"B"` | section; rejected if the pitch is outside the part's range |
| `vowel` | `"a" "e" "i" "o" "u" "m"` (or `"aah" "ooh" "mmm"`), or `[[t_rel_s, vowel], ...]` | vowel override / a morph inside the note (e.g. `[[0,"u"],[1.5,"u"],[3.5,"a"]]`) |
| `legato` | `True` | slur from the previous note of the same part (start within 40 ms of its end): no re-attack, 70-130 ms glide, vowel morph over 130 ms. Articulation `legato` does the same |
| `singers` | 2..12 (default 8) | singers on this line; level stays calibrated, texture thins or thickens |
| `breath` | 0..2 (default 1) | aspiration noise scale |

`expr` works as everywhere: the dynamic is `velocity/127 * expr(t)` and drives level **and** timbre
continuously (a swell brightens and opens up). Velocity 96 is the calibration point.

Level design (headroom, CONTRACT 5): below velocity 96 the amplitude follows `20*1.3*log10(d)`; above it the
amplitude even falls slightly (-1.9 dB at 127) and ff is carried by timbre (glottal source, singer's
formant, brilliance add +4..6 LUFS on their own). Reason: an 8-part ff chord of independent voices is close
to Gaussian (crest ~9 dB over its LUFS), so with -20 LUFS at velocity 96 a velocity-127 note may not be much
louder than ~-19 LUFS or the contract chord (8 notes at 127) clips. Result: 8-voice ff chord peaks
at -1.8 dBFS, velocity 30 -> 120 still spans 21.8 dB.

## Model (choir_voice.py, choir_source.py, choir_data.py)

Each note (or slurred phrase) is sung by **8 singers in 4 groups of 2**. Per singer, at a 0.67 ms control
rate, interpolated per sample in one numba kernel:

* **Glottal source**: Liljencrants-Fant (LF) flow derivative, Fant's Rd parameterisation, 4 tables
  Rd 2.3 / 1.5 / 1.0 / 0.6 (pp breathy, H1-H2 +16 dB ... ff firm, H1-H2 -1 dB). One period is computed
  analytically, Fourier-transformed, and wavetables are built with only the harmonics that stay below
  13 kHz x sqrt(2) at the table's pitch (half-octave mip levels, cross-faded): band-limited by
  construction (measured: B5 ff, harmonic/inharmonic energy above 5 kHz 98.7 dB, energy above 20 kHz
  -156 dB). All Rd tables share one phase spectrum, so the dynamic cross-fade interpolates magnitudes only.
* **Pitch**: target (legato: raised-cosine glide 70-130 ms, singers spread over ~60 ms) + static detune
  (sd 7 cents within a group, groups +-4 cents, zero mean) + scooped onset (10-32 cents from below,
  35-70 ms) + vibrato (4.8-6.0 Hz, 18-40 cents peak x part factor, delayed 0.15-0.35 s, grows over
  0.3-0.6 s, rate +-5 % and depth +-20 % wander, shallower when soft and during glides) + drift (4 cents,
  ~0.45 Hz) + jitter (2.5 cents, ~28 Hz) + a small fall in the release. Drift and jitter have zero group
  and ensemble mean at every instant: individuals wander, the choir does not.
* **Amplitude**: onset spread 20-70 ms, raised-cosine attack `0.06 + 0.40 (1-d)^1.5` s (pp ~0.29 s,
  ff ~0.06 s) with a slight bloom, singer gain +-0.8 dB, shimmer 0.35 dB, one common cut-off per section
  (release 0.2-0.45 s, exponential, exactly zero at the end).
* **Aspiration**: white noise, band-shaped (first difference, one-pole low-pass 2.5 kHz), modulated
  pitch-synchronously (strong while the glottis is open), level `0.08 + 0.30 (1-d)^1.6` (breathy when soft),
  more at onsets and in releases, almost none on the hum. It goes through the same vocal tract.
* **Vocal tract per group** (formants +-2.5..3 % per group plus slow wander, each group a different
  "throat"): F1, F2 as a cascade of two-pole resonators normalised to unity DC gain *inside* each section
  (correct low end and vowel shape); F3..F5 from the table plus two higher resonances F6, F7 as
  **parallel** band-pass resonators with alternating signs (Klatt 1980), their gains set so that with the
  modal source the peak at Fk sits A_k dB under the F1 peak; a FIR zero pair (oral anti-resonance ~1 kHz)
  only on the hum; a one-pole brilliance shelf whose HF gain follows the dynamic (-14 dB pp .. +4 dB ff);
  per-part "air" high shelf. Choir mode: F3..F7 sit 8 dB (ff) .. 18 dB (pp) under the solo-voice table,
  rounded vowels another 4-10 dB.
* **Formant data**: F1..F5, levels and bandwidths for S/A/T/B and a/e/i/o/u from the classic table in the
  Csound manual ("Formant values" appendix); singer's formant cluster in T/B, none in S (Sundberg 1987);
  choir singers use less ring than soloists (Rossing, Sundberg & Ternstrom 1986). Phonation widens F1/F2
  bandwidths (x1.4/x1.3). Louder = jaw opens (F1 +7 %). F1 is tuned just above f0 when f0 is high
  (sopranos: `F1 = (F1^4 + (1.12 f0)^4)^(1/4)`, Sundberg). Hum: nasal murmur N1 ~270 Hz, broad weak higher
  poles, anti-resonance ~950 Hz (Fujimura 1962), scaled per part. These are from published tables, typed
  from memory (no network here): treat individual numbers as approximate.
* **Stereo**: each group sits at its own place (part centre S -0.3, A +0.3, T -0.15, B +0.15, groups spread
  +-0.5) with a level and a time difference (<= 0.9 ms) like a spaced microphone pair. The mixer centres the
  choir at width 1.0.

Rendering cost: ~10 s per minute of 8 sustained voices (single thread); the test's 30 s 8-voice passage
renders in 5.3 s, so 2 minutes of dense 8-voice writing take ~20 s.

## Measurements (v4, `choir_report.py`, `test_results.json`)

| Quantity | Value | Target / note |
| --- | --- | --- |
| reference level, aah vel 96 (median of 15 pitches) | -20.9 LUFS (M max) | -20 +-2 |
| loudness spread across the range, vel 96 | aah 2.4, ooh 3.8, mmm 5.7, legato 2.4 dB | <= 6 (hum: see flaws) |
| class levels at vel 96 | aah -21.0, ooh -22.1, mmm -26.1 LUFS | a closed vowel and a hum are softer |
| dynamic range vel 30 -> 120 | 21.8 dB | >= 10 (choir 15-25) |
| peak, 8-part chord at vel 127 / single note vel 127 | -1.8 dBFS (TP -1.8) / -11.1 dBFS | < -1 / <= -3 |
| pitch, battery YIN mean through vibrato (40 probes) | worst 4.03 cents | +-5 |
| pitch, ensemble without vibrato (power centroid H1-3) | worst 3.83 cents | +-5 |
| pitch, one singer with vibrato (time-mean of Hilbert f0) | worst 0.18 cents | +-5 |
| pitch, core spectral-peak `measure_f0` (info only) | worst 22.7 cents | invalid for vibrato ensembles |
| vibrato of one singer (5 notes B..S) | 4.7-5.6 Hz, 18-47 cents peak, delayed | 4.5-6.5 Hz, 15-60 cents |
| alpha ratio (1-5 kHz re <1 kHz) pp / mf / ff | T -31.7 / -21.4 / -15.1, A -17.1 / -14.2 / -7.9 dB | timbre, not only level |
| singer's formant (LTAS peak 2.2-3.6 kHz re max) pp / mf / ff | T -42 / -30 / -27, A -50 / -42 / -31 dB | moderate (choir), grows with effort |
| "ooh" vs "aah" alpha ratio, mf | T -16.5, A -28.5 dB | rounded vowel is dark |
| HNR 2-5 kHz, one singer, pp / mf / ff | 9.3 / 23.5 / 35.4 dB | pp breathy, ff clear |
| F1/F2 (LPC on the noise-excited tract) vs design | all 16 within 12 % (e.g. B a 608/995 for 608/1040) | |
| LTAS 3.15-12.5 kHz vs target, rms error ("aah" mf) | B 4.6, T 3.0, A 4.5, S 6.7 dB | targets in choir_report.py |
| inter-channel correlation (SATB chord) | 0.31 (100-500 Hz 0.61, 0.5-2 kHz 0.22, 2-8 kHz 0.00) | wide; mono loss -1.8 dB |
| legato: glide 10-90 % / level dip at the junction | 60 ms / mean 3.1 dB (max 5.2) | no re-attack |
| attack to -3 dB, aah vel 40 / 80 / 120 | 292 / 150 / 68 ms | soft entries bloom |
| release t60 (vel 100) | 0.33 s, no re-swell (core 50 ms envelope: 0.0 dB) | tail fits in 1.6 s |
| sustain envelope fluctuation (choral beating), sd 10 ms / 50 ms | aah D3 1.8/1.5, aah G4 3.8/2.5, ooh C5 4.7/3.2, mmm C4 5.0/4.3 dB | see flaws |
| clicks in a 30 s 8-voice passage / DC | 0 / 4.5e-12 | |
| repeated identical note, correlation of the two renders | 0.04 | not a copy |

### Test exceptions (explicit, argued)

* **Pitch**: the battery runs with `pitch_method="yin"` (the lead's core update: mean pitch through
  vibrato). Before that update I measured pitch my own way, and both of my measures stay in the test as
  extra checks: the default spectral-peak method lands on vibrato sidebands or on one detuned singer (up to
  35 cents off, although every singer's f0 trajectory is exactly in tune: one singer's time-mean is within
  0.2 cents). Honest caveat: the YIN mean of an 8-voice ensemble is power-weighted and moved by the
  beating; over three seeds its worst probe was 4.0 / 7.1 / 3.1 cents (rms over all probes ~2 cents). The
  battery's seed passes with 1 cent of margin; a different seed would not always pass.
* **Release**: the battery's release check now uses 50 ms windows (core update) and passes (0.0 dB).
  Extra checks: three pitches per articulation, ensemble on 50 ms windows and one singer on 10 ms windows
  (0.0 dB). On 10 ms windows the *ensemble* rises up to 5-11 dB in the tail: that is the choral beating of
  the sustain (8 unison voices, frozen-phase partial sums), not a re-swell of the release itself.
* **Legato dip**: averaged over 4 renders (< 4 dB, measured 3.1); a single render also carries the beating.

## Iterations (each: weakest measured point, fix, before -> after)

Before v1 (development, caught by measurement before any audition was rendered):

* LF tables cross-faded with their own phases: harmonics of neighbouring dynamic levels cancelled, loudness
  jumped non-monotonically with velocity (vel 80 -> 92: -1.1 dB). Common phase spectrum -> monotonic
  (+3 dB per 12 velocity steps).
* A pure five-pole all-pole cascade (normalised at the end) lost 50-90 dB above 4 kHz (bass "aah": -80 dB
  at 5 kHz, -137 dB at 12.5 kHz re the LTAS max) and its +130 dB internal state turned every coefficient
  update into a broadband error floor (~-115 dB) that dominated everything above 5 kHz. Fixed by unity-DC
  gain inside each section, per-sample coefficient interpolation (error floor gone: 10 kHz band
  -115 -> -153 dB) and the hybrid cascade (F1, F2) + parallel (F3..F7) tract; a +70 dB EQ fit was tried
  and rejected.
* Staggered per-singer releases made 40 % of the tails re-swell by up to 15 dB on 10 ms windows (a singer
  cancelling another faded out first). One common cut-off per section (release 0.2-0.45 s): what remains on
  10 ms windows is the sustain's beating; on 50 ms windows the worst rise is now 0-2.6 dB.
* The power-weighted pitch of the no-vibrato ensemble was pulled by whichever group's formants favoured
  its detune: detune and drift made zero-mean inside every group (worst 6.3 -> 4.3 cents; 3.8 in v4).

| Version | Weakest measured point | Fix | Before -> after |
| --- | --- | --- | --- |
| v1 | baseline, all 186 checks pass | - | LTAS rms error B 5.3, T 5.9, A 9.9, S 10.2 dB; legato glide 35 ms; pp attack 165 ms |
| v2 | legato glide 10-90 % only 35 ms (brief: 50-100 ms): a slur that almost re-articulates | glide 50-100 -> 70-130 ms per singer, timing spread -10..30 -> -20..40 ms; removed a 0.5 dB artificial dip | glide 35 -> 60 ms; level dip mean 1.7 -> 2.5 dB (harmonics leave the formants for longer; still < 4 dB, no re-attack) |
| v3 | female long-term spectrum: alto 4-5 kHz hole (-17 dB), top octave of S/A 10-23 dB under target | alto F4/F5 floors (F3 -6 / -16 dB), F6/F7 re-referenced, per-part air shelf (B +5 @7.5k, T +8 @8k, A +8 @11k, S +14 @10k) | LTAS rms error B 5.3 -> 4.6, T 5.9 -> 3.0, A 9.9 -> 4.5, S 10.2 -> 6.7 dB |
| v4 | soft entries too quick for a choral pp bloom (aah vel 40 at -3 dB after 165 ms) | attack `0.07+0.22(1-d)^1.3` -> `0.06+0.40(1-d)^1.5` | -3 dB at vel 40/80/120: 165/145/84 -> 292/150/68 ms |

Auditions: `audition/choir_v1..v4.png/.json` (v2 and v3 were re-rendered from the final code with their
parameters restored, `_work/render_versions.py`; v1 is the original render). Content: scale (aah), D-minor
chord in 8 parts, pp -> ff crescendo, the leitmotif legato, then "ooh" swelling from pp (the intro), an
ooh -> aah morph on a crescendo, Dm - Bb - Gm - A - Dm slurred in all four parts, the 8-part ff climax with
sopranos on A5, and the hummed resolution.

## Self-critique: how real is it likely to sound?

I cannot listen; this is reasoned from the measurements, the spectrograms and what is known about choral
sound. My estimate: **a convincing "distant choir pad" behind an orchestra and a hall; not a convincing
exposed choir**. It is clearly better than a synth vocal pad (moving formants per singer, real vibrato and
scatter, breath, timbre that changes with effort, dark "ooh", nasal hum), but a trained ear will hear it as
synthetic when it is solo and dry. Why:

1. **The consonant-free, text-free vowel is the biggest tell**, and choir libraries hide it with real
   breaths, onset consonants and syllables. Here every entry is a scooped vowel; the only "breath" is the
   aspiration inside the vowel.
2. **Formant synthesis has a characteristic smoothness**: the excitation is a perfect LF pulse train with
   tiny jitter; real glottal pulses vary in shape cycle to cycle, have subharmonics and register effects.
   The HF band (5-12 kHz) is shaped by two broad resonances and a shelf fitted to my own target curve, not
   to measured choir spectra: that region probably sounds "smooth/airless" or slightly hissy.
3. **Choral beating may be too strong or too slow**: 8 tightly tuned singers per line (scatter sd ~8 cents)
   give 0.5-2 Hz beating; on hum and high notes the dry envelope fluctuates sd 3-4 dB (50 ms). Real choirs
   beat too (Ternstrom's choral effect), and the hall smooths it, but dry this may read as wobble. More
   scatter (sd ~10 cents, closer to measured choir pitch scatter) reduced the hum's wobble (envelope sd
   3.9 -> 3.4 dB, note-to-note level sd 1.6 -> 1.1 dB) but moved the battery's worst YIN pitch probe from
   4.0 to 5.0 cents (a fail), so I kept the tighter tuning.
4. **Hum**: H1-dominated, so note-to-note loudness varies sd ~1.5 dB (spread 5.7 dB of 6 allowed) and it
   beats most. Probably the least realistic articulation alone; fine under strings.
5. **Ensemble size**: 4 vocal tracts per line (8 singers) is a chamber-choir section; the climax with 8
   lines is 64 singers but still only 32 distinct "throats".
6. Legato slurs dip ~3 dB as harmonics travel between formants: physically right, but slightly more than a
   well-trained choir would allow.

What to improve next: a real breath/consonant layer (inhaled breath before phrases, "h"/"d"/"n" onsets,
syllables "Ah-men", "Lux"); cycle-to-cycle variation of the pulse shape (Rd jitter) and occasional
subharmonics; measured choir LTAS targets instead of my estimates; 6 groups per line for long held chords
(+50 % cost); per-singer formants instead of per pair; a smarter pitch scatter that is wider but
power-balanced so the ensemble pitch measure stays inside +-5 cents.

## Files

`instrument.py` (the `Choir` instrument, phrases/legato linking, parts, calibration), `choir_voice.py`
(singer model and numba kernel), `choir_source.py` (LF source tables), `choir_data.py` (formant tables,
parts, seating, tuned constants), `choir_analysis.py` (pitch, vibrato, LPC, LTAS, HNR, ICC measures),
`choir_calibrate.py` -> `calibration.json` (per articulation class, part and semitone, 4 seeds),
`choir_report.py` (README measurements), `test_choir.py` -> `test_results.json`, `make_audition.py`.
Nothing in `core/` was changed or copied.
