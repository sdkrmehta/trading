"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  DrawdownChart,
  EquityCurveChart,
  SlicePnlBarChart,
} from "@/components/AnalyticsCharts";
import { AppShell } from "@/components/AppShell";
import {
  type AnalyticsFilterParams,
  buildReportExportUrl,
  getAnalyticsOverview,
  getAnalyticsRiskExecution,
  getAnalyticsStrategies,
  getAnalyticsTime,
  listAccounts,
  listStrategies,
  listTrades,
  syncFxRates,
} from "@/lib/api";
import type {
  AnalyticsOverviewResponse,
  RiskExecutionAnalyticsResponse,
  SliceBreakdownItem,
  StrategyAnalyticsResponse,
  StrategyPlaybook,
  TimeAnalyticsResponse,
  TradeDirection,
  TradeRoundTrip,
  TradingAccount,
} from "@/lib/types";

function SliceTable({
  title,
  items,
  selectedKey,
  onSelect,
}: {
  title: string;
  items: SliceBreakdownItem[];
  selectedKey: string | null;
  onSelect: (item: SliceBreakdownItem) => void;
}) {
  return (
    <div className="rounded-lg border border-border bg-surface">
      <div className="flex items-center justify-between border-b border-border px-4 py-2.5">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">{title}</h3>
        <span className="text-[11px] text-muted">Click any row to inspect trades</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left font-mono text-xs">
          <thead className="border-b border-border bg-elevated text-muted">
            <tr>
              <th className="px-3 py-2">Bucket</th>
              <th className="px-3 py-2">Trades</th>
              <th className="px-3 py-2">Win %</th>
              <th className="px-3 py-2">PF</th>
              <th className="px-3 py-2">Avg R</th>
              <th className="px-3 py-2">Checklist %</th>
              <th className="px-3 py-2">Net P&amp;L</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {items.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-3 py-4 text-center font-sans text-muted">
                  No data for current filters.
                </td>
              </tr>
            ) : (
              items.map((item) => {
                const netNum = Number(item.net_pnl);
                const active = selectedKey === `${title}:${item.key}`;
                return (
                  <tr
                    key={item.key}
                    onClick={() => onSelect(item)}
                    className={`cursor-pointer transition-colors hover:bg-elevated/60 ${
                      active ? "bg-accent/10" : ""
                    }`}
                  >
                    <td className="px-3 py-2 font-sans font-medium text-ink">{item.label}</td>
                    <td className="px-3 py-2">
                      {item.trade_count} ({item.win_count}W/{item.loss_count}L)
                    </td>
                    <td className="px-3 py-2">
                      {item.win_rate_pct ? `${item.win_rate_pct}%` : "N/A"}
                    </td>
                    <td className="px-3 py-2">{item.profit_factor ?? "N/A"}</td>
                    <td className="px-3 py-2">{item.avg_r ? `${item.avg_r}R` : "N/A"}</td>
                    <td className="px-3 py-2">
                      {item.checklist_adherence_pct ? `${item.checklist_adherence_pct}%` : "—"}
                    </td>
                    <td
                      className={`px-3 py-2 font-semibold ${
                        netNum > 0 ? "text-gain" : netNum < 0 ? "text-loss" : "text-ink"
                      }`}
                    >
                      {netNum > 0 ? "+" : ""}
                      {item.net_pnl}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function AnalyticsContent() {
  const [tab, setTab] = useState<"performance" | "strategies" | "time" | "risk">("performance");
  const [accounts, setAccounts] = useState<TradingAccount[]>([]);
  const [strategies, setStrategies] = useState<StrategyPlaybook[]>([]);
  const [allTrades, setAllTrades] = useState<TradeRoundTrip[]>([]);

  // Global filters
  const [accountId, setAccountId] = useState("");
  const [symbol, setSymbol] = useState("");
  const [direction, setDirection] = useState<TradeDirection | "">("");
  const [strategyId, setStrategyId] = useState("");
  const [provenance, setProvenance] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [reportingCurrency, setReportingCurrency] = useState("");
  const [groupMultiLeg, setGroupMultiLeg] = useState(true);
  const [fxBusy, setFxBusy] = useState(false);
  const [fxMessage, setFxMessage] = useState<string | null>(null);
  const [fxError, setFxError] = useState<string | null>(null);

  const [overview, setOverview] = useState<AnalyticsOverviewResponse | null>(null);
  const [stratData, setStratData] = useState<StrategyAnalyticsResponse | null>(null);
  const [timeData, setTimeData] = useState<TimeAnalyticsResponse | null>(null);
  const [riskData, setRiskData] = useState<RiskExecutionAnalyticsResponse | null>(null);

  // Drill-down selection
  const [drillTitle, setDrillTitle] = useState<string | null>(null);
  const [drillSlice, setDrillSlice] = useState<SliceBreakdownItem | null>(null);

  const filters: AnalyticsFilterParams = useMemo(
    () => ({
      account_id: accountId || undefined,
      symbol: symbol.trim() || undefined,
      direction: direction || undefined,
      strategy_id: strategyId || undefined,
      provenance: provenance || undefined,
      date_from: dateFrom ? `${dateFrom}T00:00:00Z` : undefined,
      date_to: dateTo ? `${dateTo}T23:59:59Z` : undefined,
      reporting_currency: reportingCurrency || undefined,
      group_multi_leg: groupMultiLeg,
    }),
    [
      accountId,
      symbol,
      direction,
      strategyId,
      provenance,
      dateFrom,
      dateTo,
      reportingCurrency,
      groupMultiLeg,
    ]
  );

  const loadMeta = useCallback(async () => {
    const [accts, strats, firstPage] = await Promise.all([
      listAccounts(),
      listStrategies(true),
      listTrades({ limit: 200, offset: 0 }),
    ]);
    const collected = [...firstPage.items];
    let offset = firstPage.items.length;
    while (
      collected.length < firstPage.total &&
      offset < 2000 &&
      collected.length > 0 &&
      firstPage.items.length >= 200
    ) {
      const nextPage = await listTrades({ limit: 200, offset });
      if (nextPage.items.length === 0) break;
      collected.push(...nextPage.items);
      offset += nextPage.items.length;
    }
    setAccounts(accts);
    setStrategies(strats);
    setAllTrades(collected);
  }, []);

  const loadAnalytics = useCallback(async () => {
    const [ov, st, tm, rk] = await Promise.all([
      getAnalyticsOverview(filters),
      getAnalyticsStrategies(filters),
      getAnalyticsTime(filters),
      getAnalyticsRiskExecution(filters),
    ]);
    setOverview(ov);
    setStratData(st);
    setTimeData(tm);
    setRiskData(rk);
    setDrillSlice(null);
    setDrillTitle(null);
  }, [filters]);

  useEffect(() => {
    void loadMeta();
  }, [loadMeta]);

  useEffect(() => {
    void loadAnalytics();
  }, [loadAnalytics]);

  const handleSyncFx = async () => {
    setFxBusy(true);
    setFxMessage(null);
    setFxError(null);
    try {
      const res = await syncFxRates(reportingCurrency || "USD");
      setFxMessage(`Synced ${res.synced_count} FX rates (base ${res.base_currency}).`);
      await loadAnalytics();
    } catch (err) {
      setFxError(err instanceof Error ? err.message : "Failed to sync FX rates");
    } finally {
      setFxBusy(false);
    }
  };

  const selectSlice = (title: string, slice: SliceBreakdownItem) => {
    setDrillTitle(`${title}:${slice.key}`);
    setDrillSlice(slice);
  };

  const drillTrades = useMemo(() => {
    if (!drillSlice) return [];
    const idSet = new Set(drillSlice.supporting_trade_ids);
    return allTrades.filter((t) => idSet.has(t.id));
  }, [drillSlice, allTrades]);

  const kpis = overview?.kpis;
  const assumptions = overview?.assumptions;

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-col justify-between gap-3 border-b border-border pb-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Deterministic Analytics</h1>
          <p className="mt-1 text-xs text-muted">
            Exact Python calculations across closed round trips with FX normalization, multi-leg grouping, and verification.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={fxBusy}
            onClick={() => void handleSyncFx()}
            className="rounded border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-elevated disabled:opacity-50"
          >
            {fxBusy ? "Syncing FX..." : "Sync FX Rates"}
          </button>
          <a
            href={buildReportExportUrl("html", filters)}
            target="_blank"
            rel="noreferrer"
            className="rounded border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-elevated"
          >
            Printable Report
          </a>
          <a
            href={buildReportExportUrl("pdf", filters)}
            download="trading-performance-report.pdf"
            className="rounded bg-accent px-3 py-1.5 text-xs font-medium text-white hover:opacity-90"
          >
            Download PDF
          </a>
        </div>
      </div>

      {fxMessage && (
        <div className="rounded border border-gain/40 bg-gain/10 px-3 py-2 text-xs text-gain">
          {fxMessage}
        </div>
      )}
      {fxError && (
        <div role="alert" className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
          {fxError}
        </div>
      )}

      {/* Global Filter Bar */}
      <div className="grid gap-2 rounded-lg border border-border bg-surface p-3 sm:grid-cols-4 lg:grid-cols-7">
        <select
          aria-label="Filter account"
          value={accountId}
          onChange={(e) => setAccountId(e.target.value)}
          className="rounded border border-border bg-canvas px-2 py-1.5 text-xs"
        >
          <option value="">All Accounts</option>
          {accounts.map((a) => (
            <option key={a.id} value={a.id}>
              {a.account_name}
            </option>
          ))}
        </select>
        <input
          type="text"
          placeholder="Symbol (EURUSD)"
          value={symbol}
          onChange={(e) => setSymbol(e.target.value)}
          className="rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
        />
        <select
          aria-label="Filter direction"
          value={direction}
          onChange={(e) => setDirection(e.target.value as TradeDirection | "")}
          className="rounded border border-border bg-canvas px-2 py-1.5 text-xs"
        >
          <option value="">Long &amp; Short</option>
          <option value="long">Long</option>
          <option value="short">Short</option>
        </select>
        <select
          aria-label="Filter strategy"
          value={strategyId}
          onChange={(e) => setStrategyId(e.target.value)}
          className="rounded border border-border bg-canvas px-2 py-1.5 text-xs"
        >
          <option value="">All Playbooks</option>
          {strategies.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name} (v{s.version})
            </option>
          ))}
        </select>
        <select
          aria-label="Filter provenance"
          value={provenance}
          onChange={(e) => setProvenance(e.target.value)}
          className="rounded border border-border bg-canvas px-2 py-1.5 text-xs"
        >
          <option value="">All Sources</option>
          <option value="manual">Manual</option>
          <option value="csv">CSV Import</option>
          <option value="broker">Exness API</option>
        </select>
        <input
          type="date"
          aria-label="Date from"
          value={dateFrom}
          onChange={(e) => setDateFrom(e.target.value)}
          className="rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
        />
        <input
          type="date"
          aria-label="Date to"
          value={dateTo}
          onChange={(e) => setDateTo(e.target.value)}
          className="rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
        />
      </div>

      {/* Phase 6 Multi-Currency & Multi-Leg Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface px-3 py-2 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-muted">
            <span>Reporting Currency</span>
            <select
              aria-label="Reporting currency"
              value={reportingCurrency}
              onChange={(e) => setReportingCurrency(e.target.value)}
              className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs text-ink"
            >
              <option value="">Native (Unconverted)</option>
              <option value="USD">USD</option>
              <option value="EUR">EUR</option>
              <option value="INR">INR</option>
              <option value="GBP">GBP</option>
            </select>
          </label>
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-ink">
            <input
              type="checkbox"
              checked={groupMultiLeg}
              onChange={(e) => setGroupMultiLeg(e.target.checked)}
              className="rounded border-border"
            />
            <span>Group Multi-Leg Strategies</span>
          </label>
        </div>
        {assumptions?.multi_leg_grouping_applied && (
          <span className="rounded bg-elevated px-2 py-0.5 font-mono text-[11px] text-accent">
            MULTI-LEG CONSOLIDATION ACTIVE
          </span>
        )}
      </div>

      {/* Assumptions & Warnings */}
      {assumptions && (
        <div className="space-y-2">
          <div className="rounded border border-border bg-surface px-3 py-2 font-mono text-[11px] text-muted">
            v{assumptions.calculation_version} &middot; TZ: {assumptions.display_timezone} &middot;{" "}
            Breakeven: {assumptions.breakeven_rule} &middot; Sharpe:{" "}
            {assumptions.sharpe_return_interval} ({assumptions.annualization_days}d)
            {assumptions.reporting_currency && (
              <>
                {" "}
                &middot; Reporting: {assumptions.reporting_currency} (
                {assumptions.fx_conversion_applied ? "FX normalized" : "native"}
                {assumptions.fx_sources_used && assumptions.fx_sources_used.length > 0
                  ? ` via ${assumptions.fx_sources_used.join(", ")}`
                  : ""}
                )
              </>
            )}
          </div>
          {assumptions.fx_missing_pairs && assumptions.fx_missing_pairs.length > 0 && (
            <div className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
              Missing FX rates for: {assumptions.fx_missing_pairs.join(", ")} (sync or enter manual rates in Settings).
            </div>
          )}
          {assumptions.multi_currency_warning && (
            <div className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
              {assumptions.multi_currency_warning}
            </div>
          )}
          {assumptions.sample_warnings.length > 0 && (
            <div className="rounded border border-border bg-elevated px-3 py-2 text-xs text-muted">
              {assumptions.sample_warnings.join(" | ")}
            </div>
          )}
        </div>
      )}

      <div className="flex flex-wrap gap-2 border-b border-border pb-2">
        {(
          [
            { id: "performance", label: "Performance & Equity" },
            { id: "strategies", label: "Strategy & Playbooks" },
            { id: "time", label: "Time & Sessions" },
            { id: "risk", label: "Risk, Execution & Accounts" },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`rounded-md px-3 py-1.5 text-xs font-medium ${
              tab === t.id ? "bg-elevated text-ink" : "text-muted hover:text-ink"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "performance" && overview && kpis && (
        <div className="space-y-5">
          <div className="grid gap-3 font-mono text-xs sm:grid-cols-3 lg:grid-cols-6">
            <div className="rounded border border-border bg-surface p-3">
              <div className="text-[10px] text-muted">NET P&amp;L</div>
              <div className="mt-1 text-base font-semibold text-ink">{kpis.net_pnl}</div>
            </div>
            <div className="rounded border border-border bg-surface p-3">
              <div className="text-[10px] text-muted">WIN RATE</div>
              <div className="mt-1 text-base font-semibold text-ink">
                {kpis.win_rate_pct ? `${kpis.win_rate_pct}%` : "N/A"}
              </div>
            </div>
            <div className="rounded border border-border bg-surface p-3">
              <div className="text-[10px] text-muted">PROFIT FACTOR</div>
              <div className="mt-1 text-base font-semibold text-ink">
                {kpis.profit_factor ?? "N/A"}
              </div>
            </div>
            <div className="rounded border border-border bg-surface p-3">
              <div className="text-[10px] text-muted">EXPECTANCY / R</div>
              <div className="mt-1 text-base font-semibold text-ink">
                {kpis.expectancy ?? "N/A"} /{" "}
                {kpis.expectancy_r ? `${kpis.expectancy_r}R` : "N/A"}
              </div>
            </div>
            <div className="rounded border border-border bg-surface p-3">
              <div className="text-[10px] text-muted">SHARPE / SORTINO</div>
              <div className="mt-1 text-base font-semibold text-ink">
                {kpis.sharpe_ratio ?? "N/A"} / {kpis.sortino_ratio ?? "N/A"}
              </div>
            </div>
            <div className="rounded border border-border bg-surface p-3">
              <div className="text-[10px] text-muted">SQN ({kpis.r_sample_count}R)</div>
              <div className="mt-1 text-base font-semibold text-ink">{kpis.sqn ?? "N/A"}</div>
            </div>
          </div>

          {(kpis.excursion_sample_count ?? 0) > 0 && (
            <div className="grid gap-3 font-mono text-xs sm:grid-cols-3">
              <div className="rounded border border-border bg-surface p-3">
                <div className="text-[10px] text-muted">
                  AVG MAE ({kpis.excursion_sample_count})
                </div>
                <div className="mt-1 text-base font-semibold text-loss">
                  {kpis.avg_mae_r ? `${kpis.avg_mae_r}R` : "N/A"}
                </div>
              </div>
              <div className="rounded border border-border bg-surface p-3">
                <div className="text-[10px] text-muted">AVG MFE</div>
                <div className="mt-1 text-base font-semibold text-gain">
                  {kpis.avg_mfe_r ? `${kpis.avg_mfe_r}R` : "N/A"}
                </div>
              </div>
              <div className="rounded border border-border bg-surface p-3">
                <div className="text-[10px] text-muted">CAPTURE EFFICIENCY</div>
                <div className="mt-1 text-base font-semibold text-ink">
                  {kpis.avg_capture_efficiency_pct ? `${kpis.avg_capture_efficiency_pct}%` : "N/A"}
                </div>
              </div>
            </div>
          )}

          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-lg border border-border bg-surface p-4">
              <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted">
                Realized vs Cash-Flow-Adjusted Equity
              </h2>
              <EquityCurveChart
                data={overview.equity_curve}
                showCashAdjusted={overview.equity_curve.some(
                  (pt) => pt.event_type === "cash_movement"
                )}
              />
            </div>
            <div className="rounded-lg border border-border bg-surface p-4">
              <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted">
                Drawdown Curve (Max {kpis.max_drawdown})
              </h2>
              <DrawdownChart data={overview.equity_curve} />
            </div>
          </div>
        </div>
      )}

      {tab === "strategies" && stratData && (
        <div className="space-y-5">
          <div className="rounded-lg border border-border bg-surface p-4">
            <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted">
              Net P&amp;L by Playbook &amp; Version
            </h2>
            <SlicePnlBarChart
              items={stratData.by_strategy}
              onSelectSlice={(s) => selectSlice("Playbooks", s)}
            />
          </div>
          <SliceTable
            title="Playbooks & Versions"
            items={stratData.by_strategy}
            selectedKey={drillTitle}
            onSelect={(s) => selectSlice("Playbooks & Versions", s)}
          />
          <div className="grid gap-5 lg:grid-cols-2">
            <SliceTable
              title="Setups"
              items={stratData.by_setup}
              selectedKey={drillTitle}
              onSelect={(s) => selectSlice("Setups", s)}
            />
            <SliceTable
              title="Tags"
              items={stratData.by_tag}
              selectedKey={drillTitle}
              onSelect={(s) => selectSlice("Tags", s)}
            />
          </div>
        </div>
      )}

      {tab === "time" && timeData && (
        <div className="space-y-5">
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-lg border border-border bg-surface p-4">
              <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted">
                Net P&amp;L by Hour-of-Day
              </h2>
              <SlicePnlBarChart
                items={timeData.by_hour}
                onSelectSlice={(s) => selectSlice("Hour", s)}
              />
            </div>
            <div className="rounded-lg border border-border bg-surface p-4">
              <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted">
                Net P&amp;L by Weekday
              </h2>
              <SlicePnlBarChart
                items={timeData.by_weekday}
                onSelectSlice={(s) => selectSlice("Weekday", s)}
              />
            </div>
          </div>
          <div className="grid gap-5 lg:grid-cols-2">
            <SliceTable
              title="Market Sessions (UTC)"
              items={timeData.by_session}
              selectedKey={drillTitle}
              onSelect={(s) => selectSlice("Market Sessions (UTC)", s)}
            />
            <SliceTable
              title="Holding Period"
              items={timeData.by_hold_bucket}
              selectedKey={drillTitle}
              onSelect={(s) => selectSlice("Holding Period", s)}
            />
          </div>
        </div>
      )}

      {tab === "risk" && riskData && (
        <div className="space-y-5">
          <div className="grid gap-3 font-mono text-xs sm:grid-cols-4">
            <div className="rounded border border-border bg-surface p-3">
              <div className="text-[10px] text-muted">MAX STREAKS (W / L)</div>
              <div className="mt-1 text-base font-semibold text-ink">
                {riskData.kpis.max_consecutive_wins}W / {riskData.kpis.max_consecutive_losses}L
              </div>
            </div>
            <div className="rounded border border-border bg-surface p-3">
              <div className="text-[10px] text-muted">RECOVERY FACTOR</div>
              <div className="mt-1 text-base font-semibold text-ink">
                {riskData.kpis.recovery_factor ?? "N/A"}
              </div>
            </div>
            <div className="rounded border border-border bg-surface p-3">
              <div className="text-[10px] text-muted">AVG WIN / AVG LOSS</div>
              <div className="mt-1 text-sm font-semibold text-ink">
                {riskData.kpis.avg_win ?? "N/A"} / {riskData.kpis.avg_loss ?? "N/A"}
              </div>
            </div>
            <div className="rounded border border-border bg-surface p-3">
              <div className="text-[10px] text-muted">
                EXEC SLIPPAGE ({riskData.kpis.slippage_sample_count})
              </div>
              <div className="mt-1 text-base font-semibold text-ink">
                {riskData.kpis.avg_execution_slippage ?? "N/A"}
              </div>
            </div>
            <div className="rounded border border-border bg-surface p-3 sm:col-span-2">
              <div className="text-[10px] text-muted">
                MAE / MFE R ({riskData.kpis.excursion_sample_count ?? 0} samples)
              </div>
              <div className="mt-1 text-sm font-semibold text-ink">
                {riskData.kpis.avg_mae_r ? `${riskData.kpis.avg_mae_r}R` : "N/A"} /{" "}
                {riskData.kpis.avg_mfe_r ? `${riskData.kpis.avg_mfe_r}R` : "N/A"}
              </div>
            </div>
            <div className="rounded border border-border bg-surface p-3 sm:col-span-2">
              <div className="text-[10px] text-muted">MFE CAPTURE EFFICIENCY</div>
              <div className="mt-1 text-sm font-semibold text-ink">
                {riskData.kpis.avg_capture_efficiency_pct
                  ? `${riskData.kpis.avg_capture_efficiency_pct}%`
                  : "N/A"}
              </div>
            </div>
          </div>

          <div className="grid gap-5 lg:grid-cols-2">
            <SliceTable
              title="Direction (Long / Short)"
              items={riskData.by_direction}
              selectedKey={drillTitle}
              onSelect={(s) => selectSlice("Direction", s)}
            />
            <SliceTable
              title="Execution Grade"
              items={riskData.by_execution_grade}
              selectedKey={drillTitle}
              onSelect={(s) => selectSlice("Execution Grade", s)}
            />
            <SliceTable
              title="Accounts"
              items={riskData.by_account}
              selectedKey={drillTitle}
              onSelect={(s) => selectSlice("Accounts", s)}
            />
            <SliceTable
              title="Instruments & Provenance"
              items={[...riskData.by_instrument, ...riskData.by_provenance]}
              selectedKey={drillTitle}
              onSelect={(s) => selectSlice("Instruments & Provenance", s)}
            />
          </div>

          <div className="grid gap-5 lg:grid-cols-3">
            <SliceTable
              title="Pre-Trade Emotion"
              items={riskData.by_emotion ?? []}
              selectedKey={drillTitle}
              onSelect={(s) => selectSlice("Pre-Trade Emotion", s)}
            />
            <SliceTable
              title="Confidence Score"
              items={riskData.by_confidence ?? []}
              selectedKey={drillTitle}
              onSelect={(s) => selectSlice("Confidence Score", s)}
            />
            <SliceTable
              title="Mistake & Emotion Tags"
              items={riskData.by_mistake_tag ?? []}
              selectedKey={drillTitle}
              onSelect={(s) => selectSlice("Mistake & Emotion Tags", s)}
            />
          </div>
        </div>
      )}

      {/* Drill-down Supporting Trades Table */}
      {drillSlice && (
        <section className="rounded-lg border border-accent/40 bg-surface">
          <div className="flex items-center justify-between border-b border-border px-4 py-3">
            <div>
              <h2 className="text-sm font-semibold text-ink">
                Supporting Trades for &ldquo;{drillSlice.label}&rdquo; (
                {drillSlice.supporting_trade_ids.length})
              </h2>
              <p className="text-xs text-muted">
                Net P&amp;L: {drillSlice.net_pnl} &middot; Win Rate:{" "}
                {drillSlice.win_rate_pct ?? "N/A"}%
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                setDrillSlice(null);
                setDrillTitle(null);
              }}
              className="rounded border border-border px-2.5 py-1 text-xs text-muted hover:text-ink"
            >
              Close Drill-Down
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left font-mono text-xs">
              <thead className="border-b border-border bg-elevated text-muted">
                <tr>
                  <th className="px-4 py-2">Trade ID</th>
                  <th className="px-4 py-2">Symbol</th>
                  <th className="px-4 py-2">Side</th>
                  <th className="px-4 py-2">Net P&amp;L</th>
                  <th className="px-4 py-2">R</th>
                  <th className="px-4 py-2">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {drillTrades.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-3 text-muted">
                      Trade IDs: {drillSlice.supporting_trade_ids.join(", ")}
                    </td>
                  </tr>
                ) : (
                  drillTrades.map((t) => (
                    <tr key={t.id} className="hover:bg-elevated/50">
                      <td className="px-4 py-2">
                        <Link href={`/journal/${t.id}`} className="text-accent hover:underline">
                          {t.id.slice(-8)}
                        </Link>
                      </td>
                      <td className="px-4 py-2 font-semibold">{t.symbol}</td>
                      <td className="px-4 py-2 uppercase">{t.direction}</td>
                      <td className="px-4 py-2">
                        {t.net_pnl} {t.currency}
                      </td>
                      <td className="px-4 py-2">{t.r_multiple ? `${t.r_multiple}R` : "N/A"}</td>
                      <td className="px-4 py-2 uppercase text-muted">{t.provenance}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

export default function AnalyticsPage() {
  return <AppShell>{() => <AnalyticsContent />}</AppShell>;
}
