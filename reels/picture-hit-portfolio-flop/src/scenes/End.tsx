import { ticketPath } from "../components/props";
import { Stage } from "../components/Stage";
import { Big, Label } from "../components/Text";
import { END } from "../data";
import { clamp, easeIn, easeInOut, lerp, pop, ramp, shake } from "../motion";
import { C, CX, H, W } from "../theme";
import { cue, span } from "../timing";
import { TicketFace, hookPose } from "./Hook";

const SNAP = cue("end", "2027") + 1;
const HIT = cue("end", "hit");
const PICTURE = cue("end", "picture");
const PORTFOLIO = cue("end", "portfolio");
const COMMENT = cue("end", "Comment");
const LAST = span("end").end;
/** The PICTURE ticket turns into the hook's ticket over these frames. */
const TURN = LAST - 15;

const TW = 404;
const TH = 340;
const ticket = ticketPath(TW, TH, { teeth: 9, bite: 22, biteY: 46 });

const Reel = ({ f }: { f: number }) => (
  <g transform={`rotate(${f * 3})`}>
    <circle r={72} fill={C.bg} />
    {[0, 1, 2, 3, 4].map((i) => {
      const a = (i / 5) * Math.PI * 2;
      return <circle key={i} cx={Math.cos(a) * 41} cy={Math.sin(a) * 41} r={17} fill={C.marigold} />;
    })}
    <circle r={10} fill={C.marigold} />
  </g>
);

const Briefcase = () => (
  <g>
    <rect x={-84} y={-44} width={168} height={110} rx={16} fill={C.bg} />
    <path d="M-34 -46 V-62 Q-34 -76 -20 -76 H20 Q34 -76 34 -62 V-46" fill="none" stroke={C.bg} strokeWidth={13} />
    <path d="M-84 4 H84" stroke={C.cream} strokeWidth={6} />
    <rect x={-15} y={-10} width={30} height={28} rx={6} fill={C.cream} />
  </g>
);

const PictureFace = ({ f }: { f: number }) => (
  <g>
    <path d={ticket} fill={C.marigold} />
    <g transform="translate(0 -62)"><Reel f={f} /></g>
    <line x1={-TW / 2 + 34} x2={TW / 2 - 34} y1={46} y2={46} stroke={C.bg} strokeWidth={5} strokeDasharray="3 14" strokeLinecap="round" opacity={0.5} />
    <Big x={0} y={136} size={80} fill={C.bg} spacing={2}>{END.tickets[0]}</Big>
  </g>
);

const PortfolioFace = () => (
  <g>
    <path d={ticket} fill={C.cream} />
    <g transform="translate(0 -58)"><Briefcase /></g>
    <line x1={-TW / 2 + 34} x2={TW / 2 - 34} y1={46} y2={46} stroke={C.bg} strokeWidth={5} strokeDasharray="3 14" strokeLinecap="round" opacity={0.5} />
    <Big x={0} y={136} size={80} fill={C.bg} spacing={2}>{END.tickets[1]}</Big>
  </g>
);

const Stripes = ({ y }: { y: number }) => (
  <g>
    <rect x={170} y={y} width={660} height={66} rx={8} fill={C.cream} />
    {[0, 1, 2, 3, 4].map((i) => (
      <polygon key={i} points={`${196 + i * 132},${y} ${262 + i * 132},${y} ${232 + i * 132},${y + 66} ${166 + i * 132},${y + 66}`} fill="#1C0D11" />
    ))}
  </g>
);

