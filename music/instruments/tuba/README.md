# Tuba (`tuba`): one player

A sample-based solo tuba built on the VSCO 2 CE tuba recordings (CC0), with our own calibration, pitch-drift
flattening, loop and legato engine, dynamic-timbre processing and headroom management.

```python
from core.registry import create
tuba = create("tuba")
audio = tuba.render([NoteEvent(26, 0.0, 5.0, 110, "sustain")])     # the low D pedal
```

Run: `python music/instruments/tuba/test_tuba.py` (about 50 s, one process; writes `test_results.json`),
`python music/instruments/tuba/make_audition.py [tag]`, and `python music/instruments/tuba/tuba_calib.py` to
rebuild `calibration.json` (about 30 s; only needed if the library or the measurement code changes).

## Articulations, ranges, behaviour

| Articulation | Range (sounding MIDI) | What it is |
| --- | --- | --- |
| `sustain` | 26-65 (D1-F4) | held note, natural tongued attack, 3 recorded dynamic layers Bb1-Bb3 |
| `legato` | 26-65 | slur: a note starting within 40 ms of the previous end has no re-articulation. The old note glides 35 % of the interval (max 1.5 st) toward the new pitch and fades out over 60 ms. The new note enters past its own attack and glides in from the old pitch over 60 ms |
| `staccato` | 26-65 | short tongued note, 2 layers x up to 4 round robins per recorded root. A written duration shorter than the recorded note body shortens it (16th < 8th). D1-A#1 (26-30) are gated sustain attacks, because no staccato takes exist below Bb1 |
| `marcato` | 26-65 | accent: the staccato attack (+2.5 dB) crossfades at 75-145 ms into the sustained body. D1-A#1 use an envelope accent on the sustain |

* `max_polyphony = 1`, `tail = 1.1 s`. One player: a new note stops the previous one (its release shortens
  to about 0.15 s once the next note starts). **Deviation from the base check, on purpose:** `problems()`
  treats overlaps up to 50 ms as connections and cuts the earlier note, so humanised lines (core.events.humanize
  moves starts by up to ±16 ms) stay valid. Real two-note overlaps are still rejected.
* Dynamics: `d(t) = velocity/127 * expr(t)` (expr supports swells/crescendos on held notes). Level is
  `-29.5 (1-d)^1.26` dB: vel 30 is -21 dB, vel 64 -12 dB, vel 96 -5 dB, vel 127 0 dB.
  Timbre: between the recorded layers, a narrowed equal-power crossfade (the middle 50 % of each gap, so most
  velocities sound one recording). Outside the recorded span, a dynamic EQ: darker below the softest layer,
  brighter plus a band-limited exciter above the loudest. Its curves were fitted to the measured layer-to-layer
  spectra (see v1 notes).
* `params`: `legato: true` is the same as articulation `legato` (contract). No other params.
* Pitch: A4 = 440, equal temperament. Microtonal pitches work (all reading is fractional-step sinc).

## Sources and licence

* Library `vsco2ce` (VS Chamber Orchestra 2 Community Edition, Versilian Studios), **CC0 1.0**, resolved
  with `core.paths.library("vsco2ce")`.
* `TubaSus.sfz` -> `Brass/Tuba/sus/` (23 takes, "Mid" mic): 3 layers (v1/v2/v3) at Bb1, Eb2, F2, Bb2, D3, F3,
  Bb3; a single take at F1 (pedal) and at D4.
* `TubaStac.sfz` -> `Brass/Tuba/stac/` (64 takes, "Sum" mics): 2 layers x 4 round robins at Bb1, Eb2, F2, Bb2,
  D3, F3, Bb3, D4. 57 are used; 7 have no clear pitch (estimators disagree > 14 c, or the reading moves
  > 4 c across shifts). Example: `A#0_v2_rr3` sounds ~1 semitone flat.
* `Tuba-KS.sfz` holds the same regions with keyswitches and is not used.
* The SFZ keys are trusted (file names are one octave low: `Tuba3_sus_A#0` sounds Bb1 = key 34). Every root
  was then measured (`calibration.json`).
* Everything else (calibration, DSP, synthesis of missing dynamics) is our own code.

## Key map (sustain / legato / marcato body)

| Keys | Takes (layer position on the d axis) |
| --- | --- |
| 26-31 D1-G1 | F1 pedal take (0.62, synthetic darkening below) + Bb1 ff take shifted down 3-8 st as the ff layer (1.0) |
| 32-36 | Bb1 v1/v2/v3 (0.20 / 0.52 / 0.88) |
| 37-39 | Eb2 v1/v2/v3 |
| 40-43 | F2 v1/v2/v3 |
| 44-47 | Bb2 v1/v2/v3 |
| 48-51 | D3 v1/v2/v3 |
| 52-55 | F3 v1/v2/v3 |
| 56-59 | Bb3 v1/v2/v3 |
| 60-65 C4-F4 | D4 single take (0.55) with synthetic dynamics both ways |

