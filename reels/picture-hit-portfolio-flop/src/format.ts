const MINUS = "\u2212";
export const RUPEE = "\u20B9";

/** Signed percentage. Gains and losses always carry a sign. */
export const pct = (v: number, decimals = 1): string => {
  const sign = v < 0 ? MINUS : "+";
  return `${sign}${Math.abs(v).toFixed(decimals)}%`;
};

/** Indian digit grouping: 156489 becomes 1,56,489. */
export const indian = (v: number): string => {
  const s = Math.round(Math.abs(v)).toString();
  if (s.length <= 3) return s;
  const head = s.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${head},${s.slice(-3)}`;
};

export const crore = (v: number): string => `${RUPEE}${indian(v)} crore`;
