// A synthetic piece for stress tests: 30 minutes, 30 tracks, in the app's format 2, notes and Opus streams and all.
//
//   pnpm stress [--minutes 30] [--tracks 30] [--id stress-30] [--kbps 96] [--jobs 8] [--seed 5] [--loop]
//
// It is not music: seeded patterns of notes over changing tempos and metres, each note a plain tone (or a noise
// burst for percussion), with rests that last whole sections. What it is good for: a piece as long and as wide as
// a symphony for `pnpm perf --piece stress-30` (memory, drift, a seek storm) and `pnpm decodecheck --piece
// stress-30`, long before a real symphony is rendered. Every track is synthesised straight into ffmpeg (libopus,
// 20 ms frames, the exporter's settings), the .ogg is taken apart into the packet file and its index exactly as
// music/export/opus_stream.py does it, and the silence bitmap, envelopes and bar and beat tables are written the
// way music/export/app_export.py writes them. The same arguments give the same piece (the bytes of the Opus files
// depend on the ffmpeg build).
// Output: public/data/<id>/ (git-ignored, about 0.3 GB) and an entry in public/data/pieces.json. A stub piece.json
// is written beside piece.v2.json so that the Python exporter's index, which lists folders with a piece.json,
// keeps the entry.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { cpus } from "node:os";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { Worker, isMainThread, parentPort, workerData } from "node:worker_threads";

const SR = 48000;
const BLOCK = 4800;
const PACKET = 960;
const ENV_HZ = 50;
const FLOOR_DB = -80;
const SILENT_PEAK = 10 ** (-100 / 20);

function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ------------------------------------------------------------------------------------------ one track (a worker)
const CRC = (() => {
  const t = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let r = i << 24;
    for (let k = 0; k < 8; k++) r = r & 0x80000000 ? (r << 1) ^ 0x04c11db7 : r << 1;
    t[i] = r >>> 0;
  }
  return t;
})();

function oggCrc(page) {
  let c = 0;
  for (let i = 0; i < page.length; i++) c = ((c << 8) ^ CRC[((c >>> 24) & 255) ^ page[i]]) >>> 0;
  return c;
}

/** Samples at 48 kHz in one Opus packet, from its TOC byte (RFC 6716 section 3.1). */
function tocSamples(pkt) {
  const config = pkt[0] >> 3;
  const frame = config < 12 ? [480, 960, 1920, 2880][config % 4] : config < 16 ? [480, 960][config % 2] : [120, 240, 480, 960][config % 4];
  const code = pkt[0] & 3;
  return frame * (code === 0 ? 1 : code === 3 ? pkt[1] & 63 : 2);
}

/** Ogg Opus -> packets, OpusHead, pre-skip, final granule; every page's CRC is checked (opus_stream.py: demux). */
function demux(data) {
  const packets = [];
  let partial = [];
  let pos = 0;
  let final = 0;
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  while (pos < data.length) {
    if (data[pos] !== 0x4f || data[pos + 1] !== 0x67 || data[pos + 2] !== 0x67 || data[pos + 3] !== 0x53) throw new Error(`no Ogg capture pattern at byte ${pos}`);
    const granule = Number(view.getBigInt64(pos + 6, true));
    const crc = view.getUint32(pos + 22, true);
    const nseg = data[pos + 26];
    const body = pos + 27 + nseg;
    let size = 0;
    for (let i = 0; i < nseg; i++) size += data[pos + 27 + i];
    const page = data.slice(pos, body + size);
    page[22] = page[23] = page[24] = page[25] = 0;
    if (oggCrc(page) !== crc) throw new Error(`CRC mismatch on the page at byte ${pos}`);
    let p = body;
    let acc = 0;
    for (let i = 0; i < nseg; i++) {
      const lv = data[pos + 27 + i];
      acc += lv;
      if (lv < 255) {
        partial.push(data.subarray(p, p + acc));
        packets.push(partial.length === 1 ? partial[0] : Buffer.concat(partial));
        partial = [];
        p += acc;
        acc = 0;
      }
    }
    if (acc) partial.push(data.subarray(p, p + acc)); // the packet continues on the next page
    if (granule !== -1) final = granule;
    pos = body + size;
  }
  if (partial.length) throw new Error("the stream ends inside a packet");
  const [head, tags, ...audio] = packets;
  if (head.subarray(0, 8).toString("latin1") !== "OpusHead" || tags.subarray(0, 8).toString("latin1") !== "OpusTags") throw new Error("not an Ogg Opus stream");
  for (const p of audio) if (tocSamples(p) !== PACKET) throw new Error(`a packet of ${tocSamples(p)} samples; the stream format needs ${PACKET} each`);
  const preSkip = head[10] | (head[11] << 8);
  if (!(final > (audio.length - 1) * PACKET && final <= audio.length * PACKET)) throw new Error(`final granule ${final} outside the last packet`);
  return { head, audio, preSkip, final };
}

