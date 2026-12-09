// Stills that come out the same on every run, to compare two versions of the app pixel by pixel.
//
//   pnpm dev                                         # in one terminal
//   pnpm stills --out DIR [--piece the-far-shore] [--size 1920x1080] [--scene hall] [--canvas-only]
//   pnpm stills --compare DIR_A DIR_B [--diff DIR]   # per picture and region: pixels that differ, the largest difference
//
// A screenshot of the playing app is never the same twice: particles depend on which frames the browser drew, and
// candles, rays and mist flicker by the wall clock. Here the piece is paused at each moment and the page's clock is
// replaced: `performance.now()` and the time given to animation frames stand still, and advance by exactly 1/60 s
// for a counted number of frames after each seek (enough for every light to settle), then stand still again. The
// audio clock's timestamp is tied to the same fake clock. What is drawn then depends only on the code and the data.
// It shows everything a paused frame shows (scenery, seats, lit players, labels, the note view, the header); it
// cannot show particles, which only a playing frame throws.
import { chromium } from "playwright-core";
import { mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const arg = (name, dflt) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : dflt;
};
const url = arg("url", "http://localhost:5174/");
const [W, H] = arg("size", "1920x1080").split("x").map(Number);
const pieceId = arg("piece", "the-far-shore");
const scene = arg("scene", "");
const canvasOnly = process.argv.includes("--canvas-only"); // hide the HTML layer: only what WebGL draws
const FRAMES = 300; // 5 s of fake time after each seek

// name, time (s), note-view zoom (s), unit
const MOMENTS = {
  // dawn, the solo cello's theme, the gigue in 6/8, the storm's hammer blows, the stillness, the summit, two minutes
  // of the landfall, the solo violin's last high A
  "the-far-shore": [
    ["far-shore-0020", 20.5, 16, 0], ["far-shore-0045", 45.0, 16, 0], ["far-shore-0148", 148.0, 16, 0], ["far-shore-0187", 187.9, 16, 0],
    ["far-shore-0218", 218.5, 32, 0], ["far-shore-0318", 318.6, 16, 0], ["far-shore-wide", 322.0, 120, 0], ["far-shore-0395", 395.0, 8, 0],
  ],
  "beethoven-5": [["beethoven-0005", 5.6, 16, 0], ["beethoven-0291", 291.0, 16, 0], ["beethoven-0150", 150.0, 120, 0]],
};

const launch = () => chromium.launch({
  channel: process.env.PW_CHANNEL || "chrome", headless: true,
  args: ["--autoplay-policy=no-user-gesture-required", "--enable-gpu", "--ignore-gpu-blocklist", "--use-angle=default"],
});

if (process.argv.includes("--compare")) {
  const i = process.argv.indexOf("--compare");
  const [dirA, dirB] = [resolve(process.argv[i + 1]), resolve(process.argv[i + 2])];
  const diffDir = arg("diff", "");
  if (diffDir) mkdirSync(resolve(diffDir), { recursive: true });
  const names = readdirSync(dirA).filter((f) => f.endsWith(".png") && readdirSync(dirB).includes(f)).sort();
  const browser = await launch();
  const page = await browser.newPage();
  let worst = 0;
  for (const name of names) {
    const [a, b] = [dirA, dirB].map((d) => `data:image/png;base64,${readFileSync(`${d}/${name}`).toString("base64")}`);
    const r = await page.evaluate(async ([ua, ub, wantDiff]) => {
      const load = (u) => new Promise((res, rej) => {
        const im = new Image();
        im.onload = () => res(im);
        im.onerror = rej;
        im.src = u;
      });
      const [ia, ib] = await Promise.all([load(ua), load(ub)]);
      if (ia.width !== ib.width || ia.height !== ib.height) return { error: `sizes differ: ${ia.width}x${ia.height} and ${ib.width}x${ib.height}` };
      const w = ia.width;
      const h = ia.height;
      const data = (im) => {
        const c = new OffscreenCanvas(w, h);
        const g = c.getContext("2d", { willReadFrequently: true });
        g.drawImage(im, 0, 0);
        return g.getImageData(0, 0, w, h).data;
      };
      const [da, db] = [data(ia), data(ib)];
      // the app's layout: header 66 px, the stage 60 % of what is left above the 66 px transport, then the note view
      const stageH = Math.round((h - 66) * 0.6);
      const regions = { header: [0, 66], stage: [66, stageH], "note view": [stageH, h - 66], transport: [h - 66, h] };
      const out = {};
      const diff = wantDiff ? new Uint8ClampedArray(w * h * 4) : null;
      for (const [key, [y0, y1]] of Object.entries(regions)) {
        let n = 0, max = 0, x0 = w, x1 = -1, ya = h, yb = -1;
        for (let y = y0; y < y1; y++) {
          for (let x = 0; x < w; x++) {
            const o = (y * w + x) * 4;
            const d = Math.max(Math.abs(da[o] - db[o]), Math.abs(da[o + 1] - db[o + 1]), Math.abs(da[o + 2] - db[o + 2]));
            if (d) {
              n++;
              if (d > max) max = d;
              if (x < x0) x0 = x;
              if (x > x1) x1 = x;
              if (y < ya) ya = y;
              if (y > yb) yb = y;
              if (diff) { diff[o] = 255; diff[o + 1] = Math.min(255, d * 8); diff[o + 2] = 0; diff[o + 3] = 255; }
            } else if (diff) { diff[o] = da[o] >> 2; diff[o + 1] = da[o + 1] >> 2; diff[o + 2] = da[o + 2] >> 2; diff[o + 3] = 255; }
          }
        }
        out[key] = { n, max, box: n ? [x0, ya, x1, yb] : null, pixels: (y1 - y0) * w };
      }
      let png = null;
      if (diff) {
        const c = new OffscreenCanvas(w, h);
        c.getContext("2d").putImageData(new ImageData(diff, w, h), 0, 0);
        const blob = await c.convertToBlob({ type: "image/png" });
        const bytes = new Uint8Array(await blob.arrayBuffer());
        let s = "";
        for (let k = 0; k < bytes.length; k += 32768) s += String.fromCharCode(...bytes.subarray(k, k + 32768));
        png = btoa(s);
      }
      return { regions: out, png };
    }, [a, b, !!diffDir]);
    if (r.error) {
      console.log(`${name}: ${r.error}`);
      worst = 255;
      continue;
    }
    const parts = Object.entries(r.regions).map(([k, v]) => {
      worst = Math.max(worst, k === "stage" ? v.max : 0);
      return v.n ? `${k} ${v.n} px differ (max ${v.max}/255, in x ${v.box[0]}-${v.box[2]}, y ${v.box[1]}-${v.box[3]})` : `${k} identical`;
    });
    console.log(`${name}: ${parts.join("; ")}`);
    if (r.png) writeFileSync(`${resolve(diffDir)}/${name}`, Buffer.from(r.png, "base64"));
  }
  console.log(`${names.length} pictures compared; the stage ${worst === 0 ? "is identical in all of them" : `differs (largest difference ${worst}/255)`}`);
  await browser.close();
  process.exit(0);
}

