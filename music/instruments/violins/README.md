# violins: violin section (violins I and II)

Id `violins` (`instrument.py`, class `Violins`). A 14-ish player violin section built from the VSCO 2 CE
"Violin Section" samples, with our own calibration, conditioning, legato engine and sustain extension.

```python
from core.registry import create
v1 = create("violins")             # violins I
v2 = create("violins", part=2)     # violins II (or: notes whose track ends in "2" / "ii", or params.part = 2)
audio = v1.render(notes, seed=0)   # (n, 2) float32, dry, 48 kHz
```

## Ranges and articulations (sounding MIDI, enforced; `PlayabilityError` outside)

| Articulation | Range | Source | How it plays |
| --- | --- | --- | --- |
| `sustain` | 55-91 (G3-G6) | susVib | held, vibrato; attack 90-140 ms at vel 96, 260-340 ms at vel 30 |
| `legato` | 55-91 | susVib | slurred to the previous note (start within 40 ms of its end): synthesized transition, see below |
| `marcato` | 55-91 | susVib + Spic | sustain + a crisp spiccato take on the attack, +3.5 dB bite, body eases off by 2.5 dB |
| `tremolo` | 55-91 | Trem | held; `params.legato` slurs tremolo notes too |
| `staccato` | 55-88 (G3-E6) | Spic (spiccato) | one-shot, crisp (peak 25 ms after note-on), written duration ignored |
| `pizzicato` | 55-88 | Pizz | one-shot, rings up to 1.6 s |

* G3 is the open G string; the recordings stop at D6 (MIDI 86). Sustained articulations go a fourth higher
  (to G6) by pitching the D6 take up to +5 semitones; the short ones stop at E6 (+2). Not E7: see flaws.
* `max_polyphony = 3` (divisi), `tail = 2.0` s (pizzicato ring), no key map (pitched).
* Velocity layers: the library has two takes per note, `v1` (soft, SFZ lovel 0-62) and `v2` (loud, 63-127).
  The `-Quiet` SFZ only re-maps `v1` to all velocities (no new recordings). Dynamic `d = velocity/127 x expr(t)`;
  `v1` sits at d = 0.30, `v2` at d = 0.80, equal-power crossfade in between, continuous in time (an `expr`
  crescendo morphs the timbre). One-shots blend only between d = 0.45 and 0.66 (no flams from two attacks).
* Level law: amplitude = (d / d96)^1.8 below velocity 96 (niente at d = 0), ^1.0 above (^0.3 for one-shots:
  headroom). Brightness: the band above about the 3rd harmonic gets 9-14 dB per unit d (2nd-order
  complementary split), so pp is darker and ff brighter on top of the layer change.

### params (all optional)

| Key | Default | Meaning |
| --- | --- | --- |
| `legato` | False | same as articulation `legato` (for `tremolo` the only way to slur) |
| `portamento` | 0.5 (0 on repeated notes) | slide amount of a legato transition: the new note slides in from `portamento x interval` (capped at 2 semitones, x2 at portamento 1.0), the old one bends half as far |
| `glide` | 1.0 | scales the transition time (70-160 ms, longer for wider intervals) |
| `detune` | 0 | cents, whole note |
| `part` | 1 | 2 = violins II takes (see unison) |
| `attack` | 0.005 (marcato 0.012) | s, fade-in of a re-articulated note (longer = soft entry) |
| `release` | 0.42 (tremolo 0.30) | s, release after note-off (clamped to the tail) |
| `hold` | 1.1 (staccato) / 1.6 (pizzicato) | s, longest ring of a one-shot |

## Sources and licence

VSCO 2 Community Edition (Versilian Studios), **CC0 1.0**, resolved with `core.paths.library("vsco2ce")`:
`Strings/Violin Section/susVib/` (22 files), `Trem/` (21), `Spic/` (44: 2 round robins x 2 layers),
`Pizz/` (44), mapped through `ViolinEnsSusVib.sfz`, `ViolinEnsTrem.sfz`, `ViolinEnsSpic.sfz`,
`ViolinEnsPizz.sfz` (`ViolinEns-KS.sfz` read to confirm these are all the articulations). All processing is
our own code. Nothing from VCSL is used.

## How it works (files)

* `violins_calib.py`: inventory from the SFZ files and per-sample measurement -> `calibration.json` (run it
  to regenerate, ~20 s): onset, tuning (gated YIN mean on the sample as played), loudness of the conditioned
  sample, usable end of sustains, true end of one-shots, brightness, level profile, vibrato rate/depth.
