# drumkit: two drum kits, three ids

Three key-mapped (unpitched) percussion ids. `drumkit_jazz` is a smaller jazz kit in another room (Virtuosity Drums),
with drumkit's key map wherever the sounds correspond; it has its own part of this file, "drumkit_jazz: a smaller
jazz kit beside the big one". Everything before that part is about the other two, which are one kit: `drumkit`
(sticks) and `drumkit_brushes` (brush taps, sweeps and flutters). That kit is Karoryfer's Big Rusty Drums: a large early-1980s kit with a 24 in kick, a 14 in wooden snare,
toms of 14, 15, 18 and 22 in, a 14 in hi-hat, a 22 in ride, a 17 in crash, an 18 in china, two cymbals with rivets and a
cymbal stack. Both ids share the pedals (kick, hi-hat pedal, foot splash) and the sidestick: one drummer, two pairs
of sticks.

```
python music/vo.py test drumkit                       # 1,486 rows, 0 failures, about 60 s, one process
python music/instruments/drumkit/make_audition.py     # audition/<id>_v3.* (tag = VERSION), all three ids
python music/vo.py --json instruments                 # the three ids with their key maps (describe()["keymap"])
```

Nobody heard any of this. Every statement below is a measurement or says that it is not one.

## Which kit, and why

Two libraries were offered. What each really holds (counted and measured, 2026-12-07):

| | Virtuosity Drums 0.925 (Versilian Studios, Karoryfer) | Big Rusty Drums 1.100 (Karoryfer) |
| --- | --- | --- |
| files | 4,858: 575 per microphone position x 6, and 1,408 of hand percussion | 4,466 |
| format | 48 kHz 24 bit (percussion 44.1 kHz 16 bit) | 44.1 kHz 16 bit |
| microphones | kick and snare (mono), overheads, a ribbon pair, a room pair (stereo), a 1950s microphone (mono) | one close microphone per piece (mono; snare top and bottom), a stereo pair of overheads |
| snare | centre 36 dynamic layers, off-centre 36, rimshot 12, cross-stick 16, flam 12, buzz 12, a continuous roll in 5 dynamics; no alternate takes | centre 10 layers x 4 takes, edge 7 x 4, rimshot 6 x 4, sidestick 4 x 4 |
| kick | 4 layers x 4 takes, undamped | 14 x 4 damped, 6 x 4 undamped |
| toms | 2 drums, 16 layers each, no alternate takes | 4 drums, 6 to 8 layers x 4 takes |
| hi-hat | closed, half, three-quarters (4 x 4), open (4 x 3), pedal (3 x 4), foot splash (4) | tight, closed, loose (8, 6, 6 x 4), quarter, half (4 x 4), open (6 x 4), pedal (5 x 4), foot splash (4 x 4) |
| cymbals | crash, crash with a chain, ride (3 x 4), bell (3 x 3), flat ride (3 x 4) | ride bow 10 x 3, bell 4 x 4, edge 4 x 4; crash 5 x 4; china 5 x 4; crash and ride with rivets 6 x 4, 10 x 3; a stack 6 x 4 |
| brushes | none | snare taps 8 x 4, digs 5 x 4, stirs in 4 levels x 4 takes (6 to 13 s), a flutter x 4; every tom 5 x 4; hi-hat in six openings; ride, crash, china, both rivet cymbals 4 x 4 |
| the overheads show the kit from | the audience (hi-hat right: 0.75 ms and 3 dB) | the drummer (hi-hat left: 1.15 ms) |
| two takes of the same stroke: attack correlation above 1 kHz | snare, neighbouring layers 0.11 to 0.46; kick 0.96 to 0.99 | snare 0.17 to 0.64; kick 0.82 to 0.92 |

**Both ids are Big Rusty Drums.** The reasons, in order of weight:

1. The brushes exist only there. With one kit the two ids are the same drums in the same room on the same microphones, and
   the pedals are the same recordings: a part can change from sticks to brushes without changing the band.
2. It is a whole kit: four toms, a china, a ride with bow, bell and edge, two crashes. Virtuosity has two toms and no china.
3. Every stroke has four alternate takes at every layer (1,028 takes are prepared), so repeats are real repeats.
4. Its kick has 14 layers and is damped; Virtuosity's is an open jazz kick in 4.

What Virtuosity has and this kit lacks: 36 snare layers, recorded buzz strokes, flams and rolls, stereo room microphones,
24 bits. Mixing pieces of the two kits was rejected: two rooms and two sets of microphones do not make one picture, and
its snare is another drum (main mode 334 Hz against 344 Hz). **No sound of Virtuosity Drums is used in these two ids.**
Its recorded roll served as a measuring stick for ours (see "The roll"). Since 2026-12-08 it is a kit of its own
beside them: `drumkit_jazz`, further down.

## Key maps

General MIDI where the kit has the sound, the rest above it (60 to 66). `describe()["keymap"]` names every key;
`problems()` refuses unmapped keys, fractional keys and articulations a key does not have.

### `drumkit` (sticks)

"v96" is the momentary-max loudness of one hit at velocity 96; "right - left" its lean in the stereo picture
(first 300 ms); "recorded span" the loudness range of the takes; "limiting" what the headroom limiter takes off the peak of
the four loudest takes (see "Levels"). All measured by the test.

| key | sound | articulations | v96 (LUFS) | right - left (dB) | takes | recorded span (dB) | limiting at v112 / v127 (dB) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 35 | kick, undamped (long boom) | hit | -23.0 | +0.0 | 24 | 14.4 | 0.8 / 2.7 |
| 36 | kick | hit | -23.5 | +0.0 | 56 | 22.3 | 0.5 / 2.8 |
| 37 | sidestick (stick laid on the head, rim struck) | hit | -33.2 | -0.1 | 16 | 22.7 | 0.0 / 0.0 |
| 38 | snare, centre | hit, roll | -21.0 | -0.1 | 40 | 23.2 | 0.0 / 1.4 |
| 39 | snare, off-centre near the edge (thinner, more ring) | hit | -29.0 | -0.2 | 28 | 32.8 | 0.0 / 0.0 |
| 40 | snare rimshot | hit | -26.7 | +0.1 | 24 | 16.7 | 0.0 / 0.0 |
| 41 | floor tom 22 in (lowest) | hit | -24.0 | -12.8 | 28 | 16.6 | 0.8 / 2.4 |
| 42 | hi-hat closed tight | hit | -32.3 | +1.0 | 32 | 18.1 | 0.0 / 0.0 |
| 43 | floor tom 18 in | hit | -22.0 | -9.2 | 32 | 19.9 | 0.8 / 2.5 |
| 44 | hi-hat pedal (chik) | hit | -27.9 | +1.5 | 20 | 11.3 | 0.0 / 0.0 |
| 45 | rack tom 15 in | hit | -21.0 | -8.6 | 28 | 16.7 | 0.6 / 2.1 |
| 46 | hi-hat open | hit | -28.1 | +2.3 | 24 | 16.9 | 0.0 / 0.0 |
| 47 | rack tom 15 in (the same drum as 45) | hit | -21.0 | -8.6 | 28 | 16.7 | 0.6 / 2.1 |
| 48 | rack tom 14 in | hit | -21.0 | -2.1 | 24 | 15.8 | 0.0 / 0.8 |
| 49 | crash 17 in | hit, choke | -31.5 | +1.1 | 20 | 13.5 | 0.0 / 0.0 |
| 50 | rack tom 14 in (the same drum as 48) | hit | -21.0 | -2.1 | 24 | 15.8 | 0.0 / 0.8 |
| 51 | ride 22 in, bow | hit, choke | -33.6 | -1.4 | 30 | 22.5 | 0.0 / 0.0 |
| 52 | china 18 in | hit, choke | -28.9 | -2.4 | 20 | 15.1 | 0.0 / 0.0 |
| 53 | ride bell | hit, choke | -35.8 | -1.8 | 16 | 12.9 | 0.0 / 0.0 |
| 55 | splash (the crash tuned up a fifth: smaller, shorter; the kit has no splash cymbal) | hit, choke | -32.5 | +0.9 | 20 | 13.5 | 0.0 / 0.0 |
| 57 | second crash 17 in, with rivets (sizzle) | hit, choke | -30.5 | +1.4 | 24 | 14.5 | 0.0 / 0.0 |
| 59 | ride crashed on its edge (a big dark crash) | hit, choke | -34.0 | -6.0 | 16 | 17.3 | 0.0 / 0.0 |
| 60 | hi-hat closed (a little looser than 42) | hit | -31.3 | +1.8 | 24 | 18.1 | 0.0 / 0.0 |
| 61 | hi-hat loosely closed (sizzling) | hit | -29.8 | +2.1 | 24 | 15.6 | 0.0 / 0.0 |
| 62 | hi-hat quarter open | hit | -28.1 | +1.6 | 16 | 13.1 | 0.0 / 0.0 |
| 63 | hi-hat half open | hit | -26.0 | +1.8 | 16 | 15.5 | 0.0 / 0.0 |
| 64 | hi-hat foot splash (pedal closed and let go) | hit | -27.5 | +1.7 | 16 | 15.6 | 0.0 / 0.0 |
| 65 | second ride 19 in, with rivets (sizzle), bow | hit, choke | -33.7 | -6.8 | 30 | 15.8 | 0.0 / 0.0 |
| 66 | cymbal stack (short, trashy accent) | hit | -29.0 | -2.1 | 24 | 14.9 | 0.0 / 0.0 |

