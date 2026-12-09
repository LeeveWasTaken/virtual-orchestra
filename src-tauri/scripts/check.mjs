// The engine sidecar, shown working through the shell's own window: every step is a command the front end has
// (engine_ping, engine_run, engine_cancel), called in the page over the DevTools protocol.
//
//   pnpm --dir src-tauri check [--release] [--job-seconds 8] [--json results/sidecar.json]
//
//   1. ping                 a round trip through the engine's stdio
//   2. pieces               `vo pieces` as a job
//   3. two jobs at once     `vo instruments` and `vo pieces`: the short one is back first
//   4. a cancelled job      `vo build lemon-street --app`: progress lines arrive, cancel, and of the processes the
//                           job had started none is left
//   5. a killed engine      the engine process is killed under a running job: the job fails, a new engine
//                           answers, and what the old one had started is gone with it
//   6. the window closes    under a running job: the shell ends, and so does every process of the engine
//
// The build needs Lemon Street's sample libraries (VCSL, iowa_guitar, jrhodes3d, meatbass, big_rusty_drums:
// MUSIC_LIB_* or music/libraries.local.json); it is stopped after --job-seconds, long before it has rendered
// anything it could keep. Without --release the debug
// build is used with a dev server of its own.
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { arg, cargo, DEV_PORT, descendants, devEnv, flag, freePort, launchShell, processes, shellExe, sleep, startVite } from "./lib.mjs";

