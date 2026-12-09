# The performance engine (`music/perform/`)

Turns an engraved score into the engine's `NoteEvent`s with a musical interpretation. An original piece is written
as events directly (`music/compose/`); a classic or an imported piece arrives as notation, and notation leaves most
of the playing open. This package reads the notation and makes those choices, each one a setting, each one reported.

```
edition (LilyPond files) ──importers/lilypond.py──▶ units/<unit>/score.json       what the page says (exact)
edition (MusicXML file)  ──importers/musicxml.py──▶ units/<unit>/score.json
score.json + interpretation.json ──interpret.py──▶ units/<unit>/events.json       what is played (seconds)
                                                   units/<unit>/performance.json  which score notes each event sounds
                                                   units/<unit>/score_report.json every decision, and the checks
```

Nobody can hear the result. Everything below is verified by measurement; what only an ear can judge is listed at
the end.

## Commands

```powershell
python music/vo.py score beethoven-5            # interpret every unit (needs neither LilyPond nor the libraries)
python music/vo.py check beethoven-5            # verdicts of the reports + the instruments' own problems()
python music/pieces/beethoven-5/check.py --loudness   # render excerpts: loudness against the marked dynamics
python music/vo.py test perform                 # this package's tests (also part of: vo test engine)
python music/vo.py render beethoven-5           # one dry WAV per track and unit in music/out/beethoven-5/<unit>/
python music/perform/importers/lilypond.py beethoven-5     # re-import the LilyPond units (needs LilyPond)
python music/perform/importers/musicxml.py beethoven-5     # re-import the MusicXML units (Python only)
python music/pieces/beethoven-5/compare_sources.py         # two editions note by note; the places to proofread
python music/perform/instruments.py --update    # after an instrument changed its ranges (needs the libraries)
python music/perform/response.py --update       # after an instrument changed how it speaks (needs the libraries)
```

## A piece that is played from notation

```
music/pieces/<id>/
  piece.toml            kind = "classic", [[units]] (movements), [[credits]], steps
  source/               the edition's files, unmodified, with SOURCE.md (URLs, licence, sha256)
  import.json           how the files are read: staff or source part -> part, octaves the notation does not
                        carry; per unit the importer ("lilypond" by default, or "musicxml")
  interpretation.json   how it is played: instrument per part, tempi, fermatas, errata, any setting below
  score.py              three lines: perform.piece.write_units(HERE)
  check.py
  units/<unit>/score.json, import_report.json, score_report.json      committed
  units/<unit>/events.json, performance.json                          git-ignored: `vo score` rebuilds them
```

`events.json` is not committed because it is derived: the same score and settings give the same bytes (the tests
compare its sha256 with `score_report.json`).

## The score (`score.py`)

One representation for every importer. Positions are exact quarter notes (`Fraction`) from the start of the unit.

