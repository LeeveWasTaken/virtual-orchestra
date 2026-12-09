// Procedural textures (drawn once on a 2D canvas): glows, rings, embers, flames, rays and mist. White, so
// sprites can be tinted with any instrument colour; used with additive blending.
import { Texture } from "pixi.js";

function canvas(w: number, h: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  return [c, c.getContext("2d")!];
}

function radial(size: number, stops: [number, number][]): Texture {
  const [c, g] = canvas(size, size);
  const r = size / 2;
  const grad = g.createRadialGradient(r, r, 0, r, r, r);
  for (const [o, a] of stops) grad.addColorStop(o, `rgba(255,255,255,${a})`);
  g.fillStyle = grad;
  g.fillRect(0, 0, size, size);
  return Texture.from(c);
}

export interface Textures {
  glow: Texture; // wide soft halo
  core: Texture; // a bright point with a short falloff
  ring: Texture; // a thin luminous ring (bell waves, leitmotif halos)
  ember: Texture; // a small elongated spark
  flame: Texture; // a candle flame
  ray: Texture; // a vertical light shaft, bright at the top
  mist: Texture; // a large soft blob
  white: Texture;
}

export function makeTextures(): Textures {
  const glow = radial(256, [[0, 1], [0.12, 0.55], [0.35, 0.18], [0.7, 0.04], [1, 0]]);
  const core = radial(64, [[0, 1], [0.25, 0.9], [0.5, 0.35], [1, 0]]);
  const ringT = (() => {
    const [c, g] = canvas(256, 256);
    const grad = g.createRadialGradient(128, 128, 96, 128, 128, 128);
    grad.addColorStop(0, "rgba(255,255,255,0)");
    grad.addColorStop(0.55, "rgba(255,255,255,0.9)");
    grad.addColorStop(0.75, "rgba(255,255,255,0.25)");
    grad.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = grad;
    g.fillRect(0, 0, 256, 256);
    return Texture.from(c);
  })();
  const ember = (() => {
    const [c, g] = canvas(16, 48);
    const grad = g.createRadialGradient(8, 30, 0, 8, 30, 18);
    grad.addColorStop(0, "rgba(255,255,255,1)");
    grad.addColorStop(0.3, "rgba(255,255,255,0.5)");
    grad.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = grad;
    g.beginPath();
    g.ellipse(8, 26, 6, 20, 0, 0, Math.PI * 2);
    g.fill();
    return Texture.from(c);
  })();
  const flame = (() => {
    const [c, g] = canvas(32, 64);
    const grad = g.createRadialGradient(16, 44, 1, 16, 40, 26);
    grad.addColorStop(0, "rgba(255,255,255,1)");
    grad.addColorStop(0.25, "rgba(255,255,255,0.75)");
    grad.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = grad;
    g.beginPath();
    g.moveTo(16, 4);
    g.bezierCurveTo(24, 26, 28, 44, 16, 60);
    g.bezierCurveTo(4, 44, 8, 26, 16, 4);
    g.fill();
    return Texture.from(c);
  })();
  const ray = (() => {
    const [c, g] = canvas(64, 256);
    const v = g.createLinearGradient(0, 0, 0, 256);
    v.addColorStop(0, "rgba(255,255,255,0.9)");
    v.addColorStop(0.4, "rgba(255,255,255,0.35)");
    v.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = v;
    g.fillRect(0, 0, 64, 256);
    // soften the sides
    g.globalCompositeOperation = "destination-in";
    const h = g.createLinearGradient(0, 0, 64, 0);
    h.addColorStop(0, "rgba(0,0,0,0)");
    h.addColorStop(0.5, "rgba(0,0,0,1)");
    h.addColorStop(1, "rgba(0,0,0,0)");
    g.fillStyle = h;
    g.fillRect(0, 0, 64, 256);
    return Texture.from(c);
  })();
  const mist = radial(256, [[0, 0.5], [0.5, 0.2], [1, 0]]);
  return { glow, core, ring: ringT, ember, flame, ray, mist, white: Texture.WHITE };
}

/** "#E9C46A" -> 0xE9C46A */
export function hex(c: string): number {
  return parseInt(c.slice(1), 16);
}

/** Mix two colours (0 = a, 1 = b). */
export function mix(a: number, b: number, t: number): number {
  const ar = (a >> 16) & 255, ag = (a >> 8) & 255, ab = a & 255;
  const br = (b >> 16) & 255, bg = (b >> 8) & 255, bb = b & 255;
  return (Math.round(ar + (br - ar) * t) << 16) | (Math.round(ag + (bg - ag) * t) << 8) | Math.round(ab + (bb - ab) * t);
}

export const PALETTE = {
  night: 0x04060b,
  vault: 0x0a1220,
  stone: 0x121a26,
  stoneLit: 0x1c2a3a,
  moon: 0x7fe3e6, // moonlit teal
  moonDeep: 0x2a8f9a,
  candle: 0xffc46b, // candle gold
  ember: 0xff8a3d,
  gold: 0xf3cf7a,
  water: 0x06121c,
};
