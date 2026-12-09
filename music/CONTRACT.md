# The virtual orchestra: the shared contract

Every instrument, the score, the mixer and the export obey this file. If something here is wrong, it is
changed here first (by the lead), never silently in one folder.

## 1. Ownership

| Path | Owner | Others may |
| --- | --- | --- |
| `music/core/` | lead | import, read. Never edit. Need a change? Subclass or copy the function into your folder and say so in your README. |
| `music/instruments/<folder>/` | exactly one instrument agent | import nothing from another instrument folder |
| `music/pieces/<id>/` | that piece's composer (or importer) | read |
| `music/mix/`, `music/export/` | mixer | read |
| `music/CONTRACT.md`, `music/vo.py`, `music/libraries*.json` | lead | read |

Helper modules inside an instrument folder carry the folder name as a prefix (`choir_voice.py`), because
every folder is put on `sys.path` (see `core/registry.py`). Scratch files go in `<folder>/_work/` (git-ignored).
No network access, no package installs, no git commits: the lead commits.

## 2. Musical constants

| | |
| --- | --- |
| Tuning | A4 = 440 Hz, equal temperament. MIDI 69 = A4, 60 = C4 |
| Key, tempo, metre | each piece's own: its score (tempo and metre maps, section 11) and its `piece.toml` (`key`) |

The constants in `core/__init__.py` (BPM 96, 4/4, D minor) and the leitmotif in `core/theory.py: LEITMOTIF` (three
bars in D minor) were the first piece's. They stay in the code, and every instrument's standard audition still plays
the leitmotif as its legato phrase (section 7); new pieces do not use them.

## 3. Audio format

* 48 000 Hz, stereo, float64/float32 internally (better than the 24-bit floor asked for), files written as
  **WAV PCM 24-bit 48 kHz**; a piece's game files are written by its own game export (see section 9).
* Library samples are 44.1 kHz: `core.samples.load_sample()` converts them to 48 kHz once and caches them
  (`music/.cache/`, git-ignored). Pitch shifting uses `core.resample.resample()` (windowed sinc, no aliasing).
* Arrays are `(n, 2)`; time 0 of a render is 0 s of the piece.

## 4. Note events and the instrument interface

