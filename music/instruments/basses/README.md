# basses: contrabass section

Id `basses`, family strings. Built from the VSCO 2 CE **solo** contrabass (one player), turned into a
section by our own code. Test: `python music/instruments/basses/test_basses.py` (195 checks, 0 failures,
about 60 s, single process). Current audition: `audition/basses_v4.wav` (+ `_dry.wav`, `.png`, `.json`).

## Ranges, articulations, parameters

| Articulation | Range (sounding) | What it plays |
| --- | --- | --- |
| `sustain` | E1 (28) .. C4 (60) | bowed; layers crossfade with the dynamic: pp non-vibrato -> mp vibrato -> f vibrato |
| `legato` | E1 .. C4 | as sustain; a note starting within 40 ms of the previous bowed note's end is slurred (no re-attack, 45-120 ms glide) |
| `tremolo` | E1 .. C4 | bowed tremolo (hybrid, see below); `expr` crescendi work (ppp -> mf pedals) |
| `staccato` | E1 .. C4 | spiccato; the sound is short whatever the written length (0.25-0.6 s + 0.22 s release) |
| `pizzicato` | E1 .. C4 | rings `duration + 0.6 s` (0.8..2.2 s), then a 0.4 s damp |

* `max_polyphony` 2 (divisi), `tail` 1.3 s. Below E1 is rejected: the samples stop at E1. D1/C1 would need
  the E1 samples transposed 2-4 semitones down (C-extension basses) - not offered, as the brief asked.
  The top key is C4 (highest sample B3 + 1 semitone).
* `params.nv: true` - sustain/legato without vibrato over the whole dynamic range (dark, still pedals).
  Default: the softest layer (ppp-p) is already non-vibrato, vibrato comes in from mp.
* `params.legato: true` - same as articulation `legato`.
* A new short note of the same `track` damps the previous one (a re-bowed / re-plucked string): fast
  ostinati do not smear.
* Velocity 1..127 and `expr` (0..1, multiplied) set the dynamic `d`. `d` chooses the layers, sets the level
  (26 dB from d = 0 to 1 for sustain, 24 tremolo, 22 spiccato, 24 pizzicato) and the brightness (a tilt of
  everything above 450 Hz: 22 dB per unit of `d` for bowed notes, 8 dB for short ones).

