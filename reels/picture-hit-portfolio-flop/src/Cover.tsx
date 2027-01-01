import { AbsoluteFill } from "remotion";
import { CUT } from "./components/Stage";
import { Big } from "./components/Text";
import { TITLE } from "./data";
import { Picture } from "./Reel";
import { C, CX, H, W } from "./theme";
import { cue, span } from "./timing";

/** The hook just after FLOP lands, when both numbers are on screen, with the title where captions go. */
export const Cover = () => {
  const [hit, flop] = TITLE.toUpperCase().split(", ");
  return (
    <AbsoluteFill>
      <Picture f={Math.min(cue("hook", "flop") + 10, span("hook").end - CUT - 1)} captions={false} />
      <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} style={{ position: "absolute" }}>
        <Big x={CX} y={1420} size={76} fill={C.cream}>
          {hit}, <tspan fill={C.marigold}>{flop}</tspan>
        </Big>
      </svg>
    </AbsoluteFill>
  );
};
