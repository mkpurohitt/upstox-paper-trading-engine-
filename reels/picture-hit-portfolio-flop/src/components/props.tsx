import { random } from "remotion";
import type { ReactNode } from "react";
import { clamp, easeIn, lerp, slam } from "../motion";
import { ANTON, C } from "../theme";
import { INDIA_H, INDIA_ISLANDS, INDIA_MAINLAND, INDIA_W } from "./india-path";
import { Big } from "./Text";

// --- Tickets ---------------------------------------------------------------

/** Ticket outline centred on 0,0 with a bite out of each side and scalloped ends. */
export const ticketPath = (w: number, h: number, { bite = 26, teeth = 10, biteY = 0, axis = "y" as "x" | "y" } = {}) => {
  const [hw, hh] = [w / 2, h / 2];
  if (axis === "y") {
    // Scallops along top and bottom, bites on the left and right.
    const p = w / teeth;
    const r = p * 0.3;
    const gap = (p - 2 * r) / 2;
    const top = Array.from({ length: teeth }, () => `h${gap} a${r} ${r} 0 0 0 ${2 * r} 0 h${gap}`).join(" ");
    const bottom = Array.from({ length: teeth }, () => `h${-gap} a${r} ${r} 0 0 0 ${-2 * r} 0 h${-gap}`).join(" ");
    return `M${-hw} ${-hh} ${top} V${biteY - bite} a${bite} ${bite} 0 0 0 0 ${2 * bite} V${hh} ${bottom} V${biteY + bite} a${bite} ${bite} 0 0 0 0 ${-2 * bite} Z`;
  }
  const p = h / teeth;
  const r = p * 0.3;
  const gap = (p - 2 * r) / 2;
  const right = Array.from({ length: teeth }, () => `v${gap} a${r} ${r} 0 0 0 0 ${2 * r} v${gap}`).join(" ");
  const left = Array.from({ length: teeth }, () => `v${-gap} a${r} ${r} 0 0 0 0 ${-2 * r} v${-gap}`).join(" ");
  return `M${-hw} ${-hh} H${hw} ${right} H${-hw} ${left} Z`;
};

// --- Rubber stamp ----------------------------------------------------------

export const Stamp = ({ f, at, x, y, text, color, ink = C.bg, size = 150, rot = -10 }: {
  f: number; at: number; x: number; y: number; text: string; color: string; ink?: string; size?: number; rot?: number;
}) => {
  const s = slam(f, at, 2.3);
  if (!s.visible) return null;
  const w = text.length * size * 0.44 + size * 0.5;
  const h = size * 1.24;
  return (
    <g transform={`translate(${x} ${y}) rotate(${rot}) scale(${s.scale})`} opacity={s.opacity}>
      <rect x={-w / 2} y={-h / 2} width={w} height={h} rx={14} fill={color} stroke={C.bg} strokeWidth={12} paintOrder="stroke" />
      <rect x={-w / 2 + 11} y={-h / 2 + 11} width={w - 22} height={h - 22} rx={7} fill="none" stroke={ink} strokeWidth={5} />
      <Big x={0} y={size * 0.43} size={size} fill={ink} spacing={2}>{text}</Big>
    </g>
  );
};

// --- Cinema screen ---------------------------------------------------------

export const Screen = ({ x, y, w, h, id, glow = 0.5, children }: {
  x: number; y: number; w: number; h: number; id: string; glow?: number; children?: ReactNode;
}) => (
  <g>
    <defs>
      <radialGradient id={`scr-${id}`} cx="50%" cy="30%" r="85%">
        <stop offset="0" stopColor="#33181D" />
        <stop offset="1" stopColor={C.panel} />
      </radialGradient>
    </defs>
    <rect x={x - 8} y={y - 8} width={w + 16} height={h + 16} rx={22} fill={C.cream} opacity={0.1 * glow} />
    <rect x={x} y={y} width={w} height={h} rx={16} fill={`url(#scr-${id})`} stroke={C.cream} strokeOpacity={0.55} strokeWidth={4} />
    {children}
  </g>
);

// --- Coin ------------------------------------------------------------------

export const Coin = ({ x, y, r, spin, opacity = 1 }: { x: number; y: number; r: number; spin: number; opacity?: number }) => {
  const sx = Math.max(0.16, Math.abs(Math.cos(spin)));
  return (
    <g transform={`translate(${x} ${y}) scale(${sx} 1)`} opacity={opacity}>
      <circle r={r} fill={C.marigoldDark} />
      <circle r={r * 0.84} fill={C.marigold} />
      <circle r={r * 0.84} fill="none" stroke="#FFE2A3" strokeWidth={r * 0.08} />
      <text y={r * 0.43} textAnchor="middle" fontFamily={ANTON} fontSize={r * 1.02} fill="#6B3F00" data-decor="">₹</text>
    </g>
  );
};

// --- Glowing chip ----------------------------------------------------------

const CRACK = [
  [18, -150], [-16, -96], [22, -52], [-26, -4], [14, 38], [-18, 84], [10, 150],
] as const;

