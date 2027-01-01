import { Big, Label } from "../components/Text";
import { Stage } from "../components/Stage";
import { WORLD } from "../data";
import { pct } from "../format";
import { clamp, count, expoOut, lerp, ramp, slam } from "../motion";
import { C, CX } from "../theme";
import { cue, span } from "../timing";

const ZERO = 150;
const PX = 21.4; // pixels per percentage point, same for every bar
const TOP = 372;
const PITCH = 226;
const BAR_H = 96;

export const World = ({ f }: { f: number }) => {
  const { start } = span("world");
  const lands: Record<string, [number, number]> = {
    korea: [cue("world", "Korea") - 2, cue("world", "23")],
    japan: [cue("world", "Japan") - 2, cue("world", "21")],
    america: [cue("world", "America") - 2, cue("world", "6")],
    india: [start + 2, cue("world", "duniya")],
  };
  return (
    <Stage f={f} from="world">
      <Label x={CX} y={318} size={42}>{WORLD.label}</Label>
      {WORLD.rows.map((row, i) => {
        const [go, at] = lands[row.id];
        const y = TOP + i * PITCH;
        const t = f >= at ? 1 : expoOut(clamp((f - go) / (at - go)));
        const w = Math.abs(row.pct) * PX * t;
        const up = row.pct > 0;
        const color = up ? C.green : C.red;
        const num = slam(f, at, 1.25);
        const live = f >= go;
        const v = count(f, go, at, row.pct);
        const barY = y + 74;
        return (
          <g key={row.id}>
            <rect x={ZERO} y={barY + BAR_H / 2 - 3} width={920 - ZERO} height={6} rx={3} fill={C.line} opacity={0.6} />
            <Big x={ZERO + 14} y={y + 56} size={62} anchor="start" fill={live ? C.cream : C.creamDim}>
              {row.index}
            </Big>
            <Label x={920} y={y + 52} size={42} anchor="end" fill={C.creamDim}>{row.country}</Label>
            {live && w > 1 && (
              <g>
                <clipPath id={`w${row.id}`}><rect x={up ? ZERO : ZERO - w} y={barY} width={w} height={BAR_H} rx={6} /></clipPath>
                <g clipPath={`url(#w${row.id})`}>
                  <rect x={up ? ZERO : ZERO - w} y={barY} width={w} height={BAR_H} fill={color} />
                  {Array.from({ length: 26 }, (_, k) => {
                    const hx = (up ? ZERO + w : ZERO - w) + (up ? -1 : 1) * (k * 32 + 20);
                    return [barY + 9, barY + BAR_H - 23].map((hy) => (
                      <rect key={`${k}${hy}`} x={hx - 8} y={hy} width={16} height={14} rx={4} fill={C.bg} opacity={0.5} />
                    ));
                  })}
                </g>
              </g>
            )}
            {live && Math.abs(v) >= 0.5 && (
              <g transform={`translate(${up ? ZERO + w + 20 : ZERO + 20} ${barY + BAR_H / 2}) scale(${f >= at ? num.scale : 1})`}>
                <Big x={0} y={35} size={82} anchor="start" fill={color} outline={C.hall} outlineWidth={18}>{pct(v)}</Big>
              </g>
            )}
          </g>
        );
      })}
      <line x1={ZERO} x2={ZERO} y1={TOP + 4} y2={lerp(TOP, TOP + PITCH * 3 + 74 + BAR_H + 14, ramp(f, start, start + 9))} stroke={C.cream} strokeWidth={5} strokeLinecap="round" />
    </Stage>
  );
};