* `violins_engine.py`: sample conditioning (cached), variable-rate sinc resampler, sustain extension,
  brightness tilt, one-shot transient shaping.
* `instrument.py`: zones, legato chains, round robins, dynamics, rendering. It subclasses `core.Instrument`
  directly (not `core.Sampler`): the legato glide and the per-segment read positions need a variable-rate
  resampler and a phrase-level renderer.

**Sample conditioning.** Leading silence cut. Sustains: cut before the recorded release and their slow level
envelope (K-weighted, 1 s smoothing) held at the steady median after the attack; the soft takes bloom by
10-14 dB over 2-3 s and keep swelling +3..+8 dB to 6 s, which would pump inside long notes and make any loop
audible. A recorded attack bump may stand at most +3 dB (tremolo +1.5) above the steady level. One-shots:
cut where the decay ends or where file-tail noise / a stray re-rise begins (several takes end with up to
+24 dB of junk), then transient-shaped (below). A per-sample static high-band gain (-3.5..+4.5 dB) moves
every take onto a straight brightness-vs-pitch line (the library jumps by +-5 dB from zone to zone); 70 Hz
high-pass (nothing a violin plays lives below G3 = 196 Hz).

**Legato.** Connected notes form a chain rendered as one bowed line. Each note is a segment; at a junction
the old segment fades out and the new one (read from inside its sustain, attack skipped, at least 0.7 s away
from where the old one read when it is the same file) fades in with equal power over 70-160 ms, centred
40/60 around the written start, with a 0.3-1.5 dB dip (finger change / re-bow). The new note slides in from
up to 2 semitones away while the old one bends half as far: the two never sit on the same pitch during the
crossfade (an earlier version did, and the sum wobbled +-3-4 dB with the random phase between takes).
Divisi chains are matched by voice leading (no crossed voices, smallest total interval).

**Sustain extension.** Beyond the usable part of a take (7-13 s), segments of 3-6 s cut from random places
of its sustained part are joined with 1.2 s equal-power crossfades; a new segment never starts within 1.5 s
of the material it fades against. No fixed loop period, no self-correlated crossfade.

**Round robin / unison.** One-shots cycle over 4 takes (the 2 recorded round robins of the nearest sample and
the 2 of the neighbour when within 3.5 semitones; never the same take twice in a row). Re-articulated
sustained notes alternate between the nearest and second-nearest recording (within 4.2 semitones).
Violins II run every cycle half a step later and prefer the second-nearest sample (within 5.5 semitones), so
two instances in unison never play the same file; on F6-G6 (no second sample within 5.5 semitones) violins
II read the shared file 2.3 s later once the attack is over (correlation 0.04). Plus per note: +-1 cent, +-0.4 dB, 0-10 ms start.

**One-shot transient shaping.** The VSCO section spiccato builds up over 100-285 ms (median 160 ms; the
players' bounces are spread) and the pizzicato peaks 15-140 ms after its first pluck: in 16ths at 96 bpm
(156 ms) the accent landed on the next note. Each take now starts 20 dB (pizz 24 dB) below its peak, its
15 ms envelope is lifted to peak after 28 ms (pizz 14 ms) and anything above a decay line hung from that peak
is pulled down. Texture, ring and room stay the sample's own. Divisi one-shots get 0-8 ms of spread.

### Changes to core functions (core is read-only)

* `violins_engine._vcore / vresample`: copy of `core.resample._core` with one read position per output
  sample (pitch glides; anti-alias cutoff follows the local step). Uses `core.resample._TABLE`.
* `core.analysis._kweight` (private) is imported for the K-weighted levelling.
* Pitch measurement: after the lead's core update the battery runs with `pitch_method="yin"` (switched from
  my earlier lobe-centroid workaround, see below). `violins_calib.yin_pitch` = core `pitch_track_yin` plus an
  energy gate, used for calibration and for the one-shots.

## Pitch measurement (and the one explicit battery exception)

The spectral arg-max (`measure_f0` default) is meaningless on a section: every partial is a 30-50 cent
wide hump of many players and vibrato, its maximum is a random sub-peak (rendered notes: up to 46 cents for
spiccato, 80 for tremolo, while the mean pitch is within 3). The battery therefore measures sustain, legato,
marcato and tremolo with `pitch_method="yin"` at the contract's +-5 cents (worst 2.65 cents). Exception:
staccato and pizzicato are not in the battery's `pitched` list, because their 0.03-0.6 s window ends in
digital silence (after the one-shot fade), where plain YIN averages arbitrary lags (pizzicato read +80
cents). They are checked at the same probe pitches and +-5 cents with `yin_pitch` (same YIN track, only
frames within 30 dB of the loudest): worst 1.83 cents. The test validates the estimators on synthetic
sections with a known mean pitch: gated YIN errs <= 1.75 cents (sustain, tremolo, pluck); my earlier lobe
centroid errs up to 11.8 cents on tremolo, the spectral arg-max up to 57.6.

