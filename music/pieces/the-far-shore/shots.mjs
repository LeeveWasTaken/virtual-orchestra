// Screenshots of The Far Shore in the app, in an installed Chrome, headless (the app's own `pnpm shots` has fixed
// sets and no place for a new piece yet; this is Lemon Street's shots.mjs with this piece's moments). Uses
// playwright-core from app/node_modules.
//
//   pnpm --dir app dev                                               # the dev server (port 5174)
//   node music/pieces/the-far-shore/shots.mjs [--url http://localhost:5174/]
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
  ["01-dawn", 20.5, "0:20, Dawn (bar 5): the flute answers the horn's call over the E major chord; basses, cellos and a line of violins", 16],
  ["02-first-light", 45.0, "0:45, First Light (bar 11): the theme's first statement, the solo cello in front of the orchestra", 16],
  ["03-under-sail", 148.0, "2:28, Under Sail (bar 51): the theme as a gigue in F major, 6/8; the third statement", 16],
  ["04-the-storm", 187.9, "3:08, The Storm (bar 86): the hammer blows, the augmented sixth over A; D minor", 16],
  ["05-stillness", 218.5, "3:38, Stillness (bar 96): the solo violin over the choir, B-flat major", 32],
  ["06-landfall", 318.6, "5:19, Landfall (bar 119): the summit, the whole orchestra and the choir", 16],
  ["07-the-whole-landfall", 322.0, "5:22, the note view at its widest (two minutes): the turn, the landfall and the coda", 120],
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

await page.goto(`${url}?piece=the-far-shore`, { waitUntil: "load" });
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
