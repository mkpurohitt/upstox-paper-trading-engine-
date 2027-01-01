import { scaleOf, toPoints } from "../components/chart";
import { Barrel, Chip, Coin, India, Popcorn, Screen, Sparks, fall } from "../components/props";
import { Stage } from "../components/Stage";
import { Big, Label } from "../components/Text";
import { MOVES, NIFTY_MONTHLY, NOV, OCT } from "../data";
import { RUPEE, pct } from "../format";
import { clamp, count, easeIn, easeInOut, easeOut, lerp, pop, ramp, shake, slam } from "../motion";
import { C } from "../theme";
import { cue, span } from "../timing";

// Cues, in the order they are spoken.
const START = span("why").start;
const AI = cue("why", "AI");
const INDIA = cue("why", "India");
const NAHI = cue("why", "nahi");
const CRUDE = cue("why", "crude");
const OCTOBER = cue("why", "October");
const LOW = cue("why", "11.8");
const PHIR = cue("twist", "Phir");
const NOVEMBER = cue("twist", "November");
const CRACK = cue("twist", "toota");
const VIDESHI = cue("twist", "Videshi");
const INTO = cue("twist", "India");
const RECORD = cue("twist", "record");
const INFLOW = cue("twist", "1.56");
const NIFTY = cue("twist", "Nifty");
const JUMP = cue("twist", "13.4");

const chart = scaleOf(116, 64, [22000, 26600], [1196, 846]);
const startLevel = NIFTY_MONTHLY[0].level;
const base = chart.y(startLevel);

/** How far the coin stream has flowed by frame f. It reverses in scene 6. */
const flow = (f: number) => {
  let s = 0;
  for (let k = START - 30; k < f; k++) {
    const stop = ramp(k, CRACK, CRACK + 6, easeOut);
    const back = ramp(k, VIDESHI - 2, VIDESHI + 10, easeInOut);
    s += 0.0155 * (1 - stop) - 0.02 * back;
  }
  return s;
};

const bezier = (p: number[][], u: number) => {
  const v = 1 - u;
  return [0, 1].map((k) => v * v * p[0][k] + 2 * v * u * p[1][k] + u * u * p[2][k]);
};

