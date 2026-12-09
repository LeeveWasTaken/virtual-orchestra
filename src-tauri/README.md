# The desktop shell

One window around the visualizer from `app/` (Tauri v2: Rust, and WebView2 on Windows). The shell serves the
pieces' data itself, over a custom protocol with HTTP Range, and runs the Python engine as a sidecar
(`python music/vo.py serve`). This is the first step towards an installable desktop app: no installer, no
first-run wizard, no bundled Python yet (see "What is missing for an installer").

```powershell
pnpm --dir app install                       # once: the app's packages
python music/vo.py build <piece> --app       # once per piece: its data in app/public/data (`vo pieces` lists them)
pnpm --dir src-tauri dev                     # the desktop app in development
```

`pnpm --dir src-tauri dev` starts the app's Vite dev server, builds the shell and opens the window on the library.
Needs Rust (stable, MSVC), the Visual Studio Build Tools with the C++ workload, the WebView2 runtime (part of
Windows 11), Node, and for the engine the Python environment of `music/requirements.txt`. The first build compiles
Tauri (a few minutes); later ones take seconds.

| | |
| --- | --- |
| `pnpm --dir src-tauri dev --piece beethoven-5 [--unit 1]` | open a piece or movement directly (without it the app's library screen chooses; the engine panel also lists what is there) |
| `pnpm --dir src-tauri dev --url http://localhost:5174` | use a dev server that already runs, start none |
| `pnpm --dir src-tauri dev --port 5180` | the dev server's port. Default 5174; when that is taken (another checkout's dev server), the next free one. When a dev server already runs for THIS checkout (`pnpm --dir app dev`), every script uses that one: Vite starts only one per project folder |
| `pnpm --dir src-tauri build` | a release build that carries the built app: `target/release/virtual-orchestra.exe [--piece <id>] [--unit <n>]` |
| `powershell -File src-tauri\scripts\launch.ps1 [-Rebuild] [-- <args>]` | starts the release build, building it first when a file of `app/` or `src-tauri/` that goes into it is newer (in a console window of its own); brings the window to the front when it already runs. `-Install` puts a "Virtual Orchestra" shortcut that runs it on the desktop |
| `pnpm --dir src-tauri test` | `cargo test`: the Range handling, the settings, the sidecar against the real engine |
| `pnpm --dir src-tauri check` | the sidecar shown working through the window (below) |
| `pnpm --dir src-tauri library` | the window opens on the app's library, reads it and a piece over the protocol, plays the piece and its next movement |
| `pnpm --dir src-tauri perf [--release] [--piece <id>] [--storm 120]` | the app's own measurements in WebView2 (below) |
| `pnpm --dir src-tauri decodecheck [--piece <id>]` | the app's decode check in WebView2 (below; needs ffmpeg with libopus) |
| `pnpm --dir src-tauri ranges [--release]` | the data protocol's throughput |

The scripts are plain Node with no packages of their own (`scripts/`; pnpm still leaves an empty `node_modules/`
and lock file); the Tauri CLI is not used. `dev` is `cargo run` with the dev server's address handed to the build
(`TAURI_CONFIG`, the mechanism the Tauri CLI uses), so without it: `pnpm --dir app dev` in one terminal,
`cargo run --manifest-path src-tauri/Cargo.toml` in another. A plain `cargo build --release` is not the release
build: without the `custom-protocol` feature that `build` sets, the binary still loads the dev server.

## In the window

- **The app**, unchanged but for one hook: `app/src/main.ts` reads `window.__ORCHESTRA_DATA_ROOT__` once and
  passes it to `loadLibrary(root)` and `loadUnit(entry, unit, root)`. The shell sets it to `http://pieces.localhost/` in a script that runs before the app's own
  (`src/shell.js`). In a browser the value is undefined and the app reads `data/` as before.
- **The engine panel**: the tab on the right edge (development builds), or Ctrl+Shift+E (any build). Ping, the list
  of pieces, `vo build lemon-street --app` with its progress lines, Cancel, any other `vo` command, and links that
  open each piece and movement that has data. It is drawn by the shell's script, not by the app.
