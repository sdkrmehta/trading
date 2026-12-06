"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Flame, ShieldAlert, Trash2 } from "lucide-react";
import {
  ApiError,
  createRuleSet,
  deleteRuleSet,
  evaluateCoachingLoop,
  listRules,
  updateRuleSet,
} from "@/lib/api";
import type { CoachingLoopSummary, TradingAccount, TradingRuleSet } from "@/lib/types";

export function RulesCoachingPanel({ accounts }: { accounts: TradingAccount[] }) {
  const [daysWindow, setDaysWindow] = useState<number>(30);
  const [accountId, setAccountId] = useState("");
  const [rules, setRules] = useState<TradingRuleSet[]>([]);
  const [summary, setSummary] = useState<CoachingLoopSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Rule builder state
  const [name, setName] = useState("Live Discipline Guardrails");
  const [ruleAccountId, setRuleAccountId] = useState("");
  const [maxDailyLoss, setMaxDailyLoss] = useState("250");
  const [maxTradesPerDay, setMaxTradesPerDay] = useState("4");
  const [maxConsecLosses, setMaxConsecLosses] = useState("2");
  const [maxRiskPerTrade, setMaxRiskPerTrade] = useState("100");
  const [maxTotalDrawdown, setMaxTotalDrawdown] = useState("");
  const [maxTrailingDrawdown, setMaxTrailingDrawdown] = useState("");
  const [maxBestDayProfitSharePct, setMaxBestDayProfitSharePct] = useState("");
  const [weeklyTarget, setWeeklyTarget] = useState("500");
  const [reqStop, setReqStop] = useState(true);
  const [reqRisk, setReqRisk] = useState(true);
  const [reqPlaybook, setReqPlaybook] = useState(false);
  const [reqChecklist, setReqChecklist] = useState(false);
  const [reqPostReview, setReqPostReview] = useState(true);
  const [reqJournal, setReqJournal] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [rList, ev] = await Promise.all([
        listRules(accountId || undefined),
        evaluateCoachingLoop({
          days: daysWindow,
          account_id: accountId || undefined,
        }),
      ]);
      setRules(rList);
      setSummary(ev);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load coaching loop");
    } finally {
      setLoading(false);
    }
  }, [daysWindow, accountId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleCreateRule = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    try {
      await createRuleSet({
        name: name.trim(),
        account_id: ruleAccountId || null,
        max_daily_loss: maxDailyLoss.trim() || null,
        max_trades_per_day: maxTradesPerDay.trim() ? Number(maxTradesPerDay) : null,
        max_consecutive_losses_per_day: maxConsecLosses.trim()
          ? Number(maxConsecLosses)
          : null,
        max_risk_per_trade: maxRiskPerTrade.trim() || null,
        max_total_drawdown: maxTotalDrawdown.trim() || null,
        max_trailing_drawdown: maxTrailingDrawdown.trim() || null,
        max_best_day_profit_share_pct: maxBestDayProfitSharePct.trim() || null,
        weekly_pnl_target: weeklyTarget.trim() || null,
        require_stop_loss: reqStop,
        require_initial_risk: reqRisk,
        require_playbook: reqPlaybook,
        require_pre_trade_checklist: reqChecklist,
        require_post_trade_review: reqPostReview,
        require_daily_journal: reqJournal,
      });
      setNotice("Versioned trading guardrail rule set saved and evaluated.");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save rule set");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface p-3 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-ink">Coaching Window:</span>
          {[7, 14, 30].map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => setDaysWindow(d)}
              className={`rounded px-2.5 py-1 font-mono ${
                daysWindow === d ? "bg-accent text-white" : "border border-border bg-canvas text-muted"
              }`}
            >
              {d}d
            </button>
          ))}
          <select
            aria-label="Filter coaching account"
            value={accountId}
            onChange={(e) => setAccountId(e.target.value)}
            className="rounded border border-border bg-canvas px-2.5 py-1 text-ink"
          >
            <option value="">All Accounts</option>
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {a.account_name}
              </option>
            ))}
          </select>
        </div>
        {summary && (
          <span className="font-mono text-[11px] text-muted">
            {summary.date_from} &rarr; {summary.date_to} ({summary.display_timezone})
          </span>
        )}
      </div>

      {error && (
        <div role="alert" className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded border border-gain/40 bg-gain/10 px-3 py-2 text-xs text-gain">
          {notice}
        </div>
      )}

      {summary && (
        <>
          <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-[11px] uppercase text-muted">Adherence Score</div>
              <div className="mt-1 font-mono text-2xl font-semibold text-ink">
                {summary.overall_adherence_score_pct}%
              </div>
              <div className="mt-1 font-mono text-[11px] text-muted">
                {summary.green_days_no_breach}/{summary.total_trading_days} clean trading days
              </div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="flex items-center gap-1.5 text-[11px] uppercase text-muted">
                <Flame className="h-3.5 w-3.5 text-accent" />
                Clean-Day Streak
              </div>
              <div className="mt-1 font-mono text-2xl font-semibold text-gain">
                {summary.current_clean_day_streak}d
              </div>
              <div className="mt-1 font-mono text-[11px] text-muted">
                Best in window: {summary.best_clean_day_streak}d
              </div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="flex items-center gap-1.5 text-[11px] uppercase text-muted">
                <ShieldAlert className="h-3.5 w-3.5 text-loss" />
                Rule Breaches
              </div>
              <div
                className={`mt-1 font-mono text-2xl font-semibold ${
                  summary.critical_breaches > 0 ? "text-loss" : "text-ink"
                }`}
              >
                {summary.total_breaches}
              </div>
              <div className="mt-1 font-mono text-[11px] text-muted">
                {summary.critical_breaches} critical &middot;{" "}
                {summary.total_breaches - summary.critical_breaches} warnings
              </div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="text-[11px] uppercase text-muted">Habits &amp; Weekly P&amp;L</div>
              <div className="mt-1 font-mono text-lg font-semibold text-ink">
                {summary.weekly_pnl}
                {summary.weekly_pnl_target ? ` / ${summary.weekly_pnl_target}` : ""}
              </div>
              <div className="mt-1 font-mono text-[11px] text-muted">
                Pre: {summary.habit_completion.pre_market_pct ?? "—"}% &middot; Rev:{" "}
                {summary.habit_completion.post_review_pct ?? "—"}%
              </div>
            </div>
          </section>

          <section className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-lg border border-border bg-surface p-4 text-xs">
              <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink">
                <CheckCircle2 className="h-4 w-4 text-accent" />
                Prioritized Coaching Action Items
              </h3>
              <ul className="mt-2 list-disc space-y-1.5 pl-4 text-ink">
                {summary.action_items.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4 text-xs">
              <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink">
                <AlertTriangle className="h-4 w-4 text-amber-400" />
                Top Repeated Rule Breaches
              </h3>
              {summary.top_violated_rules.length === 0 ? (
                <p className="mt-2 text-muted">Zero rule violations in this window.</p>
              ) : (
                <ul className="mt-2 space-y-1.5 font-mono">
                  {summary.top_violated_rules.map((r) => (
                    <li
                      key={r.rule_code}
                      className="flex items-center justify-between rounded border border-border bg-canvas px-2.5 py-1.5"
                    >
                      <span className="font-sans text-ink">{r.label}</span>
                      <span className="font-semibold text-loss">{r.count}x</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <form
          onSubmit={(e) => void handleCreateRule(e)}
          className="space-y-3 rounded-lg border border-border bg-surface p-4 text-xs"
        >
          <h3 className="text-sm font-semibold">New Guardrail Rule Set</h3>
          <input
            type="text"
            required
            placeholder="Rule set name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full rounded border border-border bg-canvas px-2.5 py-1.5"
          />
          <select
            value={ruleAccountId}
            onChange={(e) => setRuleAccountId(e.target.value)}
            className="w-full rounded border border-border bg-canvas px-2.5 py-1.5"
          >
            <option value="">Global (All Accounts)</option>
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                Override: {a.account_name}
              </option>
            ))}
          </select>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-[11px] text-muted">Max Daily Loss ($)</label>
              <input
                type="text"
                value={maxDailyLoss}
                onChange={(e) => setMaxDailyLoss(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono"
              />
            </div>
            <div>
              <label className="block text-[11px] text-muted">Max Trades / Day</label>
              <input
                type="text"
                value={maxTradesPerDay}
                onChange={(e) => setMaxTradesPerDay(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono"
              />
            </div>
            <div>
              <label className="block text-[11px] text-muted">Max Consec Losses</label>
              <input
                type="text"
                value={maxConsecLosses}
                onChange={(e) => setMaxConsecLosses(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono"
              />
            </div>
            <div>
              <label className="block text-[11px] text-muted">Max Risk / Trade ($)</label>
              <input
                type="text"
                value={maxRiskPerTrade}
                onChange={(e) => setMaxRiskPerTrade(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono"
              />
            </div>
          </div>

          <div>
            <label className="block text-[11px] text-muted">Weekly P&amp;L Goal ($)</label>
            <input
              type="text"
              value={weeklyTarget}
              onChange={(e) => setWeeklyTarget(e.target.value)}
              className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono"
            />
          </div>
          <div>
            <label className="block text-[11px] text-muted">Total Drawdown Cap ($)</label>
            <input
              type="text"
              placeholder="Optional"
              value={maxTotalDrawdown}
              onChange={(e) => setMaxTotalDrawdown(e.target.value)}
              className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono"
            />
          </div>
          <div>
            <label className="block text-[11px] text-muted">Trailing Drawdown Cap ($)</label>
            <input
              type="text"
              placeholder="Optional"
              value={maxTrailingDrawdown}
              onChange={(e) => setMaxTrailingDrawdown(e.target.value)}
              className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono"
            />
          </div>
          <div>
            <label className="block text-[11px] text-muted">Best-Day Profit Share (%)</label>
            <input
              type="text"
              placeholder="e.g. 30"
              value={maxBestDayProfitSharePct}
              onChange={(e) => setMaxBestDayProfitSharePct(e.target.value)}
              className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono"
            />
          </div>

          <div className="grid grid-cols-2 gap-2 pt-1 text-[11px]">
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={reqStop} onChange={(e) => setReqStop(e.target.checked)} />
              Require Stop Loss
            </label>
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={reqRisk} onChange={(e) => setReqRisk(e.target.checked)} />
              Require Initial Risk
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={reqPlaybook}
                onChange={(e) => setReqPlaybook(e.target.checked)}
              />
              Require Playbook
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={reqChecklist}
                onChange={(e) => setReqChecklist(e.target.checked)}
              />
              Require Checklist
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={reqPostReview}
                onChange={(e) => setReqPostReview(e.target.checked)}
              />
              Require Post-Review
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={reqJournal}
                onChange={(e) => setReqJournal(e.target.checked)}
              />
              Require Daily Journal
            </label>
          </div>

          <button
            type="submit"
            className="w-full rounded bg-accent px-4 py-2 font-medium text-white hover:opacity-90"
          >
            Save Rule Set
          </button>
        </form>

        <div className="space-y-4 lg:col-span-2">
          <div className="rounded-lg border border-border bg-surface p-4 text-xs">
            <h3 className="text-sm font-semibold">Configured Rule Sets ({rules.length})</h3>
            <div className="mt-3 space-y-2">
              {rules.length === 0 && !loading ? (
                <p className="text-muted">
                  No guardrail rule sets created yet. Add one on the left to start scoring days automatically.
                </p>
              ) : (
                rules.map((r) => (
                  <div
                    key={r.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded border border-border bg-canvas p-3"
                  >
                    <div>
                      <div className="font-semibold text-ink">
                        {r.name}{" "}
                        <span className="ml-1 font-mono text-[10px] text-accent">
                          {r.is_active ? "ACTIVE" : "PAUSED"}
                        </span>
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-muted">
                        Loss cap: {r.max_daily_loss ?? "—"} &middot; Max trades:{" "}
                        {r.max_trades_per_day ?? "—"} &middot; Max risk/trade:{" "}
                        {r.max_risk_per_trade ?? "—"} &middot; Target: {r.weekly_pnl_target ?? "—"}
                        {(r.max_total_drawdown || r.max_trailing_drawdown || r.max_best_day_profit_share_pct) && (
                          <>
                            {" "}&middot; Total DD: {r.max_total_drawdown ?? "—"} &middot; Trailing DD:{" "}
                            {r.max_trailing_drawdown ?? "—"} &middot; Consistency:{" "}
                            {r.max_best_day_profit_share_pct ? `${r.max_best_day_profit_share_pct}%` : "—"}
                          </>
                        )}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          void updateRuleSet(r.id, { is_active: !r.is_active }).then(() => loadAll())
                        }
                        className="rounded border border-border px-2 py-1 text-[11px] hover:bg-elevated"
                      >
                        {r.is_active ? "Pause" : "Activate"}
                      </button>
                      <button
                        type="button"
                        aria-label="Delete rule set"
                        onClick={() => void deleteRuleSet(r.id).then(() => loadAll())}
                        className="text-muted hover:text-loss"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          {summary && (
            <div className="rounded-lg border border-border bg-surface p-4 text-xs">
              <h3 className="text-sm font-semibold">Daily Breach Log</h3>
              <div className="mt-3 space-y-2">
                {summary.day_evaluations
                  .filter((d) => d.breaches.length > 0)
                  .reverse()
                  .map((day) => (
                    <div key={day.date} className="rounded border border-border bg-canvas p-3">
                      <div className="flex items-center justify-between font-mono text-[11px]">
                        <span className="font-semibold text-ink">{day.date}</span>
                        <span className="text-loss">
                          {day.breach_count} breaches &middot; Adherence {day.adherence_score_pct}%
                        </span>
                      </div>
                      <ul className="mt-1.5 space-y-1">
                        {day.breaches.map((b, i) => (
                          <li key={i} className="flex items-center justify-between gap-2 text-[11px]">
                            <span
                              className={
                                b.severity === "critical" ? "text-loss" : "text-amber-300"
                              }
                            >
                              [{b.rule_code}] {b.message}
                            </span>
                            {b.trade_id && (
                              <Link
                                href={`/journal/${b.trade_id}`}
                                className="shrink-0 font-mono text-accent hover:underline"
                              >
                                View Trade
                              </Link>
                            )}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                {summary.day_evaluations.every((d) => d.breaches.length === 0) && (
                  <p className="text-muted">No rule breaches logged in the active window.</p>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
