import { random } from "remotion";
import { scaleOf } from "../components/chart";
import { Scissors, fall } from "../components/props";
import { Stage } from "../components/Stage";
import { Big, Label } from "../components/Text";
import { DEC, MOVES, NIFTY_2026, NIFTY_MONTHLY, NOV, OCT } from "../data";
import { pct } from "../format";
import { clamp, easeInOut, easeOut, lerp, pop, ramp, shake, slam } from "../motion";
import { C, CX } from "../theme";
import { cue, span } from "../timing";

const chart = scaleOf(116, 64, [22000, 26600], [1146, 826]);
const level = (i: number) => NIFTY_MONTHLY[i].level;
const base = chart.y(level(0));
const [TOP, BOTTOM] = [704, 1284];

const START = span("whatif").start;
const NOVEMBER = cue("whatif", "November");
const HATA = cue("whatif", "hata");
const DO = cue("whatif", "do");
const TOH = cue("whatif", "toh");
const HOTA = cue("whatif", "hota");
const LAND = cue("whatif", "14.6");

/** A length of film between x0 and x1, with the chart printed on it. */
const Tape = ({ x0, x1, spin, children, id }: { x0: number; x1: number; spin: number; children?: React.ReactNode; id: string }) => {
  const from = Math.floor((x0 - 120) / 32) - 2;
  const to = Math.ceil((x1 + 120) / 32) + 2;
  const shift = ((spin % 32) + 32) % 32;
  return (
    <g>
      <clipPath id={`tape-${id}`}><rect x={x0} y={TOP - 2} width={x1 - x0} height={BOTTOM - TOP + 4} /></clipPath>
      <g clipPath={`url(#tape-${id})`}>
        <rect x={x0} y={TOP} width={x1 - x0} height={BOTTOM - TOP} fill="#080304" />
        <rect x={x0} y={TOP + 52} width={x1 - x0} height={BOTTOM - TOP - 104} fill="#2A1318" />
        <line x1={x0} x2={x1} y1={TOP + 1} y2={TOP + 1} stroke={C.cream} strokeWidth={3} opacity={0.45} />
        <line x1={x0} x2={x1} y1={BOTTOM - 1} y2={BOTTOM - 1} stroke={C.cream} strokeWidth={3} opacity={0.45} />
        {Array.from({ length: to - from }, (_, k) => {
          const x = (from + k) * 32 + 116 % 32 + 6 + shift;
          return [TOP + 15, BOTTOM - 37].map((y) => <rect key={`${k}-${y}`} x={x} y={y} width={19} height={22} rx={5} fill={C.cream} opacity={0.8} />);
        })}
        {children}
      </g>
    </g>
  );
};

const Dividers = ({ from, to }: { from: number; to: number }) => (
  <>
    {Array.from({ length: to - from + 1 }, (_, k) => (
      <line key={k} x1={chart.x(from + k)} x2={chart.x(from + k)} y1={TOP + 52} y2={BOTTOM - 52} stroke="#000" strokeWidth={4} opacity={0.5} />
    ))}
  </>
);

const Month = ({ i, fill = C.creamDim }: { i: number; fill?: string }) => (
  <Label x={chart.x(i - 0.5)} y={1206} size={33} fill={fill}>{NIFTY_MONTHLY[i].month}</Label>
);

const Rewind = ({ f }: { f: number }) => {
  const t = f - START;
  if (t < -2 || t > 24) return null;
  const o = clamp(1 - (t - 17) / 7) * (Math.floor(t / 4) % 3 === 2 ? 0.45 : 1);
  return (
    <g opacity={o} fill={C.cream}>
      <path d="M476 612 L420 648 L476 684 Z M540 612 L484 648 L540 684 Z M604 612 L548 648 L604 684 Z" stroke={C.cream} strokeWidth={6} strokeLinejoin="round" transform="translate(-12 0)" />
    </g>
  );
};

