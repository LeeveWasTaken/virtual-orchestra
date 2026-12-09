// Shared by the shell's scripts: a free port, the app's dev server, cargo, and the shell's window driven over the
// DevTools protocol (WebView2 opens a debugging port when WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS asks for one).
// Node only, no packages.
import { execFile, execFileSync, spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const shellDir = resolve(dirname(fileURLToPath(import.meta.url)), "..");
export const repo = resolve(shellDir, "..");
export const appDir = join(repo, "app");
export const DEV_PORT = 5174; // the app's own dev server (app/vite.config.ts) and tauri.conf.json's devUrl

export const arg = (name, dflt) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 && i + 1 < process.argv.length ? process.argv[i + 1] : dflt;
};
export const flag = (name) => process.argv.includes(`--${name}`);
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const exeName = (name) => (process.platform === "win32" ? `${name}.exe` : name);
export const shellExe = (release) => join(shellDir, "target", release ? "release" : "debug", exeName("virtual-orchestra"));

function listens(port, host) {
  return new Promise((done) => {
    const s = createServer();
    s.once("error", (e) => done(e.code !== "EADDRINUSE" && e.code !== "EACCES")); // no such address family: free
    s.listen(port, host, () => s.close(() => done(true)));
  });
}

/** The first port from `from` on that nothing listens to, on IPv4 or IPv6 (Vite binds "localhost"). */
export async function freePort(from) {
  for (let p = from; p < from + 200; p++) if ((await listens(p, "127.0.0.1")) && (await listens(p, "::1"))) return p;
  throw new Error(`no free port from ${from}`);
}

const children = new Set();
process.on("exit", () => {
  for (const c of children) killTree(c);
});
for (const sig of ["SIGINT", "SIGTERM"]) {
  process.on(sig, () => {
    console.error(`interrupted (${sig})`); // never end a measurement without saying why
    process.exit(130);
  });
}

export function killTree(child) {
  children.delete(child);
  if (child.exitCode !== null || child.pid === undefined) return;
  try {
    if (process.platform === "win32") execFileSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
    else child.kill("SIGKILL");
  } catch { /* already gone */ }
}

/** Run a command to its end, its output passed through. */
export function run(cmd, args, options = {}) {
  return new Promise((done, fail) => {
    const c = spawn(cmd, args, { stdio: "inherit", ...options });
    children.add(c);
    c.on("error", fail);
    c.on("exit", (code) => {
      children.delete(c);
      if (code === 0) done();
      else fail(new Error(`${cmd} ${args.join(" ")} ended with ${code}`));
    });
  });
}

/** The app's Vite dev server on `port` (its own port is 5174; another checkout may hold that). Vite starts only one
 *  dev server per project folder: when one already runs for THIS checkout (`pnpm --dir app dev` in another
 *  terminal), Vite says so and names its address, and that server is used instead (and left running at the end). */
export async function startVite(port) {
  const bin = join(appDir, "node_modules", "vite", "bin", "vite.js");
  if (!existsSync(bin)) throw new Error("the app's packages are missing: pnpm --dir app install");
  const child = spawn(process.execPath, [bin, "--port", String(port), "--strictPort"], { cwd: appDir, stdio: ["ignore", "ignore", "pipe"] });
  children.add(child);
  let said = "";
  child.stderr.on("data", (d) => (said += d));
  const url = `http://localhost:${port}/`;
  for (let i = 0; i < 300; i++) {
    if (child.exitCode !== null) {
      children.delete(child);
      const other = /Found another Vite dev process for this project at (https?:\/\/[^\s/]+)\/?/.exec(said);
      if (other && (await fetch(`${other[1]}/`).then((r) => r.ok, () => false))) {
        console.log(`using the dev server that already runs for this checkout: ${other[1]}/`);
        return { url: `${other[1]}/`, port: Number(new URL(other[1]).port), stop: () => {}, reused: true };
      }
      process.stderr.write(said);
      throw new Error(`the dev server ended with ${child.exitCode}`);
    }
    if (await fetch(url).then((r) => r.ok, () => false)) {
      child.stderr.on("data", (d) => process.stderr.write(d)); // from here on its warnings go to the terminal
      return { url, port, stop: () => killTree(child) };
    }
    await sleep(100);
  }
  killTree(child);
  throw new Error(`the dev server did not answer on ${url}`);
}

