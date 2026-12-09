# organ: the drowned cathedral's pipe organ (manuals and pedal)

Instrument ids **`organ`** (manuals) and **`organ_pedal`** (pedal), `INSTRUMENTS = {"organ": ..., "organ_pedal": ...}`
in `instrument.py`, family `keys`. Built on the VSCO 2 CE church-organ recordings (CC0), calibrated file by file
(tuning, onset, key release, tail, loop, level) and played through our own engine (denoising, phase-matched loops,
release into each pipe's own recorded church decay, swell box, registrations, a procedural 32').

Run from the repository root:

```
python music/instruments/organ/test_organ.py         # 212 checks (standard battery for both ids + organ checks), ~38 s, exit 0 = pass
python music/instruments/organ/make_audition.py v3   # audition/organ_v3.*, organ_pedal_v3.*, organ_cathedral_v3.* (~30 s)
python music/instruments/organ/organ_calib.py        # rewrites calibration.json (~40 s); only after changing the engine
```

## Ids, articulations, ranges

| Id | Articulation | Range (sounding MIDI) | Polyphony | Tail |
| --- | --- | --- | --- | --- |
| `organ` | `sustain`, `legato` | 36..96 (C2..C7) | 10 | 3.0 s |
| `organ_pedal` | `sustain`, `legato` | 24..55 (C1..G3) | 2 | 3.0 s |

* **Pedal pitch = the pitch of its lowest rank, the 16'.** Pitch 24 is the pedalboard's low C, whose 16' pipe sounds
  C1 (32.7 Hz) with the 8' an octave and the 4' two octaves above. **The ominous low D under the intro is pitch 26**
  (D1, 36.7 Hz); pitch 38 (D2) is the D an octave up, still a 16' sound. (The SFZ maps these files at 8' pitch, low C
  on key 36: that mapping is shifted by -12 here.) The pedal's recordings stop at F#3; G3 is played 1 semitone up.
* `legato` (or `params.legato`) on a note that starts within 40 ms of the end of another note of the same instance:
  organ legato is key overlap, so the earlier note is held 35 ms longer (no gap) and the new pipe speaks with its own
  chiff, as on a real organ. A `legato` note with nothing to connect to plays as `sustain`.
* `tail` 3.0 s: the longest release any note can produce is 2.22 s (measured over every pitch and path).
  Out-of-range notes, unknown articulations and too many notes raise `PlayabilityError`.

### params (`NoteEvent.params`)

| Key | Ids | Values | Effect |
| --- | --- | --- | --- |
| `registration` | both | `"soft"` (default), `"full"`, or a float 0..1 | manuals: soft = the quiet stopped flute 8' (dark, hushed); full = the open principal chorus with mixture (+ a 16' rank from middle C up), the climax plenum. A float draws both (equal power: cos/sin weights; the two are split by -1/+1 cent so their fundamentals beat slowly instead of locking into one phase). Pedal: soft = the foundation (the plenum with its upper work filtered away: 16' + 8' weight, 4th-order low-pass at max(120 Hz, 3.2 x f16)); full = the whole pedal plenum; a float mixes them. Aliases: quiet/flute/flues, loud/plenum/tutti |
| `legato` | both | bool | same as articulation `legato` |
| `detune` | both | cents | static pitch offset |
| `sub32` | `organ_pedal` | 0..1 or `true` (= 1) | adds the 32' (see below). Default off |
| `_zone` | both | file name | calibration/test hook: force one recording |

### Velocity and expression = the swell box

A pipe organ has no velocity: a key opens a valve, the pipe speaks the same way every time. Here `velocity x expr`
(`d = velocity/127 * expr(t)`, CONTRACT 4) drives a **swell box**, an enclosed division whose shutters open and close:
level and brightness change together, continuously, also during a held note (write swells with `expr`).

