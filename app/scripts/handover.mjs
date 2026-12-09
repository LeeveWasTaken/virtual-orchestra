// The hand-over from one movement to the next, measured in an installed Chrome.
//
//   pnpm dev                                   # in one terminal
//   pnpm handover [--piece beethoven-5] [--url http://localhost:5174/]
//
// Plays the end of the piece's first unit four times and lets the app carry on into the second:
//   1. as the piece is written (a silence between movements that do not follow attacca);
//   2. with attacca forced: the second unit must start at exactly the audio-context frame after the first one's last;
//   3. with nothing prepared before the end, as when the tab was in the background: the fallback (the next unit
//      is loaded when the first has ended, and started then);
//   4. with attacca forced while the page gets no animation frames and says it is hidden (a minimised window): the
//      app's timer must keep the hand-over going, to the same frame.
// It reports the frames the mixers gave (the first unit's `ended` anchor, the second unit's first playing anchor),
// what the views did (unit, title, address), the longest frame while the next unit was built, and every count that
// would be a glitch. Audio is muted (volume 0); the clock runs.
import { launch } from "./cdp.mjs";

const arg = (name, dflt) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : dflt;
};
const base = arg("url", "http://localhost:5174/");
const pieceId = arg("piece", "beethoven-5");
const f = (v, d = 1) => Number(v).toFixed(d);
const ok = (b) => (b ? "ok" : "FAIL");

const browser = await launch({});
const page = browser.page;
await page.goto(`${base}?piece=${encodeURIComponent(pieceId)}`);
await page.waitFor(`(document.querySelector(".gate") && !document.querySelector(".gate").hidden) || !!document.querySelector(".loading.failed")`);
const info = await page.call(() => {
  const o = window.__orchestra;
  o.setVolume(0);
  return { title: o.piece.title, units: o.piece.unitList, loop: o.piece.loop, sr: o.piece.sampleRate, gap: o.handover.gap, arm: o.handover.arm, preload: o.handover.preload };
});
if (info.units.length < 2 || info.loop) {
  console.log(`${info.title} has ${info.units.length} unit(s)${info.loop ? " and loops" : ""}: nothing to hand over`);
  await browser.close();
  process.exit(1);
}
console.log(`${info.title}: ${info.units.map((u) => `${u.title} (${f(u.length / 60, 1)} min${u.attaccaNext ? ", attacca" : ""})`).join(", ")}`);
console.log(`timing: the next unit is loaded ${info.preload} s before the end, scheduled ${info.arm} s before it, ${info.gap} s of silence between units that do not follow attacca`);

