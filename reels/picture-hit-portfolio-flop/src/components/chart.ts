import { NIFTY_MONTHLY } from "../data";
import { lerp } from "../motion";

/** A linear price scale. Equal point moves are equal heights, always. */
export const scaleOf = (x0: number, pitch: number, [lo, hi]: [number, number], [bottom, top]: [number, number]) => {
  const x = (i: number) => x0 + i * pitch;
  const y = (level: number) => bottom + ((level - lo) / (hi - lo)) * (top - bottom);
  /** Level at a fractional month, on the straight line between month-ends. */
  const at = (i: number) => {
    const k = Math.min(NIFTY_MONTHLY.length - 2, Math.floor(i));
    return lerp(NIFTY_MONTHLY[k].level, NIFTY_MONTHLY[k + 1].level, i - k);
  };
  /** Polyline points from month `a` to month `b`, either may be fractional. */
  const line = (a: number, b: number) => {
    const pts = [[x(a), y(at(a))]];
    for (let i = Math.floor(a) + 1; i < b; i++) pts.push([x(i), y(NIFTY_MONTHLY[i].level)]);
    if (b > a) pts.push([x(b), y(at(b))]);
    return pts;
  };
  return { x, y, at, line };
};

export const toPoints = (pts: number[][]) => pts.map((p) => p.map((n) => n.toFixed(2)).join(",")).join(" ");
