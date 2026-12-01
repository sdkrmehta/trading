"use client";

import React, { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { getReadiness } from "@/lib/api";
import type { ReadinessStatus } from "@/lib/types";

const PHASE_ROADMAP = [
  { phase: "Phase 0", name: "Project Foundation", status: "Active", detail: "Auth, config, audit logs, DB indexes, health checks, CI" },
  { phase: "Phase 1", name: "Core Journal & Imports", status: "Next", detail: "Accounts, instrument registry, manual trades, screenshots, calendar, CSV import" },
  { phase: "Phase 2", name: "Exness Connector", status: "Planned", detail: "Signed read-only REST sync, cursor pagination, reconciliation" },
  { phase: "Phase 3", name: "Analytics Engine", status: "Planned", detail: "Deterministic multi-fill P&L, drawdown, R-multiples, strategy/time reports" },
  { phase: "Phase 4", name: "AI Trade Review", status: "Planned", detail: "Screenshot extraction with human confirmation and evidence-linked reviews" },
  { phase: "Phase 5", name: "Psychology & AI Coach", status: "Planned", detail: "Discipline scoring, emotion trends, structured Q&A coaching" },
];

export default function OverviewPage() {
  const [readiness, setReadiness] = useState<ReadinessStatus | null>(null);
  const [readinessError, setReadinessError] = useState<string | null>(null);

  useEffect(() => {
    getReadiness()
      .then((res) => {
        setReadiness(res);
        setReadinessError(null);
      })
      .catch((err: unknown) => {
        setReadinessError(err instanceof Error ? err.message : "Readiness unavailable");
      });
  }, []);

  return (
    <AppShell>
      {({ user }) => (
        <div className="mx-auto max-w-5xl space-y-6">
          <div className="flex flex-col justify-between gap-2 border-b border-border pb-4 sm:flex-row sm:items-end">
            <div>
              <h1 className="text-xl font-semibold tracking-tight">Workstation Overview</h1>
              <p className="mt-1 text-sm text-muted">
                Signed in as <span className="font-medium text-ink">{user.display_name}</span> ({user.role}).
                Phase 0 foundation verified.
              </p>
            </div>
            <span className="inline-flex items-center gap-2 rounded border border-border bg-surface px-3 py-1 font-mono text-xs">
              <span
                className={`h-2 w-2 rounded-full ${
                  readiness?.status === "ready" ? "bg-gain" : "bg-loss"
                }`}
              />
              {readiness ? `API ${readiness.status.toUpperCase()}` : readinessError ?? "CHECKING API..."}
            </span>
          </div>

          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-xs uppercase tracking-wider text-muted">Environment</div>
              <div className="mt-2 font-mono text-lg font-semibold text-ink">
                {readiness?.environment ?? "—"}
              </div>
              <div className="mt-1 text-xs text-muted">Separated dev/staging/prod config</div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-xs uppercase tracking-wider text-muted">MongoDB & Indexes</div>
              <div className="mt-2 font-mono text-lg font-semibold text-ink">
                {readiness ? (readiness.checks.database === "ok" && readiness.checks.indexes_ready ? "READY" : "DEGRADED") : "—"}
              </div>
              <div className="mt-1 text-xs text-muted">User-scoped unique & query indexes</div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-xs uppercase tracking-wider text-muted">Base Currency & TZ</div>
              <div className="mt-2 font-mono text-lg font-semibold text-ink">
                {user.base_currency} / {user.timezone}
              </div>
              <div className="mt-1 text-xs text-muted">Configurable in Settings</div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-xs uppercase tracking-wider text-muted">Default Risk</div>
              <div className="mt-2 font-mono text-lg font-semibold text-ink">
                {user.preferences.default_risk_percent}%
              </div>
              <div className="mt-1 text-xs text-muted">Stored as exact Decimal128</div>
            </div>
          </section>

          <section className="rounded-lg border border-border bg-surface">
            <div className="border-b border-border px-4 py-3">
              <h2 className="text-sm font-semibold">Build Roadmap Gates</h2>
            </div>
            <div className="divide-y divide-border">
              {PHASE_ROADMAP.map((item) => (
                <div
                  key={item.phase}
                  className="flex flex-col justify-between gap-2 px-4 py-3 sm:flex-row sm:items-center"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs font-semibold text-accent">
                        {item.phase}
                      </span>
                      <span className="text-sm font-medium text-ink">{item.name}</span>
                    </div>
                    <p className="mt-0.5 text-xs text-muted">{item.detail}</p>
                  </div>
                  <span
                    className={`w-fit rounded border px-2 py-0.5 font-mono text-[11px] ${
                      item.status === "Active"
                        ? "border-accent/50 bg-accent/10 text-accent"
                        : "border-border bg-elevated text-muted"
                    }`}
                  >
                    {item.status}
                  </span>
                </div>
              ))}
            </div>
          </section>
        </div>
      )}
    </AppShell>
  );
}
