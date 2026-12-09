# drums: taiko, bass_drum, snare

Key-mapped (unpitched) percussion for the GRAVELUCK theme: a taiko ensemble that drives the build and the
climax, a concert bass drum (gran cassa) for cavernous accents and swells, and an orchestral snare for the
martial edge at the climax.

```
python music/instruments/drums/test_drums.py      # 399 checks, exit 0, ~60-80 s, one process
python music/instruments/drums/make_audition.py   # audition/<id>_v5.* (tag = VERSION)
```

## Key maps, articulations, ranges

| id | key | sound | articulations |
| --- | --- | --- | --- |
| `taiko` | 36 | o-daiko, big low drum, centre | hit, roll |
| | 38 | chu-daiko centre | hit, roll |
| | 39 | chu-daiko rim click (ka) | hit |
| | 41 | shime-daiko, small, high, tight | hit, roll |
| | 43 | ensemble hit (o-daiko + shime + 2 chu-daiko + a second big drum, 4-20 ms apart, panned) | hit |
| `bass_drum` | 35 | concert bass drum (gran cassa) | hit, roll, choke |
| `snare` | 38 | snares on | hit, roll |
| | 40 | rimshot | hit |
| | 37 | snares off (field drum / tom-like) | hit, roll |

`KEYMAP` dicts live on the classes (`Taiko.KEYMAP` ...) and in `instrument.py: KEYMAP`. `problems()` rejects
unmapped keys, fractional keys and articulations a key does not have (`PlayabilityError`).

| id | ranges (articulation: keys) | max_polyphony | tail |
| --- | --- | --- | --- |
| taiko | hit 36..43, roll 36..41 (mapped keys only) | 8 | 3.0 s |
| bass_drum | hit / roll / choke 35 | 2 | 6.0 s |
| snare | hit 37..40, roll 37..38 (mapped keys only) | 2 | 1.5 s |

**Semantics.** `hit` rings out naturally (the event duration is ignored). `roll` lasts the event's duration,
follows `velocity/127 * expr(t)` (write crescendos and swells with `expr`; the timbre moves through the
recorded dynamic layers as well as the level), then stops and rings out (snare: the take's own recorded stop;
bass drum: a recorded release take; taiko: the last strokes decay). `choke` (bass drum) = hit, damped by hand
at the event end (0.14 s to silence). A roll swell into a hit works: end the roll where the hit starts.
**Params:** none. Velocity scales loudness *and* brightness on every key.

## Levels (dry, momentary-max loudness of one hit)

Velocity curve (all keys): level = (v/96)^1.6 below 96, (v/96)^1.2 above (v30 = -16 dB, v64 = -5.6 dB,
v127 = +2.9 dB re v96). Every sample is normalised by its own measured loudness, and each key gets a trim
measured once per process on fixed-seed renders (deterministic; values in `calibration.json`).

| key | target v96 | measured v96 (M max / peak) | note |
| --- | --- | --- | --- |
| taiko 36 o-daiko | -20 | -19.8 LUFS / -6.5 dBFS | |
| taiko 38 chu-daiko | -20 | -20.5 / -7.0 | |
| taiko 39 ka | **-28** | -28.1 / -7.3 | exception, see below |
| taiko 41 shime | -21 | -20.9 / -7.1 | |
| taiko 43 ensemble | -20 | -19.9 / -7.3 | |
| bass_drum 35 | -20 | -20.2 / -7.8 | |
| snare 38 / 40 / 37 | -20 | -20.2 / -19.8 / -20.2 LUFS | peaks -6.7 / -7.0 / -7.4 |

**Ka exception (-28 LUFS).** A ~60 ms rim click has a crest factor of ~21 dB: a 400 ms loudness window
averages it far below how loud it sounds. At -20 LUFS its peak would be +3 dBFS at v127. It is calibrated
instead so its peak matches the other drums (v96 peak -7.3 dBFS vs -6.5..-7.8). The battery's "loudness"
check is skipped for key 39 and replaced by a check at -28 +-2.

**Headroom.** Single strokes at v127 stay <= -3.2 dBFS (a crest cap, a few ms of transient limiting:
`cap_crest`, 12.8-14 dB above the stroke's own loudness; ka 21 dB). Several ff strokes at once (taiko unison,
a flam) sum higher, so every instrument ends in a **safety bus limiter** (-1.8 dBFS, 3 ms look-ahead, smooth
gain curve, 80 ms release; `drums_engine.bus_limit`). It is idle for single strokes; in the auditions it
reduces at most 2.6 dB (taiko groove downbeats: o-daiko + chu-daiko + shime together), 1.6 dB (bass drum roll
at v127 landing on an ff hit), 0 dB (snare).

