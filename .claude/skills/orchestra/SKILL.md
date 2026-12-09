---
name: orchestra
description: Compose, render and mix original music with the Virtual Orchestra engine, from one instrument (piano, cello, guitar, a singer) through chamber groups and bands to the full symphony orchestra with choir. 99 sampled and synthesized instruments, scores written as Python with a composition kit, playability checks by each instrument's own rules, a mixer that masters to a FLAC, and a visualizer. Use when the user asks to compose, write, arrange, orchestrate or render a piece, a theme, a melody, a soundtrack or game music, wants something played by real-sounding instruments, or works in the virtual-orchestra repository.
license: MIT
compatibility: Needs a shell, Python 3.12, git and network access for the first sample download (1 to 22 GB, depending on the instruments). Claude Code or any agent that can run commands; not the claude.ai sandbox.
metadata:
  repository: https://github.com/LeeveWasTaken/virtual-orchestra
---

# Composing for the Virtual Orchestra

The engine turns a score written as Python into audio: one dry WAV per part, rendered from free sample libraries
and our own synthesis, then a mix and master to `music/out/<id>/mix/main/master.flac`. You write notes; the
engine plays them as people would (humanized timing and velocity, breaths, bow changes) and refuses what an
instrument cannot play.

**Nobody hears the music while you write it, you included.** Everything an ear would judge has to be written
down as something that can fail (the check step) or be measured (the mix report). Say plainly what you could not
judge, and tell the user where to listen first.

## 1. Find the engine

Every command runs from the engine's root folder (the one holding `music/vo.py`).

1. The current project has `music/vo.py`: that is the engine.
2. Otherwise look for a clone at `$VO_HOME`, then `~/virtual-orchestra`.
3. None: ask the user where to put one, then `git clone https://github.com/LeeveWasTaken/virtual-orchestra`.
   Do not run the engine out of a plugin cache folder: renders and samples would be lost on the next update.

Setup, once: Python 3.12 and `python -m pip install -r music/requirements.txt` (numpy, scipy, soundfile, numba,
matplotlib, pyloudnorm, psutil). `ffmpeg` is needed only for the visualizer's export and for MP3/WAV copies.
Check with `python music/vo.py instruments` (it lists every instrument without any sample library).

## 2. The workflow

```bash
python music/vo.py new <id> --ensemble <name> --title "Title" --key "D minor" --bpm 72 --metre 4/4
python music/vo.py libraries <id>            # which sample libraries it needs, found or missing, in GB
python music/vo.py libraries <id> --fetch    # download what is missing: ASK THE USER FIRST (sizes above)
python music/vo.py build <id>                # score, libraries, check, render, mix: the sound check first
#   ... write the music in music/pieces/<id>/score.py and its rules in check.py ...
python music/vo.py score <id> && python music/vo.py check <id>     # iterate until the check is clean
python music/vo.py build <id>                # render and mix the piece; read the mix checks it prints
python music/vo.py measure music/out/<id>/mix/main/master.flac
```

Add `--json` before the command (`python music/vo.py --json build <id>`) for a machine-readable result.

1. **The brief.** What it is for (a concert piece, a game loop, a film cue, a song), mood, length, ensemble, key
   and tempo. Ask only what changes the result; otherwise choose and say what you chose. A first piece of one to
   three minutes is a good size.
2. **The ensemble** (`python music/vo.py new --list` shows them all with their parts):

   | Size | Ensembles |
   | --- | --- |
   | one player | `piano`, `guitar`, `harp`, `organ`, or any instrument: `--parts cello=cello_solo` |
   | duo, trio | `violin-piano`, `cello-piano`, `piano-trio` |
   | chamber | `string-quartet`, `wind-quintet`, `brass-quintet`, `sax-quartet`, `recorder-consort`, `vocal-quartet`, `choir` |
   | band | `jazz-trio`, `jazz-combo`, `rock-band`, `electronic` (mastered like a record, in a studio) |
   | orchestra | `string-orchestra`, `chamber-orchestra`, `orchestra`, `orchestra-and-choir` |

   `--parts track=instrument ...` adds players to an ensemble or makes one of your own. Instrument ids:
   `python music/vo.py instruments` (family, range per articulation, polyphony); `instruments <ids>` in full
   (key maps of drum kits, params, the README to read).
