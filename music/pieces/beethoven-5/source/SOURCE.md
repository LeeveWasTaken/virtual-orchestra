# Sources (public domain)

Movements I and II, as built so far, come from the Mutopia Project. They were typeset by Stelios Samelis and adapted to LilyPond 2.16.2
by Johannes Heinecke, engraved from the Breitkopf & Härtel complete edition (1862–1865). Each file's `\header`
says `license = "Public Domain"`, and the original Mutopia tagline reads "placed in the public domain by the
typesetter". No other score, MIDI or edition was used for them. Movements III and IV come from the MuseScore
edition described below, read by `music/perform/importers/musicxml.py` (unit `mvt3-4`). The file is data: it is
read with `zipfile` and `xml.etree`, a document that declares entities is refused, and nothing in it is run.

The `.ly` files are the zip contents, unmodified (LF, UTF-8, as shipped). The importer
(`music/perform/importers/lilypond.py`) copies them to `music/out/beethoven-5/import/` and upgrades the copies with
`convert-ly`. The `.mid` files are Mutopia's own MIDI renderings, which we use only to verify the import.

## Movement I: Allegro con brio (Mutopia 941)

| | |
|---|---|
| Piece page | https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=941 |
| LilyPond source | https://www.mutopiaproject.org/ftp/BeethovenLv/O67/Symphony5_1/Symphony5_1-lys.zip |
| MIDI | https://www.mutopiaproject.org/ftp/BeethovenLv/O67/Symphony5_1/Symphony5_1.mid |
| Mutopia id / footer | 941, `Mutopia-2017/11/05-941`, last updated 2017/March/11 |
| Edition | Breitkopf and Härtel (1862–1865) |
| Licence | Public Domain |
| sha256 (zip) | `a0165591776ac4f277ff4331b075774d739639726f26f162aad57761554abf80` |
| sha256 (mid) | `0ce1bca911ba8e6234fd2e474a9b6da4c968c5cfe85b0cccfe7e56505df52046` |
| Files | `Symphony5_1-lys/` (20 `.ly` files: the score `Symphony5_1.ly`, 12 instrument parts, `struktur.ly`, part books), `Symphony5_1.mid` |

## Movement II: Andante con moto (Mutopia 1437)

| | |
|---|---|
| Piece page | https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=1437 |
| LilyPond source | https://www.mutopiaproject.org/ftp/BeethovenLv/O67/Symphony5_2/Symphony5_2-lys.zip |
| MIDI | https://www.mutopiaproject.org/ftp/BeethovenLv/O67/Symphony5_2/Symphony5_2.mid |
| Mutopia id / footer | 1437, `Mutopia-2017/12/08-1437`, last updated 2017/March/11 |
| Edition | Breitkopf and Härtel (1862–1865) |
| Licence | Public Domain |
| sha256 (zip) | `3a6b1e8f71d108ec0880a175c105b639fca9b63bc85fc5ccbdaff259f776473e` |
| sha256 (mid) | `3f360acfb2e3c4608fb396d0b2ca82d06921ea9fc3946ece46294f24461d7bac` |

## The complete symphony: Brandon Amaro's MuseScore edition (for movements III and IV)

| | |
|---|---|
| Piece page | https://musescore.com/user/41033328/scores/7878515 ("Symphony No.5, Op.67", user "omega13a", profile name Brandon Amaro) |
| File | `musescore-7878515/symphony-no5-op67-ludwig-van-beethoven.mxl` (compressed MusicXML 4.0: `score.xml`, 25.0 MB unpacked), unmodified |
| Downloaded | 2026-12-06 by the owner, signed in to musescore.com (the page offers downloads only to signed-in users) |
| Written by | MuseScore Studio 4.7.3, encoding date 2026-06-28; the file's own `source` field names the page above |
| Licence | **CC0 1.0** as the page states it: "Creative Commons copyright waiver", linking to creativecommons.org/publicdomain/zero/1.0. The same edition is on IMSLP as #1043778, "Public Domain (dedicated)". The file's own `rights` field holds only "1808" |
| Edition | Brandon Amaro's own typeset; the edition he worked from is not named |
| sha256 (mxl) | `91a13fbfc1d704b8d26611aa93318eaae76380d9560d7476c12650118c45d050` |