## How it is built (sources, licence, our code)

Libraries: **VSCO 2 CE** (`library("vsco2ce")`) and **VCSL** (`library("vcsl")`), both **CC0 1.0**.
Everything else is our own code (CC0 like the rest of the project).

* **bass_drum** - VCSL `Membranophones/Struck Membranophones/Bass Drum 2/`: `bassdrum_hit_{pp1,pp2,mp1,mp2,
  mf1,mf2,f,ff}.wav` (4 layers x 2 takes; f and ff, one take each, form the top layer) - a large undamped gran
  cassa, fundamental 43 Hz, natural T60 ~7 s, shortened to ~3.8 s (tail fits in 6 s). Rolls:
  `bassdrum_roll_{pp,mp,mf,ff}.wav` with the recorded releases `bassdrum_roll_{..}_rel.wav`.
  Not used: Bass Drum 1 / VSCO `BDrumNewhit` (a smaller, tighter 85 Hz drum with 0.5 s decay - mixing it with
  the 43 Hz gran cassa would make two different drums alternate), `bassdrum_rub*`, the legacy bass drums.
* **snare** - VCSL `Snare Drum, Modern 1/`: `Snare2_HitSN_v{3,5,6,7,9}_rr{1,2}_Mid.wav` (5 layers x 2),
  `Snare2_HitNS_v{2,4,5,6}_rr{1,2}_Mid.wav`, rolls `Snare2_rollSN_{v2_rr1,v4_rr1,v5_rr2}_Mid.wav`,
  `Snare2_rollNS_v{2,3,4,5}_rr1_Mid.wav`; VSCO 2 CE `Percussion/Snare2-HitNS_v{1,3,5,6}_rr{1,2}_Sum.wav` (the
  same drum's snares-off strokes, other mic sum, used as alternating round robins for key 37); rimshot VCSL
  `Snare Drum, Modern 3/Snare4_rimshot_v{2,4}_rr{1,2}_Mid.wav` (a different snare: Modern 1 has no rimshots).
* **taiko** - there are no taiko samples. Hybrid of samples and synthesis:
  * o-daiko / chu-daiko: VSCO 2 CE `VSCO 1 Percussion/drums/other/ethnic/giant/sticks/EthnicLargeSticks_hit_
    {ppp_1,ppp_2,pp_1,p_1,mp_1,mf_1,mf_2,f_1,f_2,fff_1}.wav` - a giant ethnic drum struck with sticks (modes
    66 / 110 / 131 Hz, the 110 Hz mode glides 126 -> 110 Hz after the strike: taiko-like). 4 layers.
    Chu-daiko = the take at its own pitch (main mode A2) + a procedural shell/air ring at 110 Hz that blooms
    (tau 0.1 s) as the head's mode fades (T60 ~1 s). O-daiko = the take -4 semitones (its (1,1) mode on F2
    87 Hz), its weak own low mode high-passed away (72 Hz, 4th order) and replaced by a **synthesised (0,1)
    membrane mode on A1 = 55 Hz** (ratio 1.59 to the 87 Hz mode = an ideal membrane's), T60 2.4 s, starting
    3-13 % sharp and gliding down in ~70 ms (tension modulation; more glide when harder), plus a blooming
    87 Hz ring. Energy at 40-80 Hz dominates (octave band 40-80 Hz = -1 dB of the total at v110).
  * ka: `.../giant/EthnicLargeStick_rimshot_{1,2,3}.wav` (stick on the giant drum's rim), high-passed and
    shortened to ~60 ms, plus a procedural wood "knock": 4 damped shell modes (620/1150/1780/2600 Hz, 10-30 ms)
    excited by the click itself; the knock/click ratio falls with velocity (soft = duller, hard = cracks).
  * shime: small snares-off drums tuned up to F4 (~349 Hz) and tightened (extra decay, tau 70 ms): VCSL
    `Snare2_HitNS_v{2,4,5,6}_rr{1,2}_Mid.wav` +8 st and VCSL `Legacy Snares/drum1/snare1_nosnare_*.wav`
    (14 takes) +10.2 st in one round-robin pool.
  * ensemble (43): o-daiko on the grid (centre), shime +4..9 ms (left), chu-daiko +6..11 ms (left), a second
    chu-daiko 1.5 st higher +10..16 ms (right), a second big drum 1.5 st lower +13..20 ms (right of centre);
    constant-power panning (width 0.7). Different sizes on purpose (see v4).
  * rolls: single strokes (o-daiko 10.5/s, chu 13/s, shime 18/s), alternating hands (left -0.5 dB), timing
    scatter 2.5 / 1.8 / 1.5 ms, each stroke damped by the next (tau 0.3 / 0.07 s), small detune only; under
    the o-daiko roll ONE continuous 55 Hz membrane oscillator whose amplitude is fed by the strokes
    (`drums_synth.ring_roll`) - separate per-stroke booms would add with random phases and wobble.
  * Not used: Frame Drum, Tom 1/2, Legacy Toms, Cajon, LogDrum (tested: tom/tenor stick hits sound like a drum
    kit; the frame drum glides nicely but is thin), the giant drum's mallet and hand takes.

**Sample preparation** (`drums_engine.prepare`, cached): optional pitch shift (`core.resample`, windowed
sinc), filters, onset found on the filtered take (first sample 30 dB under the peak) and trimmed to 1 ms
before it under a raised-cosine fade-in (every stroke's energy onset lands 0.4-1.6 ms after the event start),
optional extra decay, a natural exponential tail fade between -40 and -62 dB re the peak (takes cut off in
the source are faded over their last 30 %), a band-limited **declicker** for ticks in a decay, crest cap.

**Round robins / no machine gun.** Per stroke: dithered layer choice (and +-8..12 velocity scatter that
borrows neighbour layers), a take from a different *source group* than the previous stroke (takes the
library ships as rr1/rr2 that are near-identical share a group), 4 detune variants (+-8..18 cents; ka +-40),
a random "strike position" peaking EQ (+-0.8..1.5 dB, 0.5-3 kHz), +-0.25 dB level jitter, velocity tilt shelf.

**Sample rolls** (snare, bass drum): one take per dynamic layer; the take nearest the current dynamic plays
alone and neighbours crossfade over 0.3 s when the dynamic crosses their midpoint (a held 50/50 mix of two
takes sounds like two drummers flamming); the take's opening accent is skipped (the roll starts at the written
dynamic, snare: articulated by a single stroke 6 dB under a hit); longer than the take = random-length,
random-position segments with equal-power crossfades (no fixed loop); a slow leveller (0.2-0.25 s vs 4 s
trend) evens out player wander and the bass drum's two-head beating; the release is the take's recorded stop
(snare) or the recorded release take (bass drum).

## Tests (`test_drums.py`, 399 rows, 0 failures)

`core.testkit.standard_battery` runs **once per key** through a one-key view of the instrument (the battery
probes pitches across a range; on a key map most of them are unmapped keys). Skipped there, done here:
`pitch` (unpitched), `determinism` (the battery's second note is key +- 2: unmapped; replaced by groove
determinism across seeds and processes), and `loudness` for the ka only (exception above).
Own checks: key-map playability; onset timing of every key x articulation x velocity (0..3 ms); tails end
below -70 dBFS and contain no ticks; bass drum release with 50 ms windows; round-robin level spread (8 hits,
worst of 3 seeds); machine-gun attack correlation; velocity curve monotonic (16 steps) and brighter when
harder; roll evenness (4 s and 12 s, 0.3-4 Hz envelope fluctuation, mean of 3 seeds) and loop-pulse peak;
crescendo rolls rise >= 12 dB without dips; roll into a hit without a gap; roll note-off clicks at v40/v127;
choke >= 40 dB down after 180 ms; grooves: determinism, seed variety, peak / true peak, DC, clicks outside
strokes; simultaneous ff strokes; ensemble spread in time and space; every prepared sample free of ticks and
starting on the grid; run time.

**Core update (lead):** `release_report` now uses 50 ms windows - the battery's release check runs for the
bass drum again (it used to be skipped because 10 ms windows read the 43 + 61 Hz modal beating as 10 dB
"re-swells"); my own 50 ms check is kept as an extra at v40/v100/v127. `find_clicks` now compares with the
loudest frame within +-30 ms: that version misses a *pair* of ticks 12 ms apart (each hides the other), which
is exactly the giant drum's p_1 defect, so this folder keeps a copy of the original median-based detector
(`drums_engine.spike_scan`) for its declicker and its click tests (stricter).

## Measurements (current = v5)

| | taiko 36 | 38 | 39 | 41 | 43 | bass 35 | snare 38 | 40 | 37 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| v30 -> v120 (dB) | 18.0 | 20.4 | 24.0 | 18.3 | 18.6 | 18.4 | 19.1 | 18.0 | 18.4 |
| v8 -> v127 (dB) | 37.0 | 38.4 | 44.7 | 37.6 | 37.7 | 37.4 | 38.0 | 37.1 | 37.5 |
| peak, single v127 (dBFS) | -3.2 | -3.4 | -3.3 | -3.3 | -5.2 | -3.5 | -3.7 | -4.0 | -4.2 |
| centroid v32 / v127 (Hz) | 68 / 80 | 91 / 149 | 1250 / 1511 | 375 / 359 * | 78 / 114 | 50 / 66 | 732 / 1196 | 825 / 1324 | 222 / 227 * |
| attack HF share v32 -> v127 (dB) | +23.0 | +23.6 | +1.9 | +2.2 | +14.7 | +18.6 | -1.7 | -0.2 | +7.1 |
| RR spread v96, 8 hits (dB) | 1.27 | 1.01 | 1.69 | 1.83 | 1.24 | 0.51 | 0.58 | 1.52 | 0.50 |
| successive-attack correlation | 0.28 | 0.37 | 0.29 | 0.35 | 0.21 | 0.48 | 0.33 | 0.36 | 0.28 |
| roll evenness 4 s / 12 s (dB) | 0.27 / 0.23 | 0.49 / 0.39 | - | 0.52 / 0.46 | - | 0.34 / 0.49 | 0.43 / 0.61 | - | 1.28 / 1.07 |
| crescendo roll rise (dB) | 18.8 | 17.0 | - | 18.0 | - | 19.1 | 19.0 | - | 17.6 |
| hit T60 (s) | 2.0 | 0.96 | <0.3 | <0.3 | 2.0 | 3.8 | <0.3 | 0.49 | <0.3 |
| attack prominence 200 Hz-4 kHz, v110 (dB) | 27.1 | 26.9 | | | 26.8 | 21.6 | | | |

\* tonal drums: the centroid sits on the fundamental; their brightness shows in the attack's >2 kHz share
(the test accepts either). Worst onset deviation from 1 ms: 0.29 / 0.60 / 0.47 ms. References measured on
the raw library: successive different takes correlate 0.26-0.53; recorded roll evenness 0.78 dB (snare),
2.05 dB (bass drum mf), 1.95 dB (snares-off); attack prominence giant drum f 29.5-31.5 dB, Bass Drum 2 ff
15.4 dB. Auditions (dry, v5): taiko 79.7 s, M max -12.5 LUFS, peak -1.8 dBFS; bass drum 46.1 s, -15.6 LUFS,
-1.8 dBFS; snare 52.1 s, -14.7 LUFS, -3.7 dBFS; clicks outside strokes 0 / 0 / 0.

## Iterations (before -> after)

**Before v1 (while building; each found with a measurement):**
* Snare rolls started with the take's recorded opening accent: v96 roll M max -11.9 LUFS for a -21 body
  -> settled start point + a light articulating stroke: -18.4.
* Bass drum roll release was normalised twice: release +20 dB above the roll (v30 roll M max -17.6) -> -34.7.
* Ka at -21 LUFS peaked at +5.2 dBFS (v127) -> peak-matched calibration (above).
* Roll evenness: holding two takes 50/50 between layers made the rolls flam (snares-off textures alone 1.28 /
  0.61 dB, mixed 2.20 dB; bass drum 1.53 dB) -> nearest take + midpoint crossfades: 1.28 / 0.34 dB. Chu-daiko
  stroke roll: overlapping same-pitch tails beat (detune +-14 c) -> stroke damping, detune x0.3, scatter
  1.8 ms. (The evenness metric itself had a zero-phase-filter edge artefact that read 1.2-3.0 dB on any 4 s
  roll; fixed by evaluating 0.25 s inside the window and averaging 3 seeds.)

**v1 -> v2: ticks.** The taiko audition had 10 clicks that no stroke explains (16-30 dB HF spikes 135-160 ms
after soft chu-daiko / ensemble hits). Cause: the source take `EthnicLargeSticks_hit_p_1.wav` has two ticks
at 134 and 146 ms (30.6 / 28.2 dB), `f_1` one at 294 ms (17.6 dB). Fix: band-limited declicker in sample
preparation. Clicks outside strokes 10 -> 0; prepared samples with spikes 3/61 -> 0. Also fixed: the bus
limiter's gain ramp was zero-padded at the buffer edges (reported -5.9 dB, and a note at t = 0 would have been
faded when the limiter was active elsewhere) -> edge-padded; true worst reduction 2.3 dB (taiko), 1.2 dB (bass).

**v2 -> v3: machine gun.** New metric: correlation of successive strokes' >1 kHz attacks (first 40 ms; real
different takes 0.26-0.53). Shime 0.89 and snares-off 0.90, with 64 % of stroke pairs > 0.9: the library's
`Snare2_HitNS` rr1/rr2 are near-identical (0.95 between them). Fix: source groups, the Legacy drum1's 14
distinct snares-off strokes in the shime pool, the same drum's VSCO "Sum" takes alternating with the "Mid"
takes for key 37, bass drum f/ff merged into one two-take layer, velocity scatter, wider bass drum detune.
After (worst of v50/96/120): shime 0.35 / 11.7 %, snares-off 0.28 / 20.8 %, bass drum 0.61 -> 0.48 / 27 ->
22.5 % (at v96: 0.32 / 7.5 %).

