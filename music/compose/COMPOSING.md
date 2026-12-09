# Composing a piece for the orchestra

For Claude (and anyone) writing a new piece as code. Read `music/CONTRACT.md` section 11 (Contract v2) first.
Lemon Street (`music/pieces/lemon-street/`) is the worked example: a whole piece written with this kit, with its
check, its mix settings and a README that says what was measured.

**Nobody hears the piece while it is written.** What a composer would judge by ear has to be written down as
something that can fail (the check step) or be measured (the mix). The piece's README says what was not judged.

## Workflow

```powershell
python music/vo.py instruments                     # the 99 instruments: id, family, range per articulation, polyphony
python music/vo.py instruments drumkit rhodes      # some of them in full: key map, params, where their README is
python music/vo.py new <id> --ensemble piano-trio --title "..." --key "D minor" --bpm 72 --metre 4/4
                                                   # or --parts cello=cello_solo ...; `vo new --list`: the ensembles
python music/vo.py libraries <id> [--fetch]        # the sample libraries its instruments need (sizes), and getting them
python music/vo.py build <id>                      # the sound check `vo new` wrote: proves the setup
# write the music in music/pieces/<id>/score.py and its rules in check.py (below)
python music/vo.py score <id>                      # runs score.py -> events.json + score.mid
python music/vo.py check <id>                      # runs check.py -> check_report.json
python music/vo.py build <id> --app                # libraries, score, check, render, mix, app export
python music/vo.py measure music/out/<id>/tracks/sax.wav       # loudness and peaks of any file
```

`--json` in front of a command (`python music/vo.py --json instruments`) prints the same as data, key maps included.

`vo new` (`music/compose/scaffold.py`) writes every file below for an ensemble, from one player to the orchestra
and choir: the parts declared with humanization by family, a chord table, a four-bar sound check (I IV V I in the
key, each part on chord tones in the middle of its range, a plain beat for a drum kit), a check with the general
checks, a mix config with the profile that suits the ensemble (classical; a band: game, a studio, -16.5 LUFS), a
visual.json with the library's family colours, the `[[credits]]` its CC BY libraries ask for, and a README to fill
in. It runs the score step and types the length into piece.toml. Replace the sound check with the music.
The skill Claude uses for all of this is `.claude/skills/orchestra/SKILL.md`.

## The piece folder

```
music/pieces/<id>/
  piece.toml        id, title, composer, kind = "original", loop, length_seconds, key, mixer, scene, credits, steps
  score.py          the score as code (the kit); writes events.json and score.mid next to itself
  check.py          the check step: the kit's general checks plus the rules this piece sets itself
  mix_config.json   what differs from the streaming mixer's defaults (profile, stems, seats, gains, room)
  visual.json       how the app shows each track: families, names, players, seat overrides
  README.md         what the piece is, bar by bar; what was measured; what could not be judged by ear
```

`piece.toml` for a piece that ends (it does not loop), mixed by the streaming mixer:

```toml
id = "morning-bus"
title = "Morning Bus"
composer = "Claude (virtual orchestra)"
kind = "original"
loop = false
length_seconds = 15.16       # the music's length: typed from what score.py prints; check.py holds it against the score
key = "F major"
mixer = "stream"
scene = "studio"             # the app's room: nave, hall or studio
version = "v1"

[steps]
score = ["score.py"]
check = "check.py"
mix_config = "mix_config.json"    # leave the line out until the piece has one: the mixer's defaults then apply

[[steps.render]]
events = "events.json"
out = "tracks"
tail = 10.0                  # seconds rendered after the last note (the longest ring in the piece)
```

A `[[credits]]` table (what, source, licence) names every sample library the piece uses whose licence asks for a
line; `CREDITS.md` has the wording.

## A score

The whole of a small piece. `music/tests/test_compose.py` builds and checks exactly this text, so it works as it
stands.

