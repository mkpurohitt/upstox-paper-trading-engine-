"use client";
import type { Schemas } from "@algo/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { Blocks, Copy, Layers, MoreHorizontal, Plus, Split, Store, Trash2, TrendingUp } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";
import { Sparkline } from "@/components/charts/sparkline";
import { EmptyState, PageHeader } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/misc";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, unwrap } from "@/lib/api";
import { inr, num, pct, timeAgo } from "@/lib/format";
import { cn, pnlClass } from "@/lib/utils";

type Strategy = Schemas["StrategyOut"];
const KIND_ICON = { equity: TrendingUp, options: Layers, pair: Split } as const;

function StrategyCard({ s, template = false }: { s: Strategy; template?: boolean }) {
  const qc = useQueryClient();
  const router = useRouter();
  const lb = s.last_backtest as { net_pnl?: number; sharpe?: number; max_drawdown_pct?: number; win_rate_pct?: number; trades?: number; spark?: number[] } | null;
  const Icon = KIND_ICON[s.kind as keyof typeof KIND_ICON] ?? TrendingUp;
  const del = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/strategies/{strategy_id}", { params: { path: { strategy_id: s.id } } })),
    onSuccess: () => {
      toast.success("Strategy deleted");
      void qc.invalidateQueries({ queryKey: ["strategies"] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const clone = useMutation({
    mutationFn: () => unwrap(api.POST("/api/strategies/{strategy_id}/clone", { params: { path: { strategy_id: s.id } } })),
    onSuccess: (c) => {
      void qc.invalidateQueries({ queryKey: ["strategies"] });
      router.push(`/build/${c.id}`);
    },
    onError: (e: Error) => toast.error(e.message),
  });
  return (
    <div className="group relative flex flex-col gap-3 rounded-xl border bg-card p-4 transition-colors hover:border-primary/40">
      <div className="flex items-start gap-3">
        <div className="rounded-lg bg-primary/10 p-2 text-primary">
          <Icon className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <Link href={template ? `/build/new?template=${encodeURIComponent(s.name)}` : `/build/${s.id}`} className="block truncate text-sm font-semibold hover:text-primary">
            {s.name}
          </Link>
          <p className="line-clamp-2 text-xs text-muted-foreground">{s.description || "No description"}</p>
        </div>
        {!template && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon-sm" aria-label="Strategy actions">
                <MoreHorizontal />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={() => clone.mutate()}>
                <Copy /> Duplicate
              </DropdownMenuItem>
              <DropdownMenuItem className="text-loss" onSelect={() => confirm(`Delete "${s.name}"?`) && del.mutate()}>
                <Trash2 /> Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
      {lb ? (
        <>
          <Sparkline values={lb.spark ?? []} />
          <div className="grid grid-cols-4 gap-2 text-center text-2xs">
            <div>
              <div className="text-muted-foreground">P&L</div>
              <div className={cn("num font-semibold", pnlClass(lb.net_pnl))}>{inr(lb.net_pnl, { compact: true, signed: true })}</div>
            </div>
            <div>
              <div className="text-muted-foreground">Sharpe</div>
              <div className="num font-semibold">{num(lb.sharpe)}</div>
            </div>
            <div>
              <div className="text-muted-foreground">Max DD</div>
              <div className="num font-semibold text-loss">{pct(lb.max_drawdown_pct, 1)}</div>
            </div>
            <div>
              <div className="text-muted-foreground">Win</div>
              <div className="num font-semibold">{pct(lb.win_rate_pct, 0, false)}</div>
            </div>
          </div>
        </>
      ) : (
        <div className="flex h-[72px] items-center justify-center rounded-md bg-muted/30 text-2xs text-muted-foreground">{template ? "Template — open to customise & backtest" : "Not backtested yet"}</div>
      )}
      <div className="flex items-center gap-1.5 text-2xs text-muted-foreground">
        <Badge variant="secondary" className="capitalize">
          {s.kind}
        </Badge>
        <Badge variant="outline">{(s.dsl as { timeframe?: string }).timeframe}</Badge>
        {s.visibility === "marketplace" && <Badge variant="info">{s.box_type === "black_box" ? `black-box · ${s.ra_status}` : "marketplace"}</Badge>}
        {!template && <span className="ml-auto">v{s.version} · {timeAgo(s.updated_at)}</span>}
      </div>
    </div>
  );
}

function Grid({ scope }: { scope: "mine" | "templates" | "marketplace" }) {
  const q = useQuery({ queryKey: ["strategies", scope], queryFn: () => unwrap(api.GET("/api/strategies", { params: { query: { scope } } })) });
  if (q.isLoading)
    return (
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {Array.from({ length: 6 }).map((_, i) => (
          <Skeleton key={i} className="h-48" />
        ))}
      </div>
    );
  const rows = q.data ?? [];
  if (!rows.length)
    return (
      <EmptyState
        icon={scope === "marketplace" ? Store : Blocks}
        title={scope === "mine" ? "No strategies yet" : scope === "marketplace" ? "Marketplace is empty" : "No templates"}
        description={scope === "marketplace" ? "List a white-box strategy, or a black-box one with a SEBI RA registration number, from the strategy's settings." : "Start from a template or ask the AI copilot to generate one."}
        action={
          scope === "mine" ? (
            <Button asChild>
              <Link href="/build/new">
                <Plus /> New strategy
              </Link>
            </Button>
          ) : undefined
        }
      />
    );
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {rows.map((s, i) => (
        <motion.div key={s.id} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(i, 10) * 0.02 }}>
          <StrategyCard s={s} template={scope === "templates"} />
        </motion.div>
      ))}
    </div>
  );
}

export default function BuildPage() {
  const tpl = useQuery({ queryKey: ["templates"], queryFn: () => unwrap(api.GET("/api/strategies/templates")) });
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader
        icon={Blocks}
        title="Build"
        description="Design strategies visually, with forms or in Python — all compile to the same versioned DSL."
        actions={
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button>
                <Plus /> New strategy
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64">
              <DropdownMenuLabel>Blank</DropdownMenuLabel>
              <DropdownMenuItem asChild>
                <Link href="/build/new?kind=equity">
                  <TrendingUp /> Equity / futures
                </Link>
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <Link href="/build/new?kind=options">
                  <Layers /> Options multi-leg
                </Link>
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <Link href="/build/new?kind=pair">
                  <Split /> Pair trade
                </Link>
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuLabel>From template</DropdownMenuLabel>
              {(tpl.data ?? []).map((t) => (
                <DropdownMenuItem key={String(t.name)} asChild>
                  <Link href={`/build/new?template=${encodeURIComponent(String(t.name))}`}>{String(t.name)}</Link>
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        }
      />
      <Tabs defaultValue="mine">
        <TabsList>
          <TabsTrigger value="mine">My strategies</TabsTrigger>
          <TabsTrigger value="templates">Templates</TabsTrigger>
          <TabsTrigger value="marketplace">Marketplace</TabsTrigger>
        </TabsList>
        <TabsContent value="mine">
          <Grid scope="mine" />
        </TabsContent>
        <TabsContent value="templates">
          <Grid scope="templates" />
        </TabsContent>
        <TabsContent value="marketplace">
          <Grid scope="marketplace" />
        </TabsContent>
      </Tabs>
    </div>
  );
}