export const WhatIf = ({ f }: { f: number }) => {
  const rewind = ramp(f, START - 5, START + 16, easeOut);
  const spin = lerp(-1700, 0, rewind);

  const cut1 = [NOVEMBER + 3, HATA] as const;
  const cut2 = [HATA + 3, DO] as const;
  const c1 = ramp(f, cut1[0], cut1[1], (t) => t);
  const c2 = ramp(f, cut2[0], cut2[1], (t) => t);
  const mark = pop(f, NOVEMBER);
  const out = f - DO;
  const join = ramp(f, TOH, HOTA, easeInOut);
  const splice = pop(f, HOTA - 1);

  // With November at 0%, December starts from October's level instead.
  const rebase = lerp(1, level(OCT) / level(NOV), join);
  const xl = -60;
  const xr = 1200;
  const leftPts = NIFTY_MONTHLY.slice(0, OCT + 1).map((m, i) => `${chart.x(i)},${chart.y(m.level)}`).join(" ");

  const drop = ramp(f, LAND + 8, LAND + 20, easeInOut);
  const endY = chart.y(level(DEC) * (level(OCT) / level(NOV)));

  const snip = (a: number, b: number) => (f >= a && f <= b ? 7 + 15 * Math.abs(Math.cos((f - a) * 0.8)) : 20);
  const first = f < cut2[0];
  const progress = first ? c1 : c2;
  const sx = first ? chart.x(OCT) : chart.x(NOV);
  const sIn = ramp(f, NOVEMBER - 4, cut1[0]);
  const sOut = ramp(f, DO + 1, DO + 9, (t) => t * t);

  // Split-flap score
  const flipStart = Math.max(HOTA + 1, LAND - 10);
  const flipping = f >= flipStart && f < LAND;
  const land = slam(f, LAND, 1.25);
  const flap = flipping ? Math.abs(Math.cos(((f - flipStart) / (LAND - flipStart)) * Math.PI * 1.5)) : 1;
  const done = f >= LAND;
  const score = done ? MOVES.withoutNovemberPct : NIFTY_2026.pct;
  const sh = shake(f, LAND, 20, 13);
  const glitch = f < START + 14 ? (random(`gl${f}`) * 2 - 1) * 10 * (1 - rewind) : 0;

  return (
    <Stage f={f} from="whatif" enter="whip" offset={{ x: sh.x + glitch, y: sh.y }}>
      <Label x={CX} y={302} size={44} style={{ fontWeight: 800 }}>Nifty 50, 2026</Label>
      <g transform={`translate(${CX} 450) scale(${done ? land.scale : 1} ${flap * (done ? land.scale : 1)})`}>
        <Big x={0} y={116} size={done ? 272 : 256} fill={C.red}>{pct(score)}</Big>
      </g>
      <Rewind f={f} />
      <Label x={CX} y={648} size={36.5} opacity={ramp(f, LAND - 4, LAND + 4)}>{MOVES.withoutNovemberLabel}</Label>

      {/* December onwards: slides left and drops to meet October */}
      <g transform={`translate(${(chart.x(OCT) - chart.x(NOV)) * join + 5 * c2 * (1 - join)} 0)`}>
        <Tape id="right" x0={chart.x(NOV)} x1={xr} spin={spin}>
          <Dividers from={NOV} to={DEC} />
          <Month i={DEC} />
          <line x1={chart.x(NOV)} x2={xr} y1={base} y2={base} stroke={C.creamDim} strokeWidth={4} strokeDasharray="3 13" strokeLinecap="round" opacity={0.8} />
          <line x1={chart.x(NOV)} y1={chart.y(level(NOV) * rebase)} x2={chart.x(DEC)} y2={chart.y(level(DEC) * rebase)} stroke={C.red} strokeWidth={12} strokeLinecap="round" />
          <circle cx={chart.x(DEC)} cy={chart.y(level(DEC) * rebase)} r={15} fill={C.cream} />
        </Tape>
      </g>

      <g transform={`translate(${-5 * c1 * (1 - join)} 0)`}>
        <Tape id="left" x0={xl} x1={chart.x(OCT)} spin={spin}>
          <Dividers from={0} to={OCT} />
          {[1, 4, 7, 10].map((i) => <Month key={i} i={i} />)}
          <line x1={xl} x2={chart.x(OCT)} y1={base} y2={base} stroke={C.creamDim} strokeWidth={4} strokeDasharray="3 13" strokeLinecap="round" opacity={0.8} />
          <polyline points={leftPts} fill="none" stroke={C.red} strokeWidth={12} strokeLinecap="round" strokeLinejoin="round" />
        </Tape>
      </g>

      {/* The join */}
      {splice > 0 && (
        <g transform={`translate(${chart.x(OCT)} ${(TOP + BOTTOM) / 2}) scale(${lerp(1.5, 1, splice)} 1)`} opacity={clamp(splice * 2)}>
          <rect x={-15} y={-(BOTTOM - TOP) / 2 - 10} width={30} height={BOTTOM - TOP + 20} rx={3} fill={C.cream} opacity={0.4} />
          <line x1={0} x2={0} y1={-(BOTTOM - TOP) / 2} y2={(BOTTOM - TOP) / 2} stroke={C.bg} strokeWidth={3} strokeDasharray="10 8" />
        </g>
      )}

      {/* How far below the start of the year it ends */}
      {drop > 0 && (
        <g stroke={C.red} strokeWidth={9} strokeLinecap="round" strokeLinejoin="round" fill="none">
          <path d={`M${chart.x(NOV)} ${base + 8} V${lerp(base + 8, endY - 40, drop)}`} strokeDasharray="2 16" />
          <path d={`M${chart.x(NOV) - 17} ${lerp(base, endY - 34, drop) - 19} l17 19 l17 -19`} />
          <circle cx={chart.x(NOV)} cy={endY} r={15 + 16 * Math.abs(Math.sin((f - LAND) / 7))} stroke="none" fill={C.red} opacity={0.35} />
        </g>
      )}

      {/* November, on its way out */}
      {out < 30 && (
        <g transform={`translate(${Math.max(0, out) * 2.2} ${fall(out, 4)}) rotate(${Math.max(0, out) * 1.7} ${chart.x(10.5)} ${(TOP + BOTTOM) / 2})`}>
          <Tape id="nov" x0={chart.x(OCT)} x1={chart.x(NOV)} spin={spin}>
            <rect x={chart.x(OCT)} y={TOP + 52} width={64} height={BOTTOM - TOP - 104} fill={C.marigold} opacity={0.3 * clamp(mark)} />
            <Dividers from={OCT} to={NOV} />
            <Month i={NOV} fill={C.marigold} />
            <line x1={chart.x(OCT)} x2={chart.x(NOV)} y1={base} y2={base} stroke={C.creamDim} strokeWidth={4} strokeDasharray="3 13" strokeLinecap="round" opacity={0.8} />
            <line x1={chart.x(OCT)} y1={chart.y(level(OCT))} x2={chart.x(NOV)} y2={chart.y(level(NOV))} stroke={C.green} strokeWidth={15} strokeLinecap="round" />
          </Tape>
          {mark > 0 && (
            <rect x={chart.x(OCT) + 3} y={TOP + 3} width={58} height={BOTTOM - TOP - 6} rx={4} fill="none" stroke={C.marigold} strokeWidth={6} opacity={clamp(mark)} />
          )}
        </g>
      )}

      {/* Cut lines and scissors */}
      {f < DO && c1 > 0 && <line x1={chart.x(OCT)} x2={chart.x(OCT)} y1={TOP - 6} y2={lerp(TOP, BOTTOM + 6, c1)} stroke={C.cream} strokeWidth={6} />}
      {f < DO && c2 > 0 && <line x1={chart.x(NOV)} x2={chart.x(NOV)} y1={TOP - 6} y2={lerp(TOP, BOTTOM + 6, c2)} stroke={C.cream} strokeWidth={6} />}
      {sIn > 0 && sOut < 1 && (
        <Scissors x={sx + sOut * 420} y={lerp(TOP - 40, BOTTOM - 90, progress) - lerp(560, 0, sIn) - sOut * 300} open={first ? snip(...cut1) : snip(...cut2)} scale={1.15} opacity={1 - sOut} />
      )}
    </Stage>
  );
};