/** Synthesise one track second by second into ffmpeg, then write its packet file, index and measurements. */
async function renderTrack({ track, notes, frames, dir, kbps, seed }) {
  const rand = rng(seed);
  // one period of the track's timbre (a few partials), read with a phase accumulator
  const N = 4096;
  const table = new Float32Array(N + 1);
  const partials = track.partials;
  for (let i = 0; i <= N; i++) {
    let v = 0;
    for (let h = 0; h < partials.length; h++) v += partials[h] * Math.sin((2 * Math.PI * (h + 1) * i) / N);
    table[i] = v;
  }
  const noise = new Float32Array(SR);
  for (let i = 0; i < SR; i++) noise[i] = rand() * 2 - 1;
  const panL = Math.cos(((track.seat.x * 0.8 + 1) * Math.PI) / 4);
  const panR = Math.sin(((track.seat.x * 0.8 + 1) * Math.PI) / 4);
  const ogg = resolve(dir, `${track.id}.ogg`);
  const ff = spawn("ffmpeg", ["-hide_banner", "-v", "error", "-y", "-f", "f32le", "-ar", String(SR), "-ac", "2", "-i", "pipe:0", "-map_metadata", "-1",
    "-c:a", "libopus", "-b:a", `${kbps}k`, "-vbr", "on", "-compression_level", "10", "-application", "audio", "-frame_duration", "20",
    "-fflags", "+bitexact", "-flags:a", "+bitexact", ogg], { stdio: ["pipe", "ignore", "inherit"] });
  const done = new Promise((res, rej) => ff.on("close", (code) => (code === 0 ? res() : rej(new Error(`ffmpeg exited with ${code} on ${track.id}`)))));
  const nb = Math.ceil(frames / BLOCK);
  const silence = new Uint8Array(Math.ceil(nb / 8));
  const blockPeak = new Float32Array(nb);
  const env = new Uint8Array(Math.ceil((frames / SR) * ENV_HZ));
  const power = new Float32Array(Math.ceil((frames / SR) * 4)); // per 0.25 s, for the overview
  let peak = 0;
  let energy = 0;
  let next = 0; // next note to start
  const voices = [];
  const CH = SR; // a second at a time
  for (let f0 = 0; f0 < frames; f0 += CH) {
    const n = Math.min(CH, frames - f0);
    const buf = new Float32Array(n * 2);
    while (next < notes.length && notes[next].start * SR < f0 + n) {
      const nt = notes[next++];
      const a = (0.02 + 0.1 * (nt.velocity / 127) ** 1.5) * track.level;
      voices.push({
        at: Math.round(nt.start * SR), len: Math.max(480, Math.round((nt.duration + nt.release) * SR)), hold: Math.round(nt.duration * SR),
        inc: (440 * 2 ** ((nt.pitch - 69) / 12) * N) / SR, phase: rand() * N, amp: a, decay: nt.decay, noise: !track.pitched, np: Math.floor(rand() * SR),
      });
    }
    for (let v = voices.length - 1; v >= 0; v--) {
      const vo = voices[v];
      const i0 = Math.max(0, vo.at - f0);
      const i1 = Math.min(n, vo.at + vo.len - f0);
      const rel = Math.max(1, vo.len - vo.hold);
      for (let i = i0; i < i1; i++) {
        const k = f0 + i - vo.at; // frames into the note
        // 5 ms attack, an exponential decay for struck notes, a linear release after the hold
        let e = k < 240 ? k / 240 : 1;
        if (vo.decay > 0) e *= Math.exp(-k / (vo.decay * SR));
        if (k > vo.hold) e *= 1 - (k - vo.hold) / rel;
        let s;
        if (vo.noise) s = noise[(vo.np + k) % SR];
        else {
          const ph = (vo.phase + k * vo.inc) % N;
          const j = ph | 0;
          s = table[j] + (table[j + 1] - table[j]) * (ph - j);
        }
        s *= e * vo.amp;
        buf[2 * i] += s * panL;
        buf[2 * i + 1] += s * panR;
      }
      if (vo.at + vo.len <= f0 + n) voices.splice(v, 1);
    }
    for (let i = 0; i < n; i++) {
      const a = Math.max(Math.abs(buf[2 * i]), Math.abs(buf[2 * i + 1]));
      const f = f0 + i;
      const b = (f / BLOCK) | 0;
      if (a > blockPeak[b]) blockPeak[b] = a;
      if (a > peak) peak = a;
      const e2 = buf[2 * i] * buf[2 * i] + buf[2 * i + 1] * buf[2 * i + 1];
      energy += e2;
      power[(f / (SR / 4)) | 0] += e2;
    }
    // the envelope: RMS per 20 ms, as dBFS in a byte (0 = the floor, 255 = full scale)
    for (let w = 0; w * (SR / ENV_HZ) < n; w++) {
      let e2 = 0;
      const a = w * (SR / ENV_HZ);
      const z = Math.min(n, a + SR / ENV_HZ);
      for (let i = a; i < z; i++) e2 += buf[2 * i] * buf[2 * i] + buf[2 * i + 1] * buf[2 * i + 1];
      const db = 10 * Math.log10(e2 / (2 * (z - a)) + 1e-30);
      env[Math.round(f0 / (SR / ENV_HZ)) + w] = Math.round(255 * Math.min(1, Math.max(0, (db - FLOOR_DB) / -FLOOR_DB)));
    }
    const bytes = Buffer.from(buf.buffer, buf.byteOffset, buf.byteLength);
    if (!ff.stdin.write(bytes)) await new Promise((res) => ff.stdin.once("drain", res));
  }
  ff.stdin.end();
  await done;
  let silentBlocks = 0;
  for (let b = 0; b < nb; b++) {
    if (blockPeak[b] < SILENT_PEAK) {
      silence[b >> 3] |= 1 << (b & 7);
      silentBlocks++;
    }
  }
  const st = demux(readFileSync(ogg));
  if (st.final - st.preSkip !== frames) throw new Error(`${track.id}: the stream holds ${st.final - st.preSkip} frames, wanted ${frames}`);
  const sizes = new Uint16Array(st.audio.length);
  let bytes = 0;
  st.audio.forEach((p, i) => (bytes += sizes[i] = p.length));
  writeFileSync(resolve(dir, `${track.id}.packets`), Buffer.concat(st.audio));
  const idx = Buffer.alloc(sizes.length * 2);
  sizes.forEach((s, i) => idx.writeUInt16LE(s, i * 2));
  writeFileSync(resolve(dir, `${track.id}.idx`), idx);
  return {
    id: track.id, env: Buffer.from(env).toString("base64"), power,
    peakDb: 20 * Math.log10(peak + 1e-30), rmsDb: 10 * Math.log10(energy / (2 * frames) + 1e-30),
    audio: {
      file: `audio/${track.id}.ogg`, packets: `audio/${track.id}.packets`, index: `audio/${track.id}.idx`, packetCount: sizes.length, packetSamples: 960,
      preSkip: st.preSkip, finalGranule: st.final, opusHead: st.head.toString("base64"), silence: Buffer.from(silence).toString("base64"), silentBlocks, bytes,
    },
  };
}