const release = flag("release");
const jobSeconds = Number(arg("job-seconds", "8"));
const f = (v, d = 0) => Number(v).toFixed(d);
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
  await page.waitFor(`!!window.__TAURI__ && !!window.__engine && document.readyState === "complete"`, 60_000);
  console.log(`the shell (${results.build}), WebView2 ${shell.version}, page ${await page.evaluate("location.origin")}`);
  await page.call(() => {
    const c = (window.__check = { lines: {}, states: [], outcome: {} });
    c.start = (job, args) => {
      c.lines[job] = [];
      const t0 = performance.now();
      c.outcome[job] = window.__engine.run(args, { job, onLine: (l) => c.lines[job].push(l) })
        .then((result) => ({ ok: true, result, ms: performance.now() - t0 }), (error) => ({ ok: false, error, ms: performance.now() - t0 }));
    };
    return window.__TAURI__.event.listen("engine:state", (e) => c.states.push(e.payload)).then(() => null);
  });
  const ping = () => page.evaluate(`window.__engine.ping()`);
  const lines = (job) => page.evaluate(`window.__check.lines[${JSON.stringify(job)}].length`);
  const outcome = (job) => page.evaluate(`window.__check.outcome[${JSON.stringify(job)}]`);
  const settled = (job) => page.evaluate(`Promise.race([window.__check.outcome[${JSON.stringify(job)}], new Promise((r) => setTimeout(() => r(null), 30))])`);
  const info = await page.evaluate(`window.__engine.info()`);
  console.log(`engine: ${info.settings.engine.python} ${info.settings.engine.root}\\music\\vo.py serve; caches ${info.settings.engine.musicCacheDir}, ${info.settings.engine.numbaCacheDir}`);

  // ---- 1. ping
  const first = await ping();
  const times = [];
  for (let i = 0; i < 200; i++) times.push((await ping()).ms);
  times.sort((a, b) => a - b);
  const idle = first.processes;
  check("ping", first.pong && first.running && first.restarts === 0, `pong from pid ${first.pid}; 200 round trips: median ${f(times[100], 2)} ms, p95 ${f(times[190], 2)} ms, max ${f(times[199], 2)} ms; ` +
    `${idle} processes in the engine's job object when idle`, { pid: first.pid, medianMs: times[100], p95Ms: times[190], maxMs: times[199], idleProcesses: idle });

  // ---- 2. pieces
  await page.evaluate(`window.__check.start("pieces", ["pieces"])`);
  const pieces = await outcome("pieces");
  const ids = pieces.ok ? pieces.result.pieces.map((p) => p.id) : [];
  check("pieces", pieces.ok && ids.includes("beethoven-5") && ids.includes("lemon-street"), pieces.ok ? `${ids.join(", ")} in ${f(pieces.ms)} ms` : JSON.stringify(pieces.error), { ids, ms: pieces.ms });

  // ---- 3. two jobs at once
  await page.evaluate(`(window.__check.start("slow", ["instruments"]), window.__check.start("quick", ["pieces"]))`);
  const quick = await outcome("quick");
  const slowStill = (await settled("slow")) === null;
  const slow = await outcome("slow");
  check("two jobs at once", quick.ok && slow.ok && slowStill, `vo pieces back in ${f(quick.ms)} ms while vo instruments still ran (${f(slow.ms)} ms, ${slow.ok ? slow.result.instruments.length : "?"} instruments, ` +
    `${await lines("slow")} progress lines)`, { quickMs: quick.ms, slowMs: slow.ms });

  /** Start `vo build lemon-street --app` and let it run for a while; the processes it has started by then. */
  const startBuild = async (job) => {
    await page.evaluate(`window.__check.start(${JSON.stringify(job)}, ["build", "lemon-street", "--app"])`);
    const t0 = Date.now();
    while (Date.now() - t0 < jobSeconds * 1000) {
      if ((await settled(job)) !== null) break;
      await sleep(250);
    }
    const early = await settled(job);
    if (early !== null) return { early, tree: [], n: await lines(job) };
    const enginePid = (await ping()).pid;
    const all = await processes();
    const last = await page.evaluate(`window.__check.lines[${JSON.stringify(job)}].filter((l) => l.startsWith(">>>")).pop() ?? ""`);
    return { early: null, enginePid, engine: all.find((p) => p.pid === enginePid), tree: descendants(all, enginePid).filter((p) => !/^conhost/i.test(p.name)), n: await lines(job), last, status: await ping() };
  };
  const names = (tree) => Object.entries(tree.reduce((m, p) => ((m[p.name] = (m[p.name] ?? 0) + 1), m), {})).map(([k, v]) => `${v} ${k}`).join(", ");
  const survivors = async (tree) => {
    const all = await processes();
    return tree.filter((t) => all.some((p) => p.pid === t.pid && p.name === t.name));
  };
  const gone = async (tree, seconds = 15) => {
    const t0 = Date.now();
    let left = tree;
    while (Date.now() - t0 < seconds * 1000) {
      left = await survivors(tree);
      if (!left.length) break;
      await sleep(200);
    }
    return { left, ms: Date.now() - t0 };
  };
  const early = (b) => `the build ended by itself after ${f(b.early.ms)} ms (${b.early.ok ? `ok=${b.early.result.ok}` : JSON.stringify(b.early.error)}): are the sample libraries there?`;

  // ---- 4. a cancelled job
  {
    const b = await startBuild("build");
    if (b.early) check("a cancelled job", false, early(b));
    else {
      const sample = await page.evaluate(`window.__check.lines.build.filter((l) => l.trim()).slice(0, 3)`);
      const t0 = Date.now();
      const sent = await page.evaluate(`window.__engine.cancel("build")`);
      const replyMs = Date.now() - t0;
      const out = await outcome("build");
      const rejectMs = Date.now() - t0;
      const { left, ms } = await gone(b.tree);
      const after = await ping();
      check("a cancelled job", sent === true && !out.ok && out.error.code === -32800 && !left.length && after.pid === b.enginePid && after.processes === idle && !after.jobs.length,
        `${b.n} progress lines in ${jobSeconds} s (first: ${JSON.stringify(sample[0] ?? "")}, last step: ${JSON.stringify(b.last)}); the job had ${b.tree.length} processes (${names(b.tree)}; ${b.status.processes} in the job object); ` +
        `cancel answered in ${replyMs} ms, the job's promise rejected with ${out.ok ? "nothing" : `${out.error.code} "${out.error.message}"`} after ${rejectMs} ms; ` +
        `${left.length} of its processes left (looked for ${ms} ms), ${after.processes} in the job object, the engine is still pid ${after.pid}`,
        { progressLines: b.n, firstLine: sample[0], lastStep: b.last, jobProcesses: b.tree.length, jobProcessNames: names(b.tree), cancelReplyMs: replyMs, rejectMs, left: left.length, processesAfter: after.processes });
    }
  }

  // ---- 5. a killed engine
  {
    const b = await startBuild("doomed");
    if (b.early) check("a killed engine", false, early(b));
    else {
      const statesBefore = await page.evaluate(`window.__check.states.length`);
      const t0 = Date.now();
      execFileSync("taskkill", ["/F", "/PID", String(b.enginePid)], { stdio: "ignore" }); // the server only, not its tree
      const out = await outcome("doomed");
      const failMs = Date.now() - t0;
      await page.waitFor(`window.__check.states.slice(${statesBefore}).some((s) => s.state === "running")`, 20_000);
      const restartMs = Date.now() - t0;
      const states = await page.evaluate(`window.__check.states.slice(${statesBefore})`);
      const after = await ping();
      const { left, ms } = await gone([b.engine, ...b.tree].filter(Boolean));
      await page.evaluate(`window.__check.start("after", ["pieces"])`);
      const again = await outcome("after");
      check("a killed engine", !out.ok && out.error.code === -32000 && after.pid !== b.enginePid && after.restarts === 1 && after.processes === idle && !left.length && again.ok,
        `killed pid ${b.enginePid} under a build with ${b.tree.length} processes (${names(b.tree)}); the job's promise rejected with ${out.ok ? "nothing" : `${out.error.code} "${out.error.message}"`} after ${failMs} ms; ` +
        `events: ${states.map((s) => s.state).join(", ")}; a new engine (pid ${after.pid}, restarts ${after.restarts}) was running ${restartMs} ms after the kill and answered ping in ${f(after.ms, 2)} ms and vo pieces in ${f(again.ms)} ms; ` +
        `${left.length} of the old engine's processes left (looked for ${ms} ms), ${after.processes} in the new job object`,
        { killedPid: b.enginePid, newPid: after.pid, jobProcesses: b.tree.length, failMs, restartMs, states: states.map((s) => s.state), left: left.length });
    }
  }

  // ---- 6. the window closes under a running job
  {
    const b = await startBuild("last");
    if (b.early) check("the window closes", false, early(b));
    else {
      const t0 = Date.now();
      const code = await shell.closeWindow();
      const exitMs = Date.now() - t0;
      const { left, ms } = await gone([b.engine, ...b.tree].filter(Boolean));
      check("the window closes", code === 0 && !left.length,
        `closed under a build with ${b.tree.length} processes (${names(b.tree)}): the shell ended with code ${code} after ${exitMs} ms; ${left.length} processes of the engine left (looked for ${ms} ms)`,
        { jobProcesses: b.tree.length, exitCode: code, exitMs, left: left.length });
    }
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
