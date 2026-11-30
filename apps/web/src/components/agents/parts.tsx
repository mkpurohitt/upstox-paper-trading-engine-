"use client";
import type { Schemas } from "@algo/api-client";
import { AlertTriangle, Check, CircleDot, Minus, Plus, X } from "lucide-react";
import * as React from "react";
import { Area, AreaChart, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import { axisProps, tooltipStyle } from "@/components/charts/theme";
import { Stat } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { AGENT_STATUS, confidenceTone, directionMeta, LEVEL_TONE, pipeline, statusMeta, stanceTone } from "@/lib/agents";
import { compactInr, istTime, pct, shortDate } from "@/lib/format";
import { cn } from "@/lib/utils";

export type Agent = Schemas["AgentOut"];
export type AgentSummary = Schemas["AgentSummary"];
export type AgentEvent = Schemas["AgentEventOut"];

interface Evidence {
  label: string;
  value: string;
  stance: string;
  detail?: string;
  headlines?: { title: string; url?: string | null; sentiment?: string | null }[];
}

interface Check {
  name: string;
  status: "pass" | "fail" | "n/a";
  detail: string;
}

interface Validation {
  confidence?: number;
  verdict?: string;
  headline?: string;
  checks?: Check[];
  split?: {
    available?: boolean;
    split_at?: string;
    in_sample?: { return_pct: number; max_drawdown_pct: number; days: number };
    out_of_sample?: { return_pct: number; max_drawdown_pct: number; days: number };
  };
  monte_carlo?: { runs?: number; probability_of_profit?: number; risk_of_ruin?: number; final_equity?: Record<string, number> } | null;
  metrics?: Record<string, number | null>;
  warnings?: string[];
  window?: { start?: string; end?: string };
  data_source?: string;
}

export function asValidation(v: unknown): Validation {
  return (v ?? {}) as Validation;
}

export function StatusBadge({ status }: { status: string }) {
  const m = statusMeta(status);
  return (
    <Badge variant={m.tone === "default" ? "secondary" : m.tone} title={m.hint}>
      {status === "running" && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-profit" aria-hidden />}
      {m.label}
    </Badge>
  );
}

export function DirectionBadge({ direction }: { direction: string | undefined }) {
  const d = directionMeta(direction);
  return (
    <Badge variant={d.tone === "default" ? "secondary" : d.tone}>
      <span aria-hidden>{d.arrow}</span> {d.label}
    </Badge>
  );
}

/** 0-100 confidence as a labelled bar (colour + number, never colour alone). */
export function ConfidenceMeter({ value, pending, className, label = true }: { value: number | null | undefined; pending?: boolean; className?: string; label?: boolean }) {
  const tone = confidenceTone(pending ? null : value);
  const v = Math.max(0, Math.min(100, value ?? 0));
  return (
    <div className={cn("flex min-w-[7rem] flex-col gap-1", className)}>
      <div className={cn("flex items-baseline text-2xs text-muted-foreground", label ? "justify-between" : "justify-start")}>
        {label && <span>Confidence</span>}
        <span className={cn("num text-xs font-semibold", tone === "profit" && "text-profit", tone === "warning" && "text-warning", tone === "loss" && "text-loss")}>
          {pending ? "…" : `${Math.round(v)}/100`}
        </span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-muted" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pending ? undefined : Math.round(v)} aria-label="Confidence">
        <div
          className={cn("h-full rounded-full transition-all", pending && "w-1/3 animate-pulse bg-info/60", tone === "profit" && "bg-profit", tone === "warning" && "bg-warning", tone === "loss" && "bg-loss")}
          style={pending ? undefined : { width: `${v}%` }}
        />
      </div>
    </div>
  );
}

export function PipelineStepper({ agent }: { agent: Agent }) {
  const steps = pipeline({ status: agent.status, research: agent.research, dsl: agent.dsl, validation: agent.validation, deployment_id: agent.deployment_id });
  return (
    <ol className="flex flex-wrap items-center gap-1 text-xs" aria-label="Agent pipeline">
      {steps.map((s, i) => (
        <li key={s.key} className="flex items-center gap-1">
          <span
            className={cn(
              "flex items-center gap-1 rounded-full border px-2 py-0.5",
              s.state === "done" && "border-profit/40 bg-profit/10 text-profit",
              s.state === "active" && "border-info/50 bg-info/10 text-info",
              s.state === "error" && "border-loss/50 bg-loss/10 text-loss",
              s.state === "todo" && "text-muted-foreground",
            )}
            aria-current={s.state === "active" ? "step" : undefined}
          >
            {s.state === "done" ? <Check className="h-3 w-3" /> : s.state === "error" ? <X className="h-3 w-3" /> : <CircleDot className={cn("h-3 w-3", s.state === "active" && "animate-pulse")} />}
            {s.label}
          </span>
          {i < steps.length - 1 && <span className="h-px w-3 bg-border" aria-hidden />}
        </li>
      ))}
    </ol>
  );
}

export function EvidenceList({ items }: { items: Evidence[] }) {
  if (!items.length) return <p className="text-xs text-muted-foreground">No evidence collected.</p>;
  return (
    <ul className="divide-y rounded-md border">
      {items.map((e, i) => (
        <li key={`${e.label}-${i}`} className="flex flex-col gap-0.5 px-3 py-2 sm:flex-row sm:items-start sm:gap-3">
          <Badge variant={stanceTone(e.stance) === "default" ? "secondary" : stanceTone(e.stance)} className="w-fit shrink-0 sm:mt-0.5 sm:w-24 sm:justify-center">
            {e.stance === "supports" ? <Plus className="h-3 w-3" /> : e.stance === "contradicts" ? <Minus className="h-3 w-3" /> : null}
            {e.stance}
          </Badge>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-baseline justify-between gap-x-2">
              <span className="text-sm font-medium">{e.label}</span>
              <span className="num text-xs text-muted-foreground">{e.value}</span>
            </div>
            {e.detail && <p className="text-2xs text-muted-foreground">{e.detail}</p>}
            {e.headlines && e.headlines.length > 0 && (
              <ul className="mt-1 list-disc pl-4 text-2xs text-muted-foreground">
                {e.headlines.map((h) => (
                  <li key={h.title}>
                    {h.url ? (
                      <a href={h.url} target="_blank" rel="noreferrer noopener" className="hover:text-primary hover:underline">
                        {h.title}
                      </a>
                    ) : (
                      h.title
                    )}
                    {h.sentiment ? ` · ${h.sentiment}` : ""}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

export function EquityChart({ points, height = 220 }: { points: { ts: string; value: number }[]; height?: number }) {
  if (points.length < 2) return <p className="text-xs text-muted-foreground">No equity curve yet.</p>;
  const first = points[0]?.value || 1;
  const up = (points[points.length - 1]?.value ?? first) >= first;
  const color = up ? "hsl(var(--profit))" : "hsl(var(--loss))";
  return (
    <div style={{ height }} className="w-full" aria-label="Equity curve">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={points} margin={{ left: 0, right: 8, top: 4 }}>
          <XAxis dataKey="ts" {...axisProps} tickFormatter={(t: string) => shortDate(t)} minTickGap={48} />
          <YAxis {...axisProps} width={84} domain={["auto", "auto"]} tickFormatter={(v: number) => compactInr(v)} />
          <RTooltip {...tooltipStyle} labelFormatter={(t) => istTime(String(t), true)} formatter={(v: number) => [compactInr(v), "Equity"]} />
          <Area type="monotone" dataKey="value" stroke={color} fill={up ? "hsl(var(--profit) / 0.15)" : "hsl(var(--loss) / 0.15)"} dot={false} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

export function ValidationPanel({ agent }: { agent: Agent }) {
  const v = asValidation(agent.validation);
  if (agent.status === "validating" || (!v.checks && agent.backtest_status && agent.backtest_status !== "completed")) {
    return (
      <div className="flex flex-col gap-2 rounded-md border p-4">
        <p className="text-sm font-medium">Backtesting the rules on history…</p>
        <div className="h-1.5 overflow-hidden rounded-full bg-muted">
          <div className="h-full bg-info transition-all" style={{ width: `${Math.round((agent.backtest_progress ?? 0.05) * 100)}%` }} />
        </div>
        <p className="text-2xs text-muted-foreground">Includes charges, slippage and a 500-path Monte Carlo of the trade sequence.</p>
      </div>
    );
  }
  if (!v.checks) {
    return <p className="text-sm text-muted-foreground">{agent.backtest_error ? `Validation failed: ${agent.backtest_error}` : "Not validated yet."}</p>;
  }
  const m = v.metrics ?? {};
  const s = v.split;
  return (
    <div className="flex flex-col gap-4">
      <div className={cn("flex flex-col gap-1 rounded-md border p-3", v.verdict === "ready" ? "border-profit/40 bg-profit/5" : "border-warning/40 bg-warning/5")}>
        <div className="flex flex-wrap items-center gap-3">
          <ConfidenceMeter value={v.confidence} className="w-48" />
          <p className="text-sm">{v.headline}</p>
        </div>
        {v.window?.start && (
          <p className="text-2xs text-muted-foreground">
            Tested {shortDate(v.window.start)} → {shortDate(v.window.end ?? "")} on {v.data_source === "mock" ? "simulated" : v.data_source ?? "market"} data.
          </p>
        )}
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Net return" value={pct(m.total_return_pct ?? 0)} tone={(m.total_return_pct ?? 0) >= 0 ? "profit" : "loss"} />
        <Stat label="Max drawdown" value={pct(m.max_drawdown_pct ?? 0)} tone="loss" />
        <Stat label="Trades" value={m.trades ?? 0} hint={m.win_rate_pct != null ? `${Math.round(m.win_rate_pct)}% winners` : undefined} />
        <Stat label="Sharpe" value={m.sharpe != null ? m.sharpe.toFixed(2) : "—"} hint={m.profit_factor != null ? `profit factor ${m.profit_factor}` : undefined} />
      </div>
      <ul className="flex flex-col gap-1.5" aria-label="Validation checks">
        {v.checks.map((c) => (
          <li key={c.name} className="flex items-start gap-2 text-sm">
            <span className={cn("mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full", c.status === "pass" ? "bg-profit/15 text-profit" : c.status === "fail" ? "bg-loss/15 text-loss" : "bg-muted text-muted-foreground")}>
              {c.status === "pass" ? <Check className="h-3 w-3" /> : c.status === "fail" ? <X className="h-3 w-3" /> : <Minus className="h-3 w-3" />}
            </span>
            <span className="sr-only">{c.status}</span>
            <span>
              <span className="font-medium">{c.name}.</span> <span className="text-muted-foreground">{c.detail}</span>
            </span>
          </li>
        ))}
      </ul>
      {s?.available && s.in_sample && s.out_of_sample && (
        <div className="grid gap-2 sm:grid-cols-2">
          <Stat label={`In sample (${s.in_sample.days} days)`} value={pct(s.in_sample.return_pct)} hint={`max drawdown ${pct(s.in_sample.max_drawdown_pct)}`} />
          <Stat label={`Out of sample (${s.out_of_sample.days} days)`} value={pct(s.out_of_sample.return_pct)} tone={s.out_of_sample.return_pct >= 0 ? "profit" : "loss"} hint={`max drawdown ${pct(s.out_of_sample.max_drawdown_pct)}`} />
        </div>
      )}
      {v.monte_carlo?.probability_of_profit != null && (
        <p className="text-xs text-muted-foreground">
          Monte Carlo ({v.monte_carlo.runs} reshuffles of the trade sequence): {Math.round((v.monte_carlo.probability_of_profit ?? 0) * 100)}% end in profit, risk of ruin{" "}
          {((v.monte_carlo.risk_of_ruin ?? 0) * 100).toFixed(1)}%
          {v.monte_carlo.final_equity?.p5 != null && <>; 5th-percentile final equity {compactInr(v.monte_carlo.final_equity.p5)}</>}.
        </p>
      )}
      <EquityChart points={(agent.equity_curve ?? []) as { ts: string; value: number }[]} />
      {(v.warnings ?? []).length > 0 && (
        <ul className="flex flex-col gap-1 text-2xs text-muted-foreground">
          {(v.warnings ?? []).map((w) => (
            <li key={w} className="flex items-start gap-1">
              <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0 text-warning" /> {w}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const KIND_LABEL: Record<string, string> = {
  research: "Research", rules: "Rules", validation: "Validation", launch: "Launch", decision: "Decision", review: "Review",
  drift: "Drift", invalidation: "Invalidation", mandate: "Mandate", control: "Control", note: "Note",
};

export function Journal({ events }: { events: AgentEvent[] }) {
  if (!events.length) return <p className="text-sm text-muted-foreground">Nothing in the journal yet.</p>;
  return (
    <ol className="relative flex flex-col gap-3 border-l pl-4" aria-label="Decision journal">
      {events.map((e) => {
        const tone = LEVEL_TONE[e.level] ?? "info";
        return (
          <li key={e.id} className="relative">
            <span
              className={cn("absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-background", tone === "profit" && "bg-profit", tone === "loss" && "bg-loss", tone === "warning" && "bg-warning", tone === "info" && "bg-info")}
              aria-hidden
            />
            <div className="flex flex-wrap items-baseline gap-2">
              <span className="text-sm font-medium">{e.title}</span>
              <Badge variant="outline">{KIND_LABEL[e.kind] ?? e.kind}</Badge>
              <span className="text-2xs text-muted-foreground">{istTime(e.ts, true)}</span>
            </div>
            {e.body && <p className="mt-0.5 whitespace-pre-line text-xs text-muted-foreground">{e.body}</p>}
          </li>
        );
      })}
    </ol>
  );
}

export const STATUS_FILTERS = [
  { value: "all", label: "All" },
  { value: "active", label: "Live" },
  { value: "ready", label: "Ready to launch" },
  { value: "attention", label: "Needs attention" },
  { value: "done", label: "Finished" },
];

export function matchesFilter(status: string, filter: string, drift?: string | null): boolean {
  if (filter === "all") return true;
  if (filter === "active") return ["running", "paused", "invalidated"].includes(status);
  if (filter === "ready") return ["ready", "weak"].includes(status);
  if (filter === "attention") return ["invalidated", "failed", "paused"].includes(status) || drift === "below_expectation" || drift === "drawdown_breach";
  if (filter === "done") return ["stopped", "expired"].includes(status);
  return status in AGENT_STATUS ? status === filter : true;
}
