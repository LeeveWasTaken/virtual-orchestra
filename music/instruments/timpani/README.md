# Timpani (`timpani`)

A set of pedal timpani for GRAVELUCK, built from CC0 recordings of real drums, tuned per sample to the principal
(1,1) mode, with constructed rolls that obey the same physics as the single strokes.

| | |
| --- | --- |
| id | `timpani` (family `percussion`, pitched) |
| range | **D2 (38) .. A3 (57)** for every articulation, enforced. Not extended to C4: the highest clean recordings are A3 (5B, 8D); Bb3-C4 would need +1..+3 semitone shifts of drums whose principal already decays fast and that carry sympathetic lines. |
| max_polyphony | 2 (two mallets: two drums struck together, or a roll on one drum) |
| tail | 2.5 s (the longest damping a note may ask for, `damp` <= 2.3 s, plus margin) |
| reference level | velocity-96 `hit`: **-21 LUFS** momentary max (contract window -20 +-2, see "Levels"); velocity-96 `roll`: -20 LUFS |

## Articulations and semantics

| articulation | what it does | duration means |
| --- | --- | --- |
| `hit` | single stroke. Velocity picks one of 3 recorded dynamic layers (with a randomised split zone) and a brightness shelf that makes the layers meet; round robin over the 2 recorded strokes and neighbouring tunings, never the same sample twice in a row on a pitch. | **time until the player damps the drum**. Then a hand-damping release of `params.damp` s (default 0.3). A short note is a short, damped note; let it ring by writing it long (or `damp` up to 2.3 s). |
| `roll` | single-stroke roll for the whole event, built stroke by stroke (nominally 15.5 strokes/s on D2 .. 19/s on A3; the onset detector used for the comparison with real rolls counts ~20/s on ours and 17-21/s on the real ones; hands alternate, timing/level jitter, slow tempo wander). Dynamic = velocity x `expr(t)`, per stroke: louder strokes are harder and brighter (layers change during a crescendo). | the roll stops at the event end; the drum's ring then decays and is damped over `damp` (default 0.6 s). A roll ending exactly where a `hit` starts is the classic crescendo-into-a-hit: same drums, same samples. |
| `swell` | a `roll` with a built-in crescendo from ~pp to the event velocity, peaking at the event end (contract meaning of `swell`). Ignored if `expr` is given (then it is a roll). | as roll |
| `choke` | secco stroke: rings min(duration, 0.3 s), then damped in 60 ms. | as hit, capped at 0.3 s |

Playability (`problems()`): the base checks (range, polyphony 2, velocity) plus **both mallets are busy during a roll**:
no other stroke may start inside a roll (40 ms tolerance at its start and end, so a humanized roll that ends into a
hit, even a two-drum hit, is fine). A drum that is still ringing from an earlier hit is not a stroke.

Composer notes: a real player has four drums and retunes with pedals (needs a rest of ~1 s); keep a passage to four
pitches. `expr` on a `hit` scales its velocity at the stroke time. Params: `damp` (s, 0.03..2.3) for every articulation.

## Sources and licence

* **Sound**: VCSL (Versilian Community Sample Library, CC0 1.0, `core.paths.library("vcsl")`, pinned commit in
  `music/libraries.json`), folder `Membranophones/Struck Membranophones/Timpani 2/Hit/`, files
  `Timpani<drum><tuning>_hit_v<2|3|5>_rr<1|2>_main.wav` (44.1 kHz/24-bit stereo). Tuning groups used (17):
  1B 1C 1D 2A 2B 3A 3B 3C 4A 5A 5B 6B 6C 6E 8C 8D 8E; 93 of their 102 files pass the per-file checks.
  Not used: drum 7 (all tunings), 1A, 6A, 6D, 6F-6J, 8A, 8B - split/doubled principals or sympathetic clutter
  (spectrum plots of 30 of the 34 groups plus the per-file metrics; `timpani_calib.py: GROUPS_OK`).
* **Measurement reference only** (not in the audio): VCSL `Timpani 1/Roll/*.wav`, real roll recordings whose texture
  statistics the constructed rolls are tested against.
