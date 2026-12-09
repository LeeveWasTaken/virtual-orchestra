// Does the streamed decode match a decode of the .ogg file, at an offset of 0 samples?
//
//   pnpm dev                                         # in one terminal
//   pnpm decodecheck [--piece the-far-shore] [--unit 0] [--tracks all | id,id,...] [--seeks 6] [--json out.json]
//
// For each track: ffmpeg decodes its .ogg (beside the stream, or in music/out/<piece>/app_export/ogg for a piece of
// the streaming mixer) with libopus to float32 (the reference; written for the moment into
// public/data/_check/, which is git-ignored, and removed again). The page then runs the app's real decode worker
// over the track's packet file (HTTP Range requests, merged packets, pre-skip dropped, silent blocks skipped, the
// end trimmed) and compares every block: once through the whole unit from its start, then from --seeks random
// positions (each a fresh decoder with 50 packets of pre-roll), from the last blocks (across a loop's seam) and
// from the first second (where the pre-roll is cut short). See src/audio/check.ts for what "matches" means.
// Long pieces (over 5 minutes) check three tracks unless --tracks says otherwise: the first, the middle and the last
// of those that play in the unit. A track that is tacet in the unit (every block in its silence bitmap) passes when
// nothing of it is decoded and its reference is silent; there is no signal to measure an SNR on.
import { chromium } from "playwright-core";
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const arg = (name, dflt) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : dflt;
};
const here = dirname(fileURLToPath(import.meta.url));
const base = arg("url", "http://localhost:5174/");
const pieceId = arg("piece", "the-far-shore");
const dataDir = resolve(here, "../public/data");
const piece = JSON.parse(readFileSync(resolve(dataDir, pieceId, "piece.v2.json"), "utf8"));
const unitIndex = Number(arg("unit", "0"));
const unit = piece.units[unitIndex];
if (!unit) throw new Error(`${pieceId} has no unit ${unitIndex} (it has ${piece.units.length})`);
const nb = Math.ceil(unit.frames / 4800);
const long = unit.length > 300;
const want = arg("tracks", long ? "some" : "all");
const ids = piece.tracks.map((t) => t.id);
const playing = ids.filter((id) => (unit.audio.tracks[id].silentBlocks ?? 0) < nb); // not tacet in this unit
const tracks = want === "all" ? ids : want === "some" ? [playing[0], playing[Math.floor(playing.length / 2)], playing[playing.length - 1]] : want.split(",");
const nSeeks = Number(arg("seeks", "6"));
const checkDir = resolve(dataDir, "_check");
mkdirSync(checkDir, { recursive: true });

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || "chrome", headless: true, args: ["--autoplay-policy=no-user-gesture-required"] });
const page = await browser.newPage();
const errors = [];
page.on("console", (m) => (m.type() === "error" || m.type() === "warning") && errors.push(`${m.type()}: ${m.text()}`));
page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
await page.goto(`${base}?piece=${encodeURIComponent(pieceId)}&unit=${unitIndex}`, { waitUntil: "load" });
await page.waitForFunction(() => (document.querySelector(".gate") && !document.querySelector(".gate").hidden) || document.querySelector(".loading.failed"), null, { timeout: 120_000 });

