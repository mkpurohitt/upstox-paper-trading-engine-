import { loadFont } from "@remotion/fonts";
import { staticFile } from "remotion";

export const W = 1080;
export const H = 1920;

/** Instagram's interface covers everything outside this box. */
export const SAFE = { left: 80, right: 920, top: 250, bottom: 1480 } as const;
/** Centre of the safe area, not of the frame. */
export const CX = (SAFE.left + SAFE.right) / 2;

export const C = {
  bg: "#14090B",
  hall: "#2B1016",
  panel: "#1E0E12",
  line: "#4A2A2F",
  curtain: "#5A1420",
  curtainDark: "#2C0A11",
  cream: "#F6E9D2",
  creamDim: "#BFAE98",
  marigold: "#FFB627",
  marigoldDark: "#D08A0C",
  green: "#2FBF71",
  red: "#FF4B3E",
} as const;

export const ANTON = "Anton";
export const MUKTA = "Mukta";

// The rupee sign lives in the latin-ext files, so both subsets are needed.
const LATIN =
  "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD";
const LATIN_EXT = "U+0100-02BA, U+1E00-1E9F, U+20A0-20AB, U+20AD-20C0";

const font = (family: string, file: string, weight: string) =>
  [
    ["latin", LATIN],
    ["latin-ext", LATIN_EXT],
  ].map(([subset, unicodeRange]) =>
    loadFont({
      family,
      url: staticFile(`fonts/${file}-${subset}-${weight}-normal.woff2`),
      weight,
      unicodeRange,
    }),
  );

export const fontsReady = Promise.all([
  ...font(ANTON, "anton", "400"),
  ...font(MUKTA, "mukta", "600"),
  ...font(MUKTA, "mukta", "800"),
]);
