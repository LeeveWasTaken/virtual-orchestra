# cellos: cello section

Instrument id **`cellos`** (`INSTRUMENTS = {"cellos": ...}` in `instrument.py`), family `strings`. Built on the
VSCO 2 CE cello-ensemble recordings, calibrated sample by sample (tuning, onset, level) and played through our own
engine (layer handling, attack alignment, round robins, splicing, legato, tone shaping).

Run from the repository root:

```
python music/instruments/cellos/test_cellos.py       # 125 checks + 19 info rows, ~40 s, exit 0 = pass
python music/instruments/cellos/make_audition.py v3  # audition/cellos_v3.wav, _dry.wav, .png, .json
python music/instruments/cellos/cellos_calibrate.py  # rewrites calibration.json (~40 s); only after changing the engine
```

## Articulations and ranges

| Articulation | Range (sounding MIDI) | What it is | Duration semantics |
| --- | --- | --- | --- |
| `sustain` | 36..79 (C2..G5) | sustained, vibrato (VSCO `susvib`) | held for the duration, 0.4 s release |
| `legato` | 36..79 | same recordings, slurred into from a previous sustained note | see Legato |
| `staccato` | 36..79 | spiccato (VSCO `spic`) | sounds `clip(duration, 0.10, 0.40)` s + 0.2 s release; a later staccato note re-bows and chokes it (60 ms fade, 20 ms after its start) |
| `pizzicato` | 36..79 | pizzicato (VSCO `pizzT`) | rings up to 2.5 s (+0.3 s fade) whatever the written length; re-plucking the same pitch chokes it |
| `tremolo` | 36..79 | bowed tremolo (VSCO `trem`) | like sustain, 0.35 s release |

* C2 is the open C string. The top recordings are F5 (key 77); G5 is reached by +2 semitones of shifting, no
  further (A5 from F5 would be a +4 semitone shift of a section with vibrato: audible formant shift; cellos in this
  theme live far below it). Out-of-range notes raise `PlayabilityError`.
* `max_polyphony = 3` (divisi), `tail = 3.0` s (pizzicato ring). `unpitched = False`, no key map.
* **marcato is not offered**: there are no marcato recordings; a spiccato-on-sustain layer is two different
  strokes with different attack shapes, which is exactly the smeared double attack that had to be removed from the
  short notes (see v1 below). Write an accent as a higher velocity on `sustain` (the loud layer has a natural,
  tamed bow accent) or a `staccato` + `sustain` pair if the score really needs it.

### Params (`NoteEvent.params`)

| Key | Meaning |
| --- | --- |
| `legato: true` | same as articulation `legato` (on a `sustain` note) |
| `detune: cents` | static pitch offset of that note (default 0) |
| `_zone`, `_novar`, `_noalign` | calibration/test hooks only (force one recording, no random variation, no per-note attack alignment) |

### Dynamics

`d(t) = velocity/127 * expr(t)`. Level is linear in dB around the reference: **velocity 96 = 0 dB** (the calibrated
level), 26 dB per unit of d below it (24 for short notes), 20 above it (16 staccato, 10 pizzicato: headroom).
Velocity 30 -> 120 = 18 dB (sustain). Timbre follows the dynamic in two ways: the two recorded layers (`p` files at
d 0.30, `f` files at d 0.85; short notes 0.35/0.80) and a first-order high shelf (-10 dB at d=0 rising to 0 dB at
d=0.55, sustain/trem at 1.2 kHz; staccato -12 dB at 1.5 kHz; pizz -18 dB at 400 Hz; +2..4 dB of bite above f).
Sustained notes **crossfade** the two layers continuously (equal power), so an `expr` crescendo morphs timbre.
Short notes play **one** recording per note, drawn with the same equal-power weights as probabilities (crossfading a
fast and a slow attack smears the stroke into a flam).

### Levels (dry, momentary max)

| Articulation | Reference | Measured |
| --- | --- | --- |
| sustain / legato / tremolo | one note, velocity 96, 2 s: **-20 LUFS** (contract) | -19.97 (sustain), every zone -20.0 in closed loop |
| staccato | a running line of eighths at velocity 96: **-21 LUFS** (single note ~ -24) | -20.84 |
| pizzicato | a running line of eighths at velocity 96: **-22 LUFS** (single note ~ -25) | -22.02 |

The contract fixes the level of the reference articulation only. Short notes are calibrated as a *line* because
that is how they are used (the ostinato) and because a single spiccato/pizz note has an 11-16 dB peak-to-loudness
ratio: normalised alone to -20 LUFS, a velocity-127 three-note staccato chord peaked at **+2.7 dBFS** (pizz +3.0).
As a line, spiccato and pizzicato sit 1-2 dB under sustained bowing at the same velocity, which is also what real
players produce. The mixer sets the balance anyway.

