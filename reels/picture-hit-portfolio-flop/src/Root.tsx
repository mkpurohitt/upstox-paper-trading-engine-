import { Composition, Still } from "remotion";
import { Cover } from "./Cover";
import { FPS } from "./data";
import { Reel } from "./Reel";
import { H, W } from "./theme";
import { DURATION } from "./timing";

export const Root = () => (
  <>
    <Composition id="Reel" component={Reel} durationInFrames={DURATION} fps={FPS} width={W} height={H} defaultProps={{ audit: false }} />
    <Still id="Cover" component={Cover} width={W} height={H} />
  </>
);
