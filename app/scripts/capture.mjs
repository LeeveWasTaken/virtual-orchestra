// Screenshots of the visualizer at the moments that matter, in a real (installed) Chrome, headless.
//
//   pnpm dev                                  # in one terminal (or: pnpm build && pnpm preview)
//   pnpm shots [--url http://localhost:5174] [--out ../docs/screenshots] [--size 1920x1080] [--only name,name]
//   pnpm shots --set beethoven-5              # one set: library, beethoven-5, rooms, stress-30
//
// Without --set it takes every set whose piece is in the library (the synthetic stress piece only when asked).
// For each moment it seeks a little earlier and lets the music play into it, so particles, glows and the leitmotif
// banner are live in the picture. Audio is muted (volume 0); the audio clock still runs. Prints the frame rate
// and drift the app measured meanwhile (headless Chrome may render WebGL in software: those frame rates are not
// representative; measure FPS in a visible browser with the Perf panel).
import { chromium } from "playwright-core";
import { mkdirSync } from "node:fs";
import { resolve } from "node:path";

const arg = (name, dflt) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : dflt;
};
const url = arg("url", "http://localhost:5174/");
const out = resolve(arg("out", "../docs/screenshots"));
const [W, H] = arg("size", "1920x1080").split("x").map(Number);
const only = arg("only", "");
const want = arg("set", arg("piece", ""));

// A moment: name, time (s), what it shows, note-view zoom (s), and optionally {unit, scene, size, menu}
//   unit: the movement; scene: a room other than the piece's own (?scene=); size: [w, h]; menu: the chapter menu open
const SETS = {
  // the synthetic stress piece: streamed, 30 tracks, tempo and metre changing (pnpm stress)
  "stress-30": { piece: "stress-30", moments: [
    ["08-stress-30-tracks", 1000.5, "16:40 of 30 minutes, 30 tracks streamed: a section in 2/4 that speeds up", 16],
    ["09-stress-two-minutes", 1322.0, "22:02, the note view at its widest for a long piece: two minutes", 120],
  ] },
  // Beethoven, Symphony No. 5 (python music/vo.py build beethoven-5 --app): it opens in the Concert Hall
  "beethoven-5": { piece: "beethoven-5", moments: [
    ["10-beethoven-5-motto", 5.6, "I, bar 5, in the Concert Hall: the second hold of the motto, strings and clarinets", 16],
    ["11-beethoven-5-tutti", 291.0, "I, letter R (4:51): the loudest stretch of the movement, all twelve parts", 16],
    ["12-beethoven-5-two-minutes", 150.0, "I, the end of the repeated exposition into the development: two minutes in the note view", 120],
    ["13-beethoven-5-andante", 152.6, "II. Andante con moto, letter B: the chapter menu open on the movements", 32, { unit: 1, menu: true }],
    ["14-beethoven-5-narrow", 291.0, "the same tutti in a window of 900 x 620: the long title takes two lines", 16, { size: [900, 620] }],
  ] },
  // one orchestra, three rooms: The Far Shore (python music/vo.py build the-far-shore --app) moved out of its
  // Concert Hall, at the summit of the landfall (5:19), the whole orchestra and the choir playing
  rooms: { piece: "the-far-shore", moments: [
    ["17-the-far-shore-in-the-nave", 318.6, "The Far Shore in the Drowned Nave (?scene=nave): the summit of the landfall", 16, { scene: "nave" }],
    ["18-the-far-shore-in-the-studio", 318.6, "The Far Shore in the studio (?scene=studio): the same moment", 16, { scene: "studio" }],
  ] },
};

mkdirSync(out, { recursive: true });
const browser = await chromium.launch({
  channel: process.env.PW_CHANNEL || "chrome",
  headless: true,
  args: ["--autoplay-policy=no-user-gesture-required", "--enable-gpu", "--ignore-gpu-blocklist", "--use-angle=default"],
});
const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
const errors = [];
page.on("console", (m) => {
  if (m.type() === "error" || m.type() === "warning") errors.push(`${m.type()}: ${m.text()}`);
});
page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
const wanted = (name) => !only || only.split(",").includes(name);
const shot = async (name, what) => {
  await page.screenshot({ path: `${out}/${name}.png` });
  console.log(`${name}.png  ${what}`);
};

