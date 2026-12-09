# Project notes for Claude

## What this is
A Python virtual orchestra (offline renderer) with a visualizer app, a desktop shell, a library of pieces, and a
skill that lets Claude compose for it, from one instrument to the full orchestra. It is a public repository (MIT).
Read `README.md`, then `music/CONTRACT.md` (binding rules) and `music/REPORT.md` (the orchestra: measurements, known
weaknesses) before changing audio code.

Layout: one folder per piece in `music/pieces/<id>/` (a `piece.toml` with title, kind, loop and build steps; the
score code or source; mix config; visual config), its renders and mixes in `music/out/<id>/` (git-ignored).
Beethoven's Symphony No. 5 is
`music/pieces/beethoven-5/`: a classic, played from engravings by the performance engine (`music/perform/`: I and II
from LilyPond, III and IV from MusicXML), three units (III and IV are one, attacca), 17 tracks, mixed by the
streaming mixer. An instrument that does not play in a unit is tacet there: the exporter gives it silence.
Lemon Street is `music/pieces/lemon-street/`: the first original composed with the kit (`music/compose/`), a bossa
for a small band, one unit of 3:30, seven tracks, the streaming mixer's game profile; its README's "For the lead"
lists what the kit, mixer and exporter made hard.
The Far Shore is `music/pieces/the-far-shore/`: the first original for the whole orchestra, a symphonic poem with a
solo violin, a solo cello and the chamber choir, one unit of 6:54, 23 tracks, the game profile. Its score writes
dynamics as marks (pp to fff) through the performance engine's loudness tables; `analysis.py` measures the mix by
passage; its README has its own "For the lead".
The skill for composing with all this is `.claude/skills/orchestra/SKILL.md` (loaded in this repository; the same
folder is a Claude Code plugin through `.claude-plugin/`). `vo new` (`music/compose/scaffold.py`) starts a piece
for an ensemble from one player to the orchestra and choir; its presets and the skill's example are tested in
`music/tests/test_compose.py`. Keep the skill's commands and example in step with the kit.

## Ground rules
- **Nobody can hear the audio.** Every audio change is verified by measurement (core/analysis.py: loudness, true peak,
  pitch, clicks, release tails, spectra) and by the instrument test suites. Report what could not be judged by ear.
- **Determinism.** Same notes and seed give identical samples. Keep it that way (seeded RNG only).
- **Instrument tests stay green.** Each `music/instruments/<name>/test_<name>.py` exits 0. Run the ones you touch;
  `python music/vo.py test` runs all of them (slow, ~18 min).
