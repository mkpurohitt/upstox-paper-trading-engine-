"use client";
import type { Schemas } from "@algo/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Layers, Plus, Rocket, Trash2 } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { toast } from "sonner";
import { EmptyState, Stat } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Checkbox, Skeleton } from "@/components/ui/misc";
import { Select } from "@/components/ui/select";
import { api, unwrap } from "@/lib/api";
import { corrColor } from "@/lib/agents";
import { inr, pct } from "@/lib/format";
import { cn } from "@/lib/utils";
import { EquityChart, StatusBadge, type AgentSummary } from "./parts";

type Desk = Schemas["DeskOut"];
type Allocation = "equal" | "inverse_vol" | "confidence";

const ALLOC: { value: Allocation; label: string; hint: string }[] = [
  { value: "equal", label: "Equal weight", hint: "Same capital for every agent" },
  { value: "inverse_vol", label: "Inverse volatility", hint: "Calmer agents get more capital so each contributes similar risk" },
  { value: "confidence", label: "Confidence weighted", hint: "Capital in proportion to each agent's validation confidence" },
];

interface Analysis {
  available?: boolean;
  reason?: string;
  weights?: { agent_id: number; name: string; weight: number; capital: number; vol_pct: number }[];
  equity_curve?: { ts: string; value: number }[];
  metrics?: { total_return_pct: number; volatility_pct: number; sharpe: number; max_drawdown_pct: number; diversification_ratio: number | null; days: number };
  correlation?: { ids: number[]; names: string[]; matrix: number[][] };
}