let fail = 0;
const cases = [
  ["as written", null, 24],
  ["attacca forced", true, 24],
  ["nothing prepared before the end", null, 3],
  ["attacca forced, the page hidden (no frames)", true, 24, true],
];
for (const [label, attacca, before, hidden = false] of cases) {
  const r = await page.call(async (id, att, bef, hide) => {
    const o = window.__orchestra;
    const wait = (ms) => new Promise((res) => setTimeout(res, ms));
    await o.open(id, 0, true);
    while (!(o.ready && o.playing && o.piece.unitIndex === 0)) await wait(50);
    await wait(600);
    o.handover.attacca = att;
    const preload = o.handover.preload;
    if (bef < 10) o.handover.preload = -1; // (never "20 s before the end": only the ended unit asks for its successor)
    const length = o.piece.length;
    const n0 = o.handovers.length;
    const t0 = performance.now();
    o.seek(length - bef);
    o.resetStats();
    // a hidden page: no animation frame is delivered until the hand-over is over
    const raf = window.requestAnimationFrame;
    const held = [];
    if (hide) {
      await wait(1000);
      Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
      window.requestAnimationFrame = (cb) => (held.push(cb), 0);
      await wait(100);
      o.resetStats(); // from here on every frame counted is one too many
    }
    while (o.handovers.length === n0 && performance.now() - t0 < 60000) await wait(20);
    const waited = (performance.now() - t0) / 1000;
    const framesWhileHidden = hide ? o.stats().frames : 0;
    if (hide) {
      await wait(1500); // (unit 2 plays on unseen for a moment)
      delete document.hidden;
      window.requestAnimationFrame = raf;
      for (const cb of held.splice(0)) raf(cb);
    }
    const atSwitch = o.stats();
    const log = o.handovers.length > n0 ? o.handovers[o.handovers.length - 1] : null;
    await wait(o.handover.gap * 1000 + 2500);
    const s = o.stats();
    o.handover.attacca = null;
    o.handover.preload = preload;
    return {
      log, unit: o.piece.unitIndex, title: o.piece.unitTitle, search: location.search, docTitle: document.title, playing: o.playing, time: o.time,
      startFrame: s.startFrame, armedFrame: s.armedFrame, frameMaxMs: s.frameMaxMs, fps: s.fps, drift: s.driftP95AbsMs, tickWorst: s.tickWorstFrames, tickChecks: s.tickChecks,
      underruns: s.underruns, hardCuts: s.hardCuts, misses: s.ringMisses, stalls: s.stalls, switchFrameMax: atSwitch.frameMaxMs, waited, framesWhileHidden,
      header: document.querySelector(".session:not(.waiting) .chap-title")?.textContent ?? "", sessions: document.querySelectorAll(".session").length,
    };
  }, pieceId, attacca, before, hidden);
  console.log(`\n${label}: seek to ${before} s before the end of ${info.units[0].title}`);
  if (!r.log) {
    console.log("  no hand-over within 60 s: FAIL");
    fail++;
    continue;
  }
  const late = r.log.startFrame === null;
  const delta = late ? null : r.startFrame - r.log.endFrame;
  const expect = r.log.attacca ? 0 : Math.round(info.gap * info.sr);
  console.log(`  views: unit ${r.unit + 1} "${r.title}", header "${r.header}", address ${r.search}, title "${r.docTitle}" (${ok(r.unit === 1 && r.search.includes("unit=1") && r.header === r.title)}); ${r.sessions} unit layer(s) on the page (${ok(r.sessions === 1)})`);
  if (late) {
    console.log(`  not scheduled: the next unit was loaded when the first had ended and started then, ${f((r.waited - before) * 1000, 0)} ms after the last frame was heard (the seek's own wait included); it plays (${ok(r.playing && r.time > 0.5)}), ${f(r.time, 2)} s in`);
    if (!(r.playing && r.time > 0.5)) fail++;
  } else {
    console.log(`  audio: unit 1's last frame is context frame ${r.log.endFrame - 1}; unit 2 was scheduled at ${r.log.startFrame} and its mixer started at ${r.startFrame}: ` +
      `${delta} frames after the end (${f((delta / info.sr) * 1000, 3)} ms; expected ${expect}: ${ok(delta === expect && r.startFrame === r.log.startFrame)})`);
    console.log(`  it plays on (${ok(r.playing && r.time > 1)}), ${f(r.time, 2)} s into unit 2`);
    if (!(delta === expect && r.startFrame === r.log.startFrame && r.playing && r.time > 1)) fail++;
  }
  if (hidden) console.log(`  the page drew ${r.framesWhileHidden} frames while it was hidden, to the hand-over (${ok(r.framesWhileHidden === 0)}: none; the app's timer did it)`);
  console.log(`  building the next unit's views took ${f(r.log.prepareMs, 1)} ms of one frame while unit 1 played; the frame that changed the views ${f(r.log.switchMs, 1)} ms; longest frame in the whole passage ${f(Math.max(r.frameMaxMs, r.switchFrameMax), 1)} ms`);
  const glitches = r.underruns + r.hardCuts + r.misses + r.tickWorst;
  console.log(`  unit 2 so far: drift p95 ${f(r.drift, 2)} ms, position mapping ${r.tickChecks} checks, worst ${r.tickWorst} frames; stalls while playing ${r.underruns}, cuts ${r.hardCuts}, blocks missed ${r.misses} (${ok(glitches === 0)})`);
  if (glitches || r.unit !== 1 || r.sessions !== 1) fail++;
}
console.log(page.errors.length ? `\nconsole:\n  ${page.errors.join("\n  ")}` : "\nconsole: clean");
await browser.close();
process.exit(fail ? 1 : 0);
