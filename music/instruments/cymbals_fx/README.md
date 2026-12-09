# cymbals_fx: cymbals (clash, suspended, bell, tam-tam, gong) and cinematic fx

Two key-mapped (unpitched) instruments for the GRAVELUCK orchestra: `cymbals` and `fx`.
Run from the repository root:

```
python music/instruments/cymbals_fx/test_cymbals_fx.py        # 261 checks, ~45-55 s, 1 process, exits 1 on failure
python music/instruments/cymbals_fx/make_audition.py          # audition/<id>_v4.* (tag in the script)
python music/instruments/cymbals_fx/cymbals_fx_calibrate.py   # re-measure every sample -> calibration.json
```

## Key maps (CONTRACT section 4)

`cymbals`: max_polyphony 4, tail 16 s.

| Key | Sound | Articulations | Notes |
| --- | --- | --- | --- |
| 49 | clash cymbals a2 (crash) | hit, choke | `choke`: rings for the note's duration, then is hand-damped (highs die in ~35 ms, body ~80 ms; -45 dB 0.3 s after note-off). A choke also damps earlier clashes still ringing (one pair of plates). |
| 51 | suspended cymbal, soft mallets | hit, roll, swell | `roll` lasts the duration (expr = crescendo/diminuendo, the layers morph), then the recorded release; `swell` = roll crescendo whose 50 ms-RMS peak is the event END, then its natural ring-out |
| 53 | suspended cymbal bell (ping) | hit | ping partial tuned to A5 (880 Hz) |
| 52 | tam-tam | hit, swell | slow broadband bloom (peak 0.3-0.5 s after the stroke); `swell` = mallet-roll crescendo peaking at the event END |
| 54 | gong | hit | low partial tuned to D3 (146.8 Hz) |

`fx`: max_polyphony 8, tail 6 s.

| Key | Sound | Articulations | Notes |
| --- | --- | --- | --- |
| 60 | riser | swell | noise sweep + Shepard-style rise on D/A partials + tremolo; peaks at the event END, 0.1 s release |
| 61 | reverse swell | swell | reversed cymbal + its reversed hall bloom, mirrored around the stroke's peak: swells INTO the event end, short forward landing |
| 36 | cinematic impact | hit | sub boom D2->D1 + taiko/bass-drum body + noise crack + short hall bloom; one-shot (duration ignored) |
| 38 | iron impact | hit | anvil strike + iron clank + a D-minor bell ring (D3 D4 F4 A4 D5 A5 D6 ...); one-shot |
| 40 | downlifter / whoosh down | hit | falling noise + falling D/A Shepard + D5->D3 glide; the sound ends at the event end (length = duration) |

Python: `instrument.KEYMAP_CYMBALS`, `instrument.KEYMAP_FX` (names, articulations, notes) and
`instrument.KEYMAP` (`{"cymbals": {49: ["hit", "choke"], ...}, "fx": {...}}`). `problems()` rejects any other
key/articulation (e.g. 50, 39, 49 swell, 51.5) with `PlayabilityError`.

**Parameters**: velocity 1..127 (level and brightness on every key); `duration` (choke time, roll length,
swell length, downlifter length; hits ring naturally); `expr` is honoured on `roll` (multiplies the dynamic and
morphs the layers); swells ignore `expr` (their shape is fixed: peak at the end). No `params` keys.
Swells work for any duration (tested 1-7.5 s; > ~10 s cymbal/tam-tam swells extend the recording's quiet early
roll by crossfade-looping).

## How it plays

* **Velocity -> level**: `40*log10(v/96)` dB around the reference (v30 -20 dB, v64 -7, v120 +3.9, v127 +4.9).
  Measured v24 -> v120: 27-31 dB on every key.