if (!isMainThread) {
  renderTrack(workerData).then((r) => parentPort.postMessage(r), (e) => { throw e; });
} else {
  await main();
}

// ------------------------------------------------------------------------------------------ the piece
async function main() {
  const arg = (name, dflt) => {
    const i = process.argv.indexOf(`--${name}`);
    return i > 0 ? process.argv[i + 1] : dflt;
  };
  const minutes = Number(arg("minutes", "30"));
  const nTracks = Number(arg("tracks", "30"));
  const id = arg("id", `stress-${minutes}`);
  const kbps = Number(arg("kbps", "96"));
  const jobs = Number(arg("jobs", String(Math.max(1, Math.min(8, cpus().length - 2)))));
  const seed = Number(arg("seed", "5"));
  const loop = process.argv.includes("--loop");
  const here = dirname(fileURLToPath(import.meta.url));
  const out = resolve(arg("out", resolve(here, "../public/data")));
  const dir = resolve(out, id);
  mkdirSync(resolve(dir, "audio"), { recursive: true });
  const rand = rng(seed);
  const pick = (a) => a[Math.floor(rand() * a.length)];

  // ---- the orchestra: [id, name, short, family, stem, players, pitched, lowest, highest, visual, partials, level, kind]
  const families = [
    { id: "bells", label: "Bells", colour: "#D9ECFF", order: 1 }, { id: "woodwinds", label: "Woodwinds", colour: "#7CCB8F", order: 2 },
    { id: "brass", label: "Brass", colour: "#EE7A3B", order: 3 }, { id: "percussion", label: "Percussion", colour: "#E0435A", order: 4 },
    { id: "keys", label: "Harp & Keys", colour: "#3FC8D4", order: 5 }, { id: "choir", label: "Choir", colour: "#B7A6F2", order: 5.5 },
    { id: "strings", label: "Strings", colour: "#E9C46A", order: 6 },
  ];
  const W = [1, 0.5, 0.25, 0.12];
  const B = [1, 0.7, 0.5, 0.35, 0.2];
  const S = [1, 0.6, 0.4, 0.25, 0.15, 0.08];
  const roster = [
    ["tubular_bells", "Tubular Bells", "Chimes", "bells", "synth", 1, true, 60, 77, "chimes", [1, 0.3, 0.6], 0.9, "bell"],
    ["glockenspiel", "Glockenspiel", "Glock", "bells", "synth", 1, true, 79, 103, "mallets", [1, 0.1, 0.3], 0.6, "bell"],
    ["piccolo", "Piccolo", "Picc", "woodwinds", "high", 1, true, 74, 100, "section", W, 0.6, "melody"],
    ["flutes", "Flutes", "Fl", "woodwinds", "high", 2, true, 62, 93, "section", W, 0.8, "melody"],
    ["oboes", "Oboes", "Ob", "woodwinds", "high", 2, true, 60, 88, "section", S, 0.7, "melody"],
    ["clarinets", "Clarinets", "Cl", "woodwinds", "high", 2, true, 52, 86, "section", [1, 0.1, 0.6, 0.1, 0.3], 0.8, "inner"],
    ["bassoons", "Bassoons", "Bsn", "woodwinds", "high", 2, true, 36, 67, "section", S, 0.9, "bass"],
    ["contrabassoon", "Contrabassoon", "Cbsn", "woodwinds", "low", 1, true, 24, 48, "section", S, 1.0, "bass"],
    ["horns_1", "Horns I & II", "Hn 1-2", "brass", "low", 2, true, 43, 74, "section", B, 0.9, "pad"],
    ["horns_2", "Horns III & IV", "Hn 3-4", "brass", "low", 2, true, 38, 70, "section", B, 0.9, "pad"],
    ["trumpets", "Trumpets", "Tpt", "brass", "low", 3, true, 55, 82, "section", S, 0.8, "fanfare"],
    ["trombones", "Trombones", "Tbn", "brass", "low", 2, true, 40, 67, "section", B, 0.9, "pad"],
    ["bass_trombone", "Bass Trombone", "B.Tbn", "brass", "low", 1, true, 34, 58, "section", B, 1.0, "bass"],
    ["tuba", "Tuba", "Tuba", "brass", "low", 1, true, 28, 53, "section", B, 1.0, "bass"],
    ["timpani", "Timpani", "Timp", "percussion", "perc", 4, true, 41, 53, "kettles", [1, 0.5, 0.2], 1.4, "timpani"],
    ["bass_drum", "Bass Drum", "B.D.", "percussion", "perc", 1, false, 36, 36, "drums", [1], 1.2, "drum"],
    ["cymbals", "Cymbals", "Cym", "percussion", "perc", 2, false, 49, 49, "cymbals", [1], 0.7, "crash"],
    ["triangle", "Triangle", "Tri", "percussion", "perc", 1, false, 81, 81, "sparkle", [1], 0.3, "tick"],
    ["harp", "Harp", "Harp", "keys", "keys", 1, true, 36, 91, "harp", [1, 0.4, 0.15], 0.9, "arpeggio"],
    ["celesta", "Celesta", "Cel", "keys", "keys", 1, true, 60, 96, "sparkle", [1, 0.2, 0.3], 0.6, "arpeggio"],
    ["piano_concert", "Piano", "Pno", "keys", "keys", 1, true, 28, 96, "piano", [1, 0.5, 0.3, 0.15], 0.9, "arpeggio"],
    ["sopranos", "Sopranos", "S", "choir", "choir", 8, true, 60, 81, "choir", W, 0.8, "voice"],
    ["altos", "Altos", "A", "choir", "choir", 8, true, 55, 74, "choir", W, 0.8, "voice"],
    ["tenors", "Tenors", "T", "choir", "choir", 6, true, 48, 69, "choir", W, 0.8, "voice"],
    ["basses_choir", "Basses (choir)", "B", "choir", "choir", 6, true, 40, 62, "choir", W, 0.9, "voice"],
    ["violins_1", "Violins I", "Vn I", "strings", "high", 14, true, 55, 100, "section", S, 0.9, "melody"],
    ["violins_2", "Violins II", "Vn II", "strings", "high", 12, true, 55, 93, "section", S, 0.9, "inner"],
    ["violas", "Violas", "Va", "strings", "high", 10, true, 48, 84, "section", S, 0.9, "inner"],
    ["cellos", "Cellos", "Vc", "strings", "low", 8, true, 36, 76, "section", S, 1.0, "bass"],
    ["basses", "Double Basses", "Cb", "strings", "low", 6, true, 28, 55, "section", S, 1.1, "bass"],
  ];
  if (nTracks > roster.length || nTracks < 1) throw new Error(`--tracks 1..${roster.length}`);
  // fewer tracks: keep a spread over the families
  const chosen = nTracks === roster.length ? roster : Array.from({ length: nTracks }, (_, i) => roster[Math.floor((i * roster.length) / nTracks)]);
  const hexOf = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
  const shade = (c, k, n) => {
    const t = n > 1 ? (k / (n - 1)) * 0.45 - 0.2 : 0;
    return "#" + hexOf(c).map((v) => Math.round(Math.min(255, Math.max(0, t > 0 ? v + (255 - v) * t : v * (1 + t)))).toString(16).padStart(2, "0")).join("").toUpperCase();
  };
  // seats: a classical layout, row by row from the front (strings) to the back (percussion, choir above)
  const rows = { strings: [0.26, 0], woodwinds: [0.52, 0], keys: [0.4, 0], brass: [0.74, 0], percussion: [0.96, 0], bells: [1.12, 0.1], choir: [1.2, 0.28] };
  const tracks = chosen.map(([tid, name, short, family, stem, players, pitched, lo, hi, visual, partials, level, kind], i) => {
    const mates = chosen.filter((r) => r[3] === family);
    const k = mates.findIndex((r) => r[0] === tid);
    const n = mates.length;
    const span = family === "keys" ? 0.5 : 0.82;
    const x = n > 1 ? -span + (2 * span * k) / (n - 1) : 0;
    const [z, y] = rows[family];
    return {
      id: tid, name, short, instrument: tid, family, colour: shade(families.find((f) => f.id === family).colour, k, n), stem, players, pitched,
      pitchRange: [lo, hi], keymap: null, seat: { x: Math.round((family === "keys" ? x - 0.25 : x) * 1e4) / 1e4, y, z: z + (k % 2) * 0.05, pan: x * 0.6, depth: z, width: 0.4, send: null },
      visual, _partials: partials, _level: level, _kind: kind, _index: i,
    };
  });
  const stems = [["synth", "Bells", null], ["keys", "Harp & keys", null], ["choir", "Choir", null], ["low", "Low strings & brass", [0.12, 0.3]],
    ["high", "High strings & winds", [0.3, 0.5]], ["perc", "Percussion", [0.62, 0.88]]]
    .map(([sid, label, fade]) => ({ id: sid, label, fade, tracks: tracks.filter((t) => t.stem === sid).map((t) => t.id) }));

  // ---- time: sections with their own tempo and metre (one of them speeds up bar by bar), until the minutes are full
  const total = minutes * 60;
  const plan = [
    ["Allegro con brio", "intro", 108, 2], ["Andante", "build", 72, 3], ["Scherzo", "build", 132, 3], ["Allegro", "climax", 120, 4],
    ["Adagio", "resolution", 60, 4], ["Vivace", "build", 144, 2], ["Tempo di marcia", "climax", 96, 4], ["Largo", "resolution", 54, 3],
  ];
  const keysPlan = ["C minor", "A♭ major", "C minor", "C major", "F minor", "E♭ major", "C major", "C minor"];
  const tonic = { "C minor": 0, "A♭ major": 8, "C major": 0, "F minor": 5, "E♭ major": 3 };
  const bars = { n: [], t: [], qpm: [], sig: [] };
  const beats = { t: [], bar: [] };
  const sections = [];
  const keys = [];
  const barInfo = []; // per bar: section, beats, tonic, minor, level 0..1
  let t = 0;
  for (let si = 0; t < total - 20; si++) {
    const [title, role, qpm0, bpb] = plan[si % plan.length];
    const want = Math.min(total - t, 110 + rand() * 80); // two to three minutes
    const start = t;
    const startBar = bars.n.length + 1;
    const accel = si % plan.length === 5; // the Vivace speeds up from 120 to 152
    const key = keysPlan[si % keysPlan.length];
    for (let k = 0; t - start < want - 1e-9; k++) {
      const frac = (t - start) / want;
      const qpm = accel ? Math.round(120 + 32 * frac) : qpm0;
      const beat = 60 / qpm;
      if (t + bpb * beat > total + 1e-9) break;
      const bi = bars.n.length;
      bars.n.push(bi + 1);
      bars.t.push(Math.round(t * 1e6) / 1e6);
      bars.qpm.push(qpm);
      bars.sig.push(`${bpb}/4`);
      for (let b = 0; b < bpb; b++) {
        beats.t.push(Math.round((t + b * beat) * 1e6) / 1e6);
        beats.bar.push(bi);
      }
      // dynamics: an arch inside the section, louder where the role is a climax
      const lvl = Math.min(1, Math.max(0.15, (role === "climax" ? 0.75 : role === "build" ? 0.5 : 0.35) + 0.3 * Math.sin(Math.PI * frac) + 0.1 * (rand() - 0.5)));
      barInfo.push({ section: sections.length, beats: bpb, beat, t, tonic: tonic[key], minor: key.endsWith("minor"), level: lvl, k });
      t += bpb * beat;
    }
    const letter = String.fromCharCode(65 + (sections.length % 26));
    sections.push({ name: `${letter} ${title}`, letter, title, role, start: Math.round(start * 1e6) / 1e6, end: Math.round(t * 1e6) / 1e6, startBar, endBar: bars.n.length });
    keys.push({ start: Math.round(start * 1e6) / 1e6, bar: startBar, label: key, detail: "" });
  }
  const frames = Math.ceil((t * SR) / BLOCK) * BLOCK; // a whole number of blocks: a little room after the last bar
  const length = frames / SR;
  sections[sections.length - 1].end = length;

  // ---- harmony: a chord per bar, from a few progressions in the section's key
  const NAMES = ["C", "D♭", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B"];
  const progs = { minor: [[0, "m"], [5, "m"], [7, ""], [0, "m"], [8, ""], [3, ""], [5, "m"], [7, "7"]], major: [[0, ""], [5, ""], [7, ""], [9, "m"], [2, "m"], [7, "7"], [0, ""], [5, ""]] };
  const harmony = barInfo.map((b, i) => {
    const [deg, q] = progs[b.minor ? "minor" : "major"][b.k % 8];
    const root = (b.tonic + deg) % 12;
    b.root = root;
    b.third = q === "m" ? 3 : 4;
    b.seventh = q === "7";
    const label = NAMES[root] + q;
    return { start: bars.t[i], end: i + 1 < bars.t.length ? bars.t[i + 1] : Math.round(t * 1e6) / 1e6, bar: bars.n[i], beat: 0, chord: label, label, bass: NAMES[root], slash: "" };
  });

  // ---- notes: each track plays its kind of figure in the sections it is in, and rests in the others
  const ARTS = ["aah", "hit", "legato", "marcato", "pizzicato", "roll", "staccato", "sustain", "tremolo"];
  const art = (a) => ARTS.indexOf(a);
  const exprCurves = [[[0, 0.6], [1, 1]], [[0, 1], [1, 0.55]], [[0, 0.55], [0.5, 1], [1, 0.6]]]; // scaled to the note below
  const curves = [];
  const curveOf = (shape, dur) => {
    curves.push(exprCurves[shape].map(([x, v]) => [Math.round(x * dur * 1e4) / 1e4, v]));
    return curves.length - 1;
  };
  const all = [];
  const tone = (b, range, octaveBias) => {
    // a chord tone inside the track's range
    const pcs = [b.root, b.root + b.third, b.root + 7].concat(b.seventh ? [b.root + 10] : []);
    const [lo, hi] = range;
    const centre = lo + (hi - lo) * octaveBias;
    let best = lo;
    let bestD = 1e9;
    for (const pc of pcs) {
      for (let p = lo; p <= hi; p++) {
        if ((p - pc) % 12 !== 0) continue;
        const d = Math.abs(p - centre) + rand() * 6;
        if (d < bestD) {
          bestD = d;
          best = p;
        }
      }
    }
    return best;
  };
  for (const tr of tracks) {
    // which sections this track plays: everybody in a climax (the tutti is the worst case for the ring: every track
    // sounding at once), the strings nearly always, the others in about half of the rest
    const plays = sections.map((s) => {
      if (s.role === "climax") return true;
      const p = tr.family === "strings" ? 0.92 : tr._kind === "melody" || tr._kind === "inner" ? 0.7 : tr.family === "choir" ? 0.4
        : tr.family === "brass" ? 0.45 : tr.family === "percussion" ? 0.35 : 0.5;
      return rand() < p;
    });
    const add = (bar, beatPos, beatsLong, pitch, a, vel, o = {}) => {
      const b = barInfo[bar];
      const start = b.t + beatPos * b.beat;
      const duration = Math.max(0.04, beatsLong * b.beat * (o.gate ?? 0.92));
      const n = {
        track: tr._index, pitch, start: Math.round(start * 1e4) / 1e4, duration: Math.round(duration * 1e4) / 1e4, velocity: Math.round(Math.min(127, Math.max(12, vel))),
        articulation: art(a), expr: o.shape !== undefined && duration > 0.8 ? curveOf(o.shape, duration) : -1, motif: -1, cell: -1,
        release: o.release ?? 0.06, decay: o.decay ?? 0,
      };
      all.push(n);
      return n;
    };
    for (let bar = 0; bar < barInfo.length; bar++) {
      const b = barInfo[bar];
      if (!plays[b.section]) continue;
      const v = 30 + 85 * b.level;
      const loud = b.level > 0.6;
      switch (tr._kind) {
        case "melody": {
          // sixteenths, eighths and quarters walking through chord tones, a long note now and then
          for (let q = 0; q < b.beats; ) {
            const len = rand() < 0.1 ? Math.min(b.beats - q, 2) : rand() < 0.35 ? 0.25 : rand() < 0.7 ? 0.5 : 1;
            if (rand() < 0.88) add(bar, q, len, tone(b, tr.pitchRange, 0.45 + 0.4 * rand()), len >= 2 ? "legato" : rand() < 0.3 ? "staccato" : "legato", v + 10 * (rand() - 0.5), { gate: len < 1 && rand() < 0.4 ? 0.5 : 0.95, shape: len >= 2 ? Math.floor(rand() * 3) : undefined });
            q += len;
          }
          break;
        }
        case "inner": {
          // repeated chord tones: tremolo in loud bars, off-beat eighths otherwise
          if (loud && rand() < 0.4) add(bar, 0, b.beats, tone(b, tr.pitchRange, 0.5), "tremolo", v, { shape: Math.floor(rand() * 3) });
          else for (let q = 0; q < b.beats; q += 0.25) if (rand() < 0.75) add(bar, q, 0.25, tone(b, tr.pitchRange, 0.4), "staccato", v - 8, { gate: 0.6 });
          break;
        }
        case "bass": {
          if (rand() < 0.35) add(bar, 0, b.beats, tone(b, tr.pitchRange, 0.2), "sustain", v, { shape: 2 });
          else for (let q = 0; q < b.beats; q++) if (q === 0 || rand() < 0.6) add(bar, q, 1, tone(b, tr.pitchRange, 0.25), tr.family === "strings" && !loud && rand() < 0.3 ? "pizzicato" : "marcato", v, { gate: 0.8 });
          break;
        }
        case "pad": {
          if (bar % 2 === 0 || loud) add(bar, 0, b.beats, tone(b, tr.pitchRange, 0.5), "sustain", v - 6, { shape: loud ? 0 : 2 });
          break;
        }
        case "fanfare": {
          if (!loud && barInfo[bar].k % 4 !== 0) break;
          for (const [q, len] of b.beats === 3 ? [[0, 0.5], [0.5, 0.5], [1, 2]] : [[0, 0.75], [0.75, 0.25], [1, 1]]) add(bar, q, len, tone(b, tr.pitchRange, 0.6), "marcato", v + 8, { gate: 0.85 });
          break;
        }
        case "voice": {
          if (bar % 2 === 0) add(bar, 0, b.beats * (bar + 1 < barInfo.length && barInfo[bar + 1].section === b.section ? 2 : 1), tone(b, tr.pitchRange, 0.5), "aah", v - 10, { shape: 2, release: 0.25 });
          break;
        }
        case "arpeggio": {
          if (loud || rand() < 0.6) for (let q = 0; q < b.beats; q += 0.25) add(bar, q, 0.25, tone(b, tr.pitchRange, 0.15 + (0.7 * q) / b.beats), "sustain", v - 6, { gate: 1, decay: 0.7, release: 0.5 });
          break;
        }
        case "bell": {
          if (loud ? bar % 2 === 0 : bar % 4 === 0 && rand() < 0.7) add(bar, 0, 1, tone(b, tr.pitchRange, 0.5), "hit", v, { decay: 1.4, release: 2.5 });
          break;
        }
        case "timpani": {
          if (loud && rand() < 0.25) add(bar, 0, b.beats, 36 + ((b.root + 5) % 12) + 5, "roll", v, { shape: 0 });
          else for (const q of [0, b.beats - 1]) if (q === 0 || loud) add(bar, q, 1, (q === 0 ? b.root : b.root + 7) % 12 + 41, "hit", v + 6, { decay: 0.45, release: 0.6 });
          break;
        }
        case "drum": {
          if (loud || b.k % 4 === 0) add(bar, 0, 1, 36, "hit", v + 10, { decay: 0.25, release: 0.5 });
          break;
        }
        case "crash": {
          if (b.k % (loud ? 2 : 8) === 0) add(bar, 0, 2, 49, "hit", v + 10, { decay: 0.9, release: 2 });
          break;
        }
        case "tick": {
          for (let q = 0; q < b.beats; q++) if (rand() < 0.5) add(bar, q, 0.25, 81, "hit", v - 20, { decay: 0.12, release: 0.3 });
          break;
        }
      }
    }
  }
  all.sort((a, b) => a.start - b.start || a.track - b.track || a.pitch - b.pitch);
  // ---- a motif every 16 bars or so: short-short-short-long on one melodic track (its notes get marked)
  const motifs = [];
  const melodic = tracks.filter((tr) => ["melody", "inner", "fanfare"].includes(tr._kind));
  const byTrackStart = new Map(tracks.map((tr) => [tr._index, all.map((n, i) => [n, i]).filter(([n]) => n.track === tr._index)]));
  for (let bar = 8; bar < barInfo.length - 2 && melodic.length; bar += 12 + Math.floor(rand() * 9)) {
    const tr = pick(melodic);
    const t0 = bars.t[bar];
    const t1 = bars.t[bar + 1];
    const hit = byTrackStart.get(tr._index).filter(([n]) => n.start >= t0 - 1e-6 && n.start < t1).slice(0, 4);
    if (hit.length < 3) continue;
    const last = hit[hit.length - 1][0];
    const statement = motifs.length % 4 === 0;
    for (const [n] of hit) {
      if (statement) n.motif = motifs.length;
      else n.cell = motifs.length;
    }
    motifs.push({
      kind: statement ? "statement" : "motif", label: statement ? `Statement ${Math.floor(motifs.length / 4) + 1}` : "Motif", form: `four notes in the ${tr.name.toLowerCase()}`,
      key: keys[barInfo[bar].section].label, bar: bars.n[bar], bell: false, start: Math.round((t0 - 0.01) * 1e4) / 1e4, end: Math.round((last.start + last.duration) * 1e4) / 1e4,
      tracks: [tr.id], matchedTracks: [tr.id], matched: true, notes: hit.map(([, i]) => i),
    });
  }
  const cols = { id: [], track: [], pitch: [], start: [], duration: [], velocity: [], articulation: [], expr: [], motif: [], cell: [] };
  all.forEach((n, i) => {
    cols.id.push(i);
    for (const k of ["track", "pitch", "start", "duration", "velocity", "articulation", "expr", "motif", "cell"]) cols[k].push(n[k]);
  });

  // ---- the audio: one worker per track, a few at a time
  console.log(`${id}: ${(length / 60).toFixed(2)} min, ${tracks.length} tracks, ${all.length} notes, ${bars.n.length} bars in ${sections.length} sections, ${motifs.length} motifs; encoding with ${jobs} jobs ...`);
  const t0 = Date.now();
  const results = new Array(tracks.length);
  let nextTrack = 0;
  let finished = 0;
  await Promise.all(Array.from({ length: jobs }, async () => {
    while (nextTrack < tracks.length) {
      const i = nextTrack++;
      const tr = tracks[i];
      const notes = byTrackStart.get(i).map(([n]) => n);
      results[i] = await new Promise((res, rej) => {
        const w = new Worker(fileURLToPath(import.meta.url), {
          workerData: { track: { id: tr.id, pitched: tr.pitched, seat: tr.seat, partials: tr._partials, level: tr._level }, notes, frames, dir: resolve(dir, "audio"), kbps, seed: seed * 1000 + i },
        });
        w.once("message", res);
        w.once("error", rej);
      });
      process.stdout.write(`\r  ${++finished} / ${tracks.length} tracks (${results[i].id})        `);
    }
  }));
  process.stdout.write("\n");
  // the overview: the summed power of all tracks, 4 values a second
  const nOv = results[0].power.length;
  const overview = Array.from({ length: nOv }, (_, k) => {
    let p = 0;
    for (const r of results) p += r.power[k];
    return Math.round(10 * Math.log10(p / (2 * (SR / 4)) + 1e-12) * 10) / 10;
  });

  const piece = {
    format: 2, id, title: `Stress Test, ${minutes} Minutes`, subtitle: `synthetic · ${tracks.length} tracks`, composer: "scripts/make-stress-piece.mjs", kind: "user",
    version: `seed ${seed}`, source: "app/scripts/make-stress-piece.mjs", loop, sampleRate: SR, scene: "nave", key: keys[0].label, families,
    tracks: tracks.map((tr, i) => {
      const o = Object.fromEntries(Object.entries(tr).filter(([k]) => !k.startsWith("_")));
      return { ...o, lufs: Math.round(results[i].rmsDb * 100) / 100, peakDb: Math.round(results[i].peakDb * 100) / 100 };
    }),
    stems, articulations: ARTS, exprCurves: curves,
    units: [{
      id, title: `Stress Test, ${minutes} Minutes`, frames, length,
      timeline: { bars, beats, end: length }, sections, keys, harmony, motifs, notes: cols,
      audio: { codec: "opus", blockFrames: BLOCK, prerollPackets: 50, tracks: Object.fromEntries(results.map((r) => [r.id, r.audio])) },
      envelopes: { hz: ENV_HZ, floorDb: FLOOR_DB, tracks: Object.fromEntries(results.map((r) => [r.id, r.env])) },
      overview: { hz: 4, db: overview },
    }],
  };
  writeFileSync(resolve(dir, "piece.v2.json"), JSON.stringify(piece) + "\n");
  // the Python exporter's index lists folders that hold a piece.json: leave it one, so the entry survives an export
  writeFileSync(resolve(dir, "piece.json"), JSON.stringify({ format: 1, id, title: piece.title, subtitle: piece.subtitle, stub: "a format-2 piece; see piece.v2.json" }) + "\n");
  const indexFile = resolve(out, "pieces.json");
  const index = existsSync(indexFile) ? JSON.parse(readFileSync(indexFile, "utf8")) : [];
  const entry = { id, title: piece.title, subtitle: piece.subtitle, path: `${id}/piece.json`, pathV2: `${id}/piece.v2.json` };
  const at = index.findIndex((p) => p.id === id);
  if (at >= 0) index[at] = entry;
  else index.push(entry);
  index.sort((a, b) => (a.id < b.id ? -1 : 1));
  writeFileSync(indexFile, JSON.stringify(index, null, 1) + "\n");
  const bytes = results.reduce((s, r) => s + r.audio.bytes, 0);
  const silent = results.reduce((s, r) => s + r.audio.silentBlocks, 0);
  const nb = Math.ceil(frames / BLOCK);
  console.log(`  ${(bytes / 2 ** 20).toFixed(0)} MB of packets (${((bytes * 8) / length / tracks.length / 1000).toFixed(0)} kbps a track on average), ` +
    `${((100 * silent) / (nb * tracks.length)).toFixed(0)} % of the blocks silent, piece.v2.json ${(statSync(resolve(dir, "piece.v2.json")).size / 2 ** 20).toFixed(1)} MB, ` +
    `in ${((Date.now() - t0) / 1000).toFixed(0)} s`);
  console.log(`  open http://localhost:5174/?piece=${id}`);
}
