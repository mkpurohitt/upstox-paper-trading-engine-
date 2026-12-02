"use client";
import type { Schemas } from "@algo/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  CheckCircle2,
  Copy,
  Database,
  ExternalLink,
  KeyRound,
  Link2,
  Plus,
  RefreshCw,
  Search,
  Send,
  Star,
  Stethoscope,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";
import { EmptyState } from "@/components/common";
import { Field } from "@/components/dashboard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/misc";
import { api, apiJson, unwrap } from "@/lib/api";
import { compactInr, timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";

type Conn = Schemas["ConnectionOut"];
type CatalogItem = Schemas["BrokerCatalogItem"];

export const AUTH_LABEL: Record<string, string> = {
  oauth: "Browser login",
  totp: "TOTP auto-login",
  token: "Paste token",
  api_key: "One-click",
  otp: "SMS / e-mail OTP",
  none: "No login",
};

const AUTH_HELP: Record<string, string> = {
  oauth: "You sign in on the broker's own page and are sent straight back here.",
  totp: "Logs in with a fresh authenticator code - store the TOTP secret for hands-free daily login.",
  token: "Paste the access token generated in the broker's portal (usually valid for one trading day).",
  api_key: "Your stored key and secret are exchanged for a session in one click.",
  otp: "The broker sends you a one-time password; type it to finish logging in.",
};

export function useBrokerCatalog() {
  return useQuery({ queryKey: ["broker-catalog"], queryFn: () => unwrap(api.GET("/api/brokers/catalog")), staleTime: 3600_000 });
}

export function useBrokerConnections() {
  return useQuery({ queryKey: ["broker-connections"], queryFn: () => unwrap(api.GET("/api/brokers/connections")) });
}

function initials(name: string) {
  return name
    .replace(/\(.*\)/, "")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0])
    .join("")
    .toUpperCase();
}

function copy(text: string, what = "Copied") {
  void navigator.clipboard?.writeText(text).then(
    () => toast.success(what),
    () => toast.error("Clipboard unavailable - select and copy manually"),
  );
}

