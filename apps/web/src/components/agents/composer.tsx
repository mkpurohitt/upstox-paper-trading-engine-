"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, ChevronDown, Lightbulb } from "lucide-react";
import { useRouter } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/misc";
import { Select } from "@/components/ui/select";
import { api, unwrap } from "@/lib/api";
import { cn } from "@/lib/utils";

const MIN = 12;

export function AgentComposer() {
  const router = useRouter();
  const qc = useQueryClient();
  const examples = useQuery({ queryKey: ["agent-examples"], queryFn: () => unwrap(api.GET("/api/agents/examples")), staleTime: Infinity });
  const [thesis, setThesis] = React.useState("");
  const [name, setName] = React.useState("");
  const [open, setOpen] = React.useState(false);
  const [capital, setCapital] = React.useState("500000");
  const [maxLoss, setMaxLoss] = React.useState("");
  const [days, setDays] = React.useState("30");
  const [mode, setMode] = React.useState<"paper" | "notify">("paper");
  const [autoPause, setAutoPause] = React.useState(true);

  const create = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/agents", {
          body: {
            thesis: thesis.trim(),
            name: name.trim() || null,
            mandate: {
              capital: Number(capital) || 500000,
              max_loss: maxLoss ? Number(maxLoss) : null,
              days: Math.max(1, Math.min(365, Number(days) || 30)),
              mode,
              auto_pause: autoPause,
              square_off_on_stop: true,
            },
          },
        }),
      ),
    onSuccess: (a) => {
      toast.success("Agent created — researching and validating your thesis");
      void qc.invalidateQueries({ queryKey: ["agents"] });
      router.push(`/agents/${a.id}`);
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const tooShort = thesis.trim().length < MIN;
  const capNum = Number(capital);
  const capBad = !Number.isFinite(capNum) || capNum < 10000;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Bot className="h-4 w-4 text-primary" /> New agent
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (!tooShort && !capBad) create.mutate();
          }}
        >
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="thesis">Your thesis</Label>
            <Textarea
              id="thesis"
              value={thesis}
              onChange={(e) => setThesis(e.target.value)}
              rows={3}
              maxLength={2000}
              placeholder="e.g. HDFC Bank will outperform over the next few weeks as credit growth picks up. I'm wrong if it closes below 900."
              aria-describedby="thesis-help"
            />
            <p id="thesis-help" className="text-2xs text-muted-foreground">
              Say what you expect, on what, over what horizon — and what would prove you wrong. The agent researches it, drafts rules, backtests them and
              paper-trades only after you launch it.
            </p>
          </div>
          {(examples.data ?? []).length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5" aria-label="Example theses">
              <Lightbulb className="h-3.5 w-3.5 text-warning" aria-hidden />
              {(examples.data ?? []).map((ex) => (
                <button
                  key={ex.title}
                  type="button"
                  className="rounded-full border px-2 py-0.5 text-2xs text-muted-foreground transition-colors hover:border-primary hover:text-foreground"
                  title={ex.thesis}
                  onClick={() => setThesis(ex.thesis)}
                >
                  {ex.title} <span className="opacity-60">· {ex.style}</span>
                </button>
              ))}
            </div>
          )}
          <button type="button" className="flex w-fit items-center gap-1 text-xs text-muted-foreground hover:text-foreground" onClick={() => setOpen(!open)} aria-expanded={open}>
            Mandate: ₹{(capNum || 0).toLocaleString("en-IN")} · {days} days · {mode}
            <ChevronDown className={cn("h-3.5 w-3.5 transition-transform", open && "rotate-180")} />
          </button>
          {open && (
            <div className="grid gap-3 rounded-md border p-3 sm:grid-cols-3">
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="agent-name">Name (optional)</Label>
                <Input id="agent-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder="Auto from thesis" />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="agent-capital">Capital (₹)</Label>
                <Input id="agent-capital" type="number" min={10000} step={10000} value={capital} onChange={(e) => setCapital(e.target.value)} aria-invalid={capBad} />
                {capBad && <span className="text-2xs text-loss">At least ₹10,000</span>}
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="agent-loss">Loss budget (₹)</Label>
                <Input id="agent-loss" type="number" min={1} step="any" value={maxLoss} onChange={(e) => setMaxLoss(e.target.value)} placeholder={`${Math.round((capNum || 0) * 0.05).toLocaleString("en-IN")} (5%)`} />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="agent-days">Term (days)</Label>
                <Input id="agent-days" type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label>Mode</Label>
                <Select
                  ariaLabel="Mode"
                  value={mode}
                  onValueChange={(v) => setMode(v as "paper" | "notify")}
                  options={[
                    { value: "paper", label: "Paper trading" },
                    { value: "notify", label: "Signals only (notify)" },
                  ]}
                />
              </div>
              <label className="flex items-center gap-2 self-end pb-2 text-xs">
                <Switch checked={autoPause} onCheckedChange={setAutoPause} aria-label="Pause when the thesis is invalidated" />
                Pause when the thesis is invalidated
              </label>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" disabled={tooShort || capBad} loading={create.isPending}>
              <Bot /> Research &amp; validate
            </Button>
            <span className="text-2xs text-muted-foreground">
              Agents never trade real money on their own — taking the rules live is a separate step with 2FA on the Live page.
            </span>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