What is in it (read from the file on 2026-12-06): 23 parts (piccolo, flutes 1-2, oboes 1-2, clarinets 1-2 in B flat,
bassoons 1-2, contrabassoon, horns 1-2 in E flat, trumpets 1-2 in C, alto, tenor and bass trombone, timpani,
violins 1-2, violas, violoncellos, contrabasses) and 1572 measures, every part the same count:

| Movement | Measures in the file | Printed bars | Metre and tempo as written |
|---|---|---|---|
| I. Allegro con brio | 1-502 | 1-502 | 2/4, half note = 108; repeat sign at bar 124 |
| II. Andante con moto | 503-750 | 1-248 | 3/8, eighth note = 92; Più moto 116 at bar 206; Tempo I at 219 |
| III. Scherzo: Allegro | 751-1126 | 1-376 | 3/4, dotted half note = 96; the trio (bar 142) repeated with two endings; "(optional) D.S. al Fine" at bar 238; "attacca" at the end |
| IV. Allegro | 1127-1572 | 1-446 | 4/4, half note = 84; the exposition repeated (bars 2-86, two endings); Tempo I in 3/4 at bars 155-208; Presto, whole note = 112, in 2/2 from bar 364 |

Movements I and II are in this file too: importing them is the MusicXML importer's proof against the Mutopia
import, which is verified note by note against two MIDI files (`../compare_sources.py`, results in
`../source_comparison.json`, one difference per line with the source that is right where the harmony tells):

| | I | II |
|---|---|---|
| Sounding notes compared (pitch, onset, length, per part and player) | 11,006 | 7,010 |
| Identical | 10,634 (96.6 %) | 6,748 (96.3 %) |
| Differences: pitch / length / only in Mutopia / only in MuseScore / other player | 90 / 18 / 140 / 16 / 0 | 79 / 20 / 58 / 2 / 4 |
| Right by the harmony both sources share: Mutopia / MuseScore / cannot tell | 62 / 26 / 176 | 13 / 10 / 140 |

Every difference was traced to the two files, not to an importer: the same 626 and 248 bars, the same lengths,
the timpani of I identical in all 262 notes. Both editions have wrong notes, at about the same rate (pitches judged
wrong by the harmony: 22 + 10 in Mutopia, 20 + 13 in MuseScore, of 18,016). Expect the same in III and IV, where
there is no second source: some 0.2 to 0.5 % of the notes.

`vector_truth_p57-60.json` is the check for III: the chords of written pitches and the note heads per staff and bar
of the edition's own PDF engraving, pages 57 to 60 (the start of the scherzo), read from the PDF's vector glyphs.
`../compare_sources.py` holds the MusicXML import against it (`import.json`: `source_check.truth`); the result is in
`../source_comparison.json` (`vector_truth`).

## Known issues in the MuseScore file (found by the importer; the file is not changed)

Two of them are corrected when the unit is played, by errata in `../interpretation.json` (III bar 258 and IV bar
43, below); everything else is played as the file has it.

- **Bar numbers** are the file's own count per movement, and every report uses them. It counts the pickup of III
  as bar 1, both halves of the bar that the trio's repeat sign splits (141 has two beats, 142 one) and each
  ending. Against an edition that counts 373 and 444 bars: III is one higher up to 141, two higher for 143-162,
  three higher from 164; IV is the same up to 86 and two higher from 87. II's pickup is bar 1 (Mutopia: bar 0).
