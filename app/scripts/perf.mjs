// Frame rate, audio/visual drift, memory, start latency and a seek storm, measured by the app itself in an
// installed Chrome.
//
//   pnpm dev                                   # in one terminal
//   pnpm perf [--piece the-far-shore] [--unit 1] [--scene hall] [--headed] [--seconds 20] [--zoom 110] [--from 50] [--storm 120]
//             [--size 1920x1080] [--cpu-throttle 6] [--tour 3] [--json out.json]
//
// Plays the piece from --from (default: 3 s before its loudest moment, where the most tracks play) with the note
// view at its widest (--zoom seconds), resets the app's counters, waits --seconds and prints its stats. Then, with
// --storm N, N seconds of seeks at random moments (far jumps that must be decoded, small ones inside the ring,
// pauses, two at once) and a count of everything that would be a glitch. With --tour N, every piece
// and movement of the library is opened in turn, N rounds, without a page load: how long a piece takes to play, and
// whether the page's memory comes back to where it was (nothing of a closed piece may stay). Memory is the private
// bytes of Chrome's processes (Windows; elsewhere the resident set), sampled while it plays: the page's renderer
// holds the main thread, the decode worker and the audio worklet.
// Chrome is driven over a bare DevTools connection (scripts/cdp.mjs), not Playwright: Playwright switches on the
// DevTools Network domain, and Chrome then keeps every response body the page fetched, which looks like a leak of
// all the audio the app streamed.
// --headed opens a window and measures with vsync on a real screen; headless Chrome keeps to the display's refresh
// rate as well (the "cpu per frame" line shows the real cost of a frame). --cpu-throttle N slows the page's CPU N times
// (Chrome DevTools Protocol), a stand-in for a slower machine. Audio is muted (volume 0); the clock runs.
import { execFile } from "node:child_process";
import { writeFileSync } from "node:fs";
import { launch } from "./cdp.mjs";

const arg = (name, dflt) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : dflt;
};
const base = arg("url", "http://localhost:5174/");
const pieceId = arg("piece", "the-far-shore");
const seconds = Number(arg("seconds", "20"));
const storm = Number(arg("storm", "0"));
const headed = process.argv.includes("--headed");
const throttle = Number(arg("cpu-throttle", "1"));
const [W, H] = arg("size", "1920x1080").split("x").map(Number);
const url = `${base}?piece=${encodeURIComponent(pieceId)}${arg("unit", "") ? `&unit=${arg("unit", "")}` : ""}${arg("scene", "") ? `&scene=${arg("scene", "")}` : ""}`;
const f = (v, d = 1) => Number(v).toFixed(d);
const ok = (b) => (b ? "ok" : "FAIL");
const pct = (v, p) => {
  if (!v.length) return NaN;
  const s = [...v].sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.max(0, Math.ceil((p / 100) * s.length) - 1))];
};

const browser = await launch({ headless: !headed, width: W, height: H });
const page = browser.page;
const errors = page.errors;
if (throttle > 1) await page.send("Emulation.setCPUThrottlingRate", { rate: throttle });

