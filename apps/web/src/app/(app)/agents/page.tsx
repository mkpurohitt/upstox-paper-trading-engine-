"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { Bot, Layers } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import * as React from "react";
import { AgentComposer } from "@/components/agents/composer";
import { DesksPanel } from "@/components/agents/desks";
import { ConfidenceMeter, DirectionBadge, matchesFilter, STATUS_FILTERS, StatusBadge, type AgentSummary } from "@/components/agents/parts";
import { Disclaimer, EmptyState, PageHeader, Pnl, Stat } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/misc";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useRealtime } from "@/hooks/use-realtime";
import { ACTIVE_STATUSES, daysLeft, DRIFT } from "@/lib/agents";
import { api, unwrap } from "@/lib/api";
import { sym, timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";

function AgentCard({ a }: { a: AgentSummary }) {
  const drift = a.drift_status ? DRIFT[a.drift_status] : null;
  const active = ACTIVE_STATUSES.includes(a.status);
  const left = daysLeft(a.expires_at);
  return (
    <Link href={`/agents/${a.id}`} className="block focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-lg" aria-label={`Open agent ${a.name}`}>
      <Card className="h-full transition-colors hover:border-primary/60">
        <CardContent className="flex h-full flex-col gap-2 pt-4">
          <div className="flex items-start gap-2">
            <div className="min-w-0 flex-1">
              <p className="truncate font-semibold">{a.name}</p>
              <p className="line-clamp-2 text-xs text-muted-foreground">“{a.thesis}”</p>
            </div>
            <StatusBadge status={a.status} />
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <DirectionBadge direction={a.direction} />
            {(a.symbols ?? []).slice(0, 3).map((s) => (
              <Badge key={s} variant="outline">
                {sym(s)}
              </Badge>
            ))}
            <Badge variant={a.mode === "notify" ? "secondary" : "info"}>{(a.mode ?? "paper").toUpperCase()}</Badge>
            {drift && active && <Badge variant={drift.tone === "default" ? "secondary" : drift.tone}>{drift.label}</Badge>}
          </div>
          <div className="mt-auto flex items-end justify-between gap-3 pt-1">
            <ConfidenceMeter value={a.confidence} pending={a.status === "validating"} className="w-40" />
            <div className="text-right">
              {a.deployment_id ? <Pnl value={a.pnl} className="text-sm font-semibold" /> : <span className="text-2xs text-muted-foreground">not launched</span>}
              <p className="text-2xs text-muted-foreground">
                {active && left !== null ? `${left} day${left === 1 ? "" : "s"} left` : `created ${timeAgo(a.created_at)}`}
              </p>
            </div>
          </div>
        </CardContent>
      </Card>
    </Link>
  );
}

function Inner() {
  const params = useSearchParams();
  const router = useRouter();
  const qc = useQueryClient();
  const tab = params.get("tab") === "desks" ? "desks" : "agents";
  const [filter, setFilter] = React.useState("all");
  const q = useQuery({
    queryKey: ["agents"],
    queryFn: () => unwrap(api.GET("/api/agents")),
    refetchInterval: (query) => ((query.state.data ?? []).some((a) => a.status === "validating") ? 3_000 : 30_000),
  });
  useRealtime({ channel: "agents" }, () => void qc.invalidateQueries({ queryKey: ["agents"] }));
  const rows = q.data ?? [];
  const shown = rows.filter((a) => matchesFilter(a.status, filter, a.drift_status));
  const live = rows.filter((a) => ACTIVE_STATUSES.includes(a.status));
  const totalPnl = live.reduce((s, a) => s + a.pnl, 0);
  const attention = rows.filter((a) => matchesFilter(a.status, "attention", a.drift_status)).length;
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader
        icon={Bot}
        title="Agents"
        description="Describe a market view in plain English. An agent researches it, turns it into rules, backtests them, paper-trades them and tells you when the idea stops working."
      />
      <Tabs value={tab} onValueChange={(v) => router.replace(v === "desks" ? "/agents?tab=desks" : "/agents", { scroll: false })}>
        <TabsList>
          <TabsTrigger value="agents">
            <Bot className="h-3.5 w-3.5" /> Agents ({rows.length})
          </TabsTrigger>
          <TabsTrigger value="desks">
            <Layers className="h-3.5 w-3.5" /> Desks
          </TabsTrigger>
        </TabsList>
        <TabsContent value="agents" className="flex flex-col gap-3">
          <AgentComposer />
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Stat label="Agents" value={rows.length} />
            <Stat label="Live (paper / signals)" value={live.length} />
            <Stat label="Needs attention" value={attention} tone={attention ? "warning" : "default"} />
            <Stat label="Live P&L" value={<Pnl value={totalPnl} />} />
          </div>
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter agents">
            {STATUS_FILTERS.map((f) => (
              <button
                key={f.value}
                type="button"
                aria-pressed={filter === f.value}
                onClick={() => setFilter(f.value)}
                className={cn("rounded-full border px-2.5 py-0.5 text-xs transition-colors", filter === f.value ? "border-primary bg-primary/10 text-primary" : "text-muted-foreground hover:text-foreground")}
              >
                {f.label}
              </button>
            ))}
          </div>
          {q.isLoading ? (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className="h-40" />
              ))}
            </div>
          ) : shown.length === 0 ? (
            <EmptyState
              icon={Bot}
              title={rows.length ? "No agents match this filter" : "No agents yet"}
              description={rows.length ? "Try another filter." : "Write a thesis above — or pick one of the examples — to create your first agent."}
            />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {shown.map((a, i) => (
                <motion.div key={a.id} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(i, 10) * 0.03 }}>
                  <AgentCard a={a} />
                </motion.div>
              ))}
            </div>
          )}
        </TabsContent>
        <TabsContent value="desks">
          <DesksPanel agents={rows} />
        </TabsContent>
      </Tabs>
      <Disclaimer className="mt-4" kind="ai" />
    </div>
  );
}

export default function AgentsPage() {
  return (
    <React.Suspense>
      <Inner />
    </React.Suspense>
  );
}
