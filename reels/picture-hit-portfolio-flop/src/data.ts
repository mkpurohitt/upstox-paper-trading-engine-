/**
 * Single source of truth for every number and every spoken word in the reel.
 * Scenes never hard-code a figure: they import it from here and format it
 * with the helpers in `format.ts`.
 */

export const FPS = 30;

// ---------------------------------------------------------------------------
// Scenes 1 and 2: box office
// ---------------------------------------------------------------------------

export const BOX_OFFICE = {
  /** India box office gross, Rs crore */
  gross: { 2025: 13350, 2026: 15523 },
  /** Growth as quoted in the hook, % */
  growthPct: 16,
  topFilm: { title: ["Ramayana:", "Part One"], worldwideCrore: 1950 },
  hookLabel: "India box office gross vs 2025",
  source: "Sacnilk estimates, to 22 Dec 2026",
} as const;

// ---------------------------------------------------------------------------
// Scenes 1 and 3: Nifty 50 calendar-year returns, %
// ---------------------------------------------------------------------------

export const NIFTY_YEARLY: ReadonlyArray<{ year: number; pct: number }> = [
  { year: 2015, pct: -4.06 },
  { year: 2016, pct: 3.01 },
  { year: 2017, pct: 28.65 },
  { year: 2018, pct: 3.15 },
  { year: 2019, pct: 12.02 },
  { year: 2020, pct: 14.9 },
  { year: 2021, pct: 24.12 },
  { year: 2022, pct: 4.33 },
  { year: 2023, pct: 20.03 },
  { year: 2024, pct: 8.8 },
  { year: 2025, pct: 10.51 },
  { year: 2026, pct: -3.14 },
];

export const NIFTY_2026 = {
  pct: -3.1,
  hookLabel: "Nifty 50, calendar year 2026",
} as const;

// ---------------------------------------------------------------------------
// Scene 4: 2026 price returns, local currency, %
// ---------------------------------------------------------------------------

export const WORLD = {
  label: "2026 price returns, local currency",
  rows: [
    { id: "korea", index: "Kospi", country: "Korea", pct: 22.9 },
    { id: "japan", index: "Nikkei 225", country: "Japan", pct: 21.3 },
    { id: "america", index: "S&P 500", country: "America", pct: 6.1 },
    { id: "india", index: "Nifty 50", country: "India", pct: -3.1 },
  ],
} as const;

// ---------------------------------------------------------------------------
// Scenes 5, 6, 7: Nifty 50 month-end levels (Jan to Aug are rounded)
// ---------------------------------------------------------------------------

export const NIFTY_MONTHLY: ReadonlyArray<{ month: string; level: number }> = [
  { month: "Dec 2025", level: 26130 },
  { month: "Jan", level: 25320 },
  { month: "Feb", level: 25178 },
  { month: "Mar", level: 22330 },
  { month: "Apr", level: 23996 },
  { month: "May", level: 23547 },
  { month: "Jun", level: 23865 },
  { month: "Jul", level: 24383 },
  { month: "Aug", level: 24081 },
  { month: "Sep", level: 22620 },
  { month: "Oct", level: 23053 },
  { month: "Nov", level: 26151 },
  { month: "Dec", level: 25310 },
];

/** Positions in NIFTY_MONTHLY. 0 is the start-of-year level. */
export const OCT = 10;
export const NOV = 11;
export const DEC = 12;

export const MOVES = {
  toOctoberPct: -11.8,
  novemberPct: 13.4,
  fpiInflowLakhCrore: 1.56,
  fpiLabel: "record monthly FPI equity inflow",
  withoutNovemberPct: -14.6,
  withoutNovemberLabel: "Our calculation: 2026 return with November at 0%",
} as const;

// ---------------------------------------------------------------------------
// Scene 8
// ---------------------------------------------------------------------------

export const END = {
  year: 2027,
  tickets: ["PICTURE", "PORTFOLIO"],
  footer: "For information only. Not investment advice.",
} as const;

