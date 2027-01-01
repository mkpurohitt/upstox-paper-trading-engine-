import type { CSSProperties, ReactNode } from "react";
import { ANTON, C, MUKTA } from "../theme";

type Props = {
  x: number;
  y: number;
  size: number;
  children: ReactNode;
  fill?: string;
  anchor?: "start" | "middle" | "end";
  opacity?: number;
  outline?: string;
  outlineWidth?: number;
  spacing?: number;
  style?: CSSProperties;
};

/** Anton: headlines and big numbers. `y` is the baseline. */
export const Big = ({ x, y, size, children, fill = C.cream, anchor = "middle", opacity, outline, outlineWidth = 14, spacing = 0, style }: Props) => (
  <text
    x={x}
    y={y}
    fontFamily={ANTON}
    fontSize={size}
    fill={fill}
    textAnchor={anchor}
    opacity={opacity}
    letterSpacing={spacing}
    stroke={outline}
    strokeWidth={outline ? outlineWidth : undefined}
    strokeLinejoin="round"
    paintOrder="stroke"
    style={style}
  >
    {children}
  </text>
);

/** Mukta: labels and sources. */
export const Label = ({ x, y, size, children, fill = C.cream, anchor = "middle", opacity, outline, outlineWidth = 10, spacing = 0, style }: Props) => (
  <text
    x={x}
    y={y}
    fontFamily={MUKTA}
    fontWeight={600}
    fontSize={size}
    fill={fill}
    textAnchor={anchor}
    opacity={opacity}
    letterSpacing={spacing}
    stroke={outline}
    strokeWidth={outline ? outlineWidth : undefined}
    strokeLinejoin="round"
    paintOrder="stroke"
    style={style}
  >
    {children}
  </text>
);