```python
"""Morning Bus: eight bars for a quartet (the example in music/compose/COMPOSING.md)."""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))                      # music/

from compose import TWO_FEEL, Changes, Score, swing, voicings  # noqa: E402
from core.timemap import MetreMap, TempoMap  # noqa: E402

BARS = 8


def build() -> Score:
    tempo = TempoMap.constant(132)
    tempo.tempo(24.0, 132, ramp=True).tempo(32.0, 96)          # a ritardando over the last two bars
    s = Score("morning-bus", "Morning Bus", tempo, MetreMap.common(4, 4), key="F major", length_bars=BARS)
    lilt = swing(0.62)                                         # the off-beat eighth a little late

    sax = s.part("sax", "tenor_sax", stem="lead", mono=True, lean_ms=8)        # the tune sits behind the beat
    pno = s.part("piano", "piano_concert", stem="chords", vel_max=96)          # never louder than this
    bas = s.part("bass", "basses", stem="bass", mono=True, timing_ms=5)
    drm = s.part("snare", "snare", stem="drums", timing_ms=4)

    ch = Changes(s)                                            # one chord table for everything below
    ch.rows(1, ["Fmaj9", "Dm9", "Gm9", "C13", "Am7", "D7b9", ("Gm9", "C13"), "F69"])
    ch.write()                                                 # ... and for the harmony the app shows

    sax.phrase("-:1 C4:1 A4:3 G4:1s E4:1s D4:1s | -:1 F4:1 A4:1s C5:5s | "
               "Bb4:1 A4:2s G4:1s E4:4 | -:8 | "
               "G4:3 E4:1s C5:2 A4:2s | A4:1 C5:2s Bb4:1s A4:4s | "
               "G4:1 F4:1s E4:2s D4:1> A4:3 | F4:8 |", s.at(1), vel=(64, 78), feel=lilt, contour=0.4)
    voices = voicings("E3", "G4")                              # the piano's left-hand register
    for bar in range(1, BARS + 1):
        comp = [(3, 2), (7, 1.5, "next")] if bar % 2 else [(2, 1), (5, 2)]
        ch.comp(pno, bar, comp, 58, voices, feel=lilt, first=4)
        ch.bass(bas, bar, TWO_FEEL, 72, low="G1", feel=lilt, art="pizzicato")
        drm.hits(38, s.at(bar), [2, (5, -10), 6], vel=52, feel=lilt)           # two and four, a soft one between
    s.section("A", "The tune", 1, 8, role="head")
    s.key_change(1, "F major")
    s.motif(1, ["sax"], "the tune: up a sixth, then down by step")
    return s


if __name__ == "__main__":
    print(build().write(HERE))                                 # {'notes': ..., 'length_seconds': ..., 'bars': ...}
```

### Time

* Times are quarter notes (qn) from the start. `s.at(bar, beat)` is the qn of a bar (1-based) and a counted beat
  (0-based; 3/8 counts eighths, 6/8 dotted quarters). `MetreMap([(1, 4, 4), (75, 2, 4), (76, 4, 4)])` changes
  metre; `MetreMap.common(3, 4, pickup_qn=1.0)` has a pickup (bar 0).
* `TempoMap`: `constant(bpm)`, `tempo(qn, bpm, ramp=True)` then `tempo(qn2, bpm2)` for a ritardando or an
  accelerando between them, `stretch(qn0, qn1, factor)`, `fermata(qn, length, factor, pause)`, `pause(qn, seconds)`.
  Notes, expression curves and the app's bar lines all follow it.
* Positions and lengths in phrases, grids, hits and the chord table are counted in **units**: an eighth note,
  unless the score says `Score(..., unit=1)` (quarters). Quarter notes everywhere else (`add`, `line`, `chord`).

### Phrases

`part.phrase(text, at, vel, feel=None, ...)` writes a melody. One token per note:

| in the text | means |
| --- | --- |
| `C4:3`, `Bb3:1`, `F#5:2` | a pitch and its length in units (3 eighths: a dotted quarter) |
| `F4+A4:2` | a chord; the last pitch written is the top note |
| `38:1` | a key number, for key-mapped percussion |
| `-:2` | a rest |
| `:1/2`, `:2/3`, `:3/2` | a sixteenth, a triplet eighth, a dotted quarter as a fraction |
| `s` | slurred from the note before (legato where the instrument has it) |
| `.` | short (staccato where the instrument has it; never longer than `short` qn) |
| `>` | accented (`accent` more velocity; marcato where the instrument has it) |
| `,` | ghosted (`ghost` less velocity) |
| `^` | left to ring: full length, plus what the part says it means (`ring={"art": "hit"}` for a vibraphone bar, `ring={"ring": True}` for a guitar string) |
| `\|` | a bar line. It is **checked** against the metre map: a phrase that does not stand on a bar line there raises, with the bar and how far into it |

* `vel` is a velocity, a hairpin `(from, to)` over the phrase, or a function of the place in it (0 to 1).
* Unslurred held notes stop a little early (a bow change, a tongue); struck ones keep their length. Long held notes
  swell into a slur and taper at the end of one (`shape=False`: no curves). `contour=0.4` makes higher notes a
  little louder, `under=3` makes the notes under a chord's top note softer, `tr=2` transposes, `voice=10` keeps a
  second line on the same part apart from the first, `art="pizzicato"` plays the whole phrase that way.
* A part keeps its own habits: `s.part("vibes", "vibraphone", phrase={"ring": {"art": "hit"}, "short": 0.4})`.
* For what only the piece knows: `shape=` (a function `(note, qn) -> curve or None`) and `each=` (a function
  `(note, kw)` that may change what is about to be written: a breath on the first note, a late vibrato on the
  long ones). Lemon Street's `sax_line` shows both.
* `s.lay(text, at, feel)` gives the notes with their places without writing them, for a writer of your own.

### Feel

* `swing(ratio)`: inside each beat the off-beat eighth is played at `ratio` of the beat (0.5 straight, 0.62 light,
  2/3 the triplet). Sixteenths lean with it; triplets stay even (write a beat in one or the other). A feel counts
  from the bar line, so a phrase may start anywhere, and a pickup is counted back from bar 1.
  `swing(0.6, beat=0.5)` swings sixteenths.
* `lean_ms=8` on a part puts all of it 8 ms behind the beat; a negative number puts it ahead.
* `part.hits(key, at, [0, (3, -12), 4], vel, feel)`: one key at several positions, with velocity offsets (a ride
  pattern, a clave). `s.grid(at, feel)` gives positions for anything else: `g(pos)` and `g.span(pos, length)`.

### Dynamics

* Velocity is the dynamic: roughly pp 30, p 45, mp 58, mf 70, f 85, ff 100, fff 115. It changes the timbre, not
  only the level, and every instrument's README says where its recorded layers change.