Staccato: Bb1 serves 31-36, then the same groups as above (D4 serves 60-65), with layers at 0.30 / 0.80.
A pitch repeated within 2 s alternates between its own root and the nearest other 3-layer root (≤ 5 st away),
plus per-note detune ±1.5 c, level ±0.4 dB and a 0-4 ms start offset. Repeated D2 quarters correlate at
0.16 (identical notes would be 1.0).

## How it works (files)

* `tuba_calib.py` -> `calibration.json`. Per take it stores:
  * onset; the end of the sustain; the slow pitch drift (sustain takes: autocorrelation period track, 0.3 s
    windows, 25 ms hop);
  * the tuning, measured on the **drift-flattened** take: measure_f0 (fundamental), and the midpoint with the
    waveform period where the two differ by more than 2 c (the weak-fundamental pedal take);
  * a phase-aligned loop region chosen on the flattened take (best seam correlation and level match, 1.2-4 s),
    the legato skip, LUFS, peak, centroid, h1 level;
  * staccato only: the note-body end, and a tuning taken as the mean of renders at **every shift of the take's
    key range** (gated as the instrument gates it).
* `tuba_dsp.py`:
  * variable-step windowed-sinc reader (core.resample's kernel, imported read-only as `_TABLE/_ZC/_RES`; per-sample
    step for slur glides, band-limited per sample);
  * pitch flattening; loop extension with a correlation-aware constant-power crossfade;
  * TPT state-variable EQ (bell / shelves, modulation-safe);
  * exciter: 90-1400 Hz band, envelope-normalised, tanh + quadratic/cubic shaping at 2x oversampling;
  * phase rotator: 4 allpasses at 80-640 Hz.
* `instrument.py`: `Tuba(Instrument)`. It re-implements the `core.sampler.Sampler` render loop (not subclassed)
  so it can add these per-take steps: flattened, phase-rotated, h1-reinforced takes; group-wise headroom; slur
  glides; marcato splicing; body-aware staccato gating.
* `test_tuba.py`, `make_audition.py`. Scratch analysis scripts are in `_work/` (git-ignored).

Take preparation (once per take, in memory):
1. Flatten the slow pitch drift.
2. Fundamental reinforcement: a bell at the take's own f0 (Q 2) lifts h1 to -6 dB under the strongest
   partial, at most +10 dB, only where it is lower. This applies to the pedal and Bb1 takes (sustain and
   staccato).
3. Phase rotation, if it lowers the take's peak by ≥ 1 dB.

Gains: each zone is normalised to -15 LUFS (momentary max) at d = 1, so vel 96 is -20 LUFS. Its gain is then
capped so its peak, as changed by the processing, stays ≤ -3.6 dBFS minus the 0.4 dB variation at its
loudest dynamic. All zones of a recorded root take the group's largest cut, so crossfades stay
loudness-matched. A per-note guard at -3.1 dBFS is a safety net; no test or audition needs it.

## Measurements (final, v3)