- **I, double basses, bars 22-82**: rests where the Mutopia edition has them with the cellos (bars 22-23, 28-29,
  32-44, 47-48, 51-56, 58, 65-66, 69-70, 73-74, 77-78, 81-82 and 466: 122 notes, the ff tutti of bars 44-58 among
  them). Movement I is not built from this file. In III and IV the basses double 76 % of the cellos' notes
  (Mutopia's I: 75 %; this file's I: 60 %), so there is no such gap at large. The stretches where the cellos play
  and the basses rest for three bars or more are in the proofreading list; the longest is III bars 248-325, the
  pizzicato return, which may well be Beethoven's scoring.
- **II, second clarinet and second bassoon**: where Mutopia writes one line on the two-player staff (read as a2),
  this file gives the second player rests in bars 22, 71, 107-113, 184, 229 (clarinet, 29 notes) and 22, 28, 71,
  229 (bassoon, 8 notes). The built movement II plays them a2, by the rule; the question is the owner's.
- **III, key signature**: no flats from the trio (bar 142) to the end; the scherzo's return does not set the three
  flats again. Every pitch carries its accidental, so nothing sounds different; only the trill rule reads the key,
  and the one pitched trill of III-IV is the piccolo's in the finale (IV bar 340; the timpani's six are rolls).
- **III, the jump**: a segno and a `fine` in the same measure (bar 4), and "(optional) D.S. al Fine" at bar 238.
  Not taken (a choice for the owner, `../interpretation.json`). The end of III says "attaca".
- **III, bar 258, violin I** (the pizzicato return): the grace notes before G4 are B sharp 3 and C4, one pitch
  twice. The harmony is G major (violas and cellos B3, violin II D4), and in each of the next three bars the two
  grace notes are the note of violas and cellos and the note of violin II. Corrected by errata to B3 and D4.
- **IV, bar 43, flute 1, second beat**: B sharp 5, where oboe 1 and bassoon 1 play the same figure in octaves with
  C sharp (and the flute has C sharp 6 a bar earlier). Corrected by errata to C sharp 6, in both passes of the
  repeat.
- **A list to proofread** against a public-domain edition: `../source_comparison.json`, `bars_to_proofread` (14
  places: the two above, marked as corrected; a C flat that is right; and 11 where a line leaves the line it
  doubles by a step, nearly all of them sevenths of the chord; and the stretches of cellos without basses).

## Known issues in the Mutopia files (found by the importer, not fixed in these files)

They are corrected, each with its reason, by the errata in `../interpretation.json` (applied to the loaded score,
listed in every score report), or by `../import.json` where the notation lacks an octave. The MuseScore file
confirms three of them: it has the tie in bar 306, the tie in bar 490 and the timpani's C3 in II.

- I, `fagotti.ly:68` (score bar 306): `g2\~` uses the Gregorian pes/flexa command where a tie `~` was meant.
  Bassoon 1 re-attacks a G that bassoon 2 holds.
- I, `trombec.ly:4`: the trumpet staff is named "Corni in Es." (and its MIDI instrument is "english horn").
  The staff is correct; only the label is wrong.
- I, `Symphony5_1.ly`: the double-bass staff is named "Basoo.".
- I, all parts: the oboe cadenza (bar 268) is followed by `s2`, a half bar in which no part plays. It is an
  encoding device to keep the bar count right, not music.
- I, `violoncello.ly:119`: the tie at the end of the named voice "foo" cannot reach the next note, which lives
  in the main voice. LilyPond (engraving and MIDI) re-attacks there.
- I and II: the hidden `\tempo 2 = 96` (I) and `\tempo 8 = 62` (II) are Mutopia's MIDI tempi, not
  Beethoven's metronome marks (half note = 108; eighth note = 92).
- II: the horns in C carry no `\transposition`, so LilyPond's MIDI plays them an octave high.
- I, `violinotwo.ly:48` (score bar 254): "pizz." on violin II's tied E flat, with no "arco" after it. Read as a
  misplaced sign (violas, cellos and basses carry their own pizz. there).
- II, `timpani.ly:23` (score bar 215): the timpani's C is written `c'` (C4), an octave above the drum.
