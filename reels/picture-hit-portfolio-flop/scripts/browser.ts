import { existsSync } from "node:fs";
import path from "node:path";
import { bundle } from "@remotion/bundler";
import { selectComposition } from "@remotion/renderer";

export const root = path.resolve(import.meta.dirname, "..");

export const browserExecutable =
  [process.env.REMOTION_BROWSER, "/opt/pw-browsers/chromium_headless_shell"].find((p) => p && existsSync(p)) ?? null;

export const openReel = async (inputProps: Record<string, unknown> = {}) => {
  const serveUrl = await bundle({ entryPoint: path.join(root, "src", "index.ts"), publicDir: path.join(root, "public") });
  const composition = await selectComposition({ serveUrl, id: "Reel", inputProps, browserExecutable });
  return { serveUrl, composition, inputProps };
};