* level: 18 dB from d = 0 (box shut) to d = 1 (open), linear in dB; velocity 96 = the calibrated reference
* brightness: a 12 dB/oct low-pass (time-varying TPT state-variable filter) whose cutoff opens with the box,
  fc = 220 Hz x (20 kHz / 220 Hz)^d: 640 Hz at velocity 30, 2.1 kHz at 64, 6.6 kHz at 96, 15.7 kHz at 120
* below d = 0.06 the level also fades to silence (a convenience for written fades al niente; a real box shut is only
  ~ -16 dB)
* the same model drives the pedal (there it stands for how much of the pedal is drawn and how loud).

Measured (velocity 30 -> 120, 2 s notes): soft 12.9 / 13.7 / 20.4 dB (A2 / D4 / A5), full 16.3 / 15.4 / 23.3 dB,
pedal 13.1 dB. Timbre: the full plenum's spectral centroid rises x1.7-1.9; the soft flute is nearly a sine (its 3rd
harmonic is 6-25 dB down), so the box changes its level and the brightness of its chiff, hardly its centroid (x1.0-1.1).

### Levels (dry, momentary max, one note velocity 96, 2 s)

| Path | Level | Spread over the range (every 3 semitones) |
| --- | --- | --- |
| `organ` soft (reference) | **-20.0 LUFS** | 0.78 dB |
| `organ` full | -17.0 LUFS (+3 dB: more pipes) | 0.0 dB |
| `organ_pedal` soft (reference) | **-20.0 LUFS** | 0.32 dB |
| `organ_pedal` full | -18.5 LUFS (+1.5 dB: a 16' plenum peaks ~10 dB over its loudness) | 0.0 dB |

Write the soft registration at velocity 50-80 (dark, hushed), the full one at 100-127.

### Headroom: the output leveller

Calibrated at -20 LUFS per note, ten held organ notes sum to about -10 LUFS. A look-ahead leveller on the instrument
output (`organ_dsp.safety_leveller`: threshold -1.5 dBFS, 30 ms look-ahead ramp, 1.5 s recovery, so a held chord gets
a steady gain, not one that follows its beating) keeps the contract headroom. It is inactive for normal writing
(5-note soft chord at velocity 90: 0 dB, peak -6.0 dBFS) and works on dense loud chords: 4-note full chord at
velocity 110: 1.3 dB; 10-note soft / full chords at velocity 127: 5.4 / 7.4 dB. `inst.last_gain_reduction_db` holds
the value of the last render.

### Timing

Notes start where the pipe's speech starts (3 ms pre-roll before its energy start). The speech is the recording's:
the chiff is never faded (only a 1.5 ms fade on the first samples). Time to reach -6 dB of the held level:
40-50 ms (full, low soft pipes), ~100 ms (soft D4), ~210 ms (soft D5, a slow bloom). Note-off: within 30 ms the
held sound crossfades into the recorded key release, then the church's own decay (t60 1.1-1.8 s).

### The 32' (`organ_pedal`, `params.sub32`)

There is no 32' rank in the recordings. `organ_sub32.py` adds a procedural stopped 32' (a Subbass is close to a sine):
fundamental f16/2 plus its 3rd harmonic at -24 dB, exact equal temperament, **mono** (identical channels), speech
1 - exp(-t/0.12 s), release T60 1.6 s, 4th-order high-pass at 22 Hz. Where the true 32' would be infrasonic (pedal
below ~F1: C1 -> 16.4 Hz, D1 -> 18.4 Hz) it fades over to a **resultant 32'** (what organ builders do for the
lowest 32' octave): a 10 2/3' quint at 3 x f32, whose difference tone with the 16' the ear hears as the 32' pitch.
Measured: energy above 120 Hz -58..-71 dB of the 32', below 20 Hz -35 dB (D1, resultant), -11 dB (G1, half true),
-33 dB (D2); peak with the full pedal at velocity 127 -4.3..-4.8 dBFS. Band 16-60 Hz without -> with: D2 -52.8 ->
-32.1 dBFS (the 32' is the only thing there), D1 -31.0 -> -30.5 (subtle: the 16' already fills that band). It is
felt more than heard, and off by default.

## Sources and licence