* **Not used**: VSCO 2 CE `Percussion/Timpani` and `Rolls` (Timpani.sfz/TimpaniRolls.sfz). 25 of those files are
  byte-identical to VCSL "Timpani 1"; that set has only 5 tunings (F2+46c, B2-20c, C#3+48c, E3+43c, G3-40c, measured),
  so D2 would need a -3.5 semitone shift; its "Sum" mix is much wider (L/R correlation 0.03-0.46 vs 0.56-0.91) with
  gated tails, so mixing it with VCSL "Timpani 2" would alternate rooms between strokes. Its rolls are pitched at
  F#2..G3 with 2 dynamics each and could not be shifted to D2/A2 or crossfaded into the hits without a timbre seam,
  which is why rolls are constructed (below).
* Our own code: everything in this folder. `timpani_dsp.py` contains a copy of `core.resample._core` changed to take
  per-sample read positions (core is read-only).

## How it works

1. **Calibration** (`python music/instruments/timpani/timpani_calib.py`, then `... timpani_calib.py rolls`), result
   in `calibration.json`:
   * *Principal mode*: per tuning group, the normalised power spectra of its 6 files ([onset+0.15, +1.2] s) are
     summed and grid-searched (60-260 Hz) for the timpani pattern (1,1) at f, (2,1) at 1.45-1.58 f, (3,1) at
     1.90-2.07 f. Per file, `core.analysis.measure_f0` refines f1 within +-60 c on [onset+0.03, +0.6] s - the
     brief's "first ~0.1-0.6 s" and exactly the window the test uses. Drum 1 at low tension shows (2,1)/(1,1) =
     1.54-1.55, the others 1.46-1.50; all higher partials sit near 2, 2.5, 3 x f1 (the "harmonic" kettle series).
   * *Checks per file*: no separate peak within +-4 % stronger than -6 dB re f1 on a 1.5 s window (split principal),
     no stronger peak within +-120 c in the test window, principal > -30 dB re the strongest partial.
   * *Loudness*: momentary max (BS.1770, 400 ms) of each trimmed file; crest (peak - loudness); a zone whose attack
     sticks out more than its layer's median is turned down by half the excess.
   * *Intruding lines* (v2): lines that ring on near the principal ([onset+0.3, +2.0] s, 0.80-0.965 f1 and
     1.035-1.22 f1, within 12 dB of the principal) are notched out (Q 24, depth = excess + 12 dB, 6..24 dB). Drum 1
     at low tension has one at 1.05-1.09 f1 (most likely the air-stiffened (0,1) mode); 5B/8C/8D/8E ring
     sympathetically with a neighbouring drum at 0.81-0.86 f1 (an F#3 under the A3 - wrong key).
   * *Brightness* (v2): per layer, ln(centroid) is fitted over the roots; each zone gets a shelf offset onto the fit
     (+-4 dB, +-2 dB for the soft layer), and the loudness change of the shelf is measured per zone and compensated.
   * *De-glide* (v3): a loud stroke on a low drum starts sharp and settles 15-35 c flat of its early pitch (tension
     modulation; tracked in 0.4 s windows: 1C ff +9, -9, -22, -36, -29 c at 0.05..0.8 s). For zones up to D3 whose
     ring (0.6-1.6 s) sits more than 6 c flat, the ring is raised with a variable-rate resampler by a smoothstep from
     0.2 to 0.8 s (zone time). Measured on 8 loud zones, that ramp moves the 0.03-0.6 s calibration reading by only
     0.1 x the correction but the ring by 1.0 x, so the correction is (flatness / 0.9), capped at 45 c. The attack
     keeps its natural downward bend; the ring then settles in tune.
   * *Closed loop* (pass 2, `timpani_rollcal.py`): every zone is rendered at every pitch it can serve and its
     residual measured on the hit window and on the ring-out window (`tune_fix_cents`), its loudness after shift,
     de-glide and notches (`level_fix_db`); per pitch, hit level trims (3 seeds), roll build-up trims (2 passes,
     4 seeds, 4 s rolls) and roll tuning (ring-out, 5 seeds).
2. **Velocity**: level(v) = -21 + 36 log10(v/96) LUFS up to 96, then only +2.5 dB more to 127 (fff is timbre, not
   level: headroom). Layers v2 / v3 / v5 sit at velocity 39 / 70 / 118, splits 52 and 91 randomised +-8. A shelf
   at 300 Hz of 1.8 x 36 log10(v / layer velocity) dB (-12..+8) makes neighbouring layers meet in brightness.
3. **Rolls**: strokes are hit samples; stroke level = roll level + build-up trim (-8..-10 dB: the rings pile up), the
   layer is chosen from the smooth dynamic (stroke-to-stroke level spread never flips one stroke into a brighter
   layer). While the roll runs the mallets damp the head: each stroke's ring decays with an extra
   exp(-t/0.30 s), frozen at the last stroke - after it the drum rings on freely (physically: linear membrane +
   contact damping). This, not a loop, is what keeps a 20 s roll steady.
4. **Output**: gentle EQ (v3: low shelf +3 dB at 120 Hz, -3 dB at 330 Hz Q 0.9), then a look-ahead peak
   limiter at -3.3 dBFS (3 ms look-ahead, 60 ms recovery) that only fff strokes and two-drum fff chords reach.

## Levels: why -21 LUFS for a velocity-96 hit

A timpani stroke puts its energy in the first ~0.2 s; its sample peak sits 12-19 dB (median 15.5 dB for the ff
layer) above its 400 ms momentary-max loudness. With -20 LUFS at velocity 96 and any useful velocity curve, a
velocity-127 stroke would peak at about 0 dBFS against the contract's -3 dBFS. So: -21 LUFS at velocity 96 (inside
the contract's +-2 dB), +2.5 dB from 96 to 127, half-crest trim on outlier zones, and the safety limiter for the
rest. Rolls are sustained sound and are calibrated to -20 LUFS at velocity 96 (+4 dB extra at 127: a fff roll is
louder than a fff stroke).

## Tests (`python music/instruments/timpani/test_timpani.py`, ~80 s, 1 process)

`core.testkit.standard_battery(pitched=["hit"], sustained=["hit", "roll"], reference_art="hit")` - explicit choices:
* **Roll pitch is not in the battery's pitched list.** Inside a roll every stroke adds the (1,1) line with a random
  phase ~60 ms after the last one, so the long-window spectrum is a comb (teeth every ~17 Hz, the battery's FFT peak
  lands 30-110 c off depending on the seed) - not a pitch. The strokes are the calibrated hit samples; the roll is
  tested instead on the drum's **ring-out** after the roll stops (`timpani_measure.ringout_pitch`, measure_f0 on
  0.03-0.6 s after the end, median of 5 renders: one ring-out scatters up to +-18 c on G#3/A3).
* `sustained` includes `hit` because "duration = time until damping" gives a hit a note-off: it gets the loudness
  spread and the release-tail checks like a sustained note.
* Spectral pitch method (`measure_f0` default), not the new `yin` option: timpani partials are inharmonic.
* After the lead's core update (release_report with 50 ms windows, find_clicks/click_score with the loudest /
  90th-percentile context) the full test was re-run on the new core: all checks pass; nothing of mine depended on
  the old behaviour (the audition's v1/v2 "clicks" were the attacks of ff D2 strokes; the new find_clicks flags none).

Own checks: every semitone x 3 layers in tune, roll ring-out tuning, loudness of all 20 pitches, timbre brightening
smoothly with velocity, round robin (no repeated sample, waveform correlation of consecutive strokes < 0.98), roll
texture against the real VCSL roll recordings, a 20 s roll without drift or periodic pulsing, a crescendo roll into a
hit (rise, no dips, brightening, hit above the roll, no gap), swell, fff roll headroom, damping semantics, choke,
"both mallets busy", low-end balance, the ring of ff strokes after the glide, and speed.

## Measurements (v3, from test_results.json and audition/timpani_v3.json)

| | value | target |
| --- | --- | --- |
| pitch, hits (battery D2 G2 C3 F3 A3) worst | **0.24 c** | +-5 c |
| pitch, hits every semitone x velocity 40/72/112 worst | 0.17 c | +-5 c |
| pitch, ff ring after the glide (0.6-1.6 s), D2..D3 worst | 3.5 c (v2: 15-34 c flat) | own: +-12 c |
| pitch, roll ring-out, median of 5, every 2nd semitone worst | 2.2 c (single render up to 18.5 c) | +-5 c |
| pitch, choke D3 (0.03-0.3 s) | 2.0 c | info |
| reference level, velocity-96 hit (median of the probes) | -20.93 LUFS M-max | -20 +-2 (we aim -21) |
| loudness spread, hits every 3 semitones / all 20 pitches | 1.61 / 1.65 dB | <= 6 / own <= 3 |
| loudness spread, rolls every 3 semitones (2 s) / every 2nd (4 s) | 1.05 / 2.03 dB, median -20.3 LUFS | <= 6 / own <= 4 |
| dynamic range velocity 30 -> 120 / 20 -> 127 (A2) | 16.1 / 25.5 dB | >= 10 |
| brightness (centroid of 1 s) velocity 20 -> 127 | D2 108 -> 477 Hz, A2 126 -> 419, D3 162 -> 438, A3 266 -> 394; largest step between velocities 6 apart x1.21 | timbre must change, smoothly |
| headroom: 2-drum fff chord + bursts / single fff C3 / fff roll | -3.58 dBFS (TP -3.57) / -7.0 / -3.30 | < -1 (TP < -0.5) / <= -3 / own < -1 |
| DC | 0.0 | < 1e-3 |
| click score at note-off roll / swell / choke | < 1 dB | < 12 |
| release: hit t60 / roll t60, re-swell | 0.28 s / 0.55 s, 0.0 dB | tail fits, < 4 dB |
| round robin, 8 eighths on D2 / A2 / D3 | 0 repeats, 5 distinct samples, max corr 0.55 / 0.96 / 0.49 | 0, >= 2, < 0.98 |
| roll texture (A2, 20 s, mf) vs 10 real VCSL rolls | onsets 20.6/s (real 17.3-20.6), HF grain 2.62 dB (2.66-3.67), LF pulse 4.46 dB (3.69-4.55), interval CV 0.32 (0.30-0.36), 1 s level std 0.69 dB (0.62-1.92), modulation peak 8.2 dB (7.6-14.3) | within real +-1 dB |
| crescendo roll D2 pp -> fff (6 s) into a hit | rise 24.7 dB, largest dip 1.9 dB, corr(t) 0.976, centroid 107 -> 220 Hz, hit 4.1 dB above the roll | |
| body vs box: E(50-120) - E(200-500), ff D2..C3 mean / D2 low - low-mid | -0.6 dB / +2.8 dB (v2: about -5 / 0.0) | own >= -2 / > 2 |
| render 120 s dense part (192 ostinato hits + 10 crescendo rolls into hits), fresh instance | 8.9 s | well under 60 s |
| test suite | **65 rows, 0 failures**, 78 s | |

## Iterations (before -> after, each time fixing the weakest measured point)

| | v1 | v2 | v3 |
| --- | --- | --- | --- |
| hit pitch worst (battery / every semitone x layer) | 3.69 / 2.66 c | 0.20 / 0.14 c | 0.24 / 0.17 c |
| roll ring-out pitch | D2 **+153 c** (drum 1's line at 1.09 f1 rang louder than the principal) | worst 8.5 c (one render per pitch) | median of 5: 2.2 c |
| roll HF grain (real 2.66-3.67 dB) | 4.24 dB | 2.61 | 2.62 |
| 20 s roll, 1 s loudness std / modulation peak (real 7.6-14.3) | 1.19 dB / 15.1 dB | 0.54 / 8.6 | 0.69 / 8.2 |
| single brighter strokes poking out of a soft roll | one v3 stroke among v2 strokes: +30 dB HF spike | none | none |
| timbre at a layer split | D2 centroid 208 Hz at v80 -> 421 Hz at v110 | largest step x1.23 | x1.21 |
| hit loudness spread, all 20 pitches | 1.30 dB | 3.15 dB (brightness shelf changed loudness) | 1.65 dB |
| ff ring after the glide, D2..D3 | not measured (same tuning as v2) | -15..-34 c | -4..+0.7 c |
| body vs box D2..C3 / D2 low - low-mid | - / 0.3 dB | -5.1 / 0.0 dB | -1.2 (test -0.6) / 2.8 dB |
| tests | 57/62 | 59/62 | 65/65 |

* **v1 -> v2** (weakest: rolls). The v1 roll summed full-length strokes: Rayleigh-like fading of the coherent rings
  (all strokes add the same (1,1) frequency with random phase, ringing 3 s) gave a slow +-2-3 dB level wander, a
  sinusoidal tempo drift made a 0.35 Hz pulse (modulation peak 15.1 dB), per-stroke level jitter occasionally flipped
  a stroke into a brighter layer, D2 rolls alternated just two samples, and the ring-out locked onto a non-principal
  line. Fixes: mallet-contact damping of the rings while the roll runs (ROLL_TAU 0.30 s, chosen from a sweep of
  0.2/0.35/0.6 s against the real-roll statistics), random smooth tempo wander, layer chosen from the smooth
  dynamic, D2 pool widened by the E2 drum (-2 st), notches for intruding lines, per-zone brightness normalisation
  and the loudness-compensated velocity shelf (layer jump x2.0 -> x1.23), and the closed-loop tuning table (shifting
  a stroke rescales its glide in time; residuals up to 6 c -> 0.2 c).
* **v2 -> v3** (weakest: pitch of loud low strokes after the attack, and low-mid weight). De-glide: a first attempt
  (ramp 0.02-0.45 s) recovered only a third (D2 -34 -> -24 c) because the calibration window absorbed it; a per-zone
  curve from short-window pitch tracks was tried and dropped (the tracks of drum 1 jump between lines); the final
  0.2-0.8 s ramp sized from the measured flatness brings the ring to -4..+0.7 c with the attack window unchanged.
  Per-(zone, pitch) loudness table (hit spread 3.15 -> 1.65 dB), ring-out tuning table for roll strokes plus an 11-seed
  roll tuning calibration (ring-out 8.5 -> 2.2 c), and the output EQ (body vs box -5.1 -> -1.2 dB).

## Self-critique (I cannot hear it; this is reasoning from measurements and the physics)

How real is it likely to sound? **Single hits: convincing.** They are real drums, every sample tuned to its
measured principal within a fraction of a cent in the attack window and within a few cents in the ring, three
recorded dynamics with a smooth brightness morph between them, 4-5 different strokes in rotation on every pitch,
consistent loudness across the range. **Rolls: probably good, less certain.** They are built, not recorded. Every
texture statistic I could measure (stroke rate, grain, body pulse, interval irregularity, level steadiness,
modulation) lands inside the range of ten real roll recordings, crescendos are smooth and brighten, and the roll into a
hit is seamless because it is the same drum. But a stroke of a real roll hits a head that is already moving; mine are
strokes on a resting head added together, so each attack may be a touch cleaner/"tickier" than in a real roll, most
likely at ff where v5 strokes repeat 20 times a second.

Known flaws, worst first:
1. **De-glide shape.** The real ff glide happens over 0.05-0.5 s; my correction rises over 0.2-0.8 s, so a loud low
   stroke now dips to roughly -20 c around 0.3-0.5 s and comes back up to pitch by 0.8 s - a slight upward return no
   real drum makes (at -10..-20 dB below the attack). The ring is in tune, the attack bend is natural; the middle is
   a compromise forced by keeping the calibration window exact. A clean per-zone pitch track (notch-cleaned, longer
   windows) would allow a curve that follows the real glide.
2. **High drums (G#3, A3).** Their principal dies within ~0.6 s and their ring is (2,1)/(3,1) plus sympathetic
   lines (notched). A long A3 note therefore rings with an ambiguous pitch; one roll ring-out scatters by up to
   +-18 c (the median is in tune). The settled-pitch check is limited to D2..D3 for that reason.
3. **D2 has one recorded tuning** (1B, 2 strokes per layer), padded with the E2 drum shifted down 2 semitones for
   variety; the notch that removes drum 1's strong line at 1.05-1.09 f1 also removes some of the big drum's
   "tubby" character, which a real 32" drum at D2 does have.
4. **Brightness is an EQ.** Between recorded layers a 300 Hz shelf stands in for a harder/softer mallet; a real
   mallet changes the attack transient more than the ring. 3 recorded layers only (VCSL has no more).
5. **Processing on every note**: notches (Q 24), output EQ (+3/-3 dB) and the -3.3 dBFS limiter. Measured on single
   hits (20 pitches x 3 seeds, limiter bypassed): nothing reaches it at velocity 90; 3 % of strokes at 100, 13 % at
   110, 27 % at 120, 42 % at 127, by at most 3.1 dB (median unlimited peak at 127: -3.6 dBFS). So ff attacks are
   lightly compressed - the price of the contract's -3 dBFS single-note ceiling with a 15 dB crest.
6. **Choke** is an envelope (60 ms damping), without the hand-contact thud of a real choke.
7. The samples carry their own room; the mixer adds the hall on top (send -9 dB) - possibly a little more ambience
   than a dry close-miked timpano.
8. Pedal changes are not modelled (no glissando articulation, no warning when a passage needs more than 4 drums).

Regenerate: `python music/instruments/timpani/timpani_calib.py` then `... timpani_calib.py rolls` (~5 min),
`python music/instruments/timpani/make_audition.py` (writes `audition/timpani_v3.*`), test as above.
