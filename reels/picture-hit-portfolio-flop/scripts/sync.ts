/**
 * Writes src/timing.json.
 *
 * With voiceover.mp3 in the project root: copies it to public/, transcribes it
 * on this machine with Whisper, and times every scene and word from the voice.
 * Without it: uses the fallback timings in src/data.ts, and no voice track.
 */
import { execFileSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";
import { align } from "../src/align";
import { FPS, SCRIPT } from "../src/data";
import type { TimedWord, Timing } from "../src/timing-types";
import { fallbackScenes, normalise } from "../src/words";

const root = path.resolve(import.meta.dirname, "..");
const voice = path.join(root, "voiceover.mp3");
const publicVoice = path.join(root, "public", "voiceover.mp3");
const transcriptFile = path.join(root, "src", "transcript.json");
const MODEL = (process.env.WHISPER_MODEL ?? "medium") as "medium";
const WHISPER_VERSION = "1.7.4";

const save = (t: Timing) =>
  writeFileSync(path.join(root, "src", "timing.json"), `${JSON.stringify(t, null, 2)}\n`);

const hear = async (): Promise<TimedWord[]> => {
  if (existsSync(transcriptFile) && statSync(transcriptFile).mtimeMs > statSync(voice).mtimeMs) {
    console.log("Using the saved transcript in src/transcript.json");
    return JSON.parse(readFileSync(transcriptFile, "utf8"));
  }
  const whisper = await import("@remotion/install-whisper-cpp");
  const dir = path.join(root, "whisper");
  await whisper.installWhisperCpp({ to: dir, version: WHISPER_VERSION });
  await whisper.downloadWhisperModel({ model: MODEL, folder: dir });
  const wav = path.join(dir, "voiceover-16k.wav");
  execFileSync("npx", ["remotion", "ffmpeg", "-y", "-i", voice, "-ar", "16000", "-ac", "1", wav], {
    cwd: root,
    stdio: "ignore",
  });
  const output = await whisper.transcribe({
    inputPath: wav,
    whisperPath: dir,
    whisperCppVersion: WHISPER_VERSION,
    model: MODEL,
    tokenLevelTimestamps: true,
    language: "en",
    // Showing Whisper the script nudges it towards the same Hinglish spellings.
    additionalArgs: [["--prompt", SCRIPT.map((s) => s.vo).join(" ")]],
  });
  const words: TimedWord[] = [];
  for (const c of whisper.toCaptions({ whisperCppOutput: output }).captions) {
    const text = c.text.trim();
    if (!text) continue;
    const startsWord = /^\s/.test(c.text) || words.length === 0;
    if (startsWord) words.push({ text, start: c.startMs / 1000, end: c.endMs / 1000 });
    else {
      words[words.length - 1].text += text;
      words[words.length - 1].end = c.endMs / 1000;
    }
  }
  writeFileSync(transcriptFile, `${JSON.stringify(words, null, 2)}\n`);
  return words;
};

mkdirSync(path.join(root, "public"), { recursive: true });

if (!existsSync(voice)) {
  rmSync(publicVoice, { force: true });
  save({ source: "fallback", duration: SCRIPT[SCRIPT.length - 1].to, scenes: fallbackScenes() });
  console.log("No voiceover.mp3 found: using the fallback timings, with no voice track.");
} else {
  copyFileSync(voice, publicVoice);
  const { scenes, duration, guessed } = align(await hear());
  save({ source: "voiceover", duration, scenes });
  console.log(`Synced to voiceover.mp3: ${duration.toFixed(1)} s, ${scenes.length} scenes`);
  const all = scenes.flatMap((s) => s.words);
  console.log("Numbers and the frames they land on:");
  for (const w of all.filter((w) => /^\d/.test(normalise(w.text))))
    console.log(`  ${w.text.padEnd(8)} ${w.start.toFixed(2)} s  frame ${Math.round(w.start * FPS)}`);
  if (guessed.length)
    console.log(`Timed by interpolation, worth a listen: ${guessed.join(", ")}`);
  if (duration > 60) console.warn(`The reel is ${duration.toFixed(1)} s, longer than the 50 to 55 s target.`);
}
