/** Fast checks that need no browser: script, captions, numbers and timing. */
import { align } from "../src/align";
import { BOX_OFFICE, DEC, FPS, MOVES, NIFTY_2026, NIFTY_MONTHLY, NIFTY_YEARLY, NOV, OCT, SCRIPT } from "../src/data";
import { crore, indian, pct } from "../src/format";
import { DURATION, cue, span, timing } from "../src/timing";
import { parseNumber } from "../src/numbers";
import type { TimedWord } from "../src/timing-types";
import { fallbackScenes, splitWords } from "../src/words";

let failed = 0;
const ok = (name: string, pass: boolean, detail = "") => {
  if (!pass) failed++;
  console.log(`${pass ? "ok  " : "FAIL"}  ${name}${detail ? `  (${detail})` : ""}`);
};
const near = (a: number, b: number, tol: number) => Math.abs(a - b) <= tol;
const change = (a: number, b: number) => (b / a - 1) * 100;

// Captions
for (const s of SCRIPT) {
  ok(`captions match the script word for word: ${s.id}`, s.captions.join(" ") === s.vo);
  ok(`caption groups have 3 to 5 words: ${s.id}`, s.captions.every((c) => splitWords(c).length >= 3 && splitWords(c).length <= 5));
}
ok("timing.json has the current script", timing.scenes.every((s, i) => s.words.map((w) => w.text).join(" ") === SCRIPT[i].vo), "else: npm run sync");

// Every quoted figure agrees with the levels the charts are drawn from
const L = NIFTY_MONTHLY.map((m) => m.level);
const g = BOX_OFFICE.gross;
const line = (name: string, drawn: number, quoted: number, tol = 0.05) =>
  ok(name, near(drawn, quoted, tol + 1e-9), `chart ${drawn.toFixed(2)}, quoted ${quoted}`);
line("box office growth", change(g[2025], g[2026]), BOX_OFFICE.growthPct, 0.5);
line("Nifty 2026, yearly bar", NIFTY_YEARLY[NIFTY_YEARLY.length - 1].pct, NIFTY_2026.pct);
line("Nifty 2026, monthly line", change(L[0], L[DEC]), NIFTY_2026.pct);
line("Nifty to end October", change(L[0], L[OCT]), MOVES.toOctoberPct);
line("Nifty in November", change(L[OCT], L[NOV]), MOVES.novemberPct);
line("2026 without November", change(L[0], (L[DEC] * L[OCT]) / L[NOV]), MOVES.withoutNovemberPct);
ok("2016 to 2025 are all green, 2015 and 2026 are red", NIFTY_YEARLY.every((y) => (y.year > 2015 && y.year < 2026) === y.pct > 0));

// Formatting
ok("Indian digit grouping", indian(156489) === "1,56,489" && indian(15523) === "15,523" && indian(12345678) === "1,23,45,678");
ok("rupee sign", crore(1950) === "\u20B91,950 crore");
ok("signs on gains and losses", pct(6.1) === "+6.1%" && pct(-3.1) === "\u22123.1%");

// Timing
const last = timing.scenes[timing.scenes.length - 1];
ok("scenes join up with no gaps", timing.scenes.every((s, i) => s.start === (timing.scenes[i - 1]?.end ?? 0)) && last.end === timing.duration);
ok("words are in order", timing.scenes.flatMap((s) => s.words).every((w, i, a) => i === 0 || w.start >= a[i - 1].start));
const hold = (span("whatif").end - cue("whatif", "14.6")) / FPS;
ok("-14.6% holds for a full second", hold >= 1, `${hold.toFixed(2)} s`);
console.log(`      length ${(DURATION / FPS).toFixed(2)} s, timed from ${timing.source}`);

// Voice alignment, against a transcript mangled the way Whisper does it
const truth = fallbackScenes().flatMap((s) => s.words).map((w) => ({ ...w, start: w.start * 1.13 + 0.4, end: w.end * 1.13 + 0.4 }));
const MISHEARD: Record<string, string> = {
  mein: "main", thi: "thee", kamaye: "kamae", peeche: "peechay", toota: "tuta", Videshi: "Videsi", daale: "dale",
  bhaag: "bhag", mehenga: "mehnga", Ramayana: "Ramayan", lagataar: "lagatar", batao: "bataao",
};
const heard: TimedWord[] = [];
for (let i = 0; i < truth.length; i++) {
  const w = truth[i];
  const next = truth[i + 1];
  // "plus 16 percent" usually comes back as the single token "+16%"
  if (/^(plus|minus)$/.test(w.text) && next && /^\d/.test(next.text)) {
    const pc = truth[i + 2]?.text.startsWith("percent");
    heard.push({ text: `${w.text === "plus" ? "+" : "-"}${next.text.replace(/\.$/, "")}${pc ? "%" : ""}`, start: w.start, end: (pc ? truth[i + 2] : next).end });
    i += pc ? 2 : 1;
    continue;
  }
  const bare = w.text.replace(/[.,:?]/g, "");
  if (bare === "waise" || bare === "ne") continue; // dropped words
  heard.push({ ...w, text: MISHEARD[bare] ?? bare });
  if (bare === "duniya") heard.push({ text: "uh", start: w.end, end: w.end + 0.05 }); // and an extra one
}
const spoken: [string, string][] = [
  ["sixteen", "16"], ["three", "3"], ["twenty twenty six", "2026"], ["twenty fifteen", "2015"], ["two thousand twenty seven", "2027"],
  ["fifteen thousand five hundred", "15500"], ["one thousand nine hundred fifty", "1950"], ["nineteen hundred fifty", "1950"], ["nineteen fifty", "1950"],
  ["twenty three", "23"], ["eleven point eight", "11.8"], ["one point five six", "1.56"],
];
ok("numbers written as words are understood", spoken.every(([w, n]) => parseNumber(w.split(" ")) === n));
const stuck = align(Array.from({ length: 140 }, (_, i) => ({ text: ["the", "hi", "nahi"][i % 3], start: i * 0.4, end: i * 0.4 + 0.3 })));
ok("a transcript stuck in a loop is rejected", stuck.confidence < 0.6, `${Math.round(stuck.confidence * 100)}% recognised`);
const result = align(heard);
const got = result.scenes.flatMap((s) => s.words);
const worst = got.reduce(
  (a, w, i) => {
    const off = Math.abs(w.start - truth[i].start) * FPS;
    return /^\d/.test(w.text) && off > a.off ? { off, text: w.text } : a;
  },
  { off: 0, text: "" },
);
ok("voice sync keeps the script's own words", got.map((w) => w.text).join(" ") === SCRIPT.map((s) => s.vo).join(" "));
ok("voice sync puts numbers within 3 frames on a mangled transcript", worst.off <= 3, `worst ${worst.off.toFixed(1)} frames, "${worst.text}"`);

console.log(failed ? `\n${failed} checks failed` : "\nAll checks passed");
process.exit(failed ? 1 : 0);
