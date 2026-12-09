# Beethoven, Symphony No. 5 in C minor, Op. 67

The first classic of the library, played from public-domain engravings by the performance engine
(`music/perform/`, which explains every rule named here). All four movements are built through to the app, in three
units: I, II, and III with IV as ONE unit (they are played attacca).

| Unit | | Bars | Length | Events |
|---|---|---|---|---|
| `mvt1` | I. Allegro con brio, half note = 108, exposition repeat taken | 626 (502 printed) | 6 min 15 s | 11,510 |
| `mvt2` | II. Andante con moto, eighth note = 92 (Più moto 116) | 247 and a pickup | 8 min 0 s | 7,709 |
| `mvt3-4` | III. Scherzo: Allegro, dotted half note = 96, attacca IV. Allegro, half note = 84 (Presto, whole note = 112); both repeats taken | 925 (822 in the file: 376 + 446) | 14 min 48 s (III 4 min 12 s) | 38,694 |

Seventeen tracks: `piccolo`, `flutes`, `oboes`, `clarinets`, `bassoons`, `contrabassoon`, `horns`, `trumpets`,
`alto_trombone`, `tenor_trombone`, `bass_trombone`, `timpani`, `violins1`, `violins2`, `violas`, `cellos`, `basses`
(flutes, oboes, clarinets, bassoons, horns and trumpets two players each; the piccolo, the contrabassoon and the
three trombones one player each). The piccolo, the contrabassoon and the trombones play only in the finale: in I,
II and the scherzo they are tacet. They are rendered and mixed in `mvt3-4` only; the exporter seats them in every
unit with a stream of silence, so the app shows the same orchestra throughout.

```powershell
python music/vo.py score beethoven-5       # units/<unit>/events.json from score.json + interpretation.json (seconds)
python music/vo.py check beethoven-5       # the reports' verdicts and the instruments' own problems()
python music/vo.py render beethoven-5      # dry tracks in music/out/beethoven-5/<unit>/tracks/
python music/pieces/beethoven-5/check.py --loudness      # rendered excerpts against the marked dynamics (minutes)
python music/vo.py mix beethoven-5         # the streaming mixer: music/out/beethoven-5/mix/<unit>/ (master, stems, shares)
python music/vo.py export beethoven-5 --app    # app/public/data/beethoven-5/ (music/export/stream_export.py)
pnpm --dir app dev                         # then http://localhost:5174/ (the library), or ?piece=beethoven-5&unit=0|1|2
python music/vo.py build beethoven-5 --app # all of the above in one go
```

## Movements III and IV (`mvt3-4`)

**Source.** Brandon Amaro's CC0 MuseScore edition (`source/SOURCE.md`), read by the MusicXML importer
(`music/perform/importers/musicxml.py`; `python music/perform/importers/musicxml.py beethoven-5` re-imports it).
Movements I and II stay on Mutopia: their events are byte for byte what they were.

**Is the importer right?** `compare_sources.py` writes `source_comparison.json`:

* The file also holds I and II. Read by the new importer and compared with the verified Mutopia import per part and
  player: 10,634 of 11,006 sounding notes identical in I, 6,748 of 7,010 in II (pitch, onset and length). Each of
  the 427 differences is listed with the source that is right where the harmony both share tells (Mutopia 75,
  MuseScore 36, cannot tell 316). They are differences between two editions: both play 626 and 248 bars, and all
  262 timpani notes of I agree.
* The first 65 bars of III against the note heads of the engraving's vector data (`source/vector_truth_p57-60.json`):
  986 staff-bars on 18 staves, 875 note heads, none differs.
* Every measure is as long as its time signature, but for four that the notation makes short: the pickup (file
  measure 751, one beat), the bar the trio's repeat sign splits (891: two beats, 892: one, both passes) and the
  trio's first ending (912: two beats). The finale's two endings are whole bars.

**The instruments of the finale.** `interpretation.json` (`parts`) is the one place that says which instrument
plays a part. The five parts the first two movements do not have:

| Part (track) | Instrument id | Sounding range in III-IV | The instrument's range | What it is |
|---|---|---|---|---|
| `piccolo` | `piccolo` | E5 - G7 (76 - 103) | D5 - C8 | ten recordings of VSCO 2 CE, one dynamic (`music/instruments/woodwinds`, v6) |
| `contrabassoon` | `contrabassoon` | C1 - G3 (24 - 55) | B flat 0 - B flat 3 | derived: the bassoon at half speed (neither library has one) |
| `alto_trombone` | `trombone_alto` | A flat 3 - F5 (56 - 77) | A2 - F5 | one player, derived from the tenor recordings (`music/instruments/trombones`) |
| `tenor_trombone` | `trombone_tenor` | C3 - A4 (48 - 69) | E2 - D5 | one player, the tenor recordings |
| `bass_trombone` | `trombone_bass` | F2 - C4 (41 - 60) | B flat 1 - G4 | one player, derived from the tenor recordings |

The import was written before these existed (with stand-ins and provisional ranges); on 2026-12-07 the parts were
pointed at the real ids, the stand-ins removed, and `vo score` and `vo check` pass with the instruments' own
`problems()`: 0 playability errors. Every part's range is in `units/mvt3-4/score_report.json`
(`parts.<id>.pitch_range`: score, events, instrument). Two listed exceptions: violin I reaches A6 in IV bar 313
(four notes, played an octave lower: the engine's violins end at G6), and 27 notes of the double basses below E1
are played an octave higher, as in I and II.

**The interpretation** (`interpretation.json`, `units.mvt3-4`; bars are the file's count per movement, see
`source/SOURCE.md` for how it differs from a printed edition):

* **Tempo**: Beethoven's metronome marks as the file prints them: dotted half = 96 (III), half = 84 (IV), dotted
  half = 96 for the scherzo's return inside the finale (IV bar 155, "Tempo I"), half = 84 again (bar 209), whole =
  112 for the Presto (bar 364). Measured from the onsets: within 0.16 % of every mark.
* **"poco ritard." and "a tempo"** (six times in III: bars 8, 18, 52, 246, 256, 268): down to 0.88 of the tempo
  over the word's dashes, then back to the tempo before it. `tempo_rules.poco_rit_to` is the one number.
* **"sempre più Allegro"** (IV bar 355): an accelerando over the nine bars into the Presto, from half = 84 to
  whole = 112 (168 to 448 quarter notes a minute).
* **Fermatas**: III bars 9, 19, 53 and 247: 3 x the written value and 0.3 s of air (1.38 s for the half notes,
  2.06 s for the dotted half of bar 19; twice a half note would be 0.9 s); III bar 257 is a hold over a rest
  (1.46 s of silence from the last note to the next); the last chord of the symphony (IV bar 446) is held 5 x its
  whole note, 2.68 s. Each measured within 0.001 s.
* **Repeats**: the trio's first part (III bars 142-161, endings 162 and 163) and the finale's exposition (IV bars
  2-84, endings 85-86 and 87) are played twice.
* **Errata**: four notes (item 3 of the choices below), each listed with its reason in the score report.
* **`^`** (1,770 notes with the repeats) is marcato: +4.5 dB and the marcato articulation where the instrument has
  one. Everything else by the rules of I and II; the two players of a wind staff are two source parts here, so
  nothing is a2 by rule.

**Choices for the owner.**

1. The file's "(optional) D.S. al Fine" at III bar 238 is **not taken**: scherzo, trio, scherzo once (ABA'), as
   most scores print it. Taking it would play scherzo and trio twice (ABABA', Beethoven's earlier plan); the
   importer does not follow jumps, and the file's segno and Fine stand in the same bar, so the jump would need to
   be worked out by hand.
2. In movement II the MuseScore edition gives the second clarinet and second bassoon rests where our events play
   a2 (37 notes in bars 22, 28, 71, 107-113, 184, 229). Movement II is unchanged; say if the second players should
   rest there.
