// The Orchestra Visualizer: the library of pieces, and the piece on stage. This file is the app around a player
// (player.ts: one unit with its audio engine and views): it loads the library index, follows the address
// (?piece=<id>&unit=<n>; none: the library), opens and closes pieces without a page load, and hands over from one
// movement to the next on the audio clock.
import "@fontsource/cinzel/500.css";
import "@fontsource/cinzel/700.css";
import "@fontsource/cormorant-garamond/500.css";
import "@fontsource/cormorant-garamond/500-italic.css";
import "@fontsource/cormorant-garamond/600.css";
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/inter/600.css";
import "./ui/style.css";
import { Application } from "pixi.js";
import { AudioEngine } from "./audio/engine";
import { HANDOVER, type LibraryEntry, formatAddress, handover, nextUnit, parseAddress, resolveAddress, stepUnit } from "./core/library";
import { Rolling, frameStats, mean, percentile } from "./core/stats";
import { loadLibrary, loadUnit } from "./data/load";
import { type MixState, Player, type Shared, newMix } from "./player";
import { LibraryView } from "./ui/library";
import { LoadingView } from "./ui/loading";
import { SCENE_NAME, type SceneId } from "./viz/scenes";
import { makeTextures } from "./viz/textures";

/** One hand-over, as it happened (for measurements). */
interface HandoverLog {
  from: number;
  to: number;
  attacca: boolean;
  endFrame: number | null; // the context frame after the old unit's last one
  startFrame: number | null; // the context frame the new unit was scheduled at (null: it was started late, by hand)
  prepareMs: number; // building the next unit's views while the old one played
  switchMs: number; // the frame's work in which the views changed
}

