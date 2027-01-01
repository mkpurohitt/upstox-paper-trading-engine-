import { Big, Label } from "../components/Text";
import { Screen } from "../components/props";
import { Stage } from "../components/Stage";
import { NIFTY_YEARLY } from "../data";
import { pct } from "../format";
import { clamp, easeIn, easeOut, lerp, pop, ramp, shake, slam } from "../motion";
import { C, CX } from "../theme";
import { cue, cueEnd, span } from "../timing";

const ZERO = 1092;
const PX = 20.4; // pixels per percentage point, same for every bar
const X0 = 142;
const PITCH = 65;
const BAR = 46;

const bx = (i: number) => X0 + i * PITCH;

/** Square at the baseline, 6 px rounded at the data end. */
const barPath = (x: number, h: number) => {
  const r = Math.min(6, Math.abs(h));
  const [l, rgt] = [x - BAR / 2, x + BAR / 2];
  const y = ZERO - h;
  const s = h >= 0 ? 1 : -1;
  return `M${l} ${ZERO} V${y + s * r} Q${l} ${y} ${l + r} ${y} H${rgt - r} Q${rgt} ${y} ${rgt} ${y + s * r} V${ZERO} Z`;
};

export const Streak = ({ f }: { f: number }) => {
  const { start } = span("streak");
  const last = NIFTY_YEARLY.length - 1;
  const from = cue("streak", "Das");
  const to = cueEnd("streak", "green");
  const snap = cue("streak", "toot");
  const since = cue("streak", "2015");
  const first = cue("streak", "pehla");
  const sh = shake(f, snap, 20, 13);

  const grow = (i: number) => {
    if (i === 0) return ramp(f, start, start + 9);
    if (i === last) return ramp(f, snap - 4, snap, easeIn) + 0.16 * (pop(f, snap, 7, 300) - ramp(f, snap, snap + 1));
    const at = lerp(from, to, (i - 1) / (last - 1));
    return pop(f, at, 13, 190);
  };

  const focus = ramp(f, since, since + 8);
  const bracket = ramp(f, from + 4, to, easeOut);
  const broken = f >= snap;
  const fallY = broken ? 0.5 * 2.2 * (f - snap) ** 2 : 0;
  const end = slam(f, snap, 1.5);
  const begin = slam(f, since, 1.5);
  const link = ramp(f, first, first + 10);
  const [b0, b1, by] = [bx(1) - BAR / 2, bx(last - 1) + BAR / 2, 452];

  return (
    <Stage f={f} from="streak" offset={sh}>
      <Screen x={84} y={270} w={832} h={1022} id="streak" />
      <Label x={CX} y={338} size={44}>Nifty 50, yearly return</Label>

      {/* The unbroken run, until it isn't */}
      {bracket > 0 && f < snap + 20 && (
        <>
          {[-1, 1].map((side) => (
            <g key={side} transform={broken ? `translate(${side * (f - snap) * 6} ${fallY}) rotate(${side * (f - snap) * 2.4} ${CX} ${by})` : undefined} opacity={broken ? clamp(1 - (f - snap - 10) / 9) : 1}>
              <clipPath id={`br${side}`}>
                <rect x={side < 0 ? 0 : CX} y={-2000} width={CX} height={5000} />
              </clipPath>
              <g clipPath={`url(#br${side})`}>
                <path d={`M${b0} ${by + 26} V${by} H${lerp(b0, b1, bracket)} ${bracket > 0.98 ? `V${by + 26}` : ""}`} fill="none" stroke={C.green} strokeWidth={8} strokeLinecap="round" strokeLinejoin="round" />
                <Big x={CX} y={by - 22} size={60} fill={C.green} opacity={ramp(f, from, from + 5)}>LAGATAAR GREEN</Big>
              </g>
            </g>
          ))}
        </>
      )}

      {NIFTY_YEARLY.map(({ year, pct: v }, i) => {
        const g = grow(i);
        if (g <= 0) return null;
        const red = v < 0;
        const edge = i === 0 || i === last;
        const pulse = i === 0 && f >= since ? 1 + 0.12 * Math.exp(-(f - since) / 5) * Math.cos((f - since) * 0.8) : 1;
        return (
          <g key={year} opacity={edge ? 1 : lerp(1, 0.32, focus)}>
            <path d={barPath(bx(i), v * PX * g * pulse)} fill={red ? C.red : C.green} />
          </g>
        );
      })}
      <line x1={104} x2={896} y1={ZERO} y2={ZERO} stroke={C.cream} strokeWidth={5} strokeLinecap="round" />
      {NIFTY_YEARLY.map(({ year, pct: v }, i) => {
        const edge = i === 0 || i === last;
        const shown = i === last ? ramp(f, snap - 6, snap) : ramp(f, start, start + 8);
        return (
          <Label key={year} x={bx(i) + (i === 0 ? -9 : i === last ? 9 : 0)} y={v < 0 ? ZERO - 16 : ZERO + 42} size={edge ? 35 : 34} fill={edge ? C.cream : C.creamDim} opacity={shown * (edge ? 1 : lerp(1, 0.55, focus))} style={{ fontWeight: edge ? 800 : 600 }}>
            {edge ? year : `\u2019${String(year).slice(2)}`}
          </Label>
        );
      })}

      {begin.visible && (
        <g transform={`translate(${bx(0) - 36} ${ZERO + 148}) scale(${begin.scale})`} opacity={begin.opacity}>
          <Big x={0} y={30} size={74} fill={C.red} anchor="start">{pct(NIFTY_YEARLY[0].pct, 2)}</Big>
        </g>
      )}
      {end.visible && (
        <g transform={`translate(${bx(last) + 36} ${ZERO + 148}) scale(${end.scale})`} opacity={end.opacity}>
          <Big x={0} y={30} size={74} fill={C.red} anchor="end">{pct(NIFTY_YEARLY[last].pct, 2)}</Big>
        </g>
      )}
      {link > 0 && (
        <path
          d={`M${bx(0)} ${ZERO - 70} V${ZERO - 560} Q${bx(0)} ${ZERO - 620} ${bx(0) + 60} ${ZERO - 620} H${lerp(bx(0) + 60, bx(last) - 60, link)} ${link > 0.97 ? `Q${bx(last)} ${ZERO - 620} ${bx(last)} ${ZERO - 560} V${ZERO - 70}` : ""}`}
          fill="none" stroke={C.red} strokeWidth={6} strokeDasharray="2 15" strokeLinecap="round"
        />
      )}
      {link > 0 && (
        <g opacity={link}>
          <Big x={CX} y={430} size={60} fill={C.red}>PEHLA RED SAAL</Big>
        </g>
      )}
    </Stage>
  );
};