| | |
|---|---|
| `Note` | `id`, `voice`, `onset`, `duration`, `written` (step, alteration, octave, MIDI), `sounding` (MIDI), `grace` (negative offset of a grace note from its beat), `bar`, `source_bar`, `rep` (pass of a repeat), `tie_to` / `tie_from`, `articulations`, `tremolo` (stroke value), `dynamic`, `texts`, `chord` |
| `Part` | `id`, `staff`, `players`, `transposition`, `transposition_changes` (horns changing crooks, a clarinet in B flat becoming one in C), `octave_shift`, `keys` (the staff's written key signatures), `voices`, `notes`, `marks` (dynamics, texts, signs on rests), `spanners` (slurs, hairpins, text crescendi, trill lines) |
| `Bar` | `number` (in the unit, as played), `source_bar` (the printed number), `rep` (pass of a repeat), `movement` (when a unit holds several), `start`, `length`, `time` |
| `Score` | `bars`, `movements` (id, title, start: a unit of two movements played attacca), `tempo_marks`, `tempo_texts` (with `until` where a word's dashes end), `rehearsal_marks`, `fermatas` (signs that overlap are one hold), `repeats`, `unnotated`, `parts` |
| ids | LilyPond: `part:file:line:column` of the note in the source. MusicXML: `part:sourcePart:fileMeasure:index`. `/pN` for the N-th pass of a repeat. Stable while the source is; an event's key adds `~k` (the k-th stroke of a written-out tremolo), `~tk` (trill) or `@2` (the second player) |

`written` is what the page shows; `sounding` has the staff's transposition and the instrument's octave applied
(double basses, horns in C basso). `Part.chains()` merges ties into sounding notes.

## The LilyPond importer (`importers/lilypond.py`)

LilyPond is the parser: the source is compiled (after `convert-ly`, never edited) with a Scheme listener
(`importers/ly/vo-listener.ly`) that logs every event with exact moments, written and sounding pitch, and
LilyPond's own resolution of ties, slurs and hairpins. Proof: every import is checked against MIDI (below).

* **LilyPond is needed only to import.** It is looked for in `--lilypond`, the environment variable `VO_LILYPOND`,
  `music/vendor/lilypond-*/bin/`, then the PATH. When it is missing the importer stops with what it tried, the
  pinned version (2.24.4), the download URL and its sha256. Everything else runs from the committed `score.json`.
* **Verified at import** (`units/<unit>/import_report.json`): the score against LilyPond's MIDI of the same
  compile, folded and unfolded, and against the edition's published MIDI. Every difference falls in a named class
  (`verify.py`); `unexplained` must be 0.
* **Repeats** are unfolded by LilyPond (`\unfoldRepeats`), so ties and slurs across the repeat are LilyPond's.
  `import.json` says `"repeats": "unfold"`; changing that needs a re-import.
* The drivers assume the layout of Mutopia's Beethoven files (a `struktur` voice with marks and the cadenza
  switch). Another edition may need other substitutions in `make_drivers`.

## The MusicXML importer (`importers/musicxml.py`)

A partwise MusicXML file (`.mxl` or `.musicxml`), read with the standard library alone (`zipfile`,
`xml.etree.ElementTree`): no music21, no new package. The file is data. It is parsed, never run; a document that
declares its own entities is refused; the archive member is read in memory (at most 400 MB) and nothing is unpacked.

* **Read**: notes, rests, chords, voices (`backup` / `forward`), ties, slurs, articulations, stem tremolo, trills
  and their wavy lines, grace notes, fermatas on notes and on rests, dynamics, hairpins, words with their dashes
  (cresc., poco ritard.), metronome marks and `<sound tempo>`, key, time and clef changes, the transposition and
  every change of it inside a part, repeat barlines and their endings.
* **Repeats are unfolded here** (the file is folded): measures are laid out in the order they are played, a measure
  played twice gives each note twice (`/p1`, `/p2`), and ties, slurs, hairpins and dashes are followed in playing
  order, so they cross a repeat sign correctly. **Jumps (D.S., D.C.) are not taken**: they are listed.
* **Two source parts make one part** (`"from": ["P2", "P3"]`, `players: 2`): each is a voice, "1" and "2", which is
  how the interpreter knows the two players of a wind staff. Nothing is a2 by rule then: each player has his line.
* **A unit of several movements** (`"movements": [{id, title, first}]`): bar numbers restart in the file, so a bar
  is named by movement and number ("IV bar 13, pass 2 (unit bar 137)") and the interpretation's entries say
  `"movement": "IV"`.
* **Measure lengths are checked**: every measure whose notes do not fill its time signature is listed
  (`import_report.json`: `measures.irregular`), with the pass in which it was played. A pickup, the two halves of a
  bar split by a repeat sign and a short ending are the legitimate ones.
* **Not understood** is counted by kind, never dropped silently (`not_understood`: an unknown notation, a
  direction such as a pedal mark, a note without pitch). Lyrics, harmony symbols and figured bass are skipped. Cue
  notes, hidden notes and parts on two staves (piano) get no special treatment yet: the Beethoven file has none
  (checked: no cue note, no hidden pitched note, one staff per part).
* **MuseScore's habits** (Studio 4.7.3) that the importer knows: the `<attributes>` at every section start restate
  the part's first transposition whatever instrument plays (ignored after measure 1; only a block holding nothing
  but `<transpose>`, or an instrument change, changes it); a change to an instrument in C writes no `<transpose>`;
  dynamic letters inside words are SMuFL glyphs ("più" + U+E522); a stem tremolo under a hidden tuplet scales the
  stroke value (six strokes to a half note).