async function main(): Promise<void> {
  const root = document.getElementById("app")!;
  const query = new URLSearchParams(location.search);
  // Text on the WebGL canvas and in the overview is drawn once and kept, so its fonts have to be here first: a face
  // that arrived a moment later left those labels in the fallback font (which one, depended on the timing).
  const fonts = Promise.all(["400 11px Inter", "500 11px Inter", "600 11px Inter", "500 11px Cinzel", "600 11px Cinzel", "700 11px Cinzel"]
    .map((f) => document.fonts.load(f).catch(() => [])));
  // Where the pieces are: the folder beside the page, or what the desktop shell (src-tauri/) serves itself and
  // names in window.__ORCHESTRA_DATA_ROOT__.
  const dataRoot = (window as unknown as { __ORCHESTRA_DATA_ROOT__?: string }).__ORCHESTRA_DATA_ROOT__ ?? "data/";

  // ---- what outlives a piece: the canvas, the textures, the volume
  const app = new Application();
  await app.init({
    resizeTo: window,
    background: 0x020308,
    antialias: true,
    resolution: Math.min(2, window.devicePixelRatio || 1),
    autoDensity: true,
    powerPreference: "high-performance",
  });
  document.getElementById("gl")!.append(app.canvas);
  const shared: Shared = { app, tex: makeTextures(), root, volume: 0.9, debug: query.has("debug"), scene: query.get("scene") };
  let mix: MixState | null = null;
  let current: Player | null = null; // on stage
  let next: Player | null = null; // prepared behind it for the hand-over
  let preparing: Player | null = null; // the player whose successor is being loaded (or could not be: `prepareFailed`)
  let prepareFailed = false;
  let library: LibraryEntry[] = [];
  let opening = 0; // counts open() calls: a load that another one overtook is dropped
  const timing = { ...HANDOVER, attacca: null as boolean | null }; // (attacca: an override for measurements)
  const handovers: HandoverLog[] = [];
  let prepareMs = 0;

  const libraryView = new LibraryView(root, {
    open: (id, unit) => void openPiece(id, unit, { autoplay: true, history: "push" }),
    close: () => closeLibrary(),
  });
  const loading = new LoadingView(root, () => showLibrary(true));

  const entryOf = (id: string) => library.find((p) => p.id === id);
  const setAddress = (piece: string | null, unit: number, how: "push" | "replace" | "none") => {
    if (how === "none") return;
    const to = `${location.pathname}${formatAddress({ piece, unit }, location.search)}`;
    if (to === `${location.pathname}${location.search}`) return;
    history[how === "push" ? "pushState" : "replaceState"](null, "", to);
  };
  const setTitle = () => {
    const d = current?.piece;
    document.title = d ? `${d.units > 1 ? `${d.unitTitle} · ` : ""}${d.title} · Orchestra` : "Library · Orchestra";
  };

  // ---- the library screen
  const showLibrary = (clearAddress = false) => {
    if (current?.failed) dropCurrent();
    if (!current) loading.hide();
    libraryView.setCurrent(current && !current.failed ? { id: current.piece.id, unit: current.piece.unitIndex } : null);
    libraryView.show();
    if (clearAddress || !current) setAddress(null, 0, "push");
    setTitle();
  };
  const closeLibrary = () => {
    if (!current) return; // nothing to go back to
    libraryView.hide();
    setAddress(current.piece.id, current.piece.unitIndex, "push");
  };

  // ---- pieces come and go
  const dropNext = () => {
    next?.dispose();
    next = null;
  };
  const dropCurrent = () => {
    const old = current;
    current = null;
    if (!old) return;
    // 4 ms of fade-out on the audio thread, then everything goes
    if (old.ready && old.engine.playing) {
      old.engine.pause();
      old.setVisible(false);
      window.setTimeout(() => old.dispose(), 80);
    } else old.dispose();
  };
  const actions = {
    togglePlay: () => void togglePlay(),
    openLibrary: () => showLibrary(),
    openUnit: (i: number) => current && void openPiece(current.piece.id, i, { autoplay: true, history: "push" }),
    setVolume: (v: number) => setVolume(v),
    toggleDebug: () => toggleDebug(),
  };
  const makePlayer = (piece: Parameters<typeof newMix>[0]) => {
    if (!mix || mix.piece !== piece.id) mix = newMix(piece);
    return new Player(piece, shared, mix, actions);
  };

  /** Open a piece at one of its units: the curtain, the new player, its first blocks, then play (or the button,
   * where no click led here and the browser wants one). */
  async function openPiece(id: string, unit: number, opts: { autoplay: boolean; history: "push" | "replace" | "none" }): Promise<void> {
    const entry = entryOf(id);
    if (!entry) {
      libraryView.setNotice(`"${id}" is not in the library.`);
      showLibrary(true);
      return;
    }
    const u = Math.min(Math.max(0, entry.units.length - 1), Math.max(0, unit));
    const token = ++opening;
    if (opts.autoplay) AudioEngine.unlock(); // inside the click that asked for it
    libraryView.setNotice(null);
    libraryView.hide();
    dropNext();
    dropCurrent();
    setAddress(entry.id, u, opts.history === "none" && u !== unit ? "replace" : opts.history); // (an address past the last unit is put right)
    loading.show(entry.title, entry.composer, entry.units.length > 1 ? entry.units[u]?.title ?? "" : "");
    document.title = `${entry.title} · Orchestra`;
    let player: Player | null = null;
    try {
      const piece = await loadUnit(entry, u, dataRoot);
      await fonts;
      if (token !== opening) return;
      player = makePlayer(piece);
      current = player;
      player.setVisible(true);
      setTitle();
      await player.load((loaded, total, label) => token === opening && loading.progress(loaded, total, label));
    } catch (e) {
      if (token !== opening) {
        player?.dispose();
        return;
      }
      const message = String((e as Error)?.message ?? e);
      if (player) player.failed = message;
      loading.fail(player ? "The orchestra cannot play here." : "The orchestra's data is missing.", message, player ? "" : `python music/vo.py export ${entry.id} --app`, library.length > 0);
      return;
    }
    if (token !== opening || player.disposed) return;
    player.engine.onError = (message) => {
      if (current !== player) return;
      player!.failed = message;
      loading.fail("The orchestra stopped.", message);
    };
    if (opts.autoplay) {
      loading.hide();
      await player.engine.play();
    } else {
      loading.ready(SCENE_NAME[player.stage.sceneId as SceneId] ?? "the stage", () => {
        loading.hide();
        void player!.engine.play();
      });
    }
  }

  const togglePlay = async () => {
    const p = current;
    if (!p?.ready) return;
    if (loading.waiting) return loading.enter();
    if (p.engine.playing) p.engine.pause();
    else {
      loading.hide();
      await p.engine.play();
    }
  };
  const setVolume = (v: number) => {
    shared.volume = v;
    current?.setVolume(v);
    next?.setVolume(v);
  };
  const toggleDebug = () => {
    shared.debug = !shared.debug;
    if (!shared.debug) current?.hud.setDebug(null);
  };
  const stepUnitBy = (dir: 1 | -1) => {
    const p = current?.piece;
    const to = p ? stepUnit(p.units, p.unitIndex, dir) : null;
    if (p && to !== null) void openPiece(p.id, to, { autoplay: true, history: "push" });
  };

  // ---- the window
  window.addEventListener("resize", () => requestAnimationFrame(() => {
    current?.layout();
    next?.layout();
  }));
  // seek by clicking the note view; zoom with the wheel
  app.canvas.addEventListener("pointerdown", (e) => {
    const p = current;
    if (p?.ready && p.notes.contains(e.offsetX, e.offsetY)) p.seek(p.notes.timeAtX(e.offsetX, p.visT));
  });
  app.canvas.addEventListener("wheel", (e) => {
    const p = current;
    if (!p?.ready || !p.notes.contains(e.offsetX, e.offsetY)) return;
    e.preventDefault();
    p.zoomBy(Math.exp(e.deltaY * 0.0015));
  }, { passive: false });
  window.addEventListener("keydown", (e) => {
    if (e.target instanceof HTMLInputElement || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.code === "KeyL") return libraryView.visible ? closeLibrary() : showLibrary();
    if (libraryView.visible) {
      if (e.code === "Escape") closeLibrary();
      return;
    }
    const p = current;
    if (!p?.ready) return;
    if (e.code === "Space") {
      e.preventDefault();
      void togglePlay();
    } else if (e.code === "ArrowRight") p.barStep(1);
    else if (e.code === "ArrowLeft") p.barStep(-1);
    else if (e.code === "Home") p.seek(0);
    else if (e.code === "PageDown") stepUnitBy(1);
    else if (e.code === "PageUp") stepUnitBy(-1);
    else if (e.code === "KeyD") toggleDebug();
    else if (e.key === "+" || e.key === "=") p.zoomBy(1 / 1.5);
    else if (e.key === "-") p.zoomBy(1.5);
  });
  // back and forward in the browser's history
  window.addEventListener("popstate", () => void followAddress(false));

  /** Do what the address says: a piece (if it is not the one on stage already), or the library. */
  async function followAddress(first: boolean): Promise<void> {
    const { open, missing } = resolveAddress(library, parseAddress(location.search));
    if (missing) libraryView.setNotice(`"${missing}" is not in the library.`);
    if (!open) {
      libraryView.setCurrent(current && !current.failed ? { id: current.piece.id, unit: current.piece.unitIndex } : null);
      if (!current || current.failed) loading.hide();
      libraryView.show();
      setTitle();
      return;
    }
    if (current && !current.failed && current.piece.id === open.entry.id && current.piece.unitIndex === open.unit) {
      libraryView.hide();
      return;
    }
    // a page that was opened at an address starts with the button; back and forward carry on as the music was
    await openPiece(open.entry.id, open.unit, { autoplay: !first && !!current?.engine.playing, history: "none" });
  }

  // ---- the frame loop
  const frameMs = new Rolling(600);
  const workMs = new Rolling(600); // CPU time of our own per-frame work (views + HUD), excluding the GPU
  let lastNow = performance.now();
  let lastDebug = 0;

  /** The end of a unit that another follows (core/library.ts: handover): prepare the next one, schedule it on the
   * audio clock, change the views when the last frame has been heard. */
  const handOver = (p: Player, now: number) => {
    const d = p.piece;
    const to = nextUnit(d.units, d.unitIndex, d.loop);
    if (to === null) return;
    const entry = entryOf(d.id);
    if (!entry) return;
    const r = p.reading;
    const attacca = timing.attacca ?? d.unitList[d.unitIndex].attaccaNext;
    const act = handover({
      next: next ? (next.failed ? "none" : next.ready ? "ready" : "loading") : preparing === p ? (prepareFailed ? "none" : "loading") : "absent",
      attacca, playing: r.playing, ended: r.ended, remaining: p.remaining, endFrame: p.engine.endFrame(),
      armed: next?.ready ? next.engine.armedFrame : null, sampleRate: p.engine.sr,
    }, timing);
    if (act.do === "preload") {
      preparing = p;
      prepareFailed = false;
      void loadUnit(entry, to, dataRoot).then((piece) => {
        if (current !== p || next) return;
        const t0 = performance.now();
        const q = makePlayer(piece);
        prepareMs = performance.now() - t0;
        next = q;
        return q.load(() => {});
      }).catch((e) => {
        if (preparing === p) prepareFailed = true;
        console.warn(`the next movement could not be prepared: ${String((e as Error)?.message ?? e)}`);
      });
    } else if (act.do === "arm") next!.engine.playAt(act.frame, act.fade);
    else if (act.do === "disarm") next!.engine.cancelStart();
    else if (act.do === "switch") {
      const q = next!;
      const endFrame = p.engine.lastEndFrame;
      const startFrame = q.engine.armedFrame;
      next = null;
      current = q;
      p.dispose();
      q.pushGains(); // mutes and solos set since it was prepared
      q.setZoom(q.mix.zoom);
      q.setVisible(true);
      loading.hide();
      if (act.start) void q.engine.play();
      q.engine.onError = (message) => {
        if (current !== q) return;
        q.failed = message;
        loading.fail("The orchestra stopped.", message);
      };
      setAddress(q.piece.id, q.piece.unitIndex, "replace");
      setTitle();
      libraryView.setCurrent({ id: q.piece.id, unit: q.piece.unitIndex });
      handovers.push({ from: d.unitIndex, to, attacca, endFrame, startFrame, prepareMs, switchMs: performance.now() - now });
    }
  };

  // A page that is hidden (a tab in the background, a minimised window) gets no frames, but its music plays on:
  // there the hand-over is kept going by asking the audio clock twice a second. Nothing is drawn from this timer;
  // the next unit is scheduled on the audio clock as always.
  window.setInterval(() => {
    const p = current;
    if (!document.hidden || !p?.ready || p.disposed || p.piece.loop) return;
    const now = performance.now();
    p.readClock(now);
    handOver(p, now);
  }, 500);

  app.ticker.add(() => {
    const now = performance.now();
    const dtMs = Math.min(100, now - lastNow);
    lastNow = now;
    frameMs.push(dtMs);
    const p = current;
    if (!p?.ready || p.disposed) return;
    p.tick(now, dtMs);
    if (!p.piece.loop) handOver(p, now);
    workMs.push(performance.now() - now);
    if (shared.debug && now - lastDebug > 250 && current) {
      lastDebug = now;
      current.hud.setDebug(debugText());
    }
  });

  const statsNow = () => {
    const p = current;
    if (!p) return null;
    const fs = frameStats(frameMs.values());
    return {
      fps: fs.fps, low1: fs.low1, frameP95Ms: fs.p95ms, frameMaxMs: fs.maxMs, frames: fs.frames,
      workMeanMs: mean(workMs.values()), workP95Ms: percentile(workMs.values(), 95), workMaxMs: Math.max(0, ...workMs.values()),
      ...p.stats(),
      heapMB: ((performance as unknown as { memory?: { usedJSHeapSize: number } }).memory?.usedJSHeapSize ?? 0) / 2 ** 20,
      renderer: app.renderer.name, handovers: handovers.slice(),
    };
  };
  const debugText = () => {
    const s = statsNow()!;
    const med = (v: number[]) => (v.length ? percentile(v, 50).toFixed(0) : "–");
    return [
      `fps ${s.fps.toFixed(1)}  1% low ${s.low1.toFixed(1)}  frame p95 ${s.frameP95Ms.toFixed(1)} ms  max ${s.frameMaxMs.toFixed(1)} ms`,
      `cpu per frame (views + HUD) mean ${s.workMeanMs.toFixed(2)} ms  p95 ${s.workP95Ms.toFixed(2)} ms`,
      `a/v drift |mean| ${s.driftMeanAbsMs.toFixed(2)} ms  p95 ${s.driftP95AbsMs.toFixed(2)}  max ${s.driftMaxAbsMs.toFixed(2)}  (${s.driftSamples} frames)`,
      `audio clock jitter p95 ${s.clockJitterP95Ms.toFixed(2)} ms   mapping checks ${s.tickChecks}, worst ${s.tickWorstFrames} frames`,
      `output latency ${s.outputLatencyMs.toFixed(1)} ms  base ${s.baseLatencyMs.toFixed(1)} ms  @ ${s.sampleRate} Hz`,
      `stream ${s.streamMB.toFixed(0)} MB on disk  ring ${s.ringMB.toFixed(0)} MB, ${Number.isFinite(s.aheadS) ? `${s.aheadS.toFixed(1)} s` : "all"} ahead  ready in ${(s.readyMs / 1000).toFixed(2)} s`,
      `stalls ${s.stalls} (${s.underruns} underruns, ${s.hardCuts} cuts)  seeks ${s.softSeeks} in the ring, ${s.hardSeeks} decoded  play→sound ${med(s.playToSoundMs)} ms  seek→sound ${med(s.seekToSoundMs)} ms`,
      `notes ${s.notes}  tiles ${s.tiles}  particles ${s.particles}  view ${s.zoom.toFixed(0)} s  ${s.renderer === "webgpu" ? "WebGPU" : "WebGL"}  unit ${s.unit + 1}/${s.units}  ${s.scene}`,
    ].join("\n");
  };

  // automation hooks (screenshots, measurements): they act on the piece on stage
  Object.assign(window, {
    __orchestra: {
      play: () => togglePlay(), pause: () => current?.engine.pause(), seek: (t: number) => current?.seek(t), stats: statsNow,
      resetStats: () => { frameMs.clear(); workMs.clear(); current?.resetStats(); },
      setZoom: (s: number) => current?.setZoom(s),
      setIntensity: (v: number) => { if (current) { current.mix.intensity = v; current.pushGains(); } },
      mute: (i: number, on = true) => { if (current) { current.mix.mute[i] = on; current.pushGains(); } },
      muteAll: (on = true) => { if (current) { current.mix.mute.fill(on); current.pushGains(); } },
      clearSolo: () => { if (current) { current.mix.solo.fill(false); current.pushGains(); } },
      solo: (i: number, on = true) => { if (current) { current.mix.solo[i] = on; current.pushGains(); } },
      setVolume,
      level: () => current?.engine.level(),
      decoderStats: () => current?.engine.decoderStats(),
      // the streamed decode of one track against a reference decode of its file (scripts/decodecheck.mjs)
      decodeCheck: (track: number, refUrl: string, from = 0, blocks = -1) => import("./audio/check").then((m) => m.decodeCheck(current!.piece, track, refUrl, from, blocks)),
      get time() { return current?.visT ?? 0; },
      get playing() { return !!current?.engine.playing; },
      get buffering() { return !!current?.reading.buffering; },
      get ended() { return !!current?.reading.ended; },
      get ready() { return !!current?.ready; },
      barStart: (bar: number) => current?.barStart(bar),
      get piece() { return current?.piece; },
      // the library and the movements
      get library() { return library; },
      get inLibrary() { return libraryView.visible; },
      /** Open a piece as a click on its card would (`autoplay` false: wait at the start button). Resolves when it is ready. */
      open: (id: string, unit = 0, autoplay = true) => openPiece(id, unit, { autoplay, history: "push" }),
      openLibrary: () => showLibrary(),
      closeLibrary,
      setFilter: (f: Parameters<LibraryView["setFilter"]>[0]) => libraryView.setFilter(f),
      /** Timing of the hand-over between movements (seconds; attacca true/false overrides what the piece says). */
      handover: timing,
      handovers,
    },
  });

  // ---- the library, then what the address asks for
  try {
    library = await loadLibrary(dataRoot);
  } catch (e) {
    loading.show("The Orchestra", "", "");
    loading.fail("The orchestra's data is missing.", String(e), "python music/vo.py build <piece> --app   # python music/vo.py pieces lists them", false);
    return;
  }
  libraryView.setPieces(library);
  if (!library.length) libraryView.setNotice("No piece has been exported for the app yet: python music/vo.py build <piece> --app (python music/vo.py pieces lists them)");
  await followAddress(true);
}

void main();