### Timing (important for the score)

* **Short notes put their perceptual attack exactly on the event start.** A bowed spiccato starts with a faint
  scrape (the bow catching the string) and builds for ~110 ms (median, energy start -> peak); a pizz for ~66 ms.
  The engine places the *perceptual attack time* (PAT: mean of the -15/-12/-9 dB crossings of a 10 ms envelope of the
  signal below 1.5 kHz, `cellos_dsp.attack_points`) on the beat; the scrape before it sounds up to ~45 ms early
  (median 28 ms spiccato, 10 ms pizz). Every rendered short note is measured and placed (calibrated per file, then
  corrected per note by at most 15 ms for transposition, tone shelf and attack-trim variation). **Write short notes
  on the grid; do not add negative delays.**
* Sustained notes start where their recorded energy starts (4 ms pre-roll). Soft (`p`) sustains swell in over
  ~0.4 s (median; recorded bowing), loud ones reach their level in ~60 ms.

### Legato

A `legato` note (or `params.legato`) whose start is within 40 ms of a previous sustained note's end is slurred: the
new recording enters after its attack *and* after its recorded start accent, with an 80 ms equal-power crossfade
against the old note (which then stops). No re-articulation, no click (worst click score 5.4 dB, limit 12). The first
note of a phrase plays its normal attack.

## Sources and licence

* **VSCO 2 Community Edition** (Versilian Studios), **CC0 1.0**, resolved with `core.paths.library("vsco2ce")`.
  SFZ files read: `CelloEnsSusVib.sfz`, `CelloEnsTrem.sfz`, `CelloEnsSpic.sfz`, `CelloEnsPizz.sfz` (key mapping =
  `pitch_keycenter`), `CelloEns-KS.sfz` (lists the same four folders), `CelloEnsSusVib-Quiet.sfz` (= the `susvib` v1
  files). WAVs: `Strings/Cello Section/susvib/` (27), `trem/` (25), `spic/` (52), `pizzT/` (52).
  Dynamic layer and round robin from the file names (`_v1_` = p, `_v2_`/`_v3_` = f, `_RR1/2`, `_1/_2`).
* No VCSL files, no other source. Everything else (calibration, YIN, splicing, alignment, tone shaping) is our own
  code. `render_notes` is adapted from `core.sampler.Sampler.render_notes` (copied into `instrument.py` and changed;
  core is untouched); `core.resample.resample` does all pitch shifting (windowed sinc, no aliasing).
* **Not used** (`calibration.json`, `use: false` with the reason): 10 pizzicato files whose pitch wanders inside the
  note more than a constant correction can fix (YIN spread > 16.5 cents, or > 6 cents while also > 30 cents off;
  e.g. `pizzT_E1_v1_RR1`: mean +13, spread 23 cents; `pizzT_G1_v1_RR2` glides from -55 to -10 cents), and
  `trem_E1_v1_1.wav` (soft E2 tremolo, recorded 36 dB under the others: YIN aperiodicity 0.48, mostly bow noise).
  145 of 156 files are played.
* **Mislabeled file**: the SFZ maps `trem_B2_v2_1.wav` to key 59, but it sounds B2 = MIDI 47 (harmonics at
  246/370/505/623 Hz; YIN periodic only at 47). It is the missing loud B1-zone tremolo, and is used as such
  (`ROOT_OVERRIDE` in `cellos_calibrate.py`).

## Calibration (`calibration.json`, written by `cellos_calibrate.py`)

Per file: sounding root, tuning error (YIN, cents), alignment point, energy start, attack end, recorded start accent,
release start, stable region for splicing, level wobble, gain to the reference (closed loop through the instrument:
each zone rendered alone at velocity 96, two passes; every zone lands at -20.0 LUFS), plus `art_gain_db` for the
short-note line levels.

| Family | Files used | Tuning correction (YIN) | measure_f0 on the same files | Raw loudness spread per layer (p / f) |
| --- | --- | --- | --- | --- |
| sustain | 27/27 | -4.0 .. +1.4 cents | -4.9 .. +24.6 | 5.6 / 5.9 dB |
| tremolo | 24/25 | -5.1 .. +19.2 | -52.5 .. +68.8 | 7.5 / 4.7 dB (soft files recorded ~30 dB lower) |
| spiccato | 52/52 | -6.0 .. +14.0 | -21.9 .. +24.1 | 8.7 / 8.2 dB |
| pizzicato | 42/52 | -19.5 .. +17.0 | -31.5 .. +22.1 | 17.9 / 10.3 dB |

