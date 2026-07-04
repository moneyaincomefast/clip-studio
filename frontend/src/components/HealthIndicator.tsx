import { useEffect, useState } from "react";

import { api, type HealthResponse } from "@/api/client";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

const POLL_INTERVAL_MS = 15_000;

export function HealthIndicator() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [unreachable, setUnreachable] = useState(false);

  useEffect(() => {
    let cancelled = false;

    const poll = async () => {
      try {
        const result = await api.health();
        if (!cancelled) {
          setHealth(result);
          setUnreachable(false);
        }
      } catch {
        if (!cancelled) setUnreachable(true);
      }
    };

    void poll();
    const timer = setInterval(poll, POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  const status = unreachable ? "offline" : (health?.status ?? "checking");
  const failing = health
    ? Object.entries(health.components)
        .filter(([, c]) => c.status !== "ok")
        .map(([name]) => name)
    : [];

  return (
    <div className="flex items-center gap-2" title={failing.length ? `Issues: ${failing.join(", ")}` : undefined}>
      <span
        className={cn("size-2 rounded-full", {
          "bg-success": status === "ok",
          "bg-destructive": status === "degraded" || status === "offline",
          "bg-muted-foreground animate-pulse": status === "checking",
        })}
      />
      <Badge variant="outline" className="font-normal text-muted-foreground">
        {status === "ok" && "All systems ready"}
        {status === "degraded" && `Degraded: ${failing.join(", ")}`}
        {status === "offline" && "Backend offline"}
        {status === "checking" && "Checking…"}
      </Badge>
    </div>
  );
}