function NewDeskDialog({ open, onOpenChange, agents }: { open: boolean; onOpenChange: (v: boolean) => void; agents: AgentSummary[] }) {
  const qc = useQueryClient();
  const [name, setName] = React.useState("My desk");
  const [allocation, setAllocation] = React.useState<Allocation>("inverse_vol");
  const [capital, setCapital] = React.useState("1000000");
  const [picked, setPicked] = React.useState<number[]>([]);
  const eligible = agents.filter((a) => a.backtest_id);
  const create = useMutation({
    mutationFn: () => unwrap(api.POST("/api/agents/desks", { body: { name: name.trim() || "My desk", allocation, capital: Number(capital) || 1_000_000, agent_ids: picked, notes: "" } })),
    onSuccess: () => {
      toast.success("Desk created");
      void qc.invalidateQueries({ queryKey: ["agent-desks"] });
      onOpenChange(false);
      setPicked([]);
    },
    onError: (e: Error) => toast.error(e.message),
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>New desk</DialogTitle>
          <DialogDescription>Combine agents into one portfolio and see how they behave together before launching them.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="desk-name">Name</Label>
            <Input id="desk-name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="desk-capital">Capital (₹)</Label>
            <Input id="desk-capital" type="number" min={10000} step={10000} value={capital} onChange={(e) => setCapital(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5 sm:col-span-2">
            <Label>Allocation</Label>
            <Select ariaLabel="Allocation" value={allocation} onValueChange={(v) => setAllocation(v as Allocation)} options={ALLOC.map((a) => ({ value: a.value, label: a.label }))} />
            <p className="text-2xs text-muted-foreground">{ALLOC.find((a) => a.value === allocation)?.hint}</p>
          </div>
        </div>
        <fieldset className="flex max-h-64 flex-col gap-1 overflow-auto rounded-md border p-2 scrollbar-thin">
          <legend className="px-1 text-xs text-muted-foreground">Agents ({picked.length} selected, up to 12)</legend>
          {eligible.length === 0 && <p className="p-2 text-xs text-muted-foreground">Create and validate agents first.</p>}
          {eligible.map((a) => {
            const on = picked.includes(a.id);
            return (
              <label key={a.id} className="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                <Checkbox checked={on} disabled={!on && picked.length >= 12} onCheckedChange={(v) => setPicked((p) => (v ? [...p, a.id] : p.filter((i) => i !== a.id)))} aria-label={a.name} />
                <span className="min-w-0 flex-1 truncate">{a.name}</span>
                <StatusBadge status={a.status} />
              </label>
            );
          })}
        </fieldset>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={() => create.mutate()} disabled={picked.length === 0} loading={create.isPending}>
            Create desk
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function DeskDetail({ id }: { id: number }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["agent-desk", id], queryFn: () => unwrap(api.GET("/api/agents/desks/{desk_id}", { params: { path: { desk_id: id } } })) });
  const launch = useMutation({
    mutationFn: () => unwrap(api.POST("/api/agents/desks/{desk_id}/launch", { params: { path: { desk_id: id } } })),
    onSuccess: (r) => {
      toast.success(`Launched ${r.launched.length} agent(s) on paper${r.skipped.length ? ` · skipped ${r.skipped.length}` : ""}`);
      for (const s of r.skipped) toast.message(`Agent #${String(s.agent_id)}: ${String(s.reason)}`);
      void qc.invalidateQueries({ queryKey: ["agents"] });
      void qc.invalidateQueries({ queryKey: ["agent-desk", id] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/agents/desks/{desk_id}", { params: { path: { desk_id: id } } })),
    onSuccess: () => {
      toast.success("Desk deleted");
      void qc.invalidateQueries({ queryKey: ["agent-desks"] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  if (q.isError) return <EmptyState title="Could not load this desk" description={(q.error as Error).message} />;
  if (q.isLoading || !q.data) return <Skeleton className="h-64" />;
  const d = q.data as Desk;
  const an = (d.analysis ?? {}) as Analysis;
  const alloc = ALLOC.find((a) => a.value === d.allocation);
  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle className="flex items-center gap-2">
          {d.name} <Badge variant="outline">{alloc?.label ?? d.allocation}</Badge>
          <span className="text-xs font-normal text-muted-foreground">{inr(d.capital, { decimals: 0 })}</span>
        </CardTitle>
        <div className="flex gap-2">
          <Button size="sm" onClick={() => confirm(`Launch every validated, idle agent in "${d.name}" on paper with its allocated capital?`) && launch.mutate()} loading={launch.isPending}>
            <Rocket /> Launch on paper
          </Button>
          <Button size="sm" variant="ghost" aria-label="Delete desk" onClick={() => confirm(`Delete desk "${d.name}"? Its agents keep running.`) && remove.mutate()}>
            <Trash2 />
          </Button>
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {!an.available ? (
          <p className="text-sm text-muted-foreground">{an.reason ?? "No analysis yet."}</p>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
              <Stat label="Combined return" value={pct(an.metrics?.total_return_pct ?? 0)} tone={(an.metrics?.total_return_pct ?? 0) >= 0 ? "profit" : "loss"} hint={`${an.metrics?.days ?? 0} trading days`} />
              <Stat label="Volatility" value={pct(an.metrics?.volatility_pct ?? 0, 1, false)} />
              <Stat label="Sharpe" value={(an.metrics?.sharpe ?? 0).toFixed(2)} />
              <Stat label="Max drawdown" value={pct(an.metrics?.max_drawdown_pct ?? 0)} tone="loss" />
              <Stat label="Diversification" value={an.metrics?.diversification_ratio != null ? `${an.metrics.diversification_ratio.toFixed(2)}×` : "—"} hint="weighted vol ÷ desk vol" />
            </div>
            <EquityChart points={an.equity_curve ?? []} height={200} />
            <div className="grid gap-4 lg:grid-cols-2">
              <div>
                <h3 className="mb-1 text-xs font-semibold uppercase text-muted-foreground">Allocation</h3>
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-2xs text-muted-foreground">
                      <th className="py-1 font-medium">Agent</th>
                      <th className="py-1 text-right font-medium">Weight</th>
                      <th className="py-1 text-right font-medium">Capital</th>
                      <th className="py-1 text-right font-medium">Vol</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(an.weights ?? []).map((w) => (
                      <tr key={w.agent_id} className="border-t">
                        <td className="py-1">
                          <Link href={`/agents/${w.agent_id}`} className="hover:text-primary">
                            {w.name}
                          </Link>
                        </td>
                        <td className="num py-1 text-right">{(w.weight * 100).toFixed(1)}%</td>
                        <td className="num py-1 text-right">{inr(w.capital, { decimals: 0 })}</td>
                        <td className="num py-1 text-right">{w.vol_pct.toFixed(1)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {an.correlation && an.correlation.ids.length > 1 && (
                <div>
                  <h3 className="mb-1 text-xs font-semibold uppercase text-muted-foreground">Correlation of daily returns</h3>
                  <div className="overflow-auto">
                    <table className="text-2xs">
                      <tbody>
                        {an.correlation.matrix.map((row, i) => (
                          <tr key={an.correlation!.ids[i]}>
                            <th className="max-w-[9rem] truncate pr-2 text-left font-normal text-muted-foreground" title={an.correlation!.names[i]}>
                              {an.correlation!.names[i]}
                            </th>
                            {row.map((v, j) => (
                              <td key={j} className="num h-8 w-12 text-center" style={{ background: corrColor(v) }} title={`${an.correlation!.names[i]} × ${an.correlation!.names[j]}: ${v.toFixed(2)}`}>
                                {v.toFixed(2)}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <p className="mt-1 text-2xs text-muted-foreground">Low or negative correlation means the agents cushion each other.</p>
                </div>
              )}
            </div>
          </>
        )}
        <div className="flex flex-wrap gap-2">
          {(d.agents ?? []).map((a) => (
            <Link key={a.id} href={`/agents/${a.id}`} className={cn("flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs hover:border-primary")}>
              {a.name} <StatusBadge status={a.status} />
            </Link>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

export function DesksPanel({ agents }: { agents: AgentSummary[] }) {
  const q = useQuery({ queryKey: ["agent-desks"], queryFn: () => unwrap(api.GET("/api/agents/desks")) });
  const [open, setOpen] = React.useState(false);
  const [selected, setSelected] = React.useState<number | null>(null);
  const desks = q.data ?? [];
  const current = desks.find((d) => d.id === selected)?.id ?? desks[0]?.id ?? null;
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        {desks.map((d) => (
          <Button key={d.id} size="sm" variant={d.id === current ? "default" : "outline"} onClick={() => setSelected(d.id)}>
            <Layers /> {d.name} <span className="opacity-70">({d.agent_ids.length})</span>
          </Button>
        ))}
        <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
          <Plus /> New desk
        </Button>
      </div>
      {q.isLoading ? (
        <Skeleton className="h-40" />
      ) : current === null ? (
        <EmptyState
          icon={Layers}
          title="No desks yet"
          description="A desk runs several agents as one portfolio: pick an allocation method, check how correlated they are and launch them together."
          action={
            <Button size="sm" onClick={() => setOpen(true)}>
              <Plus /> New desk
            </Button>
          }
        />
      ) : (
        <DeskDetail key={current} id={current} />
      )}
      <NewDeskDialog open={open} onOpenChange={setOpen} agents={agents} />
    </div>
  );
}
