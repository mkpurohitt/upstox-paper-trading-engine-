import { SCRIPT, type SceneScript } from "./data";
import type { TimedScene, TimedWord } from "./timing-types";

export const splitWords = (s: string) => s.trim().split(/\s+/);

/** Lowercase, letters and digits only, so "Nifty:" and "nifty" match. */
export const normalise = (w: string) =>
  w.toLowerCase().replace(/[^\p{L}\p{N}.]/gu, "").replace(/^\.+|\.+$/g, "");

/** Rough spoken length of a word, in syllables. */
export const syllables = (word: string): number => {
  const w = normalise(word);
  if (/^\d/.test(w)) {
    const digits = w.replace(/\D/g, "").length;
    return w.includes(".") ? digits + 1 : Math.max(1, digits * 1.25);
  }
  if (w === "ai") return 2;
  const groups = w.match(/[aeiouy]+/g)?.length ?? 1;
  return Math.max(1, groups);
};

const pauseAfter = (word: string): number =>
  /[.?]$/.test(word) ? 1.5 : /[,:]$/.test(word) ? 0.7 : 0;

/** Silence kept before the first and after the last word, in seconds. */
const PADDING: Partial<Record<SceneScript["id"], [number, number]>> = {
  hook: [0, 0.35],
  whatif: [0.15, 0.7],
  end: [0.2, 0.75],
};

/** Spread the script's words over each scene's fixed slot. */
export const fallbackScenes = (): TimedScene[] =>
  SCRIPT.map((scene) => {
    const words = splitWords(scene.vo);
    const [lead, tail] = PADDING[scene.id] ?? [0.15, 0.2];
    const units = words.map((w) => [syllables(w), pauseAfter(w)] as const);
    units[units.length - 1] = [units[units.length - 1][0], 0];
    const total = units.reduce((a, [s, p]) => a + s + p, 0);
    const unit = (scene.to - scene.from - lead - tail) / total;
    let t = scene.from + lead;
    const timed: TimedWord[] = words.map((text, i) => {
      const start = t;
      const end = start + units[i][0] * unit;
      t = end + units[i][1] * unit;
      return { text, start: round(start), end: round(end) };
    });
    return { id: scene.id, start: scene.from, end: scene.to, words: timed };
  });

export const round = (n: number) => Math.round(n * 1000) / 1000;
