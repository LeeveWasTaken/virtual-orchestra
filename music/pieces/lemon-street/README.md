# Lemon Street

A bright tune for a small band: tenor saxophone, vibraphone, nylon guitar, Rhodes, upright bass and one drummer
(brushes, then sticks). 99 bars, 3:18 of music, one unit of 3:30 with the ring of the last chord. Composed by Claude
in a Claude Code session on 2026-12-08.

It is the first piece written with the composition kit (`music/compose`), the first original mixed by the streaming
mixer and exported by its exporter, and the first piece to use any of the instruments added since version 0.1: all
seven tracks here are instruments **nobody has heard yet**. Nobody has heard this piece either. Everything below is
written, measured or reasoned; nothing is judged by ear.

```
python music/vo.py build lemon-street --app        # libraries, score, check, render, mix, app export (about 50 s)
python music/pieces/lemon-street/analysis.py       # the finished mix against the score's intent -> mix_check.json
pnpm --dir app dev --port 5184                     # then http://localhost:5184/?piece=lemon-street
pnpm --dir app decodecheck --piece lemon-street --url http://localhost:5184/   # the app's decoder against a reference
node music/pieces/lemon-street/shots.mjs --url http://localhost:5184/      # screenshots/ (five pictures)
```

Needs four of the extra sample libraries (`iowa_guitar`, `jrhodes3d`, `meatbass`, `big_rusty_drums`) besides VCSL.

| file | what |
| --- | --- |
| `score.py` | the score as code. It was written with a phrase notation and a swing feel of its own; since 2026-12-09 those are the kit's (`music/compose/phrase.py`, `harmony.py`) and the score uses them, with byte-identical events |
| `check.py`, `check_report.json` | the check step: 26 checks, all pass |
| `mix_config.json` | what differs from the mixer's defaults, and why (profile, stems, seats, room, balance, loudness) |
| `analysis.py`, `mix_check.json` | the finished mix measured against the intent: 17 checks, all pass |
| `visual.json` | families, names, players, seats for the app, and what it calls the motif ("The tune") |
| `events.json`, `score.mid` | what `score.py` writes (3,508 notes) |
| `mix_report.json`, `mix_loudness.png`, `mix_spectrogram.png` | the mixer's report and pictures (20 checks, all pass) |
| `app_export_report.json` | the exporter's report (52 checks, all pass) |
| `shots.mjs`, `screenshots/` | the piece in the app |

## The idea

The Tithe is a dark loop in a nave and Beethoven is Beethoven, so this is the opposite corner: a warm, sunny tune in
F major that a working band could play from a lead sheet. A bossa with a singable head in AABA form, two solos in
swing, a stop-time break that lifts everything a whole tone, the head once more in G with the whole band, and a tag
that slows down and rings out. The owner picked it from three one-line ideas.

The head grows from one cell, **the lemon motif**: up a sixth and down by step (C-A, G, E, D), always arriving
an eighth note early, the way a bossa melody leans on the bar line. The first A ends open (on the third), the second
and third close (on the tonic); the bridge turns to B-flat and gives the tune to the guitar; the tag repeats the
head's last cell three times over a turnaround that refuses to land until the last bar.

## Form

Rehearsal letters as the app shows them. Times are the score's (the mix adds nothing before the first note).

