import { random } from "remotion";
import { Big, Label } from "../components/Text";
import { Screen, Stamp, ticketPath } from "../components/props";
import { Stage } from "../components/Stage";
import { BOX_OFFICE, NIFTY_2026, NIFTY_YEARLY } from "../data";
import { pct } from "../format";
import { clamp, easeIn, easeInOut, easeOut, lerp, ramp, shake, slam } from "../motion";
import { C, CX } from "../theme";
import { cue, cueEnd } from "../timing";

export const TW = 800;
export const TH = 860;

const LAND = cue("hook", "16");
const TEAR = cueEnd("hook", "percent", 1) + 1;
const NIFTY_AT = cue("hook", "3");

/**
 * Where the ticket is on a given frame. Defined before frame 0 as well, so the
 * last frames of the reel can run into the first one without a visible seam.
 */
export const hookPose = (f: number) => {
  const t = ramp(f, -14, LAND, easeOut);
  const settle = ramp(f, TEAR, TEAR + 12, easeInOut);
  return {
    x: CX + lerp(130, 0, t),
    y: lerp(lerp(640, 750, t), 702, settle),
    rot: lerp(lerp(15, -2, t), -2.5, settle) + Math.sin(f / 5) * 1.6 * (1 - t),
    scale: lerp(lerp(0.8, 1, t), 0.97, settle),
  };
};

/** The tear, as points from left to right in ticket coordinates. */
const TEAR_LINE = Array.from({ length: 27 }, (_, i) => {
  const u = i / 26;
  const x = lerp(-TW / 2 - 20, TW / 2 + 20, u);
  const y = lerp(62, 6, u) + (random(`tear${i}`) * 2 - 1) * 17;
  return [x, y] as const;
});
const tearPts = TEAR_LINE.map((p) => p.join(",")).join(" ");

const BARCODE = (() => {
  const bars: { x: number; w: number }[] = [];
  let x = 0;
  for (let i = 0; x < 620; i++) {
    const w = 4 + Math.floor(random(`bar${i}`) * 4) * 4;
    bars.push({ x, w });
    x += w + 5 + Math.floor(random(`gap${i}`) * 3) * 4;
  }
  return bars.filter((b) => b.x + b.w <= 620);
})();

/** The uncut marigold ticket, centred on 0,0. */
export const TicketFace = ({ numberScale = 1, part }: { numberScale?: number; part?: "top" | "bottom" }) => (
  <g>
    <path d={ticketPath(TW, TH, { teeth: 16, bite: 32, biteY: 34 })} fill={C.marigold} />
    <rect x={-TW / 2 + 28} y={-TH / 2 + 34} width={TW - 56} height={TH - 68} rx={10} fill="none" stroke={C.bg} strokeWidth={5} opacity={0.35} />
    <line x1={-TW / 2 + 50} x2={TW / 2 - 50} y1={34} y2={34} stroke={C.bg} strokeWidth={6} strokeDasharray="4 18" strokeLinecap="round" opacity={0.5} />
    {part !== "bottom" && (
      <>
        <Label x={0} y={-322} size={48} fill={C.bg} style={{ fontWeight: 800 }}>{BOX_OFFICE.hookLabel}</Label>
        <g transform={`translate(0 -150) scale(${numberScale})`}>
          <Big x={0} y={130} size={300} fill={C.bg}>{pct(BOX_OFFICE.growthPct, 0)}</Big>
        </g>
      </>
    )}
    {part !== "top" && (
      <>
        <Big x={0} y={196} size={118} fill={C.bg} spacing={10}>ADMIT ONE</Big>
        <g transform="translate(-310 236)">
          {BARCODE.map((b) => (
            <rect key={b.x} x={b.x} y={0} width={b.w} height={112} fill={C.bg} />
          ))}
        </g>
      </>
    )}
  </g>
);

const Half = ({ side, numberScale }: { side: "top" | "bottom"; numberScale: number }) => {
  const edge = side === "top" ? -TH : TH;
  return (
    <g>
      <clipPath id={`half-${side}`}>
        <polygon points={`${-TW},${edge} ${tearPts} ${TW},${edge}`} />
      </clipPath>
      <g clipPath={`url(#half-${side})`}>
        <TicketFace numberScale={numberScale} part={side} />
        {/* Torn paper fibre along the rip */}
        <polyline points={tearPts} fill="none" stroke="#FFE9BE" strokeWidth={22} strokeLinejoin="round" />
      </g>
    </g>
  );
};