- **The dev tools** (F12 in a development build):

  ```js
  await __engine.ping()                         // {pong, ms, running, pid, restarts, processes, jobs, lastError}
  await __engine.pieces()                       // the result of `vo pieces`
  const job = __engine.build("lemon-street")    // `vo build lemon-street --app`; its lines appear in the panel
  await job.cancel(); await job.catch((e) => e) // {code: -32800, message: "cancelled"}
  __engine.run(["check", "lemon-street"], { onLine: console.log })
  await __engine.info()                         // the data folder, the engine's Python, folder and caches
  ```

## For the front end

`window.__TAURI__` is there (`withGlobalTauri`); `__engine` in `src/shell.js` is a thin wrapper around it.

| Command | Result |
| --- | --- |
| `invoke("engine_ping")` | `{pong, ms, running, pid, restarts, processes, jobs: [{job, args, seconds}], lastError}`: a round trip through the engine's stdio, and how the engine is doing |
| `invoke("engine_run", {args, job?})` | runs `vo <args>` and resolves with its `--json` result (its `ok` says whether it worked). `job` names it: for its progress events and for cancelling. Rejects with `{code, message, data?}` |
| `invoke("engine_cancel", {job})` | `true` when that job was running: the engine kills its process tree, and its `engine_run` rejects with code -32800 |
| `invoke("shell_info")` | `{version, dev, dataRoot, dataDir, settings, engine}` |

| Event | Payload |
| --- | --- |
| `engine:progress` | `{job, line}`: one log line of a running job |
| `engine:state` | `{state: "running" \| "exited" \| "failed", pid, restarts, code?, error?}` |
| `engine:log` | `{line}`: the server's own stderr (a traceback, should it ever print one) |

Error codes: the engine's own (JSON-RPC: -32800 cancelled, -32602 not a `vo` command, -32603 the command printed
no JSON) and the shell's: -32000 the engine process ended before it answered, -32001 it cannot be started (no
Python, no engine folder), -32002 no answer within 10 s (ping and cancel; a job has no time limit).

## The data protocol (`src/protocol.rs`)

The scheme `pieces` serves one folder. On Windows the page reaches it as `http://pieces.localhost/<path>`
(WebView2 maps custom schemes that way), so `pieces.json` is `http://pieces.localhost/pieces.json` and a track's
packets `http://pieces.localhost/the-far-shore/audio/main/cellos.packets`.

- **Range**: `bytes=a-b`, `bytes=a-` and `bytes=-n` answer 206 with `Content-Range: bytes a-b/len`; an end past
  the file is clamped; a range that starts at or past the end answers 416 with `Content-Range: bytes */len`. A
  header it does not act on (several ranges, another unit, not a number) gets the whole file with 200, as RFC 9110
  allows. Every answer says `Accept-Ranges: bytes`. GET, HEAD and OPTIONS.
- **Only files inside the folder**: a path with `..`, a drive, a backslash or a colon is refused (403).
- **Cross-origin**: the page (`http://localhost:<port>` in development, `http://tauri.localhost` in a release
  build) is another origin than the data, so answers carry `Access-Control-Allow-Origin` for those two kinds of
  origin and no other, and expose `Content-Range`. `Cross-Origin-Resource-Policy: cross-origin` lets the dev
  server's cross-origin-isolated page load them.
