import { random } from "remotion";
import { Big, Label } from "../components/Text";
import { Popcorn } from "../components/props";
import { Stage } from "../components/Stage";
import { BOX_OFFICE } from "../data";
import { crore, pct } from "../format";
import { clamp, count, easeInOut, easeOut, lerp, pop, ramp, slam } from "../motion";
import { C, CX } from "../theme";
import { cue, span } from "../timing";

const FLOOR = 1180;
const PX_PER_CRORE = 690 / BOX_OFFICE.gross[2026];
const TICKET_CRORE = 500;
const SW = 300;

/** A pile of tickets whose height is exactly proportional to `value`. */
const Stack = ({ x, value, color, edge, id }: { x: number; value: number; color: string; edge: string; id: string }) => {
  const h = value * PX_PER_CRORE;
  const t = TICKET_CRORE * PX_PER_CRORE;
  const n = Math.ceil(value / TICKET_CRORE);
  return (
    <g>
      <clipPath id={`st-${id}`}><rect x={x - SW} y={FLOOR - h} width={SW * 2} height={h} /></clipPath>
      <g clipPath={`url(#st-${id})`}>
        {Array.from({ length: n }, (_, i) => {
          const dx = (random(`${id}${i}`) * 2 - 1) * 9;
          const y = FLOOR - (i + 1) * t;
          return (
            <g key={i} transform={`translate(${x + dx} ${y})`}>
              <rect x={-SW / 2} y={0} width={SW} height={t} fill={i % 2 ? color : edge} />
              <rect x={-SW / 2} y={t - 3} width={SW} height={3} fill={C.bg} opacity={0.55} />
              <circle cx={-SW / 2} cy={t / 2} r={6} fill={C.hall} />
              <circle cx={SW / 2} cy={t / 2} r={6} fill={C.hall} />
              <line x1={SW / 2 - 62} x2={SW / 2 - 62} y1={4} y2={t - 5} stroke={C.bg} strokeWidth={4} strokeDasharray="4 5" opacity={0.5} />
            </g>
          );
        })}
      </g>
    </g>
  );
};

const bulbs = (() => {
  const [x0, y0, x1, y1] = [98, 308, 902, 722];
  const out: [number, number][] = [];
  const nx = 17;
  const ny = 9;
  for (let i = 0; i < nx; i++) out.push([lerp(x0, x1, i / nx), y0]);
  for (let i = 0; i < ny; i++) out.push([x1, lerp(y0, y1, i / ny)]);
  for (let i = 0; i < nx; i++) out.push([lerp(x1, x0, i / nx), y1]);
  for (let i = 0; i < ny; i++) out.push([x0, lerp(y1, y0, i / ny)]);
  return out;
})();

