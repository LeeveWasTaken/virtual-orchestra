// A release build of the shell that carries the built app (no dev server, no installer yet).
//
//   pnpm --dir src-tauri build [--web-only]     -> src-tauri/target/release/virtual-orchestra.exe
//
// 1. Type-checks the app and builds it with Vite into src-tauri/web-dist/ (git-ignored). The pieces' data is left
//    out: `vite build` copies app/public/, and app/public/data/ is hundreds of megabytes that the shell serves
//    from its data folder anyway; everything else in app/public/ is copied.
// 2. cargo build --release --features custom-protocol (Tauri then embeds web-dist/ instead of loading a dev server).
import { cpSync, existsSync, readdirSync, rmSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { appDir, cargo, flag, run, shellDir, shellExe } from "./lib.mjs";

const out = join(shellDir, "web-dist");
const modules = join(appDir, "node_modules");
if (!existsSync(join(modules, "vite"))) throw new Error("the app's packages are missing: pnpm --dir app install");
await run(process.execPath, [join(modules, "typescript", "bin", "tsc"), "--noEmit"], { cwd: appDir });
const { build } = await import(pathToFileURL(join(modules, "vite", "dist", "node", "index.js")).href);
rmSync(out, { recursive: true, force: true });
await build({ root: appDir, logLevel: "warn", build: { outDir: out, emptyOutDir: true, copyPublicDir: false } });
const pub = join(appDir, "public");
if (existsSync(pub)) for (const name of readdirSync(pub)) if (name !== "data") cpSync(join(pub, name), join(out, name), { recursive: true });
console.log(`the app is built into ${out}`);
if (!flag("web-only")) {
  await cargo(["build", "--release", "--features", "custom-protocol"]);
  console.log(`the shell: ${shellExe(true)}`);
}