3. Two places of the file are corrected by errata (owner's decision, 2026-12-07), on the evidence of the parts
   around them; no second edition has confirmed them. IV bar 43, flute 1: B sharp 5 is played as C sharp 6, which
   oboe and bassoon have in the same figure (both passes of the repeat). III bar 258, violin I: the grace notes
   B sharp 3 and C4 are played as B3 and D4, the notes of violas, cellos and violin II, as in the three bars that
   follow. Deleting an erratum in `interpretation.json` plays that note as the file has it. The rest of the list to
   proofread is in `source_comparison.json`.

## The mix and the app

The streaming mixer (`music/mix/stream_mix.py`), classical profile: no compressor, no limiter, ONE gain for the whole
symphony, the default concert hall and seating (the five instruments of the finale are seated in `mix_config.json`).
Measured on 2026-12-07 (`mix_report.json`, `mix_loudness_*.png`, `mix_spectrogram_*.png`):

| | I. Allegro con brio | II. Andante con moto | III. Scherzo - IV. Allegro |
|---|---|---|---|
| length with the hall's tail | 387.3 s | 492.5 s | 900.5 s |
| integrated loudness | -17.7 LUFS | -19.2 LUFS | -15.5 LUFS |
| true peak | -3.60 dBTP | -3.95 dBTP | -1.00 dBTP |
| loudest 3 s | -14.0 LUFS | -14.3 LUFS | -12.3 LUFS |
| stems (LUFS): woodwinds / brass / timpani / strings | -23.5 / -24.9 / -25.0 / -20.4 | -27.0 / -23.6 / -26.5 / -20.9 | -22.5 / -20.2 / -24.9 / -18.9 |

The work is -16.4 LUFS; 50 of 50 mixer checks pass; 161 s for 1780 s of music (11.1x real time, 1.9 GB peak with
17 tracks of 15 minutes). The one gain is set by the finale, the loudest movement: with I and II alone (2026-12-06)
they sat 2.5 dB higher (-15.2 and -16.8 LUFS); their balance within is the same.

**Balance.** The performance engine gives every part the same loudness for the same marked dynamic. With every
gain at 0 dB each pair of woodwinds measured 3 to 5 dB above each string section over movement I, and the woodwinds
stem 2.3 dB above the strings stem. `mix_config.json` lowers the woodwinds (the piccolo and contrabassoon too) by
5 dB, which puts the strings about 3 dB above the woodwinds; the trombones are at 0 dB like the horns and trumpets.
That is a reasoned starting point, not a balance anyone has heard.

**The violas against the violins.** In the first mix of the finale the violas were the loudest single track,
4.8 dB above the first violins. Two causes, found by measurement:
* An engine fault, fixed: the violins' short-stroke samples cannot play loud (a fast run at their loudest reads -18
  to -21 LUFS, the violas' -12 to -14.5), so every loud short note of the violins fell behind. Such strokes are now
  played marcato (`music/perform/README.md`): over movement I the violins gained 1.1 dB against the other strings
  (violas - violins I: 2.2 dB before, 1.0 dB now).
* The writing, not changed: in the finale the violas play 88 % of the time against the first violins' 69 %, with
  1.37 notes at once against 1.14 (the exposition), and every note of a part is given the full loudness of its
  mark. They remain 4.5 dB above the first violins and 2.6 dB above the seconds over III-IV (track loudness:
  violas -23.1, violins I -27.6, violins II -25.7, cellos -26.4, basses -26.9 LUFS). Whether that is too much is
  for an ear to say; `"violas": {"gain": -2.0}` under `instruments` in `mix_config.json` is where to change it.

**The app's data** (`stream_export.py`, `app_export_report.json`): 17 tracks, 57,913 notes, three units; per unit
and track an Ogg Opus file (96 kbps) and the same packets as a stream; 285 of 285 checks pass (the shares sum to the
master at -114 dB or better as written, every Opus stream is exactly its unit and decodes aligned with its share and
with its level and spectrum, within 0.08 to 0.27 dB; the decoded tracks sum to the master in level and spectrum,
within 0.20 dB, and in waveform at -22 dB, which is codec noise; the tacet tracks decode to silence). 259 MiB
of streams, and nothing else of the audio in the app's data (264 MiB in all): the Ogg files the packets come from
stay in `music/out/beethoven-5/app_export/ogg/` as the decode check's reference. III-IV have eleven named sections
(scherzo, trio, the pizzicato return, the bridge, the finale's exposition twice, development, the scherzo's ghost,
recapitulation, coda, Presto) and show C minor and C major as they sound. In the app the symphony is one card of the library with three chapters; it opens in the Concert Hall.
The library calls the three units "3 movements" (III and IV are one chapter).

**In the app, III-IV** (`pnpm --dir app perf --piece beethoven-5 --unit 2 --storm 60`, headless Chrome, dev server,
2026-12-07): 360 fps (1 % low 343), audio/visual drift p95 0.34 ms, 0 stalls; 133 seeks in 60 s with 0 glitches,
seek to sound 72 ms median (95 ms max); page memory 209 MB peak while playing, 203 MB in the storm. The streamed
decode matches ffmpeg's decode of the `.ogg` at offset 0 on the three tracks checked (piccolo, alto trombone,
basses; `pnpm --dir app decodecheck --piece beethoven-5 --unit 2`), and a tacet track of movement I is accepted as
silence (`--unit 0 --tracks alto_trombone`).