export const Movies = ({ f }: { f: number }) => {
  const { start } = span("movies");
  const land = cue("movies", "15,500");
  const record = cue("movies", "sabse");
  const sign = cue("movies", "Akeli");
  const title = cue("movies", "Ramayana");
  const world = cue("movies", "1,950");

  const old = BOX_OFFICE.gross[2025];
  const now = BOX_OFFICE.gross[2026];
  const v25 = count(f, start - 4, Math.round(lerp(start, land, 0.5)), old);
  const v26 = count(f, start, land, now);
  const done = slam(f, land, 1.35);
  const bump = f >= land ? done.scale : 1;

  // The stacks step back to make room for the marquee.
  const back = ramp(f, sign - 4, sign + 8, easeInOut);
  const scale = lerp(1, 0.56, back);
  const gap = ramp(f, record - 2, record + 8, easeOut);
  const tag = pop(f, record);
  const y25 = FLOOR - old * PX_PER_CRORE;
  const y26 = FLOOR - now * PX_PER_CRORE;
  const [xa, xb] = [272, 716];

  const drop = pop(f, sign - 1, 15, 150);
  const lit = f < title - 2 ? 0 : f < title + 5 ? (random(`lit${f}`) > 0.45 ? 1 : 0.25) : 1;
  const film = slam(f, world, 1.4);

  return (
    <>
      <svg viewBox="0 0 1080 1920" width={1080} height={1920} style={{ position: "absolute" }}>
        <Popcorn f={f} at={land} />
      </svg>
      <Stage f={f} from="movies">
        <g transform={`translate(${CX} ${lerp(0, 46, back)}) translate(0 ${FLOOR}) scale(${scale}) translate(${-CX} ${-FLOOR})`}>
          <ellipse cx={CX} cy={FLOOR + 6} rx={440} ry={16} fill="#000" opacity={0.35} />
          <Stack x={xa} value={v25} color="#B99A76" edge="#A58763" id="a" />
          <Stack x={xb} value={v26} color={C.marigold} edge="#F2A313" id="b" />

          {gap > 0 && (
            <g opacity={1 - back}>
              <line x1={xa + SW / 2 + 12} x2={lerp(xa + SW / 2 + 12, xb - SW / 2 - 14, gap)} y1={y25} y2={y25} stroke={C.cream} strokeWidth={5} strokeDasharray="4 13" strokeLinecap="round" />
              <path d={`M${xb - SW / 2 - 26} ${y25 - 3} V${lerp(y25, y26 + 4, gap)}`} stroke={C.cream} strokeWidth={6} strokeLinecap="round" />
            </g>
          )}
          {tag > 0 && back < 1 && (
            <g transform={`translate(${xb} ${(y25 + y26) / 2 + 92}) rotate(-5) scale(${tag})`} opacity={1 - back}>
              <rect x={-142} y={-66} width={284} height={132} rx={16} fill={C.bg} />
              <Big x={0} y={44} size={104} fill={C.marigold}>{pct(BOX_OFFICE.growthPct, 0)}</Big>
            </g>
          )}

          <Big x={xa} y={FLOOR - v25 * PX_PER_CRORE - 28} size={62} fill={C.cream}>{crore(v25)}</Big>
          <g transform={`translate(${xb} ${FLOOR - v26 * PX_PER_CRORE - 28}) scale(${bump})`}>
            <Big x={0} y={0} size={76} fill={C.marigold}>{crore(v26)}</Big>
          </g>
          <Big x={xa} y={FLOOR + 76} size={62} fill={C.creamDim} outline={C.bg}>2025</Big>
          <Big x={xb} y={FLOOR + 76} size={62} fill={C.cream} outline={C.bg}>2026</Big>
        </g>

        <Label x={CX} y={306} size={44} style={{ fontWeight: 800 }} opacity={1 - back}>India box office gross</Label>

        {drop > 0 && (
          <g transform={`translate(0 ${lerp(-620, 0, drop)})`}>
            <line x1={250} x2={250} y1={-400} y2={290} stroke="#6B4A3A" strokeWidth={8} />
            <line x1={750} x2={750} y1={-400} y2={290} stroke="#6B4A3A" strokeWidth={8} />
            <rect x={80} y={290} width={840} height={450} rx={26} fill="#6E1625" />
            <rect x={116} y={326} width={768} height={378} rx={10} fill={lit > 0.5 ? "#FFF3D8" : "#4B3A35"} opacity={lit > 0.5 ? 1 : 0.9} />
            {[0.34, 0.67].map((k) => (
              <line key={k} x1={116} x2={884} y1={lerp(326, 704, k)} y2={lerp(326, 704, k)} stroke="#000" strokeWidth={3} opacity={0.13} />
            ))}
            {bulbs.map(([x, y], i) => {
              const on = f > title && (i + Math.floor(f / 4)) % 3 !== 0;
              return (
                <g key={i}>
                  {on && <circle cx={x} cy={y} r={18} fill={C.marigold} opacity={0.28} />}
                  <circle cx={x} cy={y} r={9} fill={on ? "#FFE2A0" : "#7A4B22"} />
                </g>
              );
            })}
            <g fill={C.bg} opacity={lit > 0.5 ? 1 : 0.35}>
              <Big x={CX} y={448} size={112} fill={C.bg} spacing={5}>{BOX_OFFICE.topFilm.title[0].toUpperCase()}</Big>
              <Big x={CX} y={570} size={98} fill={C.bg} spacing={5}>{BOX_OFFICE.topFilm.title[1].toUpperCase()}</Big>
            </g>
            {film.visible && (
              <g transform={`translate(${CX} 652) scale(${film.scale})`} opacity={film.opacity}>
                <Big x={0} y={31} size={70} fill="#B01E2C">~{crore(BOX_OFFICE.topFilm.worldwideCrore)} worldwide</Big>
              </g>
            )}
          </g>
        )}
        <Label x={CX} y={1302} size={34} fill={C.creamDim} outline={C.bg} opacity={clamp((f - start) / 6)}>{BOX_OFFICE.source}</Label>
      </Stage>
    </>
  );
};
