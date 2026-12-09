// The app's own measurements (app/scripts/perf.mjs: frame rate, audio/visual drift, first sound, memory, the seek
// storm, the mixer), run in the shell's WebView2 instead of Chrome, with the data over the `pieces` protocol.
//
//   pnpm --dir src-tauri perf [--release] [--piece beethoven-5] [--storm 120] [--seconds 20] [--json out.json]
//                             (every option of app/scripts/perf.mjs)
//
// app/scripts/perf.mjs runs unchanged: a module hook swaps its Chrome launcher (./cdp.mjs) for the shell's
// (lib.mjs: launchShell, the same interface), so both browsers are measured by the same code. Its output says
// "Chrome" where it names the browser; the first line printed here says what really ran.
// Without --release: the debug shell and a dev server of its own (unbundled modules, like `pnpm --dir app perf`).
// With --release: the release shell with the built app inside (pnpm --dir src-tauri build first).
import { registerHooks } from "node:module";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { appDir, cargo, DEV_PORT, devEnv, flag, freePort, launchShell, shellExe, startVite } from "./lib.mjs";

const release = flag("release");
let vite = null;
let url = "http://tauri.localhost/"; // where the release build serves the app it carries
if (!release) {
  vite = await startVite(await freePort(DEV_PORT));
  await cargo(["build"], devEnv(vite.url));
  url = vite.url;
}
if (!process.argv.includes("--url")) process.argv.push("--url", url);
if (!process.argv.includes("--headed")) process.argv.push("--headed"); // a real window with vsync: there is no headless WebView2

globalThis.__shellLaunch = async ({ width, height }) => {
  const shell = await launchShell({ exe: shellExe(release), width, height });
  console.log(`WebView2 ${shell.version} in the desktop shell (${release ? "release build, the built app" : "debug build, dev server"}); data from ${await shell.page.evaluate("window.__ORCHESTRA_DATA_ROOT__")}`);
  return shell;
};
const perf = pathToFileURL(join(appDir, "scripts", "perf.mjs")).href;
const launcher = new URL("./perf-launch.mjs", import.meta.url).href;
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "./cdp.mjs" && context.parentURL === perf) return { url: launcher, shortCircuit: true };
    return nextResolve(specifier, context);
  },
});
await import(perf);
vite?.stop();
process.exit(0);