- **Never cached** (`Cache-Control: no-store`): an export rewrites the files under the same addresses.
- **Threads**: WebView2 hands every request to the window's thread. Four long-lived threads read the files and
  answer (`VO_PROTOCOL_THREADS`; 0 answers on the window's thread). Measurements below.
- A file or a range is read into memory whole before it is sent. The app asks for about 30 KB at a time; a
  request for all of a very large file would cost its size in memory.

## The engine sidecar (`src/engine/`)

The shell starts `python music/vo.py serve` once, in the engine's folder, and keeps it. The protocol is the
engine's (`music/vo.py: cmd_serve`): JSON-RPC 2.0, one object per line, over the
process's stdin and stdout.

- **Requests** are written to its stdin; one thread reads its stdout and hands each reply to the command that
  waits for it. `progress` notifications become `engine:progress` events under the job's name.
- **Environment** set for it: `PYTHONUNBUFFERED=1` (lines arrive as they are printed), `PYTHONIOENCODING=utf-8`
  (the server decodes its jobs' output as UTF-8), `MUSIC_CACHE_DIR` and `NUMBA_CACHE_DIR` (writable folders, see
  Settings). It gets no console window (`CREATE_NO_WINDOW`), and so neither do its jobs.
- **Cancel** is the engine's: it kills the job's process tree and answers the job with -32800.
- **A job object** (Windows) holds the engine and everything it starts. When the engine process dies, the shell
  ends the job object, so the processes of its jobs do not go on rendering for nobody; the system ends it when
  the shell's handle closes, however the shell goes. `processes` in `engine_ping` is the number of live processes
  in it: 2 when idle (the server and the console host Windows gives it).
- **Restart**: when the engine's stdout closes without the shell having asked for it, every waiting command is
  rejected with -32000, `engine:state` says `exited`, and a new engine is started after 0.2 s (then 0.4, 0.8 ...).
  After more than five exits within a minute the shell stops (`failed`) and tries again with the next request.
- **With the window**: at exit the shell closes the engine's stdin (the server cancels its jobs and leaves), waits
  up to 2 s, and ends the job object. When a job was running, a development build then prints one line,
  `PostMessage failed ... invalid window handle`: probably the job's rejection, which has no window to go to any
  more (the cause was not traced; the exit code is 0 and nothing is left behind).

## Settings (`src/settings.rs`)

Each value is taken from the first of these that has it: an environment variable, the settings file, the checkout
the binary was built from, the app's own data folder.

| What | Variable | In `settings.json` | In a checkout | Installed |
| --- | --- | --- | --- | --- |
| The pieces' data folder | `VO_DATA_DIR` | `dataDir` | `app/public/data` | `%LOCALAPPDATA%\dev.virtual-orchestra.desktop\pieces` |
| The engine's folder (holds `music/vo.py`) | `VO_ENGINE_ROOT` | `engine.root` | the checkout | none: the engine is off |
| Python | `VO_PYTHON` | `engine.python` | `python` | `python` |
| Sample and instrument cache | `MUSIC_CACHE_DIR` | `engine.musicCacheDir` | `music/.cache` | `%LOCALAPPDATA%\dev.virtual-orchestra.desktop\engine\cache` |
| numba's cache | `NUMBA_CACHE_DIR` | `engine.numbaCacheDir` | `numba` inside the cache above | the same |

The file is `%APPDATA%\dev.virtual-orchestra.desktop\settings.json`; it need not exist, and a file that cannot be
read is reported in the panel and ignored. Nothing writes it yet. Other variables: `VO_PROTOCOL_THREADS`,
`VO_ENGINE_PANEL` (the panel's tab in a release build), `VO_WEBVIEW_DATA_DIR` (a WebView2 profile folder of its
own; the measuring scripts use a fresh one per run). The sample libraries are found by the engine as always
(`MUSIC_LIB_VSCO2CE`, `MUSIC_LIB_VCSL` or `music/libraries.local.json`).

## Measurements

All on this machine (Windows 11, 16 threads, an RTX 5080, a 360 Hz display) on 2026-12-06, with the WebView2 runtime
158.0.4370.61 (the installed Evergreen runtime; Chrome is 158 too). The sound is off in every run (volume 0; the
clock runs and the mixer's level tap is read). The raw numbers are in `results/`.

**The original theme** below is the piece the app was built with: a 110 s loop of 26 tracks (organ, bells, choir and
orchestra) in the nave. It is no longer in the repository; its rows cannot be measured again, and its raw records
left `results/` with it.

### The app in the shell against Chrome

`pnpm --dir src-tauri perf --storm 120` runs `app/scripts/perf.mjs` itself in the shell's window: a module hook
swaps its Chrome launcher for one that starts the shell and attaches to WebView2's DevTools port. So both browsers
are measured by the same code: 1920x1080, the note view at its widest, 20 s of playing, then the seeded seek storm.
The data comes over the `pieces` protocol in the shell and from the Vite server in Chrome.

Four columns: the debug shell with a dev server; the release shell with the built app inside; Chrome with a window
on the same dev server in the same hour (`node app/scripts/perf.mjs --headed`, the control); and Chrome as
`app/README.md` records it (headless, earlier the same day).

**The original theme** (26 tracks, a 110 s loop, played from 0:50; storm of 2 minutes):

| | Shell, debug + dev server | Shell, release | Chrome, same hour | Chrome, app/README |
| --- | --- | --- | --- | --- |
| Audio/visual drift: mean, p95, max | 0.09, 0.40, 1.88 ms | 0.11, 0.40, 1.89 ms | 0.09, 0.40, 1.85 ms | 0.09, 0.40, 1.99 ms |
| Position mapping (worklet ticks against anchors) | 0 frames off, 46 checks | 0, 46 | 0, 46 | 0, 46 |
| While playing: stalls, cuts, missed blocks, output underruns | 0, 0, 0, 0 | 0, 0, 0, 0 | 0, 0, 0, 0 | all 0 |
| Frame rate: mean, 1 % low | 360.0, 349.0 fps | 360.0, 344.8 fps | 360.0, 340.1 fps | 360, 334 fps (headed) |
| Page ready after navigation; first sound after play | 0.99 s; 44 ms | 0.85 s; 46 ms | 1.27 s; 46 ms | 1.1 s; 44 ms |
| Seek storm: 260 seeks, 209 decoded anew, 26 from the ring | 0 glitches | 0 glitches | 0 glitches | 0 glitches |
| Seek to sound: median, p95, max | 86, 101, 109 ms | 89, 106, 114 ms | 82, 92, 103 ms | 85, 100, 112 ms |
| Page memory: before play; playing mean, peak; storm mean, peak | 107; 217, 230; 215, 264 MB | 91; 207, 221; 208, 233 MB | 102; 220, 235; 215, 269 MB | dev server 102; 220, 235; 220, 271. Production 83; 195, 210; 199, 251 |
| Whole process tree, peak while playing (the shell's own process included) | 660 MB | 700 MB | 817 MB | 660 to 880 MB |
| Range requests in the 20 s | 358 (11.5 MB), none answered whole, 0 errors | the same | the same | |
| Console | clean | clean | clean | clean |

**Beethoven's Fifth, movement I** (12 tracks, 6.5 minutes, played from 1:06; storm of 1 minute):

| | Shell, debug + dev server | Shell, release | Chrome, same hour | Chrome, app/README |
| --- | --- | --- | --- | --- |
| Audio/visual drift: mean, p95, max | 0.08, 0.34, 0.51 ms | 0.08, 0.34, 0.55 ms | 0.07, 0.34, 0.51 ms | 0.08, 0.33, 0.51 ms |
| Position mapping | 0 frames off, 46 checks | 0, 46 | 0, 46 | 0, 46 |
| While playing: stalls, cuts, missed blocks, output underruns | 0, 0, 0, 0 | 0, 0, 0, 0 | 0, 0, 0, 0 | 0, 0, 0 |
| Frame rate: mean, 1 % low | 360.0, 349.0 fps | 359.4, 333.3 fps | 359.9, 330.6 fps | 360, 347 fps |
| Page ready; first sound | 0.97 s; 49 ms | 0.88 s; 43 ms | 1.33 s; 48 ms | 1.1 s; 46 ms |
| Seek storm: 133 seeks, 102 decoded anew, 17 from the ring | 0 glitches | 0 glitches | 0 glitches | 0 glitches |
| Seek to sound: median, p95, max | 71, 82, 83 ms | 71, 82, 88 ms | 67, 81, 145 ms | 73 median, 89 max |
| Page memory: before play; playing mean, peak; storm mean, peak | 92; 148, 157; 159, 191 MB | 80; 138, 144; 168, 203 MB | 93; 155, 165; 164, 194 MB | playing 154, 162; storm peak 185 |
| Console | clean | clean | clean | clean |

**The synthetic 30-minute piece** (`pnpm --dir app stress`: 30 tracks, 553 MB of packets, played from its loudest
tutti at 15:39; storm of 2 minutes), the app's hardest case for memory:

| | Shell, debug + dev server | Shell, release | Chrome, same hour | Chrome, app/README |
| --- | --- | --- | --- | --- |
| Audio/visual drift: mean, p95, max | 0.08, 0.33, 0.50 ms | 0.09, 0.36, 0.54 ms | 0.08, 0.34, 0.51 ms | 0.08, 0.33, 0.50 ms |
| Position mapping | 0 frames off, 46 checks | 0, 46 | 0, 46 | 0, 46 |
| While playing: stalls, cuts, missed blocks, output underruns | 0, 0, 0, 0 | 0, 0, 0, 0 | 0, 0, 0, 0 | all 0 |
| Frame rate: mean, 1 % low | 360.0, 336.1 fps | 359.9, 344.8 fps | 360.0, 314.0 fps | 360, 346 fps (headed) |
| Page ready; first sound | 1.15 s; 45 ms | 1.18 s; 44 ms | 1.36 s; 47 ms | 1.1 s; 45 ms |
| Seek storm: 260 seeks, 215 decoded anew (216 in the release shell), 20 from the ring | 0 glitches | 0 glitches | 0 glitches | 0 glitches |
| Seek to sound: median, p95, max | 90, 123, 211 ms | 95, 135, 469 ms | 94, 316, 847 ms | 86, 112, 141 ms |
| Page memory: before play; playing mean, peak; storm mean, peak | 142; 278, 295; 261, **311** MB | 128; 262, 275; 251, **324** MB | 141; 289, **310**; 275, **332** MB | dev server 138; 286, **307**; 286, **340**. Production 122; 269, 287; 253, **321** |
| Console | clean | clean | clean | clean |

The 300 MB target is missed in the shell where it is missed in Chrome: by single samples in the storm (bold). The
long seeks of this hour (211 to 847 ms at the worst, in all three) are slower than the app's README has them;
other work was running on the machine, and Chrome's control run has the longest.

**What it says.** The app plays in the shell as it does in Chrome:
- **Drift** is the same to 0.04 ms, and the position mapping is exact in both.
- **Nothing stalled, cut or underran**, playing or in the storm. The storm is seeded, and both browsers served the
  same seeks the same way (in the original theme 209 decoded and 26 from the ring).
- **A seek** reaches sound as fast. At the median the shell is 4 ms later than Chrome in the same hour on the
  original theme and on Beethoven (86 against 82 ms, 71 against 67) and 4 ms sooner on the 30-minute piece (90 against 94).
  Chrome's own two runs of each piece differ by 3, 6 and 8 ms.
- **Memory** of the page is within a few megabytes of Chrome's on the same code. The release shell's page is
  smaller, as Chrome's is with the production build.
- **The mixer check** (intensity, a solo, all muted, unmuted) reads the same levels within 0.2 dB in all three.

### The decode in WebView2

`pnpm --dir src-tauri decodecheck` runs `app/scripts/decodecheck.mjs` in the shell the same way: the app's real
decode worker, fed over the `pieces` protocol, against ffmpeg's libopus decode of each `.ogg` file, sample by
sample. The app's hand-over asked for this once in WebView2, because the merged packets and the BYOB reader are
newer than the first measurement of the decoder there.

| | The original theme, all 26 tracks | Beethoven's Fifth I, 3 of 12 tracks (flutes, timpani, basses) |
| --- | --- | --- |
| Whole unit from the start, at offset 0 | 26 of 26 match | 3 of 3 match |
| Seeks (random, the first second, the last blocks) | 208 of 208 | 24 of 24 |
| SNR against the reference (the 16-bit block packing) | 88.8 to 96.9 dB | 88.8 to 91.7 dB |
| Worst sample error, in steps of the packing (half a step is the limit) | 0.394 | 0.376 |
| Packets per decode call | 4.99 | 4.99 |
| Loudest sample left out as a rest | -99.8 dBFS | -99.8 dBFS |

These are the numbers `app/README.md` has for Chrome (88.8 to 96.9 dB and 88.8 to 91.7 dB, -99.8 dBFS).

### The data protocol

`pnpm --dir src-tauri ranges --release`: fetch with Range from a worker of the page, as the app's decode worker
does, with the app loaded and idle. The file is the largest packet file there is (Beethoven II, first violins,
5.4 MB), from the system's file cache.

| Protocol threads | The whole file | 30 KB ranges, one after the other | 30 ranges at once (a seek): p50, p95, max |
| --- | --- | --- | --- |
| 0 (on the window's thread) | 175 MB/s | 677 per second (p50 1.4, p95 2.0 ms) | 15.3, 17.6, 25.1 ms |
| 1 | 197 MB/s | 728 per second (1.3, 1.7 ms) | 12.0, 14.7, 22.0 ms |
| 2 | 183 MB/s | 649 per second (1.4, 2.1 ms) | 12.3, 16.7, 21.1 ms |
| **4 (the default)** | 197 MB/s | 693 per second (1.4, 1.7 ms) | 12.3, 16.2, 24.3 ms |
| 8 | 186 MB/s | 705 per second (1.4, 1.7 ms) | 11.8, 16.3, 24.1 ms |

Every answer (2,420 ranges per row) had the right status, `Content-Range` and bytes. The app needs about 12
requests a second for 30 tracks, and 30 at once after a seek.

An early measurement of the protocol found a thread per request four times slower than answering on the window's
thread (144 against 574 requests a second) and asked for this comparison. A small pool of long-lived threads is not slower on any measure,
and a seek's burst comes back a fifth sooner. From a warm cache the number of threads makes no difference. Four
keep one slow read from holding up the other tracks and keep the window's thread free; that case (a cold or slow
disk) was not measured.

### The sidecar

`pnpm --dir src-tauri check --job-seconds 25` calls the front end's own commands in the page of the debug shell and
watches the engine's processes from outside (`results/sidecar.json`; the release shell passes the same six steps):

| Step | Result |
| --- | --- |
| Ping | 200 round trips through the engine's stdio: median 0.10 ms, p95 0.17 ms, max 0.49 ms |
| `vo pieces` | the two pieces of the library then, in 96 ms (a process of its own, Python's start included) |
| Two jobs at once | `vo pieces` back in 95 ms while `vo instruments` still ran (6.2 s, 36 progress lines) |
| A cancelled job | a build of the original theme (`vo build <id> --app`; the check now builds Lemon Street), 47 progress lines in 25 s, by then rendering with 8 Python processes. Cancel answered in 62 ms; the job's promise rejected with -32800 "cancelled" after 65 ms; of its 8 processes 0 were left at the first look, 0.6 s later; the engine kept its pid |
| A killed engine | the engine process killed under the same build (8 processes): the job's promise rejected with -32000 after 209 ms; events `exited`, `running`; the new engine was up 459 ms after the kill (`restarts` 1), answered ping and ran `vo pieces` in 102 ms; 0 of the old engine's processes left |
| The window closes | under the same build: the shell ended with exit code 0 after 576 ms; 0 processes of the engine left |

A build was cancelled 8 times in all while this was built (3 to 25 s into the build, 2 to 8 processes). Every time
the job object was back at its idle count at the first look, 0.4 to 0.6 s after the cancel.

### With the app's library (after the merge with P1's second half)

The shell was built before the app had a library screen; the two met on `main` on 2026-12-06. Measured there with
the debug shell and the dev server (`results/library.json`, and the perf script with a 30 s storm):

| | Result |
| --- | --- |
| `pnpm --dir src-tauri library` | the window opens on the library with both pieces; `pieces.json` and the piece come from `http://pieces.localhost/`; Beethoven's Fifth opens from the library and plays, and so does its second movement; 0 stalls |
| `pnpm --dir src-tauri perf --piece beethoven-5 --storm 30` (in the Concert Hall) | 358 fps (1 % low 333), drift p95 0.34 ms, 0 stalls; 67 seeks, 0 glitches, seek to sound 78 ms median (p95 225 ms); page 170 MB peak playing, 201 MB in the storm |
| `pnpm --dir src-tauri perf --storm 30` (the original theme, the default piece then) | 352 fps (1 % low 177), drift p95 0.33 ms, 0 stalls; 67 seeks, 0 glitches, seek to sound 96 ms median (p95 369 ms); page 219 MB peak playing, 237 MB in the storm |

The slowest seeks were slower than in the runs above; why was not looked into, and none was a glitch.
`pnpm --dir src-tauri check` was not repeated on `main`: it starts and cancels a build (now of Lemon Street),
which leaves that piece's outputs half written until `python music/vo.py build lemon-street --app` has run again.

## What could not be checked

- **How it sounds.** Nobody listened: every run is muted, and the level tap only says that audio of the expected
  level leaves the mixer.
- **Another machine, a clean Windows user, an installed app.** One fast desktop, one WebView2 runtime (158), the
  developer's own Python and sample libraries. Nothing here was installed anywhere.
- **A cold or slow disk.** Every file came from the system's cache.
- **Sound through a real output device** and its true latency: as in the app's README, the 40 ms is what the
  browser reports.
- **The engine's cancel under every timing.** A cancelled build left no process in 8 of 8 tries. But `vo serve`
  kills a job's children before the job itself, so a job could start one more child in between. The job object
  would end that one with the engine, not with the cancel.
- **A build to its end from the window.** Every build started here was stopped within 25 s.
- **One run that ended without a word.** Of the seven full `perf` runs in the shell, one (the release shell on
  the 30-minute piece) ended 64 s into its seek storm with no error and no result. Windows logged no crash, and the
  same run repeated at once came through (its numbers are the ones above). It ended in the second in which the
  tool that ran these scripts tore down another of its tasks, so it was most likely interrupted from outside;
  that is not proven. The scripts now say so when they are interrupted or lose the window.
- **macOS and Linux.** Not built.

## Tests

`cargo test` (18 tests, under a second):
- **Range handling** on real files: the whole file, a middle slice, the last bytes (a suffix, and from a byte to the
  end), a range past the end (clamped; 416 when it starts there), headers it does not act on, HEAD and OPTIONS,
  paths that try to leave the folder, which origins may read.
- **Settings**: the order of environment, file, checkout and app data.
- **The sidecar against the real engine** (`python` on the PATH and this checkout; skipped with a note otherwise):
  ping and `vo pieces`; a cancelled job rejects with -32800 and the job object is back to its idle count; a killed
  engine fails the waiting job with -32000 and a new one answers; no engine folder gives -32001.

## What is missing for an installer

1. **The engine in the bundle.** Python is `python` on the PATH and the engine is the checkout the binary was
   built from (its path is compiled in). An installer has to ship `music/` and a Python environment (an early trial
   used uv's managed CPython 3.12 and `music/requirements.txt`: 339 MB) as resources, and the shell has to find them
   in its resource folder. The settings already keep the caches out of the engine's folder.
2. **A first run.** Create the environment, fetch or point to the two CC0 sample libraries (15 GB), warm numba and
   the sample cache with a background build. `MUSIC_LIB_*` for the sidecar would come from the settings file.
3. **Pieces in app data.** The data folder is a setting and defaults to app data when there is no checkout, but
   the engine still writes exports to `<engine>/app/public/data` (`music/core/paths.py: APP_DATA`). It needs a
   variable like `MUSIC_CACHE_DIR` for the exports (and for `music/out/`), set by the shell.
4. **Bundling**: `bundle.active` is false. The Tauri CLI (`@tauri-apps/cli`) builds the NSIS or MSI installer; it
   needs the icon set (`icons/` has one PNG and one ICO), `beforeBuildCommand` pointing at `scripts/build.mjs
   --web-only`, the WebView2 bootstrapper choice, and code signing.
5. **A content security policy** (`app.security.csp` is null) and a narrower `engine_run`: today the page may run
   any `vo` command, which is right for a development panel and too much for a shipped app.
6. **One instance.** A second shell starts a second engine; `tauri-plugin-single-instance` or a lock.
7. **Other platforms.** Only Windows was built and run. The job object is Windows only (elsewhere: a process
   group), and the decoder was measured only in WebView2 and Chrome.

## Files

```
src-tauri/
  Cargo.toml, Cargo.lock, build.rs, tauri.conf.json, capabilities/default.json
  src/main.rs          the window, the commands, the start page
  src/protocol.rs      the `pieces` protocol: Range, paths, origins, its threads; tests
  src/settings.rs      where the data, the engine and its caches are; tests
  src/engine/mod.rs    the sidecar: start, requests and replies, events, restart, shutdown; tests
  src/engine/job.rs    the Windows job object around the engine's process tree
  src/shell.js         injected into the window: the data root, window.__engine, the engine panel
  icons/               icon.png, icon.ico (drawn by make_icons.py: the hall's arch, lit seats, rising sparks)
  package.json         the script names for pnpm (no packages)
  scripts/lib.mjs      shared: ports, the dev server, cargo, the shell under the DevTools protocol
  scripts/dev.mjs, build.mjs, check.mjs, ranges.mjs
  scripts/launch.ps1   the desktop shortcut's launcher: builds the release app when it is out of date, starts it
  scripts/perf.mjs, decodecheck.mjs      the app's two measuring scripts, run in the shell (+ their *-launch.mjs)
  results/             the measurements quoted above, as JSON
  target/, gen/, web-dist/   build output (git-ignored)
```