export const End = ({ f }: { f: number }) => {
  const open = f < SNAP ? lerp(21, 0, ramp(f, SNAP - 5, SNAP, easeIn)) : 0;
  const kick = f >= SNAP ? Math.exp(-(f - SNAP) / 3) * Math.cos((f - SNAP) * 1.1) : 0;
  const sh = shake(f, SNAP, 16, 9);
  const a = pop(f, PICTURE);
  const b = pop(f, PORTFOLIO);
  const c = pop(f, COMMENT);
  const gone = ramp(f, TURN, TURN + 11, easeIn);
  const question = pop(f, HIT, 11, 220);
  const sway = (k: number) => Math.sin((f - PORTFOLIO) / 5 + k) * 2.2 * clamp((f - PORTFOLIO - 6) / 10);

  // Before their words arrive the two tickets wait face down.
  const [ax, ay, ar] = [286, 1050, -4 + sway(0)];
  const t = clamp((f - TURN) / (LAST - 1 - TURN));
  const e = easeInOut(t);
  const pose = hookPose(f - LAST);
  const push = lerp(1, 0.97, e);

  return (
    <>
      <Stage f={f} from="end" exit="none" offset={sh}>
        <g transform={`translate(0 ${-1150 * gone})`}>
          <g transform={`translate(${CX} 620) scale(${1 + 0.035 * kick}) translate(${-CX} -620)`}>
            <rect x={170} y={430} width={660} height={396} rx={18} fill="#1C0D11" stroke={C.cream} strokeWidth={6} />
            <Stripes y={430} />
            <Big x={CX} y={772} size={268} fill={C.cream} spacing={6}>{END.year}</Big>
            <g transform={`rotate(${-open} 184 424)`}>
              <Stripes y={358} />
            </g>
            <circle cx={190} cy={424} r={15} fill={C.marigold} />
          </g>
          {question > 0 && (
            <g transform={`translate(806 470) rotate(12) scale(${question})`}>
              <circle r={64} fill={C.marigold} stroke={C.bg} strokeWidth={10} />
              <Big x={0} y={42} size={100} fill={C.bg}>?</Big>
            </g>
          )}
        </g>
        <g transform={`translate(${714 + gone * 700} ${1050 + gone * 120}) rotate(${4 - sway(1.6) + gone * 30}) scale(${lerp(0.9, 1, b)})`}>
          <TicketBack />
          {b > 0 && <g transform={`scale(${clamp(b, 0, 1.2)} 1)`}><PortfolioFace /></g>}
        </g>
        {f < TURN && (
          <g transform={`translate(${ax} ${ay}) rotate(${ar}) scale(${lerp(0.9, 1, a)})`}>
            <TicketBack />
            {a > 0 && <g transform={`scale(${clamp(a, 0, 1.2)} 1)`}><PictureFace f={f} /></g>}
          </g>
        )}
        {c > 0 && (
          <g transform={`translate(${CX} ${892 - gone * 1200}) scale(${c})`}>
            <path d="M-96 -62 H96 Q122 -62 122 -36 V26 Q122 52 96 52 H-28 L-66 92 L-62 52 H-96 Q-122 52 -122 26 V-36 Q-122 -62 -96 -62 Z" fill={C.cream} stroke={C.bg} strokeWidth={10} />
            {[-52, 0, 52].map((x, i) => (
              <circle key={x} cx={x} cy={-5 - Math.max(0, Math.sin(f / 3 - i * 0.9)) * 14} r={15} fill={C.bg} />
            ))}
          </g>
        )}
        <Label x={CX} y={1292} size={36} fill={C.cream} opacity={1 - gone}>{END.footer}</Label>
      </Stage>

      {/* Loop: the next thing after this is frame 0 of the hook */}
      {f >= TURN && f < LAST && (
        <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} style={{ position: "absolute" }}>
          <g transform={`translate(${CX} 800) scale(${push}) translate(${-CX} -800)`}>
            <g transform={`translate(${lerp(ax, pose.x, e)} ${lerp(ay, pose.y, e)}) rotate(${lerp(ar, pose.rot, e)}) scale(${Math.abs(Math.cos(Math.PI * e))} 1)`}>
              {e < 0.5 ? (
                <g transform={`scale(${lerp(1, 1.6, e * 2)})`}><PictureFace f={f} /></g>
              ) : (
                <g transform={`scale(${lerp(0.7, pose.scale, (e - 0.5) * 2)})`}><TicketFace /></g>
              )}
            </g>
          </g>
        </svg>
      )}
    </>
  );
};

const TicketBack = () => (
  <g>
    <path d={ticket} fill="#4A2229" />
    <path d={ticket} fill="none" stroke={C.cream} strokeOpacity={0.35} strokeWidth={4} />
  </g>
);
