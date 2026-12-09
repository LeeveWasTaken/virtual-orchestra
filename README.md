# Virtual Orchestra

Music written as code, played by a virtual orchestra, and a skill that lets Claude compose for it: from one
instrument (a piano, a cello, a guitar, a singer) through chamber groups and bands to the full symphony orchestra
with choir. 99 instruments built from free sample libraries and our own synthesis, a composition kit (a score is a
Python file), playability checks by each instrument's own rules, a mixing and mastering chain that writes a FLAC,
and a visualizer that shows the orchestra playing.

![The Far Shore in the visualizer: the storm](music/pieces/the-far-shore/screenshots/04-the-storm.png)

Nothing here was ever heard by the agents that built it: every instrument is calibrated and verified by measurement
(pitch within 5 cents, even loudness across the range, no clicks, clean release tails, deterministic output).
`music/REPORT.md` has the numbers and the honest list of what still sounds synthetic.

## Compose with Claude

The skill (`.claude/skills/orchestra/SKILL.md`) teaches Claude the whole path: pick an ensemble, scaffold the
piece, fetch only the samples it needs, write the score, check it, render, mix, measure, and say what an ear should
check first.

* **In this repository:** open Claude Code in your clone. The skill loads by itself; ask for a piece ("a two-minute
  waltz for string quartet in G major", "a sad theme for solo cello", "a heroic overture for full orchestra and
  choir").
* **From any project:** install it as a plugin, and Claude clones the engine where you tell it when it is needed:

  ```
  /plugin marketplace add LeeveWasTaken/virtual-orchestra
  /plugin install virtual-orchestra@virtual-orchestra
  ```

* **By hand:** the same steps on the command line.

  ```powershell
  python music/vo.py new my-quartet --ensemble string-quartet --title "My Quartet" --key "G major" --metre 3/4
  python music/vo.py libraries my-quartet          # the samples it needs: found, or missing with their size
  python music/vo.py libraries my-quartet --fetch  # download what is missing (from each library's author)
  python music/vo.py build my-quartet              # score, check, render, mix -> music/out/my-quartet/mix/main/master.flac
  ```

  `vo new --list` shows the ensembles: `piano`, `guitar`, `harp`, `organ`, `violin-piano`, `cello-piano`,
  `piano-trio`, `string-quartet`, `wind-quintet`, `brass-quintet`, `sax-quartet`, `recorder-consort`,
  `vocal-quartet`, `choir`, `jazz-trio`, `jazz-combo`, `rock-band`, `electronic`, `string-orchestra`,
  `chamber-orchestra`, `orchestra`, `orchestra-and-choir`; `--parts track=instrument` makes any other (a solo
  is `--parts cello=cello_solo`). The new folder holds a four-bar sound check that builds as it stands; the music
  goes in its `score.py` (`music/compose/COMPOSING.md`).

## Quick start

Needs Python 3.12, git, and ffmpeg with libopus for the visualizer's export.

```powershell
python -m pip install -r music/requirements.txt    # numpy, scipy, soundfile, numba, matplotlib, pyloudnorm, psutil
python music/vo.py instruments                     # every instrument: family, ranges, articulations, polyphony
python music/vo.py libraries --for piano_concert   # the samples some instruments need (GB), found or missing
python music/vo.py pieces                          # the library of pieces and what is built
python music/vo.py build lemon-street              # score -> check -> render every track -> mix and master
python music/vo.py test piano                      # one instrument's test suite (every folder has one)
```

`music/vo.py` is the one command line for everything (`--json` for machine-readable results). Results land in
`music/out/<piece>/` (git-ignored, regenerable): `tracks/<track>.wav`, one dry WAV per part (float32, 48 kHz), and
`mix/<unit>/master.flac` with `stems/` and each track's share of the master in `shares/`.

## The library

| Piece | What it is | Libraries |
| --- | --- | --- |
| [`the-far-shore`](music/pieces/the-far-shore/README.md) | a symphonic poem for the whole orchestra, a solo violin, a solo cello and the chamber choir; 6:54, 23 tracks | VSCO 2 CE, VCSL, VocalSet, bigcat cello, TinySOL |
| [`lemon-street`](music/pieces/lemon-street/README.md) | a bossa for a small band: tenor sax, vibraphone, nylon guitar, Rhodes, upright bass, drums; 3:30 | VCSL and the band's libraries |
| [`beethoven-5`](music/pieces/beethoven-5/README.md) | Beethoven's Symphony No. 5, all four movements, played by the performance engine from public-domain engravings (LilyPond, MusicXML) | VSCO 2 CE, VCSL |

The first two were composed by Claude with the kit; each README says what was measured and what an ear should check
first. `python music/vo.py libraries <piece>` lists exactly what a piece needs.

## The Orchestra Visualizer

Hear a piece and see it: the orchestra on the stage of a concert hall, a studio or a gothic nave, seated where the
mix places it, every section lighting up as it plays (flashes for short notes, a glow that follows the expression
for held ones, a shimmer for tremolo and rolls); a scrolling score of every note; the section, bar and beat, chord
and key as they sound; play, seek, mute and solo per instrument.

```powershell
python music/vo.py build the-far-shore --app       # the build plus the app's data (tracks, notes, audio)
pnpm --dir app install; pnpm --dir app dev         # run the app: http://localhost:5174/?piece=the-far-shore
```

The exporter writes each track's share of the master as an Opus packet stream and the notes as `piece.v2.json`
into `app/public/data/` (git-ignored, byte-reproducible); the app decodes the streams with WebCodecs and drives
every picture from the Web Audio clock. How it works, the measurements and the tests: [`app/README.md`](app/README.md).
As a desktop app: `pnpm --dir src-tauri dev` opens the visualizer in a window of its own (Tauri v2, WebView2), with
the pieces' data served by the shell and the Python engine running as its sidecar; see
[`src-tauri/README.md`](src-tauri/README.md).

## Sample libraries (not in the repository)

Strings, brass, woodwinds, organ, piano, harp, bells and percussion play CC0 samples from Versilian Studios: VS
Chamber Orchestra Community Edition and the Versilian Community Sample Library (about 15 GB together); 22 smaller
libraries serve the guitars, basses, drum kits, electric pianos, saxophones, voices and folk instruments (24 in
all, about 22 GB; [`docs/LIBRARIES.md`](docs/LIBRARIES.md)). Nothing has to be downloaded up front: `python
music/vo.py libraries <piece>` (or `--for <instruments>`) says what a piece needs, and `--fetch` gets only that,
each library from its author, checked against the size and sha256 pinned in `music/libraries.json` (the two git
libraries are fetched at their pinned commit only). A library is found through, in this order:
1. an environment variable `MUSIC_LIB_<NAME>` (`MUSIC_LIB_VSCO2CE`, `MUSIC_LIB_VCSL` ...);
2. `music/libraries.local.json` (git-ignored, machine-specific: `{"vcsl": "D:/samples/VCSL", ...}`);
3. `music/vendor/<name>/` (where `python music/tools/fetch_libraries.py` puts them).

The choir, church bell, celesta, music box, synths, risers and the hall reverb are procedural: our own code.

## Layout

```
.claude/skills/orchestra/   the skill: how Claude composes for the orchestra (SKILL.md)
.claude-plugin/    the same skill as a Claude Code plugin (this repository is its marketplace)
app/               the Orchestra Visualizer (TypeScript, Vite, PixiJS; see app/README.md)
src-tauri/         the desktop shell (Tauri v2): the app in a window, the engine as its sidecar
docs/              LIBRARIES.md (the sample libraries), formats/ (the app's piece format v2)
music/
  CONTRACT.md      the rules every instrument, score and mix obeys (formats, levels, ranges, seating, stems)
  REPORT.md        what was built and measured, instrument by instrument
  vo.py            the one command line: pieces, new, libraries, build, score, check, render, mix, export,
                   instruments, test, measure, serve
  compose/         the composition kit (phrases, swing, chord tables, checks) + COMPOSING.md;
                   scaffold.py: `vo new` (the ensembles, a piece folder that builds as it stands)
  core/            event format, Instrument interface, SFZ parser, sampler, resampler, analysis, reverb, MIDI, registry
  instruments/     35 folders, one instrument family each: instrument.py, test_*.py, README.md (how to write for it)
  pieces/<id>/     one folder per piece: piece.toml (title, kind, build steps), score.py or its sources, check.py,
                   mix_config.json, visual.json, README.md and its reports
  perform/         the performance engine: an engraved score (LilyPond, MusicXML) -> interpreted events (tempo,
                   fermatas, dynamics by loudness, articulations) + a playability report
  mix/             stream_mix.py (the streaming mixer: any length, fixed memory, profiles classical and game);
                   mix.py + mix_dsp.py (the loop mixer for pieces that loop; the streaming mixer shares its DSP)
  export/          stream_export.py: a piece's data for the visualizer (Opus streams, piece.v2.json); app_export.py:
                   the shared helpers (and a looping piece's export)
  render.py        events -> one dry WAV per track (cached by content)
  tests/           engine tests (time maps, kit, formats, the orchestra): `python music/vo.py test engine`
  tools/           fetch_libraries.py (what a piece needs, and getting it)
```

The note-event format (`music/core/events.py`) is the bridge to anything visual: every note has a track, an
instrument id, a MIDI pitch, a start and duration in seconds, a velocity, an articulation and optional expression
curves. A piece's `events.json` holds every note, with its sections, stems, harmony and motifs in its `meta`.

## Credits and licences

The code, the documentation and the pieces composed here are under the MIT licence ([`LICENSE`](LICENSE)).
Beethoven's symphony is in the public domain, and so are the engravings it is played from
([`music/pieces/beethoven-5/source/SOURCE.md`](music/pieces/beethoven-5/source/SOURCE.md)).

The sample libraries are CC0 1.0, CC BY 4.0, public domain or "free for any use" (commercial use allowed; nothing
non-commercial or share-alike): [`CREDITS.md`](CREDITS.md). Rendered audio may be shared and sold; the samples
themselves are never redistributed here. A piece that uses an instrument from a CC BY library names it in its
`piece.toml` `[[credits]]` (`vo new` writes them): keep that line with the music wherever it is published.
