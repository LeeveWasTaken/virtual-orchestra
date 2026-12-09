// Screenshots of Lemon Street in the app, in an installed Chrome, headless (the app's own `pnpm shots` has fixed
// sets and no place for a new piece yet). Uses playwright-core from app/node_modules.
//
//   pnpm --dir app dev --port 5184                                   # the worktree's own dev server
//   node music/pieces/lemon-street/shots.mjs --url http://localhost:5184/
//
// Writes screenshots/<name>.png next to this file. Like app/scripts/capture.mjs it seeks a little before each moment
// and lets the music play into it (volume 0), so the stage is live in the picture.
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(resolve(here, "../../../app/package.json"));
const { chromium } = require("playwright-core");

const arg = (name, dflt) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : dflt;
};
const url = arg("url", "http://localhost:5174/");
const out = resolve(here, "screenshots");
const [W, H] = arg("size", "1920x1080").split("x").map(Number);

// name, time (s), what it shows, note-view zoom (s)
const MOMENTS = [
  ["01-intro", 9.5, "0:09, the intro: the guitar alone, the vibraphone's first bars ringing above it", 16],
  ["02-last-head", 163.4, "2:43, the last head in G: the whole band, tenor and vibraphone an octave apart, sticks", 16],
  ["03-two-minutes", 118.0, "1:58, the saxophone solo; the note view at its widest (two minutes): both solos, the break, the last head", 120],
  ["04-the-tune", 26.3, "0:26, the tune's first statement (bar 10): the banner with its notes, the chord, the gold band on the tenor's lane", 16],
  ["05-the-lift", 150.4, "2:30, the last head (bar 77): the tune's fourth statement on tenor and vibraphone, G major marked as the lift, the chords of the head in G", 32],
];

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

await page.goto(`${url}?piece=lemon-street`, { waitUntil: "load" });
await page.waitForFunction(() => document.querySelector(".gate") && !document.querySelector(".gate").hidden, null, { timeout: 120_000 });
await page.evaluate(() => {
  window.__orchestra.setVolume(0);
  return window.__orchestra.play();
});
await page.waitForTimeout(1500);
for (const [name, t, what, zoom] of MOMENTS) {
  await page.evaluate(([tt, z]) => {
    window.__orchestra.setZoom(z);
    window.__orchestra.seek(Math.max(0, tt - 2.2));
  }, [t, zoom]);
  await page.waitForFunction((tt) => window.__orchestra.time >= tt && window.__orchestra.time < tt + 1, t, { timeout: 30_000, polling: "raf" });
  const at = await page.evaluate(() => window.__orchestra.time);
  await page.screenshot({ path: `${out}/${name}.png` });
  console.log(`${name}.png  t=${at.toFixed(2)} s  ${what}`);
}
const stats = await page.evaluate(() => window.__orchestra.stats?.());
if (stats) console.log(`app stats: ${JSON.stringify(stats).slice(0, 400)}`);
console.log(errors.length ? `console: ${errors.length} errors or warnings\n  ${errors.slice(0, 8).join("\n  ")}` : "console: clean");
await browser.close();