| | section | bars | time | tempo, feel | what happens |
| --- | --- | --- | --- | --- | --- |
| A | Intro | 1-4 | 0:00-0:15 | quarter = 72, free | the guitar alone, one grip to a bar, left to ring; the vibraphone (motor on) drops single bars above it from bar 2; a breath and a held C13 (fermata, then 0.45 s of air) |
| B | Vamp | 5-8 | 0:15-0:23 | 124, bossa | bass and brushes set the groove under the guitar's chords; the Rhodes comes in at bar 7 |
| C | Head A1 | 9-16 | 0:23-0:38 | | the tenor plays the tune, mp; the Rhodes answers high up where the melody waits (bars 12, 16) |
| D | Head A2 | 17-24 | 0:38-0:54 | | the tune again with a climbing answer; the vibraphone answers now (bars 18, 20, 24); the clave on the rim |
| E | Bridge | 25-32 | 0:54-1:09 | | thinner and softer: the guitar sings in thirds and sixths, the Rhodes turns its tremolo on, the vibraphone hangs single bars above, the tenor holds long notes under it from bar 29; sweeps and feet only |
| F | Head A3 | 33-40 | 1:09-1:25 | bar 40: 124 -> 132 | tenor and vibraphone in unison, mf, brushes on the hi-hat; the last bar pushes the tempo while the drummer changes to sticks (hands rest after beat 2, the kick leads in) |
| G | Vibraphone solo | 41-56 | 1:25-1:54 | 132, swing (0.64) | the A's changes twice: ride cymbal, walking bass, light guitar chords, no Rhodes; hard mallets, lines, then two-mallet riffs and tritones |
| H | Saxophone solo | 57-72 | 1:54-2:23 | | the bridge's changes, then the A's: the Rhodes comps; from bar 65 the guitar plays four to the bar and the tenor builds on a three-note figure across the beat; a snare roll in triplets |
| I | Break | 73-75 | 2:23-2:28 | bar 75 is 2/4 | stop time: two hits, the tenor alone over the hi-hat pedal, then D7 and a bar of two beats (toms in sixteenths, a vibraphone run, the tenor's held D) that lifts everything a tone |
| J | Last head in G | 76-91 | 2:28-2:58 | 126, bossa | the whole band, f: the tune twice, the vibraphone an octave above the tenor, sticks on the hi-hat and the rim; the tenor's top note, E5, in bars 86 and 89 (2:47, 2:54) |
| K | Tag | 92-99 | 2:58-3:18 | 126 -> 76 from bar 96 | the head's last cell three times, softer each time; the drummer goes back to brushes (bar 92: feet only); ritardando; a last G major ninth chord under a fermata: guitar strum, vibraphone arpeggio, Rhodes with tremolo, the bass's only bowed note, a brush on the ride with rivets, the tenor on the ninth, pp |

The unit is 210.1 s: the music (197.7 s), then the last chord's ring and the room, then digital silence.

## Key plan and harmony

* **F major**, bars 1-75. The A section: `Fmaj9 | Dm9 | Gm9 | C13 | Am7 | D7b9 | Gm9 C13 | Fmaj9 C7sus` (I-vi-ii-V, then
  iii-VI-ii-V-I). The second A ends `F6/9 F9`: the F9 opens the door to B-flat.
* **Bridge**: `Bbmaj7 | Eb9 | Am7 | D7b9 | Gm9 | Bbm6 | Am7 Dm7 | Gm7 C13`: the subdominant, its borrowed minor colours
  (Eb9, Bbm6), and the way home.
* **The lift**: the break stops on `F6/9`, then `Am7 D7b9`. D7 is the dominant of G: the two-beat bar holds it and the
  last head lands on `Gmaj9`.
* **G major**, bars 76-99: the same changes a tone higher. The tag: `Am9 D13 | Bm7 E7b9` twice (the tonic is avoided:
  iii-VI instead), then `Am9 | D13 | Gmaj9 | Gmaj9`.

Every bar's chords are in `events.json` (`meta.harmony`, 122 entries), the keys in `meta.key_changes`, the five
statements of the tune in `meta.leitmotif`. The app shows them since the exporter writes them into its data (see
"In the app").

Tempo map: 72 (intro, with a stretch and a fermata in bar 4), 124 (bossa), a one-bar ramp to 132 (swing), 126 (last
head), a ramp from 126 to 76 over bars 96-98, a fermata on bar 99. Metre: 4/4, bar 75 in 2/4.

## The band, and why

| track | instrument id | what it does | why this one |
| --- | --- | --- | --- |
| `sax` | `tenor_sax` | the tune, the second solo | the lead voice of the genre; its keyed range (to E5) sets the keys: the tune's top is D5 in F so that it is E5 in G. No altissimo anywhere |
| `vibes` | `vibraphone` | colour in the intro, bridge and tag (bars left to ring, motor), answers in A2, the unison in A3, the first solo, the octave in the last head | the second melody voice that is not a horn: pedal, motor and two mallet hardnesses give it three roles |
| `guitar` | `guitar_classical` | the intro alone, the bossa's chords (four-note grips on named strings), the bridge's melody, four to the bar under the tenor | the nylon guitar is the bossa's own instrument; every grip is written as string and fret, so nothing is left to the fingering model |
| `rhodes` | `rhodes` | pads, the tremolo in the bridge and tag, answers in A1, comping under the tenor's solo | the warm middle between guitar and bass; it rests in the vibraphone solo so the two solos have different rooms |
| `bass` | `bass_upright` | the bossa line (root, fifth, pick-up), two-feel in the bridge, walking in the solos, one bowed note at the end | plucked jazz bass; its line is written at full length because the instrument's legato is "the next note takes the string" |
| `brushes`, `sticks` | `drumkit_brushes`, `drumkit` | brushes for the bossa and the tag (sweeps, taps, the clave on the rim, feet), sticks for the swing, the break and the last head | **one drummer on one kit**: two tracks only because the engine has one id per pair of sticks. The score leaves him 1.4 s and 1.9 s to change (checked) |

Written around the weak spots the instruments' READMEs name: the tenor stays out of its thin altissimo and has rests
to breathe (longest stretch 8.4 s); the vibraphone stays on its own bars (lowest note C4; F3-G#3 are a neighbour bar
played down); the bass stays at G1 and above (A0-B0 are a string tuned down) and plays one bowed note, started on the
beat of a slow bar; the Rhodes stays under velocity 103, where its bark sets in with a step, and above 52, near
where its tine first speaks; brush taps stay under velocity 88, where the kit's limiter starts on them; the guitar plays no
chord on its dead spot (G#3-A#3 on the two low strings) and no open A string at mezzo-forte (12 dB brighter than its
neighbours); cymbals are written at the velocities a drummer plays them, not louder (22 dB of crest: see below).

## The mix

`mix_config.json` says what differs from the mixer's defaults and why. In short:

* **Profile `game`** (stem compressors, mono lows, glue, limiter), mastered to **-16.5 LUFS** instead of -14. At -14
  the limiter took 6.1 dB off the downbeats of the last head; at -16.5 it takes 2.8 dB at most. Beethoven 5 is at
  -16.4 in this library, The Tithe at -14.
* **Stems of a band**: `lead` (tenor), `vibes`, `chords` (guitar, Rhodes), `bass`, `drums` (both drum tracks). With the
  orchestra's default stems the drum kit and the vibraphone would share one compressor.
* **Seats of a band** (pan / hall send): tenor +0.08 / -14, vibraphone -0.28 / -13, guitar -0.50 / -13, Rhodes +0.45 /
  -15 (width 1.0 for its tremolo), bass 0 / -20, drums 0 / -15 (one seat for brushes and sticks).
* **A live room, not a hall**: the same synthetic room generator at 1.1 s (default 2.4 s), pre-delay 12 ms.
* **Gains**: tenor +2.5, vibraphone 0, guitar -3.5, Rhodes -13, bass -2, brushes -3, sticks +1 dB.

## Measured against the intent

### The loudness arc follows the dynamics as written

Loudness of each section of the master (K-weighted, ungated, LUFS; `analysis.py`):

| A Intro | B Vamp | C A1 | D A2 | E Bridge | F A3 | G Vibes solo | H Sax solo | I Break | J Last head | K Tag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| -25.4 | -23.6 | -19.9 | -18.9 | -20.8 | -17.0 | -17.2 | -14.8 | -12.5 | -13.2 | -21.2 |

The 15 steps the score intends all come out, each by 1.0 dB or more: the intro is the quietest place with music in
it, the vamp is above it (+1.7), each head above the one before (A1 +3.8 over the vamp, A2 +1.0, A3 +1.8), the bridge
drops below both heads around it (1.9 under A2, 3.7 under A3), the tenor's solo is above the vibraphone's (+2.4) and
above A3 (+2.3), the last head is above the tenor's solo (+1.6) and 3.9 above A3, the tag falls 8.1 dB below it.
Two things are not what a first guess would say, and both are meant: the vibraphone solo starts 0.2 dB under A3 (four
players instead of six), and the loudest three seconds of the piece (-11.9 LUFS) are the lift itself, the two-beat bar
into the downbeat of the last head (2:27), not the head. The short-term range is 21.2 dB.

As written (mean velocity): the tenor 65, 70, 78 in the three A's, 55 under the bridge, 86 in its solo, 97 in the last
head, 68 in the tag; Rhodes and bass 62, 65, 55 (bridge), 68, 86 (last head), 59 (tag).

### Nobody buried, nobody sticking out

dB under the section's leader (each track's share of the master, by section), against a window for each role:
second melody voice 3-9, bass 3-8, drums 5-11, guitar chords 4-9, Rhodes 6-13. The windows are my own picture of a
small band, not a standard, and they were not there first: the starting intent was narrower (bass 3-6, drums 4-8,
guitar 6-8, Rhodes about 9), the first mixes did not meet it everywhere (in the last head the bass came out 8.7 and
the drums 10.0 dB under the tenor), so the windows were widened to these and the last head rebalanced into them.

