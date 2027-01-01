/**
 * Renders stills to out/stills for review.
 *   npm run stills                  first frame, middle of each scene, last frame
 *   npm run stills -- 40 1400-1420  any frames or ranges
 */
import { mkdirSync } from "node:fs";
import path from "node:path";
import { openBrowser, renderStill } from "@remotion/renderer";
import { SCRIPT } from "../src/data";
import { DURATION, span } from "../src/timing";
import { browserExecutable, openReel, root } from "./browser";

const args = process.argv.slice(2);
const scale = Number(args.find((a) => a.startsWith("--scale="))?.slice(8) ?? 1);
const step = Number(args.find((a) => a.startsWith("--step="))?.slice(7) ?? 1);
const asked = args
  .filter((a) => /^\d/.test(a))
  .flatMap((a) => {
    const [from, to = from] = a.split("-").map(Number);
    return Array.from({ length: Math.floor((to - from) / step) + 1 }, (_, i) => from + i * step);
  });
const shots: [string, number][] = asked.length
  ? asked.map((f) => [`f${String(f).padStart(4, "0")}`, f])
  : [
      ["00-first", 0],
      ...SCRIPT.map((s, i): [string, number] => {
        const { start, end } = span(s.id);
        return [`${String(i + 1).padStart(2, "0")}-${s.id}`, Math.round((start + end) / 2)];
      }),
      ["99-last", DURATION - 1],
    ];

const out = path.join(root, "out", "stills");
mkdirSync(out, { recursive: true });
const { serveUrl, composition } = await openReel();
const browser = await openBrowser("chrome", { browserExecutable });
const queue = [...shots];
await Promise.all(
  Array.from({ length: 4 }, async () => {
    for (let s = queue.shift(); s; s = queue.shift()) {
      const [name, frame] = s;
      await renderStill({ serveUrl, composition, frame, scale, output: path.join(out, `${name}.png`), puppeteerInstance: browser, browserExecutable });
    }
  }),
);
await browser.close({ silent: true });
console.log(`${shots.length} stills in out/stills`);
