# tower_bells: tubular_bells, church_bell

The slot machine's bell turned into a funeral toll. The drowned cathedral's tower bell (`church_bell`, a large,
low, tolling bronze bell whose minor-third tierce gives it its mournful colour) and orchestral tubular bells
(`tubular_bells`, chimes) replace the twinkling celesta "payout" bell where the music needs to be darker. Both
sit in D minor at A4 = 440.

```
python music/instruments/tower_bells/test_tower_bells.py           # 113 checks, exit 0 = pass (~40-50 s, 1 process)
python music/instruments/tower_bells/make_audition.py              # audition/<id>_v<N>.wav/_dry.wav/.png/.json
python music/instruments/tower_bells/tower_bells_calibrate.py      # re-measure calibration.json (after model changes)
```

| id | articulation | sounding range | polyphony | tail | source |
| --- | --- | --- | --- | --- | --- |
| `tubular_bells` | `hit` | C4-F5 (60-77), every semitone | 4 | 10 s | VCSL samples (CC0), 48 takes of one 18-tube instrument |
| `church_bell` | `hit` | strike notes D2-D4 (38-62), every semitone | 3 | 15 s | procedural modal synthesis, our own code |

Both: velocity 1-127 changes level **and** timbre; `expr` is ignored (a struck bell cannot swell); same
`(notes, seed)` -> identical output; output dry, centred, natural stereo image (the mixer places them far back:
pan +0.30, width 0.6, send -4 dB).

## Articulations and params

**tubular_bells**, articulation `hit`. The duration is how long the tube rings **until the damper (the pedal)
falls**:
* `params.damp` = `True` (default): the felt damper falls at note-off (T60 0.6 s, its decay rate fades in over
  20 ms: no click). Write the ring you want to hear: a quarter-note duration is a damped quarter note.
* `params.damp` = `False` (or 0): let ring (l.v.) - no damper, the natural decay, fitted smoothly into the note's
  duration + `tail` (the recordings ring 8-40 s; here at most duration + 10 s, the last 2.5 s an accelerating fade).
* `params.damp` = a number: the damper's T60 in seconds (e.g. `1.5` = a light touch that lets the tube sigh out).
* `params.brightness` (-1..1): -6..+6 dB on the brightness shelf. `params.detune` (cents).
  `params.take` (a take key, e.g. `"TB2/TB_hit_D4_v4_2"`): force one recording (tests, calibration).
* Notes written at the same start are struck one after another within 0-20 ms (one player, one or two hammers).
* Option `TubularBells(limiter=False)`: no safety limiter (calibration only).

**church_bell**, articulation `hit`. A church bell has no damper: the bell rings out its natural decay whatever
the duration (the ring is fitted into duration + 15 s; the last 4 s fade). Polyphony counts written durations
(3 bells may be *struck* together; rings overlap freely).
* Successive strokes of the same pitch alternate **handstroke / backstroke** (a swinging bell: the clapper hits
  opposite sides, odd-order partials flip sign, the mouth faces the listener differently: upper partials +-1 dB).
  `params.stroke` = `"hand"` / `"back"` forces a side.
* `params.brightness` (-1..1): contact-filter corner x 2^(+-1) (a softer or harder clapper). `params.detune` (cents).
* Options `ChurchBell(limiter=False, render_seconds=None)` (calibration only).

Writing tips: a toll is one stroke per bar (2.5 s) or slower; the bell keeps singing between strokes (-12 dB
after 2.5 s at D3). For the funeral colour use D3 or A2 under the orchestra; D2 is a huge, rough, dark bell
(its prime and minor-third tierce are 14 Hz apart: real big-bell roughness).

## Pitch: how it is defined and measured

**Tubular bells.** A tube's partials are the bending modes of a free bar (here 0.63 : 1.22 : 2.00 : 2.95 :
4.05 : 5.3 : 6.7 ... x the strike note). Nothing sounds AT the strike note: it is a virtual pitch implied by
modes 4, 5, 6 (nearly 2 : 3 : 4). **Definition: strike note = f(mode 4) / 2** ("an octave below the fourth mode",
Rossing; Fletcher & Rossing). The instrument maker tuned to it: every recorded tube's mode 4 sits a consistent
2-13 cents above 2 x its named note (an instrument at about A = 442), while modes 5 and 6 scatter. Each of the 48
takes' mode-4 frequency is measured on the processed take (`calibration.json: root`) and the take is resampled so
mode 4 lands on 2 x the equal-tempered note. **Measured**: `measure_f0(y, 2 x f_note)` on renders of every
semitone at velocities 40/96/122 (different takes): worst **0.71 cents**; all 48 takes at their own tube within
5 cents. The battery's own pitch section is skipped for this id (at the strike note there is no partial, so
`measure_f0` falls back to fitting modes 4-6 to harmonics 2-4); that virtual-pitch estimate is reported as info:
**+24..-37 cents** depending on the take, because mode 5 is flat (2.94-2.97) and mode 6 wanders (4.00-4.09). It is
ill-defined for tubes and is not the tuning reference.

