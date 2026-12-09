// The desktop app in development: the app's dev server and the shell around it.
//
//   pnpm --dir src-tauri dev [--piece beethoven-5] [--unit 1] [--port 5174] [--url http://localhost:5174]
//
// Starts Vite in app/ (on 5174, or the next free port when another checkout's dev server holds it), builds the
// shell for that address and runs it. --url uses a dev server that is already running and starts none.
// The engine panel: the tab on the window's right edge, or Ctrl+Shift+E. Dev tools: F12.
import { arg, cargo, DEV_PORT, devEnv, freePort, startVite } from "./lib.mjs";

const given = arg("url", "");
let vite = null;
let url = given;
if (!given) {
  const wanted = Number(arg("port", DEV_PORT));
  const port = await freePort(wanted);
  if (port !== wanted) console.log(`port ${wanted} is taken (another dev server?): the app is served on ${port}`);
  vite = await startVite(port);
  url = vite.url;
}
console.log(`the app: ${url}`);
const pass = [];
for (const name of ["piece", "unit"]) if (arg(name, "")) pass.push(`--${name}`, arg(name, ""));
let code = 0;
try {
  await cargo(["run", "--", ...pass], devEnv(url));
} catch (e) {
  console.error(String(e.message ?? e));
  code = 1;
}
vite?.stop();
process.exit(code);
