import { Clapperboard } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { HealthIndicator } from "@/components/HealthIndicator";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen bg-background">
      <header className="sticky top-0 z-10 border-b border-border/60 bg-background/80 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-5xl items-center justify-between px-6">
          <Link to="/" className="flex items-center gap-2.5">
            <span className="flex size-7 items-center justify-center rounded-lg bg-primary text-primary-foreground">
              <Clapperboard className="size-4" />
            </span>
            <span className="text-[15px] font-semibold tracking-tight">Clip Studio</span>
          </Link>
          <HealthIndicator />
        </div>
      </header>
      <main className="mx-auto max-w-5xl px-6 py-10">{children}</main>
      <footer className="mx-auto max-w-5xl px-6 pb-8 pt-4 text-xs text-muted-foreground">
        Runs entirely on this machine — no accounts, no uploads to third parties.
      </footer>
    </div>
  );
}