// ---- the library: the app without an address
await page.goto(url, { waitUntil: "load" });
await page.waitForSelector(".library:not([hidden]) .card, .library:not([hidden]) .lib-empty, .loading.failed", { timeout: 60_000 });
const library = await page.evaluate(() => (window.__orchestra?.library ?? []).map((p) => p.id));
console.log(`library: ${library.join(", ") || "empty"}`);
if (!want || want === "library") {
  await document_fonts(page);
  if (wanted("15-library")) await shot("15-library", `the library: ${library.length} pieces as cards, the filters All / Originals / Classics / Mine`);
  if (wanted("16-library-on-stage") && library.includes("beethoven-5")) {
    // a click on a movement starts the piece there; the library then opens over the stage, music playing
    await page.click('.card[data-piece="beethoven-5"] .unit >> nth=0');
    await page.waitForFunction(() => window.__orchestra.ready && window.__orchestra.playing && window.__orchestra.time > 0.2, null, { timeout: 60_000 });
    await page.evaluate(() => {
      window.__orchestra.setVolume(0);
      window.__orchestra.seek(288);
    });
    await page.waitForFunction(() => window.__orchestra.time >= 290.5 && window.__orchestra.time < 292, null, { timeout: 30_000, polling: "raf" });
    await page.keyboard.press("KeyL");
    await page.click('.lib-filter[data-filter="classic"]');
    await page.waitForTimeout(400);
    await shot("16-library-on-stage", "the library over the stage while Beethoven plays: the Classics, the piece on stage marked, the way back to it");
  }
}

async function document_fonts(p) {
  await p.evaluate(() => document.fonts.ready);
  await p.waitForTimeout(300);
}

// ---- pieces
for (const [id, set] of Object.entries(SETS)) {
  if (want ? want !== id : id === "stress-30") continue;
  if (!library.includes(set.piece)) {
    console.log(`${id}: ${set.piece} is not in the library, skipped`);
    continue;
  }
  let opened = "";
  for (const [name, t, what, zoom, opt = {}] of set.moments) {
    if (!wanted(name)) continue;
    const [w, h] = opt.size ?? [W, H];
    await page.setViewportSize({ width: w, height: h });
    const address = `?piece=${encodeURIComponent(set.piece)}${opt.unit ? `&unit=${opt.unit}` : ""}${opt.scene ? `&scene=${opt.scene}` : ""}`;
    if (address !== opened) {
      opened = address;
      await page.goto(`${url}${address}`, { waitUntil: "load" });
      await page.waitForFunction(() => document.querySelector(".gate") && !document.querySelector(".gate").hidden, null, { timeout: 120_000 });
      await page.evaluate(() => {
        window.__orchestra.setVolume(0);
        return window.__orchestra.play();
      });
      await page.waitForTimeout(1500);
    }
    await page.evaluate(([tt, z]) => {
      window.__orchestra.setZoom(z);
      window.__orchestra.seek(Math.max(0, tt - 2.2));
    }, [t, zoom]);
    if (opt.menu) await page.click(".chap-now");
    await page.waitForFunction((tt) => window.__orchestra.time >= tt && window.__orchestra.time < tt + 1, t, { timeout: 30_000, polling: "raf" });
    const at = await page.evaluate(() => window.__orchestra.time);
    await shot(name, `t=${at.toFixed(2)} s  ${what}`);
    if (opt.menu) await page.keyboard.press("Escape");
  }
}
const stats = await page.evaluate(() => window.__orchestra.stats());
if (stats) {
  console.log(`renderer ${stats.renderer}; drift |mean| ${stats.driftMeanAbsMs.toFixed(2)} ms, p95 ${stats.driftP95AbsMs.toFixed(2)} ms, max ${stats.driftMaxAbsMs.toFixed(2)} ms; mapping checks ${stats.tickChecks} (worst ${stats.tickWorstFrames} frames); headless fps ${stats.fps.toFixed(1)}`);
  console.log(`audio: ${stats.hardSeeks} seeks decoded, ${stats.softSeeks} served from the ring, ${stats.underruns} stalls while playing, ${stats.hardCuts} cuts, ring ${stats.ringMB.toFixed(0)} MB`);
}
console.log(errors.length ? `console:\n  ${errors.join("\n  ")}` : "console: clean");
await browser.close();