| section | leader (re master) | second voice | guitar | Rhodes | bass | drums |
| --- | --- | --- | --- | --- | --- | --- |
| C Head A1 | tenor (-3.4) | | 4.4 | 6.8 | 4.2 | 6.8 |
| D Head A2 | tenor (-3.4) | | 5.1 | 7.4 | 4.7 | 6.2 |
| E Bridge | guitar (-2.7) | | | 8.7 | 6.4 | 10.4 |
| F Head A3 | tenor (-2.8) | vibraphone 8.8 | 6.8 | 9.6 | 6.4 | 7.1 |
| G Vibraphone solo | vibraphone (-2.6) | | 8.9 | | 3.5 | 5.7 |
| H Saxophone solo | tenor (-1.9) | | | 12.0 | 6.0 | 8.0 |
| J Last head | tenor (-2.9) | vibraphone 3.6 | 7.6 | 11.7 | 7.5 | 9.5 |
| K Tag | tenor (-2.9) | | 5.5 | 8.4 | 4.8 | 10.0 |

All inside their windows. Not judged by a section's average because they play a few notes in it: the vibraphone's
single bars (11 to 14 dB under the leader in A, D, E, K), the tenor's long notes under the bridge, the guitar in the
second half of the tenor's solo. Nearest to a window's edge: the Rhodes under the tenor's solo (12.0 of 13: it is the
only chord instrument there for eight bars and may be too far back) and the vibraphone in the unison of A3 (8.8 of 9).
Integrated loudness of each track in the mix (the mixer's report, gated): tenor -17.9, vibraphone -20.9, bass -24.8,
sticks -25.1, guitar -25.4, Rhodes -29.2, brushes -29.7 LUFS.

### Clicks, peaks, limiter

* **0 isolated clicks** in the master and in every stem (the mixer's detector). 23 clicks at note onsets in the stems
  are attacks (10 vibraphone strokes, 13 bass plucks), none of them isolated.
* Master -16.50 LUFS integrated, true peak -1.35 dBTP, momentary maximum -10.0 LUFS; no clipped file.
* The limiter takes at most **2.84 dB** and more than 1.5 dB for 0.09 % of the time; the glue compressor 0.93 dB at
  most. (The Tithe: 2.34 dB, 0.23 %.)
* Shares sum to the stems and the master exactly in float64; the 24-bit files to -122 dB.

### The spectrum is not lopsided

Octave bands of the master, dB re the total, next to the range of the library's other two pieces measured with the
same code (The Tithe; Beethoven 5, movements I and II):

| | 20-60 | 60-120 | 120-250 | 250-500 | 500-1k | 1-2k | 2-4k | 4-8k | 8-20k | centroid |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Lemon Street | -13.7 | -7.6 | -10.6 | -5.0 | -7.0 | -10.2 | -11.7 | -20.5 | -22.8 | 722 Hz |
| the other two | -13.5 to -25.9 | -7.9 to -11.2 | -8.1 to -9.2 | -5.9 to -6.7 | -4.7 to -5.2 | -7.7 to -10.3 | -12.6 to -14.3 | -20.9 to -24.6 | -38.1 to -39.4 | 582 to 756 Hz |

Every octave from 60 Hz to 8 kHz is within 2 dB of their range (the check allows 4). The differences are the band's:
15 dB more above 8 kHz (cymbals and brushes: neither of the other pieces has a drum kit), 1.8 dB less at 500-1000 Hz,
0.9 dB more at 250-500 Hz (guitar grips, Rhodes pads and the tenor's low register share E3-G4: the place to listen
for mud). Below 120 Hz: -6.7 dB of the total; above 6 kHz: -20.6 dB.

### The ending rings out

The last chord starts at 3:12.9. Its level (-22.4 LUFS momentary) falls 20 dB in 5.0 s, 40 dB in 7.4 s and 60 dB in
7.7 s: five seconds of ring, then the players let go (the Rhodes' key comes up after seven quarter notes, the
vibraphone's bars fade into their tail). No cut: the last 50 ms of the unit are digital silence.

### In the app

`?piece=lemon-street` opens it in the studio: seven tracks, eleven sections, two keys; the console stays clean.
Since 2026-12-08 it also shows the harmony and the tune:
* **the 122 chords**: the one that sounds in the header, all of them in the strip above the note view (a chord's time
  is resolved by the score's tempo map, so the stretch and the fermata of bar 4, the two ramps and the 2/4 bar are
  in it: the exporter checks every chord against the bar and beat tables and against the kit's own times);
* **the five statements of the tune** (`s.motif` in the score, bars 9, 17, 33, 76 and 92): the banner reads "The tune ·
  Statement 1 · F major" with the score's description and the first nine notes as chips that light as they sound
  (C A G E D F A C B♭; in G: D B A F♯ E ...), a gold band lies on the lanes of the tracks that play it (the tenor;
  tenor and vibraphone from the second statement), a gold ring under their seats, a diamond for each in the
  overview. A statement is declared by its first bar; the exporter gives it the bars to the end of its section
  (8, 8, 8, 16 and 8 bars) and the notes its tracks play there (28, 40, 60, 116 and 22);
* **the lift**: G major from bar 76 is a tone above F major in the same mode, so the key in the header glows and says
  "↑ the lift", as The Tithe's E-flat minor does.

The exporter's 52 checks pass: every share's Opus stream is exactly the unit and decodes aligned with its share and
with the share's level and spectrum; the decoded tracks sum to the master in level (+0.003 dB) and spectrum (0.17 dB
rms); chords and statements lie where the score puts them. The waveform of the decoded sum differs from the master
by -21.1 dB: that is the codec's noise, 78 % of it from the two drum tracks, and it is reported, no longer judged
("For the lead" has the reason). `pnpm --dir app decodecheck --piece lemon-street`: the app's streaming decoder
matches the reference decode on 7 of 7 tracks at offset 0, every sample within the packing's half step (worst
0.418), 56 seeks included.

### Determinism, playability

`check.py`: the score written twice gives the same events; events.json is what the score writes; 0 playability
errors (every track against its instrument's own `problems()`: 3,508 notes, among them 847 guitar notes on named
strings); humanization 3.0 to 7.0 ms mean per track.

## What an ear should check first

Everything. In this order, with where to listen. Mute and solo in the app are exact (a track's share is the track as
it sounds in the master).

**The piece itself.** Whether the tune is a tune. Whether 0.64 swings or limps (1:25). Whether the lift at 2:27 lands.

**Tenor saxophone** (`tenor_sax`; a room recording, mono, among dry instruments)
1. 0:23, the head at velocity 66: that is under its soft recording (70), so it is the soft take with its upper
   harmonics taken down. A soft tenor, or a filtered one?
2. The slurs of the head (from 0:24): every slur is a 20-60 ms crossfade.
3. 1:02-1:09, the long B-flat under the bridge: a breath entry (0.12 s), eight beats, vibrato from 0.3 s. The vibrato
   is one sine; does it sound played?
4. 1:54-2:23, the solo: swung eighths slurred in twos and threes (the short eighth is 0.16 s). The solo climbs from
   velocity 76 to 94 and so crosses the hand-over between the two recorded dynamics (86) between 2:03 and 2:08: the
   README of the instrument measures a colour step of x1.2 there. Its top note, E5, comes first at 2:05.
5. 2:28-2:58, forte with accents (velocity 93-103), up to E5 at 2:47 and 2:54, the top of the keyed range. The
   accents are an envelope; a real forte has edge and growl, this has the loud take with its harmonics lifted.
6. 3:13, the last note: A4 at velocity 42, breath entry, dying away.

**Vibraphone** (`vibraphone`)
1. 0:05-0:14, single bars left to ring with the motor at 3.5 Hz (synthesised: only the fundamental pulses). Shimmer,
   or wobble? The same in the bridge (0:55 on, 4 Hz) and the tag.
2. 1:25-1:54, the solo, hard mallets, the pedal following every note (the damper falls after each: T60 0.4 s). Does
   a line sing or is it choked? Two-mallet riffs and tritones at 1:46-1:50.
3. 1:09, the unison with the tenor: does it blend or are there two instruments? 2:28, the octave above the tenor,
   velocity 90-105, up to E6 (the bar below the top): harsh?
4. 2:26.6, the run of sixteenths up to E-flat 6. Repeated notes alternate between two bars, one of them shifted.

**Nylon guitar** (`guitar_classical`; recorded in an anechoic room)
1. 0:00-0:15, alone: the grips spread upwards and left to ring, the strummed C13 at 0:12. The instrument's README
   warns that neighbouring takes differ by 5 dB in brightness: is the arpeggio even?
2. 0:54-1:09, the melody of the bridge with a third or sixth under the first note of each bar. The fingering here is
   the instrument's own choice (it may jump positions); the top notes are at the 10th and 11th fret.
3. From 0:15, the chords: four notes plucked together and stopped after 0.4 s by a fade (no finger noise). Chords,
   or blips? It sits at pan -0.5, 4 to 9 dB under the leader.
4. 3:13, the last strum with the low G, left to ring.

**Rhodes** (`rhodes`)
1. Everywhere: it is struck at velocity 53-95 and turned down 13 dB in the mix, because below velocity 60 its
   recordings are almost a sine. Does it sound like a Rhodes played softly, or like a loud one far away?
2. 0:54 (bridge) and from 3:02 (tag): the pan tremolo (5 Hz, depth 0.6, synthesised; pan +0.45, width 1.0).
3. 0:29 and 0:38, the answers high up (E5+A5, D5+G5; C6 A5 G5): the bell of the instrument.
4. 1:54-2:23, comping, 12 dB under the tenor: too far back?

**Upright bass** (`bass_upright`)
1. 0:15 on, the bossa line: a dotted quarter, an eighth, a dotted quarter, an eighth pick-up. Each note takes the
   string over from the last one; does it sound like one line?
2. 1:25-2:23, walking at 132 between C2 and F3. Evenness from note to note (the instrument turns seven of its
   fourteen sampled zones down by up to 4 dB to hold its peaks). Seven dead notes on the off-beat before bars 45, 49,
   53, 57, 61, 65, 69: they are derived from plucked takes, not recorded.
3. 3:13, the only bowed note (G1, 4.7 s, swelling and dying).

**Drums, brushes** (`drumkit_brushes`)
1. 0:15 on: a sweep (`swish`) on every beat, a tap after it. The sweep is recorded brush noise under a curve of the
   instrument's choosing: stirring, or hiss in pulses?
2. 0:38, the clave on the rim; 1:09, the brushed hi-hat in eighths at velocity 30-40 (at an ordinary velocity it is
   the loudest thing in the brush kit).
3. 1:23, the hands stop after beat 2 and the kick alone leads into the swing.
4. 3:13, a brush on the ride with rivets and one long sweep.

**Drums, sticks** (`drumkit`)
1. 1:25 on, the ride: ding, ding-a-ding at velocity 84-108. By the kit's own balance a ride stroke is 12.6 dB under
   a snare stroke: can you hear the time, or only the bass?
2. The snare talking back at velocity 34-46, the feathered kick (26), the hi-hat on two and four.
3. 2:22, the roll of snare triplets; 2:23 and 2:24.8, the hits with choked crashes; 2:26.6, toms in sixteenths.
4. 2:28-2:58, closed hi-hat in eighths, the clave on the rim, a soft kick. The drums are 9.5 dB under the tenor here:
   is the climax carried by the band, or does it need a snare?

**The mix.** The room (1.1 s): a band in a room, or instruments in a box? The -13 dB Rhodes. Whether six centred or
near-centred mono sources (only the kit and the vibraphone are stereo) make a picture.

## What could not be judged by ear

All of it. Above all: whether the melody is good; the swing feel; whether velocities written by the tables of seven
READMEs make a band that plays together; whether the roles' windows (bass 3-8 dB under the leader, and so on) are
the right windows; the seats, sends and the room; the mastering at -16.5 LUFS; every instrument's sound.

## For the lead: what the tools made hard or impossible

**The kit (`music/compose`)**

*Items 1 to 8 were answered on 2026-12-09 (commit 7180802): `music/compose/phrase.py` (notation, swing),
`harmony.py` (chord table, bass lines, comping, voicings), `checks.py` (the general check), `held.py` (which notes a
player holds, so `Part.line()` leaves struck and plucked notes alone), velocity limits and a lean on a `Part`, and a
rewritten `COMPOSING.md`. This piece's `score.py` and `check.py` use them. Still open: drum patterns (item 4), and
`length_seconds` is still typed by hand (the general check compares it). The list stays as it was written.*

1. **No phrase notation.** 3,500 notes cannot be written as `Part.add` calls. `score.py` has its own: `lay()` and the
   writers around it (pitch:eighths with flags for slur, short, accent, ghost, ring; bar lines are checked). It could
   move into the kit with a test.
2. **No swing.** `swung()` in `score.py` maps eighths to quarter notes (sixteenths follow, triplets stay even).
3. **`Part.line()` shapes every note of 1.5 quarter notes or more with a swell that starts at 0.78.** On a plucked or
   struck instrument `expr` is read at the attack only, so `line()` would quietly make every long guitar, bass, Rhodes
   or vibraphone note softer. Not used here for them; the kit does not know which instruments sustain.
4. **No harmony-driven helpers** (chord table to bass line, voicings, comping patterns), no drum patterns. The piece
   keeps a `FORM` table and derives bass, guitar and Rhodes from it.
5. **A composed piece has no check to start from**: `check.py` here was written from nothing (Beethoven's is the
   importer's). Events-equal-score, determinism, the form, who-plays-where, breathing and stick changes are general.
6. **Humanization cannot be capped or leaned**: a part's velocities scatter by 2 sigma beyond what is written (a cap
   such as "Rhodes under 103" needs a margin), and a part cannot sit behind or ahead of the beat as a whole.
7. `piece.toml`'s `length_seconds` has to be typed by hand from the score's output (`check.py` compares them).
8. **`COMPOSING.md` is stale**: it says mixing waits for phase P0c, that only two sample libraries are used, and it
   lists the percussion keys of version 0.1.

**The mixer**
1. **The game profile's -14 LUFS does not suit a band with a drum kit**: the limiter took 6.1 dB. The profile has no
   check on how deep the limiter works (it reports it); `analysis.py` checks it here.
2. **The default stems are an orchestra's.** A piece with its own stems must also write a `stem_bus` entry with a
   compressor for each (nothing says so; a missing one ends the mix with a traceback, `KeyError: 'lead'`).
3. **Every instrument is calibrated per note**, so the balance of a band is entirely the piece's work: the dry Rhodes
   pads were louder than the tenor. The mixer's report has loudness per track over the whole piece but not per
   section; `analysis.py` reads the shares for that.
4. Seats belong to instrument ids: brushes and sticks, one player, have two default sends (-12 and -14).

**The exporter and the app**
1. *Done on 2026-12-08.* ~~**`stream_export.py` writes `"harmony": []` and `"motifs": []`**: the 122 chords and five
   statements the kit puts into the events never reach the app.~~ They do now ("In the app"). What is left for the
   kit: `s.motif()` has no length and no name. The exporter reads `bars` or `end_bar` and `name` from an entry of
   `meta.leitmotif` if they are there; without them a statement lasts to the end of its section, and the name comes
   from `motif_name` in `visual.json`.
2. *Done on 2026-12-08.* ~~**The codec check is nearly at its limit**: the decoded tracks sum to the master with a
   residual of -21.07 dB (limit -20).~~ Measured: the drum tracks' error lies where Opus keeps a band's energy and
   not its waveform (their SNR is 22 dB below 250 Hz, 8 dB at 4-8 kHz, 2 dB at 12-16 kHz; 83 % of the sticks' error
   is above 4 kHz, where 17 % of their energy is), while their level comes back within 0.01 dB and their band
   energies per 20 ms within 0.33 dB rms. A higher bitrate buys 2 dB of SNR for every 32 kbps (192 kbps: 17.7 and
   18.2 dB for 2.2 MiB more; 320 kbps: 22 dB for 5.1 MiB more), and a mix with louder drums would still fail. The
   exporter now judges what the codec keeps (level and spectrum of every track and of the sum) and reports the
   waveform numbers. 0 MiB.
3. **One drummer is two figures on the stage** (two tracks). There is no kit among the visual kinds; the guitar is
   drawn as a harp, tenor and bass as one light each.
4. Every send of a band lies in front of `send_front` (-14 dB), so the mix alone seats six players on one line: the
   depth of the stage is all overrides in `visual.json`.
5. The app's `pnpm shots` has fixed sets; `shots.mjs` here is a copy of its method for one piece. The note view's
   widest zoom is two minutes, so a 3:30 piece cannot be shown whole.

**The instruments**

*Items 1 and 2 were answered on 2026-12-08 (commit ac8477b): a pedal that outlasts the last written note now rings
out in `rhodes`, `wurlitzer` and `electric_grand`, and the Rhodes' README says from which velocity its tine speaks.
Item 6 on 2026-12-09: `python music/vo.py instruments <ids>` prints key maps. Items 3 to 5 are open.*

1. **`rhodes`: a pedal that outlasts the written note is cut off at the end of the render.** `core.Instrument.render`
   makes the output as long as the last note's written end plus the tail; `epianos` lets `params.pedal` hold a note
   beyond its written end. The last chord (written 4 quarter notes, pedal 7 s) stopped dead 1.5 s after its written
   end, from -31 dBFS to digital silence: the mixer's click check found it (28 dB). It reproduces on one note (C4,
   1 s long, `pedal: 5`): the render is 2.5 s long and its last millisecond is at -31.4 dBFS; `electric_grand`
   (-33.3) and `wurlitzer` (-35.6) do the same. Written around: the chord is held by the key for 7 quarter notes.
2. **`rhodes` below velocity 60 has no tine** (its README's colour table: -40 dB above the second harmonic): "bell-like
   and soft at low velocity" reads as an invitation to write pads at 40; they come out as a hum at 150-400 Hz.
3. **`drumkit`: cymbals carry 22 to 23 dB of crest** (measured here: hi-hat at velocity 105 peaks at -9.2 dBFS and
   reads -31.5 LUFS; ride at 114: -9.0 dBFS, -32.0 LUFS; kick at 86: -7.3 dBFS, -25.2 LUFS). Raising cymbals for
   loudness only feeds the limiter. The key tables give loudness per key, not peak.
4. **`drumkit_brushes`: the brushed closed hi-hat is 9 dB louder than the same key with sticks** at one velocity
   (-23.0 against -32.3 LUFS at 96) and louder than the brush tap; the sidestick, "the same recording" in both ids,
   differs by 6.8 dB (-26.4 against -33.2).
5. Nothing stops a score from changing between the two drum ids from one eighth note to the next.
6. `vo instruments` prints no key maps without `--json`.

What worked at the first try: the guitar's fingering accepted all 847 notes on named strings; the bass's legato;
`Score.check()`; the tempo map (stretch, fermata, two ramps) and the 2/4 bar through score, mixer, exporter and app.

## Screenshots

`screenshots/01-intro.png` (0:09: guitar and vibraphone alone in the studio), `02-last-head.png` (2:43: the whole
band, bar 84), `03-two-minutes.png` (1:58: the note view at its widest: both solos, the break, the last head),
`04-the-tune.png` (0:26, bar 10: the first statement of the tune in the banner, on the tenor's lane and under his
seat; the chord Dm9 in the header, the chords of the head above the note view), `05-the-lift.png` (2:30, bar 77: the
fourth statement on tenor and vibraphone, G major marked as the lift, the head's chords in G). All five were taken
again on 2026-12-08, with chords and statements showing.