## Files

| | |
|---|---|
| `mix_config.json` | what differs from the mixer's defaults: classical profile, the stems, the woodwinds' 5 dB |
| `visual.json` | names, families, players and seats for the app |
| `mix_report.json`, `mix_*.png`, `app_export_report.json` | the mixer's and the exporter's numbers |
| `source/` | Mutopia 941 and 1437 with their MIDI files, the MuseScore edition's `.mxl`, all unmodified; `SOURCE.md` (licence, URLs, sha256, known issues) |
| `import.json` | which staff or source part is which part; the octaves the notation does not carry (double basses; horns in C basso in II); for `mvt3-4` the measures, the movements and the two source parts of each wind pair |
| `units/<unit>/score.json` | the imported score (exact quarter notes; re-importing I and II needs LilyPond, III-IV only Python) |
| `units/<unit>/import_report.json` | I, II: the note match against LilyPond's MIDI and Mutopia's MIDI. III-IV: measures, repeats, jumps not taken, tempo marks, fermatas, per part ranges, transposition changes and counts |
| `compare_sources.py`, `source_comparison.json` | the two editions of I and II note by note, III against the vector data, the places to proofread |
| `interpretation.json` | the instrument of every part (and the ids still to come), Beethoven's tempi, the fermatas, errata, the choices for the owner |
| `units/<unit>/score_report.json` | every decision of the interpretation and its checks |
| `check_report.json`, `loudness_report.json` | the check step's numbers |
| `units/<unit>/events.json`, `performance.json` | git-ignored; `vo score` rebuilds them byte for byte |

## The interpretation in short

* **Tempo**: Beethoven's metronome marks, not the edition's MIDI tempi (96 and 62). The oboe's cadenza (I, bar 268)
  is quarter = 56, our choice; the bar after it returns to tempo although the print writes no "Tempo I".
* **Fermatas**: held by everyone, 2 x the written note and 0.25 s of air; the six holds of the motto (bars 2, 5,
  249, 252, 479, 482) 3 x and 0.35 s. In bars 21 and 268 one instrument holds while the others have a short chord
  and a rest under the sign: the chord stays short.
* **The repeat** of the exposition is played (bars 1-124 twice).
* **Winds**: the two players of each staff from the notation: two voices, a chord (one note each) or a single line
  (a2).
* **Strings**: unslurred notes under 0.25 s are short strokes (the spiccato samples), which is nearly every
  eighth of the first movement; slurs are legato; four-note chords are broken.
* **Dynamics**: by loudness, the same for every instrument; entries without a mark take the level of the
  ensemble.

## What an ear should check first

Nobody has heard this. The numbers say the notes, the tempi, the holds and the loudness of each dynamic are as
intended; they cannot say whether it sounds like Beethoven.

1. **Bars 1-5 of I** (0.5 s to 7 s): the motto. The three eighths as short strokes, the holds of 1.67 s, the
   0.35 s of air before the next entry. Too short, too long, too dry?
2. **Bars 6-21 of I**: the p eighths passed between the strings: are the short strokes too light?
3. **Bar 268 of I** (about 3 min 50 s): the tutti chord, the oboe's hold, the Adagio cadenza (11 s), the return.
4. **Bars 59-62 of I**: the horn call, two horns ff a2.
5. **The opening of II**: violas and cellos, p dolce, slurred; the basses pizzicato.
6. **II, bars 29-37 and 78-86**: the C major fanfares, ff, with sforzandi the instruments cannot fully give (they
   are already near their loudest).
7. **The timpani everywhere above f**: they cannot reach ff (1.2 dB above the reference is their top).

Movements III and IV cannot be heard at all yet (no render). When they can:

8. **III, bars 1-20**: cellos and basses pp, the "poco ritard." into each hold (0.88 of the tempo), holds of 1.4 s.
9. **III, from bar 20**: the horns' ff call at dotted half = 96, then the trio's fugato (bar 142) in cellos and
   basses: eighth notes 0.10 s apart, played as short strokes.
10. **III bar 327 to IV bar 1**: the timpani's pp C under the held A flat, the crescendo, the join into the finale
    (the reason for one unit).
11. **IV bars 355-364**: the accelerando into the Presto, and whether whole note = 112 is playable by these samples.

The full list of what could not be judged: `music/perform/README.md`, last section.