**v3 -> v4: ensemble consistency.** The ensemble hit's level wandered (std 0.8 dB, 8-hit spread 1.7-3.3 dB
over 3 seeds, one seed above the +-1.5 dB limit): two chu-daiko and two big drums of the *same* pitch struck
4-20 ms apart cancel or add at random. Fix: the second chu-daiko 1.5 st higher, the second big drum 1.5 st
lower (other drum sizes), component velocity jitter +-4 -> +-2 %. After: std 0.37-0.50 dB, spread 0.8-2.1 dB;
the round-robin test now takes the worst of 3 seeds.

**v4 -> v5: chu-daiko consistency.** The chu-daiko had the largest single-drum level wander (v50 std 0.62 dB,
worst spread 2.09 dB over 4 seeds): its procedural ring (110 Hz) started under the take's own 110 Hz mode with
a random phase relation. The ring now blooms with tau 0.1 s (was 0.04) as the head's mode fades: std 0.46 dB,
spread 1.61 dB (test: 1.61 / 0.50).

## Self-critique (I cannot listen: this is reasoned from measurements, spectrograms and drum acoustics)

* **bass_drum - probably the most convincing.** Real takes of a large gran cassa (43 Hz, long decay), real roll
  takes and recorded releases, 4 layers, swells that morph timbre. Weak spots: only one take each at f and ff
  (now alternating with each other), the slow leveller makes rolls more even than the player was (2.05 ->
  0.34 dB) - the two-head "wow" is mostly gone; the choke is an envelope, not a recorded mute; the decay was
  shortened from T60 ~7 s to ~3.8 s.
