# The Orchestra Visualizer

Choose a piece from the library, press play, and hear it while you watch it: every instrument on a stage (a drowned
gothic nave, a gilded concert hall, a studio), every note in a scrolling score, the sections, chords, keys and motif
statements as they happen. TypeScript, Vite and PixiJS (WebGL); the data comes from the Python engine.

The app reads pieces in format 2 (`piece.v2.json`) and **streams** their audio: it holds about 15 seconds of every
track, not the piece, so a 30-minute work with 30 tracks plays in the same memory as a two-minute one. A piece may
loop, as game music does: it stays sample-exact at the seam. A piece that does not loop plays its movements one after
the other and stops at the last frame of the last one. Pieces are opened and closed without a page load.

![The Far Shore in the Concert Hall](../music/pieces/the-far-shore/screenshots/06-landfall.png)

```powershell
python music/vo.py pieces                     # (repository root) the pieces and what is built of them
python music/vo.py build the-far-shore --app  # a piece and its data for the app (any piece: build <id> --app)
pnpm --dir app data the-far-shore             # only the app's data again, from a piece already built (vo export <id> --app)
pnpm --dir app install                        # once
pnpm --dir app dev                            # http://localhost:5174: the library. A piece: ?piece=<id>, a movement: &unit=<n>
pnpm --dir app stress                         # optional: a synthetic 30-minute, 30-track piece for stress tests (?piece=stress-30)
```

## What you see