3. **`vo new`** writes `music/pieces/<id>/`: `piece.toml`, `score.py` (the players declared and a four-bar sound
   check, I IV V I, where the music goes), `check.py`, `mix_config.json`, `visual.json`, `README.md`. It never
   overwrites a folder.
4. **Libraries.** Samples are not in the repository. `vo libraries <id>` says what the piece's instruments need
   and what is missing, with sizes. Downloads come from each library's author and are checked against pinned
   sizes and hashes. The two big ones (VCSL 9.6 GB, VSCO 2 CE 5.2 GB) serve most acoustic instruments; synths
   and the procedural choir and church bell need none. **Ask before downloading**, and say how much.
5. **Build the sound check** before composing: it proves the instruments, libraries, render and mix work.
6. **Read before you write.** For every instrument you use, read `music/instruments/<folder>/README.md`
   (`vo instruments <id>` names the folder): its articulations and params, where its dynamics change colour, its
   weak registers, and the seat and stem it suggests. Then `music/compose/COMPOSING.md` for the kit in full.
   Worked examples: `music/pieces/lemon-street/` (a band), `music/pieces/the-far-shore/` (orchestra, soloists,
   choir), each with a README that lists what was measured.
7. **Compose** in `score.py` (section 3). Replace the sound check, set `BARS`, the tempo and the metre, write
   sections (`s.section`), chords (`Changes`) and key changes; they reach the visualizer.
8. **Write the intent down** in `check.py`: the length you mean, who plays where, ranges, breaths, the arc
   (the last chorus louder than the first). `vo check <id>` must end with every check passing.
9. **Render and mix** with `vo build <id>`. It prints the mix checks (loudness, true peak, clicks, sums). Then
   balance by measurement in `mix_config.json` (section 5) and build again.
10. **Deliver.** The master is `music/out/<id>/mix/main/master.flac` (stems and per-track shares beside it).
    Give the user that path or send the file; `ffmpeg -i master.flac master.mp3` for an MP3. For the visualizer:
    `python music/vo.py build <id> --app`, then `pnpm --dir app install` and `pnpm --dir app dev`, and open
    `http://localhost:5174/?piece=<id>`.
11. **Report** in the piece's `README.md` and to the user: what the piece is, bar by bar; what was measured; what
    an ear should check first, with times in minutes and seconds.

## 3. Writing a score (the kit)

```python
BARS = 4
tempo = TempoMap.constant(84)
tempo.tempo(6.0, 84, ramp=True).tempo(12.0, 60)          # a ritardando from quarter note 6 to 12 (bars 3 and 4)
s = Score("my-piece", "My Piece", tempo, MetreMap.common(3, 4), key="G major", length_bars=BARS)
vln = s.part("violin", "violin_solo", timing_ms=6, vel_sd=2.5, mono=True)
pno = s.part("piano", "piano_concert", vel_max=96)        # never louder than 96
vln.phrase("-:2 B4:2 D5:2 | G5:3 F#5:1s E5:2s | D5:2 C5:2s A4:2s | G4:6 |", s.at(1), vel=(58, 72), contour=0.4)
ch = Changes(s); ch.rows(1, ["G", "C/G", "D7", "G"]); ch.write()      # one chord per bar (a tuple shares one)
for bar in range(1, 5):
    ch.pad(pno, bar, 52, voicings("G3", "D5"))            # held chords; comp() and bass() too: COMPOSING.md
s.section("A", "Theme", 1, 8, role="theme"); s.key_change(1, "G major")
```

* **Time.** `s.at(bar, beat)` is the quarter-note position of a bar (1-based) and a beat (0-based). In phrases,
  hits and chord tables lengths count **units, an eighth note by default**: `C4:2` is a quarter, `C4:3` a dotted
  quarter, `C4:1/2` a sixteenth, `C4:2/3` a triplet eighth. `add()`, `line()` and `chord()` count quarter notes.
* **Phrase tokens.** `C4:3` a note, `F4+A4:2` a chord (the last pitch is the top), `-:2` a rest, `38:1` a key
  number (drums), suffixes `s` slurred (legato), `.` short (staccato), `>` accent (marcato), `,` ghost, `^` let
  ring. `|` is a bar line and is **checked** against the metre: a phrase off by a unit raises with the bar.
* **Dynamics are velocity** (pp 30, p 45, mp 58, mf 70, f 85, ff 100, fff 115): it changes the timbre, not only
  the level. `vel` may be a number, a hairpin `(from, to)` or a function of the place in the phrase. A held note
  (bowed, blown, sung, organ, synth) follows an expression curve: `expr=ex((0, .6), (2, 1.0))`, `swell`, `cresc`,
  `dim`, `taper`. Struck and plucked notes read it only at the attack.