const ChipFace = ({ on }: { on: number }) => {
  const trace = on > 0.5 ? C.marigold : "#7C6A5C";
  return (
    <g>
      {[-72, -36, 0, 36, 72].map((p) => (
        <g key={p} fill={on > 0.5 ? "#FFD27A" : "#6E5E53"}>
          <rect x={p - 9} y={-146} width={18} height={40} rx={5} />
          <rect x={p - 9} y={106} width={18} height={40} rx={5} />
          <rect x={-146} y={p - 9} width={40} height={18} rx={5} />
          <rect x={106} y={p - 9} width={40} height={18} rx={5} />
        </g>
      ))}
      <rect x={-114} y={-114} width={228} height={228} rx={22} fill="#3A2026" stroke={trace} strokeWidth={8} />
      <rect x={-78} y={-78} width={156} height={156} rx={12} fill={on > 0.5 ? C.marigold : "#57453E"} />
      <Big x={0} y={41} size={96} fill={on > 0.5 ? C.bg : "#2A1A1C"} style={{ letterSpacing: 2 }}>AI</Big>
    </g>
  );
};

/** `crack` runs 0 to 1 as the chip splits and its light goes out. */
export const Chip = ({ x, y, scale, f, glow, crack, id }: {
  x: number; y: number; scale: number; f: number; glow: number; crack: number; id: string;
}) => {
  const pts = CRACK.map((p) => p.join(",")).join(" ");
  const pulse = 1 + Math.sin(f / 4) * 0.05;
  const on = crack > 0 ? 0 : 1;
  const open = clamp(crack);
  return (
    <g transform={`translate(${x} ${y}) scale(${scale})`}>
      <defs>
        <radialGradient id={`glow-${id}`}>
          <stop offset="0" stopColor={C.marigold} stopOpacity="0.75" />
          <stop offset="0.5" stopColor={C.marigold} stopOpacity="0.2" />
          <stop offset="1" stopColor={C.marigold} stopOpacity="0" />
        </radialGradient>
        <clipPath id={`l-${id}`}><polygon points={`-400,-150 ${pts} -400,150`} /></clipPath>
        <clipPath id={`r-${id}`}><polygon points={`400,-150 ${pts} 400,150`} /></clipPath>
      </defs>
      {on > 0 && <circle r={290 * pulse} fill={`url(#glow-${id})`} opacity={glow} />}
      {crack <= 0 ? (
        <ChipFace on={1} />
      ) : (
        <>
          <g transform={`translate(${-20 * open} ${8 * open}) rotate(${-7 * open})`}>
            <g clipPath={`url(#l-${id})`}><ChipFace on={0} /></g>
            <polyline points={pts} fill="none" stroke={C.red} strokeWidth={5} opacity={0.9} />
          </g>
          <g transform={`translate(${20 * open} ${-4 * open}) rotate(${8 * open})`}>
            <g clipPath={`url(#r-${id})`}><ChipFace on={0} /></g>
            <polyline points={pts} fill="none" stroke={C.red} strokeWidth={5} opacity={0.9} />
          </g>
        </>
      )}
    </g>
  );
};

/** Sparks thrown out from a point. */
export const Sparks = ({ f, at, x, y, n = 16, reach = 260, colors = [C.marigold, C.cream, C.red] }: {
  f: number; at: number; x: number; y: number; n?: number; reach?: number; colors?: string[];
}) => {
  const t = (f - at) / 16;
  if (t < 0 || t > 1) return null;
  return (
    <g>
      {Array.from({ length: n }, (_, i) => {
        const a = (i / n) * Math.PI * 2 + random(`spa${i}`) * 0.5;
        const d = reach * (0.5 + random(`spd${i}`) * 0.5) * (1 - (1 - t) ** 3);
        const px = x + Math.cos(a) * d;
        const py = y + Math.sin(a) * d + t * t * 90;
        const l = 26 * (1 - t);
        return (
          <line key={i} x1={px} y1={py} x2={px + Math.cos(a) * l} y2={py + Math.sin(a) * l}
            stroke={colors[i % colors.length]} strokeWidth={7} strokeLinecap="round" opacity={1 - t} />
        );
      })}
    </g>
  );
};

// --- India -----------------------------------------------------------------

/** Centred on x,y. `fill` runs 0 to 1 and floods the outline with green. */
export const India = ({ x, y, scale, fill, glow = 0, id }: {
  x: number; y: number; scale: number; fill: number; glow?: number; id: string;
}) => (
  <g transform={`translate(${x} ${y}) scale(${scale}) translate(${-INDIA_W / 2} ${-INDIA_H / 2})`}>
    <clipPath id={`india-${id}`}>
      <rect x={-20} y={lerp(INDIA_H + 6, -6, fill)} width={INDIA_W + 40} height={INDIA_H + 20} />
    </clipPath>
    {glow > 0 && <path d={INDIA_MAINLAND} fill="none" stroke={C.green} strokeWidth={30} strokeLinejoin="round" opacity={0.28 * glow} />}
    <path d={INDIA_MAINLAND + INDIA_ISLANDS} fill="#5A2C34" />
    <path d={INDIA_MAINLAND + INDIA_ISLANDS} fill={C.green} clipPath={`url(#india-${id})`} />
    <path d={INDIA_MAINLAND} fill="none" stroke={C.cream} strokeWidth={5} strokeLinejoin="round" />
    <path d={INDIA_ISLANDS} fill="none" stroke={C.cream} strokeWidth={1.5} strokeLinejoin="round" />
  </g>
);