Musical notes for the composer: D2 (38) is the open D string, the natural tonic pedal; tremolo and the
non-vibrato sustain hold for any length (tested 25 s). Doubling the cello ostinato an octave lower in
spiccato 8ths works at 96 BPM (the audition's "ostinato" section). For the climax, octaves D2/D3 at
velocity 118-127 peak at -1.3 to -1.7 dBFS dry.

## Sources and licence

VSCO 2 CE (Versilian Studios, **CC0 1.0**), `core.paths.library("vsco2ce")`, folder
`Strings/Solo Contrabass/`: `SusVib` (26 files, keys F#1..B3, layers v1/v3), `SusNV` (28, E1..B3, v1/v3),
`Trem` (16, 8 keys, v1/v2), `Spic` (42, 2 round robins, v1 + v3 on the lower keys), `Pizz` (40, same).
The SFZ files `ContrabassSusVB.sfz`, `ContrabassSusNV.sfz`, `ContrabassTrem.sfz`, `ContrabassSpic.sfz`,
`ContrabassPizz.sfz` are parsed to cross-check the key of every file (file name + 12 = MIDI key, VSCO names are
one octave low; all agree). `ContrabassSusVB-Quiet.sfz` and `Contrabass-KS.sfz` only re-map the same files.
Not used: 6 short takes whose pitch is unstable across transpositions (spread > 12 cents, a split
fundamental near the body resonance): Spic C#2 rr2, C1 v3 rr1, G#2 rr2; Pizz C1 v1 rr2, G#2 rr2, G0 v3 rr1.
All processing is our own code. Core code copied (not edited): the windowed-sinc kernel of `core.resample`
in `basses_engine.vr_resample` (the core one takes a constant step; ours follows a pitch curve).

## How it works

1. **Calibration** (`basses_calib.py` -> `calibration.json`, 152 files): onset, loudness (momentary max of a
   2 s note / the whole short file: raw files range from -52.9 to -13.1 LUFS), steady and loop regions,
   attack time, natural clicks, third-octave spectrum, partial levels, and the tuning:
   * bowed sustains: a 0.4 s / 0.1 s intonation track (harmonic-weighted f0, median + mean smoothed). The
     player drifts up to +-15-18 cents within a note (G1 vib starts +14, F#1 nv -15, A2 vib ends +18);
     `prepared()` resamples each file along its track, so every part of a long note is in tune.
   * tremolo: the bow strokes smear every partial by +-10 Hz, spectral peaks are meaningless (estimates
     ranged -98..+66 cents). Mean of our autocorrelation and the core YIN; the open E string is taken as in
     tune (both trackers fail on it). Corrections up to 43 cents (G1 v2), the takes really are out of tune.
   * spiccato / pizzicato: see "Pitch of free vibration". Closed loop: the correction that makes the take
     measure 0 by the method that applies, median over the -2..+2 semitone transpositions it serves.
2. **Section** (`instrument.py`). Every note is played by up to 3 *desks*: desk 0 = nearest recording;
   desks 1-2 = other keys within 5 semitones (other instruments' body resonances), the other side of the
   note first, 6-26 ms late, +-0.5-1.5 cents plus a slow +-1.5 cent wander, panned +-0.25. Desk 0 alone
   carries partials 1-3 (Linkwitz-Riley crossover at 3.5 f0, the other desks high-passed twice): detuned
   copies of a 41 Hz fundamental beat for seconds - the pulse the brief forbids - and copies of the 2nd/3rd
   partial cut 10+ dB holes into a pedal. From the 4th partial up the desks give the chorus of a section.
   Short notes: two takes of the nearest key, the second only above 4.5 f0 (two gliding takes interfere
   and blur a short note's pitch), layers switched rather than crossfaded.
3. **Low end**: the band below 3.5 f0 is mono (spaced microphones put the lowest partials of E2/F2 in
   anti-phase: -6.6 dB when summed to mono), rumble below 0.7 f0 is removed, and the fundamental is
   *levelled*: one instrument's fundamental is very uneven (main air resonance ~70 Hz: D2's is 10-14 dB
   above partials 2-6, E2's 26-35 dB below, E1's 28-37 dB below), a section averages that. A peaking EQ on
   f0 moves it towards a smooth target (-7 dB vs partials 2-6 at E1, 0 dB at C2, +5 dB at A2; all the way up,
   75 % of the way down), measured on each note's own sound, with its K-weighted loudness kept.
4. **Long notes**: a recording shorter than the note is extended by chaining 1.5-3 s segments of its most
   level-stable part (splices aligned by cross-correlation, correlation-compensated constant-power
   crossfades, level-matched); the recording's slow level wander (bow changes) is flattened 90 %, and what
   remains of the note's 0.8 s level wander is taken out 80 % per band (`steady_band`). Natural clicks
   (a knock in F#1 nv v1 at 6.81 s) are repaired.
5. **Tremolo** is a hybrid: the real tremolo take above 20 f0 (0.7-1.5 kHz: bow scrub, stroke transients);
   below it a non-vibrato sustain of the same key, modulated by the real take's strokes (envelope of its
   300 Hz-4 kHz band / its 2 Hz trend, ^1.5 - the real low partials modulate ~11 dB p5-p95 vs ~7 dB above -
   renormalised to a local RMS of 1). Strokes run at 9-12 Hz as recorded. After note-off the strokes are
   taken out (the string rings). The hybrid gets its body's loudness.
6. **Legato**: the new note starts after its recordings' bow attack, fades in over 70 ms while the previous
   one fades out over 120 ms; the new pitch glides in from the old one (45 ms + 4 ms per semitone, max
   120 ms, S-curve), the old one glides half-way towards it.
7. **Per-key calibration of the finished sound** (`basses_levels.py`, stored in `calibration.json`): every
   key of every articulation is rendered at velocity 96; `key_shape_db` pulls each key's timbre (profile of
   partials 2-6, third-octave envelope above 6 f0) 70 % towards its neighbours' (Gaussian, sigma 3
   semitones; zone changes shift two recordings' body resonances apart), `key_trim_db` brings its loudness
   to the articulation's median. Plus per-recording third-octave smoothing (`zone_eq_table`, small effect).
8. Image: every recording is centred (the solo bass was recorded off-axis, 2-8 dB louder in one channel,
   changing key to key), and each note's channel balance is equalised (at most +-3 dB).

Key map: none (pitched). Regenerate after a library change: `basses_calib.py` (about 1 min, 2 processes),
then `basses_levels.py` (30 s), then the test and `make_audition.py`.

## Pitch measurement: methods and the one exception

Bowed notes (sustain, legato, tremolo) pass **three** methods at every probe (E1..C4 every 5 semitones):
the contract's spectral `measure_f0` (in the battery, worst 1.65 cents), its harmonics 2-4 estimate, and the
core YIN added by the lead (mean pitch through vibrato; worst 3.8 cents, tremolo). We kept the spectral
method in `standard_battery` (it passes once the intonation is tracked) and check YIN in addition.

**Pitch of free vibration (exception, argued).** Spiccato and pizzicato are left out of the battery's
pitch check and checked here instead with the method that fits the sound: harmonics 2-4 below D3, the
fundamental peak from D3 up. After the bow leaves or the finger plucks, the string vibrates freely and its
fundamental mode couples to the body: below the main wood resonance (~105 Hz) it is pulled flat, above it
sharp - G#2 pizzicato fundamental -36 cents and A2 +16 cents *in every take*, while partials 2-8 of the same
takes are within a few cents of each other. Pitch perception of low tones follows harmonics 3-5 (the
dominance region), so tuning to the fundamental peak would put the audible pitch 15-40 cents off. From D3 up
the fundamental is 17-27 dB above partials 2-4 and is what the ear follows, so there the standard method
applies. Tolerance unchanged (+-5 cents), checked over 3 round-robin seeds per probe: worst 3.3 cents.
The spectral fundamental of low pizzicato still reads up to -16..-25 cents (reported in the test as info).

## Measurements (v4, dry, velocity 96 unless noted)

| Quantity | Value | Target |
| --- | --- | --- |
| Pitch, bowed, spectral / YIN, worst | 1.65 / 3.8 cents | +-5 |
| Pitch, short notes (harmonics < D3, fundamental >= D3), 3 seeds, worst | 3.3 cents | +-5 |
| Reference level (mid note, sustain) | -20.8 LUFS (M max) | -20 +-2 |
| Loudness spread across range: sustain / tremolo / spiccato / pizzicato | 1.7 / 1.6 / 1.5 / 1.0 dB | <= 6 |
| Dynamic range vel 30 -> 120: sustain / tremolo / spiccato / pizzicato | 19.4 / 20.0 / 15.6 / 17.5 dB | >= 10 (15-25) |
| Brightness (>1 kHz share) vel 120 vs 30: sustain / tremolo / spic / pizz | +9.4 / +7.9 / +7.5 / +6.6 dB | timbre changes |
| Centroid vel 30 -> 120, sustain G1 / D2 / A2 / E3 | 111->197 / 171->294 / 125->160 / 255->601 Hz | |
| Fundamental vs strongest partial: E1 / G1 / A1 / D2 | -8.0 / -5.0 / -1.2 / 0 dB | felt |
| Band balance E1 sustain: sub (20-60) / low (60-250) / low-mid / mid | -9.0 / -0.7 / -18.5 / -23.0 dB | |
| Peak, 2 voices ff + bursts / true peak / single note ff | -1.34 / -1.33 dBTP / -8.1 dBFS | < -1 / < -0.5 / <= -3 |
| 25 s pedals (sustain D2, nv E1, tremolo D2): 100 ms level std | 1.0 / 0.8 / 1.0 dB | |
| ... slow swing (3 s median, p2-p98) / periodicity / clicks | 2.5 / 1.1 / 1.5 dB, <= 0.19, 0 | |
| Partial wander in a 20 s nv pedal, extension vs natural, partials 2/3/4 | -0.1 / -1.4 / +0.5 dB | no pulse |
| Timbre jump between adjacent keys (partials 2-6, mean / max): sustain | 1.2 / 3.1 dB | |
| ... tremolo / spiccato / pizzicato | 1.4/3.6, 1.2/4.1, 1.5/5.0 dB | |
| Release t60 sustain / tremolo; tail end | 0.59 / 0.53 s; < -70 dBFS | |
| Legato junction: level dip / click score | <= 1.35 dB / <= 0 dB | < 12 |
| Image balance worst note / low-band mono loss worst | 0.95 dB / -0.34 dB | |
| Repeated identical notes, correlation: sustain / spic / pizz | 0.35 / -0.06 / -0.43 | < 0.98 |
| Render 2 min of dense 2-part writing (422 notes) | 12-23 s (machine load) | well under 60 |

## Iterations (before -> after)

**v1 (baseline).** Calibrated sampler (constant tuning per file, loudness normalised), 3 desks crossed over
at 1.6 f0, chained extension, real tremolo samples. 123 checks, 26 failures. Weakest points: tremolo
pitch (worst 94 cents spectral, 23 harmonic), fundamental at E1/G1 -20.8/-19.4 dB under the strongest
partial, louder notes getting *darker* (brightness -2.5 dB from vel 30 to 120: the recordings' soft layer
is brighter than the loud one at D2), pedals: level swing 4.4-4.9 dB and a 16.8 dB click in the E1 pedal.

**v2 (pitch and tone).** Hybrid tremolo (tremolo worst 94 -> 2.1 cents); intonation tracking of every
bowed take (sustain worst 3.4 -> 1.1 cents); short notes: harmonic/fundamental method by register, closed
loop tuning, layer switching, second take only above 4.5 f0 (staccato worst 9.4 -> 2.0 cents over 8 seeds;
the B3 spiccato take with a split fundamental read +41 before); fundamental levelling (E1 -20.8 -> -7.9 dB,
G1 -19.4 -> 0); brightness tilt (D2, vel 30 -> 120: 400 Hz-4 kHz share -2.5 dB in v1, share above 1 kHz
+6.1 dB in v2; the test now averages 4 keys); extension from the most
stable loop region, flattened, natural clicks repaired (pedal swing 4.35 -> 2.83 / 4.87 -> 1.63 dB, clicks
1 -> 0); legato skips the bow attack (junction 9.2 dB "dip" in v1, mostly the notes' level step, ->
1.4 dB hole below the quieter note). 155 checks, 0 failures.

**v3 (stereo, long notes, loudness).** Low band mono and image centring (low-band mono loss -6.6 ->
-0.9 dB, worst L/R imbalance 5.8 -> 0.6 dB); slow per-band level steadying of long notes (tremolo pedal
swing 3.9 -> 2.7 dB, D2 2.8 -> 1.2); tremolo hybrid given its body's loudness and YIN-assisted tremolo
tuning; per-key loudness trims (spread sustain 5.3 -> 1.8 dB, tremolo 6.0 -> 1.6). Lead's core update
picked up (release_report 50 ms windows, find_clicks, YIN).

**v4 (timbre across the keyboard, the last pulse).** Per-key timbre calibration: adjacent-key jumps of
partials 2-6 sustain 3.7 -> 1.2 dB mean (8.8 -> 3.1 max), tremolo 4.2 -> 1.4 (9.9 -> 3.6), spiccato 2.9 ->
1.2 (9.5 -> 4.1), pizzicato 3.1 -> 1.5 (9.3 -> 5.0). Desk crossover 2.6 -> 3.5 f0 with a second high-pass on
the other desks: in the 20 s nv pedal at velocity 64 the 3rd partial wandered 12.0 dB (one desk alone
4.7) -> 4.7 dB (+0.5 vs desk 0 over 3 seeds). Tremolo real-take band moved up (10 -> 20 f0): tremolo YIN
worst 6.1 -> 3.8 cents. Desk 0 enters 0-25 ms late and +-1 cent per note: repeated sustain notes were
copies (correlation 0.98 -> 0.35). Reference level and headroom re-balanced (2-voice ff peak -1.3 dBFS).

## Self-critique: how real is it?

Likely convincing: the low end. Fundamentals are present and even (E1 -8 dB under the strongest partial,
sub band -9.0 dB at E1 instead of -21.4 in v1), mono, in tune, and pedals hold for any length without a
measurable pulse - the intro's D pedal (tremolo or nv sustain, ppp -> mf) should be solid. Dynamics change
colour clearly (centroid roughly doubles from vel 30 to 120). Spiccato and pizzicato are real takes with
round robins; in the build ostinato they should sound like a tight bass section.

Honest limits:

1. **It is one player made into three.** All desks are the same instrument recorded once, shifted; the
   chorus only lives above the 3rd partial and the attacks are spread by just 6-26 ms. A real 6-8 bass
   section has more attack smear, a wider and more diffuse image and more bow noise averaging. On
   exposed long notes it may sound like "one bass, thickened" rather than a section. Short notes are
   essentially solo takes (the second take adds little).
2. **Tremolo is synthetic below ~1 kHz.** Its strokes and their rhythm are real, but the body is a sustain
   recording modulated by them; the real tremolo's pitch information is not used below 0.7-1.5 kHz. A
   real section tremolo is also less regular than one player's (8 unsynchronised bows). Probably fine in
   the mix, less so exposed.
3. **Processing is everywhere**: intonation flattening, fundamental levelling (up to +16 dB at E2), level
   steadying (80-90 %), timbre pulled 70 % towards the neighbours. Measurements say "even and stable";
   the risk is a slightly sterile, over-regular section. Expressive bowing (swells on long notes) has to be
   written with `expr`.
4. Layer crossfades mix two takes of one key, whose partials interfere slowly (partial wander ~4-5 dB,
   like one real player's); the velocity crossfade itself is not a true bow-pressure change.
5. Releases are a 0.5 s fade of the playing recording, not a recorded bow-off: dry, it may sound
   slightly "faded"; in the hall (2.4 s) this matters little. Legato glides are generic (no shifting
   noise, no string crossings).
6. The fundamental of low pizzicato is body-coupled (-16..-25 cents by the spectral peak): we tune to the
   harmonics (what the ear follows); a listener on a sub-woofer may perceive a slightly flat boom.

What to improve next: more desks with real time-varying intonation differences instead of constant
detune; recorded release tails (crossfade into the take's own bow-off); marcato (a spiccato attack over a
sustain) for the climax; true section tremolo with unsynchronised stroke patterns per desk; an
E1-extension (D1/C1) if the composer needs the low D.

## Files

`instrument.py` (INSTRUMENTS, note logic), `basses_engine.py` (zones, prepared recordings, resampler,
extension, tremolo AM), `basses_calib.py` (per-file measurements), `basses_levels.py` (per-key loudness and
timbre), `basses_timbre.py` (timbre-consistency metric), `test_basses.py`, `make_audition.py`,
`calibration.json`, `test_results.json`, `audition/basses_v1..v4.json` (+ git-ignored WAVs and PNGs).
`_work/` (git-ignored) holds the prepared-sample cache (~300 MB) and scratch scripts.
