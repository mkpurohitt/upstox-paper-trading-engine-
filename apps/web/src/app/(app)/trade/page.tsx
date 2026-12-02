"use client";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeftRight, KeyRound, Link2, Lock, RefreshCw, Webhook } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";
import { Disclaimer, EmptyState, PageHeader } from "@/components/common";
import { useBrokerConnections } from "@/components/profile/broker-connections";
import { FundsStrip, OrdersBlotter, OrderTicket, PositionsTable, useLiveUnlock } from "@/components/trading/widgets";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/misc";
import { Select } from "@/components/ui/select";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { apiFetch, apiJson } from "@/lib/api";
import { inr, istTime, num } from "@/lib/format";
import { cn } from "@/lib/utils";

type Row = Record<string, unknown>;

const COLS: Record<string, [string, string][]> = {
  orders: [["symbol", "Symbol"], ["side", "Side"], ["quantity", "Qty"], ["filled_quantity", "Filled"], ["price", "Price"], ["average_price", "Avg"], ["order_type", "Type"], ["product", "Product"], ["status", "Status"], ["ts", "Time"]],
  trades: [["symbol", "Symbol"], ["side", "Side"], ["quantity", "Qty"], ["price", "Price"], ["product", "Product"], ["broker_order_id", "Order"], ["ts", "Time"]],
  holdings: [["symbol", "Symbol"], ["quantity", "Qty"], ["average_price", "Avg cost"], ["last_price", "LTP"], ["pnl", "P&L"]],
};

function cell(key: string, v: unknown) {
  if (v === null || v === undefined || v === "") return <span className="text-muted-foreground">—</span>;
  if (key === "ts" && typeof v === "string") return istTime(v);
  if (key === "side") return <span className={v === "BUY" ? "text-profit" : "text-loss"}>{String(v)}</span>;
  if (key === "status") return <Badge variant={v === "complete" ? "profit" : v === "rejected" ? "loss" : v === "cancelled" ? "secondary" : "info"}>{String(v).replace("_", " ")}</Badge>;
  if (key === "pnl" && typeof v === "number") return <span className={cn("num", v >= 0 ? "text-profit" : "text-loss")}>{inr(v)}</span>;
  if (typeof v === "number" && ["price", "average_price", "last_price"].includes(key)) return v ? <span className="num">{num(v)}</span> : <span className="text-muted-foreground">—</span>;
  if (typeof v === "number") return <span className="num">{v}</span>;
  return String(v);
}

function BrokerBook({ connId, kind }: { connId: number; kind: "orders" | "trades" | "holdings" }) {
  const q = useQuery({
    queryKey: ["broker-book", connId, kind],
    queryFn: async () => {
      const r = await apiFetch(`/api/brokers/connections/${connId}/book/${kind}`);
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error((body as { detail?: string }).detail ?? `HTTP ${r.status}`);
      return body as Row[];
    },
    refetchInterval: kind === "holdings" ? 60_000 : 15_000,
    retry: 0,
  });
  if (q.isLoading) return <Skeleton className="h-32" />;
  if (q.isError) return <EmptyState title="Broker book unavailable" description={(q.error as Error).message} />;
  const rows = q.data ?? [];
  if (!rows.length) return <EmptyState title={`No ${kind} at the broker`} description="Includes orders placed outside AlgoDesk (broker app, other tools)." />;
  const cols = COLS[kind]!;
  return (
    <div className="overflow-x-auto">
      <Table>
        <THead>
          <TR>
            {cols.map(([k, l]) => (
              <TH key={k}>{l}</TH>
            ))}
          </TR>
        </THead>
        <TBody>
          {rows.map((r, i) => (
            <TR key={String(r.broker_order_id ?? r.broker_trade_id ?? r.symbol ?? i) + i}>
              {cols.map(([k]) => (
                <TD key={k} className="whitespace-nowrap text-xs">
                  {cell(k, r[k])}
                </TD>
              ))}
            </TR>
          ))}
        </TBody>
      </Table>
    </div>
  );
}

