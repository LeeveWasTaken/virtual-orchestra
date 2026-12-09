# The Far Shore

A symphonic poem for orchestra, two soloists and wordless choir. 134 bars, 6:37 of music, one unit of 6:54 with the
ring of the last notes. Composed by Claude in a Claude Code session on 2026-12-09, from one sentence of the owner's:
write the best piece the orchestra can play, with the instruments that serve it best, not with all of them.

It is the first original for the whole orchestra, and the first piece to use the solo violin, the solo cello and the
chamber choir of recorded voices. **Nobody has heard it**, its composer included. Everything below is written,
measured or reasoned; nothing is judged by ear.

```
python music/vo.py build the-far-shore --app       # libraries, score, check, render, mix, app export (about 4 min)
python music/pieces/the-far-shore/analysis.py      # the finished mix against the score's intent -> mix_check.json
pnpm --dir app dev                                 # then http://localhost:5174/?piece=the-far-shore
node music/pieces/the-far-shore/shots.mjs          # screenshots/ (seven pictures; the dev server must run)
```

Needs two of the extra sample libraries (`bigcat_cello` for the solo cello, `vocalset` for the choir) besides
VSCO 2 CE and VCSL.

| file | what |
| --- | --- |
| `score.py` | the score as code (the kit's phrase notation; dynamics written as marks) |
| `check.py`, `check_report.json` | the check step: 35 checks, all pass |
| `mix_config.json` | what differs from the mixer's defaults, and why (profile, stems, balance) |
| `analysis.py`, `mix_check.json` | the finished mix measured against the intent, passage by passage: 32 checks, all pass |
| `visual.json` | families, names, players and seats for the app |
| `events.json`, `score.mid` | what `score.py` writes (4,123 notes on 23 tracks) |
| `mix_report.json`, `mix_loudness.png`, `mix_spectrogram.png` | the mixer's report and pictures (24 checks, all pass) |
| `app_export_report.json` | the exporter's report (132 checks, all pass) |
| `shots.mjs`, `screenshots/` | the piece in the app |

## The idea

The library had a dark loop in a nave, a symphony by Beethoven and a bossa for six players. This is what was
missing: a piece of the orchestra's own, with a theme that can be sung, a long arc and one great arrival. A voyage:
dawn over still water, a tune that sets out, open sea, a storm that does not resolve, a night without wind, and
landfall.

Two ideas carry all of it.

**The call**: `A D E A`, up a fourth, up a step, up a fourth (the degrees 5 1 2 5). It has no third, so it is the
same in major and in minor, and it can stand over a tonic, a dominant or a suspended chord. It opens the piece (harp,
then one horn far off, then a flute a fifth higher), it is the theme's own pick-up every time the theme begins, the
horns call it across the water when the boat casts off, the brass hammer it out in D minor at the height of the
storm, the turn before the landfall climbs on it three times (on F, on G, on A: the third one *is* the theme's
pick-up), the horns answer with it where the theme holds its long notes, and the last thing heard is a solo violin
climbing it and leaving it open on the high A. The check step finds 82 statements of it, in every section.

**The theme**: sixteen bars in D major, a a' b a''.

```
      A D E |  A - - -  F# - G A | B - - A  F# - D - | E - - F#  G - B - | A - - - -      (a: opens, half close on A7sus)
      A D E |  A - - -  F# - A B | D'- - C# B - G -  | B - - A  F# - E - | D - - - - - - - (a': climbs to D, closes)
               G - - A  B - D'-  | C#- - B  A - - -  | B - - C#  D'- F#'-| E'- - D' C#    (b: over a bass that rises G A B G# A)
    A' D' E'|  A'- - -  F#'- G'A'| B'- - A' F#'- E'- | D'- - E'  F#'- E'-| D'- - - - - - - (a'': the same an octave up: the summit)
```

Each phrase is a wave that reaches a little higher (B, then D, then F-sharp, then the B an octave above the first);
bar 2's falling figure comes back in bar 7 and closes the period. It is stated ten times (`s.motifs` in the score,
the app counts them):

