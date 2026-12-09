// Injected by the desktop shell into its window before the app's own scripts run (main.rs).
//
// 1. Tells the app where its data is: window.__ORCHESTRA_DATA_ROOT__ (read by app/src/main.ts).
// 2. window.__engine: the engine sidecar from the dev tools.
//      await __engine.ping()                      {pong, ms, pid, restarts, processes, jobs}
//      await __engine.pieces()                    the result of `vo pieces`
//      const job = __engine.build("lemon-street") `vo build lemon-street --app`; job.cancel(); await job
//      __engine.run(["check", "lemon-street"], { onLine: console.log })
// 3. A small panel for the same (Ctrl+Shift+E; a tab on the right edge in a development build).
(() => {
  const config = __SHELL_CONFIG__;
  window.__ORCHESTRA_DATA_ROOT__ = config.dataRoot;

  const invoke = (command, args) => window.__TAURI__.core.invoke(command, args);
  const onLine = new Map(); // job -> callback
  let counter = 0;
  const engine = {
    config,
    ping: () => invoke("engine_ping"),
    info: () => invoke("shell_info"),
    /** Run a vo command. The promise carries the job's name and a cancel(). */
    run(args, options = {}) {
      const job = options.job ?? `ui-${Date.now().toString(36)}-${++counter}`;
      if (options.onLine) onLine.set(job, options.onLine);
      const done = invoke("engine_run", { args, job }).finally(() => onLine.delete(job));
      return Object.assign(done, { job, cancel: () => invoke("engine_cancel", { job }) });
    },
    cancel: (job) => invoke("engine_cancel", { job }),
    pieces: () => engine.run(["pieces"]),
    build: (piece = "lemon-street", options) => engine.run(["build", piece, "--app"], options),
    panel: () => togglePanel(),
  };
  window.__engine = engine;

  // ---------------------------------------------------------------------------------------------- the panel
  let host = null;
  let ui = null;
  let running = null; // the job started from the panel
  const logLines = [];

  const css = `
    :host { all: initial; position: fixed; z-index: 2147483000; top: 0; right: 0; bottom: 0; pointer-events: none;
      font: 12px/1.45 Inter, "Segoe UI", system-ui, sans-serif; color: #dfe6ee; }
    .tab, .panel { pointer-events: auto; }
    .tab { position: absolute; right: 0; top: 46%; writing-mode: vertical-rl; padding: 10px 4px; cursor: pointer;
      background: #0b1018cc; border: 1px solid #2a3442; border-right: 0; border-radius: 6px 0 0 6px; color: #9fb0c3;
      letter-spacing: .08em; text-transform: uppercase; font-size: 10px; user-select: none; }
    .tab:hover { color: #f3cf7a; }
    .panel { position: absolute; right: 0; top: 0; bottom: 0; width: min(520px, 92vw); display: flex; flex-direction: column;
      gap: 8px; padding: 12px; box-sizing: border-box; background: #080c13f2; border-left: 1px solid #2a3442; }
    .panel[hidden] { display: none; }
    header { display: flex; align-items: baseline; gap: 8px; }
    h1 { font-size: 13px; margin: 0; font-weight: 600; color: #f3cf7a; letter-spacing: .04em; }
    .status { flex: 1; color: #9fb0c3; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .status.bad { color: #ff8f7a; }
    .row { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    button { font: inherit; color: #dfe6ee; background: #151c27; border: 1px solid #2f3b4b; border-radius: 4px; padding: 4px 9px; cursor: pointer; }
    button:hover:not(:disabled) { border-color: #f3cf7a; }
    button:disabled { opacity: .4; cursor: default; }
    button.close { background: none; border: 0; color: #9fb0c3; padding: 0 4px; font-size: 16px; }
    input { flex: 1; min-width: 120px; font: 12px ui-monospace, Consolas, monospace; color: #dfe6ee; background: #0d131c;
      border: 1px solid #2f3b4b; border-radius: 4px; padding: 4px 6px; }
    code { font: 12px ui-monospace, Consolas, monospace; color: #9fb0c3; }
    .pieces a { color: #8fd3c8; cursor: pointer; text-decoration: none; margin-right: 10px; white-space: nowrap; }
    .pieces a:hover { text-decoration: underline; }
    pre { flex: 1; margin: 0; overflow: auto; white-space: pre-wrap; word-break: break-word; background: #05080d;
      border: 1px solid #1c2531; border-radius: 4px; padding: 8px; font: 11px/1.4 ui-monospace, Consolas, monospace; color: #c6d0db; }
    small { color: #6f7f92; }
  `;

  function log(text) {
    const stamp = new Date().toLocaleTimeString([], { hour12: false });
    for (const line of String(text).split("\n")) logLines.push(`${stamp}  ${line}`);
    if (logLines.length > 400) logLines.splice(0, logLines.length - 400);
    if (ui && !ui.panel.hidden) {
      ui.log.textContent = logLines.join("\n");
      ui.log.scrollTop = ui.log.scrollHeight;
    }
  }

  const describe = (e) => (e && typeof e === "object" && "message" in e ? `${e.message}${e.code !== undefined ? ` (${e.code})` : ""}` : String(e));

  function showStatus(s, error) {
    if (!ui) return;
    ui.status.classList.toggle("bad", !!error || !s?.running);
    if (error) ui.status.textContent = describe(error);
    else if (!s?.running) ui.status.textContent = s?.lastError ?? "not running";
    else {
      const jobs = s.jobs.length ? `, running: ${s.jobs.map((j) => `vo ${j.args.join(" ")}`).join("; ")}` : "";
      ui.status.textContent = `pid ${s.pid}, ${s.restarts} restart${s.restarts === 1 ? "" : "s"}` +
        (s.processes == null ? "" : `, ${s.processes} process${s.processes === 1 ? "" : "es"}`) + jobs;
    }
    ui.cancel.disabled = !running;
  }

  async function refresh() {
    try {
      showStatus(await engine.ping());
    } catch (e) {
      showStatus(null, e);
    }
  }

  async function start(args) {
    const job = engine.run(args, { onLine: (line) => log(line) });
    const mine = { job: job.job, args };
    // a quick command (pieces) must not take the Cancel button from a build that is still running
    if (!running) running = mine;
    log(`$ vo ${args.join(" ")}   [${job.job}]`);
    void refresh();
    const t0 = performance.now();
    try {
      const result = await job;
      const secs = ((performance.now() - t0) / 1000).toFixed(1);
      if (Array.isArray(result?.pieces)) {
        log(result.pieces.map((p) => `${p.id.padEnd(16)} ${String(p.title).padEnd(30)} ${p.kind}${p.loop ? ", loop" : ""}; built: ` +
          (Object.entries(p.built ?? {}).filter(([, v]) => v).map(([k]) => k).join(", ") || "nothing")).join("\n"));
      } else log(JSON.stringify(result, null, 1));
      log(`= ${result?.ok === false ? "FAILED" : "ok"} in ${secs} s`);
    } catch (e) {
      log(`= ${describe(e)}${e?.data ? `\n${typeof e.data === "string" ? e.data : JSON.stringify(e.data)}` : ""}`);
    }
    if (running === mine) running = null;
    void refresh();
    setTimeout(refresh, 1000); // once more when a cancelled job's processes have had time to go
  }
  // while a job runs and the panel is open, the status line (how many processes) follows it
  setInterval(() => {
    if (running && ui && !ui.panel.hidden) void refresh();
  }, 2000);

  async function listPieces() {
    try {
      const list = await (await fetch(new URL("pieces.json", config.dataRoot))).json();
      ui.pieces.replaceChildren(...list.flatMap((p) => {
        const units = p.units?.length > 1 ? p.units : [null];
        return units.map((u, i) => {
          const a = document.createElement("a");
          a.textContent = u ? `${p.title}: ${u.title}` : p.title;
          a.onclick = () => (location.search = `?piece=${encodeURIComponent(p.id)}${u ? `&unit=${i}` : ""}`);
          return a;
        });
      }));
    } catch (e) {
      ui.pieces.textContent = `no pieces.json at ${config.dataRoot} (${describe(e)})`;
    }
  }

  function build() {
    host = document.createElement("div");
    host.id = "vo-shell";
    const root = host.attachShadow({ mode: "open" });
    root.innerHTML = `<style>${css}</style>
      <div class="tab" title="The engine sidecar (Ctrl+Shift+E)">engine</div>
      <div class="panel" hidden>
        <header><h1>Engine</h1><span class="status">…</span><button class="close" title="Close (Ctrl+Shift+E)">×</button></header>
        <div class="row">
          <button data-do="ping">Ping</button><button data-do="pieces">Pieces</button>
          <button data-do="build">Build Lemon Street</button><button data-do="cancel" disabled>Cancel</button>
        </div>
        <div class="row"><code>vo</code><input spellcheck="false" placeholder="check lemon-street" /><button data-do="run">Run</button></div>
        <div class="row pieces"></div>
        <pre></pre>
        <small></small>
      </div>`;
    const $ = (s) => root.querySelector(s);
    ui = { tab: $(".tab"), panel: $(".panel"), status: $(".status"), cancel: $('[data-do="cancel"]'), input: $("input"), pieces: $(".pieces"), log: $("pre"), foot: $("small") };
    ui.tab.hidden = !config.panel;
    ui.tab.onclick = togglePanel;
    $(".close").onclick = togglePanel;
    const actions = {
      ping: async () => {
        try {
          const p = await engine.ping();
          log(`pong in ${p.ms.toFixed(1)} ms (pid ${p.pid}, ${p.restarts} restarts)`);
          showStatus(p);
        } catch (e) {
          log(`ping: ${describe(e)}`);
          showStatus(null, e);
        }
      },
      pieces: () => start(["pieces"]),
      build: () => start(["build", "lemon-street", "--app"]),
      cancel: async () => {
        if (!running) return;
        const ok = await engine.cancel(running.job).catch((e) => describe(e));
        log(ok === true ? `cancel sent to ${running?.job ?? "the job"}` : `cancel: ${ok === false ? "no such job" : ok}`);
      },
      run: () => {
        const args = ui.input.value.trim().split(/\s+/).filter(Boolean);
        if (args.length) void start(args);
      },
    };
    root.addEventListener("click", (e) => {
      const name = e.target?.dataset?.do;
      if (name) void actions[name]();
    });
    ui.input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") actions.run();
    });
    // the app's own keys (space, arrows, D, + and -) are not for what is typed here
    host.addEventListener("keydown", (e) => {
      if (!(e.ctrlKey && e.shiftKey && e.code === "KeyE")) e.stopPropagation();
    });
    document.body.append(host);
  }

  function togglePanel() {
    if (!host) build();
    ui.panel.hidden = !ui.panel.hidden;
    ui.tab.hidden = !ui.panel.hidden || !config.panel;
    if (!ui.panel.hidden) {
      ui.log.textContent = logLines.join("\n");
      ui.log.scrollTop = ui.log.scrollHeight;
      void refresh();
      void listPieces();
      engine.info().then((i) => {
        ui.foot.textContent = `data ${i.dataDir} · engine ${i.settings.engine.python} in ${i.settings.engine.root ?? "(none)"}`;
      }, () => {});
    }
    return !ui.panel.hidden;
  }

  function ready() {
    const events = window.__TAURI__?.event;
    if (!events) return; // not in the shell after all
    void events.listen("engine:progress", (e) => {
      const cb = onLine.get(e.payload.job);
      if (cb) cb(e.payload.line);
      else log(`[${e.payload.job ?? "?"}] ${e.payload.line}`);
    });
    void events.listen("engine:state", (e) => {
      const s = e.payload;
      log(`engine ${s.state}${s.pid ? ` (pid ${s.pid})` : ""}${s.code != null ? `, exit code ${s.code}` : ""}${s.state !== "running" && s.error ? `: ${s.error}` : ""}`);
      // no ping while it is down: a request starts the engine at once, which would undo the shell's back-off
      if (s.state === "running") void refresh();
      else {
        running = null;
        const why = s.error ? String(s.error).trim().split(/\r?\n/).pop() : "";
        showStatus({ running: false, lastError: why ? `${s.state}: ${why}` : s.state });
      }
    });
    void events.listen("engine:log", (e) => log(`engine: ${e.payload.line}`));
    if (config.settingsError) log(`settings ignored: ${config.settingsError}`);
    if (config.panel) build();
  }

  window.addEventListener("keydown", (e) => {
    if (e.ctrlKey && e.shiftKey && e.code === "KeyE") {
      e.preventDefault();
      togglePanel();
    }
  }, true);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ready, { once: true });
  else ready();
})();