- **A new instrument has to be introduced to the rest.** After merging an instrument folder: `python
  music/perform/instruments.py --update`, `python music/tools/dynamic_tables.py`, `python music/perform/response.py
  --update --only <ids>` (ids with sustain and staccato), `python music/compose/held.py --update --only <ids>` (which
  notes a player holds, for the composition kit), a default seat and a stem rule in
  `music/mix/stream_config.json` (the folder's README suggests them), its visual kind in `VISUAL_KIND`
  (`music/export/app_export.py`) unless it is a plain `section`, and a row in `CREDITS.md`.
  `python music/tests/test_orchestra.py` and `music/tests/test_compose.py` (both part of `vo test engine`) fail until
  the tables and the seat exist.
- **Core changes are global.** `music/core/` is shared by every instrument. A change there must keep every
  instrument's tests passing.
- **Never commit** sample libraries, `music/.cache/`, `music/out/`, `_work/` folders, audition WAVs or
  `music/libraries.local.json`, nor the pictures every run draws again: audition spectrograms
  (`music/instruments/*/audition/*.png`) and the mix's spectrogram and loudness plots (`music/pieces/*/mix_*.png`)
  are git-ignored. Measurement JSON is committed; so are a piece's `screenshots/` (its README shows them). Keep the
  repository slim: only what a piece, a test or a reader needs.
- **Licences.** Samples come only from the libraries pinned in `music/libraries.json` (24 since 2026-12-08; the
  owner approved each download) or from our own synthesis. A library may be added when its author offers it for
  free download and its licence allows use in music and in an app that may be shared or sold: public domain or
  CC0, attribution licences (credit them in `CREDITS.md`), "free for any use" statements. Not: non-commercial or
  share-alike licences, samples locked in a player, copies not offered by the author. Ask the owner before
  downloading a new one; `docs/LIBRARIES.md` lists what is in, what was held back and what could not be found.
  No other impulse responses or presets. `python music/tools/fetch_libraries.py` gets and checks them (size and
  sha256): `vo libraries <piece>` gets only what a piece's instruments need. A worktree finds them all by copying
  the main checkout's `music/libraries.local.json`.
- **Disk caches must follow the code.** `music/.cache/` holds resampled samples and processed instrument audio
  (cellos, organ, piano, cymbals_fx keep their own sub-folders). A cache key must change when the code that fills
  it changes (cymbals_fx hashes its own module file; cellos/organ/piano use version tags: bump them). A stale
  cache once made a clean machine render one track differently. When in doubt, delete `music/.cache/<name>/`.
  The render cache (`music/out/*/tracks/*.key`) fingerprints the CONTENT of the core and each instrument folder.
  `MUSIC_CACHE_DIR` points several worktrees at one shared cache.
- **Mixers.** Every piece that ends (`loop = false`, `mixer = "stream"`) is mixed by the streaming mixer
  (`music/mix/stream_mix.py`, `music/mix/README.md`): any length in fixed memory, profiles game and classical. The
  loop mixer (`music/mix/mix.py`, default config `music/mix/loop_config.json`) is frozen: the streaming mixer uses
  its config helpers and `mix_dsp.py`, and a piece with `loop = true`, `mixer = "loop"` would be mixed by it. A
  refactor must keep a piece's outputs identical: compare its master and stems sample by sample before and after.
- **Reports carry timings.** Running a suite, a build or an export rewrites tracked report files
  (`test_results.json`, `mix_report.json`, `app_export_report.json`) with new timing rows. If only timings changed,
  restore the file (`git checkout --`) instead of committing noise; a change in any other row is a finding to
  look into. Do not `git stash` while such a run is going: merge with the files as they are.
- **Line endings.** LF only (`.gitattributes`). On Windows, Python's `Path.write_text` writes CRLF unless you pass
  `newline="\n"`. In Bash heredocs a `\\` collapses to `\`: build escape sequences carefully.
- **JavaScript tooling.** Use pnpm, never npm.

## Commands
Everything goes through `python music/vo.py <command> [--json]` (`--json` prints a machine-readable result on stdout):
- `vo pieces`: the library and what is built.
- `vo new <id> --ensemble <name> | --parts track=instrument ... [--title --key --bpm --metre]`: a new piece folder
  that builds as it stands (a four-bar sound check); `vo new --list` shows the ensembles.
- `vo libraries <piece> | --for <ids> [--fetch]`: the sample libraries a piece or some instruments need (read from
  each instrument folder's code), found or missing with sizes; `--fetch` downloads only those. Ask the owner first.
- `vo build <piece> [--app] [--game] [--tests] [--force]`: score, libraries check (the piece's), check, render, mix,
  exports (`--game`: the piece's own `steps.game_export`, if it has one).
- `vo score|check|render|mix <piece>`, `vo export <piece> [--app] [--game]`.
- `vo instruments`: every instrument id with family, ranges per articulation, polyphony (for composing);
  `vo instruments <ids>` prints those in full (key maps, params).
- `vo serve`: JSON-RPC over stdio for the desktop app (run, progress, cancel; `cmd_serve` in `music/vo.py`).
- `vo test [names...]` (`vo test engine`: time maps, composition kit, formats, both exporters, the streaming mixer,
  the performance engine; about 4 min), `vo measure FILE.wav`.
- A score from an engraving (LilyPond): `music/perform/README.md` (importer, interpretation, playability report).
- Composing a new piece: `music/compose/COMPOSING.md` (the kit: quarter notes, a phrase notation, swing, a chord
  table with bass lines and comping, a general check for a piece's `check.py`, `core.timemap` tempo/metre maps,
  Contract v2 = `music/CONTRACT.md` section 11). The app's piece format: `docs/formats/piece-v2.schema.json`
  (validated by `core.schema`; TypeScript types via `pnpm --dir app schema`).
- One instrument directly: `python music/instruments/<name>/test_<name>.py`, `.../make_audition.py`.
- Visualizer data: `vo export <piece> --app`. A piece with `mixer = "stream"`: `music/export/stream_export.py
  --piece <id>` (format 2, one unit per movement, from the streaming mixer's shares); a looping piece:
  `music/export/app_export.py --piece <id>` (`--force` re-runs the mix; formats 1 and 2). Tests: `test_app_export.py`,
  `test_stream_export.py`. Both write `app/public/data/` (git-ignored) and the committed
  `music/pieces/<id>/app_export_report.json`. The app opens on its library (`data/pieces.json`); a piece and
  movement can also be named in the address (`?piece=<id>&unit=<n>`).
- Desktop shell (Tauri v2, `src-tauri/README.md`): `pnpm --dir src-tauri dev` (the app in a window, pieces served
  by Range over a custom protocol, the engine as the `vo serve` sidecar), `pnpm --dir src-tauri test` (cargo),
  `pnpm --dir src-tauri perf|decodecheck` (the app's measurements in WebView2). `pnpm --dir src-tauri check`
  starts and cancels `vo build lemon-street --app`: run `vo build lemon-street --app` afterwards.
- Visualizer app: `pnpm --dir app dev` (port 5174), `pnpm --dir app test`, `pnpm --dir app build`;
  with the dev server running: `pnpm --dir app shots` (screenshots into docs/screenshots/, git-ignored) and `pnpm --dir app perf`
  (FPS, drift, mixer checks; `--headed`, `--cpu-throttle 6`). Both drive an installed Chrome via playwright-core.

## Visualizer notes
- `mix.py --dump-tracks DIR` must keep the normal mix byte-identical (the exporter checks it against the build's
  master). Any new non-linear stage in the mix needs its gain curve recorded and replayed per track, like the stem
  compressor (`bus_process(record=..., replay=...)`).
- The app's clock is the AudioWorklet's anchors plus `getOutputTimestamp()`; never drive visuals from timers.
- Seats, families and colours live in each piece's `visual.json`; re-run the exporter after changing it. The
  stage draws a track from its `visual` kind and the piece's `scene` (nave, hall, studio), never from a track id.
- The app streams: per track and unit `audio/.../<track>.packets` + `.idx` (`music/export/opus_stream.py`), decoded
  by WebCodecs in a worker into a ring per track (`app/README.md`). The `.ogg` files are only the reference for
  `pnpm --dir app decodecheck`: a piece from the streaming mixer keeps them in `music/out/<id>/app_export/ogg/`,
  outside the app's data (a looping piece keeps them beside its streams).

## Engine API in one breath
- `core.events.NoteEvent(pitch, start, duration, velocity, articulation, expr, params, track, instrument)`, with times in seconds.
- `core.registry.create("<id>").render(notes, seed)` returns (n, 2) float32 at 48 kHz.
- `core.registry.available()` maps instrument id to folder.
- `instrument.describe()` gives its ranges, polyphony and family.
- A piece's events (`music/pieces/<id>/events.json` -> `meta`) carry bpm, bars, sections, stems, harmony and
  leitmotif statements.