| | bar | time | who | how |
| --- | --- | --- | --- | --- |
| 1 | 9 | 0:36 | solo cello | a a', over harp, low strings and a plucked bass |
| 2 | 17 | 1:06 | first violins | the whole theme; a flute joins an octave above (a'), an oboe in unison (b), everyone there in octaves (a'') |
| 3 | 41 | 2:15 | flute and clarinet in octaves | as a gigue in 6/8: one bar for each bar of the theme |
| 4 | 49 | 2:25 | violins, oboe, flute, clarinet | the gigue in F major |
| 5 | 57 | 2:35 | trumpets and horns in octaves | its head in A-flat major |
| 6 | 65 | 2:44 | trombones and horns in unison | in D minor at half speed: the storm |
| 7 | 95 | 3:32 | solo violin | the first phrase in B-flat major, two octaves up, over the choir |
| 8 | 99 | 3:51 | solo cello | the second phrase: the cello answers, the violin above it |
| 9 | 107 | 4:29 | everyone | the whole theme in D major: the landfall |
| 10 | 129 | 6:03 | solo cello | the last four bars, alone again |

## Form

Rehearsal letters as the app shows them. Times are the score's (the mix adds nothing before the first note).

| | section | bars | time | tempo | what happens |
| --- | --- | --- | --- | --- | --- |
| A | Dawn | 1-8 | 0:00-0:36 | quarter = 54 | the basses' low D from nothing, the cellos' fifth above it, a line of violins on a high A. The call three times: harp (0:00), one horn (0:09), a flute a fifth higher over an E major chord on the D (0:18: the Lydian fourth, light on the water), harp harmonics and celesta shadowing it; a clarinet turns it upwards into the dominant |
| B | First Light | 9-16 | 0:36-1:06 | 63 | the theme's first half on the solo cello: harp arpeggios, violas and cellos, a plucked bass, the violins' line still above; a clarinet answers where the cello waits (bar 12) |
| C | Setting Out | 17-32 | 1:06-2:05 | 66 | the whole theme on the first violins. Each four bars somebody joins: the flute an octave above and a tenor line in cellos and two horns (a'), the oboe, horns in chords and a bass that climbs (b), then violins in octaves with flute, oboe and clarinet, timpani (a'', forte) |
| D | Under Sail | 33-64 | 2:05-2:44 | 6/8, dotted quarter = 96, pressing on to 108 | the cellos set the boat rocking, violas between the beats; two horns call (2:07), an oboe echoes; the gigue on flute and clarinet (2:15), on the violins in F (2:25, trumpets with the call on G), its head from the brass in A-flat (2:35, violins in tremolo); then the bass falls a tritone under the same notes, the wind drops to piano (2:40) and four bars grow into the storm |
| E | The Storm | 65-92 | 2:44-3:23 | 108, broadening from bar 85 | D minor. The theme at half speed from trombones and horns, waves in cellos and bassoons, wind in the woodwinds, trumpets in stabs, violins and violas tremolo; the theme at speed, torn apart, over a bass that climbs by semitones (2:53); the call from all the brass (3:02); six hammer blows over A: D minor, the augmented sixth, the dominant with its flat ninth, held (3:06-3:13). **Nothing resolves it**: a stroke on the tam-tam (3:13), the basses sink away, a bassoon sighs F to E, and one violin is left on A |
| F | Stillness | 93-102 | 3:23-4:11 | 50 | the dominant resolves deceptively, to B-flat major, and the violin's A becomes its major seventh. The choir hums; the solo violin sings the first phrase very high (3:32); the solo cello answers with the second (3:51), the violin above it; single notes of the celesta; the cadence is deceived again (G minor) |
| G | Landfall | 103-126 | 4:11-5:54 | 54, then 60, the summit 56 | the turn: B-flat, C, the dominant, with the call on F (horns), on G (trumpets), on A (everyone, broad). Then the whole theme in D major (4:29): violins in octaves with the woodwinds over brass and timpani; trumpets and choir join (4:45, the horns answering with the call in the long notes); horns and cellos take the middle an octave down while the violins sing over them and the bass climbs (5:01); the summit (5:17): violins, trumpets, flutes, oboes, horns, violas, clarinets and glockenspiel in three octaves. Its last bar is deceived to B-flat (5:30), then C (5:35), then D (5:39): the call once more from horns and trumpets, tubular bells, a chord of ten seconds. One bar belongs to the hall: a last bell into the silence (5:49) |
| H | The Far Shore | 127-134 | 5:54-6:37 | 50, slowing to 40 | the opening again: the low D, the harp, the horn's call. The solo cello sings the theme's last four bars (6:03); the choir enters on its last note; a minor plagal close (G minor with its sixth over D, 6:23); the solo violin climbs the call and holds the high A while everything under it goes out |

The unit is 413.7 s: the music (397.1 s), then the ring of the last notes and the hall, then digital silence.

## Key plan and harmony

* **D major**, bars 1-48. The theme: `D | Bm7 | Em7 | A7sus | D/F# | Gmaj7 | D/A A7 | D`, then `G | A | Bm | E7/G# A7`
  (the bass climbs G A B G-sharp A) and `D | Bm7 E9/G# | D/A A7 | D`. The pick-up always stands over a dominant
  without its third (A, E, G), because the call's D would rub against a C-sharp.
* **The gigue climbs by minor thirds**: D major (bar 41), F major (49), A-flat major (57). The next step would be B.
* **Instead the bass falls a tritone**: the E-flat seventh chord that ends the A-flat phrase keeps G, B-flat and
  D-flat and gets A for a bass (bar 61). It is now the dominant of D minor with its flat ninth.
* **D minor**, bars 61-92. The storm's theme passes through the Neapolitan (`Dm | Bb | Eb | A7b9`), then a bass that
  rises by semitones (`Bb | Bdim7 | F/C | C#dim7 | Dm`), then the augmented sixth (`Dm/A | Bb7 | A7b9`). The dominant
  is left standing.
* **B-flat major**, bars 93-102: the deceptive cadence of D minor, 22 bars late. `Bb | Gm7 | Cm7 | F7sus | Bb/D |
  Ebmaj7 | Bb/F F7 | Gm`: deceived again.
* **The turn, and the close**: `Bb | C | A7sus` into the landfall, and at the summit the theme's last bar goes to
  `Bb`, then `C`, then `D`. The piece's keys from the stillness on (B-flat, the turn through C, D major) are the same
  three chords as its last cadence.
* **D major**, bars 107-134. The coda closes `D | Gm6/D | D`: the B-flat of the storm and the stillness once more, as
  a colour.

All 149 chords are in `events.json` (`meta.harmony`), the six keys in `meta.key_changes`, the ten statements in
`meta.leitmotif`; the app shows them.

Metre: 4/4, 6/8 from bar 33 to bar 92, 4/4 again. Tempo map: 54, 63, 66; dotted quarter 96 with an accelerando to
108; a ritardando through the hammer blows and the collapse; 50; 54; 60, 56, 54, 52; 50 slowing to 40; stretches
on the cello's entry, the theme's first cadence, the last blow of the storm, the three notes before the landfall,
the last chord and the last bar.

## The orchestra, and why

23 tracks. Chosen for what the piece needs; a hundred instruments stayed at home.

| track | instrument id | what it does | why this one |
| --- | --- | --- | --- |
| `violins1`, `violins2` | `violins` | the theme (C, D, G), the line above the dawn, tremolo in the storm | sustained section recordings are what this orchestra does best; the theme's range (A3 to B5, D6 at the landfall) was written for where they are recorded, not stretched |
| `violas`, `cellos`, `basses` | `violas`, `cellos`, `basses` | the harmony, the rocking accompaniment of the 6/8, the waves of the storm, the low D | the cellos' spiccato is the README's "likely convincing" engine; the basses' non-vibrato D holds for any length |
| `solo_cello` | `cello_solo` | the theme's first statement, its answer in the stillness, its farewell | a tune should first be sung by one voice; the cello's recordings are four dynamics deep and its vibrato is the engine's, so it can be shaped |
| `solo_violin` | `violin_solo` | the A that survives the storm, the theme in the stillness, the last call | the only voice that can be alone that high; it stays inside its recorded range (to C7, used to A6) |
| `flutes`, `oboes`, `clarinets`, `bassoons` | `flute`, `oboe`, `clarinet`, `bassoon` | answers in the dawn, doublings of the theme, the gigue, the storm's wind | flute and oboe were brought up to Beethoven's demands and are among the few instruments the owner has listened to ("sound good") |
| `horns` | `horns` | the call (one player in A and H, the section elsewhere), the storm's theme, the middle of the landfall | the horn call is what the motif was written for |
| `trumpets`, `trombones`, `tuba` | `trumpets`, `trombones`, `tuba` | the gigue's third key, the storm, the landfall | silent for the first two and a half minutes, so that their entry means something |
| `timpani`, `cymbals`, `bass_drum` | `timpani`, `cymbals`, `bass_drum` | rolls into every arrival, the storm's blows, the tam-tam where the resolution should be | single timpani strokes are the README's "convincing"; the tam-tam plays once |
| `harp`, `celesta`, `glockenspiel`, `bells` | `harp`, `celesta`, `glockenspiel`, `tubular_bells` | the call that opens and closes the piece, arpeggios, the stars of the stillness, the summit's top octave, harbour bells in the last chord | colour, sparingly: the glockenspiel plays 17 notes, the bells 5 |
| `choir` | `chamber_choir` | hums under the stillness, sings out from the landfall's second phrase, closes the coda | recordings of twenty singers, not the synthesised choir: its README says that one "reads as synthetic" when exposed, and the stillness exposes it |

Written around the weak spots the instruments' READMEs name (the check step holds the score to each): violins at or
below E6 (above C-sharp 6 one recording is pitched up) and at D6 or below wherever they carry the theme; horns at or
below B4; trumpets at or below B5; trombones at or below F-sharp 4; the tuba at A1 or above; no low flute (A4 and up);
the cellos have no marcato, so their accents are velocity; the timpani never need more than four pitches inside six
seconds; nobody blows or sings a note longer than 9.8 s; every note of the choir names its part and lies inside it;
the harp's ringing strings are damped before a chord that would make more than eight.

## Dynamics as marks

The score writes dynamics as marks, `"pp"` to `"fff"`, with steps between (`"mf+1.5"`). A mark is a loudness in dB
relative to the level every instrument is calibrated to; the velocity that gives that loudness on each instrument,
articulation and register comes from the measured tables (`perform.dynamics.LoudnessModel` over
`music/tools/dynamic_tables.json`, the performance engine's own model). So forte is the same loudness on a flute and
on the violins, and what an orchestra's forte *is* (fourteen violins against two flutes) is said once, in the mix.
Three things the tables do not know were added in `score.py`: notes that sound together in one part share the mark
(a three-note chord of the violas is not 4.8 dB louder than a line); a tremolo is corrected by what was measured here
(violins 1.5 dB softer than a sustained note at the same velocity, violas 0.8 dB louder, basses 1.2 dB softer); below
the softest measured velocity the table's first slope is followed down.

## The mix

`mix_config.json` says what differs from the mixer's defaults and why. In short:

* **Seats, sends and the hall are the defaults**: an orchestra in the concert hall of CONTRACT section 6 (2.4 s).
* **Stems are the families**: strings, soloists, woodwinds, brass, percussion, colour, choir.
* **Gains** (every instrument is calibrated per note, so the balance of the families is the piece's work): violins
  +3 dB, woodwinds -3, trombones -1.5, timpani and bass drum +2, cymbals +1, harp -4, celesta +5, the choir -7, the
  solo violin +4, the solo cello +2. With every gain at 0 dB the choir was the loudest thing at the summit (-17.8
  LUFS against -19.2 for all the strings together) and the harp louder than the first violins.
* **Profile `game`, mastered to -16.5 LUFS**. With the classical profile the piece came out at -18.4 LUFS: its peaks
  are single tutti downbeats. At -16.5 the limiter takes 1.56 dB at most and more than 0.5 dB for 0.11 % of the time,
  the glue compressor 0.96 dB at most, and the dynamics are the score's (below). Beethoven 5 is at -16.4 in this
  library, Lemon Street at -16.5.

## Measured against the intent

The sections are too long to judge as wholes, so `analysis.py` cuts the piece into 23 passages at the score's own
bar lines.

### The loudness arc follows the dynamics as written

Loudness of each passage of the master (K-weighted, ungated, LUFS):

| A Dawn | B cello | C a a' | C b | C a'' | D casting off | D gigue | D in F | D in A-flat | D wind drops | E theme | E torn | E blows | collapse | F violin | F cello | turn | G a | G a' | G b | G summit | G close | H |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| -29.4 | -26.2 | -24.5 | -22.4 | -18.7 | -28.6 | -24.8 | -20.2 | -15.8 | -17.8 | -13.4 | -13.8 | -12.5 | -24.3 | -27.6 | -25.9 | -16.3 | -13.8 | -13.7 | -16.2 | -11.6 | -13.2 | -27.9 |

All 22 steps the score intends come out, each by 0.7 dB or more: every statement of the theme is louder than the
one before it inside its section; the gigue rises through its three keys (+3.8, +4.7, +4.4 dB); the wind drops
(2.0 dB under the A-flat passage, and that is the average of a crescendo from piano); the storm stands above
everything before it; the stillness lies 3.3 dB under the collapse and 15.1 dB under the last blows; the landfall's
middle steps back (2.5 dB) before the summit; **the summit is the loudest passage of the piece**, 0.9 dB above the
loudest of the storm (the first mixes had it the other way round: the storm was taken down and the summit's brass,
timpani and choir up until it was not), and the loudest three seconds are the last chord (-10.8 LUFS at 5:47). The
softest passage, the dawn, lies 17.8 dB under the summit (with the classical profile: 18.6).

As written (mean level of the strings' marks, dB relative to the reference; `check_report.json`): A -17.1, B -13.8,
C -7.6, D -9.4, E -2.1, F -16.5, G -1.6, H -15.8. Tracks sounding per section: 7, 6, 12, 15, 16, 8, 20, 11.

### Who leads

In every passage the voices that carry the idea, measured together where they double each other, against every
other track there (dB relative to the lead; nothing may be more than 1 dB above it, and what the score means as
background has its own distance to keep):

| passage | lead (re the master) | the nearest others |
| --- | --- | --- |
| B First Light | solo cello (-1.6) | harp -7.5, violas -9.9, cellos -11.2 |
| C a a' | first violins, flute (-2.7) | second violins -7.1, violas -8.4, cellos -8.5 |
| D the gigue | flute and clarinet (-2.5) | harp -7.9, second violins (pizzicato) -8.0, violas -8.3 |
| E the storm's theme | trombones and horns (-5.3) | second violins -4.4, first violins -4.6 (tremolo), trumpets -6.3 |
| F the solo violin | solo violin (-2.8) | choir -5.4, basses -7.6, cellos -8.8, harp -10.0 |
| F the cello's answer | solo cello (-3.4) | solo violin -4.4, choir -6.0 |
| G a | violins in octaves, flutes, oboes, clarinets (-3.2) | horns -7.6, trumpets -8.7, trombones -9.0 |
| G a' | the same and the trumpets (-2.4) | horns -8.3, cellos -10.5, choir -10.7 |
| G b | horns, cellos, clarinets (-4.9) | first violins -5.9, second violins -6.2 (their line above), choir -7.0 |
| G the summit | violins, trumpets, flutes, oboes, horns, violas, clarinets, glockenspiel (-2.5) | choir -8.5, cellos -8.7, trombones -9.4 |
| H | solo cello, horn, solo violin (-3.5) | cellos -6.6, harp -6.6, basses -7.0 |

The families in the tutti (LUFS at the summit): strings -16.1, brass -16.8, woodwinds -19.8, choir -22.5, percussion
-24.6, colour -27.8. In the storm's blows the brass lead (-16.7 against -18.0 for the strings), at the landfall the
strings do.

### The notes that sound are the notes written

The mean pitch of every single held note (0.45 s or more) of the theme's carriers in the dry renders, against the
note the score writes there: solo cello 61 notes, worst 2.4 cents; solo violin 28, 2.2; first violins 120, 3.6;
flutes 110, 2.6; oboes 99, 6.3; horns 89, 5.2; trumpets 58, 2.4. Every frame of every one of them is periodic at
the written pitch.

A second audit (not kept as a file) held every note of 0.9 quarter notes or more against the chord under it: 15 of
them are foreign to their chord for more than half their length, and all 15 are meant (the theme's appoggiaturas on
the flat sixth in the storm, the timpani's A under the diminished chord that makes it a dominant, the bassoon's
sigh). It found two harp strings ringing a leading note into the tonic; they are damped at the bar line now.

### Clicks, peaks, limiter, spectrum, the ending

* **0 isolated clicks** in the master and in every stem (the mixer's detector).
* Master -16.52 LUFS integrated, true peak -1.35 dBTP, momentary maximum -9.7 LUFS.
* The limiter takes at most **1.56 dB**; more than 0.5 dB for 0.11 % of the time, more than 1.5 dB for 0.002 %. The
  glue compressor: 0.96 dB at most.
* Shares sum to the stems and the master exactly in float64; the 24-bit files to -117.7 dB.
* Octave bands of the master (dB re the total): 20-60 Hz -15.0, 60-120 -9.7, 120-250 -9.3, 250-500 -6.1, 500-1000
  -5.7, 1-2 kHz -8.4, 2-4 kHz -11.5, 4-8 kHz -18.8, 8-20 kHz -30.8; centroid 813 Hz. Every octave from 60 Hz to 8 kHz
  is within 4 dB of Beethoven 5's range (the library's other orchestral piece); this one is brighter above 2 kHz by 1
  to 2 dB (cymbals, glockenspiel, trumpets at the top of their range).
* The last bar starts at 6:29.0 at -27.3 LUFS and takes 8.2 s to fall 20 dB: the solo violin lets go last. The last
  50 ms of the unit are digital silence.

### In the app

`?piece=the-far-shore` opens it in the hall: 23 tracks, eight sections, six keys, 149 chords in the strip above the
note view, and the ten statements of the theme: the banner reads "The theme · Statement 9 · D major: the whole
theme, by everyone" with its first notes as chips that light as they sound, a gold band on the lanes of the tracks
that play it. The console stays clean. The exporter's 132 checks pass: every share's Opus stream is exactly the unit
and decodes aligned with its share; the decoded tracks sum to the master in level (-0.002 dB) and spectrum (0.18 dB
rms); chords and statements lie where the score puts them. `shots.mjs` measured 360 frames a second in headless
Chrome on this machine, drift under 0.6 ms.

### Determinism, playability

`check.py`: the score written twice gives the same events; `events.json` is what the score writes; 0 playability
errors (every track against its instrument's own `problems()`: 4,123 notes); humanization 2.7 to 6.7 ms mean per
track.

## What an ear should check first

Everything. In this order, with where to listen. Mute and solo in the app are exact (a track's share is the track as
it sounds in the master).

**The piece itself.** Whether the theme is a theme (0:36, alone; 1:06, sung). Whether the tritone under the gigue
(2:40) is felt as the weather turning. Whether the storm's last chord wants a resolution and the stillness (3:23)
gives a different one. Whether the landfall (4:29) lands, and whether its summit (5:17) is the top or only louder.
Whether 6:37 is too long for what it says.

**The soloists** (the highest risk: they are alone)
1. 0:36-1:06, the solo cello. Every slur is a crossfade of 20 to 50 ms and its vibrato is the engine's. A cellist,
   or a well-made patch?
2. 3:14-3:29, the solo violin's A5: a fade-in of 1.2 s out of the tam-tam, then fourteen seconds of one note with
   little vibrato. Does it hold, or does the recording's loop show?
3. 3:32-3:51, the theme at F6 to G6, piano. One player's two recorded dynamics change at velocity 66; the line
   crosses it. Thin, or far away?
4. 6:23-6:37, the last A6: fourteen seconds, dying. The same question.

**The choir** (`chamber_choir`: twenty soloists recorded one at a time)
1. 3:23-4:11, humming on "u", piano, four parts low and close (B-flat 2 to F4). A choir, or twenty voices? There is
   no breath and no consonant; every entry is a fade.
2. 4:45, the entry on "a" at forte; 5:17, fortissimo with the sopranos on F-sharp 5 (its README: at the top of
   each part only two sing). It sits 8.5 dB under the theme there: felt, or missing?

**Strings**
1. 0:00-0:36, the violins' high A at pianissimo (a darkened soft take), the basses' D without vibrato.
2. 1:06-2:05, the theme: legato is a crossfade with a short slide. Sung, or smeared? The two inner voices of the
   second violins lie in the theme's own register.
3. 2:05, cellos spiccato on the two beats of the 6/8, violas spiccato between them (dyads): does it rock? At 2:25 the
   violins play the gigue with slurs of two and short notes at 0.21 s an eighth.
4. 2:44-3:13, tremolo chords of three notes at fortissimo; 4:29, violins in octaves up to D6 (the top recording).

**Winds**
1. 0:09 and 5:54, one horn (the instrument's `players = 1`) on A3 D4 E4 A4: its README says nothing was recorded
   between C4 and D5 and those notes are takes moved by up to eight semitones. The call lives exactly there.
2. 0:18, the flute's answer from B4 with a breath entry; 2:15, flute and clarinet in the gigue (their README names
   fast exposed passagework as the weak point; this is eighths at 0.21 s with half of them slurred).
3. 2:44-3:02, the woodwinds' wind: slurred scales in eighths, six up and six down. "Too smooth", as the README fears?
4. 2:44, trombones (a3) and horns in unison on the storm's theme; 3:06, the six blows: trumpet chords up to A5 at
   fortissimo, which their README calls partly synthetic above velocity 90.
5. 5:17, trumpets on the theme up to B5 with the violins: the top of the piece.

**Percussion and colour**
1. 3:13, the tam-tam (a gong pitched down, says its README) alone where the resolution should be.
2. The timpani's rolls into 1:50, 2:44, 4:29 and 5:17, and the one under the last chord (5:39, ten seconds).
3. 0:00, the harp's call left to ring; 4:29 on, its rolled chords under the tutti (11 dB under the theme, 17 at
   the summit: are they there at all?); 3:23-4:11, the celesta's single notes (synthesised).
4. 5:39-5:49, the tubular bells in the last chord and the one bell after it.

**The mix.** The soloists at +4 and +2 dB in front of an orchestra that plays pianissimo: in front, or too large? The
choir at -7 dB. Whether the brass cover the theme at 4:29 (by the numbers they are 7.6 to 9.0 dB under it). The hall
on the storm (2.4 s on six blows 0.7 s apart).

## What could not be judged by ear

All of it. Above all: whether the theme is good, and whether it bears ten statements; whether a section's "forte"
made from a table sounds like players playing forte; the solo strings; the choir's blend; every balance window in
`analysis.py`, which is one picture of an orchestra and not a standard; the mastering at -16.5 LUFS.

## For the lead: what the tools made hard or impossible

**The kit (`music/compose`)**
1. **No dynamics by loudness.** A part takes velocities, and one velocity is a different loudness on every
   instrument. `score.py` imports the performance engine's `LoudnessModel` and writes marks (`vel()`, `level()`);
   the kit could offer that.
2. **The tables have no tremolo and stop at velocity 20.** Both are patched in `score.py` (measured offsets; the
   first slope followed down). The cellos' softest measured note is only 16 dB under the reference: their
   pianissimo is the mix's, or `expr`'s.
3. **"Notes at once" means three different things.** The horns and trumpets divide their players themselves (a
   chord is as loud as a unison), the chamber choir divides inside a part, and every other section plays each note
   of a chord at full level (+4.8 dB for three). `chord()` in `score.py` knows which is which by id.
4. **A slash chord's bass is said twice in the app**: `Changes.write()` passes the symbol with its slash ("E7/G#")
   and the bass, and the exporter appends the bass to the label ("E7/G♯/G♯"). `score.py` strips the slash from the
   symbols after `write()`; either the kit or `stream_export.chord_slash` should.
5. **`Check.breath()` fits a wind player only**: a bowed line has no rests to find. And finding an interval pattern
   in a track (the call, the theme's head) needs lines, which events do not have: `lines()` and `find()` in
   `check.py` guess them and could move into the kit.
6. **A ringing harp fills its eight strings by accident**: the polyphony check counts written lengths, so every
   arpeggio left to ring has to be damped by hand before the next chord (`run(until=...)`).

**The mixer**
1. **The classical profile is bound by one sample**: a single tutti downbeat (bar 65) set the loudness of the whole
   piece 2 dB under the library's others. A piece with a wide range wants the game profile's limiter as a safety net,
   or a classical profile that may clip one peak by a stated amount.
2. **Every instrument is calibrated per note** (Lemon Street said so too): at 0 dB the choir outweighed the strings.
3. The report measures by section; a section here is up to 103 s and five textures. `analysis.py` measures by
   passage.

**The app**
1. The two soloists are one light each among the string sections; a soloist in front of an orchestra has no figure.
2. The note view's widest zoom is two minutes: a piece of 6:37 cannot be seen whole.

What worked at the first try: the phrase notation with its checked bar lines through two changes of metre and a
3/8 pick-up; the tempo map (five stretches, three ramps) through score, mixer, exporter and app; 4,125 notes on 23
tracks with one playability error class in the first build (the harp's ringing strings).

## Screenshots

`screenshots/01-dawn.png` (0:20: the flute answers the horn's call), `02-first-light.png` (0:45: the theme's first
statement on the solo cello), `03-under-sail.png` (2:28: the gigue in F major), `04-the-storm.png` (3:08: the hammer
blows), `05-stillness.png` (3:38: the solo violin over the choir, B-flat major), `06-landfall.png` (5:19: the summit),
`07-the-whole-landfall.png` (5:22: the note view at its widest, the turn, the landfall and the coda).
