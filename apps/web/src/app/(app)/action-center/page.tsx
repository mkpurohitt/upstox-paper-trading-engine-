"use client";
import type { Schemas } from "@algo/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Inbox, X } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { toast } from "sonner";
import { EmptyState, PageHeader } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/misc";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useRealtime } from "@/hooks/use-realtime";
import { api, unwrap } from "@/lib/api";
import { timeAgo } from "@/lib/format";

type Pending = Schemas["PendingOut"];
type Leg = { exchange?: string; symbol?: string; action?: string; quantity?: number | string; pricetype?: string; price?: number; product?: string };

function legs(p: Pending): Leg[] {
  const body = p.payload as Leg & { orders?: Leg[]; splitsize?: number; position_size?: number };
  return body.orders ?? [body];
}

function describe(p: Pending) {
  const body = p.payload as { splitsize?: number; position_size?: number; strategy?: string };
  if (p.kind === "smart") return `bring position to ${body.position_size}`;
  if (p.kind === "split") return `in slices of ${body.splitsize}`;
  if (p.kind === "basket") return `${legs(p).length} legs`;
  return "";
}

function PendingCard({ p, onDecide, busy }: { p: Pending; onDecide?: (id: number, d: "approve" | "reject") => void; busy?: boolean }) {
  const strategy = (p.payload as { strategy?: string }).strategy;
  return (
    <article aria-label={`${p.kind} order${strategy ? ` from ${strategy}` : ""}`} className="flex flex-col gap-2 rounded-lg border p-3 sm:flex-row sm:items-center">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
          <Badge variant="secondary">{p.kind}</Badge>
          {strategy && <span>{strategy}</span>}
          <span className="text-2xs font-normal text-muted-foreground">{describe(p)}</span>
        </div>
        <ul className="mt-1 flex flex-col gap-0.5">
          {legs(p).map((l, i) => (
            <li key={i} className="font-mono text-xs">
              <span className={l.action?.toUpperCase() === "BUY" ? "text-profit" : "text-loss"}>{l.action?.toUpperCase()}</span> {l.quantity} {l.exchange}:{l.symbol} · {l.pricetype ?? "MARKET"}
              {l.price ? ` @ ${l.price}` : ""} · {l.product ?? "MIS"}
            </li>
          ))}
        </ul>
        <div className="mt-1 text-2xs text-muted-foreground">
          from key “{p.key_name || "API"}” · {p.source_ip ?? "unknown IP"} · {timeAgo(p.created_at)}
          {p.status !== "pending" && p.result && (p.result as { message?: string; orderid?: string }).message ? ` · ${(p.result as { message?: string }).message}` : ""}
          {p.status !== "pending" && (p.result as { orderid?: string }).orderid ? ` · order ${(p.result as { orderid?: string }).orderid}` : ""}
        </div>
      </div>
      {onDecide ? (
        <div className="flex gap-2">
          <Button size="sm" variant="outline" disabled={busy} onClick={() => onDecide(p.id, "reject")}>
            <X /> Reject
          </Button>
          <Button size="sm" disabled={busy} onClick={() => onDecide(p.id, "approve")}>
            <Check /> Approve
          </Button>
        </div>
      ) : (
        <Badge variant={p.status === "approved" ? "profit" : p.status === "failed" ? "loss" : "secondary"}>{p.status}</Badge>
      )}
    </article>
  );
}

export default function ActionCenterPage() {
  const qc = useQueryClient();
  const pending = useQuery({
    queryKey: ["pending-orders", "pending"],
    queryFn: () => unwrap(api.GET("/api/account/pending-orders", { params: { query: { status: "pending" } } })),
    refetchInterval: 10_000,
  });
  const history = useQuery({
    queryKey: ["pending-orders", "all"],
    queryFn: () => unwrap(api.GET("/api/account/pending-orders", { params: { query: { status: "all" } } })),
  });
  useRealtime({ channel: "notifications" }, () => void qc.invalidateQueries({ queryKey: ["pending-orders"] }));
  const decide = useMutation({
    mutationFn: ({ id, d }: { id: number; d: "approve" | "reject" }) =>
      unwrap(api.POST("/api/account/pending-orders/{pending_id}/{decision}", { params: { path: { pending_id: id, decision: d } } })),
    onSuccess: (p) => {
      if (p.status === "approved") toast.success("Order sent");
      else if (p.status === "failed") toast.error(`Order failed: ${(p.result as { message?: string }).message ?? ""}`);
      else toast.info("Order rejected");
      void qc.invalidateQueries({ queryKey: ["pending-orders"] });
      void qc.invalidateQueries({ queryKey: ["orders"] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const rows = pending.data ?? [];
  const done = (history.data ?? []).filter((p) => p.status !== "pending");
  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader
        icon={Inbox}
        title="Action centre"
        description="Orders from API keys set to “ask me first” wait here. Approving sends them through the risk engine to the key's account."
        actions={
          <Button size="sm" variant="outline" asChild>
            <Link href="/profile?tab=api">Manage API keys</Link>
          </Button>
        }
      />
      <Tabs defaultValue="pending">
        <TabsList>
          <TabsTrigger value="pending">Waiting ({rows.length})</TabsTrigger>
          <TabsTrigger value="history">History</TabsTrigger>
        </TabsList>
        <TabsContent value="pending">
          <Card>
            <CardHeader>
              <CardTitle>Waiting for you</CardTitle>
              <CardDescription>Market orders fill at the price when you approve, not when the alert fired.</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-2">
              {pending.isLoading ? (
                <Skeleton className="h-24" />
              ) : rows.length === 0 ? (
                <EmptyState icon={Inbox} title="Nothing to approve" description="Turn on “Ask me before each order” for an API key to review webhook orders here before they go to the market." />
              ) : (
                rows.map((p) => <PendingCard key={p.id} p={p} busy={decide.isPending} onDecide={(id, d) => decide.mutate({ id, d })} />)
              )}
            </CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="history">
          <Card>
            <CardContent className="flex flex-col gap-2 pt-4">
              {history.isLoading ? <Skeleton className="h-24" /> : done.length === 0 ? <EmptyState title="No decisions yet" /> : done.map((p) => <PendingCard key={p.id} p={p} />)}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}
