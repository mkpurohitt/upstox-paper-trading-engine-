import type { ReactNode } from "react";
import type { SceneId } from "../data";
import { easeInOut, lerp, ramp } from "../motion";
import { C, CX, H, W } from "../theme";
import { span } from "../timing";

/** Half the length of a scene change, in frames. */
export const CUT = 5;
const ROLL = 1970; // a full frame, so the next scene waits out of sight

/**
 * Holds one scene. Scene changes look like film slipping in the projector
 * gate: the old frame rolls up, the next one follows it. A slow push in runs
 * from 97% to 100%, so nothing ever grows past the safe area.
 */
export const Stage = ({
  f,
  from,
  to = from,
  enter = "roll",
  exit = "roll",
  offset = { x: 0, y: 0 },
  children,
}: {
  f: number;
  from: SceneId;
  to?: SceneId;
  enter?: "roll" | "whip" | "none";
  exit?: "roll" | "whip" | "none";
  offset?: { x: number; y: number };
  children: ReactNode;
}) => {
  const { start } = span(from);
  const { end } = span(to);
  const first = enter === "none" ? start : start - CUT;
  const last = exit === "none" ? end : end + CUT;
  if (f < first || f >= last) return null;

  const tIn = enter === "none" ? 1 : ramp(f, start - CUT, start + CUT, easeInOut);
  const tOut = exit === "none" ? 0 : ramp(f, end - CUT, end + CUT, easeInOut);
  let x = 0;
  let y = 0;
  if (enter === "roll") y += lerp(ROLL, 0, tIn);
  if (enter === "whip") x -= lerp(1300, 0, tIn);
  if (exit === "roll") y -= lerp(0, ROLL, tOut);
  if (exit === "whip") x += lerp(0, 1300, tOut);

  // Directional blur while the film is moving.
  const speed = Math.max(4 * tIn * (1 - tIn), 4 * tOut * (1 - tOut));
  const vertical = (tIn < 1 ? enter : exit) === "roll";
  const blur = speed > 0.02;
  const push = lerp(0.97, 1, ramp(f, start, end, (t) => t));

  return (
    <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} style={{ position: "absolute", overflow: "visible" }}>
      {blur && (
        <filter id={`blur-${from}`} x="-20%" y="-20%" width="140%" height="140%">
          <feGaussianBlur stdDeviation={vertical ? `0 ${speed * 26}` : `${speed * 30} 0`} />
        </filter>
      )}
      <g transform={`translate(${x + offset.x} ${y + offset.y})`} filter={blur ? `url(#blur-${from})` : undefined}>
        {enter === "roll" && tIn < 1 && <FrameLine y={-46} />}
        <g transform={`translate(${CX} 800) scale(${push}) translate(${-CX} -800)`}>{children}</g>
      </g>
    </svg>
  );
};

/** The strip between two film frames, seen only while the film is rolling. */
const FrameLine = ({ y }: { y: number }) => (
  <g>
    <rect x={-60} y={y} width={W + 120} height={92} fill="#080304" />
    {Array.from({ length: 14 }, (_, i) => (
      <rect key={i} x={-40 + i * 84} y={y + 22} width={48} height={48} rx={10} fill={C.cream} opacity={0.85} />
    ))}
  </g>
);