**Event** (`core/events.py: NoteEvent`): `pitch` (MIDI, float allowed), `start` and `duration` in **seconds**
at the instrument interface (the score is written in beats and converted), `velocity` 1..127,
`articulation`, optional `expr` (expression curve `[[t_rel_seconds, level 0..1], ...]`, multiplied onto the
velocity-derived dynamic: this is how swells and crescendos on held notes are written), optional `params`
dict (instrument-specific, documented in that instrument's README), `track`, `instrument`.

**Instrument** (`core/instrument.py`): a subclass of `Instrument` exported from
`music/instruments/<folder>/instrument.py` as `INSTRUMENTS = {"<id>": factory, ...}` with

```python
id, name, family
ranges: dict[articulation, (low, high)]   # playable sounding MIDI range per articulation, inclusive
max_polyphony: int                         # what the real player/section can sound at once
tail: float                                # seconds of release/resonance after the last note-off
unpitched: bool                            # True for key-mapped percussion; then document KEYMAP
render(notes, seed=0) -> np.ndarray        # (n, 2) float32, dry, length = last note end + tail
```

`render` (provided by the base class) rejects impossible notes with `PlayabilityError` (range, articulation,
polyphony, velocity) and guarantees float32 stereo, finite output. You implement `render_notes`. Rendering
is **deterministic** for a given `(notes, seed)`. `core/sampler.py: Sampler` is a ready multi-sample player
(velocity-layer crossfades, expression, legato transitions, release curves, sustain extension, round robin)
that sample-based instruments should build on.

**Legato**: articulation `"legato"` (or `params["legato"] = True`) on a note whose start is within 40 ms of
the previous note's end in the same part means "slurred, no re-articulation".

**Articulation names** (use these where they apply; anything else must be documented by the instrument):
`sustain, legato, marcato, staccato, pizzicato, tremolo` (strings/brass/winds), `hit, roll, swell, choke`
(percussion: `swell` = crescendo that peaks at the event END; `roll` lasts the event's duration),
`aah, ooh, mmm` (choir), `pad, arp, sub` (synth).

### Instrument ids (what the score may use)

The complete, current list (every id with its family, ranges per articulation, polyphony and key map) is
`python music/vo.py instruments`: the orchestra has grown well past this table, which names the instruments the
first piece was written for. Each folder's README is the authority for its own ids.

| Folder | Ids | Notes |
| --- | --- | --- |
| `piano` | `piano_concert`, `piano_felt` | felt = soft, intimate, dark; concert = full grand |
| `harp` | `harp` | duration = until damped; fast runs for glissandi |
| `bells` | `celesta`, `glockenspiel`, `music_box`, `coins` | `coins` is key-mapped shimmer (mark tree, bell tree, coin clinks): the slot-machine hint, musical not cartoonish |
| `violins` `violas` `cellos` `basses` | same as folder | each: sustain, legato, staccato, pizzicato, tremolo (+ marcato if convincing) |
| `horns` `trumpets` `trombones` `tuba` | same as folder | soft and heroic dynamics: velocity changes timbre, not just level |
| `woodwinds` | `flute`, `oboe`, `clarinet`, `bassoon` | |
| `choir` | `choir` | aah, ooh, mmm; `params.part` S/A/T/B optional (else chosen by pitch); `params.vowel` optional |
| `timpani` | `timpani` | pitched; hit, roll (expr for crescendo rolls) |
| `drums` | `taiko`, `bass_drum`, `snare` | key maps below |
| `cymbals_fx` | `cymbals`, `fx` | key maps below |
| `synth` | `synth_sub`, `synth_arp`, `synth_pad` | the dark neon layer |
| `organ` | `organ`, `organ_pedal` | added in v2 (darker): the drowned cathedral's pipe organ. Manuals with `params.registration` ("soft" = quiet flues, dark; "full" = the loud open plenum); velocity/expr = swell box (level and brightness), not attack. Pedal: 16' (and a felt 32' below if convincing) |
| `tower_bells` | `tubular_bells`, `church_bell` | added in v2: tubular bells (orchestral chimes) and a large, low tolling church bell (strike note tuned; its minor-third hum is what makes a real bell sound mournful). The slot-machine bell, turned into a funeral toll |

### Percussion key maps (fixed, so the composer can write before the instruments exist)

| Id | Key | Sound | Articulations |
| --- | --- | --- | --- |
| `taiko` | 36 | o-daiko, big low drum, centre | hit, roll |
| | 38 | chu-daiko centre | hit, roll |
| | 39 | chu-daiko rim click (ka) | hit |
| | 41 | shime-daiko, small, high, tight | hit, roll |
| | 43 | ensemble hit (several drums at once) | hit |
| `bass_drum` | 35 | concert bass drum (gran cassa) | hit, roll, choke |
| `snare` | 38 | snare (snares on) | hit, roll |
| | 40 | rimshot | hit |
| | 37 | snares off (field-drum / tom-like) | hit, roll |
| `cymbals` | 49 | clash cymbals (a2 crash) | hit, choke |
| | 51 | suspended cymbal | hit, roll, swell (soft-mallet roll peaking at event end) |
| | 53 | suspended cymbal bell (ping) | hit |
| | 52 | tam-tam | hit, swell |
| | 54 | gong (pitched-ish, low) | hit |
| `fx` | 60 | riser (noise + tonal rise into the event end) | swell |
| | 61 | reverse swell (reversed cymbal/hall into the event end) | swell |
| | 36 | cinematic impact (sub boom + body + noise) | hit |
| | 38 | iron impact (anvil/chain clank with a D-tuned ring: the reliquary machine) | hit |
| | 40 | downlifter / whoosh down (duration = length) | hit |
| `coins` | 60 | mark tree sweep down (shimmer) | hit |
| | 61 | mark tree sweep up | hit |
| | 62 | a few coins clinking on stone, tuned bright | hit |
| | 63 | bell tree stroke | hit |

Velocity scales loudness and brightness on every percussion sound.

### Practical ranges (sounding pitch; guidance - the instrument decides, documents and enforces)

| Instrument | Range | Instrument | Range |
| --- | --- | --- | --- |
| violins | G3 (55) - E7 (100) | flute | C4 (60) - C7 (96) |
| violas | C3 (48) - E6 (88) | oboe | Bb3 (58) - F6 (89) |
| cellos | C2 (36) - A5 (81) | clarinet | D3 (50) - G6 (91) |
| basses | C1/E1 (24/28) - G3 (55) | bassoon | Bb1 (34) - E5 (76) |
| horns | F2 (41) - F5 (77) | piano | A0 (21) - C8 (108) |
| trumpets | F#3 (54) - D6 (86) | harp | C1 (24) - G7 (103) |
| trombones | E2 (40) - F5 (77) | celesta | C4 (60) - C8 (108) |
| tuba | D1 (26) - F4 (65) | glockenspiel | G5 (79) - C8 (108) |
| timpani | D2 (38) - A3 (57) | choir | B: E2-E4, T: C3-A4, A: F3-D5, S: C4-B5 (40..83) |
| organ | C2 (36) - C7 (96), as the samples allow | organ_pedal | C1 (24) - G3 (55) (16'); a 32' only if convincing |
| tubular_bells | C4 (60) - F5 (77), as the samples allow | church_bell | strike notes about D2 (38) - D4 (62) |

Polyphony: violins/violas/cellos 3 (divisi), basses 2, horns 4, trumpets 3, trombones 3, tuba 1,
each woodwind 2 (a2), piano 10, harp 8, celesta 8, glockenspiel 4, music box 6, choir 8, timpani 2, synth
pad 8, synth arp 4, synth sub 1, organ 10, organ pedal 2, tubular bells 4, church bell 3. Two parts of the same section (violins I and II) are two tracks, two instances.

## 5. Levels and headroom (per instrument, dry)

| Rule | Target |
| --- | --- |
| Reference level | one mid-range note, reference articulation (`sustain` or its equivalent), **velocity 96**, 2 s: momentary-max loudness **-20 LUFS +-2** |
| Consistency across the range | same note at every 3 semitones of the range, velocity 96: spread <= 6 dB (+-3 dB) unless the README argues an exception (a real instrument's weak register) |
| Dynamics | velocity 30 vs 120 on the reference articulation: >= 10 dB (strings/brass/choir should reach 15-25 dB and also change timbre) |
| Headroom | single note at velocity 127: sample peak <= -3 dBFS; loudest chord at max polyphony: peak < -1 dBFS, true peak < -0.5 dBTP |
| DC | < 1e-3 per channel |
| Clicks | click score (core.analysis.click_score) at every note-off and legato junction < 12 dB |
| Release | the tail fits in `tail`, decays without re-swelling (< 4 dB rise), the buffer ends below -70 dBFS |
| Pitch | pitched articulations within **+-5 cents** of equal temperament (measured, core.analysis.measure_f0) |

The mixer sets the balance; instruments only have to be calibrated and consistent.

## 6. Stereo placement and room (applied by the mixer, not by instruments)

Instruments output their natural (recorded or synthesised) stereo image, centred. The mixer places them on
this seating plan (`pan` -1 left .. +1 right, `width` 0 mono .. 1 as recorded, `send` = hall reverb level
relative to dry, dB). Front of the stage = more direct sound, back = more hall.

| Section | pan | width | send | | Section | pan | width | send |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| violins I | -0.55 | 0.6 | -13 | | horns | -0.40 | 0.5 | -9 |
| violins II | -0.25 | 0.6 | -13 | | trumpets | +0.20 | 0.4 | -10 |
| violas | +0.15 | 0.6 | -13 | | trombones | +0.45 | 0.5 | -10 |
| cellos | +0.40 | 0.6 | -13 | | tuba | +0.55 | 0.3 | -11 |
| basses | +0.60 | 0.5 | -14 | | timpani | -0.10 | 0.5 | -9 |
| flute | -0.15 | 0.3 | -11 | | taiko, bass drum | 0.00 | 0.8 | -8 |
| oboe | +0.10 | 0.3 | -11 | | snare | +0.20 | 0.4 | -10 |
| clarinet | -0.10 | 0.3 | -11 | | cymbals, gong, fx | 0.00 | 1.0 | -8 |
| bassoon | +0.15 | 0.3 | -11 | | choir | 0.00 | 1.0 | -6 (behind the orchestra) |
| harp | -0.65 | 0.5 | -11 | | piano | -0.30 | 0.7 | -12 |
| celesta, glock, music box, coins | -0.45 / wide | 0.8 | -8 | | synth arp/pad | 0.00 | 1.0 | -14; sub: mono, no reverb, below 120 Hz centred |
| organ (v2) | 0.00, from above/behind | 1.0 | -5 (it IS the room) | | tubular bells, church bell (v2) | +0.30 / far | 0.6 | -4 (a tower, distant) |

The hall is `core.reverb.hall_ir()` (procedural, RT60 ~2.4 s): one shared room for everything.

## 7. Tests, auditions and the self-critique (every instrument folder)

```
music/instruments/<folder>/
  instrument.py            INSTRUMENTS = {...}
  test_<folder>.py         core.testkit.standard_battery(...) + your own checks; exits 1 on failure
  test_results.json        written by the test
  audition/<id>_v1.wav ... <id>_vN.wav (+ _dry.wav)   git-ignored, regenerable
  audition/<id>_vN.png                               git-ignored, regenerable
  audition/<id>_vN.json                              committed
  make_audition.py         renders the current audition (tag = current version)
  README.md                ranges, articulations, params, key map, sources and licences, measurements,
                           and the self-critique with at least three iterations (before/after numbers)
  calibration.json         (if you measure samples) per-sample tuning and loudness, committed
```

Audition content (`core.audition.default_audition` builds it): a scale, a chord, a crescendo (held note
pp -> ff, or rising velocities for struck sounds) and a legato phrase (the leitmotif), saved as WAV with hall
reverb and dry, plus a spectrogram PNG. Percussion auditions show every key and articulation and a velocity ramp.

Run everything from the repository root, e.g. `python music/instruments/violins/test_violins.py`.
Keep a full test run under about 3 minutes and use at most 2 processes: 17 agents share 16 cores.

## 8. Pieces and the score

Every piece is a folder `music/pieces/<id>/` with a `piece.toml` (id, title, kind, loop, length, mixer, build
steps); `python music/vo.py build <id>` runs its steps and writes into `music/out/<id>/`. The piece folder in full,
time, units and the mixers are section 11.

An original's score is code (`score.py`, written with the composition kit `music/compose/`) that writes
`events.json` (the events in seconds and their `meta`, section 11) and `score.mid` (`core.midi.write_midi`, one
track per part); a classic's events come from its edition through the performance engine (`music/perform/`). Every
event must pass its instrument's `problems()` check (no impossible notes).

**A looping piece** (`loop = true`): its length is a whole number of bars; bar 1 starts at 0.0 s; the piece must
flow from its last bar into its first; nothing starts before 0 (pick-ups into bar 1 are written at the end of the
last bar); release tails and reverb past the end are folded back onto the start by the loop mixer (section 9).

## 9. Mix, stems and game files of a looping piece

A piece with `loop = true` and `mixer = "loop"` is mixed by the loop mixer (`music/mix/mix.py`, frozen code; every
setting is data in the piece's `steps.mix_config`; `music/mix/README.md`).

* Master: the config's integrated loudness (`master.target_lufs`; the loop mixer was tuned for -14 LUFS) and at most
  **-1 dBTP** true peak, measured on the loop (folded).
* Stems: same length as the loop, sample-aligned, summing to the master. A track's stem comes from the events'
  `meta.stems`, else from its instrument id (`stem_of` in the config).
* Game files: written from the master and the stems by the piece's own export step (`steps.game_export` in
  `piece.toml`), run only with `--game`.
* One command regenerates everything: `python music/vo.py build <id>` (`--game` adds the game files, `--app` the
  visualizer's data).

## 10. Sample libraries and licences

Only the sample libraries pinned in `music/libraries.json` may be used: 24 since 2026-12-08, each downloaded with
the owner's approval. `docs/LIBRARIES.md` lists what is in, what was held back and what could not be found;
`CREDITS.md` names every source per instrument. `python music/tools/fetch_libraries.py` gets and checks them (size
and sha256); a piece needs only the libraries of its instruments: `python music/vo.py libraries <piece> [--fetch]`
(`--for <instrument ids>` for some instruments).

A library may be added when its author offers it for free download and its licence allows use in music and in an
app that may be shared or sold: public domain or CC0, attribution licences (credited in `CREDITS.md`), "free for any
use" statements. Not: non-commercial or share-alike licences, samples locked in a player, copies not offered by the
author. The owner is asked before a new one is downloaded.

Anything procedural (choir, synth, celesta, risers) is our own code and therefore ours. No other sample
source, IR, preset or recording may enter the build.

## 11. Contract v2: pieces of any shape

Every piece follows this section and section 8: any length, tempo and metre, one or more units. A looping piece
also follows the loop rules of section 8 and the loop mixer's of section 9.

**Time.** A score is written in quarter notes (qn) from the start of its unit. `core.timemap` turns qn into
seconds and into bars and beats:
* `TempoMap`: tempo events (`tempo(qn, bpm, unit, ramp)`, e.g. half note = 108 is `unit=2`), linear ramps,
  stretches (`stretch(qn0, qn1, factor)`) and pauses (`pause(qn, seconds)`); `fermata(qn, length)` is a
  stretch over the held note plus a short pause. A pause delays notes that START at its qn, never notes that end
  there.
* `MetreMap`: time signatures from a bar on, an optional pickup (bar 0), the counted beat (x/4 in quarters, 3/8 in
  eighths, compound metres in dotted beats).
* Instruments still receive seconds (section 4): `events_to_seconds(events, tempo)` converts start, duration and
  expression-curve times, so a swell follows the tempo and every fermata.
* A score's events meta carries `tempo_map` (`TempoMap.to_dict()`), `metre` (`{"changes": [[bar, num, den], ...],
  "pickup_qn": q, "beat_qn": {...}}`) and `length_qn`. The constants in `core/__init__.py` (BPM 96, 4/4, D minor)
  were the first piece's and are not used by new pieces (section 2).

**Units.** A piece is one or more units (movements). Each unit is rendered and mixed on its own; movements played
attacca (Beethoven 5: III into IV) form ONE unit so tails and the hall cross the join. Units play one after another
in the app.

**Loops and endings.** `loop = true` (game music): the unit must flow from its last bar into its first, tails are
folded onto the start (section 8). `loop = false` (everything else): the unit ends after its last note plus its
tails and the hall, then digital silence; nothing is folded.

**Mixers** (`mixer` in piece.toml). `loop`: the frozen loop mixer of section 9 (a looping piece). `stream`: every
piece with `loop = false`, mixed by `music/mix/stream_mix.py` (`music/mix/README.md`), one unit at a time, chunk by
chunk, in memory that does not grow with the length (measured: under 1.5 GB for 32 minutes and 30 tracks).
* **Settings.** The piece's `steps.mix_config` (optional), merged over `music/mix/stream_config.json`: the seating of
  section 6, every gain 0 dB, no EQ. Same keys as the loop mixer's config, plus `profile` and `classical`.
* **Length.** A unit is as long as its longest dry render plus the hall's impulse response plus 0.5 s. Renders are
  extended with silence, never folded. Section strips do not wrap: the first and the last section continue beyond
  the unit, and the last section lasts to its end.
* **Sums.** A track's share is the track as it sounds in the master. A stem is the sum of its tracks' shares (tracks
  by name), the master the sum of the stems (the config's order): exact in float64, by construction. The 24-bit files
  agree with the 24-bit master to -116 dB or better (quantisation).
* **The whole work.** Every whole-piece measurement that sets a threshold or a gain is taken over all units together
  (the loudness gate, the compressors' thresholds, the normalisation, the classical gain), so the movements keep
  their relative loudness.
* **Outputs** per unit in `music/out/<id>/mix/<unit>/`: `master.flac`, `stems/<stem>.flac`, `shares/<track>.flac`
  (24-bit, 48 kHz), `shares/dump.json` (per track: file, stem, seat, integrated loudness, peak; the sum residuals:
  what the exporter reads) and `report.json` with the measurements and checks. The work's report and pictures go to
  the piece folder (`mix_report.json`, committed; `mix_spectrogram*.png`, `mix_loudness*.png`, git-ignored). A
  unit's id is `main` for a single render step, else the folder of each render step's `out` (`i/tracks` is unit
  `i`), or `[[units]]` tables.

**Mastering profiles** (`profile` in the piece's mix settings; `classical` when it is not given):
* `game`: a record's mastering, the loop mixer's (section 9): stem bus compressors, mono lows, glue compressor,
  normalisation to the target loudness (`master.target_lufs`, -14 LUFS integrated unless the piece sets another) and
  a true-peak limiter (ceiling -1.3 dBTP, so the encoded file stays under -1 dBTP). The loop mixer applies it to a
  looping piece; the streaming mixer applies the same chain to a piece that does not loop.
* `classical`: no compressors, no limiter, no mono lows; one scalar gain for the WHOLE work so the true peak of the
  loudest unit sits at -1 dBTP; movements keep their relative loudness and the dynamic range is the score's.
  (`classical.target_lufs`, optional, lowers that gain if the work would otherwise be louder than the target.)

**The piece folder** `music/pieces/<id>/`: `piece.toml` (id, title, subtitle, composer, kind = original | classic |
user, loop, length_seconds, key, mixer, scene, build steps, credits), the source (score code for originals, the
edition's encoding plus an interpretation file for classics, the user's import for user pieces), mix settings,
`visual.json` (families, display names, seat overrides, `visual` kind per track), and its reports. `python
music/vo.py build <id>` builds it; outputs go to `music/out/<id>/`.

**The app's format** is `docs/formats/piece-v2.schema.json` (written as `piece.v2.json` by `vo export <id> --app`:
`music/export/app_export.py` for a piece mixed by the loop mixer, `music/export/stream_export.py` for a piece mixed
by the streaming mixer, one unit per movement; the exporter validates it with `core.schema`): units with bar and beat
time tables in seconds, sections, keys, harmony, generic motifs, notes as columns with stable ids, per-track audio
and loudness envelopes (the audio as a stream for the app's WebCodecs decoder: raw 20 ms packets, a u16 size index,
the OpusHead, pre-skip, final granule and a silence bitmap, `music/export/opus_stream.py`; a piece mixed by the loop
mixer also keeps the whole Ogg Opus file beside it); tracks with a visual kind (section, kettles, drums, cymbals,
fx, organ, piano, harp, choir, tower-bell, chimes, sparkle, mallets, glow) and a scene for the stage (nave, hall,
studio). TypeScript types are generated from the schema (`pnpm --dir app schema`).

**Note ids and seeds.** Notes carry stable ids (their position in the deterministic note order of the source; the
performance engine will derive them from the notation). Incremental re-rendering of edited notes will need
per-note random seeds inside instruments; until then a track is re-rendered whole.

**Sources.** Classics come only from public-domain or CC0 encodings, or from our own transcriptions of
public-domain editions; every source is named in `piece.toml` (`credits`) and in `CREDITS.md`. The sample-library
rule of section 10 is unchanged.