* **Velocity -> brightness**: the player takes the next recorded layer at or above the velocity (round robin within
  it) and darkens it with a high shelf; the shelf's K-weighted loudness loss is computed from the zone's measured
  24-band spectrum and compensated, so loudness follows velocity and timbre changes independently. For the struck
  groups (clash, sus hit, bell, tam-tam, gong) the shelf brings the recording's spectral centroid down to a target
  that rises with velocity (log-interpolated between a v0 and a v127 centroid per group): needed because the
  recordings' own layers are not monotonic (the soft VCSL clash takes are the brightest). Measured centroid
  v24 -> v120: clash 2281 -> 5193 Hz, sus hit 640 -> 2877, bell 1768 -> 3418, tam-tam 218 -> 2357, gong 167 -> 677.
* **Swells (51, 52)**: the crescendo recording whose 50 ms-RMS peak time is nearest the duration is chosen
  (trimming its quiet start costs 1x, delaying it 2x; round robin among near-equal choices), its peak placed on the
  event end, then shaped by a gain that is never > 1: it caps the crescendo under a curve rising 42 dB to the peak
  (`-42*(1-x^1.7)` dB) and lets the ring-out settle 1.5 dB under the peak. The recording's strokes and shimmer stay;
  the peak cannot move.
* **Rolls (51)**: two sets of held-roll recordings (Suspended Cymbal 2: pp/f/fff, Suspended Cymbal 1: mp/f/ff),
  alternated per note; equal-power crossfade between layers along `velocity*expr`; the roll's slow natural
  start is skipped (it starts at its dynamic in 40 ms); at note-off an 80 ms crossfade into the recorded release.
* **One plate, many strokes**: a new stroke on a still-ringing plate takes 4 dB of the old ring (51 and 53 are
  the same cymbal); a choke on 49 damps every ringing 49.
* **Headroom**: a per-voice transient ceiling at -3.5 dBFS (1.5 ms look-ahead, 10 ms release) and an output
  ceiling at -2 dBFS. Only the v127 bell (3.1 dB) and the v127 impact (1.9 dB) reach the voice ceiling, for
  ~25 ms.
* **Tails**: every recording fades where its decay meets its noise floor (+10 dB, from calibration); a voice
  that would outlast the render buffer fades within it; below -110 dBFS the buffer is exact zeros.

## Sources (all CC0 1.0) and what is ours

VCSL (Versilian Community Sample Library, commit c1ea7bc), `Idiophones/Struck Idiophones/`:
* `Clash Cymbals 1/` cymbal_crash1_pp1, pp2, mp1, mp2, mf1, mf2, ff2, ff3 (+ ff3 as a reverse-swell source)
* `Clash Cymbals 2/` cymbal_crash2_mp1, mp2, f1, fff1, fff2
* `Suspended Cymbal 1/` susCymb1_hit_pp1, mp1, f1, fff1; hit_bell_pp1, mf1, fff1; cresc_1.5s, 2s, 4s, 7.5s;
  roll_mp1/f1/ff2 (_nloop + _rel)
* `Suspended Cymbal 2/` susCymb2_hit_pp1, mp1, mf1, f1, fff1; cresc_2.5s2, 4s, 7s; roll_pp1/f1/fff1 (_nloop + _rel)
* `Gong 1/` gong_p, gong_2_mp, gong_mf, gong_f, gong_2_f, gong_fff
* `Anvil/` Anvil_Hit1..3_v1..v3_rr1_Mid
* `Membranophones/Struck Membranophones/Bass Drum 1/` BDrumNew_hit_v2/v3/v5/v7 rr1/rr2

VSCO 2 CE (Versilian Studios, commit 6dd651d):
* `Percussion/` susCymb1-hit_pp/mp/f/fff_rr2 (second round robins of Suspended Cymbal 1)
* `VSCO 1 Percussion/varMetal/Gong/` gong_hit_pppp, ppp, p, p_2, p_hard, p_hard2, mp, mp-mf, mf, mf_2, mf_3, f,
  ff, ff_hard, fff (tam-tam hits), gong_roll_medium_f/ff, gong_roll_long_f/ff (tam-tam swells)
* `VSCO 1 Percussion/varMetal/Cymbals/susp/` susp_hit_softmall_roll2_cresc, roll3_ff, roll4_fff_long (sus swells)
* `VSCO 1 Percussion/drums/other/ethnic/giant/mallet/` EthnicLargeMallet_hit_pp_1, mf_1, f_1, ff_1, ff_2 (impact body)
* `Miscellania Raw/Misc 1/` metal_hit14, metal_hit8 (iron clank)