* **Articulations** per instrument: `sustain`, `legato`, `staccato`, `marcato`, `pizzicato`, `tremolo`, struck
  things `hit`, `roll`, `choke`, and their own (`aah`, `ooh` for choirs, `pad`, `mute`, `bowed` ...); phrase
  `art="pizzicato"` plays a whole phrase that way. Params go in as keywords (`pedal=True`, `string=4`, `vib=...`).
* **Drums** are key-mapped: `kit.hits(42, s.at(bar), [0, 1, 2, 3, 4, 5, 6, 7], vel=50)`, positions in units, or
  `(position, velocity offset)`. `vo instruments drumkit` prints the keys.
* **Feel.** `swing(0.62)` passed as `feel=` to phrases and hits; `lean_ms=8` puts a part behind the beat.
* **Humanization** is seeded by the track name: same code, same samples, always. Never use unseeded randomness.

## 4. Orchestration that works here

* **Ranges and polyphony are hard limits**; the check refuses notes outside them. A section instrument
  (`violins`, `horns`, `trumpets`) is several players on one line; `violin_solo`, `trumpet_solo` are one person.
  Two violin sections are two tracks of `violins` (`violins1`, `violins2`).
* **Every note is calibrated to the same loudness**, so a four-note piano chord is as loud as a solo melody and a
  brass section in `p` is still a brass section. Balance is your job: velocities in the score, gains in the mix.
* **Players are people.** Wind players and singers need rests (`c.breath(track, 9.0)`), a drummer needs time to
  change sticks, a solo instrument plays one line. Write around the weak registers each README names.
* **Choirs** sing vowels (`aah`, `ooh`; `mmm` for `choir`); `chamber_choir` is real recorded voices,
  `choir` is synthesized. Solo voices: `voice_soprano`, `voice_mezzo`, `voice_tenor`, `voice_bass`.
* **Ringing instruments** (cymbals, bells, harp, piano with pedal) need room after the last note: `tail` in
  `piece.toml`'s render step.

## 5. The mix

`mix_config.json` is merged over `music/mix/stream_config.json`, key by key (`music/mix/README.md` has it all).

* **Profiles:** `classical` (default for acoustic ensembles: no compression, the loudest peak at -1 dBTP, the
  dynamics are the score's) and `game` (bands: stem compressors, glue, a limiter, `master.target_lufs`, -16.5
  for a band with a drum kit).
* **Seats** per instrument id under `"instruments"` (`gain` dB, `pan` -1..1, `width`, `send` dB to the hall,
  `stage`, `hpf`); per track with `track_rules`. **The room:** `"hall": {"rt60": 2.4}` (1.1 for a studio).
* **Stems:** the defaults group instruments by family. If you name your own (`s.part(..., stem="lead")`), list
  them in `"stems"` and give **each one a `"stem_bus"` entry**, or the mix ends in a `KeyError`. Copy Lemon
  Street's.
* After `vo build`, read the mix checks and the loudness per section it prints; measure tracks with
  `vo measure music/out/<id>/tracks/<track>.wav`. Lemon Street's and The Far Shore's `analysis.py` measure the
  balance section by section from the per-track shares: copy the method when the balance matters.

## 6. When something fails

| Message | What to do |
| --- | --- |
| `piece.toml length_seconds ...` fails in the check | type the second number of that line into `piece.toml` |
| a phrase raises at a bar line | the units in that bar do not add up to the metre: count them |
| playability problems listed under a track | out of range, wrong articulation or too many notes at once: the line says which |
| `Sample library 'x' not found` | `vo libraries <id>`, then (with the user's agreement) `--fetch` |
| `KeyError` in the mix naming a stem | add the stem to `"stems"` and `"stem_bus"` in `mix_config.json` |
| the mix's limiter takes several dB | lower `master.target_lufs` or the loudest part's gain |

## 7. Licences

Original music written here belongs to whoever wrote it. The samples come from free libraries (CC0, CC BY, or
"free for any use"; `CREDITS.md`); rendered audio may be shared and sold, the samples themselves are never
redistributed. When a piece uses an instrument from a CC BY library, `vo new` writes its `[[credits]]` into
`piece.toml`: keep them with the music wherever it is published. Quote only public-domain melodies.
