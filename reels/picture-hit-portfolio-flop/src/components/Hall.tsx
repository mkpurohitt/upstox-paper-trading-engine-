import { random } from "remotion";
import { C, CX, H, W } from "../theme";
import { DURATION } from "../timing";

const fold = (x0: number, x1: number, n: number, sway: number) => {
  const w = (x1 - x0) / n;
  return Array.from({ length: n }, (_, i) => {
    const s = Math.sin(sway + i * 1.3) * 3;
    return { x: x0 + i * w + s, w: w + 1 };
  });
};

const SEATS = [
  { y: 1660, n: 7, scale: 1, fill: "#1B0A0F", rim: "#4B1B25", shift: 0 },
  { y: 1800, n: 6, scale: 1.22, fill: "#0D0507", rim: "#34121A", shift: 0.5 },
];

const MOTES = Array.from({ length: 26 }, (_, i) => ({
  x: random(`mx${i}`),
  y: random(`my${i}`),
  r: 1.5 + random(`mr${i}`) * 3,
  laps: 1 + Math.floor(random(`mv${i}`) * 2),
}));

/** Everything here repeats exactly once per reel, so the loop has no jump. */
const cycle = (f: number, turns: number) => (f / DURATION) * Math.PI * 2 * turns;

/** The cinema everything plays in: curtains, projector beam, audience. */
export const Hall = ({ f, excite = 0 }: { f: number; excite?: number }) => {
  const flicker = 0.9 + random(`fl${Math.floor(f / 2)}`) * 0.1;
  const sway = cycle(f, 7);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} style={{ position: "absolute" }}>
      <defs>
        <radialGradient id="hallGlow" cx={CX} cy={760} r={980} gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor={C.hall} />
          <stop offset="0.55" stopColor="#1C0B10" />
          <stop offset="1" stopColor={C.bg} />
        </radialGradient>
        <linearGradient id="beam" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#FFE3AE" stopOpacity="0.34" />
          <stop offset="0.45" stopColor="#FFDCA0" stopOpacity="0.1" />
          <stop offset="1" stopColor="#FFDCA0" stopOpacity="0" />
        </linearGradient>
        <linearGradient id="foldShade" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor={C.curtainDark} />
          <stop offset="0.45" stopColor={C.curtain} />
          <stop offset="1" stopColor={C.curtainDark} />
        </linearGradient>
        <linearGradient id="curtainFade" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={C.bg} stopOpacity="0" />
          <stop offset="0.75" stopColor={C.bg} stopOpacity="0.35" />
          <stop offset="1" stopColor={C.bg} stopOpacity="0.95" />
        </linearGradient>
      </defs>
      <rect width={W} height={H} fill="url(#hallGlow)" />

      <g opacity={flicker}>
        <polygon points={`${CX - 46},-30 ${CX + 46},-30 ${CX + 560},1420 ${CX - 560},1420`} fill="url(#beam)" />
        <polygon points={`${CX - 20},-30 ${CX + 20},-30 ${CX + 260},1420 ${CX - 260},1420`} fill="url(#beam)" opacity={0.6} />
      </g>
      {MOTES.map((m, i) => {
        const y = (m.y * 1300 + (f / DURATION) * 1300 * m.laps) % 1300;
        const half = 46 + (y / 1420) * 500;
        const x = CX + (m.x * 2 - 1) * half + Math.sin(cycle(f, 6) + i) * 14;
        return <circle key={i} cx={x} cy={y} r={m.r} fill="#FFE9C4" opacity={0.16 * (1 - y / 1400)} />;
      })}

      {/* Side curtains, kept outside the safe area */}
      {[...fold(-16, 54, 3, sway), ...fold(946, 1096, 5, sway + 2)].map((c, i) => (
        <rect key={i} x={c.x} y={0} width={c.w} height={1640} fill="url(#foldShade)" />
      ))}
      <rect x={-20} y={0} width={80} height={1650} fill="url(#curtainFade)" />
      <rect x={940} y={0} width={160} height={1650} fill="url(#curtainFade)" />

      {/* Valance */}
      {Array.from({ length: 7 }, (_, i) => {
        const x = -30 + i * 163;
        const drop = 176 + Math.sin(sway + i) * 4;
        return (
          <g key={i}>
            <path d={`M${x} -10 H${x + 166} V96 Q${x + 83} ${drop + 46} ${x} 96 Z`} fill={i % 2 ? "#4A101B" : C.curtain} />
            <path d={`M${x} 96 Q${x + 83} ${drop + 46} ${x + 166} 96`} fill="none" stroke={C.marigoldDark} strokeWidth={7} opacity={0.75} />
          </g>
        );
      })}

      {/* Audience */}
      <rect y={1560} width={W} height={400} fill="url(#curtainFade)" />
      {SEATS.map((row, r) => (
        <g key={r}>
          {Array.from({ length: row.n + 2 }, (_, i) => {
            const pitch = W / row.n;
            const x = (i - 0.5 + row.shift - 0.5) * pitch + pitch / 2;
            const s = row.scale;
            const jump = excite * 26 * Math.abs(Math.sin(f / 3.1 + i * 1.7 + r));
            const head = random(`head${r}${i}`) > 0.24;
            const nod = Math.sin(cycle(f, 10) + i * 2.1 + r) * 2.5;
            return (
              <g key={i}>
                {head && (
                  <g transform={`translate(${x} ${row.y - 52 * s - jump + nod})`}>
                    <rect x={-58 * s} y={30 * s} width={116 * s} height={90 * s} rx={40 * s} fill={row.fill} stroke={row.rim} strokeWidth={4} />
                    <circle r={34 * s} fill={row.fill} stroke={row.rim} strokeWidth={4} />
                  </g>
                )}
                <path
                  d={`M${x - 66 * s} ${H + 20} V${row.y + 22 * s} q0 ${-34 * s} ${34 * s} ${-34 * s} H${x + 32 * s} q${34 * s} 0 ${34 * s} ${34 * s} V${H + 20} Z`}
                  fill={row.fill}
                  stroke={row.rim}
                  strokeWidth={4}
                />
              </g>
            );
          })}
        </g>
      ))}
    </svg>
  );
};