**No tam-tam exists in either library**: key 52 is the VSCO-1 "Gong" (a large gong with a slow, broadband bloom
and mallet-roll recordings) pitched down 4.63 semitones (its 143.7 Hz partial -> A2, a larger, darker, longer plate).
Key 54 is the other gong (VCSL Gong 1), its low partial tuned to D3. Finger cymbals were not used (no key).

**Procedural (our own code)**: the riser, the downlifter, the impact's sub boom, noise crack and hall bloom
(`core.reverb.hall_ir`), the iron impact's D-minor modal ring, the reverse swell's hall bloom, all envelopes,
filters, limiters, the dropout repair. Files: `instrument.py`, `cymbals_fx_catalog.py` (zones, layers, tuning
rules), `cymbals_fx_dsp.py` (loading/tuning/repair, shelves, swell shaping, SVF, limiter, tails),
`cymbals_fx_synth.py` (riser, downlifter, sub boom, crack, iron ring), `cymbals_fx_calibrate.py` ->
`calibration.json` (94 zones: tuning, onset, loudness trim, peak time, centroid table, noise-floor end, repaired
dropouts; plus per-key trims).

### Sample repairs and tuning (measured, in calibration.json)

* **Recorder dropouts**: the VSCO-1 recordings (tam-tam hits and rolls, the softmall roll crescendos) contain 47
  dropouts of 9-14 ms (the signal falls to ~0 and resumes abruptly: holes and clicks). They are found by energy
  (>= 5 consecutive 1 ms frames > 20 dB under both sides) and concealed WSOLA-style: the best-matching stretch
  just before the gap is copied in (1 ms crossfade in, 3 ms into the resumed recording). Re-scan after repair:
  0 new detections.
* **Rumble**: VCSL Clash Cymbals 1 carry a constant room floor below 150 Hz (high-passed at 110 Hz, 4th order);
  Suspended Cymbal 2's rolls and releases carry < 40 Hz rumble (high-passed at 140 Hz, 4th order; v3).
* **Tuning**: bell 906.2 Hz -> A5 (-50.8 c); gong 143.3-143.95 Hz -> D3 (+34..+42 c, per sample); anvil
  1239-1250 Hz mode -> D6 (-93..-108 c, per sample, matches the game's D6 "Perfect bell"); clank strongest
  partials -> D5 (metal_hit14) and F2 (metal_hit8); tam-tam -4.63 st. Iron ring modes are exact D3 D4 F4 A4 D5
  A5 D6 F6 A6 (+5..12 c twins for shimmer); riser/downlifter partials exact D and A, every octave.

## Tests (test_cymbals_fx.py) - status: 261 rows, 0 failures

* `core.testkit.standard_battery` for both ids, `pitched=[]`, reference articulation `hit`, 2 s notes.
  * fx skips `loudness`: it probes every third key in 36..40 and key 39 does not exist; the per-key reference
    levels below replace it.
  * cymbals run the full battery (pitch: none; probes 49/52/54). The battery's `release` check was skipped for
    cymbals before the lead's core fix (10 ms windows: a tam-tam ring fluctuates +-3 dB at random, 7.5 dB "rise");
    with core's 50 ms `release_report` it passes (3.35 dB) and is enabled again. The new `find_clicks` /
    `click_score` are used as they are.
* Own checks: per-key/articulation reference level (2 seeds); swell peak timing (4 keys x 6 durations + velocity
  40/127 + other seeds); onset timing; velocity monotonic level (every step > 0.5 dB, range >= 20 dB) and
  brightness (centroid v120 > 1.15 x v24, no step down > 12 %); v127 peak per key; dense passages at max
  polyphony (peak, true peak, DC); every key's tail (reaches silence, no 50 ms drop > 24 dB = no chopped end,
  never 4 dB louder than 0.5-1.5 s earlier = no re-swell, `find_clicks` after the stroke, click score at the event
  end); choke depth and choking a ringing pair; roll sustain and expr crescendo; determinism (same seed identical,
  other seed different), round robin (no identical neighbours); key-map rejection; tuning of riser, iron impact,
  downlifter (strongest partials of a level-normalised Welch spectrum, partials >= 6 dB above the local median),
  gong D3 and bell A5. The re-swell check is my own because the strict running-minimum criterion reads the slow
  beating of close modes in clash/sus/gong rings (present in the recordings) as 4-7 dB; it is reported as info.

