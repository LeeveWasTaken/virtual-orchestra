# synth: the dark layer and the songwriter synths

Seven ids in one folder, in two groups. **All of it is procedural, our own code.** No samples, impulse
responses or presets.

| Group | Ids | For |
| --- | --- | --- |
| The dark layer (Part A) | `synth_sub`, `synth_arp`, `synth_pad` | The Tithe: a clean sub, an "arcane" pluck arpeggio, a dark evolving pad |
| The songwriter synths (Part B) | `synth_lead`, `synth_bass`, `synth_keys`, `synth_strings` | new pieces: a lead, an analog-style bass, keys (analog pluck, FM electric piano, FM bell), a string machine |

The dark layer renders **exactly as before** the songwriter synths were added: its code path is untouched, 15
test renders hash identically before and after, its 221 test rows are unchanged apart from the three timing
rows, and The Tithe's golden outputs are still identical (97/97).

```
python music/instruments/synth/test_synth.py             # 527 checks, exit 0 = pass (2 to 4 min)
python music/instruments/synth/test_synth.py lead keys   # some ids (sub arp pad lead bass keys strings)
python music/instruments/synth/make_audition.py synth_keys   # audition/<id>_v<N>.wav/_dry.wav/.png/.json
python music/instruments/synth/synth_calibrate.py        # re-measure the songwriter synths (about 1 min)
python music/vo.py test synth
```

| Id | Articulations | Range (sounding, MIDI) | max_polyphony | tail | Stereo |
| --- | --- | --- | --- | --- | --- |
| `synth_sub` | `sub`, `sustain` (= `sub`), `legato` | C1 24 .. G3 55 | 1 | 0.6 s | mono (L == R) |
| `synth_arp` | `arp` | C3 48 .. C7 96 | 4 | 0.6 s | wide, mono-safe |
| `synth_pad` | `pad` | C2 36 .. C6 84 | 8 | 3.2 s | wide, mono-safe |
| `synth_lead` | `sustain`, `legato` | C2 36 .. C7 96 | 1 | 0.8 s | mono (L == R) |
| `synth_bass` | `sustain`, `legato` (slide) | C1 24 .. C5 72 | 1 | 0.5 s | mono (L == R) |
| `synth_keys` | `sustain` | C2 36 .. C7 96 | 10 | 1.5 s | moderate, mono-safe |
| `synth_strings` | `sustain`, `pad` (= `sustain`) | C2 36 .. C7 96 | 8 | 1.8 s | wide, mono-safe |

Tuning: equal temperament, A4 = 440 Hz. Polyphony counts written notes (start..end), as
`Instrument.problems()` does. The notes of a monophonic id must not overlap: write the next note at (or after)
the previous note's end; a gap under 40 ms counts as connected.

---

# Part A: the dark layer (`synth_sub`, `synth_arp`, `synth_pad`)

The dark neon layer of the GRAVELUCK orchestra: a clean sub under the low D pedal, an "arcane" pluck
arpeggio, and a dark evolving pad under the choir. Meant to glue to the orchestra, not to turn it into EDM:
everything is dark (low cutoffs, strong velocity-to-filter), tuned exactly, and mono-safe. All synthesis is in
`instrument.py` and `synth_dsp.py`.

Measured pitch error: worst 0.03 / 0.72 / 0.60 cents (battery), worst 0.43 / 0.49 / 1.16 cents over every 4th
semitone x 3 other seeds. `synth_arp`: write every 16th as its own note. `synth_pad`: slow attack, long release.

## How they are built

All oscillators are **band-limited by construction**: mip-mapped wavetables built per semitone bucket from
the Fourier series, with no partial at or above 19.5 kHz (raised-cosine taper from 14 kHz). Every note picks
the table for the highest frequency it reaches (pitch + detune + drift + bend). Filters are linear
zero-delay-feedback state-variable filters (TPT). There is **no nonlinearity anywhere** (no saturation,
no FM operator), so nothing can fold back and nothing needs oversampling; the measured alias floor is
pure numerical noise (< -120 dB re the fundamental).

* **synth_sub** - one continuous phase accumulator for the whole line (no phase resets, seamless joins):
  `sin(p) + h2 sin(2p) + h3 sin(3p)`. h2/h3 follow the dynamic (velocity x expression) like a filter
  opening: at vel 96 the 2nd harmonic is about -13 dB and the 3rd about -21 dB re the fundamental, at vel 30
  -21/-30 dB, at vel 127 -10/-17 dB; slightly more harmonic below E2 so the low notes read on small
  speakers. Envelope: two cascaded one-pole smoothers on a level target (continuous slope: no clicks, no
  overshoot), attack ~28 ms (10-90 %), release t60 0.31 s. Connected non-legato notes get a soft 30 ms
  re-articulation dip; `legato` (or `params.legato`, or a written glide) slurs. Drift: per-note detune
  (sigma 0.5 cents) + a slow +-0.7 cent wander + +-4 % harmonic variation.
* **synth_arp** - a centre saw plus a symmetric detuned pair (each at 0.42 of the centre, mirrored detune
  and start phases; detune up to 9 cents, about a 1.6 Hz beat). Because the pair is weaker than the
  centre, the sum is an amplitude-modulated copy of the centre whose envelope never changes sign: the
  detune thickens and beats but cannot pull the pitch. -> two cascaded SVF low-passes (24 dB/oct, first
  stage resonant, Q 2.2) on L and R, key-tracked base cutoff 1.8..3.2 x f0, plus a fast envelope
  (tau 65 ms) whose amount grows with velocity (x 3 at vel 1 .. x 17 at vel 127). + a "glass shimmer":
  harmonic sine partials at 3, 5, 8, 11, 15 x f0 (higher ones decay faster, quadrature copy on the
  side), i.e. an FM-like metallic spectrum that is exactly harmonic and band-limited. Amplitude: 2.5 ms
  attack, decay (tau 0.35 s) to a 0.15 sustain, 0.22 s exponential release.
* **synth_pad** - a centre saw + two symmetric detuned pairs (pair levels 0.2 and 0.15, spread up to 11
  cents, about a 2.6 Hz beat at the top). The centre slowly morphs saw <-> half-level square (even
  harmonics come and go, odd ones and the loudness stay). Two cascaded SVF low-passes (Q 1.5), cutoff
  `120 Hz + f0 (1 + 4.2 d^2)` (d = dynamic: velocity x expression), opening over the attack, slow LFO
  (0.07-0.13 Hz, +-0.12 oct) and random wander (+-0.07 oct) with level compensation (a darker moment is
  not quieter). Attack: raised cosine, 1.2 s (or half the written length for notes shorter than 2.4 s),
  release 2.6 s, during which the detuned pairs fade first (tau 0.25 s) so the tail cannot re-swell.
  38 Hz high-pass on the bus. Rendered at a 1.5 kHz control rate inside one numba kernel per voice.
* **Stereo (arp, pad)** - oscillator-level panning of the detuned pairs, plus a bus M/S widener
  (`synth_dsp.ms_widen`): delayed copies of the mid (arp 7.1/13.7 ms, pad 9.3/21.1/33.7 ms, the pad's
  slowly cross-fading), high-passed (250/180 Hz: the low end stays centred), are added to the *side*.
  `(L+R)/2` is bit-for-bit the un-widened mono signal (test: max difference -144 dB re peak, float32
  rounding), so nothing can cancel in a mono fold-down.
* **Safety limiter** on each bus: lookahead 3 ms, smoothed gain (>= 6 ms transitions, 120 ms release),
  threshold -2 dBFS, bit-exact when nothing exceeds it. Normal writing never touches it (see measurements);
  it exists so that ff chords at max polyphony keep the contract's headroom.
