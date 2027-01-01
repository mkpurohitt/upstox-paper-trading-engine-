/**
 * Lines up a Whisper transcript with the written script. The transcript is
 * only ever used for timing, so it may misspell Hinglish as much as it likes.
 */
import { SCRIPT } from "./data";
import type { TimedScene, TimedWord } from "./timing-types";
import { joinNumberWords } from "./numbers";
import { normalise, round, splitWords, syllables } from "./words";

/** Fold common Hinglish spelling differences together before comparing. */
const fold = (w: string) =>
  normalise(w)
    .replace(/ph/g, "f")
    .replace(/c(?!h)/g, "k")
    .replace(/au/g, "o")
    .replace(/w/g, "v")
    .replace(/z/g, "j")
    .replace(/ee|ii|y/g, "i")
    .replace(/oo|uu/g, "u")
    .replace(/(.)\1+/g, "$1");

const distance = (a: string, b: string) => {
  let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const row = [i];
    for (let j = 1; j <= b.length; j++) {
      row[j] = Math.min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    }
    prev = row;
  }
  return prev[b.length];
};

export const similarity = (a: string, b: string) => {
  const isNumber = (s: string) => /^\d/.test(s);
  const [x, y] = [normalise(a), normalise(b)];
  if (!x || !y) return 0;
  // 16 and 13 look alike as text, but a number only ever matches itself.
  if (isNumber(x) || isNumber(y)) return x === y ? 1 : 0;
  const [p, q] = [fold(a), fold(b)];
  return 1 - distance(p, q) / Math.max(p.length, q.length);
};

/** "+16%" was spoken as three words, so give it three time slots. */
export const expand = (words: TimedWord[]): TimedWord[] =>
  words.flatMap((w) => {
    const m = w.text.trim().match(/^([+\-\u2212]?)([\d.,]*\d)(%?)[.,:?!]*$/);
    if (!m || (!m[1] && !m[3])) return [w];
    const parts = [
      m[1] === "+" ? "plus" : m[1] ? "minus" : "",
      m[2],
      m[3] ? "percent" : "",
    ].filter(Boolean);
    const total = parts.reduce((a, p) => a + syllables(p), 0);
    let t = w.start;
    return parts.map((text) => {
      const start = t;
      t += ((w.end - w.start) * syllables(text)) / total;
      return { text, start, end: t };
    });
  });

export type Alignment = {
  scenes: TimedScene[];
  duration: number;
  /** Share of script words that were clearly recognised, 0 to 1. */
  confidence: number;
  /** Script words that were not recognised, timed from their neighbours. */
  guessed: string[];
};

const GAP = -0.35;
const MATCH_FLOOR = 0.5;

/** Divide one stretch of time between words, by syllable count. */
const share = (texts: string[], start: number, end: number): TimedWord[] => {
  const total = texts.reduce((a, w) => a + syllables(w), 0);
  let t = start;
  return texts.map((text) => {
    const from = t;
    t += ((end - start) * syllables(text)) / total;
    return { text, start: from, end: t };
  });
};

