import { clamp, lerp } from "../motion";
import { C, CX, MUKTA, SAFE } from "../theme";
import { captionGroups } from "../timing";

/** One group of 3 to 5 script words, with the spoken word in marigold. */
export const Captions = ({ f }: { f: number }) => {
  const group = captionGroups.find((g) => f >= g.from && f < g.to);
  if (!group) return null;
  const enter = clamp((f - group.from + 1) / 4);
  return (
    <div
      style={{
        position: "absolute",
        left: SAFE.left,
        width: SAFE.right - SAFE.left,
        top: 1330,
        height: 130,
        display: "flex",
        justifyContent: "center",
        alignItems: "center",
        gap: 17,
        fontFamily: MUKTA,
        fontWeight: 800,
        fontSize: 64,
        lineHeight: 1,
        whiteSpace: "nowrap",
        color: C.cream,
        transform: `translateY(${lerp(14, 0, enter)}px)`,
        transformOrigin: `${CX}px 1395px`,
        // A solid outline keeps captions readable over falling tickets and popcorn.
        WebkitTextStroke: `16px ${C.bg}`,
        paintOrder: "stroke",
      }}
    >
      {group.words.map((w, i) => {
        const next = group.words[i + 1]?.from ?? group.to;
        const on = f >= w.from && f < next;
        const t = clamp((f - w.from + 1) / 7);
        return (
          <span
            key={i}
            style={{
              color: on ? C.marigold : C.cream,
              display: "inline-block",
              // A quick hop as the word is spoken, then back on the line.
              transform: on ? `translateY(${-9 * Math.sin(Math.PI * t)}px)` : undefined,
            }}
          >
            {w.text}
          </span>
        );
      })}
    </div>
  );
};
