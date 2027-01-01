import type { SceneId } from "./data";

export type TimedWord = { text: string; start: number; end: number };
export type TimedScene = {
  id: SceneId;
  start: number;
  end: number;
  words: TimedWord[];
};
/** All times in seconds from the start of the reel. */
export type Timing = {
  source: "fallback" | "voiceover";
  duration: number;
  scenes: TimedScene[];
};
