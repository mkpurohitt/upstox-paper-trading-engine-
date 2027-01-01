/**
 * Builds everything in `public/` except the voice-over: fonts (copied from the
 * Google Fonts packages in node_modules), synthesised sound effects and grain.
 * Nothing here is downloaded or recorded, and the output is deterministic.
 */
import { copyFileSync, mkdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { crc32, deflateSync } from "node:zlib";

const require = createRequire(import.meta.url);
const root = path.resolve(import.meta.dirname, "..");
const pub = (...p: string[]) => path.join(root, "public", ...p);
for (const d of ["fonts", "sfx", "grain"]) mkdirSync(pub(d), { recursive: true });

const rng = (seed: number) => () => {
  seed = (seed + 0x6d2b79f5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};

// --- Fonts -----------------------------------------------------------------

const FONT_FILES = [
  ["anton", "anton-latin-400-normal"],
  ["anton", "anton-latin-ext-400-normal"],
  ["mukta", "mukta-latin-600-normal"],
  ["mukta", "mukta-latin-ext-600-normal"],
  ["mukta", "mukta-latin-800-normal"],
  ["mukta", "mukta-latin-ext-800-normal"],
];
for (const [family, file] of FONT_FILES) {
  const dir = path.dirname(require.resolve(`@fontsource/${family}/package.json`));
  copyFileSync(path.join(dir, "files", `${file}.woff2`), pub("fonts", `${file}.woff2`));
}

// --- Sound effects ---------------------------------------------------------

const RATE = 48000;

const wav = (name: string, seconds: number, peak: number, fn: (t: number, i: number) => number) => {
  const n = Math.round(seconds * RATE);
  const x = Float64Array.from({ length: n }, (_, i) => fn(i / RATE, i));
  const max = x.reduce((a, v) => Math.max(a, Math.abs(v)), 0);
  const data = Buffer.alloc(n * 2);
  for (let i = 0; i < n; i++) {
    const fade = Math.min(1, (n - i) / (0.01 * RATE));
    data.writeInt16LE(Math.round((x[i] / max) * peak * fade * 32767), i * 2);
  }
  const h = Buffer.alloc(44);
  h.write("RIFF", 0);
  h.writeUInt32LE(36 + data.length, 4);
  h.write("WAVEfmt ", 8);
  h.writeUInt32LE(16, 16);
  h.writeUInt16LE(1, 20);
  h.writeUInt16LE(1, 22);
  h.writeUInt32LE(RATE, 24);
  h.writeUInt32LE(RATE * 2, 28);
  h.writeUInt16LE(2, 32);
  h.writeUInt16LE(16, 34);
  h.write("data", 36);
  h.writeUInt32LE(data.length, 40);
  writeFileSync(pub("sfx", `${name}.wav`), Buffer.concat([h, data]));
};

/** Two-pole low-pass, for shaping noise. */
const lowpass = () => {
  let a = 0;
  let b = 0;
  return (x: number, hz: number) => {
    const k = 1 - Math.exp((-2 * Math.PI * hz) / RATE);
    a += k * (x - a);
    b += k * (a - b);
    return b;
  };
};

{
  // Soft tick: a short, damped knock with a little air on the attack.
  const r = rng(1);
  const lp = lowpass();
  wav("tick", 0.06, 0.8, (t) => {
    const body = Math.sin(2 * Math.PI * 1250 * t) * Math.exp(-t * 130);
    const air = lp(r() * 2 - 1, 4200) * Math.exp(-t * 420) * 0.9;
    return Math.min(1, t / 0.0008) * (body + air);
  });
}
{
  // Low thud: falling sine, with an overtone so phone speakers reproduce it.
  const r = rng(2);
  const lp = lowpass();
  let phase = 0;
  wav("thud", 0.5, 0.9, (t) => {
    const hz = 52 + 120 * Math.exp(-t * 26);
    phase += (2 * Math.PI * hz) / RATE;
    const body = (Math.sin(phase) + 0.45 * Math.sin(2 * phase) + 0.2 * Math.sin(3 * phase)) * Math.exp(-t * 11);
    const knock = lp(r() * 2 - 1, 900) * Math.exp(-t * 60) * 1.6;
    return Math.min(1, t / 0.002) * (body + knock);
  });
}
{
  // Whoosh: noise through a band that opens and closes.
  const r = rng(3);
  const hi = lowpass();
  const lo = lowpass();
  const len = 0.42;
  wav("whoosh", len, 0.8, (t) => {
    const u = t / len;
    const env = Math.sin(Math.PI * Math.pow(u, 0.7)) ** 2;
    const centre = 350 + 2100 * Math.sin(Math.PI * Math.pow(u, 0.8));
    const n = r() * 2 - 1;
    return (hi(n, centre * 1.5) - lo(n, centre * 0.55)) * env;
  });
}

// --- Film grain ------------------------------------------------------------

const png = (w: number, h: number, rgba: Buffer) => {
  const chunk = (type: string, body: Buffer) => {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(body.length);
    const td = Buffer.concat([Buffer.from(type), body]);
    const crc = Buffer.alloc(4);
    crc.writeUInt32BE(crc32(td) >>> 0);
    return Buffer.concat([len, td, crc]);
  };
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0);
  ihdr.writeUInt32BE(h, 4);
  ihdr.set([8, 6, 0, 0, 0], 8);
  const raw = Buffer.alloc((w * 4 + 1) * h);
  for (let y = 0; y < h; y++) rgba.copy(raw, y * (w * 4 + 1) + 1, y * w * 4, (y + 1) * w * 4);
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", ihdr),
    chunk("IDAT", deflateSync(raw)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
};

const SIZE = 360;
for (let k = 0; k < 4; k++) {
  const r = rng(100 + k);
  const px = Buffer.alloc(SIZE * SIZE * 4);
  for (let i = 0; i < SIZE * SIZE; i++) {
    const n = (r() + r() + r()) / 1.5 - 1; // roughly normal, -1 to 1
    const c = n > 0 ? [255, 236, 214] : [0, 0, 0];
    px.set([...c, Math.round(Math.min(1, Math.abs(n)) * 70)], i * 4);
  }
  writeFileSync(pub("grain", `${k}.png`), png(SIZE, SIZE, px));
}

console.log("Assets written to public/: fonts, sfx, grain");