* An expression curve (`expr=ex((0, .6), (2, 1.0))`, or `swell`, `cresc`, `dim`, `taper`; times in qn from the
  note's start) shapes a note **a player holds**: bowed, blown, sung, an organ, a roll, a synth. Guitars, harps,
  mallets, pizzicato and drums read the curve at the attack only, so a curve that starts under 1.0 only makes the
  note softer; pianos, electric pianos and the harpsichord follow it, but a struck string cannot swell. Write their
  dynamics as velocity. `python music/compose/held.py` prints which is which for every instrument and articulation:
  it is measured (`held.json`), and `line()` and `phrase()` use it, so they never shape a struck note by mistake.
* Humanization scatters onsets and velocities a little, seeded by the track name (`timing_ms`, `vel_sd`; `tight=`
  per note for an ostinato). Same code, same events, always. Velocities scatter up to two `vel_sd` beyond what is
  written: where an instrument changes character at a velocity, cap the part (`vel_min=53, vel_max=102`).
* Slurred notes are joined again after the scatter; a `mono=True` part never overlaps itself.

### Harmony

* `Changes(s)` is the piece's chord table. `rows(bar, [...])`: one entry per bar; a tuple shares the bar equally;
  `{0: "Dm7", 6: "G7"}` places chords by position. `write()` puts every chord into the score's harmony.
* `chord("D7b9")` reads a symbol (maj7, m, dim, aug, sus, 6, 69, 7, 9, 11, 13, b5 #5 b9 #9 #11 b13, add9, a
  slash bass). A symbol it cannot read raises where it is written.
* `ch.bass(part, bar, pattern, vel, low=...)`: a bass line from `(position, length, degree, velocity offset)`
  steps. Degrees: `"1"` (the bass note), `"3" "5" "7"`, `"next"` (a pick-up into the next chord), `"1|5"` (the new
  root if a chord begins there, else the fifth). Every note lies in the octave from `low`. `BOSSA` and `TWO_FEEL`
  are two such patterns.
* `ch.comp(part, bar, hits, vel, voicing, feel, first=4)` plays chords in a rhythm (`"next"` anticipates the
  following chord); `ch.pad(...)` holds each chord for its length.
* `voicing` is any function from a symbol to pitches. `voicings("E3", "G4")` is the kit's: the third and the
  seventh first, then the top extensions, the root last, each chord placed where it moves least from the one
  before. For most of Lemon Street's chords it chooses the very notes that were written by hand; **nobody has heard
  it**, and a major seventh chord with four notes keeps its root a semitone above the seventh (write `Bbmaj9` for a
  rootless one). A table of your own grips is a `dict.__getitem__` away.

### What the app is told

`s.section(letter, title, bar0, bar1, role)`, `s.key_change(bar, key)`, `s.motif(bar, tracks, text)` and the
chords go into `events.json`'s meta. Sections and keys reach the app; as of 2026-12-08 the streaming exporter did
not yet pass harmony and motifs on (`music/export/stream_export.py`).

## The check step

```python
"""Morning Bus, the check step. Exits 1 on any failure; writes check_report.json."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))                      # music/
sys.path.insert(0, str(HERE))

import score as score_mod  # noqa: E402
from compose.checks import Check  # noqa: E402

c = Check(HERE, score_mod.build)
c.general(bars=8, seconds=(14, 17), plays={"sax": "A", "piano": "A", "bass": "A", "snare": "A"})
c.pitch_range("sax", "C4", "C5")                      # this piece keeps the tenor in its middle
c.one_at_a_time("sax")
c.breath("sax", 9.0)                                  # a rest of 0.2 s every 9 s at least
c.loudest("piano", 97)
c.check("the tune ends on the tonic", round(c.track("sax")[-1].pitch) % 12 == 5, c.track("sax")[-1].pitch)
sys.exit(c.finish())
```

`general()` checks what holds for any composed piece: `events.json` is what the score writes now; the score built
twice gives the same events; no playability errors by each instrument's own rules (ranges, articulations,
polyphony); the bar count and the length; the sections cover every bar once; a chord for every bar (if there is
harmony); `length_seconds` in `piece.toml` against the score (the report shows the number to type); every track
plays in the sections `plays` names and rests in the others; humanization is present and small.

Then the piece's own rules, each one line: `pitch_range`, `lowest`, `highest`, `loudest`, `softest`,
`one_at_a_time`, `polyphony`, `breath`, `changeover` (two tracks that are one player: the time to change sticks),
`keys`, `metre`, `tempi`, and `check(name, ok, value)` for anything else. `count(track, letter)`,
`mean_velocity(tracks, letter)` and `within(track, letter)` read the score by section: use them to write the
intended arc down (the last chorus louder than the first, the bridge thinner), as Lemon Street's check does.

## The instruments

* 99 instruments in 34 folders. `python music/vo.py instruments` lists them; ranges and polyphony are hard limits
  and the check uses each instrument's own `problems()`.
* **How to write for an instrument is in its folder's README** (`music/instruments/<folder>/README.md`;
  `vo instruments <id>` names the folder): its articulations and params, where its dynamics change colour, its
  weak registers, what its sound is made of, and a seat and stem for the mix. Read it before writing the part, and
  write around the weak spots it names; `music/REPORT.md` section 2 has the notes on the first 29.
