/** Turns raw Whisper tokens plus the audio itself into timed words. */
import type { TimedWord } from "./timing-types";

/** `end` is Whisper's alignment marker, which sits where the token stops. */
export type Token = { text: string; end: number };

const STEP = 0.01; // seconds per loudness reading
/** Whisper's markers trail the real word boundary by about this much. */
const LAG = 0.05;

export type Loudness = { start: number; end: number; pauseAt: (t: number) => { from: number; to: number } | null };

/** Loudness of 16-bit mono audio: where speech starts, stops and pauses. */
export const loudness = (samples: Int16Array, rate: number): Loudness => {
  const hop = Math.round(rate * STEP);
  const level = Array.from({ length: Math.floor(samples.length / hop) }, (_, i) => {
    let sum = 0;
    for (let k = i * hop; k < (i + 1) * hop; k++) sum += samples[k] ** 2;
    return Math.sqrt(sum / hop);
  });
  const sorted = [...level].sort((a, b) => a - b);
  const loud = sorted[Math.floor(sorted.length * 0.9)] ?? 0;
  const noise = sorted[Math.floor(sorted.length * 0.05)] ?? 0;
  const quiet = (i: number) => level[i] < Math.max(loud * 0.03, Math.min(noise * 1.6, loud * 0.1));

  // Only a gap of 80 ms or more is a pause. Shorter ones are inside words.
  const pauses: [number, number][] = [];
  for (let i = 0; i < level.length; ) {
    if (!quiet(i)) {
      i++;
      continue;
    }
    let j = i;
    while (j < level.length && quiet(j)) j++;
    if (j - i >= 8 || i === 0 || j === level.length) pauses.push([i, j]);
    i = j;
  }
  const first = pauses[0]?.[0] === 0 ? pauses[0][1] : 0;
  const tail = pauses[pauses.length - 1];
  const last = tail && tail[1] === level.length ? tail[0] : level.length;
  return {
    start: first * STEP,
    end: last * STEP,
    pauseAt: (t) => {
      const near = 0.05 / STEP;
      const i = t / STEP;
      const p = pauses.find(([a, b]) => i >= a - near && i <= b + near);
      return p ? { from: p[0] * STEP, to: p[1] * STEP } : null;
    },
  };
};

/**
 * A word starts where the previous one stopped, or after the pause if the
 * speaker took a breath there.
 */
export const toWords = (tokens: Token[], sound: Loudness): TimedWord[] => {
  const words: TimedWord[] = [];
  let previous = sound.start;
  for (const t of tokens) {
    const text = t.text.trim();
    if (!text) continue;
    if (/^[.,:;?!"'\u2026\u0964]+$/.test(text)) {
      // A comma or full stop is silence, and its marker drifts into what follows.
      if (words.length) words[words.length - 1].text += text;
      continue;
    }
    if (/^\s/.test(t.text) || words.length === 0) {
      const pause = sound.pauseAt(previous);
      const last = words[words.length - 1];
      const start = pause && pause.to < t.end ? pause.to : Math.max(previous - LAG, last ? last.start : sound.start);
      words.push({ text, start, end: Math.max(t.end, start) });
    } else {
      const w = words[words.length - 1];
      w.text += text;
      w.end = Math.max(t.end, w.end);
    }
    previous = Math.max(previous, t.end);
  }
  return words;
};