/** What cargo needs to build a shell that loads the app from `devUrl` (tauri.conf.json names port 5174). */
export const devEnv = (devUrl) => ({ ...process.env, TAURI_CONFIG: JSON.stringify({ build: { devUrl: devUrl.replace(/\/$/, "") } }) });

export const cargo = (args, env = process.env) => run("cargo", [args[0], "--manifest-path", join(shellDir, "Cargo.toml"), ...args.slice(1)], { env });

// ------------------------------------------------------------------------------------------------ the window
const BROWSER_ARGS = ["--autoplay-policy=no-user-gesture-required", "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows",
  "--disable-background-timer-throttling"];

/** Start the shell and attach to its page. The result has the shape of app/scripts/cdp.mjs's `launch`, so the
 *  app's measuring scripts run against it unchanged. Every run gets a WebView2 profile of its own.
 *  The Network domain is never enabled: with it the browser keeps every response body (app/scripts/cdp.mjs). */
export async function launchShell({ exe, args = [], env = {}, width = 1920, height = 1080, metrics = true } = {}) {
  if (!existsSync(exe)) throw new Error(`${exe} is not built`);
  const port = await freePort(9333);
  const profile = mkdtempSync(join(tmpdir(), "orchestra-webview-"));
  const proc = spawn(exe, args, { env: { ...process.env, ...env, ...debugEnv(port, profile) }, stdio: ["ignore", "inherit", "inherit"] });
  children.add(proc);
  const dev = await attach(port, { width, height, metrics, alive: () => proc.exitCode === null });
  const exited = new Promise((r) => (proc.exitCode !== null ? r(proc.exitCode) : proc.once("exit", r)));
  const cleanup = async () => {
    await exited;
    children.delete(proc);
    for (let i = 0; i < 20; i++) {
      try {
        rmSync(profile, { recursive: true, force: true });
        return;
      } catch {
        await sleep(250); // WebView2's processes let go of the profile a moment after the window
      }
    }
  };
  return {
    ...dev,
    pid: proc.pid,
    // the shell's own process counts as one of the browser's (app/scripts/perf.mjs sums them by type)
    send: async (method, params) => {
      const r = await dev.send(method, params);
      if (method === "SystemInfo.getProcessInfo") r.processInfo.push({ id: proc.pid, type: "shell", cpuTime: 0 });
      return r;
    },
    exited,
    /** Close the window as a user would (the shell then ends its engine) and wait for the process. */
    async closeWindow() {
      closeWindowOf(proc.pid);
      const code = await Promise.race([exited, sleep(15_000).then(() => "timeout")]);
      if (code === "timeout") killTree(proc);
      await cleanup();
      return code;
    },
    async close() {
      killTree(proc);
      await cleanup();
    },
  };
}

/** The environment that makes a shell open a DevTools port, with a WebView2 profile of its own. */
export const debugEnv = (port, profile) => ({
  VO_WEBVIEW_DATA_DIR: profile,
  WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: [`--remote-debugging-port=${port}`, ...BROWSER_ARGS].join(" "),
});

/** What the title bar's X does: taskkill without /F posts WM_CLOSE to the process's window. */
export function closeWindowOf(pid) {
  try {
    if (process.platform === "win32") execFileSync("taskkill", ["/PID", String(pid)], { stdio: "ignore" });
    else process.kill(pid, "SIGTERM");
  } catch { /* already gone */ }
}

