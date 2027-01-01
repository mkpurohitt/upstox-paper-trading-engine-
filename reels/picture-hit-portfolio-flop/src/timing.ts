import { FPS, SCRIPT, type SceneId } from "./data";
import type { TimedScene, Timing } from "./timing-types";
import raw from "./timing.json";
import { normalise, splitWords } from "./words";

export const timing = raw as Timing;
export const hasVoice = timing.source === "voiceover";

export const toFrame = (seconds: number) => Math.round(seconds * FPS);
export const DURATION = toFrame(timing.duration);

const byId = new Map<SceneId, TimedScene>(timing.scenes.map((s) => [s.id, s]));
const sceneOf = (id: SceneId): TimedScene => {
  const s = byId.get(id);
  if (!s) throw new Error(`No timing for scene "${id}". Run: npm run sync`);
  return s;
};

/** First and last frame of a scene. */
export const span = (id: SceneId) => {
  const s = sceneOf(id);
  return { start: toFrame(s.start), end: toFrame(s.end) };
};

const find = (id: SceneId, word: string, nth: number) => {
  const target = normalise(word);
  const hits = sceneOf(id).words.filter((w) => normalise(w.text) === target);
  const hit = hits[nth - 1];
  if (!hit) throw new Error(`"${word}" (#${nth}) is not spoken in "${id}"`);
  return hit;
};

/** Frame on which the nth occurrence of a word starts being spoken. */
export const cue = (id: SceneId, word: string, nth = 1) =>
  toFrame(find(id, word, nth).start);

/** Frame on which the nth occurrence of a word has been spoken. */
export const cueEnd = (id: SceneId, word: string, nth = 1) =>
  toFrame(find(id, word, nth).end);

export type CaptionGroup = {
  from: number;
  to: number;
  words: { text: string; from: number; to: number }[];
};

export const captionGroups: CaptionGroup[] = (() => {
  const groups: CaptionGroup[] = [];
  for (const scene of SCRIPT) {
    const timed = sceneOf(scene.id).words;
    let i = 0;
    for (const line of scene.captions) {
      const words = splitWords(line).map((text) => {
        const w = timed[i++];
        return { text, from: toFrame(w.start), to: toFrame(w.end) };
      });
      groups.push({ from: words[0].from, to: words[words.length - 1].to, words });
    }
  }
  // Hold each group until the next one starts, or for at most 0.8 s of silence.
  return groups.map((g, i) => ({
    ...g,
    from: i === 0 ? 0 : g.from,
    to: Math.min(groups[i + 1]?.from ?? DURATION, g.to + 24),
  }));
})();