## Measurements (v4, `test_results.json`: 156 rows, 0 failures, 56-100 s, one process)

| What | Raw library | Rendered (v4) |
| --- | --- | --- |
| Tuning (YIN mean) | sustain +-0.6 c; tremolo up to 13.1 c, spiccato 13.1 c, pizzicato 23.1 c (mean 2.6-4.9) | worst 2.65 c (sustained, battery), 1.83 c (one-shots) |
| Loudness spread across the range | sustain v1 10.4 dB, v2 7.5; tremolo 14.3 / 8.3; spic 10.6 / 15.4; pizz 19.8 / 11.9 | sustain 1.66 dB, tremolo 2.09, staccato 0.53, pizzicato 0.64, marcato 2.21 |
| Reference (sustain, vel 96, LUFS M max) | | -19.42 |
| Other articulations at vel 96 (median LUFS M max) | | staccato -26.2, pizzicato -24.5, marcato -20.5, tremolo about -20.8 |
| vel 30 -> 120 level | | sustain 23.0 dB, tremolo 25.5, staccato 24.5, pizzicato 20.5 |
| vel 30 -> 120 timbre (energy share above 4 f0) | layer v2-v1: sustain +3..+5 dB in harmonics 6-24; tremolo/spic/pizz random per zone (+-5..12) | +8.6 dB, +6.3, +7.1, +6.9; spectral centroid sustain A4 618 -> 1239 Hz |
| Attack (sustain, to -3 dB of steady) | soft takes bloom 1-3 s | vel 30: 260-340 ms, vel 96: 90-140 ms; tremolo vel 96: 30-70 ms |
| One-shot accent after note-on | spic 100-285 ms (median 160), pizz 15-140 ms | staccato median 25 ms (max 70), pizzicato 40 ms (max 95) |
| Marcato accent in the first 100 ms | | median +4.7 dB over the body (min +2.6) |
| Vibrato (ensemble average) | 3.5-6.3 Hz (median 4.6), 2.9-10.5 cents RMS | unchanged up to D6; 6.7 Hz at F6, 7.5 Hz at G6 (pitched up) |
| Release t60 (50 ms RMS) | | sustain 0.50 s, tremolo 0.38 s; one-shots end < -70 dBFS, no re-swell |
| Headroom (ff, 3 notes) | | battery chord -3.26 dBFS; worst true peak over 4 chords x 8 seeds: sustain -1.8, staccato -1.7, tremolo -1.8, marcato -2.9, pizzicato -2.9 dBTP |
| Clicks | | note-offs <= 2.3 dB, legato junctions <= 0.4 dB, loop seams 0 |
| Legato junctions vs inside held notes (50 ms RMS) | | dip +0.14 dB, bump -0.37 dB; new pitch within 3.7 c 80 ms after the start |
| 30 s notes (sustain/tremolo, D4/A5) | takes are 7-15 s | short-term loudness range 0.44-0.85 dB; slow modulation extended/recorded 0.73-1.44 |
| Repeated notes, attack similarity (max xcorr) | | sustain 0.48, marcato 0.44, tremolo 0.38 (<= C6) |
| Violins I/II unison | | different files everywhere below F6; shared F6-G6 decorrelated (r 0.04) |
| Speed | | 2 min of dense 3-voice writing (782 notes) in 8-17 s |

Auditions: `audition/violins_v1..v4` (`.wav` with hall, `_dry.wav`, `.png`, `.json`; JSON committed).
`python music/instruments/violins/make_audition.py` renders the current one (v4): the core sections (scale,
spiccato run, chord, crescendo, legato leitmotif) plus tremolo intro, spiccato build in 16ths, pizzicato,
marcato, leitmotif in octaves (divisi legato), high counter-melody, 24 s swell.

## Iterations (before -> after, measured)

**v1** (first complete engine: calibration, conditioning, legato chains, extension). Test: 140 rows, 10
failures.

**v1 -> v2: dynamics that change timbre, headroom, tails, unison.**
* Tremolo/pizz/spic layers differ in level, hardly in timbre. Added per-take brightness calibration and a
  dynamic brightness tilt. Upper-harmonic share vel 30 -> 120: tremolo +0.35 -> +6.1 dB, pizzicato
  (take-dependent -4.4 / +7.6) -> +4.2, spiccato +6.2 -> +10.6, sustain +4.5 -> +8.5.