* **snare - convincing for an orchestral snare.** Real concert snare with 5 layers, real buzz rolls with their
  recorded stops, crescendo through 3 roll takes. Weak spots: the rimshot is a different snare (Modern 3,
  ringier, wide stereo), key 37 alternates two mic perspectives of the same strokes (slightly different room),
  ff transients are limited ~1.5 dB for headroom, and the 2-take layers rely on detune/EQ for variety.
* **taiko - the riskiest; likely reads as "big cinematic drum ensemble" more than as authentic Japanese taiko.**
  The source is not a taiko (a giant ethnic drum with sticks), pitch-shifted and filtered. The o-daiko's
  enormity is a synthesised 55 Hz decaying sine with a glide: physically motivated and clean, but on a full
  range system it may sound slightly "trailer/808"; on small speakers the o-daiko is mostly its 87 Hz mode and
  stick attack. Its attack prominence (27 dB in 200 Hz-4 kHz) is ~3 dB under the dry source because of the
  pitch shift and transient limiting. The ka is a short click plus 4 fixed synthetic shell modes - it may lean
  toward a woodblock; it is calibrated by peak, not loudness. The shime is a pitched-up snare without wires
  (+8 / +10.2 st): tight and high as asked, but the pitch shift thins the stick noise, and its pool mixes two
  drums. Rolls are even and pulse-free by measurement; a human taiko roll is less regular.
* **Headroom:** stacked ff strokes rely on the safety limiter (<= 2.6 dB in the auditions).

**Top 3 known flaws:** (1) taiko authenticity (non-taiko source + synthetic sub boom); (2) the ka's synthetic
knock and its -28 LUFS calibration exception; (3) ff stacks are limited (bus limiter up to ~2.6 dB, per-stroke
crest caps 1-3 dB).

## Files

`instrument.py` (Taiko, BassDrum, Snare, `INSTRUMENTS`, `KEYMAP`), `drums_engine.py` (preparation,
normalisation, round robins, sample rolls, stroke rolls, limiters, declicker), `drums_synth.py` (membrane
modes, roll ring, wood knock), `drums_patterns.py` (audition / test event lists, grooves at 96 BPM),
`test_drums.py` -> `test_results.json`, `calibration.json` (per-key trims, per-sample loudness/peak),
`make_audition.py` -> `audition/<id>_v1..v5.{png,json}` (+ WAVs; WAVs and PNGs git-ignored). Scratch: `_work/`.