export const WhyTwist = ({ f }: { f: number }) => {
  const p = ramp(f, OCTOBER - 8, OCTOBER + 8, easeInOut);
  const mix = (a: number, b: number) => lerp(a, b, p);

  const cracked = f >= CRACK;
  const crack = cracked ? ramp(f, CRACK, CRACK + 7) : 0;
  const leave = f - (VIDESHI + 8); // the broken chip and the barrel drop away
  const homeward = ramp(f, VIDESHI - 4, VIDESHI + 8, easeInOut);
  const fromAbroad = ramp(f, VIDESHI + 6, VIDESHI + 20, easeInOut);

  const chipX = mix(690, 764);
  const chipY = mix(520, 446) + fall(leave, 3.4);
  const indiaX = mix(276, 204);
  const indiaY = mix(930, 478);
  const indiaS = mix(1.06, 0.72);
  const swell = 1 + 0.05 * ramp(f, INTO, INTO + 10) + 0.02 * Math.sin(f / 4) * ramp(f, INTO, INTO + 10);

  const path = [
    [lerp(-70, indiaX, homeward), lerp(mix(650, 300), indiaY - 20, homeward)],
    [mix(330, lerp(430, 380, homeward)), mix(600, lerp(232, 250, homeward))],
    [lerp(mix(690, 764), 1150, fromAbroad), lerp(mix(520, 446), 268, fromAbroad)],
  ];
  const r = mix(40, 29);
  const s = flow(f);
  const more = ramp(f, INTO, RECORD + 6);
  const N = 14;
  const coins = Array.from({ length: N * 2 }, (_, i) => {
    const extra = i >= N;
    const u = (((i / N + (extra ? 0.5 / N : 0) + s) % 1) + 1) % 1;
    const [x, y] = bezier(path, u);
    const wobble = Math.sin(i * 2.4) * mix(26, 13);
    const sink = homeward * clamp(1 - u / 0.14);
    const swallow = (1 - fromAbroad) * clamp((u - 0.86) / 0.14);
    return { i, x, y: y + wobble, size: (1 - sink) * (1 - swallow) * (extra ? more : 1), u };
  });

  const b = f - CRUDE;
  const bounce = b >= 0 ? Math.abs(Math.sin(b * 0.42)) * 46 * Math.exp(-b / 5) : 0;
  const barrelDrop = b >= 0 ? 0 : lerp(0, -1300, clamp(-b / 9) ** 0.8);
  const arrow = ramp(f, CRUDE + 3, CRUDE + 14);

  const toOct = ramp(f, OCTOBER + 2, LOW, easeInOut) * OCT;
  const toNov = ramp(f, NIFTY + 4, JUMP, easeIn);
  const month = toOct + toNov;
  const tip = [chart.x(month), chart.y(chart.at(month))];
  const low = slam(f, LOW);
  const jump = slam(f, JUMP);
  const inflow = slam(f, INFLOW, 1.25);
  const board = pop(f, RECORD - 2, 15, 170);
  const nov = ramp(f, NOVEMBER, NOVEMBER + 8);

  const hits = [
    shake(f, CRUDE, 14, 9),
    shake(f, LOW, 14, 10),
    shake(f, CRACK, 20, 12),
    shake(f, INFLOW, 8, 7),
    shake(f, JUMP, 14, 10),
  ].reduce((a, h) => ({ x: a.x + h.x, y: a.y + h.y }), { x: 0, y: 0 });

  return (
    <>
      <svg viewBox="0 0 1080 1920" width={1080} height={1920} style={{ position: "absolute" }}>
        <Popcorn f={f} at={JUMP} n={28} />
      </svg>
      <Stage f={f} from="why" to="twist" exit="whip" offset={hits}>
        {/* India, and the chip everyone is chasing */}
        <India id="wt" x={indiaX} y={indiaY} scale={indiaS * swell} fill={ramp(f, INTO, JUMP, easeInOut)} glow={ramp(f, INTO, INTO + 12)} />
        {leave < 26 && (
          <Chip
            id="ai"
            f={f}
            x={chipX}
            y={chipY}
            scale={mix(1.05, 0.7) * (1 + 0.08 * Math.exp(-Math.max(0, f - AI) / 4) * (f >= AI ? 1 : 0))}
            glow={lerp(0.25, 1, ramp(f, AI - 4, AI + 4))}
            crack={crack}
          />
        )}
        {coins.map((c) =>
          c.size > 0.03 ? <Coin key={c.i} x={c.x} y={c.y} r={r * c.size} spin={f / 6 + c.i * 1.1} /> : null,
        )}
        <Sparks f={f} at={CRACK} x={mix(690, 764)} y={mix(520, 446)} n={18} reach={230} />

        {/* No big AI stocks at home: an empty chip socket, then a cross */}
        {f >= INDIA - 1 && f < OCTOBER + 4 && (
          <g transform={`translate(${indiaX - 34} ${indiaY + 2}) scale(${pop(f, INDIA) * (1 - p)})`}>
            <rect x={-62} y={-62} width={124} height={124} rx={16} fill={C.bg} fillOpacity={0.55} stroke={C.cream} strokeWidth={6} strokeDasharray="16 12" strokeDashoffset={f < NAHI ? -f : 0} />
            <Big x={0} y={31} size={72} fill={C.creamDim}>AI</Big>
            {f >= NAHI && (
              <g stroke={C.red} strokeWidth={17} strokeLinecap="round">
                <line x1={-66} y1={-66} x2={lerp(-66, 66, ramp(f, NAHI, NAHI + 4))} y2={lerp(-66, 66, ramp(f, NAHI, NAHI + 4))} />
                {f > NAHI + 3 && <line x1={66} y1={-66} x2={lerp(66, -66, ramp(f, NAHI + 3, NAHI + 7))} y2={lerp(-66, 66, ramp(f, NAHI + 3, NAHI + 7))} />}
              </g>
            )}
          </g>
        )}

        {f >= CRUDE - 9 && leave < 26 && (
          <>
            <Barrel
              x={mix(650, 486)}
              y={mix(1058, 520) + barrelDrop - bounce + fall(leave, 3)}
              scale={mix(1, 0.5)}
              rot={b < 0 ? -14 : lerp(-14, 0, clamp(b / 5)) + Math.max(0, leave) * 2}
            />
            {arrow > 0 && p < 1 && (
              <g opacity={1 - p} stroke={C.red} strokeWidth={22} strokeLinecap="round" strokeLinejoin="round" fill="none">
                <path d={`M836 1206 V${lerp(1206, 930, arrow)}`} />
                <path d={`M796 ${lerp(1206, 930, arrow) + 44} L836 ${lerp(1206, 930, arrow)} L876 ${lerp(1206, 930, arrow) + 44}`} />
              </g>
            )}
          </>
        )}

        {/* Record inflow */}
        {board > 0 && (
          <g transform={`translate(${lerp(1000, 0, board)} 0)`}>
            <g transform={`translate(650 500) scale(${f >= INFLOW ? inflow.scale : 1}) translate(-650 -500)`}>
              <Big x={386} y={546} size={170} anchor="start" fill={C.cream}>
                {`${RUPEE}${count(f, RECORD - 2, INFLOW, MOVES.fpiInflowLakhCrore).toFixed(2)}`}
              </Big>
              <Big x={752} y={468} size={68} anchor="start" fill={C.cream}>LAKH</Big>
              <Big x={752} y={546} size={68} anchor="start" fill={C.cream}>CRORE</Big>
            </g>
            <Label x={388} y={606} size={35.5} anchor="start" fill={C.cream}>{MOVES.fpiLabel}</Label>
          </g>
        )}

        {/* The Nifty, showing on the big screen */}
        {p > 0 && (
          <g transform={`translate(0 ${lerp(760, 0, p)})`}>
            <Screen x={84} y={676} w={832} h={614} id="line" />
            <Label x={116} y={738} size={42} anchor="start" style={{ fontWeight: 800 }}>Nifty 50, 2026</Label>
            {nov > 0 && (
              <rect x={chart.x(OCT)} y={790} width={64} height={lerp(0, 424, nov)} fill={C.marigold} opacity={0.16 + 0.07 * Math.sin(f / 3)} />
            )}
            <line x1={chart.x(0)} x2={chart.x(12)} y1={base} y2={base} stroke={C.creamDim} strokeWidth={4} strokeDasharray="3 13" strokeLinecap="round" />
            <Label x={116} y={base - 18} size={33} anchor="start" fill={C.creamDim}>Start of year</Label>
            {[1, 4, 7, 10, 11].map((i) => {
              if (i === NOV && nov <= 0) return null;
              return (
                <Label key={i} x={chart.x(i - 0.5)} y={1256} size={34} fill={i === NOV ? C.marigold : C.creamDim} opacity={i === NOV ? nov : 1}>
                  {NIFTY_MONTHLY[i].month}
                </Label>
              );
            })}

            <g opacity={lerp(1, 0.35, toNov)}>
              {low.visible && (
                <g opacity={low.opacity}>
                  <line x1={chart.x(OCT)} x2={chart.x(OCT)} y1={base + 12} y2={lerp(base, chart.y(NIFTY_MONTHLY[OCT].level) - 22, low.opacity)} stroke={C.red} strokeWidth={6} strokeDasharray="2 13" strokeLinecap="round" />
                  <g transform={`translate(566 ${base + 66}) scale(${low.scale})`}>
                    <Big x={0} y={50} size={116} fill={C.red} outline={C.panel} outlineWidth={22}>{pct(MOVES.toOctoberPct)}</Big>
                  </g>
                </g>
              )}
            </g>
            {toOct > 0 && (
              <polyline points={toPoints(chart.line(0, Math.min(month, OCT)))} fill="none" stroke={C.red} strokeWidth={11} strokeLinecap="round" strokeLinejoin="round" />
            )}
            {toNov > 0 && (
              <polyline points={toPoints(chart.line(OCT, month))} fill="none" stroke={C.green} strokeWidth={17} strokeLinecap="round" strokeLinejoin="round" />
            )}
            {toOct > 0 && (
              <>
                <circle cx={tip[0]} cy={tip[1]} r={26 + 5 * Math.sin(f / 3)} fill={toNov > 0 ? C.green : C.red} opacity={0.3} />
                <circle cx={tip[0]} cy={tip[1]} r={13} fill={C.cream} />
              </>
            )}
            {jump.visible && (
              <g transform={`translate(700 ${base - 78}) scale(${jump.scale})`} opacity={jump.opacity}>
                <Big x={0} y={54} size={134} fill={C.green} outline={C.panel} outlineWidth={22}>{pct(MOVES.novemberPct)}</Big>
              </g>
            )}
          </g>
        )}
        {f >= PHIR - 2 && f < PHIR + 5 && <rect x={84} y={676} width={832} height={614} rx={16} fill={C.cream} opacity={0.22 * (1 - Math.abs(f - PHIR - 1) / 4)} />}
      </Stage>
    </>
  );
};