function Inner() {
  const params = useSearchParams();
  const router = useRouter();
  const conns = useBrokerConnections();
  const account = params.get("account") ?? "paper";
  const conn = account === "paper" ? undefined : conns.data?.find((c) => String(c.id) === account);
  const live = account !== "paper";
  const unlock = useLiveUnlock(live);
  const lock = async () => {
    await apiJson("/api/orders/live-lock", { method: "POST" });
    void unlock.refetch();
    toast.success("Live trading locked");
  };
  const options = [
    { value: "paper", label: "Paper account (simulated)" },
    ...(conns.data ?? []).map((c) => ({ value: String(c.id), label: `${c.label || c.display_name} · ${c.status === "connected" ? "live" : c.status.replace(/_/g, " ")}` })),
  ];
  const disconnected = live && conn && conn.status !== "connected";
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader
        icon={ArrowLeftRight}
        title="Trade"
        description="Place orders on paper or straight to your own broker account - every order passes your risk limits and kill switch."
        actions={
          <>
            <Select ariaLabel="Trading account" className="w-72" value={account} onValueChange={(v) => router.replace(`/trade?account=${v}`)} options={options} />
            {live && unlock.data?.unlocked && (
              <Button size="sm" variant="outline" onClick={() => void lock()}>
                <Lock /> Lock live
              </Button>
            )}
            <Button size="sm" variant="ghost" asChild>
              <Link href="/profile?tab=api">
                <Webhook /> Webhooks
              </Link>
            </Button>
          </>
        }
      />
      {conns.isLoading ? (
        <Skeleton className="h-64" />
      ) : live && !conn ? (
        <EmptyState icon={Link2} title="Account not found" description="It may have been disconnected." action={<Button size="sm" onClick={() => router.replace("/trade")}>Back to paper</Button>} />
      ) : (
        <div className="flex flex-col gap-3">
          {!live && (conns.data?.length ?? 0) === 0 && (
            <Card>
              <CardContent className="flex flex-wrap items-center gap-3 p-3 text-sm">
                <Link2 className="h-4 w-4 text-primary" />
                <span className="flex-1">Trading on paper. Connect your broker (Zerodha, Upstox, Angel One, Dhan, Fyers, Shoonya, 5paisa and 35+ more) to trade live.</span>
                <Button size="sm" asChild>
                  <Link href="/profile?tab=brokers">Connect broker</Link>
                </Button>
              </CardContent>
            </Card>
          )}
          {disconnected && (
            <Card className="border-warning/50">
              <CardContent className="flex flex-wrap items-center gap-3 p-3 text-sm">
                <KeyRound className="h-4 w-4 text-warning" />
                <span className="flex-1">
                  {conn.display_name} is <b>{conn.status.replace(/_/g, " ")}</b>. Log in for today&apos;s session before trading.
                </span>
                <Button size="sm" asChild>
                  <Link href="/profile?tab=brokers">Log in</Link>
                </Button>
              </CardContent>
            </Card>
          )}
          <div className="grid gap-3 lg:grid-cols-3">
            <div className="flex flex-col gap-3">
              <OrderTicket key={account} mode={live ? "live" : "paper"} connectionId={conn?.id} accountLabel={conn ? conn.label || conn.display_name : undefined} />
              {live && <Disclaimer kind="trading" />}
            </div>
            <div className="flex flex-col gap-3 lg:col-span-2">
              <FundsStrip mode={live ? "live" : "paper"} connectionId={conn?.id} />
              <Card>
                <CardHeader className="flex flex-row items-center justify-between space-y-0">
                  <CardTitle>Positions</CardTitle>
                  {live && <Badge variant="loss">real money</Badge>}
                </CardHeader>
                <CardContent>
                  <PositionsTable mode={live ? "live" : "paper"} connectionId={conn?.id} />
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle>Orders &amp; books</CardTitle>
                  <CardDescription>{live ? "AlgoDesk's order log plus the broker's own books (including orders placed elsewhere)." : "Today's paper orders."}</CardDescription>
                </CardHeader>
                <CardContent>
                  <Tabs defaultValue="algo">
                    <TabsList className="h-auto flex-wrap">
                      <TabsTrigger value="algo">Today&apos;s orders</TabsTrigger>
                      {live && conn && (
                        <>
                          <TabsTrigger value="orders">Broker order book</TabsTrigger>
                          <TabsTrigger value="trades">Trade book</TabsTrigger>
                          <TabsTrigger value="holdings">Holdings</TabsTrigger>
                        </>
                      )}
                    </TabsList>
                    <TabsContent value="algo">
                      <OrdersBlotter mode={live ? "live" : "paper"} />
                    </TabsContent>
                    {live && conn && (
                      <>
                        <TabsContent value="orders">
                          <BrokerBook connId={conn.id} kind="orders" />
                        </TabsContent>
                        <TabsContent value="trades">
                          <BrokerBook connId={conn.id} kind="trades" />
                        </TabsContent>
                        <TabsContent value="holdings">
                          <BrokerBook connId={conn.id} kind="holdings" />
                        </TabsContent>
                      </>
                    )}
                  </Tabs>
                  <p className="mt-2 flex items-center gap-1 text-2xs text-muted-foreground">
                    <RefreshCw className="h-3 w-3" /> Refreshes automatically every 15 s.
                  </p>
                </CardContent>
              </Card>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default function TradePage() {
  return (
    <React.Suspense>
      <Inner />
    </React.Suspense>
  );
}