Four toms on six keys: 45 and 47 are the 15 in drum, 48 and 50 the 14 in drum, so a General MIDI fill 50 48 47 45 43 41
descends in pairs. Not mapped: 54, 56, 58 (General MIDI's tambourine, cowbell, vibraslap are not part of a kit).

### `drumkit_brushes`

| key | sound | articulations | v96 (LUFS) | right - left (dB) | takes | recorded span (dB) | limiting at v112 / v127 (dB) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 35 | kick, undamped (long boom) | hit | -23.0 | +0.0 | 24 | 14.4 | 0.8 / 2.7 |
| 36 | kick | hit | -23.5 | +0.0 | 56 | 22.3 | 0.5 / 2.8 |
| 37 | sidestick (stick laid on the head, rim struck) | hit | -26.4 | -0.1 | 16 | 22.7 | 0.0 / 0.0 |
| 38 | snare, brush tap | hit, roll, swish | -22.0 | +0.1 | 32 | 27.6 | 2.5 / 4.1 |
| 39 | snare, brush dig (pressed into the head, stays down) | hit | -33.8 | +0.3 | 20 | 27.9 | 0.0 / 0.0 |
| 41 | floor tom 22 in (lowest), brush | hit | -22.0 | -14.0 | 20 | 20.3 | 1.2 / 2.9 |
| 42 | hi-hat closed tight, brush | hit | -23.0 | +1.3 | 20 | 20.1 | 0.0 / 0.0 |
| 43 | floor tom 18 in, brush | hit, swish | -22.0 | -9.8 | 20 | 23.2 | 0.2 / 1.1 |
| 44 | hi-hat pedal (chik) | hit | -21.1 | +1.5 | 20 | 11.3 | 0.8 / 2.5 |
| 45 | rack tom 15 in, brush | hit | -22.0 | -8.1 | 20 | 22.1 | 0.2 / 1.2 |
| 46 | hi-hat open, brush | hit | -28.5 | +2.1 | 16 | 13.3 | 0.0 / 0.0 |
| 47 | rack tom 15 in, brush (the same drum as 45) | hit | -22.0 | -8.1 | 20 | 22.1 | 0.2 / 1.2 |
| 48 | rack tom 14 in, brush | hit | -22.0 | -0.7 | 20 | 22.6 | 0.0 / 0.0 |
| 49 | crash 17 in, brush on the bow (soft) | hit, choke | -41.1 | +2.5 | 16 | 9.6 | 0.0 / 0.0 |
| 50 | rack tom 14 in, brush (the same drum as 48) | hit | -22.0 | -0.7 | 20 | 22.6 | 0.0 / 0.0 |
| 51 | ride 22 in, brush | hit, choke | -36.1 | -2.6 | 16 | 13.8 | 0.0 / 0.0 |
| 52 | china 18 in, brush | hit, choke | -32.7 | -2.2 | 16 | 17.9 | 0.0 / 0.0 |
| 57 | second crash 17 in with rivets, brush | hit, choke | -32.7 | -0.0 | 16 | 19.1 | 0.0 / 0.0 |
| 60 | hi-hat closed, brush (a little looser than 42) | hit | -22.2 | +0.7 | 20 | 21.7 | 0.0 / 0.0 |
| 61 | hi-hat loosely closed, brush | hit | -19.0 | +1.2 | 20 | 26.5 | 0.0 / 0.0 |
| 62 | hi-hat quarter open, brush | hit | -19.2 | +2.3 | 16 | 14.1 | 0.0 / 0.0 |
| 63 | hi-hat half open, brush | hit | -19.3 | +3.7 | 16 | 8.0 | 0.0 / 0.0 |
| 64 | hi-hat foot splash (pedal closed and let go) | hit | -20.7 | +1.7 | 16 | 15.6 | 0.0 / 0.0 |
| 65 | second ride 19 in with rivets, brush | hit, choke | -32.8 | -8.4 | 16 | 12.1 | 0.0 / 0.0 |

Not there with brushes, and refused: 40 (no rimshot), 53 (no bell: only the bow was recorded), 55 (no splash), 59 and 66.
The kicks, the pedal and the foot splash are played with the feet, the sidestick with a stick: the same recordings as in
`drumkit`.

## Articulations and params

| articulation | keys | what it does |
| --- | --- | --- |
| `hit` | all | one stroke; it rings out, the event's duration is ignored. Velocity sets the level and which recorded takes are used |
| `choke` | cymbals (49 to 59, 65) | a hit that a hand damps at the event's END. `params {"choke": seconds}` on a `hit` does the same that long after the stroke, `{"choke": true}` at the event's end. A choke also damps the strokes still ringing on that cymbal (ride bow, bell and edge are one cymbal) |
| `roll` | sticks 38 | a closed (buzz) roll for the event's duration; it follows `velocity x expr`, so a crescendo is written with `expr`. It ends on the event's end: put the closing hit there |
| `roll` | brushes 38 | the brush fluttered on the head (a recording), same rules |
| `roll` | jazz 38, 73 | the recorded closed rolls in five dynamics, same rules (see "drumkit_jazz: the recorded rolls") |
| `swish` | brushes 38, 43 | one sweep of the brush: rises over the first third (0.05 to 0.5 s), falls to the event's end and runs out over half its length more (0.1 to 0.6 s). With `expr` the level follows `velocity x expr` instead. A new swish on the same drum takes over from the last one within 0.3 s |

**The hi-hat is one instrument.** A stroke on a more closed hat stops every more open stroke still ringing; the pedal (44)
stops them all; the foot splash (64) closes first and then rings; an open stroke stops nothing. Order of openness:
42 tight, 60 closed, 61 loose, 62 quarter, 63 half, 46 open. The ring dies with a time constant of 25 ms (60 dB in 0.17 s).
**The kick** damps its own previous stroke (8 ms), as a beater on a head still moving does.
**Cymbals** carry a limited number of ringing strokes each (ride bow 5, bell 4, edge 6, crash 4, china 4: the limits of
the library's own player); the oldest gives way over 0.3 s when a newer one lands.

`max_polyphony` 8 (two hands, two feet, and notes held for a choke, a roll or a sweep), `tail` 8.0 s.
Option: `create("drumkit", perspective="drummer")` mirrors the picture (default: seen from the audience).

## The microphone mix

One stereo kit, made from the close microphones and the overheads. There is no room microphone in this library.

**Gains: the defaults of the library's own player** (`Programs/default/01-full.sfz`: `amplitude_ccN` x `set_ccN` / 127),
set by people who could hear the kit. Drums are mostly close, cymbals mostly overheads:

| piece | close (dB) | overheads (dB) |
| --- | --- | --- |
| kick | -2.1 | off: the kick is mono and centred, as in the player's default |
| snare, every stroke, brushes too | bottom -2.1, top -10.0 | -6.5 |
| toms | -2.1 | -5.2 |
| hi-hat, pedal | -5.2 (brushes -4.0) | -5.2 (brushes -4.0) |
| crash, china | -13.1 (brushes -10.0) | -5.2 (brushes -2.1) |
| ride, cymbals with rivets | -14.5 (brushes -10.0) | -6.5 (brushes -2.1) |
| stack | -17.2 | -9.2 |

**The picture is the audience's.** The overheads are recorded from the drummer's seat (hi-hat left, floor toms right).
Their two channels are swapped, so the kit is seen from the hall like every other instrument of the orchestra: hi-hat and
crash to the right, the toms and the ride to the left.

**Each close microphone is panned where the overheads show the piece**, so the two microphones agree. The position is
measured on the two loudest layers of every piece: pan = 0.3 x (ms the left overhead leads) + 0.05 x (dB it is louder),
mirrored.

| piece | left overhead leads (ms) | left overhead louder (dB) | pan of the close microphone (audience, -1 left .. +1 right) |
| --- | --- | --- | --- |
| kick | (overheads not used) | | 0 |
| snare | +0.07 | -1.3 | 0 (the overheads' 1.3 dB lean is trimmed away) |
| hi-hat | +1.15 | +1.0 | +0.40 |
| tom 14 in | -0.11 | -1.9 | -0.13 |
| tom 15 in | -1.26 | -3.0 | -0.53 |
| tom 18 in | -1.51 | -3.6 | -0.63 |
| tom 22 in | -2.34 | -2.6 | -0.80 (the formula gives -0.83) |
| crash | +0.77 | +1.9 | +0.33 |
| china | -0.33 | -1.9 | -0.19 (the two measures of its position disagree) |
| ride | -0.54 (bell -0.90) | -0.9 (edge -5.1) | -0.30 |
| crash with rivets | +0.77 | -1.0 | +0.18 |
| ride with rivets | -0.92 | -5.5 | -0.55 |
| stack | +0.27 | -3.0 | -0.07 |

What comes out (right minus left, first 300 ms): kick 0.0 dB, snare strokes within 0.22 dB, hi-hat +1.0 to +2.3 dB, crash
+1.1, toms -2.1 (14 in), -8.6 (15 in), -9.2 (18 in), -12.8 dB (22 in), ride -1.4, china -2.4, ride with rivets -6.8.
The numbers per key are in the key maps above.

**The microphones' time relation is kept.** The library's files of one take start at the same instant; the overheads
arrive after the close microphone: snare 2.9 ms, toms 2.4 to 2.8 ms, hi-hat 1.9 ms, ride 1.6 to 2.0 ms, china 1.3 ms,
crash 1.1 ms. The files are added sample for sample, the sum is converted to 48 kHz, and only then cut at its first
arrival. The test rebuilds five takes from the files on its own and finds the prepared take identical under one common
shift (difference below -200 dB).

**Nothing cancels.** No polarity was changed. Band by band, the mix's energy against the summed energy of its
microphones lies between +1.2 and -3.8 dB (the -3.8 dB: sidestick, 40 to 150 Hz, where it has almost nothing).

No reverb, no equaliser, no compressor. The only processing: 44.1 to 48 kHz, a 1 ms fade before the first arrival, a
fade at the end of long tails (cymbals are cut at 6 to 8 s, see the self-critique), the headroom limiter for the very
hardest strokes, and a safety limiter when strokes coincide.

## Levels

**Velocity.** Level = (v/96)^1.6 below 96 and (v/96)^1.2 above: the law of the `drums` folder, so all percussion answers
velocity alike. v30 is -16.2 dB, v64 -5.6 dB, v127 +2.9 dB; from v8 to v127 the loudness rises 37.4 to 37.5 dB on every key.

**Velocity also chooses the recording.** Every take of a stroke (all layers, all alternates) lies in one pool sorted by
its own measured loudness. The loudest takes are velocity 127. A hit asks for a loudness; the six takes recorded nearest
to it (within 3 dB) are candidates, one is drawn (never the one just used) and trimmed to the exact level, then scattered
by 0.25 dB (1 sigma). Why not by layer label: within one labelled layer the takes differ by up to 6.6 dB, and in four
strokes a layer is not louder than the one below it (snare layers 3 and 4 are both -32.5 LUFS). Below the softest take
only the level falls.

**Reference.** The snare (38) at velocity 96 is -21.0 LUFS momentary-max: the CONTRACT's -20 +-2. The rack toms sit on the
same level.

**The kit's balance is the recordings'.** Everything that is not a drum keeps the level it has relative to the snare when
both are played as hard as they were recorded, in the player's microphone mix: closed hi-hat -11.3 dB, crash -10.5 dB,
ride -12.6 dB, rimshot -5.7 dB (a short crack measures low on a 400 ms meter; its peak at velocity 127 is -4.3 dBFS).
This is the one thing no measurement can stand in for an ear, so the people who mixed the library decide it.

**Exception: the short low drums sit lower.** The CONTRACT wants a drum at -20 +-2 LUFS at velocity 96 and its peak under
-3 dBFS at velocity 127. A short, damped low drum has too much crest for both: the kick's peak stands 18.5 dB over its
momentary loudness, 14.5 dB would be allowed. Holding both numbers took 9.9 dB of limiting on the kick's attack, 7.1 dB on
the undamped kick and 6.5 dB on the 22 in tom (measured). That flattens the drum. So these drums are set lower, by just
enough that their four loudest takes need no more than 3 dB at velocity 127:

| drum | level at v96 (LUFS) | re the snare (dB) | in the library's own mix (dB) | peak at v96 re the snare's (dB) |
| --- | --- | --- | --- | --- |
| kick (36) | -23.5 | -2.5 | -2.0 | +0.1 |
| kick, undamped (35) | -23.0 | -2.0 | -3.8 | +0.7 |
| tom 22 in (41) | -24.0 | -3.0 | -2.5 | 0.0 |
| tom 18 in (43) | -22.0 | -1.0 | +0.2 | |
| brush kit as a whole | -22.0 (tap, toms) | -1.0 | | |

They are peak-matched to the snare, which is how the library's own mix has them. The precedent is the taiko's rim click
(`drums`: -28 LUFS, peak-matched). The brush tap would need 5.6 dB at velocity 127; the brush kit is set 1 dB lower, on the
lower edge of the CONTRACT's window, and its tap still loses 4.1 dB at velocity 127 (its spikiest take 6.3 dB) and is
touched from velocity 88 on. Brushes are rarely played that hard.

**Headroom.** A stroke is limited only when it would pass -3.3 dBFS. With sticks no take is touched below velocity 99
(18 in tom; kick from 112, snare from 109); with brushes the tap from 88 and the pedal from 96. The limiter holds a few
milliseconds round the peak (2 ms look, 1.5 ms smoothing). Limiting an attack also lowers the loudness, so threshold and
gain are solved together: the stroke still lands on its level. The key maps give the limiting at velocity 112 and 127 as
the mean of a key's four loudest takes: at most 2.8 dB with sticks (kick); the spikiest single take loses 3.6 dB (15 in
tom). Every single stroke at velocity 127 peaks at -3.3 dBFS or lower (test: worst of four per key).

**When strokes coincide** the sum can pass the ceiling, so the kit ends in a safety limiter at -1.8 dBFS (3 ms look-ahead,
80 ms release). Measured: rock beat 0 dB, swing 0 dB, tom fill 0 dB, the roll's last bar into rimshot, kick and crash
1.8 dB (3.5 % of the samples), eight strokes at once at velocity 127: 7.6 dB. With brushes a loud rock beat: 1.5 dB on
15 % of the samples (the brush hi-hat is loud next to its tap).

### Velocity to loudness, `drumkit` (momentary-max LUFS, dry, mean of 3 seeds)

| key | sound | v8 | v16 | v32 | v48 | v64 | v80 | v96 | v108 | v120 | v127 | v8 to v127 (dB) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 35 | kick, undamped (long boom) | -57.7 | -48.0 | -38.4 | -32.8 | -28.8 | -25.7 | -23.1 | -21.9 | -20.8 | -20.2 | 37.5 |
| 36 | kick | -58.2 | -48.5 | -38.9 | -33.3 | -29.3 | -26.2 | -23.6 | -22.4 | -21.3 | -20.7 | 37.4 |
| 37 | sidestick (stick laid on the head, rim struc | -67.9 | -58.2 | -48.6 | -43.0 | -39.0 | -35.9 | -33.4 | -32.1 | -31.0 | -30.4 | 37.5 |
| 44 | hi-hat pedal (chik) | -62.6 | -52.9 | -43.3 | -37.7 | -33.7 | -30.6 | -28.0 | -26.8 | -25.7 | -25.1 | 37.5 |
| 64 | hi-hat foot splash (pedal closed and let go) | -62.1 | -52.5 | -42.9 | -37.2 | -33.2 | -30.1 | -27.6 | -26.4 | -25.3 | -24.7 | 37.5 |
| 38 | snare, centre | -55.7 | -46.0 | -36.4 | -30.8 | -26.8 | -23.7 | -21.1 | -19.9 | -18.8 | -18.2 | 37.5 |
| 39 | snare, off-centre near the edge (thinner, mo | -63.6 | -54.0 | -44.4 | -38.7 | -34.7 | -31.6 | -29.1 | -27.9 | -26.8 | -26.2 | 37.5 |
| 40 | snare rimshot | -61.4 | -51.8 | -42.1 | -36.5 | -32.5 | -29.4 | -26.8 | -25.6 | -24.5 | -23.9 | 37.5 |
| 41 | floor tom 22 in (lowest) | -58.7 | -49.0 | -39.4 | -33.8 | -29.8 | -26.7 | -24.1 | -22.9 | -21.8 | -21.2 | 37.5 |
| 42 | hi-hat closed tight | -67.0 | -57.3 | -47.7 | -42.1 | -38.1 | -35.0 | -32.4 | -31.2 | -30.1 | -29.5 | 37.5 |
| 43 | floor tom 18 in | -56.7 | -47.0 | -37.4 | -31.8 | -27.8 | -24.7 | -22.1 | -20.9 | -19.8 | -19.2 | 37.5 |
| 45 | rack tom 15 in | -55.7 | -46.0 | -36.4 | -30.8 | -26.8 | -23.7 | -21.1 | -19.9 | -18.8 | -18.2 | 37.5 |
| 46 | hi-hat open | -62.8 | -53.1 | -43.5 | -37.9 | -33.9 | -30.8 | -28.2 | -27.0 | -25.9 | -25.3 | 37.4 |
| 47 | rack tom 15 in (the same drum as 45) | -55.7 | -46.0 | -36.4 | -30.8 | -26.8 | -23.7 | -21.1 | -19.9 | -18.8 | -18.2 | 37.5 |
| 48 | rack tom 14 in | -55.7 | -46.0 | -36.4 | -30.8 | -26.8 | -23.7 | -21.1 | -19.9 | -18.8 | -18.2 | 37.5 |
| 49 | crash 17 in | -66.1 | -56.5 | -46.9 | -41.2 | -37.2 | -34.1 | -31.6 | -30.4 | -29.3 | -28.7 | 37.4 |
| 50 | rack tom 14 in (the same drum as 48) | -55.7 | -46.0 | -36.4 | -30.8 | -26.8 | -23.7 | -21.1 | -19.9 | -18.8 | -18.2 | 37.5 |
| 51 | ride 22 in, bow | -68.3 | -58.7 | -49.0 | -43.4 | -39.4 | -36.3 | -33.8 | -32.5 | -31.4 | -30.9 | 37.5 |
| 52 | china 18 in | -63.5 | -53.9 | -44.3 | -38.6 | -34.6 | -31.5 | -29.0 | -27.8 | -26.7 | -26.1 | 37.5 |
| 53 | ride bell | -70.4 | -60.8 | -51.2 | -45.5 | -41.5 | -38.4 | -35.9 | -34.7 | -33.6 | -33.0 | 37.5 |
| 55 | splash (the crash tuned up a fifth: smaller, | -67.2 | -57.6 | -47.9 | -42.3 | -38.3 | -35.2 | -32.7 | -31.4 | -30.4 | -29.8 | 37.4 |
| 57 | second crash 17 in, with rivets (sizzle) | -65.2 | -55.5 | -45.9 | -40.3 | -36.3 | -33.2 | -30.6 | -29.4 | -28.3 | -27.7 | 37.4 |
| 59 | ride crashed on its edge (a big dark crash) | -68.7 | -59.1 | -49.5 | -43.8 | -39.8 | -36.7 | -34.2 | -33.0 | -31.9 | -31.3 | 37.5 |
| 60 | hi-hat closed (a little looser than 42) | -66.0 | -56.3 | -46.7 | -41.1 | -37.1 | -34.0 | -31.4 | -30.2 | -29.1 | -28.5 | 37.4 |
| 61 | hi-hat loosely closed (sizzling) | -64.4 | -54.8 | -45.2 | -39.5 | -35.5 | -32.4 | -29.9 | -28.7 | -27.6 | -27.0 | 37.5 |
| 62 | hi-hat quarter open | -62.8 | -53.1 | -43.5 | -37.9 | -33.9 | -30.8 | -28.2 | -27.0 | -25.9 | -25.3 | 37.5 |
| 63 | hi-hat half open | -60.7 | -51.0 | -41.4 | -35.8 | -31.8 | -28.7 | -26.1 | -24.9 | -23.8 | -23.2 | 37.5 |
| 65 | second ride 19 in, with rivets (sizzle), bow | -68.4 | -58.7 | -49.1 | -43.5 | -39.5 | -36.4 | -33.8 | -32.6 | -31.5 | -30.9 | 37.5 |
| 66 | cymbal stack (short, trashy accent) | -63.7 | -54.1 | -44.4 | -38.8 | -34.8 | -31.7 | -29.2 | -27.9 | -26.8 | -26.2 | 37.5 |

### Velocity to loudness, `drumkit_brushes`

The kicks are the same as above.

| key | sound | v8 | v16 | v32 | v48 | v64 | v80 | v96 | v108 | v120 | v127 | v8 to v127 (dB) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 37 | sidestick (stick laid on the head, rim struc | -61.1 | -51.5 | -41.9 | -36.2 | -32.2 | -29.1 | -26.6 | -25.4 | -24.3 | -23.7 | 37.5 |
| 44 | hi-hat pedal (chik) | -55.8 | -46.2 | -36.5 | -30.9 | -26.9 | -23.8 | -21.3 | -20.1 | -18.9 | -18.4 | 37.5 |
| 64 | hi-hat foot splash (pedal closed and let go) | -55.4 | -45.7 | -36.1 | -30.5 | -26.5 | -23.4 | -20.8 | -19.6 | -18.5 | -17.9 | 37.4 |
| 38 | snare, brush tap | -56.7 | -47.0 | -37.4 | -31.8 | -27.8 | -24.7 | -22.1 | -20.9 | -19.8 | -19.2 | 37.5 |
| 39 | snare, brush dig (pressed into the head, sta | -68.5 | -58.8 | -49.2 | -43.5 | -39.5 | -36.5 | -33.9 | -32.7 | -31.6 | -31.0 | 37.5 |
| 41 | floor tom 22 in (lowest), brush | -56.7 | -47.0 | -37.4 | -31.8 | -27.8 | -24.7 | -22.1 | -20.9 | -19.8 | -19.2 | 37.5 |
| 42 | hi-hat closed tight, brush | -57.6 | -48.0 | -38.4 | -32.8 | -28.8 | -25.6 | -23.1 | -21.9 | -20.8 | -20.2 | 37.5 |
| 43 | floor tom 18 in, brush | -56.7 | -47.0 | -37.4 | -31.8 | -27.8 | -24.7 | -22.1 | -20.9 | -19.8 | -19.2 | 37.5 |
| 45 | rack tom 15 in, brush | -56.7 | -47.0 | -37.4 | -31.8 | -27.8 | -24.7 | -22.1 | -20.9 | -19.8 | -19.2 | 37.5 |
| 46 | hi-hat open, brush | -63.2 | -53.5 | -43.9 | -38.3 | -34.3 | -31.2 | -28.6 | -27.4 | -26.3 | -25.7 | 37.5 |
| 47 | rack tom 15 in, brush (the same drum as 45) | -56.7 | -47.0 | -37.4 | -31.8 | -27.8 | -24.7 | -22.1 | -20.9 | -19.8 | -19.2 | 37.5 |
| 48 | rack tom 14 in, brush | -56.7 | -47.0 | -37.4 | -31.8 | -27.8 | -24.7 | -22.1 | -20.9 | -19.8 | -19.2 | 37.5 |
| 49 | crash 17 in, brush on the bow (soft) | -75.8 | -66.2 | -56.5 | -50.9 | -46.9 | -43.8 | -41.3 | -40.0 | -38.9 | -38.3 | 37.5 |
| 50 | rack tom 14 in, brush (the same drum as 48) | -56.7 | -47.0 | -37.4 | -31.8 | -27.8 | -24.7 | -22.1 | -20.9 | -19.8 | -19.2 | 37.5 |
| 51 | ride 22 in, brush | -70.8 | -61.1 | -51.5 | -45.9 | -41.9 | -38.8 | -36.2 | -35.0 | -33.9 | -33.3 | 37.4 |
| 52 | china 18 in, brush | -67.3 | -57.7 | -48.1 | -42.5 | -38.5 | -35.4 | -32.8 | -31.6 | -30.5 | -29.9 | 37.4 |
| 57 | second crash 17 in with rivets, brush | -67.3 | -57.7 | -48.1 | -42.4 | -38.4 | -35.3 | -32.8 | -31.6 | -30.5 | -29.9 | 37.5 |
| 60 | hi-hat closed, brush (a little looser than 4 | -56.9 | -47.2 | -37.6 | -32.0 | -28.0 | -24.9 | -22.4 | -21.1 | -20.0 | -19.4 | 37.5 |
| 61 | hi-hat loosely closed, brush | -53.6 | -44.0 | -34.4 | -28.7 | -24.7 | -21.6 | -19.1 | -17.9 | -16.8 | -16.2 | 37.5 |
| 62 | hi-hat quarter open, brush | -53.9 | -44.3 | -34.7 | -29.0 | -25.0 | -21.9 | -19.4 | -18.2 | -17.1 | -16.5 | 37.5 |
| 63 | hi-hat half open, brush | -54.0 | -44.4 | -34.8 | -29.1 | -25.1 | -22.0 | -19.5 | -18.2 | -17.1 | -16.6 | 37.5 |
| 65 | second ride 19 in with rivets, brush | -67.5 | -57.9 | -48.2 | -42.6 | -38.6 | -35.5 | -33.0 | -31.7 | -30.6 | -30.0 | 37.4 |

| sweep (1.5 s) | v30 | v50 | v70 | v90 | v110 | v127 |
| --- | --- | --- | --- | --- | --- | --- |
| 38 snare, brush tap: sweep 1.5 s | -48.8 | -41.8 | -37.8 | -33.7 | -31.6 | -29.8 |
| 43 floor tom 18 in, brush: sweep 1.5 s | -38.7 | -30.5 | -26.5 | -23.5 | -20.3 | -19.5 |

The brush crash is 19 dB under the tap: a brush on a crash's bow is that soft. The sweeps are the mean of four seeds; the
loud ones are uneven by nature (the recording swings by 12 dB).

## Timing

The first arrival of every hit (first sample above -30 dB of the stroke's early peak) lands on the event: worst case
0.04 ms over every key at four velocities, both ids. That first arrival is the close microphone's. The level comes within
6 dB of its early maximum 0.3 to 2.9 ms later with sticks (the overheads arrive then, as recorded; a kick 3.6 to 5.4 ms:
the first swing of the head) and 1.4 to 6.4 ms later with brushes (the wires land one after another). A roll's first
stroke is on the event; a sweep begins at the event and is silent before it.

## The roll (sticks, key 38)

Big Rusty has no recorded roll, so it is built from single strokes, and its structure is taken from a recording.
Measured on Virtuosity Drums' continuous snare roll (close microphone, the envelope above 1.5 kHz): hands alternate at
17.4 strokes a second, one hand a little weaker (a pulse at 8.7 Hz, 17 to 25 dB over the median line), and every stroke is
a buzz of rebounds about 12 ms apart. Ours: 17.4 strokes a second, the second hand at 0.86 of the first, rebounds 12, 24,
36 and 47 ms after each stroke at 0.80, 0.66, 0.55 and 0.46 of its velocity: 87 impacts a second. A drum has one head: each
impact takes the ring of the earlier ones away (time constant 20 ms) instead of adding to it. Stroke velocity is 0.51 of
the written dynamic, so the steady roll sits 0.5 to 1.1 dB under a hit of the same velocity. Each impact is a take of the
snare chosen for its own velocity, never the same twice running.

Measured: pulse at 17.4 Hz and at 8.7 Hz (+16 dB), evenness 1.1 to 1.3 dB (momentary loudness, max minus min), a pp to ff
crescendo rises 18.0 dB without a dip over 0.53 dB, no gap before a hit on the roll's end.

## How it is built

* `drumkit_prep.py`: the catalogue (which files make a stroke, which microphones at which gain and position) and the
  preparation: mix at 44.1 kHz, convert, cut at the first arrival, fade the tail, measure every take (momentary-max
  loudness, peak). Prepared audio is cached in `music/.cache/drumkit/<hash>/` (float32, memory-mapped). **The hash is that
  of `drumkit_prep.py` itself**, so the cache follows the code; rendering code can change without rebuilding. 47 strokes,
  1,028 takes from 2,156 library files, 3,413 s of audio, 1.3 GB; built on first use, a few seconds per stroke, about a
  minute for everything.
* `drumkit_engine.py`: the pools, the headroom solver, the stopping rules (hi-hat, kick, cymbal limits, chokes), the
  limiters.
* `instrument.py`: the two key maps, hits, the stick roll, the brush sweep and flutter.
* `drumkit_patterns.py`: grooves for the auditions and tests.
* `drumkit_jazz_prep.py` and what the other modules gained for the jazz kit: see "drumkit_jazz: how it is built".

Speed and memory: a 10 minute rock beat (3,903 events) renders in 2.8 s with 1.2 GB at peak.

Sources: **Karoryfer Big Rusty Drums 1.100, CC0 1.0** (`library("big_rusty_drums")`, pinned in `music/libraries.json`);
for `drumkit_jazz` **Versilian Studios and Karoryfer Samples, Virtuosity Drums 0.925, CC0 1.0**
(`library("virtuosity_drums")`, pinned there too).
Everything else is our own code. Three functions follow the `drums` folder's methods and are written again here, because
instrument folders do not import each other: `fade_tail`, `limit_peaks`, `bus_limit`.

### The prepared strokes

| stroke | layers | takes | prepared audio (s) | softest .. loudest take (LUFS) | loudest peak (dBFS) |
| --- | --- | --- | --- | --- | --- |
| kick | 14 | 56 | 55 | -42.9 .. -20.6 | -2.1 |
| kick_open | 6 | 24 | 80 | -36.6 .. -22.2 | -4.1 |
| sidestick | 4 | 16 | 20 | -52.1 .. -29.5 | -13.9 |
| snare | 10 | 40 | 42 | -41.5 .. -18.3 | -2.6 |
| snare_edge | 7 | 28 | 40 | -58.7 .. -25.9 | -10.2 |
| rimshot | 6 | 24 | 25 | -40.7 .. -24.0 | -4.5 |
| tom14 | 6 | 24 | 45 | -37.6 .. -21.8 | -6.5 |
| tom15 | 7 | 28 | 45 | -36.4 .. -19.7 | -3.1 |
| tom18 | 8 | 32 | 54 | -38.2 .. -18.3 | -0.9 |
| tom22 | 7 | 28 | 76 | -37.4 .. -20.8 | -1.5 |
| hat_tight | 8 | 32 | 34 | -47.8 .. -29.8 | -7.2 |
| hat_closed | 6 | 24 | 28 | -46.7 .. -28.6 | -6.1 |
| hat_loose | 6 | 24 | 41 | -42.0 .. -26.4 | -6.7 |
| hat_quarter | 4 | 16 | 32 | -38.5 .. -25.5 | -6.3 |
| hat_half | 4 | 16 | 56 | -38.6 .. -23.0 | -4.8 |
| hat_open | 6 | 24 | 144 | -41.6 .. -24.7 | -6.0 |
| hat_pedal | 5 | 20 | 27 | -36.6 .. -25.3 | -8.4 |
| hat_splash | 4 | 16 | 72 | -40.7 .. -25.1 | -13.4 |
| crash | 5 | 20 | 160 | -42.1 .. -28.5 | -10.2 |
| splash | 5 | 20 | 90 | -43.1 .. -29.7 | -11.0 |
| china | 5 | 20 | 130 | -40.6 .. -25.5 | -13.6 |
| ride | 10 | 30 | 210 | -53.1 .. -30.6 | -8.0 |
| ride_bell | 4 | 16 | 96 | -45.8 .. -32.9 | -11.2 |
| ride_edge | 4 | 16 | 128 | -48.8 .. -31.5 | -20.0 |
| sizzle_crash | 6 | 24 | 168 | -41.3 .. -26.8 | -17.8 |
| sizzle_ride | 10 | 30 | 210 | -46.5 .. -30.8 | -11.1 |
| stack | 6 | 24 | 42 | -41.5 .. -26.7 | -15.5 |
| b_snare | 8 | 32 | 42 | -53.5 .. -25.9 | -7.3 |
| b_dig | 5 | 20 | 29 | -65.0 .. -37.1 | -22.0 |
| b_tom14 | 5 | 20 | 35 | -51.3 .. -28.7 | -13.9 |
| b_tom15 | 5 | 20 | 35 | -52.1 .. -30.0 | -12.6 |
| b_tom18 | 5 | 20 | 38 | -48.9 .. -25.7 | -8.6 |
| b_tom22 | 5 | 20 | 39 | -44.7 .. -24.4 | -6.7 |
| b_hat_tight | 5 | 20 | 24 | -45.9 .. -25.8 | -10.4 |
| b_hat_closed | 5 | 20 | 29 | -47.3 .. -25.6 | -14.2 |
| b_hat_loose | 5 | 20 | 32 | -49.1 .. -22.6 | -12.7 |
| b_hat_quarter | 4 | 16 | 31 | -37.6 .. -23.4 | -13.9 |
| b_hat_half | 4 | 16 | 72 | -31.4 .. -23.5 | -13.3 |
| b_hat_open | 4 | 16 | 96 | -44.9 .. -31.6 | -19.4 |
| b_crash | 4 | 16 | 88 | -55.0 .. -45.4 | -29.4 |
| b_china | 4 | 16 | 88 | -54.4 .. -36.5 | -26.6 |
| b_ride | 4 | 16 | 88 | -53.7 .. -39.8 | -26.7 |
| b_sizzle_crash | 4 | 16 | 88 | -55.1 .. -36.0 | -26.3 |
| b_sizzle_ride | 4 | 16 | 88 | -48.9 .. -36.8 | -19.9 |
| b_stir_snare | 4 | 16 | 148 | -50.8 .. -35.3 | -19.9 |
| b_flutter_snare | 1 | 4 | 24 | -34.6 .. -33.0 | -20.9 |
| b_stir_tom18 | 4 | 16 | 148 | -47.1 .. -25.4 | -6.9 |

## Tests

`python music/vo.py test drumkit`: 1,486 rows, 0 failures, 57 to 82 s. 856 of the rows are the two Big Rusty ids
(the table below; not one of them changed when the jazz kit was added), 630 are `drumkit_jazz` (its own table
further down). Prepared-stroke cache `601b20eed9d9`.

| what | result |
| --- | --- |
| key maps | both ids registered; every key named; the 19 General MIDI keys of the brief present; 14 impossible notes refused |
| timing | first arrival within 0.04 ms of the event, every key, four velocities |
| levels | every key within 0.2 dB of its target at velocity 96; drums inside the CONTRACT's window, three documented exceptions |
| velocity | 10 velocities per key: loudness rises at every step (smallest 0.57 dB); a harder stroke plays a louder recording |
| headroom | every key at velocity 127 peaks at -3.3 dBFS or lower; limiting of the four loudest takes at most 2.9 dB (brush tap 4.1 dB) |
| repeats | sixteenth-note runs: no take twice in a row, 4 to 6 takes in play, successive attacks correlate 0.11 to 0.54 (kick 0.94: a pedal is that even), level spread 0.8 to 1.5 dB |
| hi-hat | an open hat stopped by a closed stroke or the pedal: 65 to 70 dB down a second later; 56 pairs of openness checked against the rule |
| cymbals | choke: 47 to 54 dB down 0.35 s after the hand, no click (score at most 0.2 dB); params equal the articulation; an earlier stroke is damped too; the other cymbals ring on |
| roll, sweep, flutter | see above; the flutter's evenness 3.4 dB against the recording's own 3.6 dB |
| stereo | kick 0.0 dB, snare 0.1 dB, hi-hat right, toms left in order, ride left, crash right; `perspective="drummer"` is the same performance with the channels swapped |
| grooves | same seed same samples, another seed differs, peak at -1.8 dBFS or lower, no DC, no clicks outside strokes, silent ends |
| battery | `core.testkit.standard_battery` once per key: dynamics, headroom, DC, clicks at note-off |

Two checks measure differently from the battery, and say so in their names. Release "no re-swell" uses 250 ms windows
instead of 50 ms: a two-headed tom and a cymbal's close partials beat, which 50 ms windows read as rises of 4 to 8 dB
(nothing here adds gain over time). One exception remains: the brushed crash with rivets, whose rivets rattle in bursts
3 to 4.4 s after the stroke, below -60 dBFS (4.6 dB; limit 8 dB for that key).

`python music/vo.py golden`: 97/97 identical, after all 26 tracks of The Tithe were rendered again in this worktree with
this folder present. Nothing outside `music/instruments/drumkit/` is changed. Again on 2026-12-08 with the jazz kit in
the folder: every track rendered again and the piece rebuilt (`vo build the-tithe --app --force`, 336 s), 97/97.

## Iterations

**v1, the first complete kit.** Levels by a fixed limiter threshold per key. Measured: the kick at velocity 96 was
-22.5 LUFS against a target of -21, the brush tap at 127 was -19.7 against -18.1: limiting an attack takes loudness with
it. The roll: 13.5 strokes a second with three rebounds 19, 35 and 49 ms later, every stroke ringing freely.

**v2, loudness that holds, and a roll measured against a recording.**
* Threshold and gain solved together per take. After: every key within 0.6 dB of its target.
* The roll against the recorded one. Before: one pulse at 13.5 Hz, the envelope swinging 10.6 to 12.2 dB, level 0.8 to
  1.7 dB under a hit. The recording: pulses at 17.4 and 8.7 Hz, rebounds 12 ms apart, swing 15.5 dB. After: pulses at 17.4 Hz (+24 to
  +28 dB) and 8.7 Hz (+16 to +22 dB), swing 12.6 to 13.6 dB, level 0.5 to 1.5 dB under a hit. The remaining difference in
  swing is the drum's: a single stroke of this snare falls 7 to 12 dB in the 38 ms between strokes, the recorded one 12
  to 15 dB.
* A first table of the limiting showed what v2 cost: 10.0 dB off the kick's peak, 7.2 dB off the undamped kick, 6.5 dB off
  the 22 in tom, 5.6 dB off the brush tap, and up to 8.6 dB off soft snare takes that never come near the ceiling.

**v3, the attack left alone.**
* A stroke is limited only if it would pass the ceiling, and the short low drums sit lower (see "Levels"). After: no
  limiting below velocity 99 with sticks; at 127 kick 2.8 dB, undamped kick 2.7, 22 in tom 2.4, 18 in tom 2.5, snare 1.4,
  brush tap 4.1. At velocity 96 the drums keep their own crest: kick -5.8 dBFS, undamped kick -5.2, 22 in tom -5.9, level
  with the snare's -5.9 (v2 held every drum at -6.3 dBFS by limiting).
* The test's own time: 143 to 225 s depending on the machine's load, against a limit of 180. One numpy call in the limiter
  (the maximum over two channels) took 25 of 35 ms per render. After: 76 to 84 s.
* The stopping rules looked at every stroke for every stop; they now search only the strokes that can still sound, and the
  safety limiter works only round the samples over its threshold. A 10 minute beat: 8.1 s before the numpy fix, 2.8 s after.

Not iterated, because nothing could be measured against: the sweep's shape, the hi-hat's 25 ms, the pan formula's two
factors.

## Self-critique

**What could not be judged by ear: all of it.** The most consequential guesses:
* The balance between the pieces. It is the library player's default mix, not ours; whether a crash 10.5 dB under the snare
  on a 400 ms meter is right for a given piece only a listener can say. The composer has velocity to correct it.
* The roll. Its rate, its rebounds and its pulse are a recording's, its sound is not checked. A closed roll made of
  soft single strokes may sound like fast tapping rather than like a buzz.
* The sweep. A stretch of recorded brush noise under a curve we chose. It has no circle, no change of direction, and
  the tap that lands in the middle of a sweep does not interrupt it as a hand would.
* The headroom limiter at velocities over 100, and the safety limiter on a loud brush beat.
* The splash (55): the crash played a fifth higher. It is shorter and brighter by construction; whether it sounds like
  a splash is unknown.
* The picture: toms at -8.6 to -12.8 dB lean. The numbers follow the overheads' arrival times; the two factors of the
  formula are textbook trading values, not listening.

**What a drummer would miss.**
* Buzz strokes, drags and flams as recordings. A flam is two notes here; a ghost note is a soft hit, which is what the
  kit has (10 layers, 40 takes on the snare; Virtuosity's 36 layers would be finer).
* The hi-hat's pedal as a continuous thing. Six fixed openings and a stop: no gradual closing, no "bark" shaped by the
  foot, no strokes with the stick's shoulder (recorded in the library, not mapped).
* Sympathetic buzz: the snare wires answering the kick and the toms. The library recorded it (a microphone under the
  snare for every kick and tom stroke); it is off, as in the player's default.
* Cymbals that ring to the end. Tails are cut and faded at 6 to 8 s (brushed cymbals at 5.5 s, the foot splash and the
  splash at 4.5 s); a crash rings 10 to 13 s. A final crash ends early.
  A fast ride pattern keeps at most five strokes ringing. The choke is an envelope; the hand's grab, which the library
  recorded, is not used.
* Rimshots and rim clicks on the toms, mallets on toms and cymbals (recorded, not mapped), stick clicks for a count-in.
* A brush on the bell, a brush rimshot, sweeps on the other toms: not recorded.
* A jazz kit with brushes. This is a big rock kit; with brushes it stays one. The jazz kit of this folder
  (`drumkit_jazz`) was recorded with sticks only.

**Known weaknesses in numbers.**
* The kick, the undamped kick and the 22 in tom are 1 to 2 dB under the CONTRACT's window at velocity 96 (-23.0 to -24.0
  LUFS), by choice.
* The 22 in floor tom is almost entirely in the left channel (-12.8 dB): low frequencies on one side unless the mixer
  narrows the kit.
* The brush tap loses 4.1 dB of its peak at velocity 127 (its spikiest take 6.3 dB) and is limited from velocity 88 on.
* The cache is 1.3 GB, and the first render after a change to `drumkit_prep.py` waits about a minute.
* The recordings are 16 bit. Soft brush strokes on cymbals sink into the recording's own noise after 3 to 5 s (they are
  faded out at 5.5 s).
* The key level table rests on three seeds per velocity; the level scatter (0.25 dB) limits it to about 0.15 dB.

## drumkit_jazz: a smaller jazz kit beside the big one

A third id in this folder, and another kit in another room: Virtuosity Drums 0.925 (Versilian Studios and Karoryfer,
CC0). Austin McMahon plays the house kit of a Boston jazz venue with sticks: an open kick (fundamental 83 Hz), a
snare (182 Hz) recorded in 36 dynamics, with the wires on and off, a rack tom (181 Hz) and a floor tom (114 Hz), a
hi-hat, a ride, a flat ride and a crash, which was also recorded with a chain laid on it. Every stroke was recorded at
once on six microphone positions, 48 kHz 24 bit. This kit uses 1,236 of the library's 4,858 files.

The two Big Rusty ids are not touched by it. `drumkit_prep.py`, whose hash names their cache, is unchanged (cache
`601b20eed9d9` is still the one in use), 349 renders of the two ids made before the work began are bit-identical
after it, and all 856 rows of their test and every value of `calibration.json` are what they were (the test's run
time apart).

```
python music/instruments/drumkit/make_audition.py v3 drumkit_jazz    # audition/drumkit_jazz_v3.*
```

The audition (`audition/drumkit_jazz_v3.png` and `.json`; the WAVs and the PNG are not committed): every sound alone at
velocity 40, 80 and 118 (one key per sound, 35 of them), then a swing pattern with ride, hi-hat foot and comping
snare, a bossa with the cross-stick, a triplet fill round the toms, press rolls and a crescendo roll. 202.5 s, 252
events, momentary-max -16.4 LUFS, integrated -27.1 LUFS, peak -1.8 dBFS, no click outside a stroke. Short-term
loudness of the sections: swing -26.9 LUFS (with its final crash), bossa -28.9, fill -19.7, press rolls -25.1,
crescendo roll -23.4.

Nobody heard any of this either.

### drumkit_jazz: the key map

Keys 35 to 65 are `drumkit`'s wherever this kit has the sound, so a part written for one kit plays on the other (the
test renders drumkit's rock beat, swing, tom fill and crescendo roll on it). What only this kit has is on 67 to 80.
"v96" and "right - left" as in the tables above; "recorded dynamics x takes": the drums have up to 36 dynamics and
ONE take of each, the cymbals 3 or 4 dynamics and 4 takes of each.

| key | sound | articulations | v96 (LUFS) | right - left (dB) | recorded dynamics x takes | recorded span (dB) | limiting at v112 / v127 (dB) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 35 | kick with the snare's wires off (the same drum without their answer) | hit | -21.8 | +0.2 | 4 x 4 | 29.7 | 0.0 / 0.0 |
| 36 | kick, open (a jazz kick rings; the snare's wires answer it, as in the room) | hit | -21.8 | +0.2 | 4 x 4 | 30.1 | 0.0 / 0.0 |
| 37 | cross-stick (stick laid on the head, rim struck) | hit | -33.1 | +1.6 | 16 x 1 | 33.9 | 0.0 / 0.0 |
| 38 | snare, centre | hit, roll | -21.8 | +0.5 | 36 x 1 | 33.7 | 0.5 / 2.5 |
| 39 | snare, off-centre (thinner, more ring) | hit | -22.7 | +0.4 | 36 x 1 | 44.0 | 0.0 / 0.0 |
| 40 | snare rimshot | hit | -24.5 | +1.1 | 12 x 1 | 22.0 | 0.0 / 0.1 |
| 41 | floor tom | hit | -21.8 | -1.1 | 16 x 1 | 29.0 | 0.0 / 0.3 |
| 42 | hi-hat closed | hit | -33.7 | +1.8 | 4 x 4 | 30.8 | 0.0 / 0.0 |
| 43 | floor tom (the same drum as 41) | hit | -21.8 | -1.1 | 16 x 1 | 29.0 | 0.0 / 0.3 |
| 44 | hi-hat pedal (chick) | hit | -43.3 | +1.9 | 3 x 4 | 12.5 | 0.0 / 0.0 |
| 45 | rack tom (the same drum as 48) | hit | -21.8 | +1.2 | 16 x 1 | 27.1 | 0.0 / 0.0 |
| 46 | hi-hat open | hit | -27.2 | +2.1 | 4 x 3 | 30.0 | 0.0 / 0.1 |
| 47 | rack tom (the same drum as 48) | hit | -21.8 | +1.2 | 16 x 1 | 27.1 | 0.0 / 0.0 |
| 48 | rack tom | hit | -21.8 | +1.2 | 16 x 1 | 27.1 | 0.0 / 0.0 |
| 49 | crash | hit, choke | -26.6 | -1.5 | 3 x 4 | 17.5 | 0.0 / 0.0 |
| 50 | rack tom (the same drum as 48) | hit | -21.8 | +1.2 | 16 x 1 | 27.1 | 0.0 / 0.0 |
| 51 | ride, bow | hit, choke | -38.6 | -3.0 | 3 x 4 | 21.1 | 0.0 / 0.0 |
| 53 | ride bell | hit, choke | -35.6 | -2.2 | 3 x 3 | 20.7 | 0.0 / 0.0 |
| 55 | splash (the crash tuned up a fifth: smaller, shorter; the kit has no splash cymbal) | hit, choke | -27.1 | -1.2 | 3 x 4 | 17.5 | 0.0 / 0.0 |
| 57 | crash with a chain laid on it (sizzle; the same cymbal as 49) | hit, choke | -26.6 | -1.6 | 3 x 4 | 20.9 | 0.0 / 0.0 |
| 59 | flat ride crashed on its edge (a dark crash; the same cymbal as 65) | hit, choke | -28.0 | +3.6 | 4 x 1 | 3.4 | 0.0 / 0.0 |
| 60 | hi-hat closed (the same as 42: this hat was recorded closed in one way) | hit | -33.7 | +1.8 | 4 x 4 | 30.8 | 0.0 / 0.0 |
| 61 | hi-hat half open (the same as 62) | hit | -29.0 | +1.6 | 4 x 4 | 20.1 | 0.0 / 0.0 |
| 62 | hi-hat half open (it rings as long as drumkit's quarter open) | hit | -29.0 | +1.6 | 4 x 4 | 20.1 | 0.0 / 0.0 |
| 63 | hi-hat three-quarters open (it rings as long as drumkit's half open) | hit | -26.9 | +1.7 | 4 x 4 | 21.3 | 0.0 / 0.0 |
| 64 | hi-hat foot splash (pedal closed and let go) | hit | -45.4 | +1.8 | 1 x 4 | 0.4 | 0.0 / 0.0 |
| 65 | flat ride (a second ride without a bell), bow | hit, choke | -37.7 | +2.4 | 3 x 4 | 17.1 | 0.0 / 0.0 |
| 67 | snare flam (a recording: the grace note sounds before the event, the main stroke on it) | hit | -25.8 | +0.5 | 12 x 1 | 33.6 | 0.0 / 0.0 |
| 68 | snare buzz stroke (the stick pressed into the head: a very short roll) | hit | -27.1 | +0.1 | 12 x 1 | 35.9 | 0.0 / 0.0 |
| 69 | snare, hand-muted (the other hand lies on the head: a dead stroke) | hit | -28.7 | +0.9 | 16 x 1 | 39.9 | 0.0 / 0.0 |
| 70 | snare, half-muted | hit | -25.6 | +0.7 | 16 x 1 | 41.5 | 0.0 / 0.0 |
| 71 | stick shot (one stick strikes the other, which rests on the head) | hit | -30.9 | +1.4 | 8 x 1 | 27.2 | 0.0 / 0.0 |
| 72 | stick shot in the cross-stick position | hit | -36.3 | +1.3 | 16 x 1 | 50.7 | 0.0 / 0.0 |
| 73 | snare with the wires off, centre | hit, roll | -21.4 | -0.0 | 12 x 1 | 22.3 | 0.0 / 0.0 |
| 74 | snare with the wires off, off-centre | hit | -23.7 | +0.1 | 12 x 1 | 25.9 | 0.0 / 0.0 |
| 75 | rack tom, off-centre | hit | -29.3 | +1.3 | 16 x 1 | 24.1 | 0.0 / 0.0 |
| 76 | floor tom, off-centre | hit | -30.0 | -0.7 | 12 x 1 | 35.9 | 0.0 / 0.0 |
| 77 | floor tom rimshot | hit | -29.1 | -1.1 | 10 x 1 | 19.7 | 0.0 / 0.0 |
| 78 | floor tom rim click (stick laid on the head, rim struck) | hit | -40.5 | -0.4 | 10 x 1 | 29.0 | 0.0 / 0.0 |
| 79 | floor tom, hand-muted | hit | -31.3 | -0.8 | 16 x 1 | 34.0 | 0.0 / 0.0 |
| 80 | floor tom, half-muted | hit | -27.8 | -0.9 | 16 x 1 | 32.8 | 0.0 / 0.0 |

Where the two kits differ on a shared key:

* **Two toms on six keys.** General MIDI's floor tom keys (41, 43) are the floor tom, its four tom keys (45, 47, 48, 50)
  the rack tom. A fill 50 48 47 45 43 41 is four strokes high and two low.
* **Both kicks are the open kick.** There is no damped recording. 36 is the kit as it stands (the snare's wires answer
  every stroke), 35 the same drum with the wires off. A part that counts on drumkit's short kick gets a drum that
  rings (20 dB down after 0.24 s, 40 dB after 1.1 s); a stroke damps the one before it, as in drumkit.
* **The hi-hat was recorded in four openings, drumkit's in six.** Each of drumkit's keys plays the opening that rings
  as long (time until the 20 ms level is 20 and 40 dB under its peak, loudest dynamic):

  | drumkit's key | Big Rusty rings (s) | this kit plays | which rings (s) |
  | --- | --- | --- | --- |
  | 42 tight | 0.14 / 0.35 | closed | 0.13 / 0.32 |
  | 60 closed | 0.18 / 0.43 | closed (the same as 42) | 0.13 / 0.32 |
  | 61 loose | 0.34 / 0.72 | "half open" (the same as 62) | 0.52 / 0.89 |
  | 62 quarter open | 0.60 / 1.08 | "half open" | 0.52 / 0.89 |
  | 63 half open | 0.85 / 2.14 | "three-quarters open" | 0.69 / 2.27 |
  | 46 open | 0.99 / 4.52 | open | 0.86 / 3.13 |

  The library's names for its openings are kept in the key names; they are one step more open than drumkit's names
  for the same ring. The brief expected extra openness steps on further keys: there are none to add.
* **No china (52) and no stack (66): refused**, like every key outside the map. The nearest thing to a trashy accent
  is 57. The splash (55) is built as drumkit's is: this kit's crash a fifth higher.
* 57 is the crash with a chain on it where drumkit has a second crash with rivets, 59 the flat ride crashed where
  drumkit has its ride crashed, 65 the flat ride where drumkit has its second ride. A choke on 57 damps a stroke on 49
  too (one cymbal), and 59 and 65 are one cymbal.

Not mapped: the snare with the wires off as flam, buzz stroke, cross-stick, muted and stick shot (80 files; only
its centre, off-centre and roll are here), the ribbon pair and the 1950s microphone (see the mix), and the library's
1,408 files of hand percussion, which are no part of a drum kit.

Articulations: `hit` everywhere, `choke` on the cymbals (49 to 65, as in drumkit), `roll` on 38 and 73 (see "the
recorded rolls"). `max_polyphony` 8, `tail` 8.0 s, `perspective="drummer"` mirrors the picture.

### drumkit_jazz: how to write for it

Velocity 127 is the stroke as hard as it was recorded, and the drums were recorded up to very hard strokes. Jazz
is played far under that, so a jazz part uses the lower half of the snare's and kick's velocities and the upper
half of the ride's. What the audition's swing pattern uses, and what comes out (one part alone, momentary-max
loudness, peak):

| part | velocity | loudness (LUFS) | peak (dBFS) |
| --- | --- | --- | --- |
| ride, "ding, ding-a ding" (accents 2 and 4, lighter skip note) | 67 to 107 | -36.2 | -13.1 |
| hi-hat with the foot on 2 and 4 | 91 to 103 | -42.3 | -23.9 |
| feathered kick on every beat | 14 to 18 | -44.7 | -32.6 |
| snare comping: ghost notes 10 to 24, accents 44 to 59 | 10 to 59 | -28.4 | -12.6 |
| buzz stroke | 38 | -39.7 | -27.2 |

* **Ghost notes: 8 to 24.** At velocity 16 a stroke is 26.3 dB under an accent at 110 (-46.8 LUFS), and what plays
  is a softly played recording: the loudest take used between velocity 8 and 24 was recorded 22.5 dB under the
  hardest one.
* **Feathering: 14 to 18.** That is the softest of the kick's four recorded dynamics, 8.5 dB under the ride in the
  pattern. From about velocity 22 on the second dynamic comes in, and at 24 to 34 the kick was as loud as the ride on
  the meter (-35.8 against -36.2 LUFS, measured on the first version of the pattern).
* **The ride leads at 90 to 110.** On a 400 ms meter a ride stroke reads low (a tick and a long soft ring: 22 dB
  between peak and loudness); its peak is level with the comping snare's.
* **Written like this the kit is soft.** The swing pattern has a short-term loudness of -32.7 LUFS before its final
  crash (-26.8 with it), the bossa -28.8: 7 to 11 dB under one reference note of another instrument. A jazz drummer
  is not loud; how loud the kit should be in a piece is the piece's mix config (`gain`), not a velocity.

### drumkit_jazz: the microphone mix

Six positions were recorded. What each of them is, measured on the snare (arrival: a hard centre stroke; level: its
first 0.3 s; clarity: early against late energy of a cross-stick, split at 50 ms; noise: the end of a soft ride take):

| position | arrives (ms after the snare microphone) | level (dBFS) | clarity C50 (dB) | noise (dBFS) | in the mix |
| --- | --- | --- | --- | --- | --- |
| snare microphone (mono) | 0 | -24.7 | +21.4 | -103 | -6 dB, inverted, on snare strokes only |
| overheads (stereo) | 1.6 | -26.2 | +16.7 | -88 | 0 dB, on everything |
| kick microphone (mono) | 2.8 | -38.2 | +7.5 | -73 (below 10 Hz) | -6 dB, inverted, on kick strokes only |
| ribbon pair between kit and room (stereo) | 4.7 | -23.2 | +7.0 | -78 | not used |
| room pair (stereo) | 7.7 | -23.0 | +6.7 | -73 | -9 dB, on everything |
| a microphone of the 1950s (mono) | 4.5 | -26.4 | +7.5 | | not used |

**What was chosen: overheads, room and the piece's own close microphone.** The overheads are the picture: a jazz kit
is one instrument, and they hear it as one. The room pair under them is the club: its reverberation is 0.53 s
(decay from -5 to -25 dB, 500 to 4000 Hz; the overheads alone: 0.32 s). The close microphone gives the snare and the
kick their definition and takes a fifth of the snare's energy and nearly all of the kick's lows, which the overheads
hardly have (25 dB less than the kick microphone at 80 Hz). The hall is the mixer's and is not in here.

Ten mixes were compared on 21 takes of all pieces: how much the microphones cancel each other (the worst third
octave of a mix against the summed energy of its microphones, among the bands within 25 dB of the take's loudest), how
dry the mix is (C50), and how much of a snare stroke is close microphone:

| mix (dB) | worst cancellation (dB) | where | snare C50 | cross-stick C50 | closed hi-hat C50 | close share of the snare |
| --- | --- | --- | --- | --- | --- | --- |
| close 0, overheads 0: the default of the library's player | -7.4 | snare, 250 Hz | 13.7 | 17.3 | 4.4 | 58 % |
| ... and room -9 | -10.0 | snare off-centre, 250 Hz | 10.6 | 13.2 | 2.5 | 53 % |
| close -6, overheads 0, room -9 | -6.9 | snare, 250 Hz | 9.5 | 12.5 | 2.5 | 22 % |
| close -6, overheads 0, room -12 | -7.1 | snare, 250 Hz | 10.7 | 13.9 | 3.1 | 24 % |
| close -9, overheads 0, room -9 | -5.2 | snare, 250 Hz | 9.5 | 12.4 | 2.5 | 12 % |
| **close -6 inverted, overheads 0, room -9** | **-4.5** | snare, 500 Hz | **12.9** | **13.1** | **2.5** | **22 %** |
| ... and the ribbon pair at -6 | -4.9 | floor tom, 160 Hz | 9.9 | 11.2 | 2.3 | 17 % |
| close -6, overheads 0, ribbon -6, room -9 | -5.9 | snare off-centre, 250 Hz | 8.6 | 10.7 | 2.3 | 17 % |

(The clarity and share columns are the hard centre stroke of the snare. In this comparison only the snare
microphone was inverted; the kick microphone's polarity was measured afterwards, and the test repeats the
cancellation measure on the finished mix: -4.5 dB over 13 takes.)

* **The close microphones are inverted.** The overheads hear the snare 1.6 ms after its own microphone: half a period
  at 312 Hz. As recorded the two cancel in the drum's body: in the finished mix the third octaves at 200 and 250 Hz
  lie 4.8 dB under the summed energy of the microphones, inverted 2.5 dB over it. The price is the same notch an
  octave higher, where the snare has less: -4.5 dB at 500 Hz, the worst band of the whole kit. The kick: 1.6 dB under
  at 80 to 125 Hz as recorded, 1.1 dB over inverted (its microphone stands in front of the drum, the overheads
  above the beater's side, and the room pair is half a period of the fundamental behind). No other polarity was
  changed and nothing is delayed.
* **The room at -9 dB** is 4 to 6 dB under the overheads on every piece. It costs the snare 0.8 dB of clarity
  (13.7 to 12.9), the cross-stick 4.2 dB, the closed hi-hat 1.9 dB. That is what "fairly dry" was taken to mean; no
  measurement says whether -6 or -12 would be better.
* **The ribbon pair is left out.** It stands about 1 m behind the overheads (3.1 ms), and at equal gain the two
  cancel the drums' body: the snare -8.5 dB at 160 Hz and -5.4 dB at 200 Hz, the rack tom -4.8 dB at 250 Hz, the
  closed hi-hat -6.7 dB at 160 Hz. At -6 dB it still takes 4.9 dB off the floor tom at 160 Hz. Overheads and room
  are 6 ms apart and less alike: at equal gain they agree within +1.9 / -2.9 dB in every band of the drums, the
  hi-hat and the ride (the crash: -3.8 dB at 125 Hz, where it has next to nothing).
* **No bleed.** A close microphone plays only its own drum (the library's player lets both hear everything). The
  toms and cymbals are overheads and room alone.
* **The room pair is high-passed at 150 Hz for hi-hat and cymbals** (second order, run forward and backward, so
  no frequency is moved in time). The room's own noise is rumble: -73 dBFS, nearly all of it under 120 Hz; under
  the softest ride stroke that is 16 dB down in the room pair. These pieces have nothing down there. The
  mix's noise under the softest strokes falls from -80.9 to -87.2 dBFS (ride), -83.2 to -91.2 (open hi-hat) and
  -82.0 to -88.7 (crash). The drums keep their room signal whole.
* **A take ends where it sinks into the noise.** The folder's tail fade (45 to 66 dB under the take's peak) never
  begins on a soft take, which is in the microphones' noise long before; here the fade also begins 6 dB over the
  noise floor and ends on it (-76 dBFS for drums, -86 for cymbals). The softest snare take is 0.19 s long instead
  of 1.9 s, and a ghost note carries no second of room noise. A ride at velocity 24: 0.6 s after the stroke the
  kit is 12.6 dB under the stroke's own level and falling (20 to 150 Hz: -89.6 dBFS).

**The microphones' time relation is kept.** The files of one take are equally long and start together; they are
added sample for sample (the library is at 48 kHz: nothing is converted) and only then cut at the first arrival. The
test builds five takes from the files on its own and finds the prepared take identical under one common shift
(difference -152 dB): snare, overheads 1.62 ms after its microphone and the room pair 6.04 ms after them; kick 1.56
and 4.96 ms; floor tom, ride and open hi-hat with the room 5.25 to 6.12 ms after the overheads. The first arrival
is looked for without the room pair (it can never be first, and it carries the rumble), and for the softest takes
the threshold is kept over the noise of the file's first 1.5 ms.

**The picture is the microphones'.** The overheads and the room pair show the kit from the audience, as recorded
(nothing is swapped): hi-hat right (+1.6 to +2.1 dB), flat ride right (+2.4), rack tom a little right (+1.2), ride
left (-3.0), crash and floor tom a little left (-1.5, -1.1); kick +0.2 and snare +0.5 dB with their microphones in
the middle. The widest lean of any key is 3.6 dB: nothing sits hard on one side, and the floor tom's low end is
in both channels (Big Rusty's lowest tom: -12.8 dB).

No reverb, no compressor, no equaliser but the rumble filter. Processing besides it: the fades, the headroom
limiter for the hardest snare strokes, the safety limiter when strokes coincide.

### drumkit_jazz: levels

The folder's velocity law and reference (see "Levels" above): from velocity 8 to 127 the loudness rises 37.4 to
37.5 dB on every key, in steps of 0.59 dB or more.

* **The kit is set 0.75 dB under the reference**, so its drums are at -21.75 LUFS at velocity 96 (measured -21.9):
  inside the CONTRACT's window. On the reference itself the snare's four loudest takes lost 4.2 dB of their peak to
  the headroom limiter at velocity 127 (they have 17 dB between peak and loudness); 0.75 dB lower they lose 2.5 dB,
  and 0.5 dB at velocity 112. The spikiest single take loses 5.1 dB.
* **No drum sits under the others.** The open kick and the toms have 13.2 to 13.8 dB between peak and loudness
  (Big Rusty's damped kick: 18.5 dB) and lose at most 0.3 dB at velocity 127. Kick, snare and both toms are on one
  level.
* **Everything else keeps the level it was recorded at relative to the snare**, both played as hard as recorded, in
  this microphone mix: closed hi-hat -12.0 dB, open hi-hat -5.5, crash -4.9, ride -16.9, bell -13.9, hi-hat pedal
  -21.6, foot splash -23.6, rimshot -2.8, cross-stick -11.3, flam -4.1, buzz stroke -5.3 dB. Against Big Rusty in its
  player's mix (crash -10.5, ride -12.6) the crash is louder and the ride softer. This is the balance of the room,
  heard by overheads: with its close microphone at -6 dB the snare is only a fifth close.
* **Peaks.** Every single stroke at velocity 127 peaks at -3.3 dBFS or lower. When strokes coincide the kit's safety
  limiter works as in drumkit: 0 dB in the swing, the bossa, the fill and the press rolls; 0.9 dB on 2.6 % of the
  samples where the crescendo roll ends in rimshot, kick and crash; 5.9 dB for eight strokes at once at velocity 127.

#### Velocity to loudness, `drumkit_jazz` (momentary-max LUFS, dry, mean of 3 seeds)

One row per sound (the keys that are "the same as" another are left out).

| key | sound | v8 | v16 | v32 | v48 | v64 | v80 | v96 | v108 | v120 | v127 | v8 to v127 (dB) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 35 | kick with the snare's wires off (the same drum | -56.4 | -46.8 | -37.2 | -31.5 | -27.5 | -24.4 | -21.9 | -20.7 | -19.6 | -19.0 | 37.5 |
| 36 | kick, open (a jazz kick rings; the snare's wir | -56.4 | -46.8 | -37.2 | -31.5 | -27.5 | -24.4 | -21.9 | -20.7 | -19.6 | -19.0 | 37.5 |
| 37 | cross-stick (stick laid on the head, rim struc | -67.7 | -58.1 | -48.5 | -42.8 | -38.8 | -35.7 | -33.2 | -32.0 | -30.9 | -30.3 | 37.4 |
| 38 | snare, centre | -56.4 | -46.8 | -37.2 | -31.5 | -27.5 | -24.4 | -21.9 | -20.7 | -19.6 | -19.0 | 37.5 |
| 39 | snare, off-centre (thinner, more ring) | -57.4 | -47.7 | -38.1 | -32.5 | -28.5 | -25.4 | -22.8 | -21.6 | -20.5 | -19.9 | 37.4 |
| 40 | snare rimshot | -59.2 | -49.6 | -40.0 | -34.3 | -30.3 | -27.2 | -24.7 | -23.4 | -22.4 | -21.8 | 37.5 |
| 41 | floor tom | -56.4 | -46.8 | -37.2 | -31.5 | -27.5 | -24.4 | -21.9 | -20.7 | -19.6 | -19.0 | 37.5 |
| 42 | hi-hat closed | -68.4 | -58.8 | -49.1 | -43.5 | -39.5 | -36.4 | -33.9 | -32.6 | -31.5 | -30.9 | 37.4 |
| 44 | hi-hat pedal (chick) | -78.0 | -68.4 | -58.8 | -53.1 | -49.1 | -46.0 | -43.5 | -42.2 | -41.2 | -40.6 | 37.5 |
| 46 | hi-hat open | -61.9 | -52.2 | -42.6 | -37.0 | -33.0 | -29.9 | -27.4 | -26.1 | -25.0 | -24.4 | 37.5 |
| 48 | rack tom | -56.4 | -46.8 | -37.2 | -31.5 | -27.5 | -24.4 | -21.9 | -20.7 | -19.6 | -19.0 | 37.5 |
| 49 | crash | -61.3 | -51.7 | -42.0 | -36.4 | -32.4 | -29.3 | -26.8 | -25.5 | -24.4 | -23.9 | 37.4 |
| 51 | ride, bow | -73.3 | -63.6 | -54.0 | -48.4 | -44.4 | -41.3 | -38.8 | -37.5 | -36.4 | -35.8 | 37.5 |
| 53 | ride bell | -70.3 | -60.7 | -51.1 | -45.4 | -41.4 | -38.3 | -35.8 | -34.6 | -33.5 | -32.9 | 37.4 |
| 55 | splash (the crash tuned up a fifth: smaller, s | -61.8 | -52.2 | -42.5 | -36.9 | -32.9 | -29.8 | -27.2 | -26.0 | -24.9 | -24.3 | 37.5 |
| 57 | crash with a chain laid on it (sizzle; the sam | -61.3 | -51.7 | -42.0 | -36.4 | -32.4 | -29.3 | -26.8 | -25.6 | -24.4 | -23.9 | 37.5 |
| 59 | flat ride crashed on its edge (a dark crash; t | -62.7 | -53.1 | -43.4 | -37.8 | -33.8 | -30.7 | -28.2 | -26.9 | -25.8 | -25.2 | 37.5 |
| 62 | hi-hat half open (it rings as long as drumkit' | -63.7 | -54.1 | -44.5 | -38.8 | -34.8 | -31.7 | -29.2 | -27.9 | -26.9 | -26.3 | 37.5 |
| 63 | hi-hat three-quarters open (it rings as long a | -61.5 | -51.9 | -42.3 | -36.6 | -32.6 | -29.5 | -27.0 | -25.8 | -24.7 | -24.1 | 37.5 |
| 64 | hi-hat foot splash (pedal closed and let go) | -80.0 | -70.4 | -60.8 | -55.1 | -51.2 | -48.0 | -45.5 | -44.3 | -43.2 | -42.6 | 37.4 |
| 65 | flat ride (a second ride without a bell), bow | -72.4 | -62.8 | -53.1 | -47.5 | -43.5 | -40.4 | -37.9 | -36.6 | -35.5 | -35.0 | 37.5 |
| 67 | snare flam (a recording: the grace note sounds | -60.8 | -50.9 | -41.9 | -35.7 | -31.8 | -28.8 | -26.1 | -25.0 | -23.9 | -23.3 | 37.5 |
| 68 | snare buzz stroke (the stick pressed into the  | -61.7 | -52.1 | -42.5 | -36.8 | -32.8 | -29.7 | -27.2 | -26.0 | -24.9 | -24.3 | 37.4 |
| 69 | snare, hand-muted (the other hand lies on the  | -63.4 | -53.8 | -44.1 | -38.5 | -34.5 | -31.4 | -28.9 | -27.6 | -26.6 | -26.0 | 37.4 |
| 70 | snare, half-muted | -60.2 | -50.6 | -41.0 | -35.3 | -31.3 | -28.2 | -25.7 | -24.5 | -23.4 | -22.8 | 37.5 |
| 71 | stick shot (one stick strikes the other, which | -65.5 | -55.9 | -46.3 | -40.6 | -36.6 | -33.5 | -31.0 | -29.8 | -28.7 | -28.1 | 37.5 |
| 72 | stick shot in the cross-stick position | -71.0 | -61.3 | -51.7 | -46.1 | -42.1 | -39.0 | -36.4 | -35.2 | -34.1 | -33.5 | 37.4 |
| 73 | snare with the wires off, centre | -56.0 | -46.4 | -36.8 | -31.1 | -27.1 | -24.1 | -21.5 | -20.3 | -19.2 | -18.6 | 37.4 |
| 74 | snare with the wires off, off-centre | -58.4 | -48.8 | -39.1 | -33.5 | -29.5 | -26.4 | -23.9 | -22.6 | -21.5 | -20.9 | 37.5 |
| 75 | rack tom, off-centre | -64.0 | -54.4 | -44.7 | -39.1 | -35.1 | -32.0 | -29.4 | -28.2 | -27.1 | -26.5 | 37.5 |
| 76 | floor tom, off-centre | -64.6 | -55.0 | -45.4 | -39.7 | -35.7 | -32.6 | -30.1 | -28.9 | -27.8 | -27.2 | 37.5 |
| 77 | floor tom rimshot | -63.7 | -54.1 | -44.5 | -38.8 | -34.8 | -31.7 | -29.2 | -28.0 | -26.9 | -26.3 | 37.4 |
| 78 | floor tom rim click (stick laid on the head, r | -75.1 | -65.5 | -55.9 | -50.2 | -46.2 | -43.1 | -40.6 | -39.4 | -38.3 | -37.7 | 37.5 |
| 79 | floor tom, hand-muted | -66.0 | -56.4 | -46.7 | -41.1 | -37.1 | -34.0 | -31.5 | -30.2 | -29.1 | -28.6 | 37.5 |
| 80 | floor tom, half-muted | -62.4 | -52.8 | -43.2 | -37.5 | -33.5 | -30.4 | -27.9 | -26.7 | -25.6 | -25.0 | 37.5 |

| roll (steady level, median momentary loudness) | v24 | v48 | v72 | v96 | v120 | v127 |
| --- | --- | --- | --- | --- | --- | --- |
| 38 snare, centre | -46.1 | -37.1 | -31.2 | -27.4 | -24.9 | -24.3 |
| 73 snare with the wires off, centre | -45.0 | -35.6 | -30.4 | -26.3 | -23.8 | -23.2 |

### drumkit_jazz: variation without alternate takes

The drums of this library have no alternate takes. They have dynamics instead: the drummer played louder and
softer strokes freely, and up to 36 of them were kept. The folder's pools already do what that needs: all takes of a
stroke lie in one pool sorted by their own measured loudness, a hit asks for a loudness, and one of the six takes
recorded nearest to it (within 3 dB) is drawn and trimmed to the exact level. On the snare the neighbours are about
1 dB apart, so six different recorded dynamics stand for one velocity. Measured on runs of sixteen equal strokes
(velocity 92): 6 different takes on the snare and the rack tom, 5 on the floor tom, 4 on kick, ride and cross-stick,
3 on the closed hi-hat; none twice in a row; successive attacks correlate 0.14 to 0.59 (cross-stick 0.86: a click on
a rim has little to vary; kick 0.94: the foot is even); level spread 0.8 to 2.1 dB. Over the whole velocity range 35 of the snare's 36 dynamics come into play.

Two things are new for this kit:

* **Not the take before the last one either.** With four takes at a level (every cymbal, the kick) the folder's rule
  "never the take just played" allows A B A B. Here the take before that is avoided too, as long as two others are
  left. On 48 ride strokes of the swing pattern the take before the last came again 5.5 times (mean of six seeds)
  under the folder's rule and never under this one.
* **A tom has one head.** These toms ring long (floor tom 40 dB down after 1.6 s), and rings that simply add up
  beat against each other at the drum's pitch: sixteen equal strokes differed by 3.6 to 4.6 dB in level. A stroke on
  a tom now takes away what still rings on that drum (time constant 30 ms), as drumkit's kick does (8 ms) and as
  its roll does (20 ms). After: 1.5 to 2.1 dB. Measured against the time constant: 15 ms 1.2 to 1.5 dB, 30 ms
  1.5 to 2.1, 50 ms 1.9 to 2.5, 80 ms 2.4 to 2.9, none 3.6 to 4.6. Every stroke on the drum counts: centre,
  off-centre, rimshot, rim click, muted.

**The ride has 12 takes: three dynamics, four of each.** In the swing pattern's 24 ride strokes 7 of them are in play.
No take comes twice in a row, the worst correlation of two successive attacks is 0.54, and the loudest stroke is
5.3 dB over the softest because the part is written that way. But takes do come again: 41 pairs of strokes share a
take, and the nearest such pair differs by 0.04 dB. "No two strokes alike" holds for neighbours; over a chorus the
ride is twelve recordings.

### drumkit_jazz: timing

* **Impacts** (every key but the three below): the first arrival lands on the event, worst case 0.45 ms early over
  all keys at four velocities (the softest floor-tom take, whose noise is less than 30 dB under it; nearly all:
  0.00 ms). The level comes within 6 dB of its early maximum 1.7 ms later on the kick, 1.8 to 3.3 ms on the snare,
  0.3 to 2.3 ms on the toms, 0.3 to 3.8 ms on hi-hat and cymbals: the overheads arrive then.
* **Hi-hat pedal (44) and foot splash (64)** have no impact: two cymbals close. The files begin with the foot: the
  chick comes 46 to 57 ms into them (the library's player skips the first 21 ms). The take is cut where its level
  first comes within 12 dB of its loudest millisecond, and the foot's noise before that is dropped. The chick then
  begins on the event (0.7 ms before it by the test's measure: the 1 ms fade into a sound that is already there),
  is within 6 dB of its loudest after 0 to 3 ms and loudest after 4 to 13 ms. The foot splash is within 6 dB after
  6 to 24 ms and loudest after 31 to 52 ms: the cymbals open again.
* **The flam (67)** is a recording of two strokes. The event is the main stroke: its level is within 6 dB of its
  loudest 1 to 4 ms after the event (a single snare stroke: 1 to 3 ms). The grace note sounds 21 to 45 ms before the
  event, as recorded (the softer the tighter), so a flam on the first event of a piece needs that much room. The
  softest of the twelve flams is one stroke to a microphone.
* **A roll** begins on the event (0.8 ms before it by the test's measure, for the same reason as the pedal); see below.

### drumkit_jazz: the recorded rolls

`roll` on 38 (wires on) and 73 (wires off) plays the library's continuous closed rolls: five dynamics each, 10 to
14 s long, with the loop of the file (its steady part, 5 to 12 s) kept beside it. It follows `velocity x expr`
like drumkit's roll and ends on the event's end (it runs out over 0.12 s): put the closing stroke there.

* **Where it begins.** The recordings begin with an accent (the first 0.2 s are 3 to 5 dB over the roll that follows),
  which fought every crescendo. A roll begins inside the steady part instead, at one of up to 48 places where a
  stroke of the roll begins: the hollow before a pulse of the level above 1.5 kHz. Its first stroke is loudest 6
  to 43 ms after the event: a stroke of a closed roll is a buzz that swells (11 to 22 ms from hollow to peak in
  the recordings).
* **Which recording.** The dynamic chooses among the five by their measured loudness (-44.0, -35.4, -30.7, -25.3,
  -23.1 LUFS with the wires on) and the gain makes up the rest, so the level is exact and the sound steps. When
  the dynamic comes 1.5 dB nearer to the next recording the roll changes to it, one step at a time, each kept at
  least 0.15 s. A change is an equal-power crossfade of 80 ms in which the new stretch is moved by up to 30 ms so
  that its strokes fall on the old one's. Past the loop's end it goes back into the loop the same way.
* **Level.** The loudest recording is velocity 127, as the loudest takes of a hit are; the roll keeps the level it was
  recorded at relative to a single stroke: 5.3 to 5.5 dB under a stroke of the same velocity (wires off 4.4 to
  4.8 dB). The steady level is within 0.3 dB of its target at velocity 48, 96 and 120.
* **Measured.** Evenness (momentary loudness, max minus min over 4 s) 1.4 to 2.1 dB with the wires on, 2.1 to 3.5 dB
  off; the recordings themselves wander 2.6 to 4.7 dB. The pulse of the envelope is the drummer's: 17.4 Hz at
  velocity 56 (both hands), 8.6 Hz at 124 (each hand). A crescendo from pp to ff over 4 s rises 17.3 dB with no dip
  over 0.34 dB and moves through four of the five recordings (changes after 0.82, 1.72 and 2.77 s); with the wires
  off 16.6 dB, 0.8 dB, all five. A roll of 30 s, longer than any recording: 2.2 dB evenness (3.0 off), no spike at
  the joins. A press roll one beat long at 132 BPM, written from 0.4 to 1.0, is 7.4 dB louder in its last 150 ms than
  in its first, and there is no gap before the stroke on the next beat (the level sags 1.5 dB in the last 250 ms of
  a roll into a rimshot).
* **The buzz stroke (68)** is one pressed stroke, a recording in 12 dynamics: the stick buzzes for 0.37 s (until the
  level stays 20 dB under its loudest).

### drumkit_jazz: how it is built

* `drumkit_jazz_prep.py`: the catalogue of the 37 strokes, the microphone mix, the preparation (mix, cut at the first
  arrival, fade into the noise, measure every take) and its own cache `music/.cache/drumkit/jazz_<hash>/`. **The hash
  is that of `drumkit_jazz_prep.py` itself.** 507 takes from 1,236 library files, 1,051 s of audio, 404 MB, built in
  9 s (nothing is resampled). Current cache: `jazz_008893e5f5b2`.
* `drumkit_engine.py` gained: where a pool's takes come from (strokes named `j_...` come from the jazz catalogue),
  the memory of two takes for those pools, `recorded_roll`, the toms' 30 ms. Nothing in it changes how a Big Rusty
  stroke is drawn or mixed (the 349 renders).
* `instrument.py`: the key map `KEYS_JAZZ`, the class `DrumkitJazz` (the roll), and one line in the shared hit: a
  take may carry a lead-in before its event (the flam's grace note; 0 for every other take).
* `drumkit_patterns.py`: `jazz_swing`, `jazz_bossa`, `jazz_fill`, `jazz_press_rolls`.

Speed and memory: ten minutes of the swing pattern (4,870 events) render in 7.4 s with 1.2 GB at peak.

| stroke | recorded dynamics | takes | prepared audio (s) | softest .. loudest take (LUFS) | loudest peak (dBFS) |
| --- | --- | --- | --- | --- | --- |
| j_kick | 4 | 16 | 26 | -49.3 .. -19.3 | -6.0 |
| j_kick_off | 4 | 16 | 26 | -47.8 .. -18.1 | -4.9 |
| j_snare | 36 | 36 | 22 | -50.7 .. -17.0 | -0.0 |
| j_snare_off | 36 | 36 | 27 | -60.6 .. -16.5 | -1.7 |
| j_rimshot | 12 | 12 | 15 | -40.9 .. -19.0 | -0.9 |
| j_cross | 16 | 16 | 5 | -62.3 .. -28.4 | -5.6 |
| j_flam | 12 | 12 | 9 | -52.7 .. -19.2 | -3.0 |
| j_buzz | 12 | 12 | 10 | -55.4 .. -19.5 | -5.6 |
| j_muted | 16 | 16 | 8 | -63.5 .. -23.6 | -3.8 |
| j_half | 16 | 16 | 8 | -61.7 .. -20.2 | -4.4 |
| j_stickshot | 8 | 8 | 4 | -52.0 .. -24.8 | -3.6 |
| j_stickshot2 | 16 | 16 | 4 | -81.0 .. -30.3 | -8.6 |
| j_roll | 5 | 5 | 63 | -44.0 .. -23.1 | -7.1 |
| j_wo | 12 | 12 | 10 | -38.6 .. -16.3 | -1.8 |
| j_wo_off | 12 | 12 | 12 | -43.7 .. -17.8 | -3.6 |
| j_wo_roll | 5 | 5 | 55 | -37.7 .. -22.0 | -7.2 |
| j_tom_hi | 16 | 16 | 18 | -45.0 .. -18.0 | -4.5 |
| j_tom_hi_off | 16 | 16 | 21 | -47.7 .. -23.6 | -11.1 |
| j_tom_lo | 16 | 16 | 34 | -49.9 .. -20.8 | -5.0 |
| j_tom_lo_off | 12 | 12 | 27 | -59.0 .. -23.0 | -9.3 |
| j_tom_lo_rim | 10 | 10 | 18 | -43.7 .. -24.0 | -4.1 |
| j_tom_lo_cross | 10 | 10 | 4 | -61.4 .. -32.4 | -11.2 |
| j_tom_lo_muted | 16 | 16 | 8 | -59.9 .. -25.9 | -8.9 |
| j_tom_lo_half | 16 | 16 | 16 | -55.2 .. -22.4 | -7.8 |
| j_hat_closed | 4 | 16 | 6 | -60.3 .. -29.4 | -5.4 |
| j_hat_half | 4 | 16 | 18 | -44.7 .. -24.7 | -15.1 |
| j_hat_34 | 4 | 16 | 75 | -42.8 .. -21.5 | -11.2 |
| j_hat_open | 4 | 12 | 66 | -48.9 .. -18.9 | -0.9 |
| j_hat_pedal | 3 | 12 | 8 | -51.7 .. -39.2 | -20.5 |
| j_hat_splash | 1 | 4 | 9 | -41.4 .. -41.1 | -29.8 |
| j_ride | 3 | 12 | 53 | -54.7 .. -33.6 | -10.9 |
| j_ride_bell | 3 | 9 | 31 | -50.0 .. -29.3 | -12.9 |
| j_crash | 3 | 12 | 93 | -38.4 .. -20.9 | -13.8 |
| j_splash | 3 | 12 | 54 | -39.1 .. -21.6 | -13.5 |
| j_sizzle | 3 | 12 | 75 | -42.0 .. -21.1 | -12.3 |
| j_flat | 3 | 12 | 79 | -50.1 .. -33.1 | -7.6 |
| j_flat_crash | 4 | 4 | 32 | -25.9 .. -22.6 | -8.3 |

The loudest snare take peaks at 0.0 dBFS in the mix as prepared (float audio, not clipped; the kit's level brings
it down). The softest stick shot in the cross-stick position (-81 LUFS) is noise: it is only reached below velocity 4.

### drumkit_jazz: tests

Section 12 of `test_drumkit.py`: 629 rows, 0 failures (630 with the row that the two preparations keep the same
pre-roll).

| what | result |
| --- | --- |
| key map | registered; all 41 keys named; every key of drumkit but 52 and 66; every shared key has drumkit's articulations; 18 of the brief's 19 General MIDI keys (no china); four of drumkit's parts render on it; 9 impossible notes refused |
| timing | impacts within 0.45 ms of the event; pedal and foot splash within 0.73 ms; the flam's main stroke 1 to 4 ms after the event, as a single stroke; rolls begin within 0.83 ms |
| microphones | five takes rebuilt from the files: identical under one shift (-152 dB); worst cancellation -4.5 dB over 13 takes; inverting the close microphones puts the drum's body 7.3 dB (snare) and 2.7 dB (kick) higher |
| levels | every sound within 0.3 dB of its target at velocity 96; the five drums at -21.9 LUFS, inside the CONTRACT's window |
| velocity | 10 velocities per sound: loudness rises at every step (smallest 0.59 dB); a harder stroke plays a louder recording (9.3 to 29.6 dB between velocity 24 and 120) on the 33 sounds recorded at more than one dynamic |
| headroom | every sound at velocity 127 peaks at -3.3 dBFS or lower; limiting of the four loudest takes at most 2.5 dB (snare) |
| repeats | sixteenth-note runs on seven sounds; the ride of the swing pattern; ghost notes; the feathered kick; 35 of the snare's 36 dynamics in play (numbers above) |
| hi-hat | an open hat stopped by a closed stroke or the pedal (142 dB down 0.9 s later) or a half-open stroke (44 dB); a three-quarters open one by a half-open stroke; an open stroke stops nothing |
| cymbals | choke on crash, ride, chain crash, flat ride, splash: 49 to 52 dB down 0.35 s after the hand, no click (score at most 0.3 dB), untouched before; the chain crash's choke damps the crash; the ride's does not |
| rolls | levels, evenness, crescendo, joins, tails, the press roll (numbers above) |
| stereo | kick +0.2, snare +0.5 dB; hi-hat right, ride left, flat ride right, floor tom left of the rack tom; `perspective="drummer"` mirrors |
| grooves | swing, bossa, triplet fill, press rolls, crescendo roll: same seed same samples, another seed differs, peak -1.8 dBFS or lower, no DC, no clicks outside strokes, silent ends |
| battery | `core.testkit.standard_battery` once per sound: dynamics 18.5 to 19.1 dB between velocity 30 and 120, headroom, DC, clicks at note-off; release re-swell at most 2.6 dB |

### drumkit_jazz: iterations

**Before v1: which microphones.** The ten mixes of the table above. The library player's default (close and overheads
at 0 dB) cancels 7.4 dB of the snare at 250 Hz; adding the room makes it 10.0 dB; lowering the close microphones
to -6 dB 6.9 dB; inverting them 4.5 dB, now at 500 to 630 Hz. With the ribbon pair every drum lost body.

**v1, the first complete kit** (cache `jazz_1c490dd0e6cc`). Close -6 dB inverted, overheads 0, room -9, the kit on
the reference level, the folder's pools and limiter unchanged, rolls played from the recording's first stroke.
Measured: the snare's four loudest takes lost 4.2 dB at velocity 127 and 1.5 dB at 112. The second softest flam
was taken for one stroke, so its main stroke came 36 ms after the event (the rule was "the first millisecond within
6 dB of the loudest", and its grace note is only 6 dB under its main stroke). The softest off-centre take of the
floor tom was cut 5 ms early, on noise.

**v2, levels and arrivals.**
* The kit 0.75 dB lower. Snare limiting at velocity 127: 4.2 to 2.5 dB; at 112: 1.5 to 0.5 dB; the drums at
  -21.9 LUFS.
* The flam's main stroke is found where the level jumps (6 dB in 4 ms over the 10 ms before). After: all twelve
  flams have their main stroke 1 to 4 ms after the event; leads 0, 36, 21, 27, 28, 27, 30, 42, 35, 44, 43, 45 ms.
* The first arrival is looked for without the room pair and never under twice the noise of the file's start.
  After: worst arrival 0.45 ms early (before: 5 ms on that take).
* A first full test run: 1,482 rows, 6 failures. Two were wrong expectations of the test (it asked that no two
  of 24 ride strokes correlate, with 12 takes to play them; and it compared a stopped hi-hat with the wrong tail).
  Four were the kit: equal strokes on the rack tom and on the floor tom 4.4 and 4.2 dB apart in level; a press roll
  that swelled 4.3 dB where 8.3 were written; a "feathered" kick at velocity 24 that played the second dynamic and
  was as loud as the ride.

**v3, how it plays** (cache `jazz_008893e5f5b2`).
* A stroke on a tom takes the old ring away (30 ms). Level spread of sixteen equal strokes: 3.6 to 4.6 dB before,
  1.5 to 2.1 dB after.
* A roll begins on a stroke inside the recording's steady part, not on its accent. Press roll: 4.3 to 7.4 dB of
  swell. Steady level against its target at velocity 120: +1.7 dB (first version of the roll's loudness
  measure), +1.3 dB (second), -0.03 dB now.
* The take before the last one is not played again where two others are left. Ride, 48 strokes: 5.5 such
  returns before, 0 after.
* The swing pattern's kick is written at velocity 14 to 18 instead of 24 to 28. In the pattern: -35.8 LUFS before
  (the ride: -36.2), -44.7 after, and only the softest recorded dynamic plays.
* Test: 1,486 rows, 0 failures, 57 to 82 s depending on the machine's load (before this kit: 856 rows, 30 to 75 s).

Not iterated, because nothing could be measured against: the three microphone gains themselves (0, -9, -6 dB), the
toms' 30 ms, the roll's 80 ms crossfade and 0.15 s dwell, the 0.12 s over which a roll runs out.

### drumkit_jazz: self-critique

**What could not be judged by ear: all of it.** The guesses that matter most:
* **The microphone mix.** Three gains and two polarities, chosen by what cancels and by a clarity number. Whether
  the snare sounds better with its body restored and a notch at 500 Hz than the other way round, whether the room at
  -9 dB is a jazz club or a bathroom, whether the kick should be more room and less microphone: an engineer decides
  these in a minute by listening, and nobody listened.
* **The balance.** The cymbals keep their recorded level against the snare's hardest strokes: a ride 17 dB and a
  hi-hat chick 22 dB under a full snare stroke at the same velocity. That is right for the room and it makes a jazz
  part depend on velocities nobody would guess (ghost notes 8 to 24, feathering 14 to 18, ride 90 to 110); the
  table above is there for that.
* **The rolls.** Their level is measured and their joins are checked for spikes, but a change from one recorded
  dynamic to the next within 80 ms may be heard as a change of drummer, and a join in mid-buzz may be heard as a
  hiccup. A roll that begins in mid-recording has no first stroke of its own.
* **The toms' 30 ms.** It makes equal strokes equal; whether a fast floor-tom figure now sounds choked is unknown.
* **Neighbouring dynamics as alternates.** A stroke recorded 3 dB softer and turned up is not the same stroke:
  six "equal" snare strokes are six slightly different timbres. That is the idea, and it may also be heard as
  unevenness.
* **The pedal's cut** inside a sound that is already there, the splash on 55 (the crash a fifth higher), the foot
  splash, which was recorded at one dynamic only.

**What a drummer would miss.**
* Brushes. This is the jazz kit and it has none: the library was recorded with sticks only. `drumkit_brushes` is
  the other kit in the other room.
* A damped kick, more toms, a china, a real splash, a second crash that is another cymbal.
* The ride as a surface. Twelve recordings: no moving from bow towards bell or edge, no shoulder of the stick, no
  crash on the ride (the flat ride has one, the ride has not). The hi-hat has four openings and no stick on its
  edge against its top.
* The pedal as a continuous thing, as in drumkit: no half-closing foot, no "bark".
* Dynamics inside a roll's stroke, a roll's own ending (the recordings have one; the roll here runs out in 0.12 s),
  rolls on the toms, a double-stroke (open) roll: only closed rolls were recorded.
* Flams on anything but the snare, drags and ruffs (a flam with two grace notes), rimshots on the rack tom.
* The snare's wires answering the toms. They answer the kick on 36, because that is how it was recorded.
* Cymbals that ring to the end: tails are cut at 8 s (the crash rings 11 to 14 s in the files).

**Known weaknesses in numbers.**
* The snare loses 2.5 dB of its peak at velocity 127 (its spikiest take 5.1 dB, the open hi-hat's 4.2 dB, the
  off-centre snare's 3.2 dB).
* The mix cancels 4.5 dB of the snare at 500 Hz against the summed energy of its microphones.
* Pedal, foot splash and rolls begin 0.7 to 0.8 ms before the event by the test's measure; the flam's grace note 21
  to 45 ms before it by design.
* The softest takes are less than 30 dB over the microphones' noise. The foot splash and the flat ride's crash
  exist at one dynamic (4 takes each): velocity changes their level only.
* The hi-hat's closed stroke has four dynamics about 10 dB apart: between them the nearest takes are turned up or
  down by up to 5 dB.
* A roll's first stroke is loudest 6 to 43 ms after the event.
* The velocity tables rest on three seeds per value; the level scatter (0.25 dB) limits them to about 0.15 dB.

## For the lead

### drumkit_jazz (to do after the merge)

* **Seat** (not heard): `"drumkit_jazz": {"pan": 0.0, "width": 1.0, "send": -18, "stage": null, "hpf": [30, 2]}` in
  `instruments`, and `["drumkit_jazz", "perc"]` in `stem_of`, family percussion. Why these: the kit is a finished
  stereo picture and a narrow one (the widest lean of any key is 3.6 dB), so it needs none of drumkit's narrowing
  to 0.7. It carries its own room (0.5 s, the room pair at -9 dB) with real early reflections, so less hall than
  drumkit's -14 and no stage reflections on top. All of it is a guess from numbers.
* **Gain.** Written as jazz is played, the kit has a short-term loudness of -33 to -29 LUFS, 7 to 11 dB under one
  reference note. The config's default gain is 0 dB; a piece with this kit sets `gain` in its own mix config.
* **Visual kind.** `"drumkit_jazz": "drums"` in `VISUAL_KIND` (`music/export/app_export.py`), as the two others.
* **Credit.** A row in `CREDITS.md`: `| Jazz drum kit (`drumkit_jazz`) | Versilian Studios and Karoryfer Samples,
  Virtuosity Drums 0.925 (played by Austin McMahon) | CC0-1.0 | `music/instruments/drumkit/README.md` |`. Two
  sentences there become untrue: "(Virtuosity Drums was measured, not used)" in the drum kit's row and "Virtuosity
  Drums and the FreePats accordion were measured but are in no render yet"; `docs/LIBRARIES.md` counts the libraries
  instruments were built from (one more).
* **Shared tables, not touched here:** `python music/perform/instruments.py --update`, `python
  music/tools/dynamic_tables.py` (it will measure key 35, the kick with the wires off: the lowest key of the `hit`
  range, about -22.3 LUFS at velocity 92), `music/perform/response.json` if the two other kits are in it.
  `python music/tests/test_orchestra.py` fails until the tables and the seat exist.
* **CONTRACT section 4** needs the id and its key map (the table above); section 5 needs nothing: no drum of this
  kit is under the reference window.
* **The cache** is new: `music/.cache/drumkit/jazz_<hash of drumkit_jazz_prep.py>/`, 404 MB, built on first use in
  9 s. The folders of this work's earlier versions are deleted; Big Rusty's `601b20eed9d9` is untouched.
* **Composers:** the velocities in "drumkit_jazz: how to write for it" belong in `music/compose/COMPOSING.md` if
  that file lists such things per instrument.
* **Follow-ups that would each be work of their own:** brushes for this kit (the library has none; Karoryfer Swirly
  Drums, which `docs/LIBRARIES.md` holds back, is the brushes-only library: a download the owner would have to
  approve); the snare with the wires off in its other strokes (80 files, recorded, not mapped); the hand percussion
  of Virtuosity Drums (1,408 files on General MIDI's keys 54 to 84) if no sibling built it.

### drumkit and drumkit_brushes (as handed over on 2026-12-08; since done)

* **Seat.** The kit is a finished stereo picture: `pan 0.0`. `width 0.7` is suggested: at 1.0 the floor toms lean 9 to
  13 dB left. Hall send: `-14` for sticks, `-12` for brushes. Both are guesses from the hall's 2.4 s and the kit's density
  (eight strokes a second); the taiko's -8 would wash a kit out. Stem `perc`, family percussion.
* **Visual kind.** `drums` fits both ids today. A kit laid out on the stage (hi-hat, cymbals, toms where they sound)
  would be a new kind in the app; the positions are the pan table above.
* **Shared tables, not touched here:** `music/tools/dynamic_tables.json` (it will measure key 35, the undamped kick: the
  lowest key of the `hit` range, about -23.6 LUFS at velocity 92), `music/perform/instruments.json`,
  `music/perform/response.json`, and `CREDITS.md` (Big Rusty Drums is in use; Virtuosity Drums is not, it was only
  measured).
* **CONTRACT section 4** needs the two ids and their key maps (the tables above), and section 5 a line for the three
  drums under the reference window.
* **The cache** is new: `music/.cache/drumkit/<hash>/`, 1.3 GB, built on first use. `MUSIC_CACHE_DIR` shares it.
* **Follow-ups that would each be an instrument of their own:** a jazz kit from Virtuosity Drums (36 snare layers,
  recorded rolls and flams, room microphones): built since, as `drumkit_jazz`; the mallet strokes of this kit; the
  hand percussion of Virtuosity (cowbell, tambourine, congas, on General MIDI's keys 54 to 84) if no sibling builds it.
