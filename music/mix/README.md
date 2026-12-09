# Mix, master and export (music/mix, music/export)

Two mixers. The **loop mixer** (`mix.py`, `mix_dsp.py`) mixes a piece that loops (`loop = true`, `mixer = "loop"`);
it is frozen. The **streaming mixer** (`stream_mix.py`) mixes every piece that does not loop, of any length: see
[The streaming mixer](#the-streaming-mixer-pieces-that-do-not-loop) below.

## The loop mixer

The loop mixer was built for the first piece, a game loop (a loopable master, stems for adaptive layering and short
stingers), and tuned on it in measured iterations; `loop_config.json` holds the settings it was tuned with. It is
kept frozen because the streaming mixer imports its config helpers and its DSP (`mix_dsp.py`) and reproduces its
chain. A looping piece names its own config in piece.toml (`steps.mix_config`: paths, sections, stingers and every
setting as data); `python music/vo.py mix <piece>` runs `python music/mix/mix.py --config <that file>`. The piece's
game files, if it has any, are written by its own export step (`steps.game_export`). `mix.py` exits 1 when a target
is missed and prints what failed.

| File | What |
| --- | --- |
| `mix.py` | the loop mixer: fold, seat, EQ, hall, stems, master dynamics, verification; the stingers |
| `mix_dsp.py` | loop-aware DSP: periodic IIR filtering, circular convolution, stage ER, compressor, true-peak limiter, zero-phase mono-lows |
| `loop_config.json` | the loop mixer's default settings (seats, EQ, hall, stem buses, mastering, checks); its paths point into `_work/loop/` (git-ignored), for test material |
| `test_material.py` | renders a 16-bar sketch that uses all 29 instrument ids + 4 stinger sketches into `_work/` (test material, not a piece) |
| `stream_mix.py`, `stream_dsp.py`, `stream_verify.py`, `stream_config.json` | the streaming mixer, its state-carrying DSP, its measurements, its default settings |
| `test_stream_mix.py`, `stream_test_results.json`, `stream_bench.json` | its tests and benchmark, and their numbers |

### Inputs (what the loop mixer reads from the score)

The config's `paths.tracks` (`tracks.json` from `render.py`: one dry WAV per track, loop + tail) and its `meta`
(copied from the piece's `events.json`). From `meta` the mixer uses:

* `loop_end_seconds`, `loop_end` or `loop.end_s`, else `length_seconds`: the loop length N (everything after it is
  folded; `loop.start_s` must be 0).
* `sections`: a list of `{"name", "start_s", "end_s"}` or `{"name", "start_bar", "end_bar"}` (1-based, end
  inclusive) or `{"start", "end"}` / `{"start_beat", "end_beat"}`, or a dict `name -> [start_s, end_s]`. The role
  for the arc check is the section's `role` field (intro / build / climax / resolution), else guessed from its name.
* `stems` (optional): `track -> stem` or `stem -> [tracks]`; otherwise the stem comes from the instrument id
  (`stem_of` in the config: synth = synth_*, celesta, glockenspiel, music_box, coins; keys = piano_*, harp;
  choir; high = violins, violas, flute, oboe, clarinet, bassoon; low = cellos, basses, horns, trumpets, trombones,
  tuba; perc = timpani, taiko, bass_drum, snare, cymbals, fx).
* The events themselves (onset times) to tell genuine note attacks from clicks.

### Signal chain

1. **Fold.** Each dry track (loop + tail) is folded: everything past N is added back onto the start, so the
   material is exactly N-periodic. A render whose last 50 ms are above -70 dBFS (tail cut by `--tail`) is faded
   over its last 0.25 s first and flagged in the report.
2. **Per track** (all linear filters run on [last 3 s of the loop, loop], i.e. in their steady state):
   Butterworth high-pass + RBJ EQ bands -> gain -> `core.dsp.pan_stereo(pan, width)` (seating of CONTRACT section 6)
   -> dry to its stem bus, `send` dB to the stem's hall bus, `stage` dB to the stem's early-reflection bus.
   Violins I/II are told apart by track name (`track_rules`, regex).
   **Rides** (`rides`, fader automation in dB on the dry render, raised-cosine between points) are applied before
   the fold, so a ride at the loop end also scales the release tails that fold onto bar 1: no step anywhere.
   **Section strips** (`section_strips`): in the sections a strip names (by role or name) the track's channel
   strip is crossfaded into an alternative one (other gain / high-pass / EQ / sends); the 0..1 weight is periodic
   with 1 s raised-cosine crossfades centred on the section boundaries. Both strips are linear in the track, so the
   stems still sum exactly. Used for low-end ownership per section and for quiet-section faders.
3. **Rooms.** One shared hall, `core.reverb.hall_ir()` (true stereo; `loop_config.json` holds a cathedral: RT60
   3.2 s, brightness 0.8, pre-delay 35 ms), applied per stem by **circular convolution** (FFT of exactly N
   samples), so the hall tail of the last bars sounds under bar 1. Return EQ: high-pass 200 Hz, -2 dB at 380 Hz,
   -1 dB high shelf at 7 kHz (stone, not mud). A short procedural stage
   (14 sparse taps per channel pair, 4-60 ms, 7 kHz low-pass, our own code) adds depth: back rows (brass,
   percussion, choir) get more of it than the front strings.
4. **Stem bus:** dry + hall return + stage -> bus EQ (empty for now) -> slow, low-ratio compressor on the
   K-weighted level (threshold = the stem's integrated loudness + 3..6 dB, ratio 1.4-1.6, attack 10-50 ms,
   release 0.25-0.5 s; state machine run over [loop, loop, loop], middle copy kept) -> **mono lows**: the side
   signal below 120 Hz is removed with a zero-phase circular filter (L+R bit-identical) -> master EQ (empty).
   All of this except the compressor is linear, and it happens per stem, so the stems still add up.
5. **Master gain curve**, computed on the sum and applied **identically to every stem** and the master:
   glue compressor (ratio 1.3, threshold integrated + 3 dB, 60 ms / 0.8 s) x normalisation to the config's target
   (`master.target_lufs`; -14 LUFS integrated in `loop_config.json`) x **true-peak limiter** (4x oversampled
   detection, 4 ms look-ahead, forward minimum + 120 ms exponential release in dB + Hann smoothing, ceiling
   -1.3 dBTP to leave room for a lossy encoder). The three are iterated until loudness is within 0.02 LU and the
   true peak is under the ceiling. Dynamics run on [loop, loop, loop] and keep the middle copy, so their state is
   settled at the seam.
6. **Write** master and stems, 48 kHz 24-bit, exactly N samples. Verification runs on the files as written.

Stingers use steps 2-5 with zero history instead of the loop (linear convolution, natural tail), a gain that
matches a configured momentary-max loudness (`stingers.targets_mmax_lufs`; stereo, BS.1770 400 ms; also measured on
the file each replaces when the config names one) and a -3.3 dBTP limiter. They end where the 50 ms level is 50 dB
under its loudest 50 ms, but at most at 6.0 s (`stingers.max_seconds`); a capped ending (tam-tam / gong / hall
still ringing) gets a 2 s cos^2 fade that never starts before the last note has ended, a natural one 0.6 s; the
last 10 ms are digital silence.

### Verification (mix.py, in the config's `paths.report`)

Master: integrated loudness within 0.5 LU of the target; true peak <= -1.0 dBTP; no sample >= 0 dBFS (also every
stem and stinger). Band balance (`core.analysis.band_balance`) and the 200-500 Hz share, overall and per section, for
the final mix **and for a flat reference mix** (same gains, seating and sends, no high-pass/EQ anywhere, plain hall):
that is the before/after of the EQ. Low-mid crowding per section: the tracks whose 200-500 Hz energy is within
10 dB of the strongest, before and after EQ. Short-term loudness (3 s) curve and per-section loudness, median,
max and slope; arc check (climax loudest, intro >= 3 dB under it, build rising and louder than the intro,
resolution falling back; flat arc flagged if the sections span < 3 dB). Loop seam on master and stems:
`click_score` of [end + start] < 6 dB (waived only if a struck note starts within 10 ms of the seam), momentary
loudness of the last vs first 400 ms < 1.5 dB (master), largest sample jump at the seam <= 2 x the largest in
+-50 ms. Stems: residual of sum(stems) - master < -60 dB re master RMS (on the 24-bit files), length/alignment,
per-stem loudness, true peak, per-section loudness, level re master and activity. `find_clicks` on master and
stems over the wrapped loop: clicks within 15 ms of a note onset are listed as attacks, any other is a failure.
Also: **small speakers** (per section, the master's loudness through a 4th-order 150 Hz high-pass vs full range;
a section that loses more than 10 dB fails; the unweighted energy loss and a 300 Hz "phone" figure are reported
too), **darkness** (spectral centroid, energy above 2 and 4 kHz, overall and per section, compared with a baseline
file when the config names one, `paths.darkness_baseline`) and **low-end ownership** (per section, the tracks owning
30-60, 60-120 and 150-400 Hz, as shares of each band's energy after EQ).

### What cannot be judged without ears

* Balance between sections and how far forward the melody sits: gains start from orchestral practice on
  instruments that are all calibrated to the same reference loudness, then get corrected by numbers (stem loudness
  per section, low-mid crowding), not by listening.
* Whether the hall sends make the orchestra sound like one room or like a wash, and whether the stage ER reads as
  depth; the sends follow CONTRACT section 6.
* Whether the limiter's gain reduction is audible as a dulled hit, and whether the glue/bus compression pumps
  (measured gain reduction is reported, its audibility is not).
* Whether the section-strip crossfades are heard as a change of weight.
* Phasiness of wide sources in mono, and how the mono-lows crossover at 120 Hz sounds on headphones.

## The streaming mixer: pieces that do not loop

It mixes a piece of any length chunk by chunk in memory that does not grow with the length, and the master is by
definition the sum of the track shares.

```
python music/vo.py mix <piece>                # a piece with mixer = "stream" (= stream_mix.py --piece <piece>)
python music/mix/stream_mix.py --tracks DIR [DIR ...] --out DIR [--config FILE] [--profile game|classical]
python music/mix/test_stream_mix.py           # tests (also in `python music/vo.py test engine`)
python music/mix/test_stream_mix.py bench --profile game --minutes 32      # memory and speed
```

Exit status 1 when a check fails. `mix.py` and `mix_dsp.py` are not changed: the streaming mixer imports their
config helpers and filter design, and copies the two numba state machines so they can carry state.

| File | What |
| --- | --- |
| `stream_mix.py` | sources, units, channel strip and bus chain, the passes of both profiles, FLAC outputs, reports, the piece wiring |
| `stream_dsp.py` | every processor as a block that takes chunks and carries its state: IIR, loudness meter, true peak, compressor, limiter, overlap-add convolution, mono lows, section weights, fader rides |
| `stream_verify.py` | the measurements as accumulators: loudness curves, clicks, Welch spectrum, spectrogram, the limiter's worst places |
| `stream_config.json` | default settings: the seating of CONTRACT section 6, every gain 0 dB, no EQ. A piece's config is merged over it |
| `test_stream_mix.py` | tests and benchmark; numbers in `stream_test_results.json`, `stream_bench.json` |

### A piece's settings

```toml
mixer = "stream"                    # piece.toml
[steps]
mix_config = "mix_config.json"      # optional; merged over music/mix/stream_config.json (dicts key by key)
[[steps.render]]                    # one render step = one unit, "main"
events = "events.json"
out = "tracks"
```

Several units: one render step each, `out = "i/tracks"` makes unit `i` (or explicit `[[units]]` tables with `id`,
`title`, `tracks`, `events`). The mix config has the loop mixer's keys (`instruments`, `track_rules`,
`section_strips`, `rides`, `hall`, `stage`, `stem_bus`, `master`, `stems`, `stem_of`, `input`, `checks`) plus
`profile` (`classical` by default), `classical` (`ceiling_dbtp`, `target_lufs`), `chunk` and `flac_compression`.
Sections must be given in seconds (`start_s` / `end_s`, as the composition kit writes them).

### Chain

The loop mixer's chain as its stingers use it (`periodic=False`): dry render x fader ride -> channel strip (high-pass,
EQ, gain, seat), crossfaded into its section strips -> dry, hall send, stage send -> hall and stage by overlap-add
convolution -> hall return EQ -> bus EQ -> **[game]** stem compressor -> bus gain -> **[game]** mono lows -> master EQ
-> **[game]** glue x normalisation x true-peak limiter, or **[classical]** one gain. The result is the track's
**share**. A stem is the sum of its shares (tracks by name), the master the sum of the stems (config order).

Every stage is linear in the track except the two gain curves. The stem compressor's gain is computed once per stem,
on the sum of the stem's tracks, and multiplies every track of the stem; the master gain curve multiplies every
track. So the shares sum to the master in float64 exactly, not approximately.

What a piece that does not loop needed defined (the loop mixer never had to):
* **No fold.** Every render is extended with silence to the unit's length: longest render + hall impulse response
  + 0.5 s. Filters and the hall ring out into the silence.
* **Section strips do not wrap.** The first and the last section continue beyond the unit; the last one lasts to
  the end of the output. (The loop mixer crossfades the end into the start.)
* **Mono lows look ahead.** The zero-phase side filter is a two-sided FIR of +-2422 samples, so the chain after
  the stem compressor runs 50 ms behind and is flushed at the end.

### Units and the whole work

A work is one or more units (movements; movements played attacca are one unit). Each unit is mixed on its own.
Every whole-piece measurement that sets a threshold or a gain is taken over all units together: the BS.1770 gate
runs over every unit's 400 ms blocks at once, and from it come the stem compressors' thresholds, the glue's
threshold, the normalisation and the classical gain. The compressor's and limiter's state machines start afresh in
each unit. One unit alone gives exactly the loop mixer's numbers.

### Profiles and passes

| profile | pass | works on | does |
| --- | --- | --- | --- |
| game | P1 | stem buses (tracks summed before the rooms) | every stem before its compressor -> scratch; its loudness -> thresholds |
| | P2 | the stem files | compressors, bus gain, mono lows, master EQ, sum -> the master before master dynamics -> scratch; its loudness |
| | P3 | the master, one number per frame | glue gain and true-peak envelope -> scratch; then per iteration the limiter (look-ahead across chunks), loudness and true peak: iterated exactly as `mix.master_gain_curve` |
| | P4 | every track | production |
| classical | P1 | stem buses | loudness and true peak of the master before the gain -> one gain (true peak of the loudest unit at -1 dBTP) |
| | P2 | every track | production |

The classical profile has no compressors, no glue, no limiter and no mono lows.

### Outputs (per unit, in `music/out/<piece>/mix/<unit>/`)

Written while the mix streams, never held whole in memory: `master.flac`, `stems/<stem>.flac`,
`shares/<track>.flac` (24-bit, 48 kHz; `.part` until the unit is complete). `shares/dump.json` is the loop mixer's
`--dump-tracks` report for the exporter: per track `file`, `stem`, `instrument`, `pan`, `width`, `send`, `stage`,
`lufs_integrated`, `peak_dbfs`; `frames`; the sum residuals (`sum_residual_db` for float64, where -400 means
exactly zero, and `written_sum_residual_db` for the 24-bit files). `report.json` holds the measurements and checks.
For a piece the work's report goes to `music/pieces/<id>/mix_report.json`, the pictures to `mix_spectrogram*.png`
and `mix_loudness*.png` next to it (git-ignored). Shares can also be taken in float64 as they are produced
(`StreamMixer.run(tap=...)`): that is where an Opus encoder can be attached later.

### Verification

Everything is measured on the values as written (rounded to 24 bits), by accumulators that stream with the audio:
integrated loudness (pyloudnorm's value, bit for bit), true peak (4x, as `core.analysis.true_peak_db`), sample peak,
short-term (3 s) and momentary curves, loudness per section, clicks (`find_clicks`, the same hits; a click within
15 ms of a note onset is an attack, any other fails), Welch spectrum (band balance, centroid, energy above 2 and
4 kHz), a spectrogram of at most 3000 columns whatever the length, the level the unit ends at, clipped samples per
file, and the sums: shares against stems against master, in float64 and as written. Stems get loudness, sample
peak, curve and clicks; shares get loudness and peak. Checks: true peak, no sample at 0 dBFS, no clipped file,
every frame produced, the sums, the end in silence, no isolated click, and for the work the loudness target (game)
or the ceiling (classical).

### Measured

Tests (`test_stream_mix.py`, 56 checks on synthetic tracks):

| | target | measured |
| --- | --- | --- |
| chunk 4113, 2^18 and whole buffer agree | < -140 dB | master -271.0 dB, worst share -274.9 dB (game); -269.7 / -273.8 dB (classical) |
| state-carrying kernels vs whole-buffer kernels | bit-identical | compressor and release kernels, the stem compressor, sosfilt, the loudness meter, true-peak envelope and peak, limiter look-ahead, section weights, fader rides: bit-identical. Limiter smoothing 6e-15 dB, hall convolution -303 dB, mono lows -256 dB |
| shares sum to stems and master | exactly | exactly 0 in float64; the 24-bit files -116 to -123 dB |
| synthetic unit vs whole-buffer reference | < -120 dB | master -252.0 dB (game), -269.9 dB (classical); thresholds, normalisation, iterations, limiter equal |
| run = run again; 1 thread = 16 threads | identical | float64 master and shares bit-identical; FLAC files byte-identical |
| accumulators vs whole-buffer measurements | | loudness and true peak bit-identical; curves 1e-12 dB; the same clicks; Welch 1e-9 relative |

Benchmark (`test_stream_mix.py bench`, numbers in `stream_bench.json`): one unit of 32 minutes and 30 tracks through
the real thing (FLAC files, measurements, reports, pictures), chunk 262144, 16 threads, 16 logical CPUs.

| | target | game | classical | game, the first piece's renders |
| --- | --- | --- | --- | --- |
| material |  | 30 synthetic tracks of 116 s, repeated every 110 s | the same | the first piece's 26 renders and 4 offset copies, repeated every 110 s; its own mix config |
| speed | >= 2x real time | **4.62x** | **5.84x** | **4.12x** |
| peak working set | <= 2 GB | **1306 MB** | **1216 MB** | **1378 MB** |
| CPU seconds per second of music |  | 1.32 | 1.13 | 1.47 |
| passes (wall) |  | P1 88 s, P2 17 s, P3 15 s, P4 291 s | P1 74 s, P2 250 s | P1 103 s, P2 12 s, P3 16 s, P4 330 s |
| machine busy / by other programs |  | 84 % / 46 % | 79 % / 38 % | 81 % / 43 % |
| written |  | 37 FLAC files, 5.90 GiB | 37 FLAC files, 5.68 GiB | 37 FLAC files, 6.43 GiB |
| master |  | -14.02 LUFS, -1.35 dBTP | -16.38 LUFS, -1.00 dBTP | -14.01 LUFS, -1.35 dBTP |
| shares - master, float64 / 24-bit files | exactly 0 | 0 / -118.6 dB | 0 / -116.3 dB | 0 / -118.7 dB |
| production master vs the P2 master x gain curve |  | -275.6 dB |  | -276.2 dB |
| checks |  | all pass | all pass | all pass |

Memory does not grow with the length: the same game mix cut at 2 minutes peaks at 1261 MB, at 32 minutes at 1306 MB.

The first runs of the same benchmark, while other programs held more of the CPU (76 %, 65 % and 65 %), gave 3.08x
(game), 4.97x (classical) and 3.80x (the first piece's renders).

### Limits and costs

* **Speed depends on what else the machine does.** Every benchmark above ran while other programs held 38 to 76 %
  of the CPU. CPU seconds per second of music is the steadier figure (1.1 to 1.5). About a third of that is the
  kernel zeroing fresh pages for numpy's temporary arrays (Windows); reusing buffers in the channel strip and the
  convolutions is the next speed-up. Every heavy step runs on the thread pool: a single-threaded pass starves on a
  busy machine (the first version's master-dynamics pass took 21 to 32 % of the wall time for 5 % of the CPU).
* **Scratch disk** (game profile only): float64 files next to the outputs, deleted at the end: 96 bytes per frame
  for every unit of the work during P1, 112 during P2, 40 from P3 on. A 32-minute work needs about 10 GB.
* **The chunk size is pinned** (262144). Another size changes the output by FFT rounding (-270 dB), which changes
  hashes. Memory grows with the chunk size and the thread count, not with the length.
* **Not done:** the loop mixer's flat reference mix (the before/after of the EQ), low-end ownership and low-mid
  crowding per section, the arc check (a game-loop idea) and per-stem true peak (dropped for speed; the stems'
  sample peaks are checked). The exporter does not read these outputs yet.
* **A unit cannot loop.** `loop = true` pieces stay with the loop mixer.

### What cannot be judged without ears

Nobody listened to any output of this mixer. It reproduces the loop mixer's chain to -252 dB or better, so it adds
nothing audible of its own; what is new is unheard:
* how a section strip that is fully on at the first sample sounds at the start of a piece, and how the hall tail
  and the last section's strip sound in the seconds added after the last render;
* whether one gain for a whole symphony leaves the quiet movements at a level a listener accepts;
* whether compressor thresholds taken over the whole work (not per movement) suit a quiet movement in the game
  profile;
* the default settings: every gain is 0 dB, so the balance of a new piece is whatever the instruments' calibrated
  levels give until its own config sets it. The mallets' seats are not in CONTRACT section 6 and are a guess;
* the test and benchmark material is synthetic tones and noise, or the first piece's renders tiled: load tests, not
  music.
