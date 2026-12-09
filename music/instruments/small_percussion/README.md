# small_percussion: aux_percussion, hand_drums, toms

The light percussion the orchestra lacked: 48 key-mapped (unpitched) sounds in three instruments, all from the two
pinned CC0 libraries (234 recordings used as 249 single takes, and 11 roll recordings; nothing synthesised).

```
python music/vo.py test small_percussion                             # 1440 rows (1300 checks), 0 failures, 95-130 CPU s
python music/instruments/small_percussion/make_audition.py           # audition/<id>_v1.* (tag = VERSION)
python music/vo.py --json instruments                                # the three ids with their key maps
```

| id | what | keys | max_polyphony | tail |
| --- | --- | --- | --- | --- |
| `aux_percussion` | triangle, tambourine, woodblocks, claves, sleigh bells, shaker, maracas, cabasa, guiro, cowbell, agogo, slapstick, ratchet, vibraslap, hi-hat, claps | 25 | 8 (three or four players) | 6.0 s (the open triangle) |
| `hand_drums` | bongos, three congas, darbuka, two frame drums, cajon | 19 | 4 (two players) | 2.5 s |
| `toms` | four concert toms, high to low | 4 | 4 | 2.5 s |

**Why these three ids.** An id is one seat in the mix and one track in a score. The auxiliary instruments are
what one percussion desk plays between other duties; the hand drums are a different group of players (and a
different place on a stage: in front, close and dry); the toms belong with the drums. Splitting further (metal /
wood) would have made six seats out of one desk; merging would have put congas where the triangle sits.

**Why these key numbers.** General MIDI's percussion map wherever it has the sound (triangle 80/81, tambourine 54,
cowbell 56, vibraslap 58, agogo 67/68, cabasa 69, maracas 70, guiro 73/74, claves 75, woodblocks 76/77, shaker 82,
sleigh bells 83, hi-hat 42/44/46, clap 39, bongos 60/61, congas 62-64, toms 41/45/47/50): a `score.mid` then plays
sensibly in any GM player, and the numbers are the ones a composer already knows. Sounds GM lacks sit on free
neighbours. Compose by name: `inst.KEYS["triangle_open"]`, or `instrument.KEYS[id][name]`.

## Key maps