* Articulations: `sustain`, `legato`, `staccato`, `marcato`, `pizzicato`, `tremolo`; struck things `hit`, `roll`,
  `choke`; and the instrument's own (`ghost`, `mute`, `bowed`, `swish`, `subtone`, `drone`, the choir's `aah` `ooh`
  `mmm`). Params (`vib`, `pedal`, `mallet`, `motor`, `string`, `ring`, `strum`, `tremolo`, `registration` ...) are
  the instrument's and go in as keywords: `part.add(..., string=4, ring=True)`.
* Drum kits and small percussion are key-mapped: `vo instruments drumkit` prints the keys.
* A player is a person: leave a wind player rests (`breath`), a drummer time to change sticks (`changeover`), and
  do not write two notes for an instrument that plays one.

## The mix

A piece with `mixer = "stream"` is mixed by the streaming mixer (`music/mix/stream_mix.py`; its README is
`music/mix/README.md`). The piece's `mix_config.json` is merged over `music/mix/stream_config.json`, key by key.

* **Profiles** (`"profile"`): `classical` (the default: no compressors, no limiter, one gain for the whole work so
  its loudest peak sits at -1 dBTP; the dynamics are the score's) and `game` (stem compressors, mono lows, a glue
  compressor, normalisation to `master.target_lufs`, a true-peak limiter: the mastering of a record). With a drum
  kit the game profile's -14 LUFS makes the limiter work hard: Lemon Street is mastered to -16.5.
* **Stems.** The defaults are an orchestra's (`synth`, `keys`, `choir`, `high`, `low`, `perc`), chosen by instrument
  id. A piece names its own with `s.part(..., stem="lead")` and lists them in the config's `"stems"`. **Every stem
  of your own needs an entry in `"stem_bus"`** (`gain`, `eq`, `comp`): without it the mix ends in a `KeyError`.
  Copy Lemon Street's.
* **Seats** (`"instruments"`: `gain`, `pan`, `width`, `send`, `stage`, `hpf` per instrument id; `track_rules` for
  one track). The defaults seat an orchestra in a hall; every gain is 0 dB. Every instrument is calibrated per note,
  so a four-note pad is as loud as a melody: **the balance is the piece's work**, set by measurement.
* **The room** (`"hall"`: `rt60`, `predelay`): 2.4 s by default; 1.1 s for a band in a studio.
* The mixer writes `mix_report.json` with its checks (loudness, true peak, clicks, sums). What it does not check is
  the piece's intent: loudness per section against the written dynamics, who leads where. Lemon Street's
  `analysis.py` measures that from the per-track shares; copy its method.

## The app

`python music/vo.py export <id> --app` (part of `build --app`) writes the piece into `app/public/data/`; it opens
at `?piece=<id>`. `visual.json` gives each track its name, family (the colour), number of players and a seat
override; an instrument's figure on the stage comes from its visual kind (`VISUAL_KIND` in
`music/export/app_export.py`: section, drums, piano, mallets ...), or `"visual"` on the track. Copy Lemon
Street's and edit. The format is `docs/formats/piece-v2.schema.json`.

## What the kit does not do

Written by hand, as phrases and hits: walking bass lines, drum patterns and fills, counter-melodies, voicings with
notes that are not in the symbol. The kit does not compose and does not balance: it places what is written, checks
it, and refuses what an instrument cannot play.

## What to check, and what to say

* The check step clean; `mix_report.json` clean; the app's exporter report clean.
* The mix against the intent: loudness per section, each track under the section's leader, the limiter's depth,
  the spectrum against the library's other pieces, the ending's decay.
* The README's "what an ear should check first" list: where to listen, in minutes and seconds, for what the
  numbers cannot say (whether the tune is a tune, whether the swing swings, whether a legato sounds played).

## Licences

Original pieces are our own code and output. Samples come only from the libraries pinned in `music/libraries.json`
(24; `vo libraries <id>` names the ones a piece needs: `docs/LIBRARIES.md`, `CREDITS.md`). Quotations of
public-domain melodies are fine, anything newer is not.