const out = resolve(arg("out", "stills"));
mkdirSync(out, { recursive: true });
const browser = await launch();
const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
const errors = [];
page.on("console", (m) => {
  if (m.type() === "error" || m.type() === "warning") errors.push(`${m.type()}: ${m.text()}`);
});
page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
await page.addInitScript(() => {
  const fake = { t: 0, run: 0, step: 1000 / 60 };
  window.__still = fake;
  performance.now = () => 1000 + fake.t;
  const raf = window.requestAnimationFrame.bind(window);
  let frame = -1; // the real frame the fake clock last advanced in (several callbacks may run in one frame)
  window.requestAnimationFrame = (cb) => raf((real) => {
    if (real !== frame) {
      frame = real;
      if (fake.run > 0) {
        fake.run--;
        fake.t += fake.step;
      }
    }
    cb(1000 + fake.t);
  });
  // "the frame audible now is the context's current frame": the same fake clock on the audio side
  AudioContext.prototype.getOutputTimestamp = function () {
    return { contextTime: this.currentTime, performanceTime: performance.now() };
  };
});
const moments = MOMENTS[pieceId] ?? [];
let unit = -1;
for (const [name, t, zoom, u] of moments) {
  if (u !== unit) {
    unit = u;
    await page.goto(`${url}?piece=${encodeURIComponent(pieceId)}${u ? `&unit=${u}` : ""}${scene ? `&scene=${scene}` : ""}`, { waitUntil: "load" });
    await page.waitForFunction(() => document.querySelector(".gate") && !document.querySelector(".gate").hidden, null, { timeout: 120_000 });
    // every font in, then one more layout: a face that arrives after the first layout changes the transport's widths
    await page.evaluate(async () => {
      document.querySelector(".loading").remove();
      await document.fonts.ready;
      window.dispatchEvent(new Event("resize"));
    });
    if (canvasOnly) await page.addStyleTag({ content: ".hud-top, .banner, .lanes, .transport, .debug { visibility: hidden !important; }" });
    await page.waitForTimeout(400);
  }
  await page.evaluate(([tt, z]) => {
    window.__orchestra.setZoom(z);
    window.__orchestra.seek(tt);
  }, [t, zoom]);
  await page.waitForTimeout(500); // the mixer's anchor for the seek arrives
  await page.evaluate((n) => (window.__still.run = n), FRAMES);
  await page.waitForFunction(() => window.__still.run === 0, null, { timeout: 60_000, polling: 100 });
  await page.waitForTimeout(900); // CSS transitions (real time) end
  await page.screenshot({ path: `${out}/${name}.png` });
  console.log(`${name}.png  paused at ${t} s, note view ${zoom} s`);
}
console.log(errors.length ? `console:\n  ${errors.join("\n  ")}` : "console: clean");
await browser.close();
