"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, KeyRound, Plus, ShieldAlert, Trash2, Webhook } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { toast } from "sonner";
import { EmptyState } from "@/components/common";
import { Field } from "@/components/dashboard";
import { useBrokerConnections } from "@/components/profile/broker-connections";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton, Switch } from "@/components/ui/misc";
import { Select } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, unwrap } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { timeAgo } from "@/lib/format";

function copy(text: string, what = "Copied") {
  void navigator.clipboard?.writeText(text).then(
    () => toast.success(what),
    () => toast.error("Clipboard unavailable - select and copy manually"),
  );
}

function CodeBlock({ code, label }: { code: string; label: string }) {
  return (
    <div className="relative">
      <pre className="max-h-64 overflow-auto rounded-md border bg-muted/40 p-3 pr-10 font-mono text-[11px] leading-relaxed">{code}</pre>
      <Button size="icon-sm" variant="ghost" className="absolute right-1 top-1" aria-label={`Copy ${label}`} onClick={() => copy(code, `${label} copied`)}>
        <Copy />
      </Button>
    </div>
  );
}

function CreateKeyDialog({ open, onOpenChange, onCreated }: { open: boolean; onOpenChange: (o: boolean) => void; onCreated: (key: string) => void }) {
  const qc = useQueryClient();
  const user = useAuth((s) => s.user);
  const conns = useBrokerConnections();
  const [name, setName] = React.useState("");
  const [mode, setMode] = React.useState<"paper" | "live">("paper");
  const [conn, setConn] = React.useState<string | undefined>(undefined);
  const [approval, setApproval] = React.useState(false);
  const [ips, setIps] = React.useState("");
  const [code, setCode] = React.useState("");
  React.useEffect(() => {
    if (!open) {
      setName("");
      setMode("paper");
      setConn(undefined);
      setApproval(false);
      setIps("");
      setCode("");
    }
  }, [open]);
  const m = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/account/api-keys", {
          body: {
            name,
            mode,
            connection_id: mode === "live" && conn ? Number(conn) : null,
            require_approval: approval,
            allowed_ips: ips.split(/[\s,]+/).filter(Boolean),
            totp_code: mode === "live" ? code : null,
          },
        }),
      ),
    onSuccess: (k) => {
      void qc.invalidateQueries({ queryKey: ["api-keys"] });
      onOpenChange(false);
      onCreated(k.key ?? "");
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const live = mode === "live";
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>New API key</DialogTitle>
          <DialogDescription>For TradingView alerts, Chartink, Amibroker, Excel or your own Python. The key is shown once.</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          <Field label="Name">
            <Input value={name} maxLength={64} placeholder="e.g. TradingView breakout alerts" onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Orders go to">
            <Select
              value={mode}
              onValueChange={(v) => setMode(v as "paper" | "live")}
              options={[
                { value: "paper", label: "Paper trading (simulated, safe to test)" },
                { value: "live", label: "Live broker account (real money)" },
              ]}
            />
          </Field>
          {live && (
            <>
              <Field label="Broker account">
                <Select
                  value={conn}
                  onValueChange={setConn}
                  placeholder={conns.data?.length ? "Default broker account" : "Connect a broker first"}
                  options={(conns.data ?? []).map((c) => ({ value: String(c.id), label: `${c.label || c.display_name}${c.is_default ? " (default)" : ""}` }))}
                />
              </Field>
              {!user?.totp_enabled ? (
                <p className="flex items-start gap-1.5 rounded-md border border-warning/40 bg-warning/10 p-2 text-2xs">
                  <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-warning" /> Live keys need two-factor authentication. Turn it on under Profile → Security first.
                </p>
              ) : (
                <Field label="Authenticator code (confirms it's you)">
                  <Input inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value.trim())} placeholder="123456" />
                </Field>
              )}
            </>
          )}
          <label className="flex items-start justify-between gap-3 rounded-md border p-2.5">
            <span>
              <span className="block text-sm font-medium">Ask me before each order</span>
              <span className="block text-2xs text-muted-foreground">Orders wait in the Action centre for one-click approval (semi-automatic).</span>
            </span>
            <Switch checked={approval} onCheckedChange={setApproval} aria-label="Require approval" />
          </label>
          <Field label="Allowed source IPs (optional, comma separated)">
            <Input value={ips} placeholder="e.g. 52.89.214.238, 34.212.75.30" onChange={(e) => setIps(e.target.value)} />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button loading={m.isPending} disabled={live && (!user?.totp_enabled || code.length < 6)} variant={live ? "loss" : "default"} onClick={() => m.mutate()}>
            Create {live ? "live" : "paper"} key
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Integration({ apiKey }: { apiKey: string }) {
  const base = typeof window === "undefined" ? "" : `${window.location.origin}/api/v1`;
  const key = apiKey || "YOUR_API_KEY";
  const tv = JSON.stringify(
    { apikey: key, strategy: "TV {{ticker}}", exchange: "NSE", symbol: "{{ticker}}", action: "{{strategy.order.action}}", quantity: "{{strategy.order.contracts}}", pricetype: "MARKET", product: "MIS" },
    null,
    2,
  );
  const smart = JSON.stringify(
    { apikey: key, strategy: "TV position sync", exchange: "NSE", symbol: "{{ticker}}", action: "{{strategy.order.action}}", quantity: "0", position_size: "{{strategy.position_size}}", product: "MIS" },
    null,
    2,
  );
  const curl = `curl -X POST ${base}/placeorder \\\n  -H "Content-Type: application/json" \\\n  -d '{"apikey":"${key}","strategy":"test","exchange":"NSE","symbol":"SBIN","action":"BUY","quantity":1,"pricetype":"MARKET","product":"MIS"}'`;
  const py = `import requests\n\nBASE = "${base}"\nKEY = "${key}"\n\ndef order(symbol, action, qty, exchange="NSE", product="MIS"):\n    r = requests.post(f"{BASE}/placeorder", json={\n        "apikey": KEY, "strategy": "python", "exchange": exchange, "symbol": symbol,\n        "action": action, "quantity": qty, "pricetype": "MARKET", "product": product,\n    }, timeout=10)\n    return r.json()   # {"status": "success", "orderid": "..."}\n\nprint(order("SBIN", "BUY", 1))\nprint(requests.post(f"{BASE}/positionbook", json={"apikey": KEY}).json())`;
  return (
    <Tabs defaultValue="tv">
      <TabsList className="h-auto flex-wrap">
        <TabsTrigger value="tv">TradingView</TabsTrigger>
        <TabsTrigger value="smart">Position sync</TabsTrigger>
        <TabsTrigger value="curl">cURL</TabsTrigger>
        <TabsTrigger value="py">Python</TabsTrigger>
        <TabsTrigger value="ref">Endpoints</TabsTrigger>
      </TabsList>
      <TabsContent value="tv" className="flex flex-col gap-2">
        <p className="text-2xs text-muted-foreground">
          Alert → Notifications → Webhook URL: <code className="rounded bg-muted px-1">{base}/placeorder</code>. Paste this as the alert message:
        </p>
        <CodeBlock code={tv} label="Alert message" />
      </TabsContent>
      <TabsContent value="smart" className="flex flex-col gap-2">
        <p className="text-2xs text-muted-foreground">
          Webhook URL <code className="rounded bg-muted px-1">{base}/placesmartorder</code> - trades only the difference to the target position, so a missed alert cannot leave you double-long.
        </p>
        <CodeBlock code={smart} label="Alert message" />
      </TabsContent>
      <TabsContent value="curl">
        <CodeBlock code={curl} label="cURL" />
      </TabsContent>
      <TabsContent value="py">
        <CodeBlock code={py} label="Python" />
      </TabsContent>
      <TabsContent value="ref">
        <ul className="grid gap-1 text-2xs sm:grid-cols-2">
          {[
            ["placeorder", "market / limit / SL / SL-M order"],
            ["placesmartorder", "trade to a target position_size"],
            ["basketorder", "several legs, BUY legs first"],
            ["splitorder", "slice quantity into splitsize orders"],
            ["modifyorder", "change price / qty / trigger"],
            ["cancelorder · cancelallorder", "cancel one or all open orders"],
            ["closeposition", "square off every open position"],
            ["orderstatus · openposition", "one order · one symbol's net qty"],
            ["orderbook · tradebook · positionbook", "books"],
            ["holdings · funds · ping", "account and connectivity"],
          ].map(([e, d]) => (
            <li key={e} className="rounded border px-2 py-1">
              <code className="text-primary">POST /api/v1/{e}</code>
              <span className="block text-muted-foreground">{d}</span>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-2xs text-muted-foreground">
          Bodies follow the widely used OpenAlgo field names (apikey, strategy, exchange, symbol, action, quantity, pricetype, product, price, trigger_price), so existing scripts work after changing the URL. The key may also be sent as an <code>X-API-Key</code> header.
        </p>
      </TabsContent>
    </Tabs>
  );
}

export function ApiKeysCard() {
  const qc = useQueryClient();
  const [creating, setCreating] = React.useState(false);
  const [fresh, setFresh] = React.useState<string | null>(null);
  const keys = useQuery({ queryKey: ["api-keys"], queryFn: () => unwrap(api.GET("/api/account/api-keys")) });
  const conns = useBrokerConnections();
  const revoke = useMutation({
    mutationFn: (id: number) => unwrap(api.DELETE("/api/account/api-keys/{key_id}", { params: { path: { key_id: id } } })),
    onSuccess: () => {
      toast.success("Key revoked - requests using it now fail");
      void qc.invalidateQueries({ queryKey: ["api-keys"] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const rows = keys.data ?? [];
  const active = rows.filter((k) => !k.revoked_at);
  const connName = (id: number | null | undefined) => {
    const c = conns.data?.find((x) => x.id === id);
    return c ? c.label || c.display_name : "default broker";
  };
  return (
    <div className="flex flex-col gap-3">
      <Card>
        <CardHeader className="flex flex-row items-start justify-between space-y-0">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Webhook className="h-4 w-4 text-primary" /> API keys &amp; webhooks
            </CardTitle>
            <CardDescription className="mt-1">
              Send orders from TradingView, Chartink, Amibroker, Excel or Python. Every order still passes your risk limits, kill switch and audit log.
            </CardDescription>
          </div>
          <Button size="sm" onClick={() => setCreating(true)}>
            <Plus /> New key
          </Button>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          {fresh && (
            <div className="flex flex-col gap-2 rounded-lg border border-primary/50 bg-primary/5 p-3">
              <div className="text-sm font-medium">Copy your key now - it will not be shown again</div>
              <div className="flex gap-1.5">
                <Input readOnly value={fresh} className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
                <Button size="icon" variant="outline" aria-label="Copy API key" onClick={() => copy(fresh, "API key copied")}>
                  <Copy />
                </Button>
              </div>
              <Button size="xs" variant="ghost" className="self-end" onClick={() => setFresh(null)}>
                I&apos;ve stored it
              </Button>
            </div>
          )}
          {keys.isLoading ? (
            <Skeleton className="h-16" />
          ) : active.length === 0 ? (
            <EmptyState icon={KeyRound} title="No API keys" description="Create a paper key first to test your alerts safely." />
          ) : (
            active.map((k) => (
              <div key={k.id} className="flex flex-wrap items-center gap-3 rounded-lg border p-3">
                <KeyRound className="h-4 w-4 text-muted-foreground" />
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
                    {k.name}
                    <Badge variant={k.mode === "live" ? "loss" : "info"}>{k.mode === "live" ? `live · ${connName(k.connection_id)}` : "paper"}</Badge>
                    {k.require_approval && <Badge variant="warning">approval</Badge>}
                    {k.allowed_ips.length > 0 && <Badge variant="secondary">{k.allowed_ips.length} IP{k.allowed_ips.length > 1 ? "s" : ""}</Badge>}
                  </div>
                  <div className="font-mono text-2xs text-muted-foreground">
                    {k.prefix}… · created {timeAgo(k.created_at)} · {k.last_used_at ? `last used ${timeAgo(k.last_used_at)}` : "never used"}
                  </div>
                </div>
                <Button
                  size="icon-sm"
                  variant="ghost"
                  className="ml-auto text-muted-foreground hover:text-loss"
                  aria-label={`Revoke ${k.name}`}
                  onClick={() => confirm(`Revoke "${k.name}"? Alerts using it will stop working.`) && revoke.mutate(k.id)}
                >
                  <Trash2 />
                </Button>
              </div>
            ))
          )}
          <p className="text-2xs text-muted-foreground">
            Orders from keys that ask for approval wait in the <Link href="/action-center" className="text-primary hover:underline">Action centre</Link>. Up to 10 active keys.
          </p>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Connect your tools</CardTitle>
          <CardDescription>Copy-paste templates. {fresh ? "They include your new key." : "Replace YOUR_API_KEY with a key from above."}</CardDescription>
        </CardHeader>
        <CardContent>
          <Integration apiKey={fresh ?? ""} />
        </CardContent>
      </Card>
      <CreateKeyDialog open={creating} onOpenChange={setCreating} onCreated={setFresh} />
    </div>
  );
}