* **Proof** (`verify.compare_scores`, `judge`, the piece's `compare_sources.py`): the same music from two editions,
  compared per part and player by pitch, onset and length; each difference is judged by the harmony both sources
  share at that moment. Numbers below. `verify.doubling_outliers`, `odd_spellings` and `alone_without` list places
  to proofread in a score that has no second source.

## The interpretation

Settings live in `settings.py` (defaults) and the piece's `interpretation.json` (deep-merged over them).

**Time** (`timing.py`)
* **Tempo**: the piece's list of metronome marks by printed bar (and movement). Every tempo text of the score must
  be answered: by an entry at its bar that names it, or by a rule. `Tempo I`: the opening tempo. `a tempo`: the
  tempo before the ritardando it ends. `rit.`, `rall.`, `accel.`: a ramp to `tempo_rules.rit_to` (0.8) or
  `accel_to` (1.2) x the tempo; with "poco", `poco_rit_to` (0.88). The ramp runs over the word's dashes when it has
  them, else to the next entry. An entry with `"ramp": true` is itself the start of a ramp into the next entry's
  tempo ("sempre più Allegro" into the Presto). Anything else is listed as unhandled and the unit is not ok. Every
  ramp is listed (`time.ritardandi`).
* **Fermatas** are in the time map, so every part holds: the held value lasts `fermata.factor` (2) times its
  written length, then `fermata.pause_s` (0.25 s) of air; both adjustable per fermata (`units.<u>.fermatas`). When
  the parts carry the sign on values of different length (I, bar 21: violin I a half note, everyone else a quarter
  rest) only the span they share is stretched, so the short chord before it stays short. Signs that overlap are one
  hold, ending where the first of them ends (III, bar 9: half notes under the sign in some parts, a dotted half
  rest in others). A hold over rests alone stretches the rest every part shares. A note that sounds through the
  hold is held even when its own voice does not repeat the sign.
* **Spans nobody notates** (the source's padding after the oboe cadenza) take no time.
* A bar of irregular length (the cadenza) becomes its own signature in the `MetreMap`.

**Parts**
* **Two players on one staff** (`players: 2`): the two voices of a split are player 1 and 2, a chord is one note
  each, a single line outside a split is a2. Woodwinds play a2 as two events (the engine gives each player his own
  take); brass as one event with `params.players = 2` (their section model), and a unison written in two voices is
  merged into one such event.
* **Chords beyond the section's polyphony** (strings): the low notes sound `chords.break_s` (0.07 s) before the
  beat, the top two on it. A chord that cannot be broken (a tremolo across two divisi voices) drops a note that
  has its octave above it, and says so.
* **pizz.** holds until **arco**. **Errata** correct the source (a tie the encoding lost, a misplaced sign, a wrong
  octave) with a reason each; the score file is not touched.
* **Range**: nothing is moved silently. A note outside the instrument's range is an error in the report unless the
  part's settings say what to do (`below_range: "octave_up"`, `above_range: "octave_down"`), and then every moved
  note is listed. Each part's range is in the report (`pitch_range`: score, events, instrument).
* **An instrument that does not exist yet**: the part names the id it will have and a stand-in
  (`"until_available": {"like": "flute", "range": [74, 108], "max_polyphony": 1, "why": ...}`). The events carry
  the id to come; velocities, the short-stroke limit and the articulations are the stand-in's; the range and the
  polyphony are the provisional ones. The report marks the part `available: false`, lists it under
  `not_available_yet`, and counts its errors apart (`playability_errors_of_missing_instruments`), so the rest of the
  unit is judged as usual. The day the id is registered the stand-in is no longer used: delete the entry. An
  unknown instrument without a stand-in is an error.

**Articulation**
* **Slurs** are legato: no new attack, each note ends exactly where the next begins. Other notes sound for
  `articulation.gate` (88 %) of their length, the silence after them at most `max_gap_s` (0.12 s). Staccato 50 %,
  tenuto and fermata notes their full length, a staccato dot under a slur 60 %.
* **Short notes take the short stroke.** Soft sustain samples bloom too slowly: an unslurred eighth at half note =
  108 lasts 0.12 s, and with the violins' sustain samples at p it comes out 15 dB under the mark (cellos 13 dB,
  measured). `response.py` measures this for every instrument (`response.json`); an unslurred note that sounds for
  less than the instrument's measured limit, and at most `short_max_s` (0.25 s), is played `staccato`; a longer
  one keeps its sustain and is raised by the measured shortfall (at most `short_boost_max_db`, 6 dB). The first
  note of a slur always keeps its sustain, so the next note has something to be slurred from.
* **A loud short stroke is played marcato where the short samples end.** The violins' spiccato tops out 3.5 dB
  under ff (a run of them at velocity 127 reads -18 to -21 LUFS; the violas' reads -12 to -14.5), so in loud fast
  passages the violins fell 4 to 7 dB behind the violas: in the finale the violas were the loudest track of the
  mix. A short stroke whose short samples stay more than `dynamics.marcato_above_db` (1 dB) under its level even at
  their loudest is played `marcato` when the instrument has one and it comes closer, on the string, as a player
  does at that dynamic. `response.py` measures where a run of short marcato notes lands (`marcato_offset_db`;
  violins -1.1 dB) and the level is corrected by it. The report counts them (`loud_short_strokes_played_marcato`).
  Instruments whose short samples reach the level (violas, cellos, the woodwinds) are not touched.
* **Stem tremolo** slower than `tremolo.measured_max_hz` (14 strokes a second at the tempo) is written out as
  strokes; faster, strings play `tremolo` and the timpani a `roll`. A tie into or out of the strokes is honoured.
* **Trills** are written out at `trill.rate_hz` (11 notes a second) between the note and the next step of the
  staff's key above it, beginning and ending on the main note, as one legato line. Timpani trills are rolls.
* **Grace notes** sound before the beat: at most `grace.max_s` (0.09 s) each and at most half of the note before,
  which gives up that time.
* **Accent** `>` +3 dB, **marcato** `^` +4.5 dB (and the `marcato` articulation where the instrument has one).

**Dynamics** (`dynamics.py`)
* A mark is a level in dB relative to the engine's reference loudness (`levels_db`: pp -14.5, p -11, mp -8, mf -5,
  f -1, ff +3). The velocity is chosen by loudness, through a monotonic inverse of the measured tables
  (`music/tools/dynamic_tables.json`, from `music/tools/dynamic_tables.py`): registers interpolated in pitch, each
  curve made non-decreasing by isotonic regression, the lowest velocity that reaches the level. So p is the same
  loudness on a flute and on the violins. Outside what the instrument can do, the velocity is clamped and the
  shortfall counted in the report.
* **Hairpins and cresc. / dim.** are ramps in dB: to the next mark in their direction when one follows, else one
  step (`hairpin_step_db` 3, `text_step_db` 4). The words run on to that mark even past their dashes. On a held
  note the ramp is the note's expression curve; on a run it is rising velocities.
* **sf, sfz, fz** add to the current level (`accent_db`); on a held note the level is held 0.10 s (the attack
  speaks) and falls back over 0.18 s. **fp** attacks at f and continues p.
* **"più f", "sempre più p", "p dolce", "ff sempre"** are read; "dolce" alone changes nothing.
* **An entry without a mark takes the ensemble's level** (`dynamics.entry`): old editions do not repeat the
  dynamic for a part that comes back in, so its last mark may be an ff from fifty bars ago while everyone else
  plays p. After 8 qn of rest with no mark of its own, a part takes the median level of the other sounding parts
  when that is more than 3 dB away. Every case is listed.

**Humanize**: seeded per unit and part (`seed`). Onsets wander by `humanize.timing_ms` (6 ms, at most 8 % of the
gap to the previous onset), levels by 0.5 dB; chords, the two players and slurred lines stay together, and a note
never runs into an onset it ended before.

## What the report says (`units/<unit>/score_report.json`)

Per part: counts (events, strokes written out, legato, staccato, pizzicato, a2, unisons merged, chords broken,
grace notes, expression curves), `substitutions` (an articulation the instrument lacks or cannot play there),
`listed` (octave moves, notes omitted, levels taken from the ensemble, trills), `errors` (range, polyphony),
`dynamics_clamped`, every ramp's target, texts not interpreted. Per unit: the tempo map, every fermata, errata,
and the checks:

* `score_vs_source_midi`: the imported score against the edition's MIDI (`verify.py`).
* `events_vs_score`: every sounding note of the score (after errata) is covered by events with its pitch, onset
  and length in score time; omissions are listed by rule.
* `tempo`: the tempo measured from the events' onsets, per tempo mark.
* `fermatas`: how long the held notes sound, and the silence after them.

## Beethoven 5, movements I and II: the numbers

| | I Allegro con brio | II Andante con moto |
|---|---|---|
| Score notes / sounding notes (ties merged) | 12,216 / 10,819 (exposition repeat unfolded) | 7,026 / 6,807 |
| Source MIDI notes matched (onset tick and pitch) | 10,135 of 10,135 | 6,619 of 6,619 |
| ... durations | 10,134 equal, 1 explained (bar 306: a unison ended by the shorter voice, the source's `\~` typo) | 6,595 equal, 14 grace notes re-timed by the MIDI, 10 explained (notes around grace groups) |
| Score notes that MIDI cannot hold (two players in unison) | 687 | 188 |
| Sounding notes in the events | 10,819 of 10,819 | 6,806, and 1 omitted on purpose (below) |
| Events | 11,510 | 7,709 |
| Length | 6 min 15 s | 8 min 0 s |
| Playability errors (engine's check; instruments' own `problems()`) | 0; clean | 0; clean |
| Tempo from the onsets | half = 108.00, 108.01 (repeat), 108.00 (after the cadenza); cadenza quarter = 55.96 against 56: worst 0.08 % | eighth = 92.00, Più moto 116.00, Tempo I 92.00: worst 0.00 % |
| Fermatas | 15 of 15: every hold within 0.001 s of factor x written | 1 of 1 |

The justified list (all in the score reports):

* **Double basses below E1**: 2 notes in I, 17 in II (down to C1) are played an octave higher. Beethoven writes for
  a bass with a low C; the engine's basses end at E1.
* **II, bar 191, violas**: divisi, an E flat above a three-note chord: four notes, the section plays three. The
  chord's low E flat is omitted (its octave sounds in the upper viola voice). The one note of the score that is not played.
* **Four-note chords** (violins: 12 in I, 2 in II) are broken, all notes sound.
* **Errata**: I bar 306 (bassoon 1, a tie written as `\~`), I bar 490 (cellos, a tie LilyPond could not make across
  voices), I bar 254 (violin II, a "pizz." on a tied note with no "arco" after it: ignored), II bar 215 (timpani C4
  for C3).
* **Timpani cannot reach ff**: their loudest stroke is 1.2 dB above the reference, ff asks for 3 dB (232 of 340
  events in I are short by up to 2.9 dB). An instrument limit (the measurement of the dynamic tables saw it too),
  not hidden by the interpreter.
* **Levels taken from the ensemble**: 30 entries in I, 6 in II (for example the oboes at bar 84, whose last mark was ff
  while eight other parts play p).

Loudness against the marked dynamics, on rendered excerpts (`music/pieces/beethoven-5/loudness_report.json`):
167 windows of 3 s in which one part plays at a steady marked dynamic, each rendered alone through its instrument
(`core.registry.create(id).render`) and measured (integrated LUFS).

| | |
|---|---|
| Rank correlation (Spearman) of marked level and measured loudness, all parts | **0.90** |
| Per part, the ten whose excerpts span pp to ff | bassoons 0.98, oboes 0.98, violins I 0.97, horns 0.95, flutes 0.93, cellos 0.93, violas 0.93, clarinets 0.92, basses 0.89, violins II 0.86 |
| Trumpets, timpani (they play only f and ff here, 4 dB apart) | 0.87 and 0.55; their ff excerpts are louder than their f excerpts on average (trumpets by 4.1 dB, timpani by 2.0 dB) |
| Mean loudness per mark over the parts (the target of a held note in brackets) | pp -35.9 (-34.5), p -32.2 (-31), f -20.8 (-21), ff -17.7 (-17) LUFS |
| Spread between the parts at one mark | pp 5.6, p 6.1, f 6.1, ff 5.5 dB |

The weak spots, as measured: the **timpani** (rank correlation 0.55: their top is 1.2 dB above the reference, so
ff is barely above f and the texture of a window decides); the **basses' pp**, which is no softer than their p
(-34.1 against -34.6 LUFS: pizzicato and short strokes cannot go below the table's lowest velocity); the spread of
about 6 dB between parts at one mark, half of which is two players against one (+3 dB) and sparse against dense
writing. Before the short-stroke rule the spread at pp was 10.4 dB and strings played p eighths 8 to 18 dB too soft.

## Beethoven 5, movements III and IV (one unit, from MusicXML): the numbers

| | III. Scherzo: Allegro and IV. Allegro, attacca |
|---|---|
| Measures in the file / bars played | 822 (376 + 446) / 925: the trio's first part and the finale's exposition twice |
| Measures not as long as their time signature | 4, all by notation: the pickup; the bar the trio's repeat splits (two beats + one); the trio's first ending (two beats) |
| Score notes / sounding notes (ties merged) | 34,408 / 33,074, in 17 parts from 23 source parts |
| The first 65 bars of III against the engraving's vector data | 986 staff-bars, 875 note heads: 0 differ |
| Sounding notes in the events | 33,074 of 33,074; none omitted |
| Events | 38,694 |
| Length | 14 min 48 s (the finale begins at 4 min 13 s) |
| Playability errors | 0 in the 13 parts whose instruments exist (and the instruments' own `problems()`: clean); 0 against the provisional ranges of the 4 that do not |
| Tempo from the onsets, 11 stretches | dotted half = 96 (III), half = 84, dotted half = 96 (IV bar 155), half = 84, whole = 112 (Presto): worst 0.16 % |
| Ritardandi | 6 x "poco ritard." in III (288 to 253 quarter notes a minute over 4 to 6 quarter notes, then a tempo); 1 accelerando (IV bars 355-364, 168 to 448) |
| Fermatas | 6 of 6 within 0.001 s: III bars 9, 19, 53, 247 (3 x), 257 (over a rest), IV bar 446 (5 x) |

The importer on I and II of the same file, against the verified Mutopia import (`source_comparison.json`):

| | I | II |
|---|---|---|
| Sounding notes compared | 11,006 | 7,010 |
| Identical in pitch, onset and length | 10,634 (96.6 %) | 6,748 (96.3 %) |
| Differences listed: pitch / length / only Mutopia / only MuseScore / other player | 90 / 18 / 140 / 16 / 0 | 79 / 20 / 58 / 2 / 4 |
| Right by the shared harmony: Mutopia / MuseScore / cannot tell | 62 / 26 / 176 | 13 / 10 / 140 |

The differences are the editions'. 122 of the 140 notes only Mutopia has in I are the double basses of bars 22-82,
which the MuseScore edition leaves out; the timpani of I agree in all 262 notes; the three errata we apply to the
Mutopia files are confirmed by the other edition. Wrong pitches are about as frequent in one edition as in the
other (32 and 33 of 18,016 by the harmony), so III and IV, which have no second source, should be expected to
hold some 0.2 to 0.5 % wrong notes. Two places were found by their spelling (IV bar 43 flute 1; III bar 258
violin I) and are corrected by errata.

The justified list for III and IV (all in the score report):

* **Four instruments do not exist yet**: piccolo, contrabassoon, alto and bass trombone (3,016 of the events).
  Their velocities come from the flute's, the bassoon's and the trombones' tables.
* **Errata**: IV bar 43, flute 1, B sharp 5 played as C sharp 6 (oboe and bassoon have C sharp in the same figure;
  both passes); III bar 258, violin I, the grace notes B sharp 3 and C4 played as B3 and D4 (the notes of violas,
  cellos and violin II, as in bars 259-261). Four notes, on internal evidence: no second edition has confirmed them.
* **Violin I, IV bar 313**: A6, four notes, played an octave lower (the engine's violins end at G6).
* **Double basses below E1**: 27 notes an octave higher.
* **Four-note chords broken**: 90 (violins I 51, violins II 33, violas 6). **Unisons of the brass pairs merged**:
  horns 248, trumpets 141.
* **`^`** is read as marcato (1,770 notes with the repeats).
* **The loud end is out of reach more often than in I and II**: the timpani (1,001 of 1,512 events short of their
  mark, by up to 7.5 dB) and the short ff strokes of the violins. The finale is ff for long stretches and the
  spiccato samples do not go there (as first built: violins I 1,695 of 3,893 events short, violins II 2,639 of
  4,620, by up to 9.9 dB). Since 2026-12-07 such strokes are played marcato (violins I 1,267 of 2,108 short
  strokes, violins II 2,414 of 3,492); 435 and 231 events are still short by more than 1 dB, the accents above ff
  (worst 9.4 and 9.9 dB). An instrument limit, counted in `dynamics_clamped`, not hidden.
* **Sections and keys are named in `interpretation.json`** (`units.mvt3-4.sections`, `.keys`): the source has no
  rehearsal letters, and it never restores the three flats after the trio. Eleven sections (scherzo, trio, the
  scherzo's pizzicato return, the bridge; exposition twice, development, the scherzo's ghost, recapitulation,
  coda, Presto) and the keys C minor / C major as they sound. Any unit may name its sections and keys this way
  (`movement`, `bar`, `pass`); without them the rehearsal letters are the sections, as in I and II.
* **Levels taken from the ensemble**: 8 entries.
* **"dolce" / "dol."** (29 marks) changes nothing, as in I and II.
* Loudness against the marked dynamics has not been measured for this unit (`check.py --loudness` covers I and II).

## Tests (`test_perform.py`, 40)

`testdata/mini.ly` is twelve bars with one of everything (transposing staff with two players, slur, hairpin, sf,
fp on a tie, trill under a fermata, grace note, staccato, accent, tenuto, both kinds of stem tremolo, pizz./arco,
a four-note chord, cresc. with dashes, rit. and a tempo, a repeat). Its event log and MIDI are committed, so the
tests need no LilyPond; with LilyPond installed one test recompiles it and compares the log byte for byte. Four
tests need the sample libraries and are skipped without them: the instrument snapshot is current, the instruments
accept the events (the fixture's, and those of Beethoven's III-IV for every instrument that exists), and a held
note at pp / p / f / ff comes out within 2.5 dB of its mark on violins, oboe and horns.

`testdata/mini.musicxml` is hand-written, eight measures in two movements: a part used only for its tempo marks,
two clarinets in B flat that become one staff (and change to C and to an octave lower), a pickup, a repeat with two
endings and a tie across the sign, a triplet, a grace note, a trill line, both kinds of stem tremolo, hairpins,
"cresc." with dashes, "poco rit." and "a tempo", a fermata on notes of different length and on a rest, "più f" as
a glyph, pizz./arco, a four-note chord, a jump that is not taken. The tests read it plain and as `.mxl`, refuse a
document with entities, play it (tempo rules, the hold, the missing-instrument rule), and on the real file:
re-import III-IV and compare with the committed score, the measure lengths, the vector data, the comparison of the
two editions of I and II, and the two notes found by their spelling.

## Files

| | |
|---|---|
| `score.py` | the score representation, JSON form, key-aware upper neighbour |
| `importers/lilypond.py`, `importers/ly/`, `importers/smf.py` | the LilyPond importer, its listener, a small MIDI reader |
| `importers/musicxml.py` | the MusicXML importer (standard library only) |
| `verify.py` | note match of a score against MIDI files; two scores against each other, judged by harmony; places to proofread |
| `settings.py` | every setting with its default |
| `timing.py` | tempo and metre maps: tempi, fermatas, ramps, skips |
| `dynamics.py` | loudness model (inverse of the measured tables) and the dynamic line |
| `response.py`, `response.json` | how fast each instrument speaks (measured): short notes |
| `instruments.py`, `instruments.json` | a snapshot of every instrument's `describe()`, so interpreting needs no libraries |
| `interpret.py` | the interpreter |
| `checks.py`, `loudness.py` | note match, tempo and fermatas from the events; loudness of rendered excerpts |
| `piece.py` | a piece's score step: units, events, meta (Contract v2), reports |

## Not done here

* A MIDI importer. Jumps (D.S., D.C., coda) in MusicXML: listed, not followed.
* Turns and mordents are counted as not played. Cue notes and parts on two staves (piano) get no special
  treatment in the MusicXML importer.
* Rendering and mixing III and IV: four instruments are missing, and `music/render.py` stops at a track whose
  instrument it does not know.
* Proofreading III and IV against a second edition (`source_comparison.json`: `bars_to_proofread`).
* Mixing: balance between the sections, the hall, the seating. The events balance a marked dynamic across
  instruments in dry loudness; a real orchestra's proportions (a trumpet's f against a flute's) are the mixer's.
* The pizzicato curve borrows the staccato table without a measured offset of its own.
* **Brass pairs are quieter than their mark.** The engine's horns are a section of four and its trumpets of three,
  and the loudness tables measure that whole section. Beethoven has two of each: an a2 line (`players: 2`) is
  3 dB (horns) or 1.8 dB (trumpets) under the mark's loudness, a single player 6 dB or 4.8 dB. Measured on the
  excerpts: horns and trumpets at f are 4 to 6 dB below the woodwinds at f. The velocity, and with it the timbre,
  follows the marked dynamic; the missing level is a gain for the mixer (about +6 dB for the horns, +5 dB for the
  trumpets), or `parts.<id>.level_db` in the interpretation at the cost of a brighter tone than the mark.

## Could not be judged by ear

Everything about how it sounds. In particular:

1. **The tempi.** Beethoven's half note = 108 is fast; whether the engine's instruments keep their clarity there
   (the motto's eighths are 0.14 s apart) was measured only as loudness, not as articulation.
2. **The short stroke.** Unslurred notes under 0.25 s use the staccato samples (6,650 of the 11,510 events in I,
   1,725 of 7,709 in II). That is what
   the loudness measurements ask for, and what players do at this tempo, but whether the spiccato samples sound
   like an orchestra playing the motto, or like something lighter, needs an ear. `articulation.short_max_s` is the
   one number to change.
3. **The fermatas.** The motto's holds are 3 x the half note (1.67 s) with 0.35 s of air; all others 2 x with
   0.25 s. The cadenza's Adagio is quarter = 56 by our choice.
4. **The broken chords, the written-out strokes and the grace notes**: timing choices (0.07 s, 0.09 s).
5. **Whether pp is soft enough and ff loud enough**, and the 3 dB of the sforzandi.
6. **Levels taken from the ensemble**: plausible by rule; each of the 36 could be checked against a recording.
7. **Balance**, the hall and the mix: not part of this phase.

Movements III and IV have not even been rendered (four instruments are missing), so for them nothing at all has
been measured as sound: no loudness against the marks, no render time, no click check. Beyond the list above:

8. **Dotted half = 96** (a quarter note lasts 0.21 s) and **whole note = 112** in the Presto (a quarter note
   0.13 s): Beethoven's marks, and at the edge of what the short-stroke samples can articulate. 18,885 of the
   38,694 events are short strokes.
9. **"poco ritard."** as 0.88 of the tempo, and the holds of III at 3 x (1.4 s): numbers chosen by reasoning.
10. **The accelerando** into the Presto: linear in tempo over nine bars.
11. **The join** of III into IV: one unit so that tails cross it; whether the crescendo over the timpani's C
    arrives as it should depends on instruments and a mix that do not exist yet.
12. **The four stand-ins**: a piccolo placed by the flute's loudness tables will not sit where a real piccolo's
    would; the velocities must be re-derived when the instruments and their tables exist (`vo score` does it).
13. **The repeats and the D.S.**: both repeats taken, the optional D.S. not: a matter of taste and of length
    (taking the D.S. would add roughly two and a half minutes).
