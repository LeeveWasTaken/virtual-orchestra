// Where does the page's memory go, and what allocates while it plays? A diagnosis for when `pnpm perf` shows more
// memory than expected.
//
//   pnpm dev                                   # in one terminal
//   pnpm memdump [--piece the-far-shore] [--mode play | storm | idle] [--seconds 20] [--depth 3] [--headed]
//
// 1. Chrome's own memory dump of the page's renderer (the "memory-infra" trace category), by allocator:
//    partition_alloc/partitions/array_buffer holds the ring and every other ArrayBuffer, v8/main and v8/workers the
//    JavaScript heaps, blink_gc what Blink keeps for objects that JavaScript still references (decoder chunks and
//    outputs wait there for the worker's next garbage collection), gpu/transfer_buffer_memory the raster path of
//    the DOM (it grows as soon as any HUD text changes), webgl/drawing_buffer the canvas (GPU memory, not counted
//    in the page's private bytes).
// 2. A sampling profile of the main thread's allocations over 10 s: which functions allocate, in KB per frame.
//    This is what found the per-frame costs: rebuilding Pixi Graphics, hundreds of sprites moved every frame,
//    visibility toggled twice a frame, text measured every frame.
// Both through a bare DevTools connection (scripts/cdp.mjs): with the Network domain on, as Playwright has it,
// Chrome keeps every fetched response body and the dump shows hundreds of MB that a user's browser never holds.
import { launch } from "./cdp.mjs";

const arg = (name, dflt) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : dflt;
};
const base = arg("url", "http://localhost:5174/");
const pieceId = arg("piece", "");
const mode = arg("mode", "play");
const seconds = Number(arg("seconds", "20"));
const depth = Number(arg("depth", "3"));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

const b = await launch({ url: `${base}?piece=${encodeURIComponent(pieceId || "the-far-shore")}`, headless: !process.argv.includes("--headed") });
const page = b.page;
await page.waitFor(`document.querySelector(".gate") && !document.querySelector(".gate").hidden`);
if (mode !== "idle") {
  // play from the loudest moment (the most tracks sounding), the note view at its widest
  await page.call(() => {
    const o = window.__orchestra;
    o.setVolume(0);
    o.setZoom(1e6);
    const db = o.piece.overview.db;
    let k = 0;
    for (let i = 1; i < db.length; i++) if (db[i] > db[k]) k = i;
    o.seek(Math.max(0, k / o.piece.overview.hz - 3));
    return o.play().then(() => null);
  });
}
if (mode === "storm") {
  await wait(3000);
  await page.call(async (secs) => {
    const o = window.__orchestra;
    const length = o.stats().length;
    const end = performance.now() + secs * 1000;
    while (performance.now() < end) {
      o.seek(Math.random() * length);
      await new Promise((r) => setTimeout(r, 300));
    }
  }, seconds);
} else await wait(seconds * 1000);

// ---- 1. the memory dump
const events = [];
const done = new Promise((res) => b.on((m) => {
  if (m.method === "Tracing.dataCollected") events.push(...m.params.value);
  else if (m.method === "Tracing.tracingComplete") res();
}));
await b.send("Tracing.start", { traceConfig: { includedCategories: ["disabled-by-default-memory-infra"], excludedCategories: ["*"], memoryDumpConfig: { triggers: [] } }, transferMode: "ReportEvents" });
await b.send("Tracing.requestMemoryDump", { levelOfDetail: "detailed" });
await b.send("Tracing.end");
await done;
let best = null; // the page's renderer: the process with worker heaps and the most memory
for (const e of events.filter((e) => e.ph === "v" && e.args?.dumps?.allocators)) {
  const al = e.args.dumps.allocators;
  const size = (n) => parseInt(al[n]?.attrs?.size?.value ?? "0", 16);
  const total = Object.keys(al).filter((k) => !k.includes("/") && k !== "tracing").reduce((s, k) => s + size(k), 0);
  if (Object.keys(al).some((k) => k.startsWith("v8/workers")) && (!best || total > best.total)) best = { al, total };
}
const stats = await page.evaluate(`window.__orchestra.stats()`);
console.log(`${stats.notes} notes, ${stats.tracks} tracks, ${mode}: ring ${stats.ringMB.toFixed(0)} MB, main-thread JS heap in use ${stats.heapMB.toFixed(0)} MB`);
if (best) {
  const size = (n) => parseInt(best.al[n]?.attrs?.size?.value ?? "0", 16);
  console.log(`memory by allocator (sizes overlap between levels; webgl and shared_memory are not the page's private bytes):`);
  const rows = Object.keys(best.al).filter((k) => k.split("/").length <= depth && !/0x|__[0-9a-f]{8}|shared_memory\//.test(k))
    .map((k) => [k, size(k)]).filter((r) => r[1] > 2 * 2 ** 20).sort((x, y) => y[1] - x[1]);
  for (const [k, v] of rows.slice(0, 40)) console.log(`  ${(v / 2 ** 20).toFixed(1).padStart(8)} MB  ${k}`);
} else console.log("no memory dump of the page's renderer came back");

// ---- 2. what the main thread allocates
if (mode !== "idle") {
  if (!(await page.evaluate(`window.__orchestra.playing`))) await page.evaluate(`window.__orchestra.play().then(() => null)`);
  await wait(1500);
  await page.send("HeapProfiler.enable");
  await page.send("HeapProfiler.startSampling", { samplingInterval: 4096, includeObjectsCollectedByMajorGC: true, includeObjectsCollectedByMinorGC: true });
  const t0 = Date.now();
  await wait(10_000);
  const { profile } = await page.send("HeapProfiler.stopSampling");
  const secs = (Date.now() - t0) / 1000;
  const fps = await page.evaluate(`window.__orchestra.stats().fps`);
  const rows = new Map();
  const walk = (n) => {
    const name = `${n.callFrame.functionName || "(anonymous)"} ${n.callFrame.url.split("/").pop().split("?")[0]}:${n.callFrame.lineNumber + 1}`;
    if (n.selfSize) rows.set(name, (rows.get(name) ?? 0) + n.selfSize);
    for (const c of n.children ?? []) walk(c);
  };
  walk(profile.head);
  const total = [...rows.values()].reduce((a, v) => a + v, 0);
  console.log(`main thread: ${(total / 2 ** 20).toFixed(1)} MB allocated in ${secs.toFixed(1)} s at ${fps.toFixed(0)} fps = ${(total / secs / fps / 1024).toFixed(1)} KB a frame; by function:`);
  for (const [k, v] of [...rows].sort((a, c) => c[1] - a[1]).slice(0, 15)) console.log(`  ${(v / secs / fps / 1024).toFixed(2).padStart(7)} KB a frame  ${k}`);
}
console.log(page.errors.length ? `console:\n  ${page.errors.join("\n  ")}` : "console: clean");
await b.close();