## Measurements (final, v4)

| Key / articulation | Level v96 (LUFS M-max) | Peak v127 (dBFS) | v24->v120 | Swell peak error | Notes |
| --- | --- | --- | --- | --- | --- |
| 49 clash hit | -19.7 | -6.7 | 28.3 dB | | centroid 2281->5193 Hz |
| 49 clash choke (0.5 s) | -19.7 | -6.7 | 28.3 dB | | -44.7 dB 0.3 s after note-off |
| 51 sus hit | -19.7 | -7.3 | 27.7 dB | | |
| 51 sus roll (2.5 s) | -19.7 | -5.5 | 30.6 dB | | expr 0.25->1: +19.4 dB |
| 51 sus swell (2.5 s) | -20.1 | -6.9 | 28.8 dB | 0..-5 ms | peak loudness 1..7.5 s: spread 0.7 dB |
| 53 bell | -19.7 | -3.5 (ceiling) | 27.8 dB | | A5 +0.0 c |
| 52 tam-tam hit | -19.7 | -7.9 | 27.8 dB | | t60 ~14 s |
| 52 tam-tam swell (2.5 s) | -20.0 | -6.7 | 27.9 dB | 0..+8 ms | spread 0.4 dB over durations |
| 54 gong | -19.7 | -6.9 | 28.0 dB | | D3 -1.2 c |
| 60 riser (2.5 s) | -20.0 | -5.1 | 28.0 dB | -9..-21 ms | top partials D5 D6 A5 A4 D4 A3 (+-0 c) |
| 61 reverse swell (2.5 s) | -20.0 | -5.7 | 28.0 dB | 0..-13 ms | |
| 36 impact | -20.0 | -3.5 (ceiling) | 27.0 dB | | sub 51 % of energy, centroid 236->414 Hz |
| 38 iron impact | -19.9 | -4.1 | 28.3 dB | | partials D4 D3 A4 D5 F4 A3 |
| 40 downlifter (2 s) | -20.0 | -5.7 | 28.0 dB | | partials D3 D4 D5 D6 |

Dense passages at max polyphony, v127: cymbals peak -2.0 dBFS / true peak -1.56 dBTP; fx -2.0 / -1.16. DC 0.
Onsets within -0.8..+1.7 ms of the event start. Auditions v4 (dry): cymbals 212 s, LUFS-I -23.1; fx 126 s,
LUFS-I -22.3; demo 44 s, LUFS-I -19.1; `find_clicks` 0 in all three.

## Iterations (before -> after)

**v0 -> v1 (development, every fix re-measured):**
* Tam-tam release re-swell 33.8 dB -> passes: cause = 47 recorder dropouts in the VSCO-1 files; concealment added.
* Clash 1 usable ring (to noise floor) ff2 2.25 s -> 10.4 s, mp1 1.95 -> 6.75 s: rumble high-pass.
* Clash brightness v24..v120 centroid 6059 -> 5158 Hz (darker when louder) -> 2281 -> 5193 Hz: target-centroid
  shelf; gong 321 -> 267 Hz step (non-monotonic) -> 167/264/268/479/677.