export const Hook = ({ f }: { f: number }) => {
  const pose = hookPose(f);
  const land = f >= LAND ? Math.exp(-(f - LAND) / 3) * Math.cos((f - LAND) * 0.9) : 0;
  const numberScale = f < LAND ? 1 : 1 + 0.1 * land;
  const torn = f >= TEAR;
  const u = f - TEAR;
  const hit = cue("hook", "hit");
  const flop = cue("hook", "flop");
  const s1 = shake(f, LAND, 12, 9);
  const s2 = shake(f, NIFTY_AT, 18, 12);
  const s3 = shake(f, hit, 8, 7);
  const s4 = shake(f, flop, 14, 10);

  // Slope from the start of the year (0%) to the end, on a linear scale.
  const pxPerPct = 104;
  const end = NIFTY_YEARLY[NIFTY_YEARLY.length - 1].pct;
  const [x0, x1, zero] = [124, 872, 868];
  const draw = ramp(f, TEAR + 3, NIFTY_AT, easeIn);
  const tipX = lerp(x0, x1, draw);
  const tipY = zero - end * pxPerPct * draw;
  const num = slam(f, NIFTY_AT);
  const reveal = ramp(f, TEAR, TEAR + 7);
  const angle = (Math.atan2(-end * pxPerPct, x1 - x0) * 180) / Math.PI;

  return (
    <Stage f={f} from="hook" enter="none" offset={{ x: s1.x + s2.x + s3.x + s4.x, y: s1.y + s2.y + s3.y + s4.y }}>
      {torn && (
        <g opacity={clamp(reveal * 2)} transform={`translate(0 ${lerp(50, 0, reveal)})`}>
          <Screen x={90} y={790} w={820} h={496} id="hook">
            <defs>
              <linearGradient id="hookFall" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0" stopColor={C.red} stopOpacity="0.42" />
                <stop offset="1" stopColor={C.red} stopOpacity="0.06" />
              </linearGradient>
              <clipPath id="hookScreen"><rect x={92} y={792} width={816} height={492} rx={14} /></clipPath>
            </defs>
            <g clipPath="url(#hookScreen)">
              <line x1={x0} x2={x1} y1={zero} y2={zero} stroke={C.creamDim} strokeWidth={4} strokeDasharray="4 14" strokeLinecap="round" />
              <polygon points={`${x0},${zero} ${tipX},${zero} ${tipX},${tipY}`} fill="url(#hookFall)" />
              <line x1={x0} y1={zero} x2={tipX} y2={tipY} stroke={C.red} strokeWidth={17} strokeLinecap="round" />
              {draw > 0.04 && (
                <path d="M0 0 L-46 -30 L-36 0 L-46 30 Z" transform={`translate(${tipX + 12} ${tipY + 5}) rotate(${angle})`} fill={C.red} stroke={C.red} strokeWidth={8} strokeLinejoin="round" />
              )}
            </g>
          </Screen>
          <Label x={884} y={846} size={40} anchor="end" opacity={reveal}>{NIFTY_2026.hookLabel}</Label>
          {num.visible && (
            <g transform={`translate(402 1142) scale(${num.scale})`} opacity={num.opacity}>
              <Big x={0} y={106} size={238} fill={C.red} outline={C.panel} outlineWidth={30}>{pct(NIFTY_2026.pct)}</Big>
            </g>
          )}
        </g>
      )}

      {torn && u < 26 && (
        <g transform={`translate(${pose.x - u * 7} ${750 + 0.5 * 4.6 * u * u}) rotate(${-2 - u * 1.9})`}>
          <Half side="bottom" numberScale={1} />
        </g>
      )}
      <g transform={`translate(${pose.x} ${pose.y}) rotate(${pose.rot}) scale(${pose.scale})`}>
        {torn ? <Half side="top" numberScale={numberScale} /> : <TicketFace numberScale={numberScale} />}
      </g>

      <Stamp f={f} at={hit} x={214} y={771} text="HIT" color={C.green} size={138} rot={-9} />
      <Stamp f={f} at={flop} x={766} y={962} text="FLOP" color={C.cream} ink={C.red} size={130} rot={-7} />
    </Stage>
  );
};