/** `speech` is where the voice starts and stops in the recording, if known. */
export const align = (heardRaw: TimedWord[], speech?: { start: number; end: number }): Alignment => {
  const heard = joinNumberWords(expand(heardRaw));
  const script = SCRIPT.flatMap((s) => splitWords(s.vo));
  const n = script.length;
  const m = heard.length;
  if (m === 0) throw new Error("The transcript is empty. Is voiceover.mp3 silent?");

  // Each move pairs `a` script words with `b` heard words. Besides one to one,
  // Whisper runs short words together ("kepaar") and splits long ones.
  const MOVES = [[1, 1], [2, 1], [1, 2]] as const;
  const join = (words: string[]) => words.map(normalise).join("");
  const alike = (i: number, j: number, a: number, b: number) => {
    const [x, y] = [script.slice(i, i + a), heard.slice(j, j + b).map((w) => w.text)];
    if (a + b > 2 && [...x, ...y].some((w) => /\d/.test(w))) return 0;
    return similarity(join(x), join(y));
  };
  type Cell = { score: number; a: number; b: number; sim: number };
  const grid: Cell[][] = Array.from({ length: n + 1 }, () => []);
  for (let i = 0; i <= n; i++)
    for (let j = 0; j <= m; j++) {
      let best: Cell = i === 0 && j === 0 ? { score: 0, a: 0, b: 0, sim: 0 } : { score: -Infinity, a: 0, b: 0, sim: 0 };
      const offer = (c: Cell) => {
        if (c.score > best.score) best = c;
      };
      if (i > 0) offer({ score: grid[i - 1][j].score + GAP, a: 1, b: 0, sim: 0 });
      if (j > 0) offer({ score: grid[i][j - 1].score + GAP, a: 0, b: 1, sim: 0 });
      for (const [a, b] of MOVES) {
        if (i < a || j < b) continue;
        const sim = alike(i - a, j - b, a, b);
        const merged = a + b > 2;
        if (merged && sim < 0.6) continue;
        offer({ score: grid[i - a][j - b].score + sim * 2 - 1 + (merged ? sim - 0.6 : 0), a, b, sim });
      }
      grid[i][j] = best;
    }

  const match: (TimedWord | null)[] = Array(n).fill(null);
  const sure: boolean[] = Array(n).fill(false);
  for (let i = n, j = m; i > 0 || j > 0; ) {
    const { a, b, sim } = grid[i][j];
    if (a && b) {
      // A poor match still sits between good ones, so its timing is kept.
      share(script.slice(i - a, i), heard[j - b].start, heard[j - 1].end).forEach((w, k) => {
        match[i - a + k] = w;
        sure[i - a + k] = sim >= MATCH_FLOOR;
      });
    }
    i -= a;
    j -= b;
  }

  // Fill the gaps by syllable count between the nearest confident words.
  const timed: TimedWord[] = [];
  const first = speech?.start ?? heard[0].start;
  const last = Math.max(speech?.end ?? 0, heard[m - 1].end);
  for (let i = 0; i < n; ) {
    const hit = match[i];
    if (hit) {
      timed.push({ text: script[i], start: hit.start, end: hit.end });
      i++;
      continue;
    }
    let k = i;
    while (k < n && !match[k]) k++;
    const from = timed[i - 1]?.end ?? first;
    const to = match[k]?.start ?? Math.max(last, from);
    timed.push(...share(script.slice(i, k), from, Math.max(from, to)));
    i = k;
  }
  for (let i = 1; i < n; i++) {
    timed[i].start = Math.max(timed[i].start, timed[i - 1].start);
    timed[i].end = Math.max(timed[i].end, timed[i].start);
  }

  // Cut just before each scene's first word, never into the previous line.
  let offset = 0;
  const groups = SCRIPT.map((s) => {
    const count = splitWords(s.vo).length;
    const words = timed.slice(offset, offset + count);
    offset += count;
    return { id: s.id, words };
  });
  const LEAD = 0.18;
  const TAIL = 0.8;
  const starts = groups.map((g, i) => {
    if (i === 0) return 0;
    const prevEnd = groups[i - 1].words[groups[i - 1].words.length - 1].end;
    const next = g.words[0].start;
    return Math.min(next, Math.max(next - LEAD, (prevEnd + next) / 2));
  });
  // Never cut the voice off, even if the end was not recognised.
  const duration = round(Math.max(timed[n - 1].end, speech?.end ?? 0) + TAIL);
  const scenes = groups.map((g, i) => ({
    id: g.id,
    start: round(starts[i]),
    end: round(starts[i + 1] ?? duration),
    words: g.words.map((w) => ({ text: w.text, start: round(w.start), end: round(w.end) })),
  }));
  const guessed = script.filter((_, i) => !sure[i]);
  return { scenes, duration, guessed, confidence: 1 - guessed.length / n };
};