* Reverse swell peak -37 ms -> -9 ms (mirrored around the stroke's bloom peak); level spread across its 3 sources
  2.65 -> 0.06 dB.
* Iron impact partials D5+79 c and A3-27 c (clank/anvil) and D4 6 dB under F4 (random L/R phases cancelled in
  mono) -> top 6 all in D minor, D4 strongest: clank tuned by its strongest partial, anvil high-passed at 350 Hz,
  ring modes mono-safe.
* Riser/reverse chopped tails (176 dB drop at the end) -> longer releases; downlifter onset 3.3 ms -> 1.0 ms.

**v1 -> v2** (weakest: duration-dependent swell loudness; sub-dominated impact):
* Peak loudness spread over durations 1..7.5 s: riser 5.1 -> 0.0 dB, reverse swell 3.9 -> 0.0 dB (each swell
  and downlifter is normalised to its momentary-max before velocity is applied).
* Impact band balance (share of energy): sub -1.3 -> -2.9 dB (76 % -> 51 %), mid -28.4 -> -19.7 dB, high
  -30.5 -> -17.1 dB; centroid 79..94 -> 236..414 Hz; crest unchanged (body transient glued 8 dB).

**v2 -> v3** (weakest: rumble under quiet rolls):
* Roll v28, share below 40 Hz -23.1 -> -48.2 dB, below 140 Hz -8.5 -> -16.5 dB; roll release v28 below 40 Hz
  -10.9 -> -48.0 dB (140 Hz 4th-order high-pass on the roll group; roll sustain onset re-detected 2.89 -> 1.48 s).

**v3 -> v4** (weakest: the per-voice ceiling ducking the ring after a v127 stroke):
* Bell v127: ring 30-150 ms after the strike -1.34 -> -0.06 dB, time with > 0.5 dB gain reduction 145 -> 28 ms;
  impact v127: -0.81 -> -0.03 dB, 109 -> 21 ms (voice limiter release 80 -> 10 ms).
* After the core update: output ceiling -1.5 -> -2.0 dBFS (fx dense true peak -0.66 -> -1.16 dBTP).

## Self-critique (I cannot hear: this is reasoning from measurements, spectrograms and acoustics)

1. **The tam-tam is a borrowed gong.** Pitched down 4.6 semitones it has the bloom, density and length of a
   tam-tam, but not a real tam-tam's shimmering upper "roar" after a fff stroke. Its recordings needed 47 dropout
   concealments (each 10-14 ms is now a copy of the signal just before it: inaudible in a dense ring by
   measurement, but not original audio), and its ppp/pppp layers have only ~25 dB signal-to-noise.
2. **Clash brightness is partly EQ.** Only two pairs (the f layer has one take), and the soft VCSL takes are
   brighter than the loud ones, so "softer = darker" is imposed by a shelf (up to ~20 dB at v<30). That is how real
   soft clashes behave, but a darkened ff take is not a real pp stroke. The 110 Hz high-pass on Clash 1 also takes
   a little of the low whoosh.
3. **The synthetic fx were tuned without ears.** Riser, downlifter, sub boom, crack and the iron ring are our own
   synthesis; the balances (e.g. ring vs anvil vs clank, impact sub share 51 %) come from band measurements, not
   listening. The iron ring is additive: it may read as "synth bell" more than "iron". The riser's 50 ms peak lands
   9-21 ms before the event end (inside the 30 ms spec, but systematically early).
4. Smaller: the suspended-cymbal bell has one cymbal, 3 layers and no round robins (pitch consistency won over
   variety); its ping is A5 with a C#5 partial 6 dB down (leading-tone colour against D). The impact and the v127
   bell touch the transient ceiling (1.9 / 3.1 dB for ~25 ms). Slow modal beating (2-4 dB) in cymbal and gong rings
   is kept because it is in the recordings.

## Auditions

`audition/cymbals_vN.*`, `audition/fx_vN.*`, `audition/cymbals_fx_demo_vN.*` for N = 1..4 (WAVs and PNGs git-ignored,
JSON kept). cymbals: every key/articulation, velocity ramps, swells 1/2.5/5/7.5 s, 96 BPM demo (tam-tam and
gong opening, 2-bar swell into a crash, 1-bar swell into a choke, crescendo roll into the tam-tam+clash climax,
bell pings). fx: every key, velocity ramps, swells 1/2.5/5 s, demo (iron impacts on the "D A Bb A" head rhythm,
reverse swell into an impact, riser into the climax impact, downlifter). demo: both instruments, 8 bars.