The VSCO cello *sustains* are well tuned (within 4 cents); the large errors a single-peak measurement suggests are
the measurement (next section). The short notes really are off per take: spiccato up to 14 cents, pizzicato up
to 20 (and up to 50 in the takes that are not used).

### Pitch measurement: the one contract exception

`standard_battery` measures pitch with `core.analysis.measure_f0` (the highest spectral peak near f0). For a
*section* that peak is not the pitch: several detuned players plus vibrato (sidebands at +-5.5 Hz = +-60 cents at
E3), tremolo amplitude modulation (sidebands at +-8..12 Hz) and short decaying notes smear and split it. Evidence:

* On synthetic 8-player sections with vibrato (and tremolo AM) and an exactly known mean pitch,
  `measure_f0` errs **6.5-11 cents RMS (max 12-33)**, a harmonic-comb estimator 7.6, **YIN 1.0-1.2 (max 2.7-3.7)**
  (`test_cellos.py`, "estimator validation", 12 synthetic sections; a 24-section development run gave the same picture).
* On our final renders at the battery's own 50 probes, `measure_f0` reads -50.8 .. +40.1 cents (25 of 50 outside
  +-5) while YIN reads within +-4.1 (47 of 50 within +-1.5). On the raw sustain files it reported +24.6 cents for a file
  YIN puts at -0.2 and that a long-window comb puts at +2.5.

Tuning by `measure_f0` would have detuned correct samples by up to a quarter tone to please the meter. So:
`standard_battery(..., skip=("pitch",))`, and the same probes (every 5 semitones, all five articulations), same
windows (0.12-2.0 s sustained, 0.03-0.6 s short), same **+-5 cent** tolerance are checked with YIN
(`cellos_dsp.yin_mean`, energy- and periodicity-weighted). `measure_f0`'s value is kept beside every probe in
`test_results.json` as info. The target is unchanged; only the meter is.

## Measurements (final, v3; `test_results.json`)

