import { Easing, random, spring } from "remotion";
import { FPS } from "./data";

export const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v));
export const lerp = (a: number, b: number, t: number) => a + (b - a) * t;

export const easeOut = Easing.out(Easing.cubic);
export const easeIn = Easing.in(Easing.cubic);
export const easeInOut = Easing.inOut(Easing.cubic);
export const expoOut = Easing.out(Easing.exp);

/** 0 to 1 between two frames. */
export const ramp = (f: number, from: number, to: number, ease: (t: number) => number = easeOut) =>
  to <= from ? (f >= to ? 1 : 0) : ease(clamp((f - from) / (to - from)));

/** Quick spring from 0 to 1, starting on `at`. Overshoots a little. */
export const pop = (f: number, at: number, damping = 13, stiffness = 210) =>
  f < at ? 0 : spring({ frame: f - at, fps: FPS, config: { damping, stiffness, mass: 0.6 } });

/** Something heavy landing: falls in over 4 frames and hits exactly on `at`. */
export const slam = (f: number, at: number, from = 1.7) => {
  const t = clamp((f - (at - 4)) / 4);
  const recoil = f >= at ? Math.exp(-(f - at) / 3.2) * Math.cos((f - at) * 1.05) * -0.07 : 0;
  return {
    visible: f > at - 4,
    opacity: clamp(t * 1.6),
    scale: lerp(from, 1, easeIn(t)) + recoil,
  };
};

/** Decaying screen shake after a hit. */
export const shake = (f: number, at: number, amount = 14, frames = 12) => {
  if (f < at || f > at + frames) return { x: 0, y: 0 };
  const k = amount * (1 - (f - at) / frames) ** 2;
  return {
    x: (random(`sx${at}${f}`) * 2 - 1) * k,
    y: (random(`sy${at}${f}`) * 2 - 1) * k,
  };
};

/** Count up from `from`, arriving on the exact value at frame `at`. */
export const count = (f: number, startAt: number, at: number, to: number, from = 0) =>
  f >= at ? to : lerp(from, to, ramp(f, startAt, at, (t) => 1 - (1 - t) ** 2.2));