**Church bell.** True-harmonic tuning, as modern founders tune the five lowest partials: **hum 0.5, prime 1.0,
tierce 1.1892 (equal-tempered minor third), quint 1.4983 (ET fifth), nominal 2.0**. The perceived strike note of a
church bell is a virtual pitch close to an octave below the nominal; in a true-harmonic bell the prime sits on it.
**Definition: strike note = prime = nominal / 2 = 2 x hum.** Each partial is a split mode pair whose
power-weighted centre is placed exactly on the tuned frequency. **Measured** at every semitone D2-D4 (velocity
96): prime (unmodified battery, 0.03-0.6 s) worst 0.71 c (battery) / 1.14 c (every semitone), nominal 1.58 c,
hum 0.66 c (0.5-6 s), tierce vs the ET minor third 0.53 c.

## Levels

| | tubular_bells | church_bell |
| --- | --- | --- |
| reference level, vel 96 (LUFS M-max) | -20.29 / -20.31 | -20.23 |
| spread every 3 semitones, vel 96 | 0.51 dB | 0.92 dB |
| spread over every take (48, own tube, vel 96) | 0.04 dB | stroke to stroke (6 seeds): 0.63 dB |
| dynamic range vel 30 -> 120 | 15.65 dB | 14.32 dB |
| brightness vel 30 -> 120 (centroid, first 0.25 s) | D4 x1.25, A4 x1.24, E5 x1.26 | D2 x1.10, D3 x1.23, D4 x1.45 |
| peak, single note vel 127 | mid note -7.6 dBFS; worst of every note x 3 seeds -5.9 dBFS | mid -7.8 dBFS; worst of every bell x 4 seeds -4.3 dBFS (D4) |
| peak / true peak, battery fff cluster | -1.52 / -1.50 (limiter 0.36 dB on a 4-note fff chord) | -2.26 / -2.26 |
| limiter on ordinary material | 0 dB (single notes, 2-note vel 100 chords, both auditions) | 0 dB (single bells, 3 bells vel 96, 12-stroke toll, auditions) |
| DC, clicks | 0.00; 0 clicks (damper falls, re-strikes, phrase, auditions) | 0.00; 0 clicks (toll, auditions) |
| release | damper: T60 0.66 s, >= 30 dB down 0.5 s after note-off | T60 12.3-13.4 s; ends < -70 dBFS; rise in the ring <= 3.2 dB (D2 roughness) |
| render speed | 120 s of 2-voice quarters (384 notes): 6.2 s | 120 s toll (48 strokes): 2.4 s |

Each instrument ends in a transparent look-ahead **safety limiter** (-1.5 dBFS, 1 dB knee; adapted from
`bells/bells_common.safety_limiter`, copied, not imported). It is idle on every single note at velocity 127 and on
ordinary chords (tested); it only touches fff clusters of several notes struck at once.

## Sources and licences

