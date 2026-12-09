import { defineConfig } from "vitest/config";

// The app's data (public/data/) is written by `python music/export/app_export.py` and served as static files.
// Cross-origin isolation (everything the app loads is its own) lets `pnpm perf` measure memory per thread with
// performance.measureUserAgentSpecificMemory(). The app itself does not depend on it.
const isolation = { "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Embedder-Policy": "require-corp" };

export default defineConfig({
  server: { port: 5174, strictPort: true, headers: isolation },
  preview: { port: 5175, strictPort: true, headers: isolation },
  build: { target: "es2022", chunkSizeWarningLimit: 1200 },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
});
