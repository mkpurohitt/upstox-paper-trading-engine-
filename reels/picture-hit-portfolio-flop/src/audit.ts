import { SAFE } from "./theme";

/**
 * Logs where every piece of text really is on a frame, measured in the
 * browser. Read by scripts/audit.ts, never active in a normal render.
 */
export const auditFrame = (frame: number) => {
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const rows: unknown[] = [];
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const text = n.textContent?.trim();
    const el = n.parentElement;
    if (!text || !el || el.closest("script,style,[data-decor]")) continue;
    const range = document.createRange();
    range.selectNodeContents(n);
    const r = range.getBoundingClientRect();
    if (r.width === 0 || r.bottom < 0 || r.top > 1920 || r.right < 0 || r.left > 1080) continue;
    let opacity = 1;
    let scale = 1;
    let tilt = 0;
    for (let p: Element | null = el; p && p !== document.body; p = p.parentElement) {
      opacity *= Number(getComputedStyle(p).opacity);
    }
    if (opacity < 0.05) continue;
    if (el instanceof SVGGraphicsElement) {
      const m = el.getScreenCTM();
      if (m) {
        scale = Math.sqrt(Math.abs(m.a * m.d - m.b * m.c));
        tilt = Math.abs(Math.sin(Math.atan2(m.b, m.a)));
      }
    }
    // The browser reports the font's full line box. Trim it to the letters.
    const css = getComputedStyle(el);
    const size = parseFloat(css.fontSize) * scale;
    const [above, below] = css.fontFamily.includes("Anton") ? [0.3, 0.3] : [0.38, 0.32];
    const html = el instanceof HTMLElement;
    const top = r.top + (html ? 0 : above * size) + tilt * r.width * 0.5;
    const bottom = r.bottom - (html ? 0 : below * size) - tilt * r.width * 0.5;
    rows.push({
      text,
      size: Math.round(size * 10) / 10,
      box: [r.left, top, r.right, bottom].map(Math.round),
      out: r.left < SAFE.left - 1 || r.right > SAFE.right + 1 || top < SAFE.top - 1 || bottom > SAFE.bottom + 1,
    });
  }
  console.log(`AUDIT ${JSON.stringify({ frame, rows })}`);
};