| Measurement | Value | Limit |
| --- | --- | --- |
| Pitch, worst probe (YIN), 50 probes / 5 articulations | 4.13 cents (tremolo D#3); typical < 1.5 | +-5 |
| Reference level, sustain velocity 96, 2 s (median over the range) | -19.97 LUFS (M max) | -20 +-2 |
| Loudness spread across the range (every 3 semitones) | sustain 1.42, tremolo 0.32, staccato 0.57, pizz 0.62 dB | <= 6 |
| Dynamic range velocity 30 -> 120 | sustain 18.1, staccato 15.4, pizz 17.0 dB | >= 10 (15-25 strings) |
| Timbre, spectral centroid ratio velocity 120 / 30 | sustain 1.29, staccato 1.26 (D2 1.30, D4 1.83), pizz 1.23 (D2 **0.70**, D4 1.22) | >= 1.25 / 1.2 |
| Crescendo pp -> ff on one note (expr) | +16.8 dB, no dip (0.0 dB), centroid x1.73 | |
| Peaks: 3-note ff chord + run, sustain / staccato / pizz | -1.69 / -3.36 / -2.28 dBFS (true peak -1.68 / -3.30 / -2.28) | < -1 / < -0.5 |
| Peak, single note velocity 127 | -5.71 dBFS | <= -3 |
| DC | 6e-7 | < 1e-3 |
| Clicks at note-off (all articulations) / legato junctions | <= 2.7 / <= 5.4 dB | < 12 |
| Note starts: steepest step in the first ms / the sound's own (all 145 recordings) | 1.12 | <= 1.5 |
| Release, sustain / tremolo | t60 0.39 / 0.35 s, no re-swell, ends at silence | |
| Staccato attack (PAT) vs grid, 80 isolated notes, all RRs, 5 registers, vel 55-112 | mean 0.00, std 0.29, worst 1.88 ms | |
| Staccato attack in the dense 16th ostinato (64 notes, chokes + RR active) | worst 0.04 ms | <= 5 |
| Staccato energy start (bow scrape) before the grid | mean -31.8 ms, earliest -45, latest -16.6 | |
| Staccato body (-6 dB point) after the grid | 25.4 +- 14.5 ms (natural stroke-to-stroke variety) | info |
| Ostinato evenness: per-note peak std at equal velocity | 1.29 dB (accent +20 velocity = +2.4 dB) | <= 1.6 |
| Repeated D3 spiccato x16: max waveform correlation of neighbours | 0.47 (mean 0.20); 7 distinct recordings | < 0.97; >= 4 |
| 20 s held notes (spliced past the recording): slow level range / loop periodicity | 1.9-2.9 dB / autocorr <= 0.30, 0 clicks | <= 4 / < 0.6 |
| Legato joins at equal velocity (21 joins, 50 ms loudness) | worst bump +4.1, worst dip -3.1 dB | +-4.5 |
| Loud sustain start accent over the held level | mean 1.8, worst 2.7 dB | <= 3.5 |
| Section vibrato (composite, YIN) | p 4.7 Hz +-4.4 cents, f 5.5 Hz +-6.7 cents | |
| Speed: 120 s of 16th ostinato / of 3-voice legato chords | 3.5-4.9 / 6.7-10.0 s | < 30 |
| Full test run | ~40 s, one process | < 3 min |

## Iterations (before -> after)

Before v1 (building the engine, numbers from the development runs):
* Tuning: single-peak `measure_f0` suggested errors up to 25 cents on sustains and 70 on tremolos; a synthetic
  check showed the meter, not the samples, was wrong -> YIN tuning (see above).
* ff headroom (battery, 3-note sustain chord at velocity 127): -0.69 -> -2.16 dBFS by flattening the level slope
  above velocity 96 (26 -> 20 dB per unit). Short notes: single-note calibration -> line calibration,
  ff chord +2.72 -> -2.34 dBFS (staccato), +2.97 -> -3.00 (pizz).
* Short-note alignment: on the -15 dB point of a 2 ms envelope the stroke's body landed 29 ms late and the point
  itself jittered by up to +-6 ms (it sits on the wiggly attack ramp); on the -30 dB point (energy start) the body
  landed 50 +- 16 ms late. -> Align the perceptual attack time instead (body now 25 ms after the beat). Crossfading the
  two dynamic layers of a short note put its attack anywhere within 14-24 ms (two different attack shapes) ->
  one recording per short note.

**v1 -> v2: the weakest point was short-note timing** (v1: 5 failing rows of 136). Calibrated per-file alignment is
exact at the file's own key, but transposition (in-between keys, borrowed neighbour zones) and the tone shelf move
the attack. v2 measures every rendered short note and places its PAT on the event start.
* staccato PAT spread 2.38 -> **0.21 ms** std, worst 8.48 -> **1.42 ms** (80 isolated notes)
* dense 16th ostinato, worst attack offset 8.46 -> **0.04 ms**
* pizzicato timbre vs velocity (centroid ratio, D3) 1.13 -> **1.23** (shelf -12 dB @ 700 Hz -> -18 dB @ 400 Hz,
  ff shelf balanced against headroom: pizz ff chord -2.42 -> -2.23 dBFS)
* result: all checks pass (0 of 140 rows failing).

**v2 -> v3: the weakest point was the smoothness of held and slurred notes.** The loud sustain recordings begin
with a 3-6 dB bow accent lasting 0.2-0.7 s, and legato entries landed inside it (every slurred note re-accented).
v3 tames recorded start accents to +2 dB (sustain) / +2.5 dB (tremolo), enters legato notes after the accent, and
shortens the slur crossfade 100 -> 80 ms.
* loud sustain start accent: mean 2.7 -> **1.8 dB**, worst 4.4 -> **2.7 dB** (15 pitches, velocity 110)
* legato joins at equal velocity (the same 3 phrases measured before and after; the test's "legato joins" checks
  now guard it): worst bump +4.8 -> **+4.1 dB**
  (leitmotif phrase +4.8 -> **+2.8**), worst dip -3.8 -> **-3.5 dB**
* time for the new pitch to take over at a slur: 46-89 -> **38-71 ms**
* result: all 124 checks pass (3 new checks: legato bump, legato dip, sustain accent; 143 report rows).
* also in v3: two pizzicato takes that are far off *and* glide (`pizzT_G1_v1_RR2` -52 cents, `pizzT_D4_v1_RR2`
  +32) are no longer corrected but dropped (a constant correction leaves their tails 30-40 cents out); 31 files
  are trimmed so tightly that their first sample is already -17..-40 dB under the peak, so a note that plays from
  the file start now ramps the file's first 0.8 ms in (new check "note starts": 1.12, limit 1.5; 125 checks pass).
  The final staccato attack spread is 0.29 ms std, worst 1.88 ms.
* audition click scan (`find_clicks`, v3 JSON): 3 hits at 15.3-15.7 dB, all at pizzicato onsets (+-2.5 ms): the
  pluck snap. Scored the same way, the 16 pizz onsets of that line give -6..+16 dB (median 9), spiccato onsets
  about 0: these are percussive attacks, not artifacts (v1/v2 drew other takes and stayed under the threshold).

Auditions: `audition/cellos_v1.png/.json`, `cellos_v2.*`, `cellos_v3.*` (WAVs and PNGs are regenerable, git-ignored).
Sections: scale, staccato run, D minor chord, crescendo, leitmotif legato (D3), the ostinato (D D D F D D E D in 16ths
on D2 and D3, a crescendo bar, eighths), the leitmotif in the tenor register (D4, legato with swells), pizzicato
walking line, tremolo crescendo pp -> ff and a tremolo dyad, a 12 s held D2 (spliced), a soft chord.

## Self-critique: how real is it?

I cannot listen; this is reasoned from the measurements above and from what real cello sections do.

**Likely convincing**
* *Spiccato ostinato* (the theme's engine). Real recordings, 52 of them, played at their measured pitch; every
  stroke's perceptual attack on the grid within 1.5 ms (a real section spreads 10-30 ms); level evenness 1.3 dB at
  equal velocity; never the same recording twice in a row, about 7 distinct recordings in 16 repeated notes
  (2 RRs x 2 layers per zone + the neighbouring zone), plus +-0.5 dB, +-0.8 cent and +-0.6 dB brightness of
  per-note variation. The bow scrape sounding ~30 ms before the beat is what players do. The body of the stroke still
  varies by +-14 ms between recordings: that is real stroke-to-stroke variety, and it is what keeps it from sounding
  like a drum machine.
* *Sustain*. Real vibrato (composite 5.5 Hz, +-6.7 cents at f, slower and narrower at p, as in a real section),
  sample-accurate tuning, even loudness over the range (1.4 dB), a crescendo that brightens (centroid x1.7) as well
  as swells, long notes that neither pulse nor click when held past the recording (random-point splicing of a
  level-flattened stable region, no loop period: autocorrelation <= 0.30).

**Weaker**
* *Legato* is a crossfade between separately recorded notes, not a recorded slur: no finger-slide, no interval-
  specific transition, the bow never "changes". Smooth (no clicks, joins within +-4 dB) but generic; fine for the
  leitmotif in a full orchestra, exposed it will sound like a well-made sample patch, not a player.
* *Only two recorded dynamics.* pp is a darkened p recording, ff is the f recording with a shelf: a real section's
  pp (sul tasto, no vibrato) and fff (bow noise, digging in) are not there. Releases are a synthetic 0.4 s fade over
  the sustain (the library has no release samples); the hall reverb hides most of that.
* *Pizzicato*: 10 of 52 recordings were too unstable in pitch to use, so the E2 zone has a single (loud)
  recording and borrows its neighbours; in the low register the soft recordings are *brighter* than the loud ones
  (finger noise vs. a bigger fundamental, centroid ratio 0.70 at D2), so a velocity crescendo of low pizz grows in
  level more than in brightness.
* *Section size*: a chamber-orchestra library: lighter and more transparent than a 10-12-player film section. Good
  for a dark, intimate sound; for the climax the theme needs the basses and brass underneath.

**Top known flaws / what to improve next**
1. Legato without recorded transitions (crossfade only). Next: a short (20-40 ms) synthetic portamento on the
   incoming note for intervals of a third or more at slow tempi, via a time-varying resampler.
2. Two dynamic layers, synthetic releases. Next: derive a non-vibrato pp from the p layer (vibrato-depth reduction
   with the YIN track), and capture the recorded release tails at the ends of the files for short sustains.
3. Low-register pizzicato dynamics (timbre inverted at D2) and thin round robin around E2.
4. Slow pitch drift inside long sustains is not corrected (YIN track: 2-9 cents peak-to-peak over a file); a
   time-varying de-drift would make held chords against piano/synth even steadier.

## Files

| File | Purpose |
| --- | --- |
| `instrument.py` | `Cellos` (subclass of `core.sampler.Sampler`), `INSTRUMENTS` |
| `cellos_samples.py` | sample inventory from the VSCO SFZ files |
| `cellos_dsp.py` | envelopes, YIN pitch, attack points (PAT), accent taming, region flattening, splicing, tone shelf |
| `cellos_calibrate.py` | writes `calibration.json` (phase 1 raw analysis, phase 2 closed loop) |
| `calibration.json` | per-file tuning, alignment, levels, regions (committed) |
| `test_cellos.py` -> `test_results.json` | standard battery (26 checks, pitch step replaced, see above) + 99 instrument checks + 19 info rows |
| `make_audition.py` -> `audition/` | auditions; JSON of every version kept (PNGs git-ignored) |