* ff chord peaks: tremolo +0.35 -> -2.2 dBFS, pizzicato +1.28 -> -2.4, marcato -0.96 -> -2.1 (accent ceiling,
  gentler level law above velocity 96, pizz spread).
* 30 s A5 sustain, short-term loudness range 2.66 -> 1.83 dB (levelling switched to K-weighted).
* Pizzicato tail re-rise 5.75 dB -> 0 (one-shot end detection: file-tail junk cut).
* Violins II in unison played the same spiccato take as violins I -> no shared file below C#6 (v4: below F6).
* Legato: junction bump 2.6-4.0 dB over 4 seeds (both segments on the same pitch, phase-dependent sum) ->
  asymmetric slides, junction bump 0.44 dB below the inside-note level.

**v2 -> v3: rhythm of the short notes.** Accent of a spiccato note 95-225 ms after note-on (6 pitches,
vel 96) -> 20 ms at all six (test median 25 ms); pizzicato takes 15-140 ms -> median 42 ms; marcato accent
+1.6..+4.7 dB peaking 25-385 ms -> median +4.1 dB inside 100 ms. The shaped spiccato has a 5 dB higher crest:
ff chord +2.9 dBFS -> -2.0 by re-trimming (its short-window loudness S200 now about 3 dB under a sustain).

**v3 -> v4: repetition, pitch, robustness.**
* Repeated sustained notes replayed one take: attack max-xcorr sustain 0.81-0.97 -> 0.12-0.48, marcato
  0.62-0.91 -> 0.30-0.56, tremolo 0.91-0.97 -> 0.13-0.38 (sustained round robin over two recordings).
* Pitch: on synthetic sections my lobe-centroid estimator erred up to 11.8 cents (tremolo) vs <= 1.75 for
  gated YIN; tuning re-measured with YIN on the sample as played. Tremolo YIN reading before the
  recalibration up to 8.7 cents -> battery worst 2.65 cents for all sustained articulations.
* Headroom over 8 seeds: staccato -0.49 -> -1.7 dBTP, marcato -0.95 -> -2.9 (gentler ff for one-shots,
  marcato body eases off instead of a louder bite); legato leaps slide in from at most 2 semitones
  (a fifth used to slide from 3.5); 70 Hz high-pass.

## Self-critique: how real does it sound?

From the measurements and what a section does: tuning, level evenness, timing, dynamics (23-25 dB with
the spectral centroid doubling) and long notes are now in the range of a decent commercial library. Sustained
and tremolo notes carry the recording's own ensemble texture (vibrato 4.6 Hz / 6 cents ensemble average,
bow noise, room), so held chords, the tremolo intro and the 24 s swell should read as a real section. Fast
spiccato is now rhythmically tight, but its envelope is processed (a 160 ms ensemble build-up reshaped
into a 28 ms bounce), so on exposed repeated 16ths it may sound slightly "gated"; with only 4 takes per
pitch an ostinato longer than a bar can still feel mechanical.

Known flaws, worst first:
1. **No recorded legato transitions.** Legato is a crossfade with short slides (70-160 ms). Stepwise
   lines and the leitmotif should sound connected; wide leaps sound like a quick smeared shift, never like a
   section audibly shifting position, and there is no expressive portamento sample.
2. **The top fourth is stretched.** C#6-G6 is the D6 take pitched up to +5 semitones: vibrato speeds up to
   7.5 Hz, formants and bow noise move up, no round robin, violins II only decorrelated after the attack.
   E7 (contract guidance) would need +14 semitones and is refused. The climax counter-melody should stay at
   or below D6/F6.
3. **Two dynamic layers and synthetic releases.** pp below the soft take and ff above the loud one are
   level + brightness tilt, not recordings; the soft takes' natural bloom was levelled away (write it back
   with `expr`); every release is the same 0.42 s exponential fade, not a recorded bow lift.

Also: tremolo takes are noisy and some drift (corrected on average, not over time); at the same velocity pizzicato reads 5 dB and
spiccato 7 dB under sustain in LUFS-M (spiccato about 3 dB under in a 200 ms window; kept down for headroom,
its crest factor is 5 dB higher) - the score should give the shorts higher velocities; no con sordino, harmonics, sul ponticello or col legno.

Next steps if there is time: legato transition variants (bow change vs slur) and per-interval timing,
a time-stretched (WSOLA) top extension to keep the vibrato rate, more takes for repeated spiccato by
pitch-shifting neighbours +-1 semitone, release crossfades into the takes' own recorded releases.
