// The `pieces` protocol's throughput, measured the way the app uses it: fetch + Range from a worker of the page,
// for several numbers of protocol threads (VO_PROTOCOL_THREADS: 0 answers on the window's own thread).
//
//   pnpm --dir src-tauri ranges [--release] [--threads 0,1,2,4,8] [--json results/ranges.json]
//
// Per setting, once the app has loaded and sits idle: the largest packet file whole (5 times); 600 ranges of 30 KB
// one after the other (the app's request size); 60 rounds of 30 ranges at once at random offsets (what a seek asks
// for). Every answer's status, Content-Range and bytes are compared with the whole file.
import { mkdirSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { appDir, arg, cargo, DEV_PORT, devEnv, flag, freePort, launchShell, shellExe, sleep, startVite } from "./lib.mjs";

const release = flag("release");
const settings = arg("threads", "0,1,2,4,8").split(",").map(Number);
const f = (v, d = 0) => Number(v).toFixed(d);

// the largest packet file of any piece
let file = { size: 0 };
const data = join(appDir, "public", "data");
const walk = (dir, rel) => {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    if (e.isDirectory()) walk(join(dir, e.name), `${rel}${e.name}/`);
    else if (e.name.endsWith(".packets")) {
      const size = statSync(join(dir, e.name)).size;
      if (size > file.size) file = { size, path: `${rel}${e.name}` };
    }
  }
};
walk(data, "");
if (!file.path) throw new Error(`no .packets file under ${data}`);

// runs in a worker of the page (the app's own requests come from its decode worker)
const bench = async (url) => {
  const pct = (v, p) => [...v].sort((a, b) => a - b)[Math.min(v.length - 1, Math.ceil((p / 100) * v.length) - 1)];
  let x = 20261206;
  const rand = () => (x = (Math.imul(x, 1103515245) + 12345) >>> 0) / 4294967296;
  let whole = null;
  let status = 0;
  const wholeMs = [];
  for (let i = 0; i < 5; i++) {
    const t = performance.now();
    const res = await fetch(url);
    whole = new Uint8Array(await res.arrayBuffer());
    wholeMs.push(performance.now() - t);
    status = res.status;
  }
  const SIZE = 30 * 1024;
  let mismatches = 0;
  const range = async (a) => {
    const b = Math.min(whole.length, a + SIZE) - 1;
    const t = performance.now();
    const r = await fetch(url, { headers: { Range: `bytes=${a}-${b}` } });
    const got = new Uint8Array(await r.arrayBuffer());
    const ms = performance.now() - t;
    let ok = r.status === 206 && got.length === b - a + 1 && r.headers.get("Content-Range") === `bytes ${a}-${b}/${whole.length}`;
    for (let i = 0; ok && i < got.length; i++) ok = got[i] === whole[a + i];
    if (!ok) mismatches++;
    return ms;
  };
  for (let i = 0; i < 20; i++) await range(i * SIZE); // warm
  const seq = [];
  let t0 = performance.now();
  for (let i = 0; i < 600; i++) seq.push(await range((i * SIZE) % Math.max(1, whole.length - SIZE)));
  const seqMs = performance.now() - t0;
  const rounds = [];
  for (let k = 0; k < 60; k++) {
    t0 = performance.now();
    await Promise.all(Array.from({ length: 30 }, () => range(Math.floor(rand() * Math.max(1, whole.length - SIZE)))));
    rounds.push(performance.now() - t0);
  }
  const mb = whole.length / 2 ** 20;
  return { status, wholeMBps: mb / (pct(wholeMs, 50) / 1000), wholeMsP50: pct(wholeMs, 50), wholeMsMax: Math.max(...wholeMs), seqPerSec: 600 / (seqMs / 1000), seqMBps: (600 * SIZE) / 2 ** 20 / (seqMs / 1000),
    seqP50Ms: pct(seq, 50), seqP95Ms: pct(seq, 95), seqMaxMs: Math.max(...seq), seekP50Ms: pct(rounds, 50), seekP95Ms: pct(rounds, 95), seekMaxMs: Math.max(...rounds), mismatches };
};

let vite = null;
if (!release) {
  vite = await startVite(await freePort(DEV_PORT));
  await cargo(["build"], devEnv(vite.url));
}
const results = { date: new Date().toISOString(), build: release ? "release" : "debug", file: file.path, bytes: file.size, runs: [] };
console.log(`${file.path}, ${f(file.size / 2 ** 20, 1)} MB, ${results.build} build`);
for (const threads of settings) {
  const shell = await launchShell({ exe: shellExe(release), env: { VO_PROTOCOL_THREADS: String(threads) }, metrics: false });
  try {
    await shell.page.waitFor(`(document.querySelector(".gate") && !document.querySelector(".gate").hidden) || !!document.querySelector(".error")`, 60_000);
    await sleep(1500); // the app has loaded its piece and now does nothing
    const r = await shell.page.call((code, path) => new Promise((done, fail) => {
      const source = `onmessage = async (e) => { try { postMessage({ result: await (${code})(e.data) }); } catch (err) { postMessage({ error: String(err) }); } };`;
      const worker = new Worker(URL.createObjectURL(new Blob([source], { type: "text/javascript" })));
      worker.onmessage = (e) => {
        worker.terminate();
        if (e.data.error) fail(new Error(e.data.error));
        else done(e.data.result);
      };
      worker.onerror = (e) => fail(new Error(e.message));
      worker.postMessage(new URL(path, window.__ORCHESTRA_DATA_ROOT__).href);
    }), String(bench), file.path);
    results.runs.push({ threads, ...r });
    console.log(`${threads} thread${threads === 1 ? " " : "s"}: whole file ${f(r.wholeMBps)} MB/s (median of 5: ${f(r.wholeMsP50)} ms, max ${f(r.wholeMsMax)}); 30 KB ranges one after the other ${f(r.seqPerSec)} per second ` +
      `(p50 ${f(r.seqP50Ms, 2)}, p95 ${f(r.seqP95Ms, 2)}, max ${f(r.seqMaxMs, 1)} ms); 30 at once: p50 ${f(r.seekP50Ms, 1)}, p95 ${f(r.seekP95Ms, 1)}, max ${f(r.seekMaxMs, 1)} ms; wrong answers ${r.mismatches}`);
  } finally {
    await shell.close();
  }
}
vite?.stop();
const out = arg("json", "");
if (out) {
  mkdirSync(dirname(resolve(out)), { recursive: true });
  writeFileSync(out, JSON.stringify(results, null, 1) + "\n");
  console.log(`wrote ${out}`);
}
process.exit(results.runs.some((r) => r.mismatches) ? 1 : 0);
