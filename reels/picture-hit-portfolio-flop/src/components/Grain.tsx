import { useEffect, useState } from "react";
import { AbsoluteFill, continueRender, delayRender, random, staticFile } from "remotion";

const TILES = [0, 1, 2, 3].map((i) => staticFile(`grain/${i}.png`));

/** Light film grain, 10 new frames a second. Any faster triples the file size. */
export const Grain = ({ f }: { f: number }) => {
  const [handle] = useState(() => delayRender("Loading film grain"));
  useEffect(() => {
    Promise.all(
      TILES.map((src) => {
        const img = new Image();
        img.src = src;
        return img.decode();
      }),
    ).then(() => continueRender(handle));
  }, [handle]);
  const k = Math.floor(f / 3);
  const x = Math.floor(random(`gx${k}`) * 540);
  const y = Math.floor(random(`gy${k}`) * 540);
  return (
    <AbsoluteFill
      style={{
        backgroundImage: `url(${TILES[k % 4]})`,
        backgroundSize: "540px 540px",
        backgroundPosition: `${x}px ${y}px`,
        opacity: 0.3,
      }}
    />
  );
};
