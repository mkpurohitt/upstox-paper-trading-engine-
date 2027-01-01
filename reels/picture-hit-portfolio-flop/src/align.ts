/**
 * Lines up a Whisper transcript with the written script. The transcript is
 * only ever used for timing, so it may misspell Hinglish as much as it likes.
 */
import { SCRIPT } from "./data";
import type { TimedScene, TimedWord } from "./timing-types";
import { normalise, round, splitWords, syllables } from "./words";

/** Fold common Hinglish spelling differences together before comparing. */
const fold = (w: string) =>
  normalise(w)
    .replace(/ph/g, "f")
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
  /** Script words with no confident match, timed by interpolation. */
  guessed: string[];
};

const GAP = -0.35;
const MATCH_FLOOR = 0.5;

export const align = (heardRaw: TimedWord[]): Alignment => {
  const heard = expand(heardRaw);
  const script = SCRIPT.flatMap((s) => splitWords(s.vo));
  const n = script.length;
  const m = heard.length;
  if (m === 0) throw new Error("The transcript is empty. Is voiceover.mp3 silent?");

  const score = Array.from({ length: n + 1 }, () => new Float64Array(m + 1));
  for (let i = 1; i <= n; i++) score[i][0] = i * GAP;
  for (let j = 1; j <= m; j++) score[0][j] = j * GAP;
  const pair = (i: number, j: number) => similarity(script[i], heard[j].text) * 2 - 1;
  for (let i = 1; i <= n; i++)
    for (let j = 1; j <= m; j++)
      score[i][j] = Math.max(
        score[i - 1][j - 1] + pair(i - 1, j - 1),
        score[i - 1][j] + GAP,
        score[i][j - 1] + GAP,
      );

  const match: (TimedWord | null)[] = Array(n).fill(null);
  for (let i = n, j = m; i > 0 && j > 0; ) {
    const here = score[i][j];
    if (Math.abs(here - (score[i - 1][j - 1] + pair(i - 1, j - 1))) < 1e-9) {
      if (similarity(script[i - 1], heard[j - 1].text) >= MATCH_FLOOR) match[i - 1] = heard[j - 1];
      i--;
      j--;
    } else if (Math.abs(here - (score[i - 1][j] + GAP)) < 1e-9) i--;
    else j--;
  }

  // Fill the gaps by syllable count between the nearest confident words.
  const timed: TimedWord[] = [];
  const guessed: string[] = [];
  const first = heard[0].start;
  const last = heard[m - 1].end;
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
    const run = script.slice(i, k);
    const total = run.reduce((a, w) => a + syllables(w), 0);
    let t = from;
    for (const text of run) {
      const start = t;
      t += ((to - from) * syllables(text)) / total;
      timed.push({ text, start, end: t });
      guessed.push(text);
    }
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
  const duration = round(timed[n - 1].end + TAIL);
  const scenes = groups.map((g, i) => ({
    id: g.id,
    start: round(starts[i]),
    end: round(starts[i + 1] ?? duration),
    words: g.words.map((w) => ({ text: w.text, start: round(w.start), end: round(w.end) })),
  }));
  return { scenes, duration, guessed };
};
