// A small pooled particle system: embers rising from accents, expanding rings for bells and gongs, flashes.
// The particles are not scene objects: each kind lives in a Pixi ParticleContainer, which uploads positions, sizes
// and colours as plain buffers. Hundreds of embers in a tutti then cost no transform updates and no garbage.
import { Container, Particle, ParticleContainer, type Texture } from "pixi.js";

type Kind = "ember" | "ring" | "flash";

interface P {
  s: Particle;
  kind: Kind;
  vx: number;
  vy: number;
  age: number;
  life: number;
  scale0: number;
  scale1: number;
  alpha0: number;
  drag: number;
}

export class Particles {
  readonly container = new Container();
  private layers: Record<Kind, ParticleContainer>;
  private spare: Record<Kind, P[]> = { ember: [], ring: [], flash: [] }; // burnt out, ready to be used again
  private alive: P[] = [];
  private seed = 1;

  constructor(tex: { ember: Texture; ring: Texture; glow: Texture }, private max = 900) {
    const layer = (texture: Texture) => {
      const c = new ParticleContainer({ texture, dynamicProperties: { position: true, vertex: true, color: true } });
      c.blendMode = "add";
      this.container.addChild(c);
      return c;
    };
    this.layers = { ember: layer(tex.ember), ring: layer(tex.ring), flash: layer(tex.glow) };
  }

  /** Deterministic pseudo-random numbers (the look of a frame does not depend on Math.random). */
  private rnd(): number {
    this.seed = (this.seed * 1664525 + 1013904223) >>> 0;
    return this.seed / 4294967296;
  }

  /** A particle of this kind: one that burnt out (it stays in its container at alpha 0), or a new one. */
  private take(kind: Kind): P | null {
    if (this.alive.length >= this.max) return null;
    let p = this.spare[kind].pop();
    if (!p) {
      const layer = this.layers[kind];
      const s = new Particle({ texture: layer.texture, anchorX: 0.5, anchorY: 0.5, alpha: 0 });
      layer.addParticle(s);
      p = { s, kind, vx: 0, vy: 0, age: 0, life: 1, scale0: 1, scale1: 1, alpha0: 1, drag: 0 };
    }
    p.age = 0;
    this.alive.push(p);
    return p;
  }

  embers(x: number, y: number, colour: number, count: number, power: number, spread: number): void {
    for (let i = 0; i < count; i++) {
      const p = this.take("ember");
      if (!p) return;
      p.s.tint = colour;
      p.s.x = x + (this.rnd() - 0.5) * spread;
      p.s.y = y + (this.rnd() - 0.5) * spread * 0.3;
      const a = -Math.PI / 2 + (this.rnd() - 0.5) * 1.3;
      const v = (40 + this.rnd() * 90) * power;
      const sc = (0.35 + this.rnd() * 0.45) * Math.min(1.6, 0.6 + power * 0.5);
      p.vx = Math.cos(a) * v;
      p.vy = Math.sin(a) * v;
      p.life = 0.8 + this.rnd() * 1.1;
      p.scale0 = sc;
      p.scale1 = sc * 0.3;
      p.alpha0 = 0.9;
      p.drag = 1.6;
    }
  }

  ring(x: number, y: number, colour: number, r0: number, r1: number, life: number, alpha = 0.8, squash = 0.42): void {
    const p = this.take("ring");
    if (!p) return;
    p.s.tint = colour;
    p.s.x = x;
    p.s.y = y;
    p.vx = 0;
    p.vy = squash; // the ring's height is its width times this
    p.life = life;
    p.scale0 = (r0 * 2) / 256;
    p.scale1 = (r1 * 2) / 256;
    p.alpha0 = alpha;
  }

  flash(x: number, y: number, colour: number, size: number, life = 0.35, alpha = 0.8): void {
    const p = this.take("flash");
    if (!p) return;
    p.s.tint = colour;
    p.s.x = x;
    p.s.y = y;
    p.life = life;
    p.scale0 = size / 256;
    p.scale1 = (size * 1.4) / 256;
    p.alpha0 = alpha;
  }

  update(dt: number): void {
    const alive = this.alive;
    let w = 0;
    for (let i = 0; i < alive.length; i++) {
      const p = alive[i];
      p.age += dt;
      const k = p.age / p.life;
      if (k >= 1) {
        p.s.alpha = 0;
        this.spare[p.kind].push(p);
        continue;
      }
      if (p.kind === "ember") {
        const d = Math.exp(-p.drag * dt);
        p.vx *= d;
        p.vy = p.vy * d - 12 * dt; // embers keep floating up
        p.s.x += p.vx * dt;
        p.s.y += p.vy * dt;
        const sc = p.scale0 + (p.scale1 - p.scale0) * k;
        p.s.scaleX = sc * 0.6;
        p.s.scaleY = sc;
        p.s.alpha = p.alpha0 * (1 - k) * (k < 0.1 ? k * 10 : 1);
      } else if (p.kind === "ring") {
        const e = 1 - (1 - k) * (1 - k); // ease out
        const sc = p.scale0 + (p.scale1 - p.scale0) * e;
        p.s.scaleX = sc;
        p.s.scaleY = sc * p.vy;
        p.s.alpha = p.alpha0 * (1 - k) * (1 - k);
      } else {
        const sc = p.scale0 + (p.scale1 - p.scale0) * k;
        p.s.scaleX = sc;
        p.s.scaleY = sc;
        p.s.alpha = p.alpha0 * (1 - k) * (1 - k);
      }
      alive[w++] = p;
    }
    alive.length = w;
  }

  clear(): void {
    for (const p of this.alive) {
      p.s.alpha = 0;
      this.spare[p.kind].push(p);
    }
    this.alive.length = 0;
  }

  get count(): number {
    return this.alive.length;
  }
}
