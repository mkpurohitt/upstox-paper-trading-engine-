/**
 * Measures every piece of text, as drawn by the browser, on every 3rd frame:
 * safe area, minimum sizes, and overlaps with the caption band.
 * Text that is still flying in or out is ignored: a problem only counts when
 * the same text stays put for longer than 0.2 seconds.
 */
import { renderFrames, type BrowserLog } from "@remotion/renderer";
import { FPS } from "../src/data";
import { browserExecutable, openReel } from "./browser";

type Row = { text: string; size: number; box: [number, number, number, number]; out: boolean };
const STEP = 3;
const frames = new Map<number, Row[]>();
const { serveUrl, composition, inputProps } = await openReel({ audit: true });
await renderFrames({
  serveUrl,
  composition: { ...composition, props: { ...composition.props, audit: true } },
  inputProps,
  browserExecutable,
  outputDir: null,
  imageFormat: "jpeg",
  scale: 0.1,
  everyNthFrame: STEP,
  concurrency: 4,
  muted: true,
  onStart: () => undefined,
  onFrameUpdate: () => undefined,
  onFrameBuffer: () => undefined,
  onBrowserLog: ({ text }: BrowserLog) => {
    if (!text.startsWith("AUDIT ")) return;
    const { frame, rows } = JSON.parse(text.slice(6));
    frames.set(frame, rows);
  },
});

const overlap = (a: Row["box"], b: Row["box"]) =>
  Math.min(a[2], b[2]) - Math.max(a[0], b[0]) > 6 && Math.min(a[3], b[3]) - Math.max(a[1], b[1]) > 6;

/** Layered on purpose: the stamp is meant to land on the number. */
const LAYERED = new Set(["FLOP", "HIT", "?"]);
const CAPTION_TOP = 1330;
const issues = new Map<string, number[]>();
const report = (key: string, frame: number) => issues.set(key, [...(issues.get(key) ?? []), frame]);

for (const [frame, rows] of [...frames].sort((a, b) => a[0] - b[0])) {
  const before = frames.get(frame - STEP) ?? [];
  for (const r of rows) {
    for (const o of rows) {
      if (o === r || o.text >= r.text || LAYERED.has(o.text) || LAYERED.has(r.text)) continue;
      if (overlap(o.box, r.box)) report(`text overlaps: "${r.text}" and "${o.text}"`, frame);
    }
    const was = before.find((b) => b.text === r.text && Math.abs(b.box[1] - r.box[1]) < 300);
    const still = was && r.box.every((v, i) => Math.abs(v - was.box[i]) <= 3);
    if (!still) continue;
    const caption = r.box[1] >= CAPTION_TOP - 20;
    if (r.out) report(`outside safe area: "${r.text}" ${r.box}`, frame);
    if (r.size < (caption ? 44 : 30)) report(`too small (${r.size}px): "${r.text}"`, frame);
    if (!caption && r.box[3] > CAPTION_TOP + 6 && rows.some((c) => c.box[1] >= CAPTION_TOP - 20 && overlap(c.box, r.box)))
      report(`runs into the captions: "${r.text}" ${r.box}`, frame);
  }
}
let bad = 0;
for (const [key, at] of issues) {
  const long = at.length * STEP > FPS * 0.2;
  if (long) bad++;
  if (long) console.log(`FAIL  ${key}  frames ${at[0]} to ${at[at.length - 1]}`);
}
const all = [...frames.values()].flat();
console.log(`Checked ${frames.size} frames and ${all.length} text boxes. Problems: ${bad}`);
process.exit(bad ? 1 : 0);