export const TITLE = "Picture Hit, Portfolio Flop";

// ---------------------------------------------------------------------------
// Voice-over script. `captions` splits `vo` into on-screen groups of 3 to 5
// words. `npm run check` fails if the groups stop matching the script.
// `from`/`to` are the fallback timings in seconds, used without a voice-over.
// ---------------------------------------------------------------------------

export type SceneId =
  | "hook"
  | "movies"
  | "streak"
  | "world"
  | "why"
  | "twist"
  | "whatif"
  | "end";

export type SceneScript = {
  id: SceneId;
  from: number;
  to: number;
  vo: string;
  captions: string[];
};

export const SCRIPT: SceneScript[] = [
  {
    id: "hook",
    from: 0,
    to: 5,
    vo: "Box office: plus 16 percent. Nifty: minus 3 percent. 2026 mein picture hit thi, portfolio flop.",
    captions: [
      "Box office: plus 16 percent.",
      "Nifty: minus 3 percent.",
      "2026 mein picture",
      "hit thi, portfolio flop.",
    ],
  },
  {
    id: "movies",
    from: 5,
    to: 12,
    vo: "India ka box office 15,500 crore ke paar. Ab tak ka sabse bada saal. Akeli Ramayana ne duniya bhar mein lagbhag 1,950 crore kamaye.",
    captions: [
      "India ka box office",
      "15,500 crore ke paar.",
      "Ab tak ka",
      "sabse bada saal.",
      "Akeli Ramayana ne",
      "duniya bhar mein",
      "lagbhag 1,950 crore kamaye.",
    ],
  },
  {
    id: "streak",
    from: 12,
    to: 19,
    vo: "Aur Nifty? Das saal lagataar green. 2026 mein streak toot gayi. 2015 ke baad pehla red saal.",
    captions: [
      "Aur Nifty? Das",
      "saal lagataar green.",
      "2026 mein streak toot gayi.",
      "2015 ke baad",
      "pehla red saal.",
    ],
  },
  {
    id: "world",
    from: 19,
    to: 25,
    vo: "Aur baaki duniya? Korea plus 23. Japan plus 21. America plus 6.",
    captions: [
      "Aur baaki duniya?",
      "Korea plus 23.",
      "Japan plus 21.",
      "America plus 6.",
    ],
  },
  {
    id: "why",
    from: 25,
    to: 34,
    vo: "Paisa bhaag raha tha AI aur chip stocks ke peeche. India mein waise bade AI stocks the hi nahi. Upar se mehenga crude. October end tak Nifty: minus 11.8 percent.",
    captions: [
      "Paisa bhaag raha tha",
      "AI aur chip",
      "stocks ke peeche.",
      "India mein waise",
      "bade AI stocks",
      "the hi nahi.",
      "Upar se mehenga crude.",
      "October end tak Nifty:",
      "minus 11.8 percent.",
    ],
  },
  {
    id: "twist",
    from: 34,
    to: 43,
    vo: "Phir November mein AI trade toota. Videshi investors ne India mein daale record 1.56 lakh crore. Nifty ek hi mahine mein plus 13.4 percent.",
    captions: [
      "Phir November mein",
      "AI trade toota.",
      "Videshi investors ne",
      "India mein daale",
      "record 1.56 lakh crore.",
      "Nifty ek hi mahine mein",
      "plus 13.4 percent.",
    ],
  },
  {
    id: "whatif",
    from: 43,
    to: 49,
    vo: "Ye ek November hata do, toh saal hota: minus 14.6 percent.",
    captions: [
      "Ye ek November hata do,",
      "toh saal hota:",
      "minus 14.6 percent.",
    ],
  },
  {
    id: "end",
    from: 49,
    to: 54,
    vo: "2027 mein kya hit hoga: picture ya portfolio? Comment mein batao.",
    captions: [
      "2027 mein kya hit hoga:",
      "picture ya portfolio?",
      "Comment mein batao.",
    ],
  },
];