// ---- memory: private bytes per Chrome process, by type
function processBytes(pids) {
  return new Promise((resolve) => {
    if (process.platform === "win32") {
      const cmd = `Get-Process -Id ${pids.join(",")} -ErrorAction SilentlyContinue | ForEach-Object { "$($_.Id) $($_.PrivateMemorySize64)" }`;
      execFile("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command", cmd], (_e, out) => resolve(parse(out ?? "", 1)));
    } else execFile("ps", ["-o", "pid=,rss=", "-p", pids.join(",")], (_e, out) => resolve(parse(out ?? "", 1024)));
  });
  function parse(out, unit) {
    const m = new Map();
    for (const line of out.trim().split(/\r?\n/)) {
      const [pid, bytes] = line.trim().split(/\s+/).map(Number);
      if (pid) m.set(pid, bytes * unit);
    }
    return m;
  }
}
async function memory() {
  const { processInfo } = await browser.send("SystemInfo.getProcessInfo");
  const bytes = await processBytes(processInfo.map((p) => p.id));
  const out = { renderer: 0, rendererMax: 0, gpu: 0, browser: 0, other: 0, total: 0 };
  for (const p of processInfo) {
    const b = (bytes.get(p.id) ?? 0) / 2 ** 20;
    out.total += b;
    if (p.type === "renderer") {
      out.renderer += b;
      out.rendererMax = Math.max(out.rendererMax, b);
    } else if (p.type === "GPU" || p.type === "gpu") out.gpu += b;
    else if (p.type === "browser") out.browser += b;
    else out.other += b;
  }
  return out;
}
const samples = [];
let sampling = false;
async function sampleWhile(ms) {
  const end = Date.now() + ms;
  sampling = true;
  while (Date.now() < end && sampling) {
    const t0 = Date.now();
    samples.push(await memory());
    await new Promise((r) => setTimeout(r, Math.max(0, 1000 - (Date.now() - t0))));
  }
}
const peak = (list, key) => Math.max(0, ...list.map((s) => s[key]));
const avg = (list, key) => list.reduce((a, s) => a + s[key], 0) / Math.max(1, list.length);
const memLine = (m) => `page ${f(m.rendererMax, 0)} MB (all renderers ${f(m.renderer, 0)}), GPU process ${f(m.gpu, 0)}, browser ${f(m.browser, 0)}, whole tree ${f(m.total, 0)} MB`;

// ---- load
const tNav = Date.now();
await page.goto(url);
await page.waitFor(`(document.querySelector(".gate") && !document.querySelector(".gate").hidden) || !!document.querySelector(".loading.failed") || !!document.querySelector(".library:not([hidden])")`);
const loadMs = Date.now() - tNav;
const failed = await page.evaluate(`document.querySelector(".loading.failed")?.textContent ?? (document.querySelector(".library:not([hidden])") ? "the library opened instead: " + (document.querySelector(".lib-notice")?.textContent ?? "") : null)`);
if (failed) {
  console.log(`the app did not start: ${failed}`);
  await browser.close();
  process.exit(1);
}
const gpu = await page.call(() => {
  const gl = document.createElement("canvas").getContext("webgl2");
  const ext = gl && gl.getExtension("WEBGL_debug_renderer_info");
  return ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : "unknown";
});
const info = await page.call(() => {
  const o = window.__orchestra;
  const s = o.stats();
  // the loudest quarter second of the master: where the most tracks play
  const db = o.piece.overview.db;
  let loud = 0;
  for (let i = 1; i < db.length; i++) if (db[i] > db[loud]) loud = i;
  return { id: o.piece.id, title: o.piece.title, length: s.length, loop: s.loop, tracks: s.tracks, notes: s.notes, streamMB: s.streamMB, readyMs: s.readyMs,
    loudest: loud / o.piece.overview.hz, isolated: crossOriginIsolated };
});
const from = Number(arg("from", String(Math.max(0, Math.round(info.loudest - 3)))));
const zoom = Number(arg("zoom", "100000")); // the app clamps it to its widest view
const memIdle = await memory();

// ---- first sound: from the click on play to the first sample leaving the speakers
await page.call(() => {
  window.__orchestra.setVolume(0);
  return window.__orchestra.play().then(() => null);
});
await page.waitFor(`window.__orchestra.stats().playToSoundMs.length > 0`, 30_000);
const first = await page.evaluate(`window.__orchestra.stats().playToSoundMs[0]`);

