import { useEffect, useLayoutEffect, useState } from "react";
import { AbsoluteFill, Audio, Sequence, continueRender, delayRender, staticFile, useCurrentFrame } from "remotion";
import { Captions } from "./components/Captions";
import { Grain } from "./components/Grain";
import { Hall } from "./components/Hall";
import { auditFrame } from "./audit";
import { clamp } from "./motion";
import { End } from "./scenes/End";
import { Hook } from "./scenes/Hook";
import { Movies } from "./scenes/Movies";
import { Streak } from "./scenes/Streak";
import { WhatIf } from "./scenes/WhatIf";
import { WhyTwist } from "./scenes/WhyTwist";
import { World } from "./scenes/World";
import { SFX } from "./sfx";
import { C, fontsReady } from "./theme";
import { cue, hasVoice } from "./timing";

const cheer = (f: number, at: number) => (f < at ? 0 : clamp(1 - (f - at) / 40));

export type ReelProps = { audit?: boolean };

export const Picture = ({ f, captions = true }: { f: number; captions?: boolean }) => {
  const [handle] = useState(() => delayRender("Loading fonts"));
  const [ready, setReady] = useState(false);
  useEffect(() => {
    fontsReady.then(() => {
      setReady(true);
      continueRender(handle);
    });
  }, [handle]);
  if (!ready) return <AbsoluteFill style={{ backgroundColor: C.bg }} />;
  const excite = Math.max(cheer(f, cue("movies", "15,500")), cheer(f, cue("twist", "13.4")));
  return (
    <AbsoluteFill style={{ backgroundColor: C.bg, overflow: "hidden" }}>
      <Hall f={f} excite={excite} />
      <Hook f={f} />
      <Movies f={f} />
      <Streak f={f} />
      <World f={f} />
      <WhyTwist f={f} />
      <WhatIf f={f} />
      <End f={f} />
      <Grain f={f} />
      {captions && <Captions f={f} />}
    </AbsoluteFill>
  );
};

export const Reel = ({ audit = false }: ReelProps) => {
  const f = useCurrentFrame();
  useLayoutEffect(() => {
    if (audit) auditFrame(f);
  });
  return (
    <>
      <Picture f={f} />
      {hasVoice && <Audio src={staticFile("voiceover.mp3")} />}
      {SFX.map((s, i) => (
        <Sequence key={i} from={s.at} durationInFrames={30} layout="none">
          <Audio src={staticFile(`sfx/${s.file}.wav`)} volume={s.volume} />
        </Sequence>
      ))}
    </>
  );
};