let x = 5150;
const rand = () => (x = (Math.imul(x, 1103515245) + 12345) >>> 0) / 4294967296;
const f = (v, d = 1) => (Number.isFinite(v) ? Number(v).toFixed(d) : String(v));
const results = [];
let bad = 0;
console.log(`${piece.title} (${pieceId}, unit ${unitIndex}: ${unit.title}): ${tracks.length} of ${ids.length} tracks, ${f(unit.length / 60, 1)} min each, ${nb} blocks; reference: ffmpeg -c:a libopus (float32)`);
console.log("track            blocks  sounding  rests(bitmap/level)  worst error      SNR     SNR 1 frame off  left out (peak)  seeks  verdict");
for (const id of tracks) {
  const ti = ids.indexOf(id);
  if (ti < 0) throw new Error(`no track ${id}`);
  // the reference: the track's Ogg file, beside the stream when the exporter put it there (app_export.py, the
  // stress piece) or, for a piece from the streaming mixer, where its exporter keeps them (outside the app's data)
  const file = unit.audio.tracks[id].file;
  const ogg = file ? resolve(dataDir, pieceId, file) : resolve(here, "../../music/out", pieceId, "app_export/ogg", unit.id, `${id}.ogg`);
  if (!existsSync(ogg)) throw new Error(`${id}: no reference at ${ogg} (python music/vo.py export ${pieceId} --app writes it)`);
  const ref = resolve(checkDir, `${id}.f32`);
  try {
    execFileSync("ffmpeg", ["-hide_banner", "-v", "error", "-y", "-c:a", "libopus", "-request_sample_fmt", "flt", "-i", ogg, "-f", "f32le", "-ac", "2", "-ar", "48000", ref]);
    const frames = statSync(ref).size / 8;
    if (frames !== unit.frames) throw new Error(`${id}: ffmpeg decoded ${frames} frames, the unit has ${unit.frames}`);
    const url = `data/_check/${id}.f32`;
    const whole = await page.evaluate(([t, u]) => window.__orchestra.decodeCheck(t, u, 0, -1), [ti, url]);
    // seeks: random blocks, the first second (the pre-roll is cut short), and the last blocks (a loop goes on
    // across its seam into the start; anything else ends there)
    const starts = [3, nb - 6];
    while (starts.length < nSeeks + 2) starts.push(Math.floor(rand() * (nb - 14)));
    const seeks = [];
    for (const from of starts) {
      const count = piece.loop ? 12 : Math.min(12, nb - from);
      seeks.push(await page.evaluate(([t, u, a, c]) => window.__orchestra.decodeCheck(t, u, a, c), [ti, url, from, count]));
    }
    const seekBad = seeks.reduce((s, r) => s + r.violations, 0);
    const lag = Math.max(...Object.values(whole.lagSnrDb));
    const tacet = whole.sounding === 0; // nothing sounds in the reference: no SNR to judge, only that nothing is off
    const pass = whole.violations === 0 && seekBad === 0 && whole.blocks === nb && (tacet || whole.snrDb - lag > 20);
    if (!pass) bad++;
    results.push({ id, whole, seeks, pass, tacet });
    console.log(`${id.padEnd(16)} ${String(whole.blocks).padStart(6)}  ${String(whole.sounding).padStart(8)}  ${`${whole.silentByBitmap}/${whole.silentByLevel}`.padStart(19)}  ` +
      `${f(whole.worstSteps, 3)} of 0.5 step  ${f(whole.snrDb).padStart(5)} dB  ${f(lag).padStart(12)} dB  ${(f(whole.discardedPeakDb) + " dBFS").padStart(15)}  ` +
      `${String(seeks.length - seeks.filter((r) => r.violations).length).padStart(2)}/${seeks.length}  ${pass ? (tacet ? "ok (tacet)" : "ok") : "FAIL"}` +
      `${whole.violations ? ` (${whole.violations} samples off)` : ""}${seekBad ? ` (${seekBad} samples off after seeks)` : ""}`);
  } finally {
    if (existsSync(ref)) rmSync(ref);
  }
}
const all = results.map((r) => r.whole);
const merged = all.reduce((s, r) => s + (r.decoder.packets ?? 0), 0) / Math.max(1, all.reduce((s, r) => s + (r.decoder.decodes ?? 0), 0));
console.log(`${results.length - bad} of ${results.length} tracks match at offset 0: every sample of every sounding block within the packing's half step of the reference ` +
  `(worst ${f(Math.max(...all.map((r) => r.worstSteps)), 3)} step), ${results.reduce((s, r) => s + r.seeks.length, 0)} seeks included; ` +
  `${f(merged, 2)} packets per decode call; ${all.reduce((s, r) => s + (r.decoder.blocksSkipped ?? 0), 0)} silent blocks never decoded; ` +
  `loudest sample left out as a rest: ${f(Math.max(...all.map((r) => r.discardedPeakDb)))} dBFS`);
console.log(errors.length ? `console:\n  ${errors.join("\n  ")}` : "console: clean");
const out = arg("json", "");
if (out) writeFileSync(out, JSON.stringify({ piece: pieceId, tracks: results }, null, 1) + "\n");
rmSync(checkDir, { recursive: true, force: true });
await browser.close();
process.exit(bad || errors.length ? 1 : 0);