// ---- steady playback
await page.call((fr, z) => {
  window.__orchestra.setZoom(z);
  window.__orchestra.seek(fr);
}, from, zoom);
await new Promise((r) => setTimeout(r, 2500));
const before = await page.call(() => {
  window.__orchestra.resetStats();
  return window.__orchestra.stats();
});
await sampleWhile(seconds * 1000);
const s = await page.evaluate(`window.__orchestra.stats()`);
const dec = await page.evaluate(`window.__orchestra.decoderStats()`);
const steady = samples.splice(0);
const pb = (a, b) => (a.playbackStats && b.playbackStats ? b.playbackStats.underrunEvents - a.playbackStats.underrunEvents : null);
// what the browser itself attributes to the page's threads (needs cross-origin isolation, which the dev server sets)
const byThread = !info.isolated ? null : await Promise.race([
  page.call(async () => {
    const m = await performance.measureUserAgentSpecificMemory();
    const by = {};
    for (const b of m.breakdown) {
      const key = `${b.attribution[0]?.scope ?? "shared"} ${b.types.join("+")}`.trim();
      by[key] = (by[key] ?? 0) + b.bytes / 2 ** 20;
    }
    return by;
  }),
  new Promise((r) => setTimeout(() => r(null), 25_000)),
]);

console.log(`${info.title} (${info.id}): ${f(info.length / 60, 1)} min, ${info.tracks} tracks, ${info.notes} notes, ${f(info.streamMB, 0)} MB of packets, ${info.loop ? "a loop" : "plays once"}`);
console.log(`${headed ? "headed (vsync)" : "headless"} Chrome ${W}x${H}${throttle > 1 ? `, CPU throttled ${throttle}x` : ""}, GPU: ${gpu}`);
console.log(`start: page to ready ${f(loadMs / 1000, 2)} s (first blocks of every track decoded ${f(info.readyMs / 1000, 2)} s after the audio engine started); ` +
  `play to first sound ${f(first, 0)} ms (${ok(first < 1000)}: under 1 s; a cold AudioContext and the output latency included)`);
console.log(`note view ${f(s.zoom, 0)} s, played ${seconds} s from ${from} s`);
console.log(`frames: ${f(s.fps)} fps mean, 1 % low ${f(s.low1)} fps, p95 ${f(s.frameP95Ms, 2)} ms, max ${f(s.frameMaxMs, 1)} ms (last ${s.frames} frames; ${ok(s.fps >= 60)}: 60 fps)`);
console.log(`cpu per frame (views + HUD): mean ${f(s.workMeanMs, 2)} ms, p95 ${f(s.workP95Ms, 2)} ms, max ${f(s.workMaxMs, 2)} ms (budget at 60 fps: 16.7 ms); ${s.tiles} note-view tiles built`);
console.log(`a/v drift: |mean| ${f(s.driftMeanAbsMs, 2)} ms, p95 ${f(s.driftP95AbsMs, 2)} ms (${ok(s.driftP95AbsMs < 1)}: under 1 ms), max ${f(s.driftMaxAbsMs, 2)} ms over ${s.driftSamples} frames`);
console.log(`audio clock jitter p95 ${f(s.clockJitterP95Ms, 2)} ms; position mapping checked ${s.tickChecks} times, worst error ${s.tickWorstFrames} frames`);
console.log(`output latency ${f(s.outputLatencyMs)} ms, base latency ${f(s.baseLatencyMs)} ms, ${s.sampleRate} Hz`);
console.log(`ring: ${f(s.ringMB, 0)} MB of decoded audio, ${Number.isFinite(s.aheadS) ? f(s.aheadS) + " s" : "everything"} ahead; ` +
  `stalls while playing ${s.underruns - before.underruns} (${ok(s.underruns === before.underruns)}), cuts ${s.hardCuts}, blocks missed ${s.ringMisses}` +
  (pb(before, s) === null ? "" : `, output underruns counted by the browser ${pb(before, s)}`));