* **Analog drift** everywhere, deterministic from the seed: per-note detune, cutoff (+-3 %), envelope
  amount/time (+-4 %), decay, level (+-3 %), shimmer phases; slow drift curves on the pad.

## Params (`NoteEvent.params`, all optional)

| Param | Instruments | Default | Meaning |
| --- | --- | --- | --- |
| `bend` | all | none | `[[t_s, semitones], ...]` from the note start, linear, held flat outside |
| `glide` | sub | 0 (legato: 0.05) | seconds of portamento from the previous note (a written glide also slurs) |
| `legato` | sub | False | no re-articulation dip (same as articulation `legato`) |
| `cutoff` | arp, pad | 1.0 | multiplier on the filter cutoff (0.1 .. 8) |
| `reso` | arp | 2.2 | resonance (Q) of the first filter stage |
| `decay` | arp | 0.35 | amplitude decay time constant (s) |
| `release` | arp, pad | 0.22 / 2.6 | release time (s), capped by `tail` |
| `shimmer` | arp | 1.0 | glass shimmer amount (0 .. 3) |
| `width` | arp, pad | 1.0 | oscillator-level stereo spread of the detuned pairs (0 .. 1) |
| `attack` | pad | 1.2 (short notes: half their length, >= 60 ms) | attack time (s) |
| `motion` | pad | 1.0 | depth of the filter LFO/wander and the saw/square morph (0 .. 3) |
| `detune` | pad | 1.0 | detune spread multiplier (0 .. 3) |

Constructor options (`create("synth_pad", width=0.5)`): `width` (bus widener amount, arp/pad, default 1),
`calibrated` (default True), `limiter` (default True).

## Calibration

The dark layer's entries of `calibration.json` are written by
`python music/instruments/synth/synth_calibrate.py --dark` (about 20 s): a 2 s note at velocity 96 every 3
semitones, momentary-max loudness power-averaged over 4 seeds, gain = target - measured, interpolated in
pitch. Targets: arp -20 LUFS; pad -21 LUFS (it plays 6-8 note chords: 1 dB under the reference, inside the
+-2 dB tolerance, keeps an mf 8-note chord off the limiter); sub -20 LUFS from E2 up, and below E2 the target
follows half of the sub's natural K-weighted fall-off (C1 ends at -22.2 LUFS: full compensation would push
about +6 dB of extra 30-40 Hz energy into C1/D1, which is exactly the boom we must avoid). Without `--dark` the
script leaves these three entries exactly as they are. They decided how The Tithe sounded: re-measure them only
after a deliberate change to the dark layer.

## Measurements (v6, `test_results.json`, `audition/*_v6.json`)

| | synth_sub | synth_arp | synth_pad |
| --- | --- | --- | --- |
| reference level, vel 96 (LUFS M-max, battery) | -20.03 | -20.08 | -21.36 |
| loudness spread, every 3 st / every st (dB) | 2.24 / 2.25 (by design, see above) | 0.22 / 1.44 | 1.59 / 2.58 |
| dynamic range vel 30 -> 120 (dB) | 18.6 (2nd harmonic +11.8 dB) | 15.2 (centroid x 1.48) | 13.2 (centroid x 1.54) |
| pitch worst, battery / 3 extra seeds (cents) | 0.03 / 0.43 | 0.72 / 0.49 | 0.60 / 1.16 |
| alias floor, top notes, vel 96/127, filter x 8 (dB re f0) | -165.8 | -122.2 (attack segment, shimmer x 2: -132) | -134.9 |
| negative control: naive saw C7 (same detector) | | -22.9 | |
| peak single note vel 127 (dBFS) | -13.2 | -9.2 | -11.5 |
| peak / true peak, ff chord at max polyphony | -10.4 / -10.4 | -2.0 / -1.8 (limiter) | -2.0 / -2.0 (limiter) |
| limiter gain reduction | never | 4-note block chord vel 96: 0..0.8 dB, vel 127: 2.2..4.0 dB; audition 0 | 8 notes vel 96: 0, vel 110: 1.2, vel 127: 3.1 dB; 6 notes vel 90: 0; audition 0.3 dB |
| DC | 1.8e-5 | 3.7e-6 | 3e-12 |
| release t60 / worst re-swell (5 pitches x 3 seeds) | 0.31 s / 0.0 dB | 0.22 s / 0.0 dB | 2.55 s / 0.9 dB |
| worst note-off click score (dB, < 12) | 7.0 (audition) | 3.1 (64-note pattern), 2.8 (audition) | 1.9 (audition) |
| stereo: side/mid, L/R correlation | mono, L == R | -7.3 dB, 0.69 | -6.4 dB, 0.64 |
| mono fold-down loss overall / worst octave band | 0 | 0.81 / 1.25 dB | 0.97 / 2.16 dB |
| per-note variation (repeated note) | f0 std 0.62 cents, level 0.06 dB | band std <= 1.8 dB, level 0.5 dB | band std <= 2.3 dB, level 1.5 dB |
| render 120 s of dense writing | 1.0 s (384 8ths) | 4.2 s (960 16ths) | 8.9 s (48 bars x 8 voices) |

**synth_sub band energy** (dB re total, a 2 s note at vel 96; 20-60 / 60-120 / 120-250 Hz):
D1 -0.5 / -9.9 / -65.7, D2 -56.1 / -0.3 / -12.3, A2 -83.1 / -0.2 / -13.5, D3 -96.6 / -70.2 / -0.2;
below 20 Hz always < -45 dB. The audition (scale, leitmotif, D-pedal bass line, glide line):
-7.0 / -1.5 / -10.5 dB, below 20 Hz -46.7 dB. No attack overshoot (0.0 dB), release t60 0.31 s: the sub
stops when the note stops. Glide D2 -> A2 (0.25 s): monotonic, lands at -0.21 cents, junction click -2 dB.

**synth_pad**: attack to -3 dB of sustain 1.12 s; an expression swell 0.25 -> 1 raises the centroid x 1.72;
on a held 8-note chord the spectral centroid keeps moving (std 13.8 % over 9 s).

These three ids are 191 of the suite's 527 checks (0 failures; about 62 s of its run on a quiet machine).

## Iterations (before -> after)

I cannot hear, so each step took the weakest *measured* point, fixed it, and re-measured.

Before the first audition (development):

