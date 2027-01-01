import { existsSync } from "node:fs";
import { Config } from "@remotion/cli/config";

Config.setVideoImageFormat("jpeg");
Config.setJpegQuality(95);
Config.setCodec("h264");
Config.setAudioCodec("aac");
Config.setPixelFormat("yuv420p");
Config.setColorSpace("bt709");
// Instagram re-encodes uploads, so aim for clean rather than huge.
Config.setCrf(23);
Config.setEncodingMaxRate("12M");
Config.setEncodingBufferSize("24M");
Config.setStillImageFormat("png");
Config.setOverwriteOutput(true);

// Remotion downloads its own browser unless one is already on the machine.
const browser = [process.env.REMOTION_BROWSER, "/opt/pw-browsers/chromium_headless_shell"].find((p) => p && existsSync(p));
if (browser) Config.setBrowserExecutable(browser);