* **VSCO 2 Community Edition** (Versilian Studios), `Keys/Organ`, **CC0 1.0**; organ sampled by Simon Dalzell (Ivy
  Audio), winter 2015-16 (`Keys/Organ/Info.txt`: "credit to both original author and Versilian Studios is
  encouraged"; credited here). Resolved with `core.paths.library("vsco2ce")`; `calibration.json` stores paths
  relative to the library root. SFZ files read for the key mapping: `OrganQuiet.sfz`, `OrganLoud.sfz`,
  `OrganLoudPedal.sfz`. WAVs used (44.1 kHz 16-bit stereo, ~12 s each: ~10.3 s held, key release, church decay):
  * `Keys/Organ/Quiet/NT5_Man3Quiet_*_rr1.wav`: 19 of 21 (manual 3, quiet registration: a stopped flute 8')
  * `Keys/Organ/Loud/Rode_Man3Open_*.wav`: 21 of 21 (manual 3, open registration: principal chorus + mixture;
    a 16' rank sounds from middle C up)
  * `Keys/Organ/Loud/Rode_Pedal_*.wav`: 11 of 11 (pedal plenum 16' + 8' + 4' + upper work)
* **VCSL** "Aerophones/Edge-blown Aerophones/Pipe Organ" is **the same organ, the same 65 files byte for byte**
  (md5 identical; renamed `C1..C6` instead of `01..61`): no additional notes. Not used separately.
* **Not used**, with reasons:
  * `OrganQuietPedal.sfz` / `NT5_PedalQuiet_*`: there is no 16' in it (its lowest partial is the 8': the component an
    octave under the key is 59-81 dB down) and 4 of 11 notes beat by 10-15 dB at 0.5-1 Hz, 2 more by ~5 dB (two ranks).
  * `Rode_Blower.wav` (the blower's wind noise): nothing is added, per note or per instrument. The quiet recordings
    carry their own room/blower noise; the job was to remove its build-up, not to add more.
  * VCSL "Renaissance Organ" (4', 8', Full; one take per note, 27 notes every 2 semitones): a small Renaissance
    chamber organ recorded in another room. Mixing it with the cathedral's own pipes would put two organs and two
    rooms in one instrument; the cathedral set already provides the dark flute and the full plenum.
  * Excluded zones (`calibration.json`, `use: false` with the reason): soft **D#2** (its fundamental is 20 dB under
    its own 3rd harmonic: a hollow quint colour unlike its neighbours) and soft **F#2** (speaks with an 18 dB
    overshoot for its first 0.4 s, then settles; held-sound SNR 9.5 dB). C2 serves 36..40 (up to +4 semitones),
    A2 41..46 (down to -4). Pedal **D#2** is not used for the soft (foundation) path (`use_soft: false`): its 16'
    and 8' partials wander -15..+2 cents within a note (YIN in 2 s windows: -9.7, -3.8, -1.1, -3.4, -2.0 cents),
    exposed once the upper work is filtered away; C2 (+2/+3) and F#2 (-2) serve those pitches. It is used for full.
* Everything else is our own code. `render_notes` follows the structure of `core.sampler.Sampler.render_notes`
  (dynamic curve at control rate, legato link detection) but is written here; the leveller uses the same
  minimum-filter + box-average construction as the piano folder's limiter, written here (no import from another
  instrument folder); `core.resample.resample` does all pitch shifting (windowed sinc). Core is untouched.

## Calibration (`calibration.json`, written by `organ_calib.py`)

Per file:

1. **Preparation** (`organ_prep.py`, cached in `music/.cache/organ/`): 16 Hz high-pass (sub-sonic; -0.25 dB at
   32.7 Hz), fade over the last 0.25 s. Soft set only: a **static harmonic comb** (zero-phase, whole-file FFT:
   Gaussian pass bands on the harmonics that stand 9 dB over the local noise floor, -32 dB elsewhere), crossfaded in
   0.22-0.42 s after the onset so the chiff and the speech stay untouched, and a zero-phase 4th-order **high-pass at
   0.6 f0** over the whole file (under a soft pipe's fundamental there is only rumble; -0.1 dB at f0).
2. **Onset** (first 2 ms window within 35 dB of the held level and 12 dB over the lead-in noise), **key release**
   (last window within 3 dB of the held level before it falls for good), **tail end** (66 dB under the held level,
   or the quietest point before something rises again: soft F#4 catches the start of the next take at its end).
3. **Tuning**: the YIN mean period of the whole waveform over the held sound (core `measure_f0(method="yin")`), i.e.
   the pitch all sounding ranks agree on; the root is set so that this lands on equal temperament (A4 = 440).
   Raw tuning of the files: soft -9.4 .. +5.3 cents (single rank; YIN and spectral agree within 1.5 cents), full
   -3.8 .. +4.3 (YIN; the 8' rank alone reads -8.1 .. +10.1), pedal -3.6 .. +0.2 (full) and -3.5 .. +2.3
   (foundation path, its own root; the 16' partial alone reads -7.8 .. +21.4).
4. **Loop** for sustain extension: 9 start points 1.6-3.2 s after the onset, the end searched in [key-up - 1.6 s,
   key-up - 0.5 s] for the best normalised correlation over the 0.25 s crossfade window (minus 0.05 per dB of level
   mismatch). Loop periods 5.6-8.0 s; correlation 0.99-1.00 (soft), 0.68-0.98 (full), 0.54-0.75 (pedal: the beating
   16' ranks never repeat exactly); the crossfade gains are normalised for that correlation (no dip, no bump).
5. **Held level** (median 0.4 s RMS over the held sound) = the target of the steadying gain (below).
6. **Gain**, closed loop through the real instrument (two passes; the second confirms the first to 0.01 dB): soft
   +8.3 .. +36.5 dB (the quiet C2 file needs +36.5), full +10.0 .. +19.3, pedal -0.3 .. +13.2.

### Pitch: the meter for multi-rank sounds

The standard battery measures `organ` (default registration: one stopped-flute rank) with the spectral meter: worst
**1.70 cents**. For `organ_pedal` the battery runs with `pitch_method="yin"` (worst **2.03 cents**), and the full
manual registration is checked with YIN in the organ checks (worst **1.54 cents**). Why: a pedal note is a 16' + 8'
+ 4' + upper-work chord of separate pipes, each tuned by hand, and the 16' partial is often a cluster of beating
lines. Evidence (pedal C1, long window): lines at -7.1, +7.5 and +21.3 cents around 32.7 Hz; in 2 s windows the
"pitch" of that partial reads -1.6, -10.1, +23.7, +16.5 cents. The spectral meter reads that one pipe, not the
note: it puts the pedal D2 at -8.4 and D#2 at -7.1 cents, while the waveform's period (YIN) puts them at +0.5 and
+0.7 (kept as info rows in `test_results.json`). An earlier version calibrated on the strongest spectral line and
retuned the lowest partial by a single-sideband shift: the battery then read pedal C1 at **-21.6 cents** (the shift
had moved the whole cluster). Tolerance unchanged (+-5 cents); only the meter differs, and it is core's own.

### Steady held notes

A pipe organ does not crescendo or vibrate. The recordings, however, carry slow level swings: two 16' ranks beating
(pedal soft D2: 10 dB swells with a ~7 s period, already in the first 10 s of the file), air movement in the church
on the high soft pipes (F#5, D#6: 5-9 dB dips of 0.1-0.3 s). `organ_dsp.steadying_gain_db` pulls the held level
toward the zone's calibrated held level: depth 0.7 (soft manual, 0.12 s RMS window), 0.6 (full manual, 0.4 s: a
plenum's faster beating is its chorus and stays), 0.8 / 0.6 (pedal foundation / full, 0.4 s); limited to +-8 dB,
faded in over 0.3-1.5 s after the note start (the pipe's own speech and bloom stay), held from the note-off on.

### Release into the church's own decay

At note-off the held sound (possibly looped) crossfades in 30 ms into the file's own key release, taken from a point
10-1.5 ms before the recorded key-up that best matches the waveform at the gate (normalised correlation of a 20 ms
template; crossfade gains normalised for that correlation). That release is equalised in three bands (zero-phase,
edges 1.5 f0 and 6 f0) to the held sound's level at this moment (a 1 s note of a 16' pipe has 14-20 dB less
fundamental than the file has at its key-up), faded over the 0.15 s before the calibrated tail end, and any beat in
the decay rising more than 2 dB over its running minimum is turned down to that line (`monotone_release`; never
boosts). No synthetic decay: t60 after note-off 1.1-1.8 s, as recorded.

## Measurements (final, v3; `test_results.json`, 212 rows, 0 failures)

| Measurement | Value | Limit |
| --- | --- | --- |
| Pitch, worst probe: organ (spectral, 26 probes) / pedal (YIN, 16) / full manual (YIN, 13) | 1.70 / 2.03 / 1.54 cents | +-5 |
| Reference level, velocity 96, 2 s (median over the range): organ soft / pedal soft | -20.00 / -20.00 LUFS (M max) | -20 +-2 |
| Loudness spread (every 3 semitones): soft / full / pedal soft / pedal full | 0.78 / 0.00 / 0.32 / 0.00 dB | <= 6 |
| Dynamic range velocity 30 -> 120: organ (battery) / pedal | 14.0 / 13.1 dB | >= 10 |
| Swell crescendo (full D4, expr 0.15 -> 1): rise / largest dip | 14.6 / 0.9 dB | >= 12 / <= 3 |
| Brightness full / soft (centroid, D4) ; pedal full / soft (D1, D2) | x1.93 ; x4.45, x3.20 | |
| Blend 0.5 vs the equal-power mean (6 s notes, 9 pitches) | mean +0.07, worst +0.38 dB | +-1 / 2 |
| Chiff: noise share in the first 100 ms over the held sound (soft D3/D4/D5, full D4/D5) | +26.6 / 16.2 / 18.2, +14.6 / 22.6 dB | >= 6 |
| Peak, single note velocity 127: soft / full / pedal soft / pedal full / pedal full + 32' | -13.7 / -3.9 / -9.7 / -4.0 / -4.3 dBFS | <= -3 |
| Peak / true peak, 8-note (battery) and 10-note chords at velocity 127 | -1.50 / -1.46 (leveller 5.4 soft, 7.4 full dB) | < -1 / < -0.5 |
| DC | 1.4e-8 (organ), 1.7e-6 (pedal) | < 1e-3 |
| Clicks at note-off / legato joins (battery); 30 s chords and pedal notes; diminuendo to silence | <= 0.6 / <= 0.95 dB; 0; 0 | < 12 dB; 0 |
| Loop seams: level step minus the recording's own 90th-percentile step (51 zones) | 0.60 dB (largest seam step 3.5 dB on full C4, whose own p90 is 4.1) | <= 1 |
| Loops: 3rd cycle vs 1st / shortest loop period | 0.00 dB / 5.56 s | no drift / >= 4 s |
| 30 s chords, slow level range (0.5 s RMS): soft / full | 0.24 / 3.21 dB | <= 3.5 |
| 30 s pedal notes, slow level range: soft D1 / D2 / A2, full D2 / F#2 | 1.84 / 2.73 / 1.97, 0.85 / 2.40 dB | <= 3.5 |
| 30 s single notes, all 61 zone/paths (scan, `_work/steady_scan.py`): worst / median slow range | 3.4 (full A5) / 1.45 dB | |
| Release: re-swell (battery organ / pedal; 30 s soft / full chord) | 1.23 / 2.22; 1.12 / 2.46 dB | < 4 |
| Release: drop 1 s after note-off (11 notes) / t60 | >= 28.4 dB / 1.07-1.75 s | >= 25 / <= 2.5 |
| Legato joins: level dip soft / full; click score | 3.1 / 1.2 dB; <= -0.7 dB | <= 6; < 12 |
| Noise, 10-note soft chord: band under the lowest fundamental (20-55 Hz) / 9-20 kHz | -64.3 / -100.4 dBFS (chord at -10.6 LUFS) | <= -58 / <= -90 |
| 32': mono; energy above 120 Hz; below 20 Hz (D1 / G1 / D2) | L == R; <= -58 dB; -35 / -11 / -33 dB | |
| Longest possible release (any pitch, any path) | 2.22 s (full G#2) | < tail - 0.2 |
| Speed: 30 s of 6-note chords + pedal | 4.8 s | < 20 |
| Full test run | ~38 s, one process | < 3 min |

Auditions (`audition/`, hall send -5 dB, levels not normalised): `organ_v3` (standard audition on soft, then the
leitmotif / a chord / a swell on full, a 30 s soft chord; dry peak -1.5 dBFS, 0 clicks), `organ_pedal_v3` (standard
audition, low D 16' soft, D2 soft -> full, a full pedal line, the 32' on D2 and as a resultant on D1),
`organ_cathedral_v3` (both together: dark soft chords Dm - Bb/D - Gm/D - A/D over the 16' low D, the leitmotif on
soft, then on full with harmony and full pedal, the full-organ climax with pedal D1 + D2 + 32', a 30 s soft chord over
the 16' D; each instrument alone stays under -1.5 dBFS, their sum is trimmed 2.85 dB to a dry peak of -1 dBFS and the
wet file another 2.7 dB; the manuals' leveller takes 7.9 dB off the 10-note climax chord).

## Iterations (before -> after)

Development, measured with the test battery and scans before the first audition:

1. **Noise of the quiet set** (recorded ~25 dB under the loud set; the C2 file needs +36.5 dB). Static harmonic comb
   after the speech: 10-note soft chord, band under the lowest fundamental -37.3 -> **-63.7 dBFS**, 9-20 kHz -81.0
   -> **-100.7 dBFS**; single note D3 20-60 Hz -63.2 -> -95.2 dBFS; release tails free of the take's noise bursts
   (soft D#3, D#5, A6). Ten notes now stack ten copies of almost nothing.
2. **Pitch of multi-rank notes.** Strongest-line tuning + SSB retune of the lowest partial: pedal C1 **-21.6** and
   D#2 -5.1 cents in the battery. -> YIN mean period of the whole waveform: C1 -0.35, but D#2 -6.4 (its foundation
   wanders) -> a separate root for the pedal's foundation path and pedal D#2 out of that path: pedal worst
   **2.03**, full worst **1.54** cents.
3. **Release.** v0 searched the release source up to 0.45 s before the key-up (notes sounded up to 0.45 s too long,
   and their "release" carried held, beating sound) and used one file whose end catches the next take: organ
   re-swell **16.4 dB**, pedal **5.2-7.2 dB** (C2 zone 7.2). -> tail-end detection, source within 0.10 s of the
   key-up, 3-band level match at the gate, beats in the decay limited to +2 dB: organ **1.23 dB**, pedal **2.22 dB**
   (every pedal pitch 24..55: soft <= 3.1 dB, full <= 2.3 dB).
4. **Steady pedal.** 30 s soft pedal D2 range **9.99 dB** (two 16' ranks beating, ~7 s period), D1 7.02, A2 7.26;
   full F#2 5.41 dB. -> steadying gain: **2.73 / 1.84 / 1.97 dB**, full F#2 **2.40 dB**.
5. **Blend.** Soft + full at 0.5 on D4 came out 1.5 dB under the equal-power mean (the two 8' fundamentals were tuned
   to the same frequency and sat in a cancelling phase for seconds). -> -1/+1 cent split: mean **+0.07 dB** over 9
   pitches, worst +0.38.
6. **Swell and headroom.** Swell 16 dB, closed cutoff 380 Hz -> 18 dB, 220 Hz: battery dynamic range 11.8 -> **14.0
   dB**, full centroid ratio 1.4-1.7 -> 1.7-1.9. Full pedal at +3 dB peaked at -2.5 dBFS on C1 at velocity 127 ->
   +1.5 dB: **-4.0 dBFS**.

Auditions:

* **v1 -> v2: the weakest point was the onset of soft notes.** The comb starts after the speech, so every soft onset
  carried ~0.4 s of the quiet takes' low rumble (visible under the scale and the leitmotif in `organ_v1.png`).
  Zero-phase high-pass at 0.6 f0 on the soft set: 6-note soft chord, 20-80 Hz in the first 0.4 s **-55.8 -> -95.8
  dBFS**; single soft notes under f0 at the onset -56.7 -> -90.4 (D3), -59.6 -> -75.4 (D2). The combined audition
  clipped (dry +1.9 dBFS: two instruments summed) -> trimmed to -1 dBFS.
* **v2 -> v3: the weakest point was the sustain of a few soft pipes.** 30 s single notes: soft F#5 swung **7.1 dB**
  (0.5 s RMS; 8.6 dB in 0.1 s windows), D#6 5.6 (11.9), C7 4.1. Steadying on the soft manual path (0.12 s window)
  and the full manual raised to depth 0.6: F#5 **2.3 dB** (3.1 in 0.1 s), worst soft zone 2.3 dB, median over all
  61 zone/paths 1.95 -> **1.45 dB**; 30 s soft chord 0.74 -> 0.24 dB. Tail 3.6 -> 3.0 s (the longest release is
  2.22 s).

## Self-critique (what is still weak)

1. **The soft registration is one stopped-flute rank.** Dark and hushed, as asked, but nearly a sine: the swell
   changes its level and the colour of its chiff, hardly its timbre (centroid x1.0-1.1). The soft bass C2..A#2 comes
   from two recordings only (C2 shifted up to +4, A2 down to -4 semitones), and the C2 take is the noisiest of the
   library (+36.5 dB of gain): its first 0.2 s still carries some of the room's noise (the comb starts after the
   speech). Keep soft chords above D3 when possible; the pedal owns the bass.
2. **The steadiness is partly processing.** Slow swells of beating ranks are pulled toward a calibrated level
   (pedal foundation depth 0.8) and beats in recorded decays are capped at +2 dB. It is what a still, well-winded
   organ sounds like, but it removes some life the recordings had. The full plenum still beats (30 s chord 3.2 dB;
   up to 8 dB in 0.1 s windows on the high mixture pipes): that is its chorus, left on purpose.
3. **Dense loud chords are levelled.** 10-note velocity-127 chords lose 5.4 (soft) / 7.4 dB (full); a 4-note full
   chord at velocity 110 already 1.3 dB. Past a few notes the full organ gets denser, not louder; the climax
   loudness has to come from the mix.
4. **The pedal is one registration.** Its soft path is the plenum low-passed (16' + 8' weight), not a recorded
   Subbass; one take per 3 semitones; some 16' pipes settle in pitch during their first seconds (the 16' partial of
   D2 alone reads -8 cents in the first 2 s; the note's period +0.5). The 32' is synthetic and subtle (D1: resultant,
   +0.5 dB in the 16-60 Hz band).
5. **Two rooms.** The takes carry the church's own decay (t60 1.1-1.8 s) and the mixer adds the hall at -5 dB on top
   (CONTRACT 6). By design ("it IS the room"), but the mixer should not add more.
6. **No variation.** One take per pipe; repeated notes are identical (as real pipes nearly are). Legato is key
   overlap: every new note speaks with its full chiff, so slurred soft lines dip 3.1 dB at the joins.

## Files

`instrument.py` (the two instruments and the engine), `organ_prep.py` (inventory, preparation, analysis),
`organ_dsp.py` (swell filter, crossfades, release band match, monotone release, steadying, leveller),
`organ_sub32.py` (the 32'), `organ_calib.py` (writes `calibration.json`), `test_organ.py` (writes
`test_results.json`), `make_audition.py`. Scratch scripts in `_work/` (git-ignored).
