"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useState } from "react";
import { Plus } from "lucide-react";
import { EquityCurveChart } from "@/components/AnalyticsCharts";
import { AppShell } from "@/components/AppShell";
import { LogTradeModal } from "@/components/LogTradeModal";
import {
  evaluateCoachingLoop,
  getAnalyticsOverview,
  listAccounts,
  listInstruments,
  listPlans,
  listStrategies,
  listTrades,
} from "@/lib/api";
import type {
  AnalyticsOverviewResponse,
  CoachingLoopSummary,
  Instrument,
  StrategyPlaybook,
  TradePlan,
  TradeRoundTrip,
  TradingAccount,
} from "@/lib/types";

export default function OverviewPage() {
  const [accounts, setAccounts] = useState<TradingAccount[]>([]);
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [strategies, setStrategies] = useState<StrategyPlaybook[]>([]);
  const [trades, setTrades] = useState<TradeRoundTrip[]>([]);
  const [plans, setPlans] = useState<TradePlan[]>([]);
  const [overview, setOverview] = useState<AnalyticsOverviewResponse | null>(null);
  const [coaching, setCoaching] = useState<CoachingLoopSummary | null>(null);
  const [logOpen, setLogOpen] = useState(false);

  const loadData = useCallback(async () => {
    try {
      const [accts, insts, strats, trList, plList, ov, coach] = await Promise.all([
        listAccounts(),
        listInstruments(),
        listStrategies(),
        listTrades({ limit: 8 }),
        listPlans(),
        getAnalyticsOverview(),
        evaluateCoachingLoop({ days: 7 }).catch(() => null),
      ]);
      setAccounts(accts);
      setInstruments(insts);
      setStrategies(strats);
      setTrades(trList.items);
      setPlans(plList);
      setOverview(ov);
      setCoaching(coach);
    } catch {
      // Handled gracefully by empty workstation states
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const kpis = overview?.kpis;
  const activePlansCount = plans.filter(
    (p) => p.status === "watching" || p.status === "draft"
  ).length;
  const netNum = kpis ? Number(kpis.net_pnl) : 0;

  return (
    <AppShell>
      {({ user }) => (
        <div className="mx-auto max-w-6xl space-y-6">
          <div className="flex flex-col justify-between gap-3 border-b border-border pb-4 sm:flex-row sm:items-center">
            <div>
              <h1 className="text-xl font-semibold tracking-tight">Workstation Overview</h1>
              <p className="mt-1 text-xs text-muted">
                {user.display_name} &middot; Deterministic Metrics ({user.timezone}) &middot;{" "}
                {activePlansCount} active plans
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => setLogOpen(true)}
                disabled={accounts.length === 0}
                className="inline-flex items-center gap-1.5 rounded bg-accent px-3.5 py-1.5 text-xs font-medium text-white hover:opacity-90 disabled:opacity-40"
              >
                <Plus className="h-3.5 w-3.5" /> Log Manual Trade
              </button>
              <Link
                href="/analytics"
                className="rounded border border-border bg-surface px-3.5 py-1.5 text-xs font-medium text-ink hover:bg-elevated"
              >
                Full Analytics
              </Link>
              <Link
                href="/connections"
                className="rounded border border-border bg-surface px-3.5 py-1.5 text-xs font-medium text-ink hover:bg-elevated"
              >
                Accounts ({accounts.length})
              </Link>
            </div>
          </div>

          {accounts.length === 0 && (
            <div className="rounded-lg border border-accent/40 bg-accent/10 p-4 text-xs text-ink">
              Start by creating an account or connecting Exness under{" "}
              <Link href="/connections" className="font-semibold text-accent underline">
                Connections &amp; Accounts
              </Link>
              .
            </div>
          )}

          {overview?.assumptions.multi_currency_warning && (
            <div className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
              {overview.assumptions.multi_currency_warning}
            </div>
          )}

          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-xs uppercase tracking-wider text-muted">Net Realized P&amp;L</div>
              <div
                className={`mt-2 font-mono text-2xl font-semibold ${
                  netNum > 0 ? "text-gain" : netNum < 0 ? "text-loss" : "text-ink"
                }`}
              >
                {kpis ? `${netNum > 0 ? "+" : ""}${kpis.net_pnl}` : "0"}
              </div>
              <div className="mt-1 font-mono text-[11px] text-muted">
                Gross {kpis?.gross_pnl ?? "0"} &middot; Fees {kpis?.total_fees ?? "0"}
              </div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-xs uppercase tracking-wider text-muted">Win Rate &amp; Sample</div>
              <div className="mt-2 font-mono text-2xl font-semibold text-ink">
                {kpis?.win_rate_pct ? `${kpis.win_rate_pct}%` : "N/A"}
              </div>
              <div className="mt-1 font-mono text-[11px] text-muted">
                {kpis?.win_count ?? 0}W / {kpis?.loss_count ?? 0}L / {kpis?.breakeven_count ?? 0}BE
                &middot; {kpis?.open_trades_count ?? 0} open
              </div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-xs uppercase tracking-wider text-muted">
                Profit Factor / Expectancy
              </div>
              <div className="mt-2 font-mono text-2xl font-semibold text-ink">
                {kpis?.profit_factor ?? "N/A"}
              </div>
              <div className="mt-1 font-mono text-[11px] text-muted">
                Exp: {kpis?.expectancy ?? "N/A"} &middot; Avg R:{" "}
                {kpis?.expectancy_r ? `${kpis.expectancy_r}R` : "N/A"}
              </div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-xs uppercase tracking-wider text-muted">Max Drawdown</div>
              <div className="mt-2 font-mono text-2xl font-semibold text-loss">
                {kpis?.max_drawdown ?? "0"}
              </div>
              <div className="mt-1 font-mono text-[11px] text-muted">
                Best: {overview?.best_setup?.label ?? "—"} &middot; Worst:{" "}
                {overview?.worst_setup?.label ?? "—"}
              </div>
            </div>
          </section>

          {coaching && (
            <section className="flex flex-col justify-between gap-3 rounded-lg border border-border bg-surface p-4 text-xs sm:flex-row sm:items-center">
              <div className="flex flex-wrap items-center gap-4 font-mono">
                <div>
                  <span className="text-muted">7D ADHERENCE: </span>
                  <span className="font-semibold text-ink">
                    {coaching.overall_adherence_score_pct}%
                  </span>
                </div>
                <div>
                  <span className="text-muted">CLEAN STREAK: </span>
                  <span className="font-semibold text-gain">
                    {coaching.current_clean_day_streak}d
                  </span>
                </div>
                <div>
                  <span className="text-muted">BREACHES: </span>
                  <span
                    className={`font-semibold ${
                      coaching.critical_breaches > 0 ? "text-loss" : "text-ink"
                    }`}
                  >
                    {coaching.total_breaches} ({coaching.critical_breaches} critical)
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-muted">{coaching.action_items[0]}</span>
                <Link
                  href="/plan?tab=rules"
                  className="shrink-0 font-semibold text-accent hover:underline"
                >
                  Rules &amp; Habits &rarr;
                </Link>
              </div>
            </section>
          )}

          <section className="rounded-lg border border-border bg-surface p-4">
            <div className="mb-2 flex items-center justify-between">
              <h2 className="text-sm font-semibold">Realized Equity Curve</h2>
              <span className="font-mono text-[11px] text-muted">
                {overview?.assumptions.equity_curve_basis}
              </span>
            </div>
            <EquityCurveChart
              data={overview?.equity_curve ?? []}
              showCashAdjusted={
                overview?.equity_curve.some((pt) => pt.event_type === "cash_movement") ?? false
              }
              defaultMode="realized"
            />
          </section>

          <section className="rounded-lg border border-border bg-surface">
            <div className="flex items-center justify-between border-b border-border px-4 py-3">
              <h2 className="text-sm font-semibold">Recent Trades</h2>
              <Link href="/journal" className="text-xs text-accent hover:underline">
                Open Journal &amp; Calendar
              </Link>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border bg-elevated text-muted">
                  <tr>
                    <th className="px-4 py-2 font-medium">Open Time</th>
                    <th className="px-4 py-2 font-medium">Symbol</th>
                    <th className="px-4 py-2 font-medium">Side</th>
                    <th className="px-4 py-2 font-medium">Qty</th>
                    <th className="px-4 py-2 font-medium">Net P&amp;L</th>
                    <th className="px-4 py-2 font-medium">R</th>
                    <th className="px-4 py-2 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border font-mono">
                  {trades.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="px-4 py-6 text-center font-sans text-muted">
                        No trades logged yet.
                      </td>
                    </tr>
                  ) : (
                    trades.map((trade) => {
                      const tNet = Number(trade.net_pnl);
                      const pnlClass =
                        tNet > 0 ? "text-gain" : tNet < 0 ? "text-loss" : "text-muted";
                      return (
                        <tr key={trade.id} className="hover:bg-elevated/50">
                          <td className="px-4 py-2 text-muted">
                            <Link href={`/journal/${trade.id}`} className="hover:underline">
                              {trade.open_time.slice(0, 16).replace("T", " ")}
                            </Link>
                          </td>
                          <td className="px-4 py-2 font-semibold text-ink">
                            <Link href={`/journal/${trade.id}`} className="hover:underline">
                              {trade.symbol}
                            </Link>
                          </td>
                          <td className="px-4 py-2 uppercase text-muted">{trade.direction}</td>
                          <td className="px-4 py-2 text-ink">{trade.total_entry_qty}</td>
                          <td className={`px-4 py-2 font-semibold ${pnlClass}`}>
                            {tNet > 0 ? "+" : ""}
                            {trade.net_pnl} {trade.currency}
                          </td>
                          <td className="px-4 py-2 text-muted">
                            {trade.r_multiple ? `${trade.r_multiple}R` : "N/A"}
                          </td>
                          <td className="px-4 py-2 uppercase text-muted">{trade.status}</td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <LogTradeModal
            open={logOpen}
            accounts={accounts}
            instruments={instruments}
            strategies={strategies}
            onClose={() => setLogOpen(false)}
            onCreated={() => void loadData()}
          />
        </div>
      )}
    </AppShell>
  );
}
