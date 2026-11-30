/** Presentation helpers for thesis agents (pure, unit-tested). */

export type BadgeTone = "profit" | "loss" | "warning" | "info" | "secondary" | "default";

export const AGENT_STATUS: Record<string, { label: string; tone: BadgeTone; hint: string }> = {
  draft: { label: "Draft", tone: "secondary", hint: "Thesis saved, research pending" },
  validating: { label: "Validating", tone: "info", hint: "Backtesting the rules on history" },
  ready: { label: "Ready", tone: "profit", hint: "Validation supports the rules" },
  weak: { label: "Weak evidence", tone: "warning", hint: "Validation did not support the rules convincingly" },
  failed: { label: "Failed", tone: "loss", hint: "Rules could not be drafted or tested" },
  running: { label: "Running", tone: "profit", hint: "Trading on paper / sending signals" },
  paused: { label: "Paused", tone: "warning", hint: "Deployment paused" },
  invalidated: { label: "Invalidated", tone: "loss", hint: "The thesis' kill condition was hit" },
  stopped: { label: "Stopped", tone: "secondary", hint: "Deployment stopped" },
  expired: { label: "Term ended", tone: "secondary", hint: "The mandate's term is over" },
};

export const ACTIVE_STATUSES = ["running", "paused", "invalidated"];

export function statusMeta(status: string) {
  return AGENT_STATUS[status] ?? { label: status, tone: "secondary" as BadgeTone, hint: "" };
}

export const DIRECTION: Record<string, { label: string; tone: BadgeTone; arrow: string }> = {
  bullish: { label: "Bullish", tone: "profit", arrow: "▲" },
  bearish: { label: "Bearish", tone: "loss", arrow: "▼" },
  range: { label: "Range-bound", tone: "info", arrow: "↔" },
  volatile: { label: "Big move", tone: "warning", arrow: "↕" },
};

export function directionMeta(d: string | undefined | null) {
  return DIRECTION[d ?? ""] ?? { label: d || "—", tone: "secondary" as BadgeTone, arrow: "" };
}

export function stanceTone(stance: string): BadgeTone {
  return stance === "supports" ? "profit" : stance === "contradicts" ? "loss" : "secondary";
}

export function confidenceTone(score: number | null | undefined): "profit" | "warning" | "loss" | "default" {
  if (score === null || score === undefined) return "default";
  if (score >= 60) return "profit";
  if (score >= 40) return "warning";
  return "loss";
}

export const LEVEL_TONE: Record<string, BadgeTone> = { good: "profit", bad: "loss", warn: "warning", info: "info" };

export const DRIFT: Record<string, { label: string; tone: BadgeTone }> = {
  on_track: { label: "On track", tone: "profit" },
  above_expectation: { label: "Above expectation", tone: "info" },
  below_expectation: { label: "Below expectation", tone: "warning" },
  drawdown_breach: { label: "Drawdown breach", tone: "loss" },
};

export interface PipelineStep {
  key: "thesis" | "research" | "rules" | "validation" | "live";
  label: string;
  state: "done" | "active" | "todo" | "error";
}

/** Where an agent is in thesis -> research -> rules -> validation -> live. */
export function pipeline(a: { status: string; research?: Record<string, unknown> | null; dsl?: Record<string, unknown> | null;
  validation?: Record<string, unknown> | null; deployment_id?: number | null }): PipelineStep[] {
  const has = (o: Record<string, unknown> | null | undefined) => !!o && Object.keys(o).length > 0;
  const research = has(a.research);
  const rules = has(a.dsl);
  const validated = has(a.validation);
  const live = ACTIVE_STATUSES.includes(a.status) || ["stopped", "expired"].includes(a.status);
  const failed = a.status === "failed";
  const step = (key: PipelineStep["key"], label: string, done: boolean, active: boolean, error = false): PipelineStep => ({
    key, label, state: error ? "error" : done ? "done" : active ? "active" : "todo",
  });
  return [
    step("thesis", "Thesis", true, false),
    step("research", "Research", research, !research && !failed, failed && !research),
    step("rules", "Rules", rules, research && !rules && !failed, failed && research && !rules),
    step("validation", "Validation", validated, a.status === "validating", failed && rules && !validated),
    step("live", a.status === "expired" ? "Term ended" : a.status === "stopped" ? "Stopped" : "Live", live && !!a.deployment_id,
      ["ready", "weak"].includes(a.status)),
  ];
}

/** Heat-map colour for a correlation in [-1, 1] (red = move together, blue = diversifying). */
export function corrColor(v: number): string {
  const c = Math.max(-1, Math.min(1, v));
  if (c >= 0) return `hsl(var(--loss) / ${0.12 + c * 0.6})`;
  return `hsl(var(--info) / ${0.12 + -c * 0.6})`;
}

export function daysLeft(expiresAt: string | null | undefined, now: Date = new Date()): number | null {
  if (!expiresAt) return null;
  return Math.max(0, Math.ceil((new Date(expiresAt).getTime() - now.getTime()) / 86_400_000));
}
