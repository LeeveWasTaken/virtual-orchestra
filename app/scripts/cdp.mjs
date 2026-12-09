// A minimal Chrome DevTools Protocol client for the measuring scripts: it starts an installed Chrome and talks to
// it over the DevTools WebSocket with only the domains a measurement needs (Runtime, Emulation, SystemInfo).
//
// Why not Playwright here: Playwright enables the Network domain on every page and worker, and Chrome's DevTools
// network agent then keeps a copy of every response body it sees (up to hundreds of MB) so that a debugger could
// ask for it. An app that streams audio by HTTP Range looks as if it leaked every byte it ever fetched: after a
// storm of seeks through a 30-minute piece, 247 MB of the page's memory was that agent's buffer. Without the
// Network domain nothing is kept.
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

function findChrome() {
  if (process.env.CHROME_PATH) return process.env.CHROME_PATH;
  const edge = process.env.PW_CHANNEL === "msedge";
  const candidates = process.platform === "win32"
    ? [process.env.PROGRAMFILES, process.env["PROGRAMFILES(X86)"], process.env.LOCALAPPDATA].filter(Boolean)
      .map((d) => join(d, edge ? "Microsoft/Edge/Application/msedge.exe" : "Google/Chrome/Application/chrome.exe"))
    : process.platform === "darwin"
      ? [edge ? "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge" : "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
      : edge ? ["/usr/bin/microsoft-edge"] : ["/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium", "/usr/bin/chromium-browser"];
  const found = candidates.find((c) => existsSync(c));
  if (!found) throw new Error(`no ${edge ? "Edge" : "Chrome"} found (set CHROME_PATH)`);
  return found;
}

/** Start Chrome and open `url` in its first tab. Returns the page session and browser-level helpers. */
export async function launch({ url = "about:blank", headless = true, width = 1920, height = 1080, args = [] } = {}) {
  const profile = mkdtempSync(join(tmpdir(), "orchestra-chrome-"));
  const proc = spawn(findChrome(), [
    `--user-data-dir=${profile}`, "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
    "--disable-component-update", "--autoplay-policy=no-user-gesture-required", "--ignore-gpu-blocklist", "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows", "--disable-background-timer-throttling", `--window-size=${width},${height + (headless ? 0 : 90)}`,
    ...(headless ? ["--headless=new"] : []), ...args, "about:blank",
  ], { stdio: ["ignore", "ignore", "pipe"] });
  const wsUrl = await new Promise((resolve, reject) => {
    let err = "";
    const timer = setTimeout(() => reject(new Error(`Chrome did not report its DevTools address:\n${err}`)), 30_000);
    proc.stderr.on("data", (d) => {
      err += d;
      const m = /DevTools listening on (ws:\/\/\S+)/.exec(err);
      if (m) {
        clearTimeout(timer);
        resolve(m[1]);
      }
    });
    proc.on("exit", (code) => reject(new Error(`Chrome exited with ${code}:\n${err}`)));
  });
  const ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => {
    ws.onopen = resolve;
    ws.onerror = () => reject(new Error("cannot connect to Chrome's DevTools"));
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
  const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
    const id = ++nextId;
    pending.set(id, { resolve, reject, method });
    ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
  });
  const { targetInfos } = await send("Target.getTargets");
  const target = targetInfos.find((t) => t.type === "page");
  const { sessionId } = await send("Target.attachToTarget", { targetId: target.targetId, flatten: true });
  const errors = [];
  listeners.push((m) => {
    if (m.sessionId !== sessionId) return;
    if (m.method === "Runtime.consoleAPICalled" && (m.params.type === "error" || m.params.type === "warning")) {
      errors.push(`${m.params.type}: ${m.params.args.map((a) => a.value ?? a.description ?? "").join(" ")}`);
    } else if (m.method === "Runtime.exceptionThrown") errors.push(`pageerror: ${m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text}`);
  });
  await send("Runtime.enable", {}, sessionId);
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false }, sessionId);
  /** Evaluate an expression in the page; a promise is awaited; the value comes back as JSON. */
  const evaluate = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, userGesture: true }, sessionId);
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
    return r.result.value;
  };
  const page = {
    errors,
    evaluate,
    /** Call a function in the page with JSON arguments: call(fn, a, b) runs (fn)(a, b) there. */
    call: (fn, ...a) => evaluate(`(${fn})(${a.map((x) => JSON.stringify(x)).join(",")})`),
    send: (method, params) => send(method, params, sessionId),
    async goto(to) {
      await send("Page.navigate", { url: to }, sessionId);
    },
    async waitFor(expression, timeout = 120_000) {
      const end = Date.now() + timeout;
      for (;;) {
        try {
          const v = await evaluate(expression);
          if (v) return v;
        } catch { /* the page is still loading */ }
        if (Date.now() > end) throw new Error(`timed out waiting for ${expression}`);
        await new Promise((r) => setTimeout(r, 50));
      }
    },
  };
  if (url !== "about:blank") await page.goto(url);
  return {
    page,
    send: (method, params) => send(method, params),
    /** A command to another target's session (a worker's, attached with Target.attachToTarget). */
    sendTo: (method, params, sessionId) => send(method, params, sessionId),
    /** Every event Chrome sends ({method, params, sessionId}). */
    on: (listener) => listeners.push(listener),
    pid: proc.pid,
    async close() {
      try {
        await send("Browser.close");
      } catch { /* already gone */ }
      await new Promise((r) => (proc.exitCode !== null ? r() : proc.once("exit", r)));
      try {
        rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
      } catch { /* Windows may still hold a file for a moment */ }
    },
  };
}