* **tubular_bells**: VCSL (Versilian Community Sample Library), **CC0 1.0**, `Idiophones/Struck Idiophones/`:
  * `Tubular Bells 2/TB_hit_<C4..F5>_v2|v4_<n>.wav` (22 takes, diatonic C4-F5, soft + loud; sounding as named),
  * `Tubular Bells 1/chimes_<note>_<f|ff|fff>_rr<n>.wav` (9 loud takes; names are one octave low: `C3` sounds C4).
    The 9 `pp`/`p` takes are not used (noise floor only 38-54 dB under the strike, 120 Hz mains hum).
  * `Tubular Bells 3 - Legacy/chimes_<note>.ogg` (17 takes, chromatic; names are three octaves low: `C1` sounds
    C4). `chimes_C#2` (C#5) is not used (noise 44 dB under the strike).
  * Measured: the three folders are **one instrument** (the same 18 tubes; mode frequencies agree to 1-2 cents
    across sessions), recorded in three sessions with different microphones. VSCO 2 CE `Percussion/TB_hit_*`
    (CC0) is not used: C4, G4 and F5 are byte-identical to `Tubular Bells 2`, C5 a trimmed copy.
* **church_bell**: procedural, our own code (`tower_bells_church.py`, `tower_bells_common.py`). No samples. The
  partial ratios follow published bell acoustics (true-harmonic tuning; minor-third bells); levels, decays and the
  strike model are our own choices, measured against the VCSL struck-metal recordings below (used for
  measurement only, nothing of them is in the sound).
* Audition only: the church bell's bed chord is `core.registry.create("cellos")` (the cellos folder).

Libraries are resolved with `core.paths.library()`; no other material is used.

## How the instruments work (short)

**tubular_bells** (`tower_bells_chimes.py`): every take is high-passed at 0.5 x its strike note (zero-phase),
TB3 takes get the session EQ (below), the onset is trimmed to 1.5 ms before the strike, and the tail is faded
where the tone meets the recording's noise floor (+12 dB) or the file ends (usable 3.8-43.8 s). The pool for a
pitch is its own takes (1-5) plus the neighbouring tubes' takes shifted by a semitone (priority 0.45); C#5 uses
only C5/D5 takes. The choice scores takes by dynamic layer (soft 0.35 / medium 0.6 / loud 0.88) against
d = v/127, by priority, by whether the take is long enough for the requested ring, and by whether its brightness
can reach the target; candidates within half of the best score rotate (least recently used per pitch). A high
shelf at 3 x the strike note steers each take to one brightness target per pitch and velocity; the loudness is
normalised at exactly that shelf gain (both curves measured per take in `calibration.json`). Velocity law:
26 dB per unit d below velocity 96, 12 dB above. Damper or let-ring fit; chord spread; safety limiter.

**church_bell** (`tower_bells_church.py`): 25 partials (hum .. 16.1 x), each a split doublet (0.12-2.6 Hz at
D3, scaled by sqrt(f)), amplitude ratio cos / sin(m x strike azimuth) (m = the partial's circumferential order;
the lowest three capped at 0.22 so their slow warble stays within +-1.9 dB), relative phase and partial sign fixed
per bell (geometry), plus 160 short inharmonic "clang" modes (4.5-90 x, -40..-28 dB, T60 25-500 ms), all in a
numba modal bank, plus a decaying contact "rattle" (band-passed noise above 3 x the strike note, tau 7 ms x
size^0.3). Strike filter W(f) = 1/sqrt(1 + (f/fc)^4), fc = 1.2 kHz x 2^(2.2 (d - 96/127)) x (f/D3)^0.35 (a soft
toll is dark, a hard one clangorous). T60 at D3: hum 24, prime 17, tierce 14, nominal 10, superquint 4 s, the
top partials 0.36 s; x (D3/f)^0.55 for other sizes (at most 30 s), then fitted into duration + 15 s. Every bell
(strike note) has a fixed character from a crc32-seeded generator (upper-partial levels +-1 dB, ratios +-0.4 %,
splits +-30 %, stereo); every stroke varies azimuth (+-0.03 rad), contact time (+-6 %), level (+-0.4 dB) and the
rattle. Stereo: per-partial level (+-0.25, clipped 0.4) and phase (+-0.6 rad, clipped 0.8) differences between
the two channels above the tierce; hum, prime and tierce coherent. Per-pitch gain from `calibration.json`.

## Iterations (before -> after, measured)

Auditions: tubular_bells v1 (after iteration 1), v2 (after 2 and 3); church_bell v1 (after 1 and 2), v2 (after 3
and 4), v3 (after 5). The JSON of every version is kept in `audition/` (the PNGs are git-ignored).

### tubular_bells
1. **Loudness and headroom** (first full test run). The brightness shelf changed loudness, so takes played at
   the same velocity differed: spread over the 48 takes at velocity 96 **6.53 dB**, battery spread (every 3
   semitones) **4.14 dB**; five notes (C#4 D4 A#4 B4 E5) peaked above -3 dBFS at velocity 127 (worst **-1.50 dBFS**,
   limiter acting); limiter on the battery's 4-note fff chord **2.50 dB**. Fix: every take's loudness measured at
   every shelf gain and normalised at the gain it is played with; top of the velocity law 16 -> 12 dB per unit.
   After: take spread **0.03 dB**, battery spread **0.51 dB**, every note <= -3 dBFS at velocity 127 (mid note
   -7.4), limiter on the fff chord **0.00 dB**; dynamic range 18.2 -> 15.95 dB.
2. **Session colouration** (weakest point in the v1 spectrogram: the three sessions sound like three microphones;
   mode 2 alone sits at -22..-29 dB re max in TB3, -31..-62 dB in TB2). A zero-phase EQ from the 1/3-octave
   spectral envelopes of the 11 tubes both sessions recorded (TB2 minus TB3, smoothed, +-12 dB). TB3 vs TB2 band
   distance **9.41 -> 5.88 dB RMS** (leave-one-out, i.e. honest prediction: 6.72 dB; strength/clip variants
   0.5-1.0 x and +-6/9/12 dB tested, full strength +-12 best). The same treatment for TB1 made it worse
   (leave-one-out **6.70 -> 7.04 dB**: its differences are tube-specific), so TB1 is left as recorded. Cost: TB3's
   high-frequency residue late in the tail rises 12 dB (to -58..-69 dB re the strike, about -80 dBFS at vel 96).
3. **Brightness continuity** (after 2, a fine velocity sweep showed brightness jumping when the choice moved to
   another layer or session, e.g. E5 +29 % then -22 % centroid). Each take's centroid measured at 9 shelf gains;
   the shelf steers every take to one target per pitch (2^(0.45 (d - 0.88)) x the loud takes' brightness). Worst
   downward step of the centroid over velocity 10..124 (6 pitches) **0.778 -> 0.884** (register-trend target)
   **-> 0.916** (half-way to each tube's own brightness + avoiding takes that cannot reach the target)
   **-> 0.993** (neighbour tubes' centroid scaled by the pitch shift); largest upward step **1.38 -> 1.09**.
   Cost: the shelf range grew to +6 dB, the 4-note fff chord now meets the limiter by 0.36 dB.

### church_bell
1. **Stroke-to-stroke loudness** (first calibration): each doublet's two components got random 0/pi signs per
   stroke, so a partial's initial amplitude swung between |c - s| and |c + s|: loudness spread over 3 seeds
   **1.3-3.9 dB** per bell. Physically the pair's relative phase is fixed by the strike and listening geometry:
   now fixed per bell (sign flips only for odd-order partials at backstroke). Spread **0.1-0.6 dB**.
2. **Velocity -> brightness**: the contact low-pass sat above most partials (fc 2.6 kHz at D3): centroid at D3
   vel 40 -> 127 only **255 -> 263 Hz (x1.03)**. fc 1.2 kHz, 2.2 octaves per unit d: vel 30 -> 120 **x1.18 (D2),
   x1.21 (D3), x1.24 (D4)** (final model: x1.10 / 1.23 / 1.45).
3. **Stereo image** (v1): left/right doublet phases drawn independently, so a partial could beat in opposite
   phase in the two channels: L/R correlation (200 Hz-16 kHz, all 25 bells) **mean 0.79, range 0.42-0.98**, worst
   mono-sum loss **0.90 dB**. Shared phase, per-partial level/phase differences (clipped): **mean 0.92, range
   0.66-0.99**, worst mono loss **0.35 dB** (reference: the VCSL gong, recorded in stereo, 0.84-0.89).
4. **The strike** (v1 weakest point, measured against real struck metal in VCSL: Nepalese hand bells, hand chimes,
   tubular bells, gong, anvil). Attack spectral flatness (first 25 ms, 4-60 x the main partial): real recordings
   **-4..-35 dB** (hand bells -11..-27, hand chimes -11..-15, tubular bells -6, gong -25..-35, anvil -4); the model
   with 40 clang modes and a 1.5 ms click: **D2 -55..-57, D3 -62..-67, D4 -35 dB** (far too clean). 160 clang
   modes + a 7-ms decaying contact rattle shaped by the strike filter: **D2 -15..-25, D3 -21..-28, D4 -16..-19 dB**,
   noisier with harder strikes, inside the real range. Side effect fixed in the same step: D4 at velocity 127
   peaked at -2.87 dBFS -> -3.36 dBFS (top of the velocity law 14 -> 12 dB per unit, 0.6 ms rattle rise; -4.3 dBFS
   in the final model).
   *Sample layering was considered and not used*: the candidates measure as the wrong contact for an iron clapper
   (Gong 1: soft-beater bloom, 42-53 ms to peak, flatness -25..-35 dB; tubular bells: rawhide on brass, -6 dB) and
   would bring their own non-D-minor partials; the procedural strike already sits inside the real range.
5. **Sustain between tolls** (v2 spectrogram: the bell fell ~17 dB within one bar - a small bell's behaviour).
   Low-partial decays lengthened towards published large-bell values (hum 16 -> 24 s, prime 11 -> 17, tierce 9 -> 14,
   nominal 6.5 -> 10 s at D3; the 15 s tail is kept by a 4 s end fit). Loudness 2.5 s after the strike re its max:
   **D2 -13.8 -> -10.3, D3 -17.2 -> -11.6, D4 -22.0 -> -15.2 dB**; at 10 s **-43/-48/-62 -> -33/-35/-45 dB**. The
   longer ring exposed the low partials' warble: worst envelope rise in the free ring over all bells 3.82 dB
   (limit 4) -> **3.2 dB** after capping the hum/prime/tierce beat depth (what remains is prime/tierce roughness
   at D2).

## Self-critique (I cannot listen; this is reasoned from measurements, spectrograms and acoustics)

**church_bell** should read as a large, dark, slightly rough bronze bell: in tune to about 1.5 cents (prime,
nominal, hum, tierce), a hard metallic clang that softens with velocity, a long minor-third ring (5-6 s after the
strike the tierce is 5-11 dB above the nominal: F over D), slow gentle warble, and an even stereo image. Under the
hall reverb, far back, tolling every bar, it should be convincing. Flaws: (1) it is a model of a bell, not fitted
to any real bell recording (none exists in the libraries): partial levels, decays and the clang/rattle balance are
reasoned and measured against other struck metal, not against a church bell; a real bell's partial levels
differ from bell to bell by 5-10 dB and its upper partials are less regular. (2) Real big bells ring 30-60 s; here
the hum is cut by a 4 s fade at 11-15 s after the stroke (about -35 dB re the strike at D2, less higher up) - in a
dry, silent context the end of a D2 toll may sound slightly short. (3) No clapper bounce, no swing Doppler, no
tower/frame noise, no sympathetic ringing of other bells. (4) D2 is very low and rough (prime and tierce 14 Hz
apart); its brightness change with velocity is the smallest (x1.10). (5) The strike rattle is filtered noise;
it measures like real struck metal but its micro-structure is generic.

**tubular_bells** are real recordings of one 18-tube instrument, so the timbre is right; 48 usable takes,
2-5 per tube, real round robins. Flaws: (1) the three sessions were recorded with different microphones; after
the TB3 EQ and the brightness steering, alternating takes still differ (TB3 is 5.9 dB RMS from TB2 over
1/3-octave bands, TB1 is uncorrected); repeated notes alternate sessions by design, which a sharp ear may hear as
a change of microphone rather than of stroke. (2) TB3 is a lossy (ogg) legacy session with short tails (3.8-9 s
usable) and C#4 / D#4 / D#5 have only that one take of their own (the rest of their pool is neighbour tubes a
semitone away); C#5 has none. (3) Pitch is defined by mode 4; if a listener hears the virtual pitch of modes 4-6,
high tubes (F5) could sound up to ~37 cents flat - this is a property of real chimes, not corrected. (4) Let-ring
notes are fitted into duration + 10 s (the recordings ring 8-40 s); the damper is one broadband decay (a real
felt damper may stop upper modes faster); the mallet's low thump stays at about -35 dB re the tone after the
high-pass. (5) The F5 loud take beats strongly (a split mode pair: 12.7 dB envelope swings in 50 ms windows when
let ring) - natural, kept, reported.

## Files

| file | content |
| --- | --- |
| `instrument.py` | `INSTRUMENTS = {"tubular_bells", "church_bell"}` |
| `tower_bells_chimes.py` | tubular bells: inventory, preprocessing, session EQ, take choice, brightness, damper |
| `tower_bells_church.py` | church bell: partial table, doublets, clang, rattle, strokes |
| `tower_bells_common.py` | modal bank (numba), stable rng, damper and end-fit curves, safety limiter, calibration I/O |
| `tower_bells_calibrate.py`, `calibration.json` | measurement and the measured data (per take: root, loudness and centroid vs shelf gain; TB3 EQ; brightness targets; church bell gain per strike note) |
| `tower_bells_audition.py`, `make_audition.py` | audition programmes; `render_with_bed` = `core.audition.render_audition` copied, with a dry bed (the cello chord) mixed under the instrument; hall at -6 dB |
| `test_tower_bells.py`, `test_results.json` | standard battery (tubular: pitch section skipped, own mode-4 pitch test instead) + instrument checks |
| `audition/` | tubular_bells v1-v2, church_bell v1-v3: JSON committed, WAVs and PNGs regenerable |

Deviations from core (none edited): `render_with_bed` is a copy of `core.audition.render_audition` with a bed
signal; `safety_limiter` adapted from the bells folder (copied); the battery's pitch section is skipped for
`tubular_bells` for the reason in "Pitch" and replaced by an explicit mode-4 test of every semitone and every take.
