/** Sound cues. All three sounds are synthesised in scripts/make-assets.ts. */
import { NIFTY_YEARLY } from "./data";
import { cue, cueEnd, span } from "./timing";

export type Sfx = { file: "tick" | "thud" | "whoosh"; at: number; volume: number };

const ticks = (from: number, to: number, volume = 0.07, every = 3): Sfx[] => {
  const out: Sfx[] = [];
  for (let at = from; at < to; at += every) out.push({ file: "tick", at, volume });
  return out;
};
const thud = (at: number, volume = 0.16): Sfx => ({ file: "thud", at, volume });
const whoosh = (at: number, volume = 0.1): Sfx => ({ file: "whoosh", at: Math.max(0, at - 7), volume });

const streakFrom = cue("streak", "Das");
const streakTo = cueEnd("streak", "green");
const greens = NIFTY_YEARLY.length - 2;

export const SFX: Sfx[] = [
  // Scene changes
  ...(["movies", "streak", "world", "why", "twist", "whatif", "end"] as const).map((id) => whoosh(span(id).start)),
  // Hook
  thud(cue("hook", "16"), 0.24),
  thud(cue("hook", "3"), 0.26),
  thud(cue("hook", "hit"), 0.15),
  thud(cue("hook", "flop"), 0.18),
  // Count-ups
  ...ticks(span("movies").start + 2, cue("movies", "15,500")),
  thud(cue("movies", "15,500"), 0.13),
  thud(cue("movies", "1,950"), 0.11),
  ...Array.from({ length: greens }, (_, i): Sfx => ({
    file: "tick",
    at: Math.round(streakFrom + ((streakTo - streakFrom) * i) / greens),
    volume: 0.1,
  })),
  thud(cue("streak", "toot"), 0.2),
  ...ticks(cue("world", "Korea"), cue("world", "23")),
  ...ticks(cue("world", "Japan"), cue("world", "21")),
  ...ticks(cue("world", "America"), cue("world", "6")),
  thud(cue("why", "crude"), 0.15),
  thud(cue("why", "11.8"), 0.16),
  thud(cue("twist", "toota"), 0.16),
  ...ticks(cue("twist", "record"), cue("twist", "1.56")),
  thud(cue("twist", "13.4"), 0.16),
  ...ticks(cueEnd("whatif", "hota"), cue("whatif", "14.6")),
  thud(cue("whatif", "14.6"), 0.2),
  thud(cue("end", "2027") + 1, 0.14),
];
