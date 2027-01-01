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
import { loudness, toWords } from "../src/listen";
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

/** What a listening pass heard. Kept on disk so that it can be corrected. */
type Transcript = { speech: { start: number; end: number }; words: TimedWord[] };

const LISTEN: { name: string; args: [string, string][] }[] = [
  // A short, unrelated Hinglish line nudges Whisper towards Roman spelling.
  // Never use the script itself here: Whisper repeats it instead of listening.
  { name: "with a Hinglish hint", args: [["--prompt", "Aaj market mein kya hua? Yeh dekho, paisa aur picture ki kahani."]] },
  { name: "plain", args: [] },
];
const GOOD = 0.8;
const USABLE = 0.6;

const hear = async (): Promise<Transcript> => {
  if (existsSync(transcriptFile) && statSync(transcriptFile).mtimeMs > statSync(voice).mtimeMs) {
    console.log("Using the saved transcript in src/transcript.json");
    return JSON.parse(readFileSync(transcriptFile, "utf8"));
  }
  const whisper = await import("@remotion/install-whisper-cpp");
  const dir = path.join(root, "whisper");
  await whisper.installWhisperCpp({ to: dir, version: WHISPER_VERSION });
  await whisper.downloadWhisperModel({ model: MODEL, folder: dir });
  const wav = path.join(dir, "voiceover-16k.wav");
  execFileSync("npx", ["remotion", "ffmpeg", "-y", "-i", voice, "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", wav], {
    cwd: root,
    stdio: "ignore",
  });
  const bytes = readFileSync(wav);
  const body = bytes.subarray(bytes.indexOf("data") + 8);
  const sound = loudness(new Int16Array(body.buffer.slice(body.byteOffset, body.byteOffset + (body.length & ~1))), 16000);
  const speech = { start: sound.start, end: sound.end };

  let best: { words: TimedWord[]; confidence: number } | null = null;
  for (const pass of LISTEN) {
    console.log(`Whisper is listening (${pass.name}). This takes a minute or two.`);
    const output = await whisper.transcribe({
      inputPath: wav,
      whisperPath: dir,
      whisperCppVersion: WHISPER_VERSION,
      model: MODEL,
      tokenLevelTimestamps: true,
      printOutput: false,
      language: "en",
      additionalArgs: pass.args,
    });
    const tokens = output.transcription
      .flatMap((s) => s.tokens)
      .filter((t) => !t.text.startsWith("[_") && t.t_dtw >= 0)
      .map((t) => ({ text: t.text, end: t.t_dtw / 100 }));
    const words = toWords(tokens, sound);
    const confidence = words.length ? align(words, speech).confidence : 0;
    console.log(`  recognised ${Math.round(confidence * 100)}% of the script`);
    if (!best || confidence > best.confidence) best = { words, confidence };
    if (confidence >= GOOD) break;
  }
  const transcript = { speech, words: best?.words ?? [] };
  writeFileSync(transcriptFile, `${JSON.stringify(transcript, null, 2)}\n`);
  return transcript;
};

mkdirSync(path.join(root, "public"), { recursive: true });

if (!existsSync(voice)) {
  rmSync(publicVoice, { force: true });
  save({ source: "fallback", duration: SCRIPT[SCRIPT.length - 1].to, scenes: fallbackScenes() });
  console.log("No voiceover.mp3 found: using the fallback timings, with no voice track.");
} else {
  const { words, speech } = await hear();
  const { scenes, duration, guessed, confidence } = words.length ? align(words, speech) : { scenes: [], duration: 0, guessed: [], confidence: 0 };
  if (confidence < USABLE) {
    console.error(
      `Only ${Math.round(confidence * 100)}% of the script was recognised, which is too little to time the reel.\n` +
        "Check that the recording follows the script, or try WHISPER_MODEL=large-v3. Nothing was changed.",
    );
    rmSync(transcriptFile, { force: true });
    process.exit(1);
  }
  copyFileSync(voice, publicVoice);
  save({ source: "voiceover", duration, scenes });
  console.log(`Synced to voiceover.mp3: ${duration.toFixed(1)} s, ${Math.round(confidence * 100)}% of words recognised`);
  const all = scenes.flatMap((s) => s.words);
  console.log("Numbers and the frames they land on:");
  for (const w of all.filter((w) => /^\d/.test(normalise(w.text))))
    console.log(`  ${w.text.padEnd(8)} ${w.start.toFixed(2)} s  frame ${Math.round(w.start * FPS)}`);
  if (guessed.length)
    console.log(`Not clearly recognised, timed from the words around them: ${guessed.join(", ")}`);
  if (duration > 60) console.warn(`The reel is ${duration.toFixed(1)} s, longer than the 50 to 55 s target.`);
}