| Quantity | Value |
| --- | --- |
| Pitch, sustain/legato/marcato, battery (measure_f0 spectral), worst of 27 probes | 3.85 c (G1 marcato); YIN cross-check worst 1.49 c |
| Pitch, staccato (measure_f0 harmonic estimate, 9 pitches x 2 layers x 4 seeds) | worst 4.58 c (D1 v45) |
| Low register (D1-D2, 8 notes): fundamental estimate / waveform period | worst 3.38 c / 2.7 c; h1 is -9..-10 dB under the strongest partial at D1-C2 |
| D1 pedal, 8 s: every 1 s window (period) | max 3.4 c (the raw take sweeps -32..+48 c) |
| Reference level, sustain vel 96 (median over range) | -19.94 LUFS (M max) |
| Loudness spread vel 96, every 3 st | sustain/legato 2.01 dB (G#3 -21.6 .. D2 -19.6), staccato 3.30 dB, marcato 1.96 dB |
| vel 127 level across the range | -14.2..-15.3 LUFS (D1 included) |
| Dynamic range vel 30 -> 120 | 20.2 dB |
| Spectral centroid vel 30/64/96/127 | D1 114/156/189/241 Hz, D2 161/227/302/412, Bb2 174/237/371/471, F3 177/252/495/850, D4 310/337/364/404 |
| 300-1500 Hz share, vel 30 -> 127 | +6.4 dB (D4) to +17.6 dB (F3) |
| Band shares, D1 v64 (30-80 / 80-150 / 150-400 / 400-1500 Hz) | -6.4 / -3.3 / -6.1 / -12.3 dB; D2 v64 -5.5 / -16.4 / -2.4 / -9.4; A1 v64 -10.7 / -5.5 / -2.3 / -14.3 |
| Peaks | single note vel 127 (battery) -5.94 dBFS; worst any articulation/pitch at vel 127: -3.30 (staccato F4); 2 min dense line -3.45; true peak ff -5.04 dBTP |
| Clicks | note-off scores ≤ 0.0 dB (all articulations), legato junctions ≤ 1.7 dB (8 intervals), marcato splice 0.1 dB, 12 s loops 0 detections, loop level dips ≤ 3.0 dB |
| Release | free ending -20 dB at 0.27-0.35 s, -40 dB at 0.55-0.68 s (recorded endings: 0.35 / 0.78 s); t60 1.04 s |
| Exciter aliasing | non-harmonic energy -87.7 dB = the analysis floor of a clean sine |
| DC, determinism | 7e-6; identical output for the same seed (also across processes, md5 checked) |
| Speed | 120 s, 384 notes, cold instrument 9.8 s (warm 4.3 s) |

Audition: `audition/tuba_v3.wav` (hall), `_dry.wav`, `.png`, `.json`. Sections: scale, staccato run, arpeggio,
crescendo, legato leitmotif (D2), velocity ladder on F2, D1 pedal swell, the theme's bass line i-iv-V-i
(marcato/legato), repeated notes. Dry: -20.4 LUFS-I, -14.8 LUFS M-max, peak -3.98 dBFS, 0 click detections,
0 guard hits. `tuba_v1/v2.*` are kept for comparison. Their JSON click counts (20) came from the old core
`find_clicks`, which flagged staccato buzz pulses; those pulses are also in the raw takes.

### Explicit test exception: staccato pitch

The battery's pitch check runs on sustain, legato and marcato. Staccato is checked in `test_tuba.py` with the
**same core function, its harmonic estimate** (`measure_f0(...)["cents_harmonic"]`, partials 2-4), same
±5 c tolerance. The fundamental estimate is reported in every row.

Why: on a 0.3 s note at 50-80 Hz, the fundamental of these "Sum" recordings is smeared by the room's low
modes. On the same takes, the fundamental reads 20-50 c off while autocorrelation, an 8-partial harmonic sum
and partials 2-4 agree within a few cents. Example, Eb2 v2: fundamental -24/-20/+30/-29 c, harmonic sum
+2/+8/-9/+5 c. The ear takes the pitch of such notes from the partials.

Core YIN (added by the lead) is not usable here. On the battery window (0.03-0.6 s) the release and silence
pull it +25..+95 c sharp. Even a sustained F2 reads -15.7 c on that window. On body-only windows it agrees
with the harmonic estimate within ~1 c at F2/D3 but fails at G1 (too few periods).

### Core update (release_report 50 ms, find_clicks / click_score, YIN)

All tests were re-run on the updated core: 141/141 pass. The battery keeps the default spectral pitch method;
the sustain takes are drift-flattened, so there is no wobble for it to lock onto. **I kept my own
workarounds:**
* an autocorrelation period tracker (`tuba_calib.acf_track`) for drift flattening and the low-register check;
* the harmonic estimate for staccato.

I added core YIN as an extra sustain cross-check (worst 1.49 c). Under the new `find_clicks` the pedal
group's old synthetic ff would probably not be flagged any more. I still keep the borrowed real ff layer:
real ff takes showed zero detections under the old scanner, and the synthetic version showed 100+, so its
lip pulses were measurably over-accentuated relative to the recordings.

## Iterations (measure, fix, re-measure)

**Before v1: the calibration findings** (each fixed and re-measured):
* Staccato pitch worst 11.3 c -> 4.6 c. Four changes: gate in sample time (body/step); gate by the layer that
  actually sounds, not the shortest body of all layers; per-take tuning from renders at every shift; 7
  unclear takes dropped.
* D1 pedal: the F1 take sweeps 80 c (-32..+48 c, confirmed by autocorrelation). Flattening it brought the
  8 s D1 note to ≤ 3.4 c in every 1 s window. Takes were then tuned on their flattened audio; before that,
  D1 sat +11 c sharp.
* Synthetic ff on the pedal take: 107-178 isolated HF pulse detections in a 6 s note at vel ≥ 110 (old
  find_clicks), against 0 in every real ff take. Replaced by the borrowed Bb1 ff take: 0.
* Dynamic EQ/exciter fitted to the real v2->v3 and v2->v1 spectra (7 roots, loudness-normalised 1/3-octave):
  band-error RMS 4.13 -> 3.50 dB. Synthetic ff centroids 304-454 Hz against real v3 307-564 Hz.
* Marcato vel 127 B1 clipped (+0.95 dBFS) -> ≤ -3.3 dBFS. Fixes: processing-aware zone caps; the accent
  scaled by bisection where it overlaps the body.

**v1** (`tuba_v1.*`), all tests passing. Weakest measurable point: the low register's level. Its ff takes
are so peaky (crest up to 14.4 dB, pk-LUFS) that the headroom cap left D1-B1 3-4 dB under the middle.

**v1 -> v2: phase rotation.** An allpass cascade (80/160/320/640 Hz) applied per take where it lowers the peak
by ≥ 1 dB. Gains: 3-5 dB on the pedal/ff takes, about 0 elsewhere. The magnitude spectrum is unchanged.
I also found and fixed that a pp take's bump after its note had ended (9.3 s into `A#1_v1`) was being
counted in the take's peak.
* Sustain spread 4.07 -> 2.40 dB.
* Reference -21.05 -> -19.99 LUFS.
* D1 at vel 127: -18.7 -> -15.2 LUFS.
* Staccato spread 4.73 -> 3.01 dB, marcato 4.46 -> 1.68 dB.
* Audition "bass line" section: -17.7 -> -14.4 LUFS (M max).

**v2 -> v3: endings, weight, monotone timbre.**
* Release: v2 reached -10/-20/-30/-40 dB at 0.07/0.16/0.24/0.31 s; the recorded endings median is
  0.20/0.35/0.50/0.78 s. Free endings now decay linearly in dB at 60 dB/s: 0.15/0.31/0.48/0.64 s.
* Weight: h1 at D1-C2 was 15-20 dB under the strongest partial, while from Eb2 up it is 0-6 dB under. That is
  a 13 dB step between C2 and C#2, a recording artifact, not tuba physics. With the fundamental bell it is now
  -7..-10 dB, and the largest semitone step D1-F2 is 4.8 dB. The 30-80 Hz share rose at A1 v64 from -18.6 to
  -10.7 dB and in the audition's bass line from -12.5 to -10.6 dB; 150-400 Hz is unchanged (-3.3 dB).
* Monotone timbre: after the h1 change, the dynamic EQ working *between* layers inverted Bb1 vel 30/64
  (centroid 190/187 Hz). Synthetic timbre now applies only outside the recorded span: 186/190 Hz. Sustain
  spread 2.40 -> 2.01 dB.

## Self-critique: how real is it likely to sound?

Strong points:
* From Bb1 to Bb3 every velocity plays real recordings of one player, with real pp/mf/ff timbre. From vel 30
  to 127 the centroid rises 2.4-4.8x (Bb1-F3; 1.4x at Bb3, as recorded), and the 300-1500 Hz energy rises
  9-18 dB, as real brass does.
* Intonation is better than the raw takes: the players drifted 4-18 c, and the pedal 80 c.
* Endings follow the recorded decay.
* In the theme's role (doubling the bass line, D pedal) it should give a solid, dark, round foundation at p-mf
  and a buzzy, brassy weight at f-ff.

Known flaws, most important first:
1. **The pedal register (D1-G1) is the least real.**
   * It rests on one unsteady pedal take. Flattening its 80 c sweep is resampling, so its formants also move
     by up to ±0.4 semitone over time.
   * Its loop seam correlates only 0.70, against 0.93-0.99 elsewhere.
   * Its ff is the Bb1 ff take shifted down 3-8 semitones. Formants sit 20-37 % low and the attack is up to
     1.6x slow, which may sound like a larger, duller instrument.
   * The low staccato (26-30) is a gated sustain attack, not a recorded staccato.
2. **Sustain has one take per layer.** Repeated notes alternate with a neighbouring root, shifted 2-5 st, plus
   micro-variation. That breaks machine-gunning, but the alternate is a slightly different colour. The
   staccato has real round robins.
3. **Legato is a 60 ms crossfade with a pitch glide, not a recorded slur.** Large leaps (≥ a fifth) will sound
   more like a crossfade than a lip slur.
4. **Mixed microphones.** Sustain takes are "Mid" and staccato takes "Sum". Staccato and marcato attacks
   carry a different room colour than the sustained body.
5. **D4-F4 has a single take with synthetic dynamics** (centroid ratio 1.30). That matches what the
   recordings do there (Bb3 1.27), but the ff of the top notes is EQ'd, not played.
6. **The fundamental reinforcement and phase rotation are mix-motivated departures from the raw recordings.**
   They are documented and measured, but a purist would hear the pedal as slightly "produced".

What I would do next:
* Use the takes' own endings as release samples (phase-aligned splice at note-off).
* Build a real slur transition from adjacent-note pairs.
* Leave ~20 % of the natural drift in long notes.
* Add an optional `params.weight` (dB of extra fundamental) for the climax pedal.
