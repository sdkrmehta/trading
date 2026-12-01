"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useState } from "react";
import { Plus } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { LogTradeModal } from "@/components/LogTradeModal";
import {
  listAccounts,
  listInstruments,
  listPlans,
  listStrategies,
  listTrades,
} from "@/lib/api";
import type {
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
  const [totalTrades, setTotalTrades] = useState(0);
  const [plans, setPlans] = useState<TradePlan[]>([]);
  const [logOpen, setLogOpen] = useState(false);

  const loadData = useCallback(async () => {
    try {
      const [accts, insts, strats, trList, plList] = await Promise.all([
        listAccounts(),
        listInstruments(),
        listStrategies(),
        listTrades({ limit: 8 }),
        listPlans(),
      ]);
      setAccounts(accts);
      setInstruments(insts);
      setStrategies(strats);
      setTrades(trList.items);
      setTotalTrades(trList.total);
      setPlans(plList);
    } catch {
      // Errors handled gracefully by empty workstation states
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const openTradesCount = trades.filter((t) => t.status === "open").length;
  const closedSample = trades.filter((t) => t.status === "closed");
  const activePlansCount = plans.filter(
    (p) => p.status === "watching" || p.status === "draft"
  ).length;

  return (
    <AppShell>
      {({ user }) => (
        <div className="mx-auto max-w-6xl space-y-6">
          <div className="flex flex-col justify-between gap-3 border-b border-border pb-4 sm:flex-row sm:items-center">
            <div>
              <h1 className="text-xl font-semibold tracking-tight">Workstation Overview</h1>
              <p className="mt-1 text-xs text-muted">
                {user.display_name} &middot; Phase 1A Core Journal &middot; Timezone {user.timezone}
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
                href="/plan"
                className="rounded border border-border bg-surface px-3.5 py-1.5 text-xs font-medium text-ink hover:bg-elevated"
              >
                Pre-Trade Plans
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
              Start by creating your first manual or paper trading account under{" "}
              <Link href="/connections" className="font-semibold text-accent underline">
                Connections &amp; Accounts
              </Link>{" "}
              (new manual accounts default to Hedging mode).
            </div>
          )}

          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-xs uppercase tracking-wider text-muted">Accounts</div>
              <div className="mt-2 font-mono text-2xl font-semibold text-ink">
                {accounts.length}
              </div>
              <div className="mt-1 text-xs text-muted">Hedging &amp; Netting supported</div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-xs uppercase tracking-wider text-muted">Logged Trades</div>
              <div className="mt-2 font-mono text-2xl font-semibold text-ink">{totalTrades}</div>
              <div className="mt-1 text-xs text-muted">
                {openTradesCount} open &middot; {closedSample.length} closed (recent)
              </div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-xs uppercase tracking-wider text-muted">Active Trade Plans</div>
              <div className="mt-2 font-mono text-2xl font-semibold text-ink">
                {activePlansCount}
              </div>
              <div className="mt-1 text-xs text-muted">{strategies.length} active playbooks</div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-xs uppercase tracking-wider text-muted">Analytics Gate</div>
              <div className="mt-2 font-mono text-lg font-semibold text-accent">PHASE 3</div>
              <div className="mt-1 text-xs text-muted">
                Full Sharpe/SQN/drawdown engine next after Phase 1B &amp; 2
              </div>
            </div>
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
                      const netNum = Number(trade.net_pnl);
                      const pnlClass =
                        netNum > 0 ? "text-gain" : netNum < 0 ? "text-loss" : "text-muted";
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
                            {netNum > 0 ? "+" : ""}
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
