"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Bot, Pause, Play, RefreshCw, Rocket, Square, Stethoscope, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";
import {
  asValidation,
  ConfidenceMeter,
  DirectionBadge,
  EvidenceList,
  Journal,
  PipelineStepper,
  StatusBadge,
  ValidationPanel,
  type Agent,
} from "@/components/agents/parts";
import { Disclaimer, EmptyState, Pnl, Stat } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Checkbox, Skeleton, Switch } from "@/components/ui/misc";
import { Select } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useRealtime } from "@/hooks/use-realtime";
import { ACTIVE_STATUSES, daysLeft, DRIFT } from "@/lib/agents";
import { api, unwrap } from "@/lib/api";
import { inr, istTime, sym } from "@/lib/format";

interface Invalidation {
  symbol: string;
  op: string;
  level: number | null;
  pct: number | null;
  basis: string;
  describe?: string;
  breached_at_research?: boolean;
}

function LaunchDialog({ agent, open, onOpenChange }: { agent: Agent; open: boolean; onOpenChange: (v: boolean) => void }) {
  const qc = useQueryClient();
  const v = asValidation(agent.validation);
  const weak = v.verdict !== "ready";
  const [mode, setMode] = React.useState<"paper" | "notify">((agent.mandate?.mode as "paper" | "notify") ?? "paper");
  const [ack, setAck] = React.useState(false);
  const [ackWeak, setAckWeak] = React.useState(false);
  const launch = useMutation({
    mutationFn: () => unwrap(api.POST("/api/agents/{agent_id}/launch", { params: { path: { agent_id: agent.id } }, body: { mode, acknowledge_risk: ack, accept_weak: ackWeak } })),
    onSuccess: () => {
      toast.success(`Agent launched on ${mode}`);
      void qc.invalidateQueries({ queryKey: ["agent", agent.id] });
      void qc.invalidateQueries({ queryKey: ["agents"] });
      onOpenChange(false);
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const m = agent.mandate as { capital?: number; max_loss?: number; days?: number; auto_pause?: boolean };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Launch “{agent.name}”</DialogTitle>
          <DialogDescription>
            Creates a strategy and a {mode === "paper" ? "paper-trading" : "signals-only"} deployment with {inr(m.capital ?? 0, { decimals: 0 })}. It stops after {m.days} days, and pauses
            itself when the ₹{(m.max_loss ?? 0).toLocaleString("en-IN")} loss budget is used{m.auto_pause ? " or the thesis is invalidated" : ""}.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1.5">
            <Label>Mode</Label>
            <Select
              ariaLabel="Launch mode"
              value={mode}
              onValueChange={(x) => setMode(x as "paper" | "notify")}
              options={[
                { value: "paper", label: "Paper trading (simulated fills)" },
                { value: "notify", label: "Signals only (no orders)" },
              ]}
            />
          </div>
          {weak && (
            <label className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/5 p-2 text-xs">
              <Checkbox checked={ackWeak} onCheckedChange={(x) => setAckWeak(!!x)} className="mt-0.5" />
              <span>
                Validation was weak (confidence {Math.round(v.confidence ?? 0)}/100). I understand the live results are likely to differ from the backtest and want to paper-trade it
                anyway to learn.
              </span>
            </label>
          )}
          <label className="flex items-start gap-2 text-xs">
            <Checkbox checked={ack} onCheckedChange={(x) => setAck(!!x)} className="mt-0.5" />
            <span>I understand this is a simulated / signal-only run, past performance does not guarantee future results and nothing here is investment advice.</span>
          </label>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={() => launch.mutate()} disabled={!ack || (weak && !ackWeak)} loading={launch.isPending}>
            <Rocket /> Launch
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function MandateForm({ agent }: { agent: Agent }) {
  const qc = useQueryClient();
  const m = agent.mandate as { capital?: number; max_loss?: number; days?: number; auto_pause?: boolean; square_off_on_stop?: boolean; mode?: string };
  const running = ACTIVE_STATUSES.includes(agent.status);
  const [name, setName] = React.useState(agent.name);
  const [capital, setCapital] = React.useState(String(m.capital ?? 500000));
  const [maxLoss, setMaxLoss] = React.useState(String(m.max_loss ?? ""));
  const [days, setDays] = React.useState(String(m.days ?? 30));
  const [autoPause, setAutoPause] = React.useState(m.auto_pause ?? true);
  const [squareOff, setSquareOff] = React.useState(m.square_off_on_stop ?? true);
  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.PATCH("/api/agents/{agent_id}", {
          params: { path: { agent_id: agent.id } },
          body: {
            name: name.trim() || agent.name,
            mandate: {
              capital: running ? null : Number(capital) || null,
              max_loss: Number(maxLoss) > 0 ? Number(maxLoss) : null,
              days: Number(days) || null,
              auto_pause: autoPause,
              square_off_on_stop: squareOff,
            },
          },
        }),
      ),
    onSuccess: () => {
      toast.success("Mandate saved");
      void qc.invalidateQueries({ queryKey: ["agent", agent.id] });
      void qc.invalidateQueries({ queryKey: ["agent-journal", agent.id] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  return (
    <form
      className="grid max-w-2xl gap-3 sm:grid-cols-2"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <div className="flex flex-col gap-1.5 sm:col-span-2">
        <Label htmlFor="m-name">Name</Label>
        <Input id="m-name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="m-capital">Capital (₹)</Label>
        <Input id="m-capital" type="number" min={10000} step={10000} value={capital} disabled={running} onChange={(e) => setCapital(e.target.value)} />
        {running && <span className="text-2xs text-muted-foreground">Stop the agent to change its capital.</span>}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="m-loss">Loss budget (₹)</Label>
        <Input id="m-loss" type="number" min={1} step="any" value={maxLoss} onChange={(e) => setMaxLoss(e.target.value)} />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="m-days">Term (days)</Label>
        <Input id="m-days" type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} />
      </div>
      <div className="flex flex-col justify-end gap-2 text-xs">
        <label className="flex items-center gap-2">
          <Switch checked={autoPause} onCheckedChange={setAutoPause} aria-label="Pause on invalidation" /> Pause when the thesis is invalidated
        </label>
        <label className="flex items-center gap-2">
          <Switch checked={squareOff} onCheckedChange={setSquareOff} aria-label="Square off at term end" /> Square off when the term ends
        </label>
      </div>
      <div className="sm:col-span-2">
        <Button type="submit" loading={save.isPending}>
          Save mandate
        </Button>
      </div>
    </form>
  );
}

function ReviseForm({ agent }: { agent: Agent }) {
  const qc = useQueryClient();
  const [text, setText] = React.useState(agent.thesis);
  const revise = useMutation({
    mutationFn: () => unwrap(api.POST("/api/agents/{agent_id}/revise", { params: { path: { agent_id: agent.id } }, body: { thesis: text.trim() } })),
    onSuccess: () => {
      toast.success("Thesis revised — re-researching and re-validating");
      void qc.invalidateQueries({ queryKey: ["agent", agent.id] });
      void qc.invalidateQueries({ queryKey: ["agent-journal", agent.id] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const locked = ACTIVE_STATUSES.includes(agent.status);
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        revise.mutate();
      }}
    >
      <Label htmlFor="revise">Thesis</Label>
      <Textarea id="revise" rows={3} value={text} maxLength={2000} disabled={locked} onChange={(e) => setText(e.target.value)} />
      <div className="flex items-center gap-2">
        <Button type="submit" size="sm" variant="outline" disabled={locked || text.trim().length < 12 || text.trim() === agent.thesis} loading={revise.isPending}>
          <RefreshCw /> Revise &amp; re-validate
        </Button>
        {locked && <span className="text-2xs text-muted-foreground">Stop the agent to revise its thesis.</span>}
      </div>
    </form>
  );
}

function Inner({ id }: { id: number }) {
  const router = useRouter();
  const qc = useQueryClient();
  const [launchOpen, setLaunchOpen] = React.useState(false);
  const q = useQuery({
    queryKey: ["agent", id],
    queryFn: () => unwrap(api.GET("/api/agents/{agent_id}", { params: { path: { agent_id: id } } })),
    refetchInterval: (query) => (query.state.data?.status === "validating" ? 2_000 : 20_000),
  });
  const journal = useQuery({
    queryKey: ["agent-journal", id],
    queryFn: () => unwrap(api.GET("/api/agents/{agent_id}/journal", { params: { path: { agent_id: id }, query: { limit: 300 } } })),
    refetchInterval: 20_000,
  });
  useRealtime({ channel: "agents" }, (f) => {
    const d = f.data as { agent_id?: number };
    if (d?.agent_id === id) {
      void qc.invalidateQueries({ queryKey: ["agent", id] });
      void qc.invalidateQueries({ queryKey: ["agent-journal", id] });
    }
  });
  const act = useMutation({
    mutationFn: async (action: "pause" | "resume" | "stop" | "review" | "validate" | "delete") => {
      const path = { params: { path: { agent_id: id } } } as const;
      if (action === "pause") return unwrap(api.POST("/api/agents/{agent_id}/pause", path));
      if (action === "resume") return unwrap(api.POST("/api/agents/{agent_id}/resume", path));
      if (action === "stop") return unwrap(api.POST("/api/agents/{agent_id}/stop", { params: { path: { agent_id: id }, query: { square_off: true } } }));
      if (action === "review") return unwrap(api.POST("/api/agents/{agent_id}/review", path));
      if (action === "validate") return unwrap(api.POST("/api/agents/{agent_id}/validate", path));
      return unwrap(api.DELETE("/api/agents/{agent_id}", path));
    },
    onSuccess: (_, action) => {
      const msg = { pause: "Agent paused", resume: "Agent resumed", stop: "Agent stopped", review: "Review complete", validate: "Re-validating on fresh data", delete: "Agent deleted" }[action];
      toast.success(msg);
      void qc.invalidateQueries({ queryKey: ["agents"] });
      if (action === "delete") {
        router.push("/agents");
        return;
      }
      void qc.invalidateQueries({ queryKey: ["agent", id] });
      void qc.invalidateQueries({ queryKey: ["agent-journal", id] });
    },
    onError: (e: Error) => toast.error(e.message),
  });

  if (q.isError) {
    return (
      <EmptyState
        icon={Bot}
        title="Agent not found"
        description={(q.error as Error).message}
        action={
          <Button asChild size="sm" variant="outline">
            <Link href="/agents">Back to agents</Link>
          </Button>
        }
      />
    );
  }
  if (q.isLoading || !q.data) return <Skeleton className="h-96" />;
  const a = q.data;
  const research = a.research as { evidence?: never[]; alignment?: number; brief?: string; as_of?: string; data_source?: string };
  const spec = a.spec as { horizon?: string; instrument?: string; underlying?: string | null; invalidations?: Invalidation[]; notes?: string[]; event?: string | null };
  const review = a.review as { drift_status?: string; drift?: { band?: { low: number; high: number; expected: number; days: number } | null; live_drawdown_pct?: number }; at?: string };
  const active = ACTIVE_STATUSES.includes(a.status);
  const canLaunch = ["ready", "weak", "stopped", "expired"].includes(a.status) && Object.keys(a.validation ?? {}).length > 0;
  const breached = (spec.invalidations ?? []).some((i) => i.breached_at_research);
  const drift = review.drift_status ? DRIFT[review.drift_status] : null;
  const left = daysLeft(a.expires_at);

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-4">
      <div className="flex flex-col gap-3">
        <Link href="/agents" className="flex w-fit items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
          <ArrowLeft className="h-3.5 w-3.5" /> All agents
        </Link>
        <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
          <div className="min-w-0">
            <h1 className="flex flex-wrap items-center gap-2 text-lg font-semibold tracking-tight sm:text-xl">
              <Bot className="h-5 w-5 text-primary" aria-hidden /> {a.name} <StatusBadge status={a.status} />
            </h1>
            <p className="mt-1 max-w-3xl text-sm text-muted-foreground">“{a.thesis}”</p>
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              <DirectionBadge direction={a.direction} />
              {spec.horizon && <Badge variant="outline">{spec.horizon}</Badge>}
              {spec.instrument && <Badge variant="outline">{spec.instrument === "options" ? `options on ${spec.underlying}` : (a.symbols ?? []).some((s) => s.startsWith("MCX:")) ? "commodity" : "cash market"}</Badge>}
              {(a.symbols ?? []).map((s) => (
                <Badge key={s} variant="secondary">
                  {sym(s)}
                </Badge>
              ))}
              <Badge variant={a.mode === "notify" ? "secondary" : "info"}>{(a.mode ?? "paper").toUpperCase()}</Badge>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {canLaunch && (
              <Button onClick={() => setLaunchOpen(true)} disabled={breached} title={breached ? "The invalidation condition is already true — revise the thesis" : undefined}>
                <Rocket /> {a.status === "stopped" || a.status === "expired" ? "Relaunch" : "Launch"}
              </Button>
            )}
            {a.status === "running" && (
              <Button variant="outline" onClick={() => act.mutate("pause")} loading={act.isPending && act.variables === "pause"}>
                <Pause /> Pause
              </Button>
            )}
            {(a.status === "paused" || a.status === "invalidated") && (
              <Button variant="outline" onClick={() => act.mutate("resume")} loading={act.isPending && act.variables === "resume"}>
                <Play /> Resume
              </Button>
            )}
            {active && (
              <>
                <Button variant="outline" onClick={() => act.mutate("review")} loading={act.isPending && act.variables === "review"}>
                  <Stethoscope /> Review now
                </Button>
                <Button variant="destructive" onClick={() => confirm(`Stop "${a.name}" and square off its positions?`) && act.mutate("stop")}>
                  <Square /> Stop
                </Button>
              </>
            )}
            {!active && a.status !== "validating" && (
              <Button variant="outline" onClick={() => act.mutate("validate")} loading={act.isPending && act.variables === "validate"}>
                <RefreshCw /> Re-validate
              </Button>
            )}
            <Button variant="ghost" aria-label="Delete agent" onClick={() => confirm(`Delete "${a.name}"? ${active ? "Its deployment is stopped and squared off. " : ""}Its strategy and order history are kept.`) && act.mutate("delete")}>
              <Trash2 />
            </Button>
          </div>
        </div>
        <PipelineStepper agent={a} />
      </div>

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        <Stat label="Confidence" value={<ConfidenceMeter value={a.confidence} pending={a.status === "validating"} className="mt-1" label={false} />} />
        <Stat label="Research alignment" value={`${research.alignment ?? "—"}/100`} hint="evidence for vs against" />
        <Stat label="Live P&L" value={a.deployment_id ? <Pnl value={a.pnl} /> : "—"} hint={a.deployment_id ? <Link className="underline" href={`/deployments?focus=${a.deployment_id}`}>deployment #{a.deployment_id} · {a.deployment_status}</Link> : "not launched"} />
        <Stat label="Drift" value={drift ? drift.label : "—"} tone={drift?.tone === "loss" ? "loss" : drift?.tone === "warning" ? "warning" : drift?.tone === "profit" ? "profit" : "default"} hint={review.drift?.band ? `expected ${inr(review.drift.band.low, { decimals: 0 })} … ${inr(review.drift.band.high, { decimals: 0 })}` : "vs the backtest"} />
        <Stat label="Term" value={active && left !== null ? `${left} day${left === 1 ? "" : "s"} left` : `${(a.mandate as { days?: number }).days ?? "—"} days`} hint={review.at ? `reviewed ${istTime(review.at, true)}` : "reviews every few minutes when live"} />
      </div>

      <Tabs defaultValue="overview">
        <TabsList>
          <TabsTrigger value="overview">Research</TabsTrigger>
          <TabsTrigger value="validation">Validation</TabsTrigger>
          <TabsTrigger value="journal">Journal ({journal.data?.length ?? 0})</TabsTrigger>
          <TabsTrigger value="rules">Rules</TabsTrigger>
          <TabsTrigger value="mandate">Mandate</TabsTrigger>
        </TabsList>
        <TabsContent value="overview" className="grid gap-3 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <CardHeader>
              <CardTitle>Research brief</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <p className="text-sm">{research.brief ?? "Researching…"}</p>
              <EvidenceList items={(research.evidence ?? []) as never[]} />
              {research.as_of && (
                <p className="text-2xs text-muted-foreground">
                  As of {istTime(research.as_of, true)} · {research.data_source === "mock" ? "simulated market data" : `${research.data_source} data`}
                </p>
              )}
            </CardContent>
          </Card>
          <div className="flex flex-col gap-3">
            <Card>
              <CardHeader>
                <CardTitle>What would prove it wrong</CardTitle>
              </CardHeader>
              <CardContent className="flex flex-col gap-2 text-sm">
                {(spec.invalidations ?? []).length === 0 && <p className="text-muted-foreground">No kill condition — the agent relies on its stop-loss and loss budget.</p>}
                {(spec.invalidations ?? []).map((inv, i) => (
                  <div key={i} className="flex flex-col gap-0.5 rounded-md border p-2">
                    <span className="font-medium">{inv.describe ?? `${sym(inv.symbol)} ${inv.op} ${inv.level}`}</span>
                    {inv.breached_at_research ? (
                      <span className="text-2xs text-loss">Already true when researched — revise the level before launching.</span>
                    ) : (
                      <span className="text-2xs text-muted-foreground">Checked on every review; {(a.mandate as { auto_pause?: boolean }).auto_pause ? "the agent pauses itself" : "you are notified"} if it happens.</span>
                    )}
                  </div>
                ))}
                {(spec.notes ?? []).map((n) => (
                  <p key={n} className="text-2xs text-muted-foreground">
                    Note: {n}
                  </p>
                ))}
                {spec.event && <p className="text-2xs text-warning">Event risk: {spec.event}</p>}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Revise</CardTitle>
              </CardHeader>
              <CardContent>
                <ReviseForm key={a.thesis} agent={a} />
              </CardContent>
            </Card>
          </div>
        </TabsContent>
        <TabsContent value="validation">
          <Card>
            <CardContent className="pt-4">
              <ValidationPanel agent={a} />
            </CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="journal">
          <Card>
            <CardContent className="pt-4">{journal.isLoading ? <Skeleton className="h-40" /> : <Journal events={journal.data ?? []} />}</CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="rules">
          <Card>
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
              <CardTitle>Rules</CardTitle>
              {a.strategy_id && (
                <Button asChild size="sm" variant="outline">
                  <Link href={`/build/${a.strategy_id}`}>Open in Build</Link>
                </Button>
              )}
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <p className="text-sm">{a.rules_summary || "Not drafted yet."}</p>
              <details>
                <summary className="cursor-pointer text-xs text-muted-foreground">Strategy DSL (JSON)</summary>
                <pre className="mt-2 max-h-96 overflow-auto rounded-md bg-muted/40 p-3 font-mono text-2xs scrollbar-thin">{JSON.stringify(a.dsl, null, 2)}</pre>
              </details>
              <p className="text-2xs text-muted-foreground">
                To trade these rules with real money, open the strategy in Build after launching and deploy it live from there — live deployment always requires 2FA and your broker
                connection.
              </p>
            </CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="mandate">
          <Card>
            <CardContent className="pt-4">
              <MandateForm key={JSON.stringify(a.mandate) + a.name} agent={a} />
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
      <Disclaimer kind="ai" />
      {canLaunch && <LaunchDialog key={String(launchOpen)} agent={a} open={launchOpen} onOpenChange={setLaunchOpen} />}
    </div>
  );
}

export default function AgentPage() {
  const params = useParams<{ id: string }>();
  const id = Number(params.id);
  if (!Number.isFinite(id) || id <= 0) return <EmptyState icon={Bot} title="Agent not found" />;
  return <Inner id={id} />;
}