if (dec) {
  console.log(`decoder: ${dec.packets} packets in ${dec.runs} runs, ${dec.blocksKept} blocks sent, ${dec.blocksSkipped} silent blocks not decoded, ${dec.blocksMuted} decoded as rests; ` +
    `${f(dec.packets / dec.decodes, 2)} packets per decode call; ${dec.fetches} range requests, ${f(dec.fetchedBytes / 2 ** 20, 1)} MB fetched, ${f(dec.cacheBytes / 2 ** 20, 1)} MB of packets held, ` +
    `${dec.poolBuffers} block buffers (${f((dec.poolBuffers * 19200) / 2 ** 20, 0)} MB), ` +
    `${dec.errors} errors, ${dec.staleOutputs} stale outputs, ${dec.timestampMismatches} timestamp mismatches${dec.wholeFiles ? `, ${dec.wholeFiles} WHOLE FILES (the server ignored Range)` : ""}`);
}
console.log(`memory before play: ${memLine(memIdle)}`);
console.log(`memory while playing (${steady.length} samples): page ${f(avg(steady, "rendererMax"), 0)} MB mean, ${f(peak(steady, "rendererMax"), 0)} MB peak (${ok(peak(steady, "rendererMax") < 300)}: under 300 MB), ` +
  `GPU process ${f(peak(steady, "gpu"), 0)}, whole tree ${f(peak(steady, "total"), 0)} MB; main-thread JS heap ${f(s.heapMB, 0)} MB`);