* **D1 pitch pulled by the detune.** Two equally loud detuned saws with random phases put the measured
  pitch on one of them: arp worst 7.1 cents, pad 16.6 cents over 8 seeds. Fix: a centre oscillator plus
  weaker *symmetric* pairs (positive beat envelope). After: arp 0.72, pad 0.67 (8 seeds, 1.16 over the
  test's extra seeds).
* **D2 pad loudness depended on the seed** (5.2 dB peak-to-peak across 8 seeds at E2): the morph oscillator
  was added in phase on top of the centre (fundamental +-4 dB) and the pairs started at random beat phases.
  Fix: level-neutral saw/square crossfade, pairs start in quadrature. After: 1.6 dB (E2), 0.8 dB (C5).
* **D3 pad too slow**: 120 s of 8-voice chords took 40.8 s. Fix: control-rate (1.5 kHz) modulation and one
  numba kernel per voice. After: 7.4 s (8.9 s with the final features).
* **D4 arp pluck not a pluck**: HF share above 5 f0 dropped only 6.7 dB from attack to body. Fix: lower
  sustain cutoff (1.8..3.2 x f0) and a bigger velocity-scaled envelope. After: 17-20 dB.

Audition versions (all JSON kept in `audition/`; the PNGs are git-ignored):

| Version | Weakest point found | Before | After |
| --- | --- | --- | --- |
| v1 -> v2 | arp and pad nearly mono (brief: wide, mono-safe) | side/mid arp -12.8 dB, pad -13.7 dB; L/R corr 0.90 / 0.92 | -6.4 / -6.6 dB; corr 0.63 / 0.64; mono fold-down bit-identical (M/S widener) |
| v2 -> v3 | pad hits the safety limiter in normal dense writing | audition GR 1.09 dB; 8 notes vel 96: 0.50 dB; vel 127: 5.08 dB | 0.31; 0.00; 3.11 dB (pad gamma 1.5 -> 1.1, velocity is mostly colour; calibrated to -21 LUFS) |
| v3 -> v4 | short pad notes barely sound (1.2 s attack on 0.3 s notes) | audition scale section M-max -39.6 LUFS | -20.9 LUFS (attack = min(1.2 s, half the note) unless `attack` is written) |
| v4 -> v5 | arp uneven from note to note (random pair phases comb the harmonics) | 12 repeated notes: level spread 3.3 dB, centroid std 21 % | level 0.9-1.0 dB, centroid std 8-11 %, band std <= 1.8 dB (pair starts in phase; cutoff/env drift halved) |
| v5 -> v6 | pad tail re-swells on high notes (beats continue in the release) | core release check, C5/C6, 8 seeds: up to 4.6 dB (contract: < 4) | 1.0 dB (detuned pairs fade first in the release); battery C4 2.88 -> 0.57 dB |

## Self-critique (honest; reasoned from measurements and spectrograms, not from listening)

1. **The arp is the most "synth" sound in the score.** A resonant 24 dB pluck with a shimmer is the trance
   pluck archetype. I darkened it (body share above 5 f0 is -30 dB, base cutoff about 2.9 x f0 at vel 96)
   and kept the shimmer a touch (-15 to -25 dB of the note's energy), but whether it reads as "arcane" or as "EDM"
   needs ears. Easy knobs for the composer: `cutoff` 0.6-0.8, `shimmer` 0.5, lower velocities.
2. **Block chords at ff lean on the limiter.** 4 simultaneous arp plucks at vel 127 get 2.2-4.0 dB of gain
   reduction (in-phase pair = coherent attack peaks); 8 pad notes at vel 127 get 3.1 dB. The limiter is
   smooth (no distortion) but it ducks the chord for about 100 ms. Normal writing (single arp lines, mf pad
   chords) never touches it.
3. **The pad's detune is restrained.** The positive-envelope rule (pairs at -14/-16 dB re the centre) keeps
   the pitch exact but is less lush than a classic supersaw, and the slow beats still move single notes by
   about 1.5 dB (per-note band std up to 2.3 dB). The evolving motion is LFO + random wander (0.07-0.13 Hz):
   over a minute it could read as periodic.
4. **Small speakers lose the lowest sub notes.** At C1-E1 the 2nd/3rd harmonics (-10/-18 dB) stay below
   about 125 Hz, so phone speakers will not reproduce these notes; laptop speakers barely. Making it more
   audible means more harmonics, and the brief asks for a clean, small 2nd/3rd harmonic.
5. **Stereo widener on transients.** The M/S delay widener puts an anti-phase echo of each pluck 7 and 14 ms
   later in the side channel (above 250 Hz). Mono is untouched, but on headphones a dry arp may sound a
   little phasey. `width=0.5` (constructor) halves it.
6. **Core analysis false positives** (not instrument faults, but they show in our JSON):
   `core.analysis.find_clicks` flags 20 one-millisecond frames in the arp's 16th pattern. A band-limited saw
   below about 400 Hz concentrates its HF energy in one edge per period, which 1 ms frames read as a train
   of spikes. Only 1 of the 20 falls within 3 ms of a note-off, by chance (the click score there is 2.8 dB);
   `click_score` at all 64 note-offs of the test pattern is <= 3.1 dB. And `core.analysis.release_report` uses a
   10 ms RMS window, which is shorter than one period below about 80 Hz: a pure, exponentially decaying
   32.7 Hz sine already shows a 2.7 dB "re-swell", synth_sub's C1 6.5 dB, synth_pad's C2 5.0 dB. The battery
   only measures the middle of the range, so it passes; `test_synth.py` checks the whole range with a
   period-synchronous window (`synth_analysis.release_rise_db`, worst 0.9 dB) and reports the core value.
   (Written at v6. The core has since been changed for both: `find_clicks` compares with the second-loudest
   neighbouring frame, `release_report` uses a 50 ms window, `click_score` the 90th percentile of its
   surroundings. The numbers above are the ones measured then.)
7. The sub's re-articulation of connected notes is a simple 30 ms dip, and its glide is a raised-cosine
   pitch ramp. Neither is modelled on a particular analog synth.

---

# Part B: the songwriter synths (`synth_lead`, `synth_bass`, `synth_keys`, `synth_strings`)

The synthesizers a songwriter expects, for the pieces that come after The Tithe. Each id has **named sounds**:
`create("synth_bass", sound="acid")` sets the sound of a whole part, `params={"sound": "acid"}` of one note
(an unknown name is a `PlayabilityError`). `describe()` lists them (`sounds`, `default_sound`).

```python
from core.events import NoteEvent
from core.registry import create
lead = create("synth_lead")                      # default sound "saw"
audio = lead.render([NoteEvent(74, 0.0, 0.6, 96),                     # re-struck
                     NoteEvent(77, 0.6, 0.3, 92, "legato"),           # slurred: glides, no new attack
                     NoteEvent(76, 0.9, 1.5, 88, "legato", params={"sound": "soft"})], seed=0)
```

| Id | Sounds (default first) | What it is |
| --- | --- | --- |
| `synth_lead` | `saw`, `square`, `soft` | monophonic lead: two oscillators, resonant low-pass with its own envelope, glide between slurred notes, vibrato that comes in on held notes |
| `synth_bass` | `round`, `acid`, `sub` | monophonic analog-style bass: the filter envelope makes the pluck, sines under the filter hold the bottom, velocities above 96 are accents, `legato` slides |
| `synth_keys` | `pluck`, `epiano`, `bell` | polyphonic keys: an analog pluck, an FM electric piano, an FM bell; velocity sets brightness and level, the sound decays while held and is damped at the release |
| `synth_strings` | `strings` | polyphonic string machine: detuned saws and an ensemble chorus, slow attack and release, a filter that opens with velocity and expression |

## What each sound is made of

**The monophonic voice** (`synth_mono.py`, `synth_kernels.mono_voice`), shared by lead and bass. One voice plays
the whole line; its oscillators never stop, so nothing jumps where notes join.
* **Oscillator 1**: saw, pulse and triangle in any mix. **Oscillator 2** is a *mirrored pair*: two half-level
  copies at +-half the detune around its pitch. The pair is weaker than oscillator 1, so the detune beats and
  thickens but the pitch stays exactly on the note (the dark layer's rule). The detune is given in cents but
  capped so the beat never exceeds 1 to 2.4 Hz (a fixed 10 cents would beat at 6 Hz at C6).
* **Two sines past the filter**: one at the fundamental and one an octave below (the bass's bottom; the filter
  envelope and the resonance cannot thin them out). The octave-below sine fades out between about E2 and A1
  (under 40 Hz it would only be rumble) and its level goes to the fundamental instead.
* **Filter**: a linear four-pole ladder with zero-delay feedback (24 dB/oct, resonance `reso` 0..0.97, where 1
  would self-oscillate; the input is raised by half the resonance's bass loss). Cutoff = the sound's cutoff
  x key tracking x its own ADSR envelope (deeper with velocity) x the dynamic (velocity x expression) x
  `params.cutoff`.
* **Notes that join.** A note after silence starts from fresh phases (set 20 ms before it, in silence). A
  re-struck note that follows without silence starts new envelopes from the level of the moment. A `legato`
  note within 40 ms of the previous end is *slurred*: it glides to its pitch (raised cosine, 60-90 ms by
  default, `glide` to change) and both envelopes simply continue. Every setting is a number that travels to the
  next note's value, so the sound may change from note to note.
* **Vibrato** (lead): a 5.2-5.6 Hz LFO whose depth is zero for the first 0.3 s of every note and then fades in
  over 0.35 s (measured: 0.14 cents std in the first 0.25 s, 8.9 cents std, 12.8 peak, on the held note).
* **Drift**, deterministic from the seed: +-0.8 cents per note, a +-0.7 cent wander, level +-3 %, cutoff +-2 %.

| Lead sound | Oscillators | Filter | Envelopes, vibrato |
| --- | --- | --- | --- |
| `saw` (bright saw lead) | saw + a detuned saw pair at 0.62 (10 cents, beat <= 2.4 Hz) | 2.6 kHz at C4, key tracking 0.55, resonance 0.22, envelope +1.7 oct | attack 5 ms, sustain 0.82, release 0.11 s; vibrato 13 cents |
| `square` (hollow) | half-width pulse + a pulse pair at 0.5 (7 cents): odd harmonics only (even ones measured -142 dB) | 2.1 kHz, tracking 0.6, resonance 0.32, envelope +1.4 oct | attack 6 ms, sustain 0.85; vibrato 11 cents |
| `soft` (sine-like) | triangle + 0.22 saw, a triangle pair at 0.4 (6 cents) | 820 Hz, tracking 0.85, almost no resonance; the dynamic moves it 1.5 oct per unit: a soft note is nearly a sine, a loud one lets the saw through (3rd harmonic +13.2 dB from vel 30 to 120) | attack 18 ms, sustain 0.9, release 0.16 s; vibrato 16 cents |

| Bass sound | Oscillators | Filter | Envelopes |
| --- | --- | --- | --- |
| `round` | saw 0.7 + square 0.45 + a square pair 0.3; fundamental sine 0.5, octave-below sine 0.3 | 250 Hz at C2, tracking 0.5, resonance 0.16, envelope +2.6 oct falling in 0.2 s to 0.12: the pluck (share above 5 f0: 11.1 dB more in the attack than in the body) | attack 3 ms, sustain 0.75, release 80 ms |
| `acid` | one saw; fundamental sine 0.2 | resonance 0.82; resting cutoff 1.45 x the note (between the first two harmonics), envelope +3.4 oct falling in 0.22 s to the resting cutoff (48.6 dB attack - body) | sustain 0.6, release 60 ms, slide 60 ms; accents: +1.1 oct, 30 % shorter envelope, a little more resonance |
| `sub` (deep) | triangle 0.45 + saw 0.12; fundamental sine 1.0 (2nd harmonic of the held note -35.4 dB) | 150 Hz at C2, tracking 0.7, envelope +1.6 oct, 0.14 s | attack 10 ms, sustain 0.85, release 0.12 s |

The acid bass's resting cutoff is **not** moved by velocity or expression (iteration D3 below); velocity deepens
its envelope and raises its level. Sweep it with `params.cutoff`, per note or as a curve.

**The keys** (`synth_poly.py`), one voice per note.
* `pluck` (`synth_kernels.osc_voice`): a saw mixed 35 % toward a square, plus a mirrored detuned saw pair at
  0.38 (9 cents, beat <= 1.8 Hz), into two cascaded state-variable low-passes (first stage Q 1.5). Cutoff
  1.5..3.7 x the note with velocity, plus a fast envelope (tau 85 ms) that adds 1.5..11.5 times that with
  velocity.
* `epiano`: **FM, computed as its partials.** A two-operator FM pair `sin(c x + I sin(m x))` has partials at
  `(c + n m)` times the base frequency with amplitudes `J_n(I)` (Bessel functions); `synth_kernels.fm_partials`
  computes them for the index curve of the note, and `additive_voice` sums them as sines. Partials that would
  lie above 19.5 kHz are left out, so this is FM without its aliasing (checked against direct phase modulation:
  2e-11 at index 1.3, 8e-6 at index 7.9, the Bessel table's interpolation). The body is a 1:1 pair whose index
  falls from its attack value (0.7..3.0 with velocity) to its held value (0.3..1.1) in 0.32 s: bright bark,
  mellow tail. The tine is a 1:14 pair (partials at 13 and 15 x the note, -5.6 dB re the fundamental in the first
  60 ms at vel 110, fading with a time constant of 0.16 s: -86 dB at 1 s). A tremolo moves the note between the
  speakers (4.6 Hz, `tremolo` 0.25; left = g (1 + p), right = g (1 - p), so the mono sum does not move).
* `bell`: one FM pair in the ratio 1 : 3.5. Its partials are at 1, 2.5, 4.5, 6, 8 ... x the note (measured:
  +3.1 dB at 2.5 x and +1.8 dB at 4.5 x re the fundamental in the first half second at vel 110, nothing at 2 x:
  -80 dB or less). The index falls from 0.6..2.1 to 0.22..0.52 in 0.9 s, so the strike is bright and the ring
  settles on the note.
* All three: 2 ms attack, a **natural two-rate decay while the key is held** (time constants halve every 2.5
  octaves up: at C3 the level is 15.2 / 5.5 / 6.1 dB lower after 1.8 s for pluck / epiano / bell, at C6 a further
  3.7 / 4.0 / 3.4 dB), and a release when the key is lifted (t60 0.44 / 0.34 / 0.96 s). The FM sounds beat
  slowly, as if a weaker mirrored pair ran beside each partial (it cannot move the pitch).

**The strings** (`synth_poly.py`, `osc_voice`). Per note: a saw; a mirrored detuned saw pair at 0.13 each (9
cents, beat <= 1.8 Hz); and **three ensemble copies** of the saw at 0.24 each. A string machine's ensemble is
three delay lines modulated by two LFOs, 120 degrees apart. A delayed oscillator is the oscillator with its
phase shifted, so each copy is the same saw at frequency `f (1 - d'(t))` with `d(t)` the sum of a 0.63 Hz and a
6.1 Hz sine (peak detune 6 and 7 cents), the three copies 120 degrees apart and the same for every note (the
whole chord moves together, as through one machine). No delay line, no interpolation filter: the copies read
the same band-limited table. The mean frequency of every copy is exactly the note, and the unmodulated saw is
stronger than the three copies together, so the pitch does not move (0.36 cents worst with the ensemble on).
Filter: two state-variable low-passes, cutoff `200 Hz + f0 (1.6 + 9 d^1.5)` with d the dynamic (velocity x
expression). Attack 0.32 s (a short note: 40 % of its length; measured 0.22 s to -3 dB), release 1.2 s (t60
1.25 s), during which the pair and the copies fade first so the tail cannot re-swell. 40 Hz high-pass.

**Stereo.** Lead and bass are mono (L == R exactly). Keys: the pluck's pair is panned left and right, the FM
notes sit a little left (low) to right (high), plus the folder's M/S bus widener at 0.6. Strings: pair and
ensemble copies are panned (the middle copy and the saw stay centred), plus the widener at 0.7. For both the
widener leaves `(L+R)/2` unchanged (-145 dB or better, float32 rounding).

## Params (`NoteEvent.params`, all optional)

| Param | Ids | Default | Meaning |
| --- | --- | --- | --- |
| `sound` | all four | the part's sound | a named sound for this note |
| `cutoff` | lead, bass, keys `pluck`, strings | 1.0 | multiplier on the cutoff (0.05 .. 16): a number, or a curve `[[t_s, value], ...]` from the note start (a filter sweep on a held note) |
| `reso` | lead, bass | the sound's | resonance 0 .. 0.97 (keys `pluck`: the first stage's Q, 0.5 .. 8, default 1.5) |
| `env` | lead, bass, keys `pluck` | 1.0 | multiplier on the depth of the filter envelope (0 .. 3) |
| `decay` | lead, bass | the sound's | decay time of the filter envelope (s). Keys: a multiplier on the decay times (0.1 .. 8) |
| `attack`, `release` | lead, bass, strings; `release` also keys | the sound's | amplitude attack / release (s); the release is capped by `tail` |
| `legato` | lead, bass | False | same as articulation `legato` |
| `glide` | lead, bass | 0 (slurred: 0.06-0.09) | seconds to reach the pitch; on a re-struck note too if written |
| `bend` | lead, bass, keys `pluck`, strings | none | `[[t_s, semitones], ...]`, +-12 |
| `vibrato`, `vib_rate`, `vib_delay` | lead | 1.0, the sound's | depth multiplier (0 = off), rate (Hz), seconds before it starts |
| `detune` | lead, bass, keys `pluck`, strings | 1.0 | multiplier on the detune (0 .. 3) |
| `pw` | lead, bass | 0.5 | pulse width (0.05 .. 0.95) |
| `sub` | bass | 1.0 | multiplier on the two sines past the filter |
| `bright` | keys `epiano`, `bell` | 1.0 | multiplier on the FM index (0 .. 2) |
| `tremolo` | keys `epiano`, `bell` | 0.25 / 0 | depth of the left-right tremolo (0 .. 0.9) |
| `ensemble` | strings | 1.0 | depth of the ensemble (0 = off .. 2) |
| `width` | keys, strings | 1.0 | stereo spread of the note's own oscillators (0 .. 1) |

Constructor options: `sound`, `calibrated`, `limiter`, and for keys and strings `width` (the bus widener).
Expression (`expr`) scales the dynamic of a held note continuously: level on all four, and with it the cutoff
(lead, bass `round`/`sub`, pluck, strings) or the FM index (epiano, bell).

## Aliasing: how it is avoided and how it is measured

The folder's rule holds: **no stage may create a partial above Nyquist**, so nothing needs oversampling.
* Oscillators read band-limited tables with no partial at or above 19.5 kHz. The monophonic voice reads a
  *stack* of them (one per semitone) and cross-fades between the two that are safe for the frequency of the
  moment, so a glide or a vibrato never reads a table that is too rich and a low note is never dull because a
  high one follows. A pulse is the difference of two saw reads, band-limited at every width.
* The tables are as long as the read needs: 4096 points for the top notes, 32768 at C1 (iteration D1).
* FM is computed as partials; the ensemble as phase-shifted oscillators.
* Filters are linear (the ladder too: no saturation anywhere). A moving linear filter adds sidebands a few
  hundred Hz wide at most, 4.5 kHz below Nyquist.

Measured with the folder's detector (`synth_analysis.alias_floor`: the strongest component that is not a
partial, dB re the fundamental, Kaiser window; a naive saw reads -22.9 dB), filter wide open (`cutoff` 8), FM
index doubled, velocity 127:

| dB re f0 | whole range, every 6 semitones (worst note) | attack segment | with the modulation on |
| --- | --- | --- | --- |
| lead `saw` / `square` / `soft` | -137.1 (C2) / -139.4 (C3) / -150.4 (C3) | -132.7 / -135.9 / -152.2 | vibrato: see below |
| bass `round` / `acid` / `sub` | -144.8 (C3) / -121.2 (C1) / -160.8 (C1) | -143.1 / -99.7 / -165.6 | |
| keys `pluck` / `epiano` / `bell` | -122.7 (C3) / -140.7 (F#4) / -128.6 (C7) | -97.2 / -123.9 / -95.6 | epiano with tremolo, top notes: -119.3 |
| strings | -124.2 (C5) | -115.2 | ensemble on, top notes: -126.0 |

Three things about these rows that are not obvious:
* **Modulation is switched off for the strict rows** (vibrato, tremolo, ensemble): their sidebands are real
  partials of the sound, but they are not harmonics, and the detector would count them. With the ensemble on,
  the gaps between the partials are filled by its own sidebands below about C6, so there it can only be
  measured on the top notes (windows widened by 110 Hz). That the lower notes are clean with the ensemble on is
  an argument from construction (the same kernel, the same tables), not a measurement.
* **The attack rows use windows widened by 60 Hz** (150 Hz for the acid bass) and notes from C4 up. In the
  attack the envelopes modulate every partial, which widens its line: the residue measured at -70 to -76 dB sat
  18 to 30 Hz beside the fundamental and vanished with the envelope switched off (-135.9 dB). A folded partial
  would land anywhere; one that happened to land within 60 Hz of a true partial would be missed.
* The octave-below sine of `round` and the bell's partials lie on a grid of half the note's frequency; the
  detector takes that grid (`base_hz`).

## Calibration

`calibration.json` holds, per id and sound, the gain at every third semitone
(`python music/instruments/synth/synth_calibrate.py`, about a minute; the dark layer's entries are kept as they
are). Targets at velocity 96: lead and bass -20 LUFS; keys -21, strings -21.5 (they play chords of 6 to 10
notes; inside the contract's +-2 dB). The bass follows the sub's rule below E2: half of its natural K-weighted
fall-off is left in (the lowest notes end 1.5 to 2.6 dB under the reference instead of pumping 30-40 Hz).
Level law: `(dynamic / dynamic at 96) ^ gamma`, gamma 1.2 lead, 1.1 bass, 1.0 strings, 1.4 keys (0.9 above
velocity 96: a harder touch is mostly brighter there).

## Measurements (`test_results.json`: 527 checks, 0 failures, 336 of them these four ids; `audition/*_v3.json`)

| | synth_lead (saw / square / soft) | synth_bass (round / acid / sub) | synth_keys (pluck / epiano / bell) | synth_strings |
| --- | --- | --- | --- | --- |
| level vel 96, median over the range (LUFS M-max) | -19.89 / -19.85 / -19.84 | -19.77 / -19.80 / -19.75 | -21.42 / -21.19 / -21.17 | -21.46 |
| loudness spread, every 2nd semitone (dB) | 0.61 / 0.38 / 0.34 | 2.40 / 1.82 / 2.90 (by design: the low notes) | 0.54 / 0.41 / 0.43 | 1.20 |
| pitch worst, modulation off, every 6 st (cents) | 0.58 / 0.57 / 0.57 | 0.76 / 0.57 / 0.57 | 0.75 / 0.76 / 0.76 | 0.36 (ensemble on: 0.36) |
| pitch worst, battery (cents) | 1.10 (mean through the vibrato, YIN) | 0.29 | 0.76 | 0.21 |
| dynamic range vel 30 -> 120, battery (dB) | 14.65 | 14.01 | 15.97 | 12.62 |
| smallest velocity step, 8 velocities x 3 registers (dB) | +1.69 / +1.63 / +1.69 | +1.54 / +1.15 / +1.81 | +1.23 / +1.04 / +1.27 | +1.41 |
| velocity changes the tone (vel 120 against 30) | centroid x 1.28 / x 1.29 / 3rd harmonic +13.2 dB | 3rd harmonic +12.5 dB / share above 5 f0 in the attack +22.6 dB / 3rd harmonic +10.6 dB | centroid x 1.44 / x 1.49 / x 2.17 | centroid x 1.55 |
| peak, single note vel 127 (dBFS) | -11.0 | -12.9 | -9.2 | -12.4 |
| peak / true peak, loudest chord at max polyphony | -11.2 / -11.2 | -10.0 / -10.0 | -2.0 / -1.9 (limiter) | -2.0 / -1.9 (limiter) |
| limiter gain reduction | never | never | 4 notes vel 80: 0; 6 notes vel 96: 0 / 1.8 / 0; 10 notes vel 127: 4.2 / 6.0 / 1.0 dB; audition 0.70 | 6 notes vel 90: 0; 8 notes vel 96: 0, vel 127: 2.4 dB; audition 0.16 |
| release t60 / worst re-swell | 0.20 s / 0.0 dB | 0.17 s / 0.0 dB | 0.44, 0.34, 0.96 s / 0.0 dB | 1.25 s / 0.7 dB |
| worst note-off click score, 5 pitches (dB, < 12) | 0.5 / 1.3 / 0.4 | 1.1 / 2.4 / 1.7 | 1.3 / 0.0 / 0.3 | 0.9 |
| lines: worst click score at every boundary | 2.3; changing sound on every note: 0.0 | 1.8 / 1.4 / 4.2; changing sound: 6.7 | | held 8-note chord: 0 clicks |
| a repeated note: level spread (dB, < 2) | 0.82 / 1.15 / 1.03 | 0.73 / 0.83 / 0.42 | 0.87 / 0.44 / 0.63 | 0.97 |
| stereo: side/mid, L/R correlation | mono, L == R | mono, L == R | 6-note chord: -9.5 dB, 0.80 / -12.5, 0.90 / -14.4, 0.94 | 8-note chord: -8.6 dB, 0.76 |
| mono fold-down loss overall / worst octave band (dB) | 0 | 0 | 0.59 / 0.77 (pluck; the FM sounds less) | 0.62 / 1.02 |
| render 120 s of dense writing | 0.6 s (384 8ths) | 0.7 s (384 8ths) | 8.2 s (1536 notes, all three sounds) | 3.6 s (48 bars x 8 voices) |

**Lead.** Glide C4 -> G4 written as 0.25 s: 320.6 Hz mid-way, monotonic, lands at -0.17 cents, junction click
-1.3 dB. A re-struck connected note has 8.2 dB more energy above 4.5 kHz in its first 60 ms than the same note
slurred (the filter envelope starts again); across a slur the level changes by 0.86 dB. Vibrato rate 5.62 Hz;
`vibrato: 0` leaves 0.06 cents std. A bend of +2 semitones lands at +0.12 cents.

**Bass.** Slide C2 -> G2: 80.0 Hz mid-way, lands at -0.20 cents, junction click -3.5 dB. The octave-below sine
of `round` is -10.9 dB re the fundamental at C3 and off at D1 (-129 dB). Below 20 Hz: -37.0 to -41.6 dB re
total at C1 and G1 for all three sounds; a bass line in 8ths: 20-60 / 60-120 / 120-250 Hz = -2.9 / -3.7 / -13.3
dB, below 20 Hz -38.1 dB. An accent (vel 124 against 96) puts 7.9 dB more above 5 f0 into the acid attack.

**Strings.** With the ensemble the 4th harmonic of a held C5 moves by 2.34 dB (std); with `ensemble: 0` and
`detune: 0` it stands still (0.01 dB). An expression swell 0.25 -> 1 raises the level by 9.4 dB and the share
above 4 f0 by 4.5 dB. A 0.3 s note still reaches -23.9 LUFS.

**Auditions (v3, dry, calibrated level).** lead 77.6 s, LUFS-I -22.3, peak -10.6 dBFS, 0 clicks; bass 73.1 s,
-21.4, -7.2 dBFS (one `find_clicks` flag: the first saw edge of an accented acid note, see the self-critique);
keys 102.0 s, -19.9, -2.0 dBFS (limiter 0.70 dB, on the 10-note chord and the ff chords); strings 89.8 s,
-16.8, -2.0 dBFS (limiter 0.16 dB, in the 8-note swell). Content after the default audition (scale, chord,
crescendo, leitmotif): every named sound in a phrase, a filter sweep, the same figure at velocity 40 / 80 /
120; keys also an FM index sweep, strings short notes and a swell.

### Velocity to loudness (LUFS momentary max, one 2 s note, dry, seed 1)

The grid of `music/tools/dynamic_tables.py` (which measures the default sound of each id: the rows marked *).
Every step rises; the smallest in these tables is +1.04 dB.

| Id / sound | Pitch | vel 20 | 36 | 50 | 64 | 78 | 92 | 108 | 127 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| lead `saw` * | D#3 | -36.1 | -30.0 | -26.6 | -24.0 | -21.9 | -20.2 | -18.5 | -16.8 |
| | F#4 | -36.2 | -30.1 | -26.6 | -24.0 | -21.9 | -20.1 | -18.4 | -16.7 |
| | A5 | -36.2 | -30.0 | -26.6 | -24.0 | -21.9 | -20.1 | -18.4 | -16.8 |
| lead `square` | D#3 | -36.3 | -30.2 | -26.8 | -24.2 | -22.1 | -20.4 | -18.7 | -17.0 |
| | F#4 | -36.0 | -29.9 | -26.5 | -23.9 | -21.9 | -20.1 | -18.5 | -16.8 |
| | A5 | -35.9 | -29.7 | -26.3 | -23.9 | -21.8 | -20.1 | -18.5 | -16.8 |
| lead `soft` | D#3 | -36.9 | -30.5 | -26.9 | -24.2 | -22.1 | -20.4 | -18.7 | -17.0 |
| | F#4 | -37.2 | -30.6 | -26.9 | -24.1 | -22.0 | -20.2 | -18.5 | -16.7 |
| | A5 | -37.9 | -31.0 | -27.1 | -24.2 | -22.0 | -20.2 | -18.4 | -16.7 |
| bass `round` * | C2 | -35.3 | -29.6 | -26.3 | -23.9 | -21.9 | -20.3 | -18.8 | -17.2 |
| | C3 | -35.8 | -29.8 | -26.5 | -24.0 | -21.9 | -20.3 | -18.7 | -17.1 |
| | C4 | -37.9 | -31.1 | -27.3 | -24.4 | -22.2 | -20.3 | -18.5 | -16.8 |
| bass `acid` | C2 | -35.0 | -29.1 | -26.3 | -23.7 | -21.9 | -20.5 | -17.9 | -16.8 |
| | C3 | -34.6 | -29.0 | -25.9 | -23.5 | -21.6 | -20.1 | -18.4 | -16.4 |
| | C4 | -34.7 | -29.1 | -25.9 | -23.6 | -21.7 | -20.1 | -18.4 | -16.3 |
| bass `sub` | C2 | -36.7 | -30.6 | -27.2 | -24.5 | -22.3 | -20.5 | -18.7 | -16.8 |
| | C3 | -36.6 | -30.6 | -27.1 | -24.4 | -22.1 | -20.2 | -18.2 | -16.2 |
| | C4 | -36.3 | -30.5 | -27.1 | -24.4 | -22.2 | -20.3 | -18.1 | -15.9 |
| keys `pluck` * | D#3 | -39.4 | -32.4 | -28.5 | -25.6 | -23.2 | -21.3 | -19.9 | -18.7 |
| | F#4 | -39.9 | -32.9 | -28.9 | -25.9 | -23.4 | -21.3 | -19.9 | -18.6 |
| | A5 | -39.8 | -32.8 | -28.9 | -25.9 | -23.4 | -21.3 | -19.8 | -18.6 |
| keys `epiano` | D#3 | -38.8 | -31.7 | -27.9 | -25.1 | -23.1 | -21.4 | -20.3 | -19.0 |
| | F#4 | -39.5 | -32.3 | -28.3 | -25.4 | -23.2 | -21.4 | -20.2 | -19.2 |
| | A5 | -40.3 | -33.0 | -28.9 | -25.8 | -23.4 | -21.4 | -20.1 | -19.0 |
| keys `bell` | D#3 | -40.2 | -33.0 | -29.0 | -26.0 | -23.6 | -21.6 | -20.1 | -18.9 |
| | F#4 | -40.5 | -33.3 | -29.2 | -26.2 | -23.7 | -21.6 | -20.0 | -18.6 |
| | A5 | -41.0 | -33.7 | -29.5 | -26.3 | -23.7 | -21.5 | -19.9 | -18.4 |
| strings * | D#3 | -34.8 | -29.7 | -26.9 | -24.8 | -23.0 | -21.6 | -20.2 | -18.8 |
| | F#4 | -35.7 | -30.5 | -27.6 | -25.3 | -23.5 | -22.0 | -20.6 | -19.1 |
| | A5 | -36.4 | -30.9 | -27.8 | -25.4 | -23.6 | -22.1 | -20.7 | -19.2 |

Range from velocity 20 to 127: lead 19.0 to 21.2 dB, bass 18.1 to 21.1, keys 19.8 to 22.6, strings 16.0 to 17.2.

## Iterations (before -> after)

As in Part A: the weakest measured point, a fix, a new measurement. Timing numbers were taken while about
twenty other sessions shared the machine.

Before the first audition (development):

* **D1 the linear table read left images on low notes.** Reading the 8192-point tables with linear
  interpolation leaves images of partial k at about a_k (k/N)^2: lead `saw` C2 **-112.3 dB**, acid bass C1
  **-106.5**, keys pluck C2 **-105.4**, strings C4 **-120.9** (the dark layer's top notes, where it is measured,
  are at -122). Fix: tables as long as the read needs (K/N^2 under -125 dB: 4096 points at the top, 32768
  at C1), in one flat array per stack. After: **-137.4 / -144.9 / -134.3 / -131.7 dB**.
* **D2 ticks at note-offs of low, dark notes.** Click scores at note-off: bass C1 **20.5** (round) and **24.5**
  dB (sub); electric piano C2 **28.3**, pluck C2 **13.6** (contract: < 12). In absolute terms they were tiny
  (-105 dBFS above 3 kHz, 78 dB under the note), but a dark note has nothing up there to hide them. Causes:
  the release began with a corner in the amplitude, and for the keys the smoothing started one control point
  late, leaving one step at the full release slope. Fix: two cascaded one-poles on the amplitude (mono voice),
  the corner rounded from the control point before the note-off (keys). After: **-7.1 / 0.6 / 8.3 / 3.1 dB**.
* **D3 a louder acid note measured quieter.** Velocity moved the resting cutoff, and with a resonance this high
  the peak sat on a harmonic at one velocity and beside it at the next: C4 **-3.77 dB** from vel 92 to 108, C2
  **-1.32 dB** from vel 108 to 127. Fix: the resting cutoff follows the keyboard at 1.45 x the note and no
  longer moves with velocity or expression. After: every step rises, the smallest **+1.15 dB**.
* **D4 a change of sound between connected notes chirped.** An acid note followed by a re-struck `sub` note ran
  its new envelopes through the old sound for a few milliseconds: click score **24.5 dB**. Fix: a re-struck,
  connected note gets its settings 12 ms before it starts. Then a *slurred* change of sound, with no attack to
  hide behind, scored **21.2 dB** with the faster travel: a slurred note's settings now travel over 40 ms.
  After: **6.7 dB** over a line that changes sound on every note (lead: 0.0 dB).
* **D5 energy below 20 Hz from the bass's attack.** A 3 ms attack on a 33 Hz note: **-34.6 dB** re total below
  20 Hz at C1 (round), -34.7 (acid). Fix: a 20 Hz second-order high-pass on the bass. After: **-37.9 / -37.0 dB**
  (G1: -41.6 / -41.2).
* **D6 the strings were narrow and their filter barely followed a swell.** Side/mid of single notes **-17.3 to
  -9.4 dB** over the range; after wider panning of the copies and the bus widener **-12.4 to -5.2 dB** (8-note
  chord -8.6 dB, mono loss 0.62 dB). An expression swell raised the centroid only x 1.15; the cutoff law went
  from `300 + f0 (2.2 + 7.5 d^1.5)` to `200 + f0 (1.6 + 9 d^1.5)` (x 1.18; the test now measures the share above
  4 f0: +4.5 dB).
* **D7 FM chords were slow, and so was the test.** 120 s of 4-note chords in 8ths: **23.5 s**, most of it in
  `scipy.special.jv` for every control point. A Bessel table read with linear interpolation: **11.2 s** (8.2 s
  in the final run, on a quieter machine). And `alias_floor` looped over every partial: about a second per call for a 33 Hz note
  (49 of the bass test's 78 s). Its mask is now computed without the loop (compared with the loop on 60 random
  cases: identical; the dark layer's alias rows are unchanged).

Audition versions (JSON of all three kept in `audition/`; the PNGs are git-ignored):

| Version | Weakest point found | Before | After |
| --- | --- | --- | --- |
| v1 -> v2 | keys lean on the safety limiter in ordinary chords | audition gain reduction 3.04 dB (peaks before the limiter: 10-note chord at vel 88 -0.3 dBFS, 5-note chords at vel 120 +1.0 dBFS); strings 0.66 dB | 0.70 dB; strings 0.16 dB (keys calibrated to -21 LUFS, exponent 0.9 above vel 96; strings to -21.5) |
| v1 -> v2 | the audition's crescendo was written for a sustaining instrument | keys: one held, decaying note under a rising expression curve, -35 LUFS and falling | 12 strokes with rising velocity, from about -45 to -17 LUFS, each brighter |
| v1 -> v2 | (measurement) the audition's click numbers were false alarms | bass: 26.0 dB at a note-off, 32.3 dB at a junction, measured with this folder's older helper (median of the surroundings) | no boundary of the same audio scores above 4.4 dB when measured as `core.analysis.click_score` measures now (90th percentile); slurs 0.9 dB at most |
| v2 -> v3 | a repeated FM note was not the same loudness twice | 10 repeats of a bell note: level spread **5.63 dB** (D2), 4.87 (D3), 3.11 (D4); electric piano 2.48 dB; bell over the range 3.80 dB. The slow beat started at a random phase, and on a low note, whose beat takes many seconds, that is just a random level | **0.63 dB** at all three pitches; electric piano 0.45 dB; bell over the range 0.43 dB (the beat starts at its maximum, half as deep, never slower than 0.1 Hz per partial number). The repeated-note row now runs for every sound at two or three pitches |
| v2 -> v3 | tried and taken out again | letting the notes of a chord land 0-5 ms apart to keep their attack peaks from adding up | no reliable gain: limiter on a 10-note chord at vel 88: pluck 1.27 -> 2.31 dB, electric piano 1.66 -> 1.20 dB; 6 notes at vel 96: 0.20 -> 0.00 and 0.74 -> 0.24 dB. The peaks come from the waveforms of the first tens of milliseconds, not from the 2 ms attacks. Written timing stays exact |

## Self-critique (I cannot listen: reasoned from measurements, spectrograms and how such synths work)

**What could not be judged by ear is every choice of tone.** The cutoffs, envelope times, resonances, FM
indices, the vibrato's depth and rate, the ensemble's depth: all are set from what such instruments usually
do and checked only for structure (the square has no even harmonics, the bell's partials are where they
should be, the pluck is brighter in its attack). Whether `saw` is pleasantly bright or harsh, whether `acid`
squelches, whether the electric piano sounds like one: nobody has heard it. The composer should treat the
sounds as starting points and the params as the way to move them.

1. **Nothing is driven.** Every stage is linear, which is what keeps the alias floor at numerical noise, but an
   analog filter saturates. The acid bass in particular is cleaner than its model: a real one distorts when the
   resonance rings, and that grit is much of its character.
2. **The acid bass's resonance is tied to the note.** With the resting cutoff at 1.45 x every note, the
   resonance has the same relation to every pitch. A real acid line keeps one cutoff, so some notes ring and
   others do not, and that unevenness is part of the style. Here it has to be written with `params.cutoff`
   (the audition's sweep section does). It is also the one sound whose filter does not open with expression.
3. **The lead's second oscillator is not a classic second oscillator.** It is a weaker mirrored pair, so the
   beat never cancels the fundamental and the pitch is exact, but two equal detuned saws phase more deeply.
   There is no oscillator sync, no noise source, and the pulse width does not move by default. The lead is
   mono and dry: in a mix it needs the hall or a delay to have any space.
4. **The vibrato is an LFO.** One rate per sound, the same on every note, the same delay. A player's vibrato
   varies with the phrase. Depth (13 cents peak on `saw`) and delay (0.3 s) are guesses.
5. **The electric piano's tine is loud by my own choice**: -5.6 dB re the fundamental in the first 60 ms at
   vel 110 (C3), at 13 and 15 x the note. It may read as glassy rather than as a hammer on a tine; lower
   velocities and `bright` below 1 soften it. Neither FM sound copies an existing patch: the index laws are
   mine. Above E6 the tine's partials would pass 19.5 kHz and are left out, so the top octave has no tick.
6. **Keys chords reach the limiter.** Six electric-piano notes at vel 96 take 1.8 dB of gain reduction (0 to 1.8
   over three seeds), ten notes at vel 127 take 4 to 6 dB. The limiter is smooth, but it ducks the chord for
   about 100 ms. Pluck and bell are easier (0 at 6 notes, vel 96). Chords of four notes at mf never touch it.
7. **The ensemble is cleaner than a real one.** It is three phase-modulated copies with no mean delay: no
   comb colouring, no delay-line noise, and an unmodulated saw that is stronger than the copies and stands
   still under the shimmer. A real string machine has no dry signal at all. I kept the dry saw because without
   it the line at the note's frequency vanishes for some pitches and depths and the measured pitch jumps to a
   sideband; `ensemble` up to 2 deepens it. Whether the result is lush or merely a chorus needs ears.
8. **Below C6 the ensemble's cleanliness is argued, not measured** (see the aliasing section), and the attack
   rows could miss a folded partial within 60 Hz of a true one.
9. **The bass changes character at the bottom.** Between E2 and A1 the octave-below sine hands over to the
   fundamental, and below E2 the calibration leaves the level up to 2.6 dB under the reference. Both are
   deliberate (nothing under 20 Hz, no boom at C1), but a `round` line that crosses E2 does not have one
   uniform tone.
10. **The pluck is a cousin of `synth_arp`** (saw, pair, resonant low-pass with a fast envelope). It is
    brighter, sustains longer and has no shimmer, but in one piece the two will not sound like two families.
11. **One `find_clicks` flag in the bass audition** (t = 44.69 s): an accented acid note after a gap. Its first
    saw edge passes the fully open filter 13 to 16 dB above the edges 9 ms either side, because the accent's
    envelope has already fallen by then. That is the accent's bite, as designed, and a real 303's accent is a
    slower "wow": possibly too sharp.
12. **Memory.** The table stacks of the monophonic voice take 12.5 MB (lead) and 15.3 MB (bass), built once
    per process; the FM sounds use one 1 MB table of Bessel functions.

## For the lead (after merging)

* **Shared tables to refresh**: `music/tools/dynamic_tables.json`, `music/perform/instruments.json`,
  `music/perform/response.json` (not touched here). `describe()` of the four ids has two extra keys, `sounds`
  and `default_sound`. `CREDITS.md` needs nothing: there are no samples.
* **CONTRACT.md**: the `synth` row of the id table (add the four ids), the polyphony list (lead 1, bass 1, keys
  10, strings 8). The articulations are the standard `sustain` and `legato`.
* **Suggested seats** (pan, width, hall send in dB; the mixer's keys):

  | Id | pan | width | send | Notes |
  | --- | --- | --- | --- | --- |
  | `synth_lead` | 0.0 | 0.0 (it is mono) | -12 | high-pass about 120 Hz; a dry mono lead has no space of its own |
  | `synth_bass` | 0.0 | 0.0 | none | like `synth_sub`: centred, no hall; high-pass 28 Hz. Unlike the sub it has harmonics: no low-pass |
  | `synth_keys` | -0.25 | 0.8 | -13 | beside the piano's seat (-0.30) |
  | `synth_strings` | 0.0 | 1.0 | -12 | like `synth_pad` (send -14) but a little further back; high-pass about 120 Hz |

  The stream mixer's stem rule `synth_*` puts all four in the `synth` stem. In a song the bass may belong in
  `low` and the keys in `keys`: a piece's mix settings can say so.
* **Visual kind for the app**: family `synth` for all four. `synth_lead` and `synth_bass`: **`glow`** (a light
  with its label, as the sub has). `synth_keys`: **`piano`** (a keyboard whose notes ring and decay). 
  `synth_strings`: **`glow`**. There is no kind for a synthesizer with players; these are the closest.

---

## Files

| File | What |
| --- | --- |
| `instrument.py` | the dark layer's three instruments; `INSTRUMENTS` with all seven ids |
| `synth_dsp.py` | the dark layer's numba kernels: wavetables, oscillators, shimmer, SVF, pad voice, smoothers, widener, limiter (not changed by Part B, which uses its tables' partials, widener, smoothers and limiter) |
| `synth_common.py` | Part B: the base class (named sounds, calibration per sound, level law), reading of note params |
| `synth_kernels.py` | Part B's numba kernels: table stacks, the monophonic voice with its ladder filter, envelopes of a line, the polyphonic oscillator voice, the additive voice and the FM partials |
| `synth_mono.py` | `synth_lead`, `synth_bass` and their sounds |
| `synth_poly.py` | `synth_keys`, `synth_strings` and their sounds |
| `synth_analysis.py` | alias floor (+ naive-saw control; partial grid and fixed window guard for Part B), mono fold-down, sub bands, harmonic levels, period-synchronous release rise, batched click scores |
| `synth_calibrate.py` -> `calibration.json` | loudness calibration: Part B by default, the dark layer with `--dark` |
| `test_synth.py` -> `test_results.json` | standard battery + synth checks for all seven ids; exits 1 on failure |
| `make_audition.py [tag] [ids]`, `synth_audition.py` -> `audition/<id>_<tag>.*` | default audition + arp pattern (Dm-Bb-Gm-A 16ths, then vel 50->125) / sub bass and glide lines / pad evolving chord / Part B: every sound in a phrase, a filter sweep, three dynamics |

Core use: `core.audition.default_audition`/`render_audition` unchanged; extra sections appended, extra
measurements stored under `"synth_extra"` in each audition JSON. `synth_analysis.boundary_click_scores`
re-implements `core.analysis.click_score` with the high-pass computed once (it imports the private
`core.analysis._hf`); by default it still compares with the median, as when the dark layer's audition numbers
were measured, and with `percentile=90` as the core does now (used for Part B). `release_rise_db` is
`release_report`'s `max_rise_db` with a period-synchronous window (Part A, item 6). Core is not modified.