/** Attach to the page of a shell that opened a DevTools port. */
export async function attach(port, { width = 1920, height = 1080, metrics = true, alive = () => true } = {}) {
  let version;
  for (let i = 0; i < 600 && !version; i++) {
    if (!alive()) throw new Error("the shell ended before its window opened");
    version = await fetch(`http://127.0.0.1:${port}/json/version`).then((r) => r.json(), () => undefined);
    if (!version) await sleep(100);
  }
  if (!version) throw new Error("the shell's WebView2 did not open its DevTools port");
  const ws = new WebSocket(version.webSocketDebuggerUrl);
  await new Promise((ok, fail) => {
    ws.onopen = ok;
    ws.onerror = () => fail(new Error("cannot connect to WebView2's DevTools"));
  });
  let nextId = 0;
  const pending = new Map();
  const listeners = [];
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.id !== undefined) {
      const p = pending.get(m.id);
      pending.delete(m.id);
      if (m.error) p?.reject(new Error(`${p.method}: ${m.error.message}`));
      else p?.resolve(m.result);
    } else for (const l of listeners) l(m);
  };
  // a window that goes away under a measurement must end it with a message, not leave it waiting for ever
  let closed = false;
  ws.onclose = () => {
    closed = true;
    for (const p of pending.values()) p.reject(new Error(`${p.method}: the DevTools connection closed (the shell's window is gone)`));
    pending.clear();
  };
  const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
    if (closed) return reject(new Error(`${method}: the DevTools connection is closed (the shell's window is gone)`));
    const id = ++nextId;
    pending.set(id, { resolve, reject, method });
    ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
  });
  let target;
  for (let i = 0; i < 200 && !target; i++) {
    const { targetInfos } = await send("Target.getTargets");
    target = targetInfos.find((t) => t.type === "page" && !t.url.startsWith("about:") && !t.url.startsWith("devtools:"));
    if (!target) await sleep(100);
  }
  if (!target) throw new Error("the shell opened no page");
  const { sessionId } = await send("Target.attachToTarget", { targetId: target.targetId, flatten: true });
  const errors = [];
  listeners.push((m) => {
    if (m.sessionId !== sessionId) return;
    if (m.method === "Runtime.consoleAPICalled" && (m.params.type === "error" || m.params.type === "warning")) {
      errors.push(`${m.params.type}: ${m.params.args.map((a) => a.value ?? a.description ?? "").join(" ")}`);
    } else if (m.method === "Runtime.exceptionThrown") errors.push(`pageerror: ${m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text}`);
  });
  await send("Runtime.enable", {}, sessionId);
  if (metrics) await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false }, sessionId);
  const evaluate = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, userGesture: true }, sessionId);
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
    return r.result.value;
  };
  const page = {
    errors,
    url: target.url,
    evaluate,
    call: (fn, ...a) => evaluate(`(${fn})(${a.map((x) => JSON.stringify(x)).join(",")})`),
    send: (method, params) => send(method, params, sessionId),
    goto: (to) => send("Page.navigate", { url: to }, sessionId),
    async waitFor(expression, timeout = 120_000) {
      const end = Date.now() + timeout;
      for (;;) {
        try {
          const v = await evaluate(expression);
          if (v) return v;
        } catch { /* the page is still loading */ }
        if (Date.now() > end) throw new Error(`timed out waiting for ${expression}`);
        await sleep(50);
      }
    },
  };
  return {
    page,
    version: version.Browser,
    send: (method, params) => send(method, params),
    sendTo: (method, params, session) => send(method, params, session),
    on: (listener) => listeners.push(listener),
  };
}

/** Every process on the machine: {pid, parent, name, commandLine, privateMB}. */
export function processes() {
  if (process.platform !== "win32") {
    return new Promise((done) => execFile("ps", ["-eo", "pid=,ppid=,rss=,comm=,args="], { maxBuffer: 64 << 20 }, (_e, out) => done((out ?? "").trim().split("\n").map((l) => {
      const [pid, parent, rss, name, ...rest] = l.trim().split(/\s+/);
      return { pid: Number(pid), parent: Number(parent), name, commandLine: rest.join(" "), privateMB: Number(rss) / 1024 };
    }))));
  }
  const ps = "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,PrivatePageCount,CommandLine | ConvertTo-Json -Compress";
  return new Promise((done, fail) => execFile("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command", ps], { maxBuffer: 256 << 20 }, (err, out) => {
    if (err) fail(err);
    else done(JSON.parse(out).map((p) => ({ pid: p.ProcessId, parent: p.ParentProcessId, name: p.Name, commandLine: p.CommandLine ?? "", privateMB: Number(p.PrivatePageCount) / 2 ** 20 })));
  }));
}

/** The processes below `root` (children, their children, ...), from one snapshot. */
export function descendants(all, root) {
  const out = [];
  const walk = (pid, depth) => {
    for (const p of all) {
      if (p.parent === pid && p.pid !== pid && depth < 12) {
        out.push(p);
        walk(p.pid, depth + 1);
      }
    }
  };
  walk(root, 0);
  return out;
}