// --- Oil barrel ------------------------------------------------------------

export const Barrel = ({ x, y, scale, rot = 0 }: { x: number; y: number; scale: number; rot?: number }) => (
  <g transform={`translate(${x} ${y}) rotate(${rot}) scale(${scale})`}>
    <path d="M-108 -150 H108 V140 Q108 164 84 164 H-84 Q-108 164 -108 140 Z" fill="#7A2E22" />
    <path d="M40 -150 H108 V140 Q108 164 84 164 H40 Z" fill="#5C2019" />
    <rect x={-118} y={-166} width={236} height={32} rx={10} fill="#A8483A" />
    <rect x={-114} y={-72} width={228} height={20} rx={8} fill="#A8483A" />
    <rect x={-114} y={66} width={228} height={20} rx={8} fill="#A8483A" />
    <rect x={-60} y={-184} width={48} height={20} rx={6} fill={C.creamDim} />
    <Big x={0} y={38} size={74} fill={C.cream}>CRUDE</Big>
    <path d="M0 -128 C18 -104 22 -98 22 -90 A22 22 0 0 1 -22 -90 C-22 -98 -18 -104 0 -128 Z" transform="translate(0 2) scale(.8) translate(0 -24)" fill={C.marigold} />
  </g>
);

// --- Popcorn ---------------------------------------------------------------

const KERNEL = "M0 -16 C12 -28 30 -16 24 0 C38 8 28 28 12 22 C4 36 -18 32 -16 16 C-34 14 -32 -10 -16 -10 C-18 -24 -6 -26 0 -16 Z";

/**
 * Popcorn thrown up from the seats. Kernels in the middle peak below the
 * caption band; only those over the side curtains fly higher.
 */
export const Popcorn = ({ f, at, n = 22 }: { f: number; at: number; n?: number }) => {
  const t = f - at;
  if (t < 0 || t > 60) return null;
  return (
    <g>
      {Array.from({ length: n }, (_, i) => {
        const delay = random(`pd${i}`) * 9;
        const u = t - delay;
        if (u < 0) return null;
        const side = i % 3 === 0;
        const lane = side ? (i % 2 ? 24 : 1012) : 90 + random(`px${i}`) * 820;
        const x = lane + (random(`pvx${i}`) * 2 - 1) * (side ? 0.5 : 4) * u;
        const lift = side ? 32 + random(`pvy${i}`) * 24 : 13 + random(`pvy${i}`) * 12;
        const y = 1730 - lift * u + 0.95 * u * u;
        if (y > 1950) return null;
        const s = 0.8 + random(`ps${i}`) * 0.7;
        return (
          <g key={i} transform={`translate(${x} ${y}) rotate(${u * (random(`pr${i}`) * 30 - 15)}) scale(${s})`}>
            <path d={KERNEL} fill="#FFF3DC" />
            <path d="M-4 2 C4 -6 12 0 8 8 C4 14 -6 12 -4 2 Z" fill="#F2C56B" />
          </g>
        );
      })}
    </g>
  );
};

// --- Scissors --------------------------------------------------------------

/** Pointing down, with the cutting point at 0,0. `open` is the blade angle. */
export const Scissors = ({ x, y, open, scale = 1, opacity = 1 }: { x: number; y: number; open: number; scale?: number; opacity?: number }) => {
  const Half = ({ dir }: { dir: 1 | -1 }) => (
    <g transform={`rotate(${dir * open})`}>
      <path d={`M${dir * -9} -18 L${dir * 9} -18 L${dir * 7} 96 L${dir * -5} 190 Z`} fill={dir > 0 ? "#F6E9D2" : "#CDBCA4"} />
      <path d={`M0 -10 C${dir * -8} -60 ${dir * -50} -70 ${dir * -56} -118`} fill="none" stroke={C.marigold} strokeWidth={22} strokeLinecap="round" />
      <ellipse cx={dir * -62} cy={-158} rx={36} ry={48} fill="none" stroke={C.marigold} strokeWidth={20} transform={`rotate(${dir * 14} ${dir * -62} -158)`} />
    </g>
  );
  return (
    <g transform={`translate(${x} ${y}) scale(${scale}) translate(0 -96)`} opacity={opacity}>
      <Half dir={1} />
      <Half dir={-1} />
      <circle r={9} fill={C.bg} />
    </g>
  );
};

// --- Falling helper --------------------------------------------------------

/** Distance fallen after t frames. */
export const fall = (t: number, g = 2.4) => (t <= 0 ? 0 : 0.5 * g * t * t);

export const fadeOut = (f: number, from: number, frames: number) => 1 - easeIn(clamp((f - from) / frames));