`hit` rings out naturally (the event's duration is ignored). `roll` lasts the event's duration, follows
`velocity/127 * expr(t)` (write crescendos with `expr`), then stops and rings. `choke` is a hit damped by hand at the
event end (90 ms to silence). No params. `problems()` rejects unmapped keys, fractional keys and articulations a key
does not have (`PlayabilityError`).

### aux_percussion

| key | name in `KEYS` | sound | articulations | recordings (VCSL unless noted) |
| --- | --- | --- | --- | --- |
| 28 | `slapstick` | slapstick (whip) | hit | Slapstick: quiet rr1-2, loud rr1, rr3 |
| 30 | `ratchet` | ratchet; hit = one short crank | hit, roll | Ratchet1 Crank rr1, rr3; roll: Ratchet1 Fast |
| 39 | `clap` | hand clap, one player | hit | Claps: SoloClap vl1-4 (four dynamics, one take each) |
| 40 | `claps` | hand claps, a group | hit | Claps: Clap rr1-6 |
| 42 | `hihat_closed` | hi-hat closed | hit | Hi-Hat: HitC v1-4 x rr1-2 |
| 44 | `hihat_pedal` | hi-hat pedal (foot close) | hit | Hi-Hat: Close rr1-2 |
| 46 | `hihat_open` | hi-hat open | hit, choke | Hi-Hat: HitO rr1-2 |
| 54 | `tambourine` | tambourine; hit = struck, roll = shake roll | hit, roll | VSCO 2 CE Percussion: Tamb1-Hit v1-2 x rr1-2 (Sum); roll: VCSL Tamb1 Roll v2, v3 |
| 55 | `tambourine_shake` | tambourine, one shake (jingles only) | hit | Tambourine 1: Shake rr1-2 |
| 56 | `cowbell` | cowbell | hit | VSCO 2 CE Percussion: Cowbell1-Hit v1-4 x rr1-2 (Sum) |
| 58 | `vibraslap` | vibraslap | hit | Vibraslap/Legacy rr1-4 |
| 67 / 68 | `agogo_high` / `agogo_low` | agogo bells | hit | Agogo High v1-3, Low v1-2 (one take per dynamic) |
| 69 | `cabasa` | cabasa; hit = one twist | hit, roll | Cabasa1 Rub v1-2 x rr1-2; roll: VSCO 1 cabasa_roll2 |
| 70 | `maracas` | maracas; hit = one shake | hit, roll | VSCO 1 varWood: maraca1, 2, 4, 5; roll: maraca_shake |
| 73 / 74 | `guiro_short` / `guiro_long` | guiro scrapes | hit | Guiro/Legacy: short 1-5; long, long2 |
| 75 | `claves` | claves | hit | VSCO 2 CE Percussion: Claves1-Hit v1-3 x rr1-2 (Sum) |
| 76 / 77 | `woodblock_high` / `woodblock_low` | woodblocks | hit | Woodblock: wood_click pp x3, mp, f x2, ff, click3 vl1-2; high = the same block 4 semitones up |
| 79 | `triangle_closed` | triangle closed (fully muted, a dry tick) | hit | Triangles: Triangle3 HitFM v1-2 x rr1-2 |
| 80 | `triangle_damped` | triangle damped (hand on it, a short ping) | hit | Triangle3 HitM v1-2 x rr1-2 |
| 81 | `triangle_open` | triangle open | hit, roll, choke | Triangle3 Hit v1-2 x rr1-2; roll: Triangle3 Roll |
| 82 | `shaker` | shaker; hit = one shake, an accent when loud | hit, roll | Shaker, Large: Shake1U x2 (soft), Shake1D x2, Hit x2 (accent); roll: the up and down shakes alternating |
| 83 | `sleigh_bells` | sleigh bells; hit = one shake | hit, roll | Sleigh Bells: Sleighbells Hit rr1-2; roll: sleighbell2_shake1 |

### hand_drums

| key | name in `KEYS` | sound | articulations | recordings (VCSL) |
| --- | --- | --- | --- | --- |
| 57 / 59 | `bongo_high_muted` / `bongo_low_muted` | bongos, muted | hit | Bongos: BongoH HitMuted1, BongoL HitMuted2, v1-3 x rr1-2 |
| 60 / 61 | `bongo_high` / `bongo_low` | bongos, open (461 Hz / 238-265 Hz) | hit, roll | BongoH / BongoL Hit1 v1-3 x rr1-2 |
| 62 | `quinto_bass` | high conga (quinto), bass tone (palm, muted) | hit | Conga: Quinto HitFM1 v1-2 x rr1-2 |
| 63 | `quinto_open` | high conga, open tone (215 Hz) | hit, roll | Quinto HitN v1-3 x rr1-2 |
| 64 | `tumba_open` | low conga (tumba), open tone (138 Hz) | hit, roll | Tumba HitN v1 rr2, v2-4 x rr1-2 |
| 65 | `tumba_bass` | low conga, bass tone | hit | Tumba HitFM v2-4 x rr1-2 |
| 66 | `conga_open` | middle conga, open tone (164 Hz) | hit, roll | Conga HitN v1-3 x rr1-2 |
| 67 | `conga_bass` | middle conga, bass tone | hit | Conga HitFM v1-2 x rr1-2 |
| 68 | `darbuka_dum` | darbuka dum (bass, centre; 144 Hz) | hit | Darbuka_1 vl1-2 x rr1-2 |
| 69 | `darbuka_tek` | darbuka tek (rim, bright) | hit, roll | Darbuka_2 vl1-2 x rr1-2 |
| 70 | `darbuka_ka` | darbuka ka (lighter rim stroke) | hit | Darbuka_3 vl1-2 x rr1-2 |
| 71 / 72 | `frame_large` / `frame_large_muted` | large frame drum (87 Hz), open / muted | hit, roll (open) | Frame Drum: HDrumL Hit / HitMuted v2-3 x rr1-2 |
| 73 / 74 | `frame_small` / `frame_small_muted` | small frame drum, open / muted | hit, roll (open) | HDrumS Hit / HitMuted v2-3 x rr1-2 |
| 75 | `cajon_bass` | cajon bass (80 Hz) | hit | Cajon: hit2 pp, mp, f; hit3 p, mp, f (11 takes, five dynamics) |
| 76 | `cajon_slap` | cajon slap | hit | Cajon: hit1 mp, f, fff x rr1-2 |

GM numbers hold for 60-64 (high/low bongo, mute/open high conga, low conga); the rest of this map is ours.

### toms

| key | name in `KEYS` | sound | measured pitch | articulations | recordings (VCSL) |
| --- | --- | --- | --- | --- | --- |
| 50 | `tom_1` / `high` | tom 1, high | 129 Hz (C3 - 25 cents) | hit, roll | tom 2's drum, 3.1 semitones up |
| 47 | `tom_2` / `mid` | tom 2 | 108.5 Hz (A2 - 23 cents) | hit, roll | Tom 1/Stick: TomH HitS v2-4 x rr1-2; TomH RollS v1-2 |
| 45 | `tom_3` / `low` | tom 3 | 90.2 Hz (F#2 - 43 cents) | hit, roll | Tom 2/Stick: TomL HitS v2-4 x rr1-2; TomL RollS v1-2 |
| 41 | `tom_4` / `floor` | tom 4, floor | 73.3 Hz (D2) | hit, roll | Legacy Toms/tenor_lower, 19 takes in five dynamics, 2.75 semitones down; roll: tom 3's, 3.8 down |

The libraries hold two tom pitches only (109 and 91 Hz, each recorded twice: the modern 'Tom 1/2' and the legacy
'tenor higher/lower'). A set of four needs two more: both are resampled neighbours (shorter and brighter when
smaller, longer and darker when larger, like another shell size). They are concert toms, a minor third to a
fourth apart; nothing here sounds like a small rack tom.

## The attack is on the event

Every take is placed by its **attack**, not by its first sample; what sounds before the attack is played before
the event (2 ms of pre-roll for a struck sound; the wind-up of a shake: up to 183 ms for the long guiro scrape,
45-100 ms for the shaker, 15-59 ms for the tambourine shake). Two definitions, each applied to the stroke exactly
as it leaves the instrument:

* **strike** (everything that is hit): the 0.5 ms RMS envelope first reaches -20 dB of its maximum;
* **gesture** (shaker, maracas, cabasa, guiro, tambourine shake): the half-rise, where the 10 ms RMS envelope first
  reaches -6 dB of its maximum.

Measured by the test's own detectors on the rendered audio, at a time that is on no grid (0.4371 s), seven
velocities, at least 21 strokes per key and every one of the 249 takes heard at least once: **worst error 0.00 ms**
on all 48 keys. Rolls start on their first stroke: worst 0.89 ms (shaker), 0.65 ms (small frame drum), 0.0 for the
recorded rolls. A stroke written at 0 s starts on its attack sample; a lead-in that would begin before 0 s is faded
in at 0.

What that number does not say: for a slow rise the definition itself is soft. The shaker's up-stroke sits within
0.5 % of its half-way level for 4 ms; whether "half" means 0.5 or -6 dB (0.5012) moved its attack by 1.9 ms. The
placement is exact; where a listener hears the beat of a swish is a matter of several milliseconds.

## Levels

Every take is normalised by its own momentary-max loudness, so alternating takes and dynamic layers are equally
loud at equal velocity. Velocity curve (the drums folder's, so the percussion shares one dynamic scale):
`(v/96)^1.6` below 96, `(v/96)^1.2` above: v30 = -16 dB, v64 = -5.6 dB, v127 = +2.9 dB re v96.

**The rule.** A hit at velocity 96 is at **-20 LUFS** (momentary max, CONTRACT 5). No stroke leaves the instrument
above **-3.2 dBTP** (the contract's -3 dBFS at velocity 127, kept for the true peak): a loud stroke that would is
limited for a few ms around its peak. Each take may be limited by at most 4 dB and only as far as it costs under
1 dB of loudness (measured per take: a drum with a stick spike on a long tone loses nothing, a clave is nothing but
its transient). A sound whose hardest stroke would need more is lowered by the excess instead: it is **peak-matched**
(its velocity-127 peak equals every other sound's) and sits below -20 LUFS.

Result: **31 of 48 keys are within 1.5 dB of the reference** (aux 14 of 25, hand drums 13 of 19, toms 4 of 4).
The other 17 are short, dry sounds whose 400 ms loudness is far below their peak; their targets are in the tables
(marked *): slapstick -30.5, hand clap -31.0, claves -28.0, maracas -27.0, group claps -25.6, triangle closed -25.2,
cowbell -25.0, darbuka tek -24.2, bongo high muted -23.9, cajon slap -23.7, woodblocks -23.6 / -23.2, frame large
muted -23.4, darbuka ka -23.1, shaker -22.1, frame small muted -22.1, hi-hat pedal -21.7. Every key is within 1.0 dB
of its own target (checked). This is the drums folder's `ka` exception, as a rule instead of a list.

Loudness rises with velocity on every key: the largest step down across 16 velocity steps is 0.00 dB. v30 to v120
spans 17.8 to 21.0 dB (contract: at least 10). Timbre moves through the recorded dynamic layers (dithered, never two
takes mixed) and a velocity shelf of 3 dB per 96 velocities.

**Headroom.** Single stroke at velocity 127: -3.2 dBFS, -3.2 dBTP on every key. Several ff strokes at once are
caught by a safety bus limiter at -1.8 dBTP (4x oversampled detection, 3 ms look-ahead, 80 ms release): 2.3 to
3.8 dB in the grooves, 5 to 7.5 dB for four to six keys at velocity 127 within 20 ms.

## Measured: velocity to loudness, and the rolls

Dry, momentary-max LUFS of one hit (mean of 3 strokes); "attack worst" is the largest error of the attack against
the event time in the test (ms).

### aux_percussion: hits

| key | sound | v16 | v32 | v48 | v64 | v80 | v96 | v112 | v127 | v30 to v120 | target v96 | peak v127 (dBFS) | attack worst (ms) | distinct takes per layer |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 28 | slapstick | -56.7 | -46.9 | -41.0 | -36.5 | -33.3 | -30.4 | -28.6 | -26.9 | 20.2 dB | -30.5 * | -4.0 | 0.0 | 2/2 |
| 30 | ratchet | -48.5 | -38.4 | -32.4 | -27.9 | -24.4 | -21.5 | -19.6 | -18.5 | 20.5 dB | -21.4 * | -3.2 | 0.0 | 2 |
| 39 | hand clap, one player | -56.6 | -46.9 | -40.8 | -36.7 | -33.5 | -30.9 | -29.1 | -28.6 | 19.3 dB | -31.0 * | -3.2 | 0.0 | 1/1/1/1 |
| 40 | hand claps, a group | -51.5 | -41.7 | -35.9 | -31.7 | -28.4 | -25.7 | -23.9 | -22.9 | 19.4 dB | -25.6 * | -3.2 | 0.0 | 6 |
| 42 | hi-hat closed | -46.2 | -36.2 | -30.5 | -26.3 | -22.9 | -20.0 | -18.0 | -16.4 | 19.8 dB | -20.0 | -3.2 | 0.0 | 2/2/2/2 |
| 44 | hi-hat pedal | -48.4 | -38.4 | -32.4 | -28.1 | -24.6 | -21.7 | -20.0 | -18.9 | 20.0 dB | -21.7 * | -3.2 | 0.0 | 2 |
| 46 | hi-hat open | -46.2 | -36.4 | -30.5 | -26.2 | -22.8 | -20.0 | -18.1 | -16.6 | 20.0 dB | -20.0 | -8.0 | 0.0 | 2 |
| 54 | tambourine | -47.0 | -37.0 | -30.9 | -26.4 | -22.9 | -20.0 | -18.0 | -16.3 | 20.9 dB | -20.0 | -3.8 | 0.0 | 2/2 |
| 55 | tambourine single shake | -47.1 | -37.1 | -31.0 | -26.6 | -23.0 | -20.1 | -18.0 | -16.3 | 20.9 dB | -20.0 | -3.3 | 0.0 | 2 |
| 56 | cowbell | -50.6 | -40.6 | -35.0 | -30.9 | -27.6 | -24.9 | -23.2 | -21.9 | 18.8 dB | -25.0 * | -3.8 | 0.0 | 1/1/2/2 |
| 58 | vibraslap | -46.6 | -36.7 | -30.7 | -26.4 | -22.9 | -20.1 | -18.2 | -16.7 | 20.2 dB | -20.0 | -3.2 | 0.0 | 4 |
| 67 | agogo bell high | -47.3 | -37.4 | -31.4 | -27.2 | -23.8 | -20.9 | -19.4 | -18.4 | 19.5 dB | -20.9 * | -3.2 | 0.0 | 1/1/1 |
| 68 | agogo bell low | -45.3 | -35.6 | -29.9 | -25.8 | -22.7 | -20.0 | -18.3 | -17.0 | 19.0 dB | -20.0 | -3.2 | 0.0 | 1/1 |
| 69 | cabasa | -47.2 | -37.1 | -31.0 | -26.7 | -23.0 | -20.1 | -18.0 | -16.3 | 21.0 dB | -20.0 | -3.2 | 0.0 | 2/2 |
| 70 | maracas | -53.6 | -43.7 | -37.7 | -33.3 | -29.9 | -27.0 | -25.4 | -24.4 | 19.9 dB | -27.0 * | -3.3 | 0.0 | 4 |
| 73 | guiro short scrape | -46.3 | -36.5 | -30.7 | -26.5 | -23.2 | -20.5 | -18.7 | -17.3 | 19.6 dB | -20.0 | -3.2 | 0.0 | 5 |
| 74 | guiro long scrape | -46.0 | -36.2 | -30.3 | -26.2 | -22.9 | -20.1 | -18.3 | -16.8 | 19.6 dB | -20.0 | -4.4 | 0.0 | 2 |
| 75 | claves | -53.6 | -43.9 | -37.8 | -33.8 | -30.5 | -27.9 | -26.2 | -25.4 | 18.9 dB | -28.0 * | -3.2 | 0.0 | 1/1/2 |
| 76 | woodblock high | -49.0 | -39.1 | -33.2 | -29.2 | -26.1 | -23.5 | -21.9 | -21.1 | 18.5 dB | -23.6 * | -3.2 | 0.0 | 2/2/1/2 |
| 77 | woodblock low | -48.3 | -38.5 | -32.8 | -28.8 | -25.7 | -23.1 | -21.5 | -20.7 | 18.3 dB | -23.2 * | -3.2 | 0.0 | 2/2/1/2 |
| 79 | triangle closed | -52.2 | -42.1 | -35.9 | -31.6 | -28.1 | -25.2 | -23.5 | -22.5 | 20.3 dB | -25.2 * | -3.2 | 0.0 | 2/2 |
| 80 | triangle damped | -46.8 | -36.8 | -30.6 | -26.3 | -22.8 | -19.9 | -18.1 | -16.6 | 20.4 dB | -20.0 | -3.2 | 0.0 | 2/2 |
| 81 | triangle open | -46.4 | -36.5 | -30.4 | -26.1 | -22.8 | -20.0 | -18.1 | -16.7 | 20.2 dB | -20.0 | -3.2 | 0.0 | 2/2 |
| 82 | shaker | -48.5 | -38.6 | -32.7 | -28.4 | -25.0 | -22.2 | -20.2 | -19.0 | 19.8 dB | -22.1 * | -3.2 | 0.0 | 2/2/2 |
| 83 | sleigh bells | -47.0 | -36.9 | -30.9 | -26.5 | -23.0 | -20.0 | -18.0 | -16.2 | 20.9 dB | -20.0 | -3.5 | 0.0 | 2 |

### aux_percussion: rolls

| key | sound | built from | level v96, steady (LUFS) | v40 / v127 (LUFS) | evenness 4 s / 12 s (dB) | raw take (dB) | crescendo rise (dB) | first stroke (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 30 | ratchet | recorded: Ratchet1_Fast_rr1_Mid | -20.9 | -34.7 / -17.2 | 0.3 / 0.38 | 0.56 | 16.7 | 0.0 |
| 54 | tambourine | recorded: Tamb1_Roll_v2_rr1_Mid, Tamb1_Roll_v3_rr1_Mid | -20.9 | -34.7 / -17.1 | 0.23 / 0.25 | 0.40 | 16.6 | 0.0 |
| 69 | cabasa | recorded: cabasa_roll2 | -21.0 | -34.8 / -17.2 | 1.31 / 0.9 | 1.19 | 16.6 | 0.0 |
| 70 | maracas | recorded: maraca_shake | -23.2 | -37.0 / -19.4 | 0.95 / 1.2 | 1.74 | 16.5 | 0.0 |
| 81 | triangle open | recorded: Triangle3_Roll_v2_rr1_Mid | -21.8 | -34.9 / -18.3 | 0.81 / 0.74 | 1.52 | 17.9 | 0.0 |
| 82 | shaker | single strokes, 9/s | -21.0 | -33.9 / -16.9 | 0.86 / 0.78 | - | 18.8 | 0.89 |
| 83 | sleigh bells | recorded: sleighbell2_shake1 | -20.9 | -34.5 / -17.2 | 0.51 / 0.52 | 0.96 | 16.4 | 0.0 |

### hand_drums: hits

| key | sound | v16 | v32 | v48 | v64 | v80 | v96 | v112 | v127 | v30 to v120 | target v96 | peak v127 (dBFS) | attack worst (ms) | distinct takes per layer |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 57 | bongo high, muted | -48.8 | -39.2 | -33.6 | -29.6 | -26.5 | -23.9 | -22.3 | -21.2 | 18.3 dB | -23.9 * | -3.2 | 0.0 | 2/2/2 |
| 59 | bongo low, muted | -46.1 | -36.4 | -30.8 | -26.8 | -23.7 | -21.3 | -19.7 | -18.5 | 18.4 dB | -21.2 * | -3.2 | 0.0 | 2/2/2 |
| 60 | bongo high, open | -46.0 | -36.3 | -30.7 | -26.7 | -23.6 | -21.2 | -19.9 | -18.8 | 18.0 dB | -21.1 * | -3.2 | 0.0 | 2/2/2 |
| 61 | bongo low, open | -45.8 | -36.2 | -30.5 | -26.5 | -23.4 | -20.9 | -19.7 | -18.7 | 17.9 dB | -20.9 * | -3.2 | 0.0 | 2/2/2 |
| 62 | conga high (quinto), bass tone | -45.9 | -36.3 | -30.7 | -26.7 | -23.6 | -21.2 | -19.4 | -18.2 | 18.5 dB | -21.1 * | -3.2 | 0.0 | 2/2 |
| 63 | conga high (quinto), open tone | -44.9 | -35.2 | -29.6 | -25.6 | -22.5 | -20.0 | -18.4 | -17.1 | 18.4 dB | -20.0 | -3.2 | 0.0 | 2/2/2 |
| 64 | conga low (tumba), open tone | -44.8 | -35.2 | -29.6 | -25.6 | -22.5 | -20.0 | -18.4 | -17.2 | 18.2 dB | -20.0 | -3.2 | 0.0 | 1/2/2/2 |
| 65 | conga low (tumba), bass tone | -44.9 | -35.2 | -29.6 | -25.6 | -22.5 | -20.0 | -18.4 | -17.4 | 18.3 dB | -20.0 | -3.2 | 0.0 | 2/2/2 |
| 66 | conga middle, open tone | -44.9 | -35.2 | -29.6 | -25.6 | -22.5 | -20.0 | -18.4 | -17.1 | 18.4 dB | -20.0 | -3.2 | 0.0 | 2/2/2 |
| 67 | conga middle, bass tone | -44.9 | -35.2 | -29.4 | -25.6 | -22.5 | -20.0 | -18.4 | -17.1 | 18.5 dB | -20.0 | -3.2 | 0.0 | 2/2 |
| 68 | darbuka dum | -44.9 | -35.2 | -29.6 | -25.6 | -22.5 | -20.0 | -18.5 | -17.1 | 18.5 dB | -20.0 | -3.2 | 0.0 | 2/2 |
| 69 | darbuka tek | -49.2 | -39.6 | -33.9 | -29.9 | -26.7 | -24.3 | -22.9 | -21.7 | 18.3 dB | -24.2 * | -3.2 | 0.0 | 1/2 |
| 70 | darbuka ka | -48.1 | -38.4 | -32.8 | -28.8 | -25.7 | -23.1 | -21.7 | -20.7 | 18.2 dB | -23.1 * | -3.2 | 0.0 | 2/2 |
| 71 | frame drum large, open | -44.9 | -35.2 | -29.6 | -25.6 | -22.5 | -20.0 | -18.5 | -17.1 | 18.5 dB | -20.0 | -3.2 | 0.0 | 2/2 |
| 72 | frame drum large, muted | -48.2 | -38.6 | -33.0 | -29.0 | -25.9 | -23.4 | -22.3 | -21.0 | 18.0 dB | -23.4 * | -3.2 | 0.0 | 2/2 |
| 73 | frame drum small, open | -45.0 | -35.4 | -29.8 | -25.8 | -22.7 | -20.2 | -18.9 | -17.6 | 18.2 dB | -20.2 * | -3.2 | 0.0 | 2/2 |
| 74 | frame drum small, muted | -47.0 | -37.3 | -31.7 | -27.7 | -24.6 | -22.2 | -20.9 | -19.7 | 18.1 dB | -22.1 * | -3.2 | 0.0 | 2/2 |
| 75 | cajon bass | -46.0 | -36.4 | -30.8 | -26.8 | -23.7 | -21.2 | -19.7 | -18.7 | 17.9 dB | -21.2 * | -3.2 | 0.0 | 2/2/2/2/3 |
| 76 | cajon slap | -48.9 | -39.2 | -33.5 | -29.5 | -26.3 | -23.7 | -22.1 | -21.1 | 18.5 dB | -23.7 * | -3.2 | 0.0 | 2/2/2 |

### hand_drums: rolls

| key | sound | built from | level v96, steady (LUFS) | v40 / v127 (LUFS) | evenness 4 s / 12 s (dB) | raw take (dB) | crescendo rise (dB) | first stroke (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 60 | bongo high, open | single strokes, 15/s | -22.0 | -34.2 / -18.3 | 0.62 / 0.58 | - | 18.2 | 0.03 |
| 61 | bongo low, open | single strokes, 14/s | -21.8 | -34.0 / -18.2 | 0.54 / 0.48 | - | 17.8 | 0.03 |
| 63 | conga high (quinto), open tone | single strokes, 13/s | -21.1 | -33.6 / -17.1 | 0.97 / 1.05 | - | 19.5 | 0.13 |
| 64 | conga low (tumba), open tone | single strokes, 12/s | -20.9 | -33.1 / -17.1 | 0.61 / 0.54 | - | 18.5 | 0.15 |
| 66 | conga middle, open tone | single strokes, 12.5/s | -21.2 | -33.4 / -17.5 | 0.79 / 0.7 | - | 18.7 | 0.0 |
| 69 | darbuka tek | single strokes, 16/s | -25.3 | -37.5 / -21.5 | 0.66 / 0.55 | - | 17.6 | 0.03 |
| 71 | frame drum large, open | single strokes, 11/s | -20.7 | -32.7 / -17.2 | 0.82 / 0.98 | - | 17.5 | 0.5 |
| 73 | frame drum small, open | single strokes, 13/s | -20.9 | -33.8 / -16.8 | 0.97 / 0.94 | - | 18.5 | 0.65 |

### toms: hits

| key | sound | v16 | v32 | v48 | v64 | v80 | v96 | v112 | v127 | v30 to v120 | target v96 | peak v127 (dBFS) | attack worst (ms) | distinct takes per layer |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 41 | tom 4, floor | -46.0 | -36.4 | -30.8 | -26.8 | -23.7 | -21.2 | -19.6 | -18.8 | 18.0 dB | -21.2 * | -3.2 | 0.0 | 5/5/2/3/4 |
| 45 | tom 3 | -45.3 | -35.7 | -29.9 | -26.1 | -23.0 | -20.4 | -19.1 | -18.2 | 17.8 dB | -20.4 * | -3.2 | 0.0 | 2/2/2 |
| 47 | tom 2 | -44.9 | -35.2 | -29.4 | -25.6 | -22.5 | -20.0 | -18.5 | -17.7 | 17.9 dB | -20.0 | -3.2 | 0.0 | 2/2/2 |
| 50 | tom 1, high | -45.7 | -36.0 | -30.2 | -26.4 | -23.3 | -20.8 | -19.2 | -18.5 | 18.0 dB | -20.8 * | -3.2 | 0.0 | 2/2/2 |

### toms: rolls

| key | sound | built from | level v96, steady (LUFS) | v40 / v127 (LUFS) | evenness 4 s / 12 s (dB) | raw take (dB) | crescendo rise (dB) | first stroke (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 41 | tom 4, floor | recorded: TomL_RollS_v1_rr1_Mid -3.8 st, TomL_RollS_v2_rr1_Mid -3.8 st | -20.9 | -33.0 / -18.0 | 0.83 / 0.89 | 1.58 | 17.1 | 0.0 |
| 45 | tom 3 | recorded: TomL_RollS_v1_rr1_Mid, TomL_RollS_v2_rr1_Mid | -20.9 | -33.0 / -18.0 | 0.76 / 0.81 | 1.56 | 17.5 | 0.0 |
| 47 | tom 2 | recorded: TomH_RollS_v1_rr1_Mid, TomH_RollS_v2_rr1_Mid | -21.5 | -34.3 / -18.5 | 0.55 / 0.57 | 1.23 | 18.0 | 0.0 |
| 50 | tom 1, high | recorded: TomH_RollS_v1_rr1_Mid +3.1 st, TomH_RollS_v2_rr1_Mid +3.1 st | -21.7 | -33.9 / -18.8 | 0.48 / 0.55 | 1.23 | 18.2 | 0.0 |

\* peak-matched below the reference level (see the rule above). "Distinct takes per layer", soft to loud: files
that are the same stroke twice count once (next section).

## How it is built

Libraries: **VCSL** (`library("vcsl")`: `Idiophones/Struck Idiophones`, `Membranophones/Struck Membranophones`) and
**VSCO 2 CE** (`library("vsco2ce")`: `Percussion`, `VSCO 1 Percussion`), both **CC0 1.0**. Everything else is our
own code. `small_percussion_engine.py` takes its ideas from the drums folder (prepared takes, per-take loudness
normalisation, dithered layers, rolls from random splices, a bus limiter) and imports nothing from it (CONTRACT 1).
There is no disk cache of its own: takes are prepared in memory per process (10-19 s for all 260 takes;
only the keys a score uses are prepared), from `core.samples`' cache.

* **Preparation** (`prepare`): optional resampling, a high-pass (30 Hz to 400 Hz by instrument: these are quiet
  takes with rumble under them), the two channels balanced in energy (CONTRACT 6: centred; at most +-3 dB), the
  attack found, the lead-in kept (a gesture's wind-up from where it is 34 dB under the peak), a natural tail fade
  between -40 and -62 dB re the peak (a take cut off in the source is faded over its last 30 %).
* **Alternating takes.** Per stroke: a dithered layer (with +-8 velocities of scatter, so neighbour layers lend
  their takes), then a take from another *group* than the last stroke's, 3-4 detune variants (+-4 to +-14 cents;
  none for the open triangle, sleigh bells and open hi-hat, whose rings would beat against a detuned copy), a random
  "where it was struck" peaking EQ of +-1 dB (struck sounds only), +-0.3 dB of level.
* **Groups.** The libraries ship "round robins" that are the same stroke twice: wood_click_pp rr1/rr2 correlate
  0.98 in their attacks, Claves1 v1 rr1/rr2 0.99, v2 0.96, Cowbell1 v1 and v2 0.95, wood_click_f rr1/rr2 0.91 (two
  different strokes of one drum: 0.1 to 0.6). Takes of a layer that correlate above 0.9 are one group
  (`OneShot.groups()`); the tables count distinct takes.
* **Recorded rolls** (triangle, tambourine, ratchet, sleigh bells, cabasa, maracas, toms): the take from its own
  first stroke, then random runs of its steady part joined **at envelope minima** with equal-power crossfades (a
  shake keeps its pulse; never a fixed loop), a slow leveller toward the body's own level (it also tames a recorded
  opening accent), the layer nearest the current dynamic (neighbours crossfade over 0.3 s), and the take's recorded
  stop and ring at the note-off. The triangle's ring after a roll is shortened (natural: 4.4 dB/s, 13 s to -60 dB;
  here T60 4.4 s) so it fits the 6 s tail.
* **Stroke rolls** (hand drums, shaker): single strokes on a grid of 9 to 16 per second with 2.5-4 ms of scatter,
  alternating hands, every stroke another take, each damped by the next (50-80 ms: the finger that lands damps the
  head), the level calibrated once on a humanised roll (fixed seed).

## Left out, and why

* **Finger cymbals: left out.** One recording in both libraries (`Fing_Cymb.wav`), peaking at -36.6 dBFS over a
  noise floor 35 dB below; the ring is under the noise after 0.5 s. Too few and too poor.
* **Conga slap: not offered.** No slap was recorded. `HitN` is the open tone; `HitFM` has its energy at 79-85 Hz
  on all three drums with the open-tone mode missing, which I read as the bass tone (palm in the centre, left on
  the head). VSCO's `Tap` takes peak at -41 to -58 dBFS, under the noise. `Tumba_HitN_v1_rr1` (-58 dBFS) is left out.
* **Slapstick rr2:** 10 ms of digital silence 105 ms into the file (a dropout). **Cajon hit3 f rr1:** clipped (17
  samples at full scale). **maraca3:** cut off 21 dB under its peak. **Frame drum `Hand` takes:** -56 / -60 dBFS.
* **Not used because one key is one instrument:** Tambourines 2-5, Triangles 1 and 6 and the legacy triangles,
  Claves2 and the legacy claves, Cowbell2 and Cowbell1 Normal/Muted (single takes), the legacy agogo bells and
  cowbells, Ratchet2, the modern guiro (one take per stroke kind; the legacy one has five short and two long),
  `wood_click2` (one take of a higher block), the small shaker (slices cut out of a pattern, ending 10-30 dB
  under their peak; its roll is another, brighter shaker), `Shaker - Legacy`, Camo's shaker, the legacy cabasa
  hits, the cabasa `Hit`, the legacy sleigh-bell hits, the legacy 'tenor higher' tom (iteration 6).
* **Other unused material:** hi-hat `HitLoose` (half open) and `HitOC`, Darbuka 4 (a softer dum) and 5 (a
  two-stroke ruff with the tail of the previous stroke at the file start), the bongos' recorded rolls (1.8 s finger
  rolls that end in an accent), tom mallet hits, rim hits and mallet rolls, Tamb1 Roll v1 (an uneven swell), Ratchet
  Slow (a slow crank has its own tempo), `guiro_long4` and `guiro_superlong` (cut off at -20 / -24 dB), the slit /
  log drums (two pitched notes: a pitched instrument, not a key map).

## Tests (`test_small_percussion.py`: 1440 rows, 1300 checks, 0 failures)

`core.testkit.standard_battery` once per key through a one-key view (reference level, dynamic range, headroom, DC,
note-off clicks, release). Skipped there and done here: `pitch`, `determinism` (its second note is key +- 2:
unmapped), `loudness` for the peak-matched keys (each against its own target), `release` for the vibraslap (its
rattle comes in bursts: 4.4 dB "re-swell" between them).
Own checks, for every key: the attack within 2 ms (above); level at v96 within 1 dB of the target; v127 peak and
true peak under -3; the limiting of the hardest stroke within what its take allows; loudness rising over 16
velocity steps; brightness (reported per key: 45 of 48 are brighter when harder); 10 repeated hits at three
dynamics within 3 dB (worst 1.73 dB) and never identical; successive attacks not alike (correlation <= 0.80 on the
39 keys with two distinct takes in every layer; reported for the 9 where the library has one); tails ending below
-70 dBFS; no click in a decay (rattling sounds: no more than the source take has); a hit starting from silence.
Every roll: first stroke on the event, level, evenness at 4 s and 12 s against the raw take, a 20 s roll that holds
its level within 3 dB, a 0.25 s roll, crescendo (rise >= 12 dB, no dip), note-off click at v40 and v127. Choke.
Key-map playability, `describe()`. Grooves: playable, seeds differ, headroom, DC; **same notes and seed give the
same samples in this process and in a fresh one** (sha256). Run time is checked as CPU time (95-130 s; 110-180 s
of wall time on a machine shared with fifteen other sessions).

## Iterations (each found by a measurement; before -> after)

1. **Attacks 8.4 to 12 ms late on 15 keys** (triangle 8.40, sleigh bells 8.83, bongos 9.4-11.7 ms): the envelope's
   running mean left values a hair below zero, the root made them NaN, the attack index became 0 = the file start
   (the modern VCSL files carry 8.5 ms of silence). Clamped: all struck keys within 0.9 ms.
2. **Levels.** Peak-matching every sound (v96 peak -7 dBFS): 1 of 48 keys at -20 LUFS, most at -22 to -28,
   slapstick -33.1, clap -32.6. Allowing 4 dB of transient limiting everywhere: 30 of 48, but limiting a click
   lowers its loudness: slapstick 3.1 dB under its own target at v96. Limiting bounded by measured loudness loss
   (under 1 dB per take) and true peaks: 31 of 48 at the reference, every key within 1.0 dB of its target.
3. **A stroke written at 0 s lost its attack.** The fade for a lead-in that starts before 0 s covered the first
   3 ms of the stroke itself: hand clap at t = 0, v120: -17.1 dBFS peak and -38.6 LUFS instead of -4.0 and -29.1
   (and a 7.65 dB step DOWN in the velocity curve). Now only what is left of the lead-in is faded.
4. **True peaks.** The limiters worked on samples: single strokes -3.2 dBFS but -0.99 dBTP, the aux groove -1.8
   dBFS but -0.33 dBTP (over the contract's -0.5). Both limiters now detect at 4x: -3.20 and -1.80 dBTP.
5. **Rolls.** Tom 2's recorded roll opens with an accent 5.4 dB over its body: the headroom rule lowered the whole
   roll by 4.6 dB (body -24.8 LUFS for a -21 target). A leveller with the body's level as its target over the
   opening too: accent 2.2 dB, body -21.5 (triangle roll -22.6 -> -21.8). Hand-drum stroke rolls wandered (quinto
   slow std 1.46 dB, frame drums 1.22 / 1.25): each stroke damped by the next within 50-80 ms instead of 120-250:
   0.97 / 0.82 / 0.97 dB.
6. **Tom 1 was 4 dB under the others.** Built from the legacy 'tenor higher' (22 takes) 3.5 semitones up: those
   takes are peakier (crest 16.4-21.1 dB against 13.8-16.6 for the modern toms), level -3.98 dB. Rebuilt from tom
   2's own drum: -0.8 dB. The four toms now sit at -20.8 / -20.0 / -20.4 / -21.2 LUFS.
7. **Machine gun.** Successive-attack correlation 0.88-0.90 on woodblocks, claves, cowbell and tek although every
   layer had "two takes": some are the same stroke twice (see Groups). Grouping plus velocity scatter: woodblocks
   0.73 / 0.75; claves, cowbell and tek stay at 0.87 in the layers where the library has one stroke, and are
   reported as such instead of passing a check they do not deserve.
8. **The half-rise of a slow shake.** Shaker up-stroke 8.5 ms early at v12 (the velocity shelf reshapes a rise
   whose highs come later); the long guiro 29-105 ms off (the rise before "the" maximum jumped between maxima of
   equal height); a last 1.93 ms from -6 dB against 0.5. Now: the first crossing, found on the stroke as it is
   output: 0.00 ms on all takes.
9. **Low end.** The shaker's roll was the library's only recorded shaker roll: another, far brighter shaker (mid
   band -29 dB against -8.8 dB for the hits) with thumps (60-250 Hz 30 dB under the total). Rebuilt from the same
   shaker's own strokes: evenness 0.86 / 0.78 dB, same timbre, 60-250 Hz at -58.8 dB. Hi-hat pedal: the stand's
   thump, 60-250 Hz at -13.5 dB -> -20.4 dB (high-pass 300 Hz, 4th order).

## Self-critique

**Nobody listened to any of this.** I chose takes from names, envelopes, spectra and decay times, and judged the
result by measurement and by the spectrograms in `audition/`. What that cannot tell:

* whether a sound is *pleasant*, or the best of several candidates. Triangle3 was chosen because its set of
  takes is complete and its ring the longest, not because I heard it;
* whether my readings of unnamed articulations are right: conga `HitFM` as the bass tone, Darbuka 1 / 2 / 3 as
  dum / tek / ka (2 is clearly the bright rim stroke; "ka" for 3 is a guess from its lighter, mixed spectrum),
  cajon hit1 as the slap;
* whether 1 dB of loudness lost to limiting at fortissimo is audible as a softened attack on toms and bongos,
  and whether the peak-matched sounds sit right against the rest. The rule is consistent; that is all I can claim;
* whether the splices in a long roll are inaudible. They are at envelope minima, the evenness is better than the
  raw takes' and no test finds a pulse, but a trained ear hears repetition that an envelope spectrum does not.

**Weakest sounds, in order:**

1. **maracas**: four tiny legacy takes (0.3-0.5 s, some cut off 20-30 dB under their peak), one of them much
   peakier than the rest, so the key sits at -27 LUFS; the roll is a 6 s shake that I levelled from 1.74 to 0.95 /
   1.2 dB. Usable as a colour, not as a featured instrument.
2. **tom 1, tom 4 and the high woodblock** are resampled neighbours, and tom 1 shares its takes with tom 2: a
   fill 50 -> 47 can play the same recorded stroke at two pitches.
3. **cabasa roll and sleigh-bell roll** come from other instruments than their hits (the legacy cabasa, the
   legacy sleigh bells): a roll that ends in single strokes changes instrument slightly. The shaker avoids this.
4. **claps, agogo, cowbell, claves, tek**: one distinct stroke per dynamic in some or all layers (the 9 keys
   listed by the test). Repetitions differ by detune, colour and neighbour layers only; fast repeated claves at one
   dynamic will sound like a machine.
5. **guiro**: legacy takes with tails cut 28-45 dB under the peak (faded); the long scrape has two takes of
   fixed lengths (0.6 and 0.95 s) and cannot follow the note length.
6. **cowbell, muted high bongo, middle conga: darker when harder** in the recordings (cowbell centroid 1308 ->
   751 Hz from v32 to v127). I did not equalise against the instrument.

Other limits: a choke is an envelope (90 ms), not a recorded damping; the hi-hat has no half-open sound and its
choke is not a pedal close; the hand drums have no slap, no heel-toe, no finger rolls from recordings; every take is
centred by a level balance, which is cruder than a true re-panning; dense ff writing leans on the bus limiter (up
to 4 dB in the auditions' grooves).

## Note for the lead

* **Seats** (CONTRACT 6 style; suggestions, nothing here is panned):

  | id | pan | width | hall send | stem | visual kind |
  | --- | --- | --- | --- | --- | --- |
  | `aux_percussion` | +0.35 | 0.6 | -9 dB | perc | `sparkle` (many small bright events; `cymbals` if the triangle should read as metal) |
  | `hand_drums` | -0.30 | 0.6 | -12 dB (in front, close and dry) | perc | `drums` |
  | `toms` | +0.10 | 0.8 | -9 dB | perc | `drums` |

  Each instrument is centred; a desk spread (triangle left, tambourine right) would need a pan per key in the
  mixer or in `visual.json`, not here. The key maps for `visual.json` come from `describe()["keymap"]`.
* **Not touched:** `music/core/`, every other instrument, the shared tables (`dynamic_tables.json`,
  `perform/instruments.json`, `perform/response.json`), CONTRACT.md. The contract's id table and key-map table
  need the three ids; this README's key-map tables are written to be copied.
* **For the performance engine:** these are unpitched; `roll` = the notation's tremolo; the peak-matched keys are
  quieter than -20 LUFS at v96 by the amounts above (a response table should carry them).
* **Golden:** `python music/vo.py golden` is 97/97 after `vo build the-tithe --app` in this worktree with the
  folder present.

## Files

`instrument.py` (AuxPercussion, HandDrums, Toms, `INSTRUMENTS`, `KEYMAP`, `KEYS`), `small_percussion_engine.py`
(takes, attack detectors, level rule, one-shots, recorded and stroke rolls, limiters), `small_percussion_patterns.py`
(every key alone, the three grooves at 100 BPM), `test_small_percussion.py` -> `test_results.json`,
`calibration.json` (per key the level, per take the attack position in the file, lead-in, loudness, peak, allowed
limiting), `make_audition.py` -> `audition/<id>_v1.{png,json}` (+ WAVs; WAVs and PNGs git-ignored). Scratch: `_work/`.