| Part | What it shows |
| --- | --- |
| **Library** | Every piece of `data/pieces.json` as a card: title, subtitle, composer, kind, total length, and its movements with their lengths. Filters: All, Originals, Classics, Mine (with counts). A click on a card plays the piece from the start, a click on a movement starts there. The library also opens over the stage (the button at the top left, or L) while the music goes on; the piece on stage is marked and one click or Esc leads back. |
| **Movements** | A piece of several units shows the one that plays above the section, with a step to the one before and after (Page Up, Page Down) and a menu of all of them. At the end of a movement the next one begins by itself: after 2.5 s of silence, or at the very next sample where the piece says `attaccaNext`. |
| **Rooms** | The piece names its scene. `nave`: the Drowned Nave, a gothic nave under water with an organ façade and a bell tower (no piece of the library asks for it at present). `hall`: the Concert Hall, a classical hall in lamplight with gilded pilasters, arched niches, a gallery on both sides, chandeliers and a wooden stage with risers (Beethoven, The Far Shore). `studio`: a neutral room with a grid floor (Lemon Street). `?scene=nave` puts any piece into another room. |
| **Stage** | Each track sits where the mix seats it (CONTRACT section 6): pan sets left/right, the hall send sets the depth (more hall = further back). In the nave an organ's façade stands above and behind, its pipes lighting by pitch (manual flat in the middle, 16' pedal towers outside); a low choir sits on risers in front of it; a tower bell and chimes hang in a tower far back on the right; a sub bass glows under the water. A section lights up when it plays, scaled by velocity and by its real loudness (the exported envelope of its share of the master). What is drawn for a track follows its `visual` kind in the piece's data, not its name (the table below). **Short notes** (staccato, pizzicato, marcato, hits) flash; **held notes** glow along their expression curve; **tremolo and rolls** shimmer player by player; **struck bells, piano, timpani and cymbals** ring and decay; **swells** grow to their end. Accents throw embers, bells send out rings, the clash and the gong flood the nave. A gold ring marks every section playing a statement of the piece's motif (Lemon Street's tune, The Far Shore's theme). The nave's light turns from moonlit teal to candle gold in a climax and flares at a lift. |
| **Families** | Strings gold, woodwinds verdigris, brass copper, percussion crimson, organ and keys moon teal, choir lilac, bells white-blue, synth magenta (shades within a family). |
| **Note view** | One lane per track, notes placed by pitch within the lane; thickness and brightness show velocity, held notes swell with their expression. Sounding notes light up and spark at the playhead; the past is dimmed. Bars, beats, chords, sections and key changes scroll with it (bars and beats come from the piece's tables, so tempo and metre may change). Motif statements and head cells are gold bands with labels; their notes are outlined in gold. A label stands over its band; a statement on the first lane is labelled inside it, because the strip above belongs to the section's name. Zoom from 8 s to the whole piece, or to two minutes of a long one (wheel, buttons or + / -). |
| **Header** | The way back to the library, the title (a long one is set smaller and takes a second line in a narrow window) with composer, subtitle, key, tempo and length, the movement, the section with its progress, bar : beat with a beat light for every beat of the bar, the chord (if the piece has a harmony track), the key (a lift glows: a key a semitone or a tone above the one before, in the same mode, such as Lemon Street's G major at 2:27), the time. |
| **Banner** | The active motif statement or head cell: what the piece calls the idea ("Leitmotif" if it gives no name, "The tune" in Lemon Street), which statement, the key, the score's own description, and the notes as chips that light as they sound (spelled for the key: Lemon Street's tune reads C A G E D in F major, D B A F♯ E in G major; E-flat minor spells C♭, not B). |
| **Transport** | Play/pause (space), an overview of the whole piece (sections, the master's loudness, statements, bell tolls, the lift) that seeks on click, the intensity slider with the stems (only for a piece whose stems fade: a symphony has none), note view zoom, volume, and the Perf panel (D). Clicking the note view also seeks; arrow keys move by a bar. The play button's ring breathes while the audio waits for data (after a far seek, for about a tenth of a second). |
| **Mixer** | Each lane's M and S buttons mute and solo that track. Any solo silences the rest; mute always wins. |

**Chords, keys and motifs come from the piece.** A piece composed with the kit declares them in its score
(`Score.chord()`, `key_change()`, `motif()`), and `stream_export.py` writes them into the unit: 122 chords, two keys
and five statements of the tune for Lemon Street; 149 chords, six keys and ten statements of the theme for The Far
Shore. Nothing in the app names a piece's motif, its notes or its keys: the idea's name is the motif's `name`, the
head cell's notes are the first of the piece's `motifShape.names`, the lift is found from the keys
(`core/timeline.ts`: `motifTitle`, `motifTag`, `headCellNames`, `liftKeys`, `spell`), and a piece without chords or
motifs (Beethoven's Fifth) shows neither.

**Intensity** fades the stems the way a game does: a stem may carry a fade range (`stems[].fade`), below which it is
silent and above which it plays in full (linear gain in between); a stem without one always plays. The slider shows
only for a piece whose stems fade; none of the three in the library has such stems. The original theme the app was
built with (a 110 s game loop of 26 tracks, no longer in the repository) faded low strings and brass in between 0.12
and 0.3, high strings and winds between 0.3 and 0.5, percussion between 0.62 and 0.88; measured on its exported
audio, the loudness of the playing stems at intensity 0.1 / 0.3 / 0.55 / 1.0 was -18.6 / -15.9 / -14.3 / -14.0 LUFS,
and the game measured -18.6 / -16.0 / -14.3 / -14.0.

**What the stage draws for a track** is decided from the piece's data (`tracks[].visual`, the family, the number of
players, whether it is pitched) in `src/viz/kinds.ts`:

| `visual` | Drawn at the seat | When a note starts |
| --- | --- | --- |
| `section` | one light per player, in rows facing the conductor | embers on an accent (a marcato, a loud short note, anything above velocity 0.82); a percussion section flashes, a bell section rings |
| `kettles` | lights, and as many kettles as players (2 to 5) | a flash from velocity 0.55 or on a roll, embers from 0.7 |
| `drums` | lights, and as many drums as players, the big one in the middle | the same |
| `cymbals` | lights, a gong and a cymbal | a flood of light and a wide ring, bigger above velocity 0.6; a swell only builds light |
| `fx` | lights | the same |
| `organ` | no players: a façade of pipes above and behind, lit by pitch. The track played with the feet (its id or instrument says "pedal", or of several organ tracks the one that reaches lowest) lights the pedal towers, the others the flat | embers on an accent |
| `piano`, `harp`, `mallets` | lights and the instrument's outline; their notes ring and decay | embers on an accent (piano, harp); a ring and a flash (mallets) |
| `choir` | hooded singers on three risers, the faces are the lights | embers on an accent |
| `tower-bell` | the first one hangs in a tower (nave) or a frame (hall, studio) and swings; a second one stands at its seat | the bell swings and sends out two wide rings |
| `chimes` | behind the tower's lower windows, or as tubes in a frame where there is no tower | a ring and a flash |
| `sparkle` | lights | a ring and a flash; unpitched glitter (coins, a mark tree) also scatters gold sparks |
| `glow` | no players, a light with its label right under it (a sub bass) | embers on an accent |

A note's own look (flash, glow, shimmer, ring, swell) comes from its articulation and, for struck and plucked
instruments, from the same `visual` kind (`core/timeline.ts`: `visualKind`, `ringTime`).

## How it works

```
music/pieces/<id>/  ─> python music/vo.py export <id> --app (music/export/stream_export.py for a piece mixed by
                       the streaming mixer: audio/<unit>/<track>.*; app_export.py for a loop of the loop mixer)
                         ├─ each track's share of the master, as Ogg Opus 96k and as its bare packets:
                         │    app/public/data/<id>/audio/<track>.packets   the Opus packets, back to back (960 frames each)
                         │                                  <track>.idx       one little-endian u16 size per packet
                         └─ piece.v2.json (docs/formats/piece-v2.schema.json): tracks, seats, stems, and per unit
                              bar and beat tables in seconds, sections, keys, harmony, motifs, the notes as columns,
                              and per track the OpusHead, pre-skip, final granule and a silence bitmap (0.1 s blocks)
app/
  load worker    fetch + parse piece.v2.json, pack one unit into typed arrays, hand them over, die (with the document)
  decode worker  packets by HTTP Range ─> one WebCodecs AudioDecoder per track ─> 0.1 s blocks, 16-bit block-scaled
        ║ MessageChannel: blocks one way, used buffers and the playhead the other
  mixer worklet  a ring of 15 s per track (3 behind the playhead, 12 ahead) ─> mix x gain ─> loop or stop
        │ anchors: play, pause, seek, "waiting for data", the end
  frame loop     audio clock ─> unit time ─> stage, note view (8 s tiles), HUD (PixiJS + DOM)
  around it      the library (pieces.json), the address, one player per unit, the hand-over between movements
```

**The library and the address.** `data/pieces.json` lists the pieces (id, title, subtitle, composer, kind, loop, units
with their lengths, the path of `piece.v2.json`). Without an address the app shows the library; `?piece=<id>` opens a
piece, `&unit=<n>` one of its movements (counted from 0; one past the last is the last; a piece the library does not
have leads to the library with a note). Opening a piece from the library, changing the movement, the browser's back
and forward: all of it changes the address and none of it loads the page again. Other parameters stay (`debug`,
`scene`).

**One player per unit.** `src/player.ts` is one unit on stage: its audio engine (a mixer worklet and a decode worker),
its stage, note view and HUD, and the frame that draws them from the audio clock. `src/main.ts` is the app around
it: the canvas, the library, the address, and at most two players, the one in front and, near the end of a movement,
the next one prepared behind it. Closing a player frees everything it made (the worker and its decoders, the mixer
and its ring, every display object and the vertices Pixi keeps for it). Every engine plays into the same
AudioContext, so two units share one clock. A piece's mixer settings (mute, solo, intensity, zoom) stay from
movement to movement and start afresh with another piece; the volume stays for good.

**From one movement to the next** (`core/library.ts`: `handover`, a pure function the frame loop asks every frame):
- 20 s before the end the next unit is loaded: its document, its views (built in one frame of 4 to 11 ms while the
  music plays), its mixer and worker, the first blocks of every track;
- 1.5 s before the end, once every block to the end is in the ring (so the unit cannot stall any more), the frame
  after its last one is known exactly, and the next unit's mixer is told to start there (`playAt`): at that very
  frame without a fade if the unit says `attaccaNext`, otherwise 2.5 s later with the usual 4 ms fade-in. A mixer
  can start inside a render quantum, so the join is exact to the sample;
- when the last frame has been heard the views change to the next unit (the frame that does it: 1 to 4 ms), the
  address and the title follow;
- a pause or a seek in those last seconds takes the schedule back; it is set again when the music goes on;
- if a unit ends with nothing prepared (the tab was in the background, where no frame runs), the next one is
  loaded then and started as soon as it is ready (about 0.1 s here).

**Believable mute and solo.** The tracks are not dry renders: `mix.py --dump-tracks` pushes each track through its
own channel strip and seat, its hall and stage sends, its stem bus (EQ, the stem compressor's gain curve as recorded on
the whole stem, mono lows, master EQ) and the master's gain curve (glue, normalisation, limiter). Everything is linear
once those two recorded gain curves are fixed, so the shares sum to the master (before encoding: residual below
-200 dB) and soloing a track plays exactly what it contributes to the master.

**Streaming.** The decode worker follows the rules an early measurement of WebCodecs' Opus decoder established (in
Chrome and in WebView2; the decode check below holds the app to them):
- the decoder is configured with the OpusHead whose pre-skip is zeroed; the app drops the pre-skip itself and trims
  the end at the final granule;
- a decode that starts anywhere but the stream's start feeds 50 packets (1 s) of pre-roll first and drops them;
- it never flushes: a run's outputs are counted, one per decode call, and a loop's next pass is a fresh run from
  packet 0, exactly like decoding the file from its start (that is what keeps the seam sample-exact);
- packets are fetched by HTTP Range, 128 at a time (about 30 KB), a little ahead of the decoder, read straight into
  reused buffers (a BYOB reader); a track holds a few seconds of packets, never its file.

Three things go beyond the spike:
- **Five packets per decode call.** Single-frame packets with the same TOC byte are merged into one multi-frame
  packet (RFC 6716 code 3, what libopus' repacketizer writes). The decoder decodes the frames one after the other
  as it would the separate packets, so the samples are the same (the decode check below proves it), and the browser
  is handed a fifth of the objects: each call costs an `EncodedAudioChunk` and an `AudioData` that stay in memory
  until the worker's next garbage collection.
- **Rests are not decoded.** A block is a rest when the bitmap marks it and both its neighbours silent (the codec
  smears pre-echo and tails into blocks the source left silent; next to sound those are decoded and played like any
  other). A run of rests of 1.5 s or more is skipped entirely, packets unfetched; the next sounding block starts a
  run with pre-roll. A tacet instrument costs nothing.
- **A ramp after every start.** After a seek the worker decodes 2 s at once and then four blocks for every block
  played, until it is 12 s ahead. A seek that the next one overtakes costs 2 s of decoding, not 12.

The mixer keeps every decoded block in a ring slot by its sequence number. A seek inside what the ring holds (up to
3 s back, 12 s on) only moves the playhead. Any other seek starts a new epoch: the mixer tells the worker where,
fades out, reports a `buffering` anchor, and starts again when every track has 0.4 s; blocks still on their way from
the old epoch are recognised by their epoch and returned. Block buffers are recycled between the two threads, so
steady playback allocates none.

**One audio clock, no timers.** The mixer is an AudioWorklet. At every change of motion it reports an anchor: the
AudioContext frame at which the change took effect, the unit frame playing there, and whether the position advances.
Between anchors it advances exactly one frame per context frame, or stands still, so any context frame maps to a
position with no drift. When the ring runs dry (a far seek, or a decoder that cannot keep up) the mixer fades out and
its `buffering` anchor holds the position: the visual clock freezes exactly as long as the audio does, and goes on
from the same frame. Each animation frame asks `getOutputTimestamp()` which context time is audible, extrapolates it
to the moment the frame will be on screen (one refresh ahead) and maps it through the anchors. A slew limiter smooths
the timestamp's sub-millisecond jitter and snaps whenever the drawn time would be more than 8 ms off, so drift is
bounded by construction. The worklet also sends a tick twice a second with (context frame, unit frame) as an
independent check of the mapping. Every seek carries a counter in its anchors; a frame in which the counter changed
is a jump, and fires no onsets (the old code took any step backwards for the loop's seam and threw the particles of
nearly every note after a seek back).

**A frame costs the same in any piece.** Nothing walks the piece per frame:
- bars, beats, sections, chords, keys and motifs are found by binary search in tables sorted by start;
- each track's notes are sorted by start with a running maximum of how long any earlier note can still be seen, so
  the notes that matter now are an index range found in two binary searches;
- the note view's static notes are built lazily in tiles of 8 s (at most two per frame, 64 kept), each one mesh
  written straight into typed arrays, with a small palette texture for colour and opacity;
- everything that scrolls sits in two Pixi render groups that move as one, so a frame recomputes two transforms
  instead of several hundred; pooled sprites and labels are touched only when they enter or leave the view;
- particles live in Pixi ParticleContainers.

**Memory.** The old app decoded every track whole and kept it packed: 370 MB for the original theme, and it would
have been 7 to 8 GB for a symphony. Now the page holds 15 seconds of every track and the piece's length does not
matter. While the 30-track piece plays its loudest tutti the page's process has about 270 MB:
- **the ring**, 72 MB: 15.2 s x 30 tracks as 16-bit samples with one scale per 0.1 s block (16-bit resolution relative
  to each block's peak, so quiet reverb tails keep their detail); rests take nothing. The original theme's 26 tracks: 62 MB;
- a few seconds of packets (2 MB) and the packet index (2 bytes per packet: 5.4 MB for 30 tracks of 30 minutes);
- the notes and tables (65 000 notes: about 15 MB of JavaScript heap);
- Chrome's own share for a page with WebGL, an audio thread, a worker and 30 decoders (about 80 MB before any
  audio is decoded), plus whatever garbage waits for the next collection.

What it took to get there, each found by measuring (`pnpm memdump`):
- **Nothing is rebuilt per frame.** The note view used to redraw its grid, highlights and plates as fresh Pixi
  `Graphics` every frame and moved several hundred sprites. The main thread allocated 121 KB a frame (41 MB a second
  at 360 fps) and its heap grew by 90 MB. Now: about 12 KB a frame (see "A frame costs the same" above).
- **Five packets per decode call** and decoders fed three calls at a time (the browser's decoder keeps every output
  buffer it ever needed at one time).
- **The document never reaches the page.** A symphony's `piece.v2.json` is megabytes; parsed, it is tens of
  megabytes that nothing needs once the notes are in typed arrays. A worker fetches, parses and packs it and is
  terminated, heap and all (27 MB less after loading the 30-minute piece).
- **A seek gives the ring back.** After a seek that has to be decoded, the mixer returns the blocks of the old
  position at once instead of holding them until they are overwritten, and the worker keeps only 4 s worth for reuse.
- **Buffers are reused** on both paths: decoded blocks travel between the worker and the mixer, packet ranges are
  read into the same few buffers.

**The loop and the end.** A loop's mixer wraps its read position at the unit's last frame, sample-exactly; there is
no scheduling across the seam, and the worker has the start decoded long before. Notes written past the end (in the
original theme an organ pedal note slurred 17.8 s into bar 1) wrap the same way in the views. A unit that does not loop plays its
last frame and reports the end; if another unit follows, that one takes over (above), otherwise the piece stops
there and play starts the unit again.

## Measurements

The first tables are those of the version that brought streaming (one piece from the address, the nave for every
piece); the numbers of this version, with the library, the movements and the Concert Hall, follow under "With the
library, the movements and the Concert Hall".

**The original theme** in these tables is the piece the app was built with: a 110 s loop in D minor for organ, bells,
choir and orchestra, 26 tracks, played in the nave. It is no longer in the repository, so its columns cannot be
measured again; Beethoven's Fifth and the synthetic stress piece can.

All numbers from this machine (Windows 11, Chrome 158, 16 threads, NVIDIA RTX 5080 via ANGLE/D3D11, a 360 Hz
display), 1920x1080, the note view at its widest, measured by `pnpm perf --storm 120` on 2026-12-06. Two pieces:
**the original theme** (110 s loop, 26 tracks, 1815 notes, 26 MB of packets; played from 0:50, the climax) and **stress-30**,
the synthetic piece of `pnpm stress` (29.9 minutes, plays once, 30 tracks, 65 242 notes, 553 MB of packets; played
from its loudest tutti at 15:39, all 30 tracks playing).

| | The original theme | stress-30 | Target |
| --- | --- | --- | --- |
| Frame rate, headless Chrome (it runs at the display's 360 Hz here) | 360 fps mean, 1 % low 343 fps, p95 2.9 ms, max 4.1 ms | 360 fps mean, 1 % low 340 fps, p95 2.9 ms, max 3.0 ms | 60 fps |
| Frame rate, headed Chrome (vsync, 360 Hz) | 360 fps mean, 1 % low 334 fps | 360 fps mean, 1 % low 346 fps | 60 fps |
| Our own CPU work per frame (stage, note view, HUD) | mean 0.10 ms, p95 0.15 ms | mean 0.10 ms, p95 0.16 ms | budget 16.7 ms |
| Same, CPU throttled 6x (a slow laptop) | 283 fps mean, 1 % low 123 fps, work p95 1.0 ms; one frame of 89 ms in 20 s | 342 fps mean, 1 % low 206 fps, work p95 0.8 ms | 60 fps |
| Audio/visual drift: drawn time vs the audio clock's audible time | mean 0.09 ms, p95 0.40 ms, max 1.99 ms | mean 0.08 ms, p95 0.33 ms, max 0.50 ms | p95 < 1 ms |
| Position mapping (worklet ticks vs anchors) | 0 frames of error, 46 checks | 0 frames of error, 46 checks | exact |
| Page ready after navigation (the first blocks of every track decoded) | 1.1 s | 1.1 s | |
| First sound after pressing play (a cold AudioContext and the 40 ms output latency included) | 44 ms | 45 ms | < 1 s |
| Seek storm, 2 minutes: 260 seeks (91 anywhere, 92 a little back or on, 27 while paused, 25 pairs) | 0 glitches; 209 seeks decoded anew, 26 served from the ring | 0 glitches; 215 decoded anew, 20 from the ring | 0 glitches |
| Seek to sound again, for the seeks that had to be decoded | median 85 ms, p95 100 ms, max 112 ms | median 86 ms, p95 112 ms, max 141 ms | |
| Same storm for 1 minute, CPU throttled 6x | 0 glitches, median 82 ms, max 102 ms | 0 glitches, median 85 ms, max 123 ms | |
| **Memory of the page, production build** (`pnpm build`, `pnpm preview`): before play / playing mean, peak / storm mean, peak | 83 / 195, 210 / 199, 251 MB | 122 / 269, 287 / 253, **321** MB | < 300 MB |
| Memory of the page, dev server (unbundled modules) | 102 / 220, 235 / 220, 271 MB | 138 / 286, **307** / 286, **340** MB | |
| The ring (decoded audio held) | 62 MB | 72 MB | |
| Mixer, end to end (an analyser before the volume control) | full -15.0 dBFS; intensity 0.1 -18.6; choir solo -22.2; all muted: digital silence; unmuted -14.5 | full -12.0; intensity 0.1 -16.8; bass trombone solo -23.2; all muted: silence; unmuted -12.6 | |
| Console | clean (dev server and production build) | clean | clean |

**A glitch** here is any of: the ring running dry while playing (a stall that no seek caused), a stop without a
completed fade-out, a block the mixer wanted and did not have, chunks out of order, an error in the position
mapping, playback not carrying on after the storm, or an output underrun counted by the browser
(`AudioContext.playbackStats`). All were 0 in every run.

**Memory** is the private bytes of the page's renderer process (main thread, decode worker and audio worklet),
sampled once a second; the browser's GPU process (about 400 MB at this size and refresh rate) and its other
processes are not in it, and the whole process tree is 660 to 880 MB. Where the target is missed: on the dev
server with all 30 tracks playing (307 MB peak, 286 mean), and for single samples in the 2-minute storm on the
30-track piece (321 MB peak in the production build; the mean is 253). The peaks are garbage waiting for a
collection: a second 90-second storm peaked at 278 MB. In steady playback there is no growth: the whole 30-minute
piece played from its first frame to its last (production build, 30 minutes of wall time) and stopped there, with
0 stalls, 0 underruns in the mixer, 0 frames of error in 3585 checks of the position mapping, and the page between
180 and 265 MB (mean 235, sampled every 15 s). The decoder took 1,744,060 packets in 349,376 calls, skipped 197,299
silent blocks and made 13,862 range requests (577 MB) without an error.

**The decode check** (`pnpm decodecheck`): the app's real decode worker against ffmpeg's libopus decode of each
`.ogg` file, sample by sample.

| | The original theme, all 26 tracks | stress-30, 4 of 30 tracks |
| --- | --- | --- |
| Offset | 0 samples: every sample of every sounding block within the 16-bit packing's half step of the reference | the same |
| Whole unit from the start, and 8 seeks per track (random, the first second, across the end) | 26 of 26 tracks, 208 of 208 seeks | 4 of 4 tracks, 32 of 32 seeks |
| SNR against the reference (what the block packing costs) | 88.8 to 96.9 dB | 88.5 to 93.3 dB |
| The same data compared one frame off | 7.5 to 41.5 dB | -2.1 to 36.7 dB |
| Packets per decode call | 4.99 | 4.99 |
| Loudest reference sample in a block the app plays as a rest | -99.8 dBFS | -86.2 dBFS (a double bass tail) |

The loop exporter's report for the original theme (`music/export/app_export.py`, 118 checks, all pass; the report
left the repository with the piece, and the exporter is not part of this work):

| | Result |
| --- | --- |
| `mix.py --dump-tracks` vs the build's master | byte-identical |
| Shares sum to the master, before encoding | residual below -200 dB (float rounding) |
| Decoded Opus files sum to the master | residual -22.3 dB re master RMS (codec noise; the game's Vorbis stems measured -22 dB), aligned within 0.03 samples |
| Each decoded file | exactly 5 280 000 frames; broadband tracks aligned within 0.1 sample. Low, tonal tracks come back with a small phase lead from the encoder's DC-reject high-pass (the sub: -5.6 samples at its lowest notes); a timing error would be 312+ samples |
| Waveform SNR per track | 12-39 dB (perceptual codec: noise-like tracks such as fx and cymbals score lowest) |
| Size | 26.7 MiB of Ogg files, as much again as packets and indexes; piece.v2.json 314 KB |
| Reproducible | a forced re-run (mix, shares, encode) reproduces every output file byte for byte |

### The first real long piece: Beethoven's Fifth, movements I and II

`python music/vo.py build beethoven-5 --app`, then `?piece=beethoven-5` (`&unit=1` for the second movement). Twelve
tracks, 19,219 notes, 6.5 and 8.2 minutes, 104 MiB of packets. Measured on 2026-12-06 with the dev server, headless
Chrome 1920x1080, movement I (`pnpm perf --piece beethoven-5 --storm 60`, `pnpm decodecheck --piece beethoven-5`):

| | Result |
| --- | --- |
| Ready after load / first sound after play | 1.1 s / 46 ms |
| Frame rate | 360 fps mean, 1 % low 347 |
| Audio/visual drift | mean 0.08 ms, p95 0.33 ms, max 0.51 ms; position mapping 0 frames off in 46 checks |
| While playing | 0 stalls, 0 cuts, 0 underruns; page memory 154 MB mean, 162 MB peak |
| Seek storm, 60 s | 133 seeks, 0 glitches; seek to sound 73 ms median, 89 ms max; memory 185 MB peak |
| Streamed decode against ffmpeg's decode of the `.ogg` | 3 of 12 tracks checked (flutes, timpani, basses): all match at offset 0, 24 of 24 seeks, SNR 88.8 to 91.7 dB |
| Mixer | intensity changes nothing (the stems have no fade range); solo, mute all and unmute as expected |

The exporter for such pieces is `music/export/stream_export.py` (`music/pieces/beethoven-5/app_export_report.json`).
These numbers are from the version before the library, when the piece still played in the nave; the ones with the
Concert Hall, the movements and the library are in the next section. Pictures: `pnpm shots --set beethoven-5`.

**Since 2026-12-07 the piece is the whole symphony**: 17 tracks, 57,913 notes, three units (III and IV are one, 15
minutes), 258 MiB of packets, 241 exporter checks, all pass (285 since 2026-12-08: the codec check now judges
every track's level and spectrum, `music/export/stream_export.py`). Five instruments play only in the finale; in the other
units they are tacet, and the exporter gives them a stream of silence there (every block in the silence bitmap), so
every unit has the same tracks and nothing of a tacet track is ever fetched or decoded. The Ogg files the packets
come from are no longer in the app's data (264 MiB instead of 522): `piece.v2.json` has no `file` for them, and the
decode check reads its reference from `music/out/beethoven-5/app_export/ogg/`. Measured on III-IV
(`pnpm perf --piece beethoven-5 --unit 2 --storm 60`, in the Concert Hall): 360 fps (1 % low 343), drift p95
0.34 ms, 0 stalls; 133 seeks, 0 glitches, seek to sound 72 ms median (95 ms max); page memory 209 MB peak playing,
203 MB in the storm. `pnpm decodecheck --piece beethoven-5 --unit 2`: 3 of 3 tracks match at offset 0;
`--unit 0 --tracks alto_trombone` passes as "ok (tacet)" (the check takes `--unit` since then, and no longer fails a
track with nothing to decode).

### With the library, the movements and the Concert Hall

Measured on 2026-12-06 on the same machine (Chrome 158, headless, 1920x1080, a 360 Hz display), the note view at
its widest, by `pnpm perf --storm 60 --tour 4` (the original theme from 0:50, Beethoven's first movement from 1:06, its
loudest quarter second) and `pnpm handover`. "Dev" is the dev server, "build" the production build (`pnpm build`,
`pnpm preview`); where one number stands, it is the dev server's.

| | The original theme (nave) | Beethoven 5, I (hall) | Target |
| --- | --- | --- | --- |
| Frame rate, dev | 360 fps mean, 1 % low 348, p95 2.9 ms, max 2.9 ms | 359 fps mean, 1 % low 314, p95 2.9 ms, max 5.6 ms | 60 fps |
| Frame rate, build | 359 fps mean, 1 % low 318 | 360 fps mean, 1 % low 321 | 60 fps |
| Our own CPU work per frame (stage, note view, HUD) | mean 0.08 ms, p95 0.12 ms, max 0.5 ms | mean 0.11 ms, p95 0.28 ms, max 2.0 ms | budget 16.7 ms |
| Audio/visual drift, dev | mean 0.08 ms, p95 0.39 ms, max 1.62 ms | mean 0.08 ms, p95 0.33 ms, max 0.50 ms | p95 < 1 ms |
| Audio/visual drift, build | mean 0.10 ms, p95 0.38 ms, max 2.09 ms | mean 0.08 ms, p95 0.33 ms, max 0.50 ms | p95 < 1 ms |
| Position mapping (worklet ticks vs anchors) | 0 frames of error, 46 checks | 0 frames of error, 46 checks | exact |
| Page ready after navigation / first sound after play | 0.7 s / 51 ms | 0.7 s / 51 ms | < 1 s |
| While playing, 20 s | 0 stalls, 0 cuts, 0 underruns | 0 stalls, 0 cuts, 0 underruns | 0 glitches |
| Seek storm, 60 s: 133 seeks | 0 glitches (dev and build); 102 decoded anew, 18 from the ring | 0 glitches (dev and build); 102 decoded anew, 17 from the ring | 0 glitches |
| Seek to sound, dev: median, p95, max | 82, 92, 93 ms | 71, 82, 122 ms | |
| Seek to sound, build (the preview server) | 104, 170, 201 ms | 83, 196, 733 ms | |
| **Memory of the page, dev**: before play / playing mean, peak / storm mean, peak | 105 / 229, 243 / 217, 260 MB | 92 / 150, 158 / 171, 207 MB | < 300 MB |
| **Memory of the page, build** | 82 / 203, 218 / 194, 242 MB | 74 / 142, 160 / 169, 190 MB | < 300 MB |
| Mixer, end to end | full -14.9 dBFS; intensity 0.1 -19.3; choir solo -21.0; all muted: silence; unmuted -14.9 | full -17.9; intensity changes nothing (-18.0); horns solo -27.2; all muted: silence; unmuted -18.0 | |
| Console | clean | clean | clean |

Beethoven's second movement (from its loudest spot at 4:51, a 30 s storm of 67 seeks): 360 fps, 1 % low 345, drift
p95 0.34 ms, 0 glitches, the page 158 MB mean and 168 peak while playing, 177 peak in the storm.

Against the version before (commit 08b08ff, unpacked from git and run one after the other with this one on the
same data), nothing got slower or bigger that these runs can show:
- **A frame costs the same.** Beethoven's tutti, twice each: the old version 0.06 and 0.12 ms mean (p95 0.11 and
  0.36 ms, 1 % low 343 and 279 fps), this one 0.08 and 0.14 ms (p95 0.16 and 0.38 ms, 1 % low 329 and 276 fps). The
  second pair ran while another session used the machine: the spread from run to run is larger than any difference
  between the versions. The room does not matter either: the same passage in the nave, the hall and the studio
  (`--scene`) took 0.10, 0.09 and 0.12 ms mean.
- **Seeks take as long.** The original theme's storm on the dev server: the old version median 89, p95 110, max 121 ms; this
  one 84, 100, 112 ms. The preview server answered a few Range requests late (one seek of 733 ms in Beethoven's
  storm); the old version was not measured there.
- **Memory is where it was.** Beethoven playing: 164 and 167 MB peak in the old version, 159 and 159 MB in this one.

**Opening and closing pieces** (`perf --tour 4`: every piece and movement of the library opened in turn, 12 in
all, by the same call a click on a card makes, then back to the first one):

| | The original theme first | Beethoven first |
| --- | --- | --- |
| From the click to the music moving, dev: median, max | 161, 178 ms | 160, 195 ms |
| The same, build | 237, 450 ms | 207, 588 ms |
| Page memory playing the first piece again, against before the tour (both after a garbage collection), dev | 219 MB against 211 | 150 MB against 163 |
| The same, build | 195 MB against 191 | 138 MB against 145 |
| Main thread's JavaScript heap after against before, dev | 24 MB against 21 | 27 MB against 25 |
| Unit layers left on the page | 1 | 1 |

A longer tour of 36 gave 212 MB against 214. An earlier state of this work kept 42 MB after 12 pieces (JavaScript
heap 54 MB against 22): Pixi keeps the vertices of a `Graphics` until its context is destroyed, which destroying
its container alone does not do. That is what the tour is for.

**From the first movement into the second** (`pnpm handover`, Beethoven; dev server / build):

| | The second unit's mixer started | Views built ahead in one frame of | The frame that changed the views | Longest frame of the passage |
| --- | --- | --- | --- | --- |
| As the piece is written (no attacca) | 120 000 frames (2.500 s) after the first unit's last frame, the frame it was scheduled for | 6.8 / 8.0 ms | 2.5 / 2.4 ms | 9.5 / 18.0 ms |
| Attacca forced | 0 frames after it: the very next frame | 5.3 / 5.9 ms | 1.7 / 4.4 ms | 5.4 / 11.6 ms |
| Attacca forced, the page hidden (it drew 0 frames) | 0 frames after it | 4.9 / 6.0 ms | 1.5 / 1.5 ms | 4.3 / 3.6 ms |
| Nothing prepared before the end | not scheduled: loaded when the first unit had ended, and started 0.43 / 0.19 s after its last frame was heard | 5.3 / 5.7 ms | 1.9 / 1.6 ms | 17.4 / 11.1 ms |

In every hand-over the header, the address and the window title showed the second movement, one unit layer was left
on the page, and the second unit played on with drift p95 0.32 to 0.34 ms, 0 stalls, 0 cuts, 0 blocks missed and 0
frames of error in the position mapping. (360 fps is 2.8 ms a frame: the longest frame of a hand-over is 2 to 6 of
them; at 60 fps it is one frame, or two.)

**The decode check** on this version (`pnpm decodecheck`): the original theme, 26 of 26 tracks match ffmpeg's decode at
offset 0 with 208 of 208 seeks; Beethoven's first movement, 3 of 3 tracks checked with 24 of 24 seeks.

## What changed on screen with the library and the data-driven stage

**The original theme's stage was the picture it had been.** `pnpm stills` pauses a piece at fixed moments (it then
took 8 in the original theme; today's default is The Far Shore), replaces the page's clock by one that advances a
counted number of frames after each seek and then stands (so candles, rays and mist are where they were), and takes
the pictures; `--compare` counts the pixels that differ. With only the canvas showing (the HTML layer hidden), the
new stage against the old one (commit 08b08ff, the stage that chose by track id), at 1920x1080:

| | Stage (1920 x 542 = 1.04 million pixels) | Note view |
| --- | --- | --- |
| The old version against itself, two runs | 39 to 163 pixels differ, by 1/255 | 0 to 45 pixels, by up to 10/255 |
| The new version against itself, two runs | 4 to 154 pixels differ, by 1/255 | 0 to 73 pixels, by up to 10/255 |
| The new version against the old one, three runs | 0 to 364 pixels differ, by 1/255 | 0 to 176 pixels, by up to 16/255 |
| The same frozen frame photographed twice | identical | identical |

So the method has a floor of a few hundred pixels in a million changing by one step of 255 from run to run (the
cause was not found; the pixels lie scattered along edges of the scenery and around the playhead), and the new
stage is at that floor: no light, figure, pipe or label is somewhere else or another colour. What these stills cannot show
is anything a note's start throws (embers, rings, flashes): a paused frame has none. For those, `kinds.test.ts`
pins every track of the original theme's orchestra (the "nave orchestra" there) to what the old code did for its
track id, and the particles' numbers at every threshold.

What is different on purpose (seen in the original theme):
- **The header.** A round button at the top left opens the library; the title moved 45 px to the right for it.
  The line under the title now begins with the composer.
- **The banner** sits inside the unit's own layer element. Its letters come out with slightly different
  antialiasing (up to 13/255 at their edges), its backdrop one step of 255 darker or lighter in places.
- **The overview** is drawn again whenever its size changes. It used to be drawn once: when the Inter 400 face
  arrived after the first layout, the controls beside it changed their widths and the picture was stretched by a
  few pixels (seen as a difference between two runs of the old version).
- **The start button** waits in front of a curtain that names composer and movement, and the space bar presses it.

And in Beethoven's Fifth, apart from the hall: two kettles for its two timpani (the old stage drew four for any
timpani track), no chord cell in the header (the piece has no harmony track), no empty gold disc before a section
without a rehearsal letter, no intensity slider, the movement above the section.

## What changed on screen in the version before (streaming)

The original theme was compared with the previous version pixel by pixel, paused at the same instants (8 moments, 4 zooms):
the header and the lane labels are identical; the stage differs only in what flickers by the wall clock. The note
view differs in these places, all on purpose:
- **Notes that ring over the loop's seam keep their shape.** The old view drew a note's static shape only while its
  own pass was in view; the organ pedal's first 17 s of every pass showed as a highlight without the note under it.
- **The last chords before the seam are labelled.** They were hidden whenever the next pass's first chord was in view.
- **Labels are laid out with the real font.** Text was sometimes measured before the web font had arrived (the
  start now waits for the fonts), so a label that just fits by the fallback font's metrics may no longer: at 1:11
  "E♭m(maj7)/D" is 2.8 px too wide for its half-bar and makes way for the next chord. The overview's section names
  could come out in the fallback serif for the same reason.
- **Beat lines** are drawn in a bar whose bar line has scrolled out on the left.
- **A seek straight after a pause stays paused** (it used to start playing again).

## What these numbers cannot tell

- **How any of it sounds.** Nobody listened: not to a seek (85 ms of silence between a 4 ms fade-out and a 4 ms
  fade-in), not to the seam, not to the 16-bit block packing (about 90 dB below each block's peak).
- **Clicks that are not underruns.** The mixer counts stalls and cut fades, and the unit tests check every output
  frame of the real worklet code against the anchors, in Node. In the browser nothing compares the samples that
  reach the speakers.
- **Whether the reported output latency is the truth** on every device: only a microphone loopback measures what
  reaches the ear.
- **Other machines, other browsers.** One fast desktop, Chrome 158. The 6x CPU throttle slows the page's threads,
  not the browser's decoder threads or the GPU. WebView2 (the desktop shell's engine) was not run in this task: an
  early measurement found its decoder identical to Chrome's, but the merged packets and the BYOB reader are new since
  then (`src-tauri/README.md` has the decode check in WebView2 since).
- **A real network or a cold disk.** Every Range request was answered by the local dev or preview server from the
  operating system's cache.
- **A real symphony.** The 30-minute piece is synthetic: tones and noise bursts, 65 000 notes, 44 % of its blocks
  silent. Beethoven's Fifth will have its own density of notes, rests and tuttis.
- **Memory to the megabyte.** It depends on when Chrome collects garbage; runs differ by 10 to 40 MB at their peaks.
  The numbers are from a 360 Hz machine, where every per-frame cost counts six times.
- **The join between two movements.** That the second mixer starts at the frame after the first one's last is
  measured from both mixers' own reports and, in Node, on every output sample of the real worklet code. Nobody heard
  it, and no exported piece asks for it yet: Beethoven's first two movements do not follow attacca (the measurement
  forces it); the third and fourth will. Whether 2.5 s is the right silence between movements is a matter of taste
  nobody was asked about.
- **How the Concert Hall looks to anyone else.** It was drawn and judged from screenshots by the session that wrote
  it. The same goes for the library's cards.
- **Visual kinds no piece uses.** The organ, the tower bell, `fx` and the glowing sub were drawn with real tracks
  only in the original theme; no piece of the library has them now. A second tower bell has a figure and a test of
  its plan but was never drawn with a real track. (Harp, mallets, chimes in a frame and the celesta's sparkle are
  drawn in Lemon Street and The Far Shore.)
- **A large library.** The cards, the filters and "Mine" (empty) were checked with two entries when this was
  written; the library has three pieces now.

## Verification

```powershell
pnpm --dir app test                             # 138 unit tests (below)
pnpm --dir app build                            # type check and production build
python music/export/test_app_export.py          # 11 exporter tests, including the dump on a synthetic loop
# with the dev server running (pnpm --dir app dev; every script takes --url for another port):
pnpm --dir app decodecheck [--piece stress-30]  # the streamed decode against ffmpeg's libopus decode of the .ogg files
pnpm --dir app decodecheck [--piece beethoven-5] [--unit 2] [--tracks id,id]   # the streamed decode against the .ogg
pnpm --dir app perf [--piece beethoven-5] [--unit 1] [--storm 120] [--tour 4] [--headed] [--cpu-throttle 6]
pnpm --dir app handover [--piece beethoven-5]   # the end of the first movement into the second: frames, views, glitches
pnpm --dir app shots [--set beethoven-5]        # screenshots into docs/screenshots (sets: library, beethoven-5, rooms, stress-30)
pnpm --dir app stills --out DIR [--piece the-far-shore]   # pictures that come out the same every run; --compare DIR_A DIR_B
pnpm --dir app memdump [--piece stress-30]      # where the memory goes, and what allocates per frame
```

The unit tests run the real code in Node:
- **Stream maths** (`stream.test.ts`): the OpusHead, seek plans that land on any frame, the packet index (offsets
  of any run of packets from u16 sizes), merging packets and splitting them again, blocks and sequence numbers
  across a loop's seam, the silence bitmap and the rests.
- **The decoder** (`decoder.test.ts`) with a fake codec that, like Opus, is only right after 50 packets of pre-roll
  and answers each call once, out of order between tracks: every block arrives once, in order, holding exactly the
  samples of its position, from the start, after seeks, across the seam, around rests; rests are neither decoded
  nor fetched; outputs of an abandoned epoch are ignored; buffers are recycled; a server without Range still works.
- **The mixer worklet** (`mixer.worklet.test.ts`), the real `process()` against a mocked AudioWorklet scope: the
  ring's fill, eviction and returned buffers, the seek counter, soft and hard seeks, a stall and its resume, the end
  of a piece. After each scenario every output frame is checked against the anchors: silence where the position
  stands still, the samples of the mapped position where it advances.
- **Both together** (`streaming.test.ts`): a streamed loop for two and a half passes, a storm of 60 seeks of every
  kind, a decoder at a fifth of real time (it stalls and resumes with fades, never a cut).
- **Timeline** (`timeline.test.ts`): bar:beat from tables with tempo and metre changes, note windows against a
  brute-force scan, onsets across the seam and none after a step backwards, anchors through stalls and the end;
  note names by key (every note of the five minor keys the app began with as before, any other key by its scale),
  which key change is a lift, and the words for a motif (an unnamed leitmotif exactly as before, another piece's by
  its own name).
- **Loading** (`load.test.ts`): a document to sorted columns and back to the views' notes, motifs by note id with
  their names, the head cell from the motif's own note names, the lift among the keys,
  what is said about a piece without packet streams, composer, room and the list of movements.
- **The library** (`library.test.ts`): the index read tolerantly, the filters and their counts, the order by
  title, what a card says (lengths, "2 movements"), the address read and written (other parameters kept, a unit past
  the last, a piece that is missing), the order of movements, and the hand-over: a unit played to its end on a fake
  audio clock, frame by frame (loaded 20 s ahead, scheduled once at the exact frame, taken back at a pause and set
  again, not scheduled before the end is decoded, the fallback for a unit that ended with nothing prepared).
- **What the stage draws** (`kinds.test.ts`): every one of a 26-track nave orchestra's tracks (organ and pedal, a
  tower bell and chimes, choir, a sub: the original theme's) gets from its visual kind exactly what the stage drew
  when it chose by track id (lights, figure, count, onset, sparks), with the same note looks and
  ring times; every visual kind of the format has a plan; kettles and drums follow the number of players; organ
  manuals and pedal, the bell tower and its chimes; and the particles of every kind of onset at the velocities where
  they change.
- **Scheduled starts** (in `mixer.worklet.test.ts`): a mixer starts at a frame inside a quantum, at full level from
  its first sample or with a fade; two mixers join without a gap or an overlap (every output frame of both is
  checked); a pause takes the schedule back; a start that is not decoded yet waits; a disposed mixer ends.

`perf.mjs` and `memdump.mjs` drive an installed Chrome over a bare DevTools connection (`scripts/cdp.mjs`);
`capture.mjs` and `decodecheck.mjs` use playwright-core (no browser download; `PW_CHANNEL=msedge` for Edge).
Playwright switches on the DevTools Network domain, and Chrome then keeps a copy of every response body: with it,
this app looked as if it leaked every byte of audio it had streamed (247 MB after a storm of seeks). Memory is
therefore measured without it.

## Files

```
app/
  index.html, vite.config.ts, tsconfig.json, package.json (pnpm)
  src/main.ts              the app: library, address, opening and closing pieces, the hand-over between movements,
                           keyboard, automation hooks (window.__orchestra)
  src/player.ts            one unit on stage: engine, views, the frame on the audio clock
  src/data/                piece-v2.d.ts (generated from the schema), packed.ts + load.worker.ts (document -> typed
                           arrays, in a worker), load.ts (the library index; the views' objects and indexes), types.ts
  src/core/library.ts      pure: the index, filters, the address, the order of movements, the hand-over
  src/core/timeline.ts     pure math: bar and beat tables, spans, note windows, onsets, stem fades, clock mapping
  src/core/stats.ts        frame and drift statistics
  src/audio/stream.ts      the stream's maths: seek plans, packet index, merging packets, blocks, rests
  src/audio/decoder.ts     the streaming decoder's logic (runs, pre-roll, rests, ramp, range fetches, block pool)
  src/audio/decode.worker.ts  binds it to WebCodecs and fetch
  src/audio/mixer.worklet.ts  the mixer on the audio thread: rings, anchors, declicked play/pause/seek/stall/end,
                           a start at an exact context frame
  src/audio/engine.ts      one unit's worker and worklet in the shared AudioContext, the clock (getOutputTimestamp +
                           anchors), the end frame and the scheduled start, level tap
  src/audio/pack.ts        16-bit block-scaled samples
  src/audio/check.ts       the decode check's page side (loaded on demand)
  src/audio/testkit.ts     fake streams, fake codec, the worklet bench (tests only)
  src/viz/kinds.ts         pure: from a track's visual kind to what is drawn and what an onset throws
  src/viz/scenes.ts        the rooms: the Drowned Nave, the Concert Hall, the studio
  src/viz/stage.ts         the seats, the players, organ and bell, in the room the piece names
  src/viz/noteview.ts      the scrolling score: tiles, scroll groups, pooled labels
  src/viz/particles.ts, textures.ts
  src/ui/hud.ts            one unit's DOM layer: header with the chapter menu, banner, mixer lanes, transport
  src/ui/library.ts        the library screen; src/ui/loading.ts: the curtain between pieces; style.css
  scripts/capture.mjs, stills.mjs, perf.mjs, handover.mjs, decodecheck.mjs, memdump.mjs, cdp.mjs, make-stress-piece.mjs
  public/data/             written by music/export/app_export.py, stream_export.py and scripts/make-stress-piece.mjs
                           (git-ignored)
```

Fonts: Cinzel, Cormorant Garamond and Inter (SIL Open Font License), bundled through @fontsource. PixiJS is MIT.