/* --------------------------------------------------------------------------- picker */
function BrokerPicker({ onPick }: { onPick: (b: CatalogItem) => void }) {
  const cat = useBrokerCatalog();
  const [q, setQ] = React.useState("");
  const [family, setFamily] = React.useState("all");
  const all = cat.data ?? [];
  const families: string[] = ["all", "direct", ...Array.from(new Set(all.map((b) => b.family ?? "").filter(Boolean)))];
  const shown = all
    .filter((b) => (family === "all" ? true : family === "direct" ? !b.family : b.family === family))
    .filter((b) => `${b.display_name} ${b.name} ${b.family}`.toLowerCase().includes(q.toLowerCase().trim()))
    .sort((a, b) => Number(a.generic) - Number(b.generic) || a.display_name.localeCompare(b.display_name));
  return (
    <div className="flex flex-col gap-3">
      <div className="relative">
        <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
        <Input autoFocus className="pl-8" placeholder={`Search ${all.length} brokers…`} value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search brokers" />
      </div>
      <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Broker platform">
        {families.map((f) => (
          <button
            key={f}
            role="radio"
            aria-checked={family === f}
            onClick={() => setFamily(f)}
            className={cn("rounded-full border px-2.5 py-0.5 text-2xs transition-colors", family === f ? "border-primary bg-primary/10 text-primary" : "text-muted-foreground hover:bg-accent")}
          >
            {f === "all" ? "All" : f === "direct" ? "Broker's own API" : f}
          </button>
        ))}
      </div>
      {cat.isLoading ? (
        <Skeleton className="h-64" />
      ) : shown.length === 0 ? (
        <EmptyState icon={Search} title="No broker matches" description="Brokers on Symphony XTS or Noren OMS that are not listed can use the generic XTS / Noren entries." />
      ) : (
        <div className="grid max-h-[52vh] grid-cols-1 gap-2 overflow-y-auto pr-1 sm:grid-cols-2">
          {shown.map((b) => (
            <button key={b.name} onClick={() => onPick(b)} className="flex items-start gap-2.5 rounded-lg border p-2.5 text-left transition-colors hover:border-primary/60 hover:bg-accent/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-primary/10 text-2xs font-bold text-primary">{initials(b.display_name)}</span>
              <span className="min-w-0">
                <span className="block truncate text-sm font-medium">{b.display_name}</span>
                <span className="mt-0.5 flex flex-wrap gap-1">
                  <Badge variant="outline" className="px-1.5 py-0 text-[10px]">{AUTH_LABEL[b.auth_type] ?? b.auth_type}</Badge>
                  {b.sandbox && <Badge variant="info" className="px-1.5 py-0 text-[10px]">sandbox</Badge>}
                  {b.generic && <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">any {(b.family ?? "").split(" ")[0]} broker</Badge>}
                  {b.exchanges?.includes("MCX") && <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">MCX</Badge>}
                </span>
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/* --------------------------------------------------------------------------- wizard */
function ConnectWizard({ open, onOpenChange, onCreated }: { open: boolean; onOpenChange: (o: boolean) => void; onCreated: (c: Conn) => void }) {
  const qc = useQueryClient();
  const [spec, setSpec] = React.useState<CatalogItem | null>(null);
  const [creds, setCreds] = React.useState<Record<string, string>>({});
  const [label, setLabel] = React.useState("");
  React.useEffect(() => {
    if (!open) {
      setSpec(null);
      setCreds({});
      setLabel("");
    }
  }, [open]);
  const missing = spec ? spec.credential_fields.filter((f) => f.required && !(creds[f.name] ?? "").trim()).map((f) => f.label) : [];
  const add = useMutation({
    mutationFn: () => unwrap(api.POST("/api/brokers/connections", { body: { broker: spec!.name, label: label || spec!.display_name, credentials: creds } })),
    onSuccess: (c) => {
      toast.success("Credentials saved (encrypted). Now log in to start the session.");
      void qc.invalidateQueries({ queryKey: ["broker-connections"] });
      onOpenChange(false);
      onCreated(c);
    },
    onError: (e: Error) => toast.error(e.message),
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            {spec && (
              <Button size="icon-sm" variant="ghost" aria-label="Back to broker list" onClick={() => setSpec(null)}>
                <ArrowLeft />
              </Button>
            )}
            {spec ? `Connect ${spec.display_name}` : "Connect a broker account"}
          </DialogTitle>
          <DialogDescription>
            {spec ? AUTH_HELP[spec.auth_type] : "Pick your broker. Credentials are encrypted with AES-256-GCM, bound to your account, and never shown again."}
          </DialogDescription>
        </DialogHeader>
        {!spec ? (
          <BrokerPicker onPick={setSpec} />
        ) : (
          <div className="flex max-h-[60vh] flex-col gap-3 overflow-y-auto pr-1">
            <ol className="flex flex-col gap-1.5 rounded-lg border bg-muted/30 p-3 text-xs">
              {(spec.setup_steps ?? []).map((s, i) => (
                <li key={i} className="flex gap-2">
                  <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-primary/15 text-[10px] font-semibold text-primary">{i + 1}</span>
                  <span>{s}</span>
                </li>
              ))}
            </ol>
            {spec.redirect_uri && (
              <Field label="Redirect URL to register in your broker app">
                <div className="flex gap-1.5">
                  <Input readOnly value={spec.redirect_uri} className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
                  <Button size="icon" variant="outline" aria-label="Copy redirect URL" onClick={() => copy(spec.redirect_uri ?? "", "Redirect URL copied")}>
                    <Copy />
                  </Button>
                </div>
              </Field>
            )}
            <Field label="Label (optional)">
              <Input value={label} placeholder={spec.display_name} onChange={(e) => setLabel(e.target.value)} maxLength={64} />
            </Field>
            {spec.credential_fields.map((f) => (
              <Field key={f.name} label={`${f.label}${f.required ? "" : " (optional)"}`}>
                <Input
                  type={f.secret ? "password" : "text"}
                  autoComplete="off"
                  spellCheck={false}
                  value={creds[f.name] ?? ""}
                  onChange={(e) => setCreds({ ...creds, [f.name]: e.target.value })}
                />
                {f.help && <p className="mt-1 text-2xs text-muted-foreground">{f.help}</p>}
              </Field>
            ))}
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-2xs text-muted-foreground">
              <a className="flex items-center gap-1 text-primary hover:underline" href={spec.docs_url} target="_blank" rel="noreferrer">
                <ExternalLink className="h-3 w-3" /> {spec.display_name} API docs
              </a>
              <span>Exchanges: {(spec.exchanges ?? []).join(", ") || "—"}</span>
              {spec.requires_master && <span>Downloads the broker&apos;s instrument list daily</span>}
            </div>
          </div>
        )}
        {spec && (
          <DialogFooter>
            <Button variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button disabled={missing.length > 0} title={missing.length ? `Missing: ${missing.join(", ")}` : undefined} loading={add.isPending} onClick={() => add.mutate()}>
              Save &amp; continue
            </Button>
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  );
}

/* --------------------------------------------------------------------------- login */
function LoginDialog({ conn, onClose }: { conn: Conn | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [code, setCode] = React.useState("");
  const [token, setToken] = React.useState("");
  const [otpSent, setOtpSent] = React.useState(false);
  React.useEffect(() => {
    setCode("");
    setToken("");
    setOtpSent(false);
  }, [conn?.id]);
  const otp = conn?.otp_login || conn?.auth_type === "otp";
  const sendOtp = useMutation({
    mutationFn: () => unwrap(api.POST("/api/brokers/connections/{conn_id}/otp", { params: { path: { conn_id: conn!.id } } })),
    onSuccess: (r) => {
      setOtpSent(true);
      toast.success(r.message);
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const m = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/brokers/connections/{conn_id}/login", {
          params: { path: { conn_id: conn!.id } },
          body: { totp: !otp && code ? code : null, otp: otp && code ? code : null, access_token: token || null },
        }),
      ),
    onSuccess: () => {
      toast.success(`${conn?.display_name} connected`);
      void qc.invalidateQueries({ queryKey: ["broker-connections"] });
      onClose();
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const kind = conn?.auth_type ?? "";
  return (
    <Dialog open={!!conn} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Log in to {conn?.display_name}</DialogTitle>
          <DialogDescription>{AUTH_HELP[otp ? "otp" : kind]}</DialogDescription>
        </DialogHeader>
        {otp ? (
          <div className="flex flex-col gap-2">
            <Button variant="outline" loading={sendOtp.isPending} onClick={() => sendOtp.mutate()}>
              <Send /> {otpSent ? "Resend OTP" : "Send OTP"}
            </Button>
            <Field label="OTP">
              <Input inputMode="numeric" autoComplete="one-time-code" disabled={!otpSent} value={code} onChange={(e) => setCode(e.target.value.trim())} placeholder="Enter the OTP you received" />
            </Field>
          </div>
        ) : kind === "totp" ? (
          <Field label="Authenticator code (leave blank if you stored the TOTP secret)">
            <Input inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value.trim())} placeholder="123456" />
          </Field>
        ) : kind === "token" ? (
          <Field label="Access token (leave blank to use the stored one)">
            <Input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value.trim())} placeholder="Paste today's token" />
          </Field>
        ) : (
          <p className="text-sm text-muted-foreground">One click: your stored credentials are exchanged for today&apos;s session.</p>
        )}
        <DialogFooter>
          <Button loading={m.isPending} disabled={otp && !code} onClick={() => m.mutate()}>
            <KeyRound /> Log in
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/* --------------------------------------------------------------------------- tools */
function ConnectionTools({ conn }: { conn: Conn }) {
  const qc = useQueryClient();
  const [q, setQ] = React.useState("");
  const master = useQuery({
    queryKey: ["broker-master", conn.id],
    queryFn: () => unwrap(api.GET("/api/brokers/connections/{conn_id}/master", { params: { path: { conn_id: conn.id } } })),
    enabled: conn.has_master,
  });
  const search = useQuery({
    queryKey: ["broker-instruments", conn.id, q],
    queryFn: () => unwrap(api.GET("/api/brokers/connections/{conn_id}/instruments", { params: { path: { conn_id: conn.id }, query: { q, limit: 8 } } })),
    enabled: conn.has_master && q.trim().length >= 2,
  });
  const refresh = useMutation({
    mutationFn: () => unwrap(api.POST("/api/brokers/connections/{conn_id}/master/refresh", { params: { path: { conn_id: conn.id } } })),
    onSuccess: (s) => {
      toast.success(`${(s.rows ?? 0).toLocaleString("en-IN")} instruments loaded`);
      void qc.invalidateQueries({ queryKey: ["broker-master", conn.id] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const test = useMutation({
    mutationFn: () => unwrap(api.POST("/api/brokers/connections/{conn_id}/test", { params: { path: { conn_id: conn.id } } })),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ["broker-connections"] });
      if (r.ok) toast.success(`Connection OK · available ${compactInr(Number((r.funds as { available?: number } | null)?.available ?? 0))}`);
      else toast.error(`Connection failed: ${r.error}`);
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const st = master.data;
  return (
    <div className="mt-2 grid w-full gap-3 rounded-md border bg-muted/20 p-3 sm:grid-cols-2">
      <div className="flex flex-col gap-2">
        <div className="text-xs font-medium">Health check</div>
        <p className="text-2xs text-muted-foreground">Fetches your profile and funds from the broker - nothing is traded.</p>
        <div className="flex flex-wrap gap-2">
          <Button size="xs" variant="outline" loading={test.isPending} onClick={() => test.mutate()}>
            <Stethoscope /> Test connection
          </Button>
          <Button size="xs" variant="outline" asChild>
            <Link href={`/trade?account=${conn.id}`}>Open trading desk</Link>
          </Button>
        </div>
      </div>
      <div className="flex flex-col gap-2">
        <div className="flex items-center gap-1.5 text-xs font-medium">
          <Database className="h-3.5 w-3.5" /> Instrument master
        </div>
        {!conn.has_master ? (
          <p className="text-2xs text-muted-foreground">Not needed: this broker accepts exchange trading symbols directly.</p>
        ) : master.isLoading ? (
          <Skeleton className="h-8" />
        ) : (
          <>
            <p className="text-2xs text-muted-foreground">
              {st?.rows ? `${st.rows.toLocaleString("en-IN")} instruments · ${st.updated_at ? `updated ${timeAgo(st.updated_at)}` : ""}` : "Not downloaded yet - it downloads after login and every morning."}
              {st?.error ? <span className="block text-loss">Last error: {st.error}</span> : null}
            </p>
            <div className="flex gap-2">
              <Button size="xs" variant="outline" loading={refresh.isPending} onClick={() => refresh.mutate()}>
                <RefreshCw /> {st?.rows ? "Refresh" : "Download now"}
              </Button>
              <Input className="h-7 text-xs" placeholder="Look up e.g. NIFTY 26000 CE" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search broker instruments" />
            </div>
            {search.data && search.data.length > 0 && (
              <ul className="max-h-40 overflow-y-auto rounded border bg-background text-2xs">
                {search.data.map((r) => (
                  <li key={`${r.symbol}-${r.token}`} className="flex justify-between gap-2 border-b px-2 py-1 last:border-0">
                    <span className="font-mono">{r.symbol}</span>
                    <span className="truncate text-muted-foreground">
                      {r.brsymbol} · {r.token} · lot {r.lot_size}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>
    </div>
  );
}

/* --------------------------------------------------------------------------- list */
export function BrokerConnections() {
  const qc = useQueryClient();
  const params = useSearchParams();
  const cat = useBrokerCatalog();
  const [adding, setAdding] = React.useState(false);
  const [loginFor, setLoginFor] = React.useState<Conn | null>(null);
  const [open, setOpen] = React.useState<number | null>(null);
  const q = useBrokerConnections();
  React.useEffect(() => {
    const ok = params.get("connected");
    const err = params.get("error");
    if (ok) toast.success(`${ok} connected`);
    if (err) toast.error(`Broker login failed (${err.replace(/_/g, " ")})`);
  }, [params]);
  const del = useMutation({
    mutationFn: (id: number) => unwrap(api.DELETE("/api/brokers/connections/{conn_id}", { params: { path: { conn_id: id } } })),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["broker-connections"] });
      void qc.invalidateQueries({ queryKey: ["api-keys"] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const def = useMutation({
    mutationFn: (id: number) => unwrap(api.POST("/api/brokers/connections/{conn_id}/default", { params: { path: { conn_id: id } } })),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["broker-connections"] }),
  });
  const connect = async (c: Conn) => {
    if (c.auth_type !== "oauth") return setLoginFor(c);
    try {
      const { url } = await apiJson<{ url: string }>(`/api/brokers/connections/${c.id}/oauth-url`);
      window.location.href = url;
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  const rows = q.data ?? [];
  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between space-y-0">
        <div>
          <CardTitle>Connected brokers</CardTitle>
          <CardDescription className="mt-1">
            {cat.data ? `${cat.data.length} Indian brokers supported` : "Indian brokers"} - direct APIs, Symphony XTS and Noren OMS platforms. Paper trading needs no broker.
          </CardDescription>
        </div>
        <Button size="sm" onClick={() => setAdding(true)}>
          <Plus /> Add broker
        </Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {q.isLoading ? (
          <Skeleton className="h-20" />
        ) : rows.length === 0 ? (
          <EmptyState
            icon={Link2}
            title="No brokers connected"
            description="Connect your own broker account to place live orders, run live strategies and receive webhooks from TradingView or Python."
            action={
              <Button size="sm" onClick={() => setAdding(true)}>
                <Plus /> Connect a broker
              </Button>
            }
          />
        ) : (
          rows.map((c) => {
            const expSoon = c.token_expires_at && new Date(c.token_expires_at).getTime() - Date.now() < 3 * 3600_000;
            return (
              <div key={c.id} className="flex flex-wrap items-center gap-3 rounded-lg border p-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-md bg-primary/10 text-xs font-bold uppercase text-primary">{initials(c.display_name)}</div>
                <div className="min-w-0">
                  <div className="flex items-center gap-2 text-sm font-medium">
                    {c.label || c.display_name}
                    {c.is_default && (
                      <Badge variant="default">
                        <Star className="h-3 w-3" /> default
                      </Badge>
                    )}
                  </div>
                  <div className="text-2xs text-muted-foreground">
                    {c.label && c.label !== c.display_name ? `${c.display_name} · ` : ""}
                    {c.client_id || "—"} · {AUTH_LABEL[c.otp_login ? "otp" : c.auth_type] ?? c.auth_type} · added {timeAgo(c.created_at)}
                  </div>
                </div>
                <div className="ml-auto flex flex-wrap items-center gap-2">
                  {c.status === "connected" ? (
                    <Badge variant={expSoon ? "warning" : "profit"} className="gap-1">
                      {expSoon ? <TriangleAlert className="h-3 w-3" /> : <CheckCircle2 className="h-3 w-3" />}
                      {expSoon ? `expires ${timeAgo(c.token_expires_at!).replace(" ago", "")}` : "connected"}
                    </Badge>
                  ) : (
                    <Badge variant={c.status === "error" || c.status === "expired" ? "loss" : "secondary"} title={c.status_message ?? undefined}>
                      {c.status.replace(/_/g, " ")}
                    </Badge>
                  )}
                  <Button size="sm" variant="outline" onClick={() => connect(c)}>
                    <KeyRound /> {c.status === "connected" ? "Re-login" : "Log in"}
                  </Button>
                  <Button size="sm" variant="ghost" aria-expanded={open === c.id} onClick={() => setOpen(open === c.id ? null : c.id)}>
                    Tools
                  </Button>
                  {!c.is_default && (
                    <Button size="sm" variant="ghost" onClick={() => def.mutate(c.id)}>
                      Make default
                    </Button>
                  )}
                  <Button
                    size="icon-sm"
                    variant="ghost"
                    aria-label={`Disconnect ${c.display_name}`}
                    className="text-muted-foreground hover:text-loss"
                    onClick={() => confirm(`Disconnect ${c.display_name}? Its credentials are erased and API keys pinned to it are revoked.`) && del.mutate(c.id)}
                  >
                    <Trash2 />
                  </Button>
                </div>
                {c.status_message && c.status !== "connected" && <p className="w-full text-2xs text-loss">{c.status_message}</p>}
                {open === c.id && <ConnectionTools conn={c} />}
              </div>
            );
          })
        )}
        <p className="text-2xs text-muted-foreground">
          Indian broker sessions expire daily (~03:30–06:00 IST); log in each trading day. SEBI&apos;s retail-algo rules require API orders to come from a static IP registered with your broker - register this server&apos;s egress IP in your broker&apos;s API settings.
        </p>
      </CardContent>
      <ConnectWizard open={adding} onOpenChange={setAdding} onCreated={(c) => void connect(c)} />
      <LoginDialog conn={loginFor} onClose={() => setLoginFor(null)} />
    </Card>
  );
}
