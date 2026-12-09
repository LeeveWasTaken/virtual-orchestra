// The app's decode check (app/scripts/decodecheck.mjs: the streamed decode of every track against ffmpeg's libopus
// decode of its .ogg file, sample by sample), run in the shell's WebView2 with the packets over the `pieces`
// protocol.
//
//   pnpm --dir src-tauri decodecheck [--piece beethoven-5] [--tracks all | id,id] [--seeks 6] [--json out.json]
//
// app/scripts/decodecheck.mjs runs unchanged: a module hook hands it this folder's stand-in for playwright-core
// (decodecheck-launch.mjs), which drives the shell instead of Chrome. The reference decodes are served by the dev
// server (app/public/data/_check/), so this needs the debug build; ffmpeg with libopus must be on the PATH.
import { registerHooks } from "node:module";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { appDir, cargo, DEV_PORT, devEnv, freePort, launchShell, shellExe, startVite } from "./lib.mjs";

const vite = await startVite(await freePort(DEV_PORT));
await cargo(["build"], devEnv(vite.url));
if (!process.argv.includes("--url")) process.argv.push("--url", vite.url);

globalThis.__shellLaunch = async () => {
  const shell = await launchShell({ exe: shellExe(false), metrics: false });
  console.log(`WebView2 ${shell.version} in the desktop shell (debug build, dev server); packets from ${await shell.page.evaluate("window.__ORCHESTRA_DATA_ROOT__")}`);
  return shell;
};
const check = pathToFileURL(join(appDir, "scripts", "decodecheck.mjs")).href;
const standIn = new URL("./decodecheck-launch.mjs", import.meta.url).href;
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "playwright-core" && context.parentURL === check) return { url: standIn, shortCircuit: true };
    return nextResolve(specifier, context);
  },
});
await import(check); // it ends the process itself (the dev server goes with it: lib.mjs)