if (byThread) console.log(`  as the browser attributes it: ${Object.entries(byThread).filter(([, v]) => v >= 0.5).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k} ${f(v, 0)} MB`).join(", ")} (the canvas is GPU memory; the ring in the audio worklet is not listed)`);

// ---- the seek storm
let stormResult = null;
if (storm > 0) {
  const b0 = await page.evaluate(`window.__orchestra.stats()`);
  const sampler = sampleWhile(storm * 1000 + 4000);
  const log = await page.call(async (secs, length, loop) => {
    const o = window.__orchestra;
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    let x = 20261206;
    const rand = () => (x = (Math.imul(x, 1103515245) + 12345) >>> 0) / 4294967296;
    const fit = (t) => (loop ? ((t % length) + length) % length : Math.min(length - 0.5, Math.max(0, t)));
    const counts = { far: 0, back: 0, forward: 0, paused: 0, double: 0 };
    const end = performance.now() + secs * 1000;
    while (performance.now() < end) {
      await wait(100 + rand() * rand() * 1400);
      const at = o.time;
      const k = rand();
      if (k < 0.4) {
        counts.far++;
        o.seek(rand() * length); // anywhere: has to be decoded
      } else if (k < 0.65) {
        counts.back++;
        o.seek(fit(at - 0.2 - rand() * 2.8)); // a little back: the ring still holds it
      } else if (k < 0.8) {
        counts.forward++;
        o.seek(fit(at + 0.5 + rand() * 8)); // a little on: already decoded
      } else if (k < 0.9) {
        counts.paused++;
        o.pause();
        await wait(150 + rand() * 300);
        o.seek(rand() * length);
        await wait(100 + rand() * 300);
        await o.play();
      } else {
        counts.double++;
        o.seek(rand() * length);
        o.seek(rand() * length); // only the last one counts
      }
    }
    // afterwards it must simply play (a piece that does not loop may have been sent to its very end)
    if (!loop && o.time > length - 8) o.seek(length / 2);
    if (!o.playing) await o.play();
    await wait(1500);
    const t0 = o.time;
    await wait(1500);
    return { counts, advanced: loop ? ((o.time - t0 + length) % length) : o.time - t0, playing: o.playing, buffering: o.buffering };
  }, storm, info.length, info.loop);
  sampling = false;
  await sampler;
  const e = await page.evaluate(`window.__orchestra.stats()`);
  const stormMem = samples.splice(0);
  const seeks = Object.values(log.counts).reduce((a, b) => a + b, 0) + log.counts.double;
  const lat = e.seekToSoundMs.slice(b0.seekToSoundMs.length);
  const glitches = {
    "stalls not caused by a seek (the ring ran dry)": e.underruns - b0.underruns,
    "stops without a fade (clicks)": e.hardCuts - b0.hardCuts,
    "blocks the mixer did not find": e.ringMisses - b0.ringMisses,
    "chunks out of order": e.chunkGaps - b0.chunkGaps,
    "position mapping errors (frames)": e.tickWorstFrames,
    "playback stuck afterwards": log.advanced > 1 && log.advanced < 2.2 && !log.buffering ? 0 : 1,
  };
  const browserUnderruns = pb(b0, e);
  const total = Object.values(glitches).reduce((a, b) => a + b, 0);
  console.log(`seek storm, ${storm} s: ${seeks} seeks (${log.counts.far} far, ${log.counts.back} a little back, ${log.counts.forward} a little on, ${log.counts.paused} while paused, ${log.counts.double} doubles); ` +
    `${e.hardSeeks - b0.hardSeeks} decoded anew, ${e.softSeeks - b0.softSeeks} served from the ring; ${e.stalls - b0.stalls} waits for data`);
  console.log(`  seek to sound (${lat.length} measured): median ${f(pct(lat, 50), 0)} ms, p95 ${f(pct(lat, 95), 0)} ms, max ${f(Math.max(0, ...lat), 0)} ms`);
  console.log(`  glitches: ${total} (${ok(total === 0)})${total ? ": " + Object.entries(glitches).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).join(", ") : ""}` +
    (browserUnderruns === null ? "" : `; output underruns counted by the browser: ${browserUnderruns}`));
  console.log(`  memory in the storm (${stormMem.length} samples): page ${f(avg(stormMem, "rendererMax"), 0)} MB mean, ${f(peak(stormMem, "rendererMax"), 0)} MB peak (${ok(peak(stormMem, "rendererMax") < 300)}), whole tree ${f(peak(stormMem, "total"), 0)} MB; ` +
    `ring ${f(e.ringMB, 0)} MB; onsets skipped in ${e.jumps - b0.jumps} jump frames`);
  stormResult = { seconds: storm, seeks, counts: log.counts, hardSeeks: e.hardSeeks - b0.hardSeeks, softSeeks: e.softSeeks - b0.softSeeks, seekToSoundMs: lat, glitches, total, browserUnderruns,
    memory: { pageMean: avg(stormMem, "rendererMax"), pagePeak: peak(stormMem, "rendererMax"), tree: peak(stormMem, "total") }, advanced: log.advanced };
}

// ---- the mixer end to end (an analyser taps the mixer's output before the volume control)
const audio = await page.call(async (fr) => {
  const o = window.__orchestra;
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const level = async () => {
    let e = 0;
    for (let k = 0; k < 8; k++) {
      e += 10 ** (o.level() / 10);
      await wait(60);
    }
    return 10 * Math.log10(e / 8);
  };
  const at = fr + 3;
  // the track to solo: whichever track is loudest there
  const k = Math.floor(at * o.piece.envelopeHz);
  let solo = 0;
  for (let i = 1; i < o.piece.envelopes.length; i++) if (o.piece.envelopes[i][k] > o.piece.envelopes[solo][k]) solo = i;
  if (!o.playing) await o.play();
  // every state is measured over the same half second of music (a seek back each time): a symphony's level
  // changes from one second to the next, and the states must not be compared across different bars
  const measure = async () => {
    o.seek(at - 0.3);
    await wait(1200);
    return level();
  };
  const fades = o.piece.stems.some((s) => s.fade);
  const full = await measure();
  o.setIntensity(0.1);
  const low = await measure();
  o.setIntensity(1);
  o.solo(solo);
  const soloed = await measure();
  o.clearSolo();
  o.muteAll(true);
  const muted = await measure();
  o.muteAll(false);
  const back = await measure();
  return { full, low, fades, solo: soloed, muted, back, name: o.piece.tracks[solo].name, at };
}, from);
// a piece whose stems have no fade range (a symphony) must sound the same at any intensity
const lowOk = audio.fades ? audio.full - audio.low > 3 : Math.abs(audio.full - audio.low) < 2;
console.log(`mixer at ${f(audio.at, 0)} s: full ${f(audio.full)} dBFS; intensity 0.1 ${f(audio.low)} (${ok(lowOk)}: ${audio.fades ? "stems faded" : "no stem fades in this piece, unchanged"}); ` +
  `${audio.name} solo ${f(audio.solo)} (${ok(audio.solo < audio.full - 1 && audio.solo > -70)}); all muted ${f(audio.muted)} (${ok(audio.muted < -90)}); ` +
  `unmuted ${f(audio.back)} (${ok(Math.abs(audio.back - audio.full) < 3)})`);

// ---- a tour of the library: every piece and movement in turn, then back to this one
const tour = Number(arg("tour", "0"));
let tourResult = null;
if (tour > 0) {
  const settle = async () => {
    await page.call((fr, z) => {
      window.__orchestra.setZoom(z);
      window.__orchestra.seek(fr);
    }, from, zoom);
    await new Promise((r) => setTimeout(r, 4000));
    await page.send("HeapProfiler.collectGarbage"); // the same on both sides of the tour: what is held, not what waits
    await new Promise((r) => setTimeout(r, 500));
    await sampleWhile(6000);
    return { mem: samples.splice(0), stats: await page.evaluate(`window.__orchestra.stats()`) };
  };
  const { mem: mem0, stats: s0 } = await settle();
  const t = await page.call(async (rounds, home) => {
    const o = window.__orchestra;
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const stops = o.library.flatMap((p) => (p.pathV2 ? p.units.map((_, u) => [p.id, u]) : []));
    const toSound = [];
    const go = async (id, u) => {
      const t0 = performance.now();
      await o.open(id, u, true);
      while (!(o.ready && o.playing && o.piece.id === id && o.piece.unitIndex === u && o.time > 0.05)) await wait(10);
      toSound.push(performance.now() - t0);
    };
    for (let r = 0; r < rounds; r++) {
      for (const [id, u] of stops) {
        await go(id, u);
        await wait(1200);
      }
    }
    await go(home, 0);
    toSound.pop();
    return { stops: stops.length, opened: rounds * stops.length, toSound, layers: document.querySelectorAll(".session").length };
  }, tour, info.id);
  const { mem: mem1, stats: s1 } = await settle();
  const grew = avg(mem1, "rendererMax") - avg(mem0, "rendererMax");
  console.log(`tour: ${t.opened} pieces and movements opened one after the other (${tour} rounds of ${t.stops}) without a page load; ` +
    `from the click to the position moving: median ${f(pct(t.toSound, 50), 0)} ms, max ${f(Math.max(...t.toSound), 0)} ms`);
  console.log(`  afterwards, playing this piece again: ${t.layers} unit layer on the page (${ok(t.layers === 1)}), page ${f(avg(mem1, "rendererMax"), 0)} MB mean ` +
    `(${f(avg(mem0, "rendererMax"), 0)} before the tour: ${grew >= 0 ? "+" : ""}${f(grew, 0)} MB, ${ok(grew < 40)}: under 40 MB more), peak ${f(peak(mem1, "rendererMax"), 0)} MB (${ok(peak(mem1, "rendererMax") < 300)}); ` +
    `main-thread JS heap ${f(s1.heapMB, 0)} MB (${f(s0.heapMB, 0)} before; both after a collection); ${f(s1.fps)} fps, drift p95 ${f(s1.driftP95AbsMs, 2)} ms`);
  tourResult = { opened: t.opened, toSoundMs: t.toSound, layers: t.layers, pageBefore: avg(mem0, "rendererMax"), pageAfter: avg(mem1, "rendererMax"), pagePeakAfter: peak(mem1, "rendererMax"), heapBefore: s0.heapMB, heapAfter: s1.heapMB };
}
console.log(errors.length ? `console:\n  ${errors.join("\n  ")}` : "console: clean");
const out = arg("json", "");
if (out) {
  writeFileSync(out, JSON.stringify({ info, headed, throttle, gpu, loadMs, firstSoundMs: first, stats: s, decoder: dec, memory: { idle: memIdle, steady: { pageMean: avg(steady, "rendererMax"), pagePeak: peak(steady, "rendererMax"), gpu: peak(steady, "gpu"), tree: peak(steady, "total") } }, storm: stormResult, mixer: audio, tour: tourResult, errors }, null, 1) + "\n");
}
await browser.close();
