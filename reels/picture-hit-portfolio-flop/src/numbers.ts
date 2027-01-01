import type { TimedWord } from "./timing-types";

/** Whisper often writes numbers as words: "twenty twenty six" for 2026. */
const SMALL: Record<string, number> = {
  zero: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10,
  eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19,
  twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90,
};
const SCALE: Record<string, number> = { hundred: 100, thousand: 1000 };

const clean = (w: string) => w.toLowerCase().replace(/[^a-z]/g, "");
const isNumberWord = (w: string) => w in SMALL || w in SCALE || w === "point";

/** ["fifteen","thousand","five","hundred"] is 15500, ["twenty","fifteen"] is 2015. */
export const parseNumber = (words: string[]): string | null => {
  const dot = words.indexOf("point");
  if (dot >= 0) {
    const whole = parseNumber(words.slice(0, dot));
    const digits = words.slice(dot + 1).map((w) => SMALL[w]);
    return whole && digits.length && digits.every((d) => d !== undefined) ? `${whole}.${digits.join("")}` : null;
  }
  if (!words.length || !(words[0] in SMALL)) return null;
  let total = 0;
  let part = 0;
  let year = 0;
  let previous = "";
  for (const w of words) {
    if (w in SCALE) {
      part = Math.max(1, part) * SCALE[w];
      if (w === "thousand") {
        total += part;
        part = 0;
      }
    } else {
      const v = SMALL[w];
      const joins = part % 100 === 0 || (part % 10 === 0 && v < 10 && v > 0 && SMALL[previous] >= 20);
      if (!joins) {
        // "twenty | twenty six": the first half of a spoken year
        if (year || total || part < 10 || part > 99 || v < 10) return null;
        year = part;
        part = 0;
      }
      part += v;
    }
    previous = w;
  }
  return String(year ? year * 100 + part : total + part);
};

/** Replace each run of number words with one numeral that spans the whole run. */
export const joinNumberWords = (words: TimedWord[]): TimedWord[] => {
  const out: TimedWord[] = [];
  for (let i = 0; i < words.length; ) {
    let j = i;
    while (j < words.length && isNumberWord(clean(words[j].text)) && (j === i || !/[.,?!]$/.test(words[j - 1].text))) j++;
    let end = j;
    let value: string | null = null;
    while (end > i && !(value = parseNumber(words.slice(i, end).map((w) => clean(w.text))))) end--;
    if (value) {
      out.push({ text: value, start: words[i].start, end: words[end - 1].end });
      i = end;
    } else out.push(words[i++]);
  }
  return out;
};
