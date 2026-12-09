// The app's library, opened in the shell's own window: does the desktop app start on the library, read it and the
// pieces from the shell's `pieces` protocol, open a piece from it and move on to its next movement?
//
//   pnpm --dir src-tauri library [--release] [--json results/library.json]
//
//   1. the library         the window opens on it (no piece in the address), with every exported piece
//   2. the data            pieces.json and the piece come from the shell's protocol (window.__ORCHESTRA_DATA_ROOT__)
//   3. a piece plays       the last piece of the library (a classic, if there is one) is opened as a click on its
//                          card would; the audio clock moves
//   4. the next movement   for a piece of several units: the second one is opened and plays
//
// Sound is off (volume 0). Without --release the debug build is used with the app's dev server (the one that
// already runs for this checkout, or one of its own).
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { arg, cargo, DEV_PORT, devEnv, flag, freePort, launchShell, shellExe, startVite } from "./lib.mjs";

const release = flag("release");
const results = { date: new Date().toISOString(), build: release ? "release" : "debug", checks: [] };
let failed = 0;
const check = (name, ok, text, data = {}) => {
  results.checks.push({ name, ok, text, ...data });
  if (!ok) failed++;
  console.log(`${ok ? "ok  " : "FAIL"} ${name}: ${text}`);
};

let vite = null;
if (!release) {
  vite = await startVite(await freePort(DEV_PORT));
  await cargo(["build"], devEnv(vite.url));
}
const shell = await launchShell({ exe: shellExe(release), metrics: false });
const page = shell.page;
results.webview = shell.version;
try {
  await page.waitFor(`!!window.__orchestra && window.__orchestra.library.length > 0`, 60_000);
  const start = await page.call(() => {
    const o = window.__orchestra;
    return { root: window.__ORCHESTRA_DATA_ROOT__ ?? null, inLibrary: o.inLibrary, title: document.title, query: location.search,
      pieces: o.library.map((p) => ({ id: p.id, kind: p.kind, units: p.units.length })) };
  });
  console.log(`the shell (${results.build}), WebView2 ${shell.version}; data from ${start.root}`);
  check("the library", start.inLibrary && start.query === "" && start.pieces.length > 0,
    `the window opens on the library ("${start.title}") with ${start.pieces.length} pieces: ${start.pieces.map((p) => `${p.id} (${p.kind}, ${p.units} unit${p.units > 1 ? "s" : ""})`).join(", ")}`,
    { pieces: start.pieces });
  const want = start.pieces.find((p) => p.units > 1) ?? start.pieces[start.pieces.length - 1];
  const played = async (unit) => page.call(async (id, u) => {
    const o = window.__orchestra;
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    o.setVolume(0);
    await o.open(id, u, true);
    for (let i = 0; i < 200 && !(o.playing && o.time > 1.5); i++) await wait(100);
    const p = o.piece;
    const s = o.stats();
    return { id: p?.id, unit: p?.unitIndex, unitTitle: p?.unitTitle, scene: p?.scene ?? null, baseUrl: p?.baseUrl, time: o.time, playing: o.playing,
      inLibrary: o.inLibrary, address: location.search, underruns: s.underruns, tracks: p?.tracks.length };
  }, want.id, unit);
  const a = await played(0);
  check("the data", !!start.root && typeof a.baseUrl === "string" && a.baseUrl.startsWith(start.root),
    `pieces.json and ${want.id} come from ${start.root} (the piece's files: ${a.baseUrl})`, { root: start.root, baseUrl: a.baseUrl });
  check("a piece plays", a.id === want.id && a.playing && a.time > 1.5 && !a.inLibrary,
    `${a.id} opened from the library: ${a.tracks} tracks, the clock at ${Number(a.time).toFixed(1)} s, address ${a.address || "(none)"}, ${a.underruns} stalls`, a);
  if (want.units > 1) {
    const b = await played(1);
    check("the next movement", b.id === want.id && b.unit === 1 && b.playing && b.time > 1.5,
      `unit 2 ("${b.unitTitle}") opened and plays: the clock at ${Number(b.time).toFixed(1)} s, address ${b.address}`, b);
  }
} catch (e) {
  check("the check itself", false, String(e?.stack ?? e));
} finally {
  await shell.close();
  vite?.stop();
}
const out = arg("json", "");
if (out) {
  mkdirSync(dirname(resolve(out)), { recursive: true });
  writeFileSync(out, JSON.stringify(results, null, 1) + "\n");
  console.log(`wrote ${out}`);
}
console.log(failed ? `${failed} FAILED` : "all ok");
process.exit(failed ? 1 : 0);
