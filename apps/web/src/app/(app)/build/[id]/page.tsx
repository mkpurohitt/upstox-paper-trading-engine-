"use client";
import { useQuery } from "@tanstack/react-query";
import { useParams, useSearchParams } from "next/navigation";
import * as React from "react";
import { Builder } from "@/components/builder/builder";
import { DeployPanel } from "@/components/deploy/deploy-panel";
import { Skeleton } from "@/components/ui/misc";
import { api, unwrap } from "@/lib/api";
import { DRAFT_KEY, useBuilder } from "@/lib/builder-store";
import { blankDsl, type DSL, type Kind } from "@/lib/dsl";

function Inner() {
  const { id } = useParams<{ id: string }>();
  const params = useSearchParams();
  const load = useBuilder((s) => s.load);
  const isNew = id === "new";
  const [ready, setReady] = React.useState(false);
  const strategy = useQuery({
    queryKey: ["strategy", id],
    queryFn: () => unwrap(api.GET("/api/strategies/{strategy_id}", { params: { path: { strategy_id: Number(id) } } })),
    enabled: !isNew,
  });
  const templates = useQuery({ queryKey: ["templates"], queryFn: () => unwrap(api.GET("/api/strategies/templates")), enabled: isNew && !!params.get("template") });

  React.useEffect(() => {
    if (!isNew) {
      if (strategy.data) {
        load({ id: strategy.data.id, version: strategy.data.version, dsl: strategy.data.dsl as DSL, code: strategy.data.code ?? null, graph: (strategy.data.graph as Record<string, unknown>) ?? null });
        setReady(true);
      }
      return;
    }
    const tpl = params.get("template");
    if (params.get("draft")) {
      try {
        const raw = sessionStorage.getItem(DRAFT_KEY);
        if (raw) {
          load({ id: null, dsl: JSON.parse(raw) as DSL });
          sessionStorage.removeItem(DRAFT_KEY);
          setReady(true);
          useBuilder.setState({ dirty: true });
          return;
        }
      } catch {
        /* ignore */
      }
    }
    if (tpl) {
      if (!templates.data) return;
      const t = templates.data.find((x) => x.name === tpl);
      load({ id: null, dsl: (t ?? blankDsl()) as DSL });
    } else {
      load({ id: null, dsl: blankDsl((params.get("kind") as Kind) ?? "equity") });
    }
    useBuilder.setState({ dirty: true });
    setReady(true);
  }, [isNew, strategy.data, templates.data, params, load]);

  if (!ready) {
    return (
      <div className="mx-auto max-w-[1440px] space-y-3">
        <Skeleton className="h-10 w-1/2" />
        <Skeleton className="h-96" />
      </div>
    );
  }
  return <Builder deployPanel={<DeployPanel />} />;
}

export default function BuilderPage() {
  return (
    <React.Suspense>
      <Inner />
    </React.Suspense>
  );
}
