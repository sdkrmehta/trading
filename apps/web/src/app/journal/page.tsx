"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useState } from "react";
import { Calendar as CalendarIcon, Download, Plus } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { LogTradeModal } from "@/components/LogTradeModal";
import {
  ApiError,
  EXPORT_BACKUP_JSON_URL,
  EXPORT_TRADES_CSV_URL,
  bulkUpdateTrades,
  createStrategyGroup,
  deleteStrategyGroup,
  getCalendarMonth,
  listAccounts,
  listInstruments,
  listJournalEntries,
  listStrategies,
  listStrategyGroups,
  listTrades,
  upsertJournalEntry,
} from "@/lib/api";
import type {
  CalendarMonthResponse,
  Instrument,
  JournalEntry,
  JournalSession,
  StrategyGroup,
  StrategyGroupType,
  StrategyPlaybook,
  TradeRoundTrip,
  TradingAccount,
  UserProfile,
} from "@/lib/types";

function JournalContent({ user }: { user: UserProfile }) {
  const [tab, setTab] = useState<"trades" | "calendar" | "daily">("trades");
  const [accounts, setAccounts] = useState<TradingAccount[]>([]);
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [strategies, setStrategies] = useState<StrategyPlaybook[]>([]);
  const [trades, setTrades] = useState<TradeRoundTrip[]>([]);
  const [totalTrades, setTotalTrades] = useState(0);

  // Filters
  const [symbolFilter, setSymbolFilter] = useState("");
  const [accountFilter, setAccountFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<"" | "open" | "closed">("");
  const [tagFilter, setTagFilter] = useState("");
  const [logOpen, setLogOpen] = useState(false);

  // Calendar state
  const now = new Date();
  const [calYear, setCalYear] = useState(now.getUTCFullYear());
  const [calMonth, setCalMonth] = useState(now.getUTCMonth() + 1);
  const [calendarData, setCalendarData] = useState<CalendarMonthResponse | null>(null);

  // Daily journal state
  const [journalDate, setJournalDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [journalSession, setJournalSession] = useState<JournalSession>("daily");
  const [preparation, setPreparation] = useState("");
  const [watchlistNotes, setWatchlistNotes] = useState("");
  const [marketConditions, setMarketConditions] = useState("");
  const [emotionalState, setEmotionalState] = useState("");
  const [fatigueLevel, setFatigueLevel] = useState("3");
  const [dailyReview, setDailyReview] = useState("");
  const [lessons, setLessons] = useState("");
  const [tomorrowsFocus, setTomorrowsFocus] = useState("");
  const [violationsRaw, setViolationsRaw] = useState("");
  const [preMarketDone, setPreMarketDone] = useState(false);
  const [postMarketDone, setPostMarketDone] = useState(false);
  const [journalList, setJournalList] = useState<JournalEntry[]>([]);
  const [journalSavedMsg, setJournalSavedMsg] = useState<string | null>(null);
  const [journalError, setJournalError] = useState<string | null>(null);
  const [selectedCalDay, setSelectedCalDay] = useState<string | null>(null);

  // Multi-leg strategy grouping
  const [strategyGroups, setStrategyGroups] = useState<StrategyGroup[]>([]);
  const [selectedTradeIds, setSelectedTradeIds] = useState<string[]>([]);
  const [groupName, setGroupName] = useState("");
  const [groupType, setGroupType] = useState<StrategyGroupType>("vertical_spread");
  const [groupBusy, setGroupBusy] = useState(false);
  const [groupMsg, setGroupMsg] = useState<string | null>(null);
  const [groupError, setGroupError] = useState<string | null>(null);
  const [bulkStrategyId, setBulkStrategyId] = useState<string>("");
  const [bulkSetup, setBulkSetup] = useState("");
  const [bulkTagValue, setBulkTagValue] = useState("");
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkMsg, setBulkMsg] = useState<string | null>(null);
  const [bulkError, setBulkError] = useState<string | null>(null);

  const loadBase = useCallback(async () => {
    const [accts, insts, strats, groups] = await Promise.all([
      listAccounts(),
      listInstruments(),
      listStrategies(),
      listStrategyGroups().catch(() => []),
    ]);
    setAccounts(accts);
    setInstruments(insts);
    setStrategies(strats);
    setStrategyGroups(groups);
  }, []);

  const loadTradesList = useCallback(async () => {
    const res = await listTrades({
      account_id: accountFilter || undefined,
      symbol: symbolFilter || undefined,
      status: statusFilter,
      tag: tagFilter || undefined,
      limit: 100,
    });
    setTrades(res.items);
    setTotalTrades(res.total);
  }, [accountFilter, symbolFilter, statusFilter, tagFilter]);

  const loadCalendar = useCallback(async () => {
    const res = await getCalendarMonth({
      year: calYear,
      month: calMonth,
      account_id: accountFilter || undefined,
      timezone: user.timezone,
    });
    setCalendarData(res);
  }, [calYear, calMonth, accountFilter, user.timezone]);

  const loadJournal = useCallback(async () => {
    const rows = await listJournalEntries();
    setJournalList(rows);
    const match = rows.find((r) => r.date === journalDate && r.session === journalSession);
    if (match) {
      setPreparation(match.preparation);
      setWatchlistNotes(match.watchlist_notes);
      setMarketConditions(match.market_conditions);
      setEmotionalState(match.emotional_state);
      setFatigueLevel(match.fatigue_level ? String(match.fatigue_level) : "3");
      setDailyReview(match.daily_review);
      setLessons(match.lessons);
      setTomorrowsFocus(match.tomorrows_focus);
      setViolationsRaw(match.rule_violations.join(", "));
      setPreMarketDone(match.pre_market_checklist_done);
      setPostMarketDone(match.post_market_review_done);
    } else {
      setPreparation("");
      setWatchlistNotes("");
      setMarketConditions("");
      setEmotionalState("");
      setDailyReview("");
      setLessons("");
      setTomorrowsFocus("");
      setViolationsRaw("");
      setPreMarketDone(false);
      setPostMarketDone(false);
    }
  }, [journalDate, journalSession]);

  const toggleSelectTrade = (tradeId: string) => {
    setSelectedTradeIds((prev) =>
      prev.includes(tradeId) ? prev.filter((id) => id !== tradeId) : [...prev, tradeId]
    );
  };

  const handleCreateGroup = async (e: React.FormEvent) => {
    e.preventDefault();
    if (selectedTradeIds.length < 2 || !groupName.trim()) return;
    setGroupBusy(true);
    setGroupMsg(null);
    setGroupError(null);
    try {
      const created = await createStrategyGroup({
        name: groupName.trim(),
        group_type: groupType,
        trade_ids: selectedTradeIds,
      });
      setGroupName("");
      setSelectedTradeIds([]);
      setGroupMsg(
        `Created strategy group "${created.name}" (${created.trade_ids.length} legs).`
      );
      await Promise.all([loadBase(), loadTradesList()]);
    } catch (err) {
      setGroupError(err instanceof ApiError ? err.message : "Failed to create strategy group");
    } finally {
      setGroupBusy(false);
    }
  };

  const handleDeleteGroup = async (groupId: string) => {
    setGroupBusy(true);
    setGroupMsg(null);
    setGroupError(null);
    try {
      await deleteStrategyGroup(groupId);
      setGroupMsg("Removed multi-leg strategy group.");
      await Promise.all([loadBase(), loadTradesList()]);
    } catch (err) {
      setGroupError(err instanceof ApiError ? err.message : "Failed to remove strategy group");
    } finally {
      setGroupBusy(false);
    }
  };

  const handleBulkUpdate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (selectedTradeIds.length === 0) return;
    setBulkBusy(true);
    setBulkMsg(null);
    setBulkError(null);
    try {
      const payload: {
        trade_ids: string[];
        strategy_id?: string | null;
        setup?: string | null;
        add_tags?: { tag_type: "setup" | "custom"; value: string; source: "user" }[];
      } = { trade_ids: selectedTradeIds };
      if (bulkStrategyId) payload.strategy_id = bulkStrategyId;
      if (bulkSetup.trim()) payload.setup = bulkSetup.trim();
      if (bulkTagValue.trim()) {
        payload.add_tags = [{ tag_type: "custom", value: bulkTagValue.trim(), source: "user" }];
      }
      const res = await bulkUpdateTrades(payload);
      setBulkMsg(`Updated ${res.updated_count} trade(s).`);
      setBulkSetup("");
      setBulkTagValue("");
      await loadTradesList();
    } catch (err) {
      setBulkError(err instanceof ApiError ? err.message : "Bulk update failed");
    } finally {
      setBulkBusy(false);
    }
  };

  useEffect(() => {
    void loadBase();
  }, [loadBase]);

  useEffect(() => {
    void loadTradesList();
  }, [loadTradesList]);

  useEffect(() => {
    if (tab === "calendar") {
      void loadCalendar();
    } else if (tab === "daily") {
      void loadJournal();
    }
  }, [tab, loadCalendar, loadJournal]);

  const handleSaveJournal = async (e: React.FormEvent) => {
    e.preventDefault();
    setJournalSavedMsg(null);
    setJournalError(null);
    try {
      await upsertJournalEntry({
        date: journalDate,
        session: journalSession,
        preparation,
        watchlist_notes: watchlistNotes,
        market_conditions: marketConditions,
        emotional_state: emotionalState,
        fatigue_level: Number(fatigueLevel) || null,
        daily_review: dailyReview,
        lessons,
        tomorrows_focus: tomorrowsFocus,
        pre_market_checklist_done: preMarketDone,
        post_market_review_done: postMarketDone,
        rule_violations: violationsRaw
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      });
      setJournalSavedMsg("Session journal saved.");
      await loadJournal();
    } catch (err) {
      setJournalError(err instanceof ApiError ? err.message : "Failed to save session journal");
    }
  };

  const shiftMonth = (delta: number) => {
    const d = new Date(Date.UTC(calYear, calMonth - 1 + delta, 1));
    setCalYear(d.getUTCFullYear());
    setCalMonth(d.getUTCMonth() + 1);
  };

  const daysInMonth = new Date(Date.UTC(calYear, calMonth, 0)).getUTCDate();
  const firstWeekday = (new Date(Date.UTC(calYear, calMonth - 1, 1)).getUTCDay() + 6) % 7;
  const calByDate = new Map(calendarData?.days.map((d) => [d.date, d]) ?? []);

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-col justify-between gap-3 border-b border-border pb-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Trading Journal</h1>
          <p className="mt-1 text-xs text-muted">
            Normalized executions, round-trip trades, calendar P&amp;L, and daily psychology notes.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/connections"
            className="rounded border border-border bg-surface px-3 py-1.5 text-xs text-ink hover:bg-elevated"
          >
            Import CSV / Excel
          </Link>
          <a
            href={EXPORT_TRADES_CSV_URL}
            className="inline-flex items-center gap-1.5 rounded border border-border bg-surface px-3 py-1.5 text-xs text-ink hover:bg-elevated"
          >
            <Download className="h-3.5 w-3.5" /> CSV
          </a>
          <a
            href={EXPORT_BACKUP_JSON_URL}
            className="inline-flex items-center gap-1.5 rounded border border-border bg-surface px-3 py-1.5 text-xs text-ink hover:bg-elevated"
          >
            <Download className="h-3.5 w-3.5" /> Backup JSON
          </a>
          <button
            type="button"
            onClick={() => setLogOpen(true)}
            disabled={accounts.length === 0}
            className="inline-flex items-center gap-1.5 rounded bg-accent px-3.5 py-1.5 text-xs font-medium text-white hover:opacity-90 disabled:opacity-40"
          >
            <Plus className="h-3.5 w-3.5" /> Log Trade
          </button>
        </div>
      </div>

      <div className="flex gap-2 border-b border-border pb-2">
        {(
          [
            { id: "trades", label: `All Trades (${totalTrades})` },
            { id: "calendar", label: "Calendar" },
            { id: "daily", label: "Daily & Session Notes" },
          ] as const
        ).map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={`rounded-md px-3 py-1.5 text-xs font-medium ${
              tab === item.id
                ? "bg-elevated text-ink"
                : "text-muted hover:bg-surface hover:text-ink"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {tab === "trades" && (
        <div className="space-y-4">
          <div className="grid gap-2 rounded-lg border border-border bg-surface p-3 sm:grid-cols-4">
            <input
              type="text"
              placeholder="Filter symbol (e.g. EURUSD)"
              value={symbolFilter}
              onChange={(e) => setSymbolFilter(e.target.value)}
              className="rounded border border-border bg-canvas px-2.5 py-1.5 text-xs text-ink"
            />
            <select
              value={accountFilter}
              onChange={(e) => setAccountFilter(e.target.value)}
              className="rounded border border-border bg-canvas px-2.5 py-1.5 text-xs text-ink"
            >
              <option value="">All Accounts</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.account_name}
                </option>
              ))}
            </select>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as "" | "open" | "closed")}
              className="rounded border border-border bg-canvas px-2.5 py-1.5 text-xs text-ink"
            >
              <option value="">All Statuses</option>
              <option value="open">Open</option>
              <option value="closed">Closed</option>
            </select>
            <input
              type="text"
              placeholder="Filter tag (e.g. breakout)"
              value={tagFilter}
              onChange={(e) => setTagFilter(e.target.value)}
              className="rounded border border-border bg-canvas px-2.5 py-1.5 text-xs text-ink"
            />
          </div>

          <div className="space-y-2 rounded-lg border border-border bg-surface p-3 text-xs">
            <form
              onSubmit={(e) => void handleCreateGroup(e)}
              className="flex flex-wrap items-center gap-2"
            >
              <span className="font-mono text-[11px] text-muted">
                Multi-Leg Grouping ({selectedTradeIds.length} selected):
              </span>
              <input
                type="text"
                placeholder="Group name (e.g. SPY Bull Call)"
                value={groupName}
                onChange={(e) => setGroupName(e.target.value)}
                className="rounded border border-border bg-canvas px-2 py-1 text-xs text-ink"
              />
              <select
                aria-label="Strategy group type"
                value={groupType}
                onChange={(e) => setGroupType(e.target.value as StrategyGroupType)}
                className="rounded border border-border bg-canvas px-2 py-1 text-xs text-ink"
              >
                <option value="vertical_spread">Vertical Spread</option>
                <option value="iron_condor">Iron Condor</option>
                <option value="straddle">Straddle</option>
                <option value="strangle">Strangle</option>
                <option value="calendar">Calendar</option>
                <option value="basket">Basket</option>
                <option value="custom">Custom</option>
              </select>
              <button
                type="submit"
                disabled={groupBusy || selectedTradeIds.length < 2 || !groupName.trim()}
                className="rounded bg-accent px-3 py-1 text-xs font-medium text-white hover:opacity-90 disabled:opacity-40"
              >
                Group Selected Legs
              </button>
              {groupMsg && <span className="text-gain">{groupMsg}</span>}
              {groupError && (
                <span role="alert" className="text-loss">
                  {groupError}
                </span>
              )}
            </form>
            {selectedTradeIds.length > 0 && (
              <form
                onSubmit={(e) => void handleBulkUpdate(e)}
                className="flex flex-wrap items-center gap-2 border-t border-border pt-2"
              >
                <span className="font-mono text-[11px] text-muted">
                  Bulk Edit ({selectedTradeIds.length} selected):
                </span>
                <select
                  aria-label="Bulk strategy"
                  value={bulkStrategyId}
                  onChange={(e) => setBulkStrategyId(e.target.value)}
                  className="rounded border border-border bg-canvas px-2 py-1 text-xs text-ink"
                >
                  <option value="">Keep Strategy</option>
                  {strategies.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} (v{s.version})
                    </option>
                  ))}
                </select>
                <input
                  type="text"
                  placeholder="Bulk setup (optional)"
                  value={bulkSetup}
                  onChange={(e) => setBulkSetup(e.target.value)}
                  className="rounded border border-border bg-canvas px-2 py-1 text-xs text-ink"
                />
                <input
                  type="text"
                  placeholder="Add custom tag (optional)"
                  value={bulkTagValue}
                  onChange={(e) => setBulkTagValue(e.target.value)}
                  className="rounded border border-border bg-canvas px-2 py-1 text-xs text-ink"
                />
                <button
                  type="submit"
                  disabled={
                    bulkBusy ||
                    (!bulkStrategyId && !bulkSetup.trim() && !bulkTagValue.trim())
                  }
                  className="rounded border border-accent/50 bg-accent/15 px-3 py-1 text-xs font-medium text-accent hover:bg-accent/25 disabled:opacity-40"
                >
                  {bulkBusy ? "Updating..." : "Apply Bulk Edit"}
                </button>
                {bulkMsg && <span className="text-gain">{bulkMsg}</span>}
                {bulkError && (
                  <span role="alert" className="text-loss">
                    {bulkError}
                  </span>
                )}
              </form>
            )}
            {strategyGroups.length > 0 && (
              <div className="flex flex-wrap gap-2 pt-1">
                {strategyGroups.map((g) => (
                  <div
                    key={g.id}
                    className="inline-flex items-center gap-2 rounded border border-border bg-canvas px-2.5 py-1 font-mono text-[11px]"
                  >
                    <span className="font-semibold text-ink">{g.name}</span>
                    <span className="text-muted">
                      ({g.group_type}) &middot; {g.trade_ids.length} legs &middot; Net{" "}
                      {g.combined_net_pnl} {g.currency}
                    </span>
                    <button
                      type="button"
                      disabled={groupBusy}
                      onClick={() => void handleDeleteGroup(g.id)}
                      className="text-loss hover:underline disabled:opacity-40"
                    >
                      Ungroup
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="overflow-x-auto rounded-lg border border-border bg-surface">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border bg-elevated text-muted">
                <tr>
                  <th className="px-2 py-2 font-medium">Leg</th>
                  <th className="px-3 py-2 font-medium">Open Time</th>
                  <th className="px-3 py-2 font-medium">Symbol</th>
                  <th className="px-3 py-2 font-medium">Side</th>
                  <th className="px-3 py-2 font-medium">Qty</th>
                  <th className="px-3 py-2 font-medium">Entry &rarr; Exit</th>
                  <th className="px-3 py-2 font-medium">Fees</th>
                  <th className="px-3 py-2 font-medium">Net P&amp;L</th>
                  <th className="px-3 py-2 font-medium">R</th>
                  <th className="px-3 py-2 font-medium">Imgs</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border font-mono">
                {trades.length === 0 ? (
                  <tr>
                    <td colSpan={11} className="px-4 py-8 text-center font-sans text-muted">
                      No matching trades found.
                    </td>
                  </tr>
                ) : (
                  trades.map((trade) => {
                    const netNum = Number(trade.net_pnl);
                    const totalFees =
                      Number(trade.commission) +
                      Number(trade.swap_financing) +
                      Number(trade.other_fees) +
                      Number(trade.taxes);
                    return (
                      <tr key={trade.id} className="hover:bg-elevated/50">
                        <td className="px-2 py-2">
                          <input
                            type="checkbox"
                            aria-label={`Select trade ${trade.symbol}`}
                            checked={selectedTradeIds.includes(trade.id)}
                            onChange={() => toggleSelectTrade(trade.id)}
                          />
                        </td>
                        <td className="px-3 py-2 text-muted">
                          <Link href={`/journal/${trade.id}`} className="hover:underline">
                            {trade.open_time.slice(0, 16).replace("T", " ")}
                          </Link>
                        </td>
                        <td className="px-3 py-2 font-semibold text-ink">
                          <Link href={`/journal/${trade.id}`} className="hover:underline">
                            {trade.symbol}
                          </Link>
                          {trade.strategy_group_name && (
                            <span className="ml-1.5 rounded bg-elevated px-1.5 py-0.5 text-[10px] font-normal text-accent">
                              {trade.strategy_group_name}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2 uppercase text-muted">{trade.direction}</td>
                        <td className="px-3 py-2 text-ink">{trade.total_entry_qty}</td>
                        <td className="px-3 py-2 text-muted">
                          {trade.avg_entry_price} &rarr; {trade.avg_exit_price ?? "—"}
                        </td>
                        <td className="px-3 py-2 text-muted">{totalFees.toFixed(2)}</td>
                        <td
                          className={`px-3 py-2 font-semibold ${
                            netNum > 0 ? "text-gain" : netNum < 0 ? "text-loss" : "text-muted"
                          }`}
                        >
                          {netNum > 0 ? "+" : ""}
                          {trade.net_pnl} {trade.currency}
                        </td>
                        <td className="px-3 py-2 text-muted">
                          {trade.r_multiple ? `${trade.r_multiple}R` : "N/A"}
                        </td>
                        <td className="px-3 py-2 text-muted">{trade.screenshot_count}</td>
                        <td className="px-3 py-2 uppercase text-muted">{trade.status}</td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "calendar" && (
        <div className="space-y-4">
          <div className="flex items-center justify-between rounded-lg border border-border bg-surface p-3">
            <div className="flex items-center gap-2">
              <CalendarIcon className="h-4 w-4 text-accent" />
              <span className="font-mono text-sm font-semibold">
                {calYear}-{String(calMonth).padStart(2, "0")}
              </span>
              <span className="font-mono text-xs text-muted">({user.timezone})</span>
            </div>
            <div className="flex items-center gap-3">
              {calendarData && (
                <span className="font-mono text-xs text-ink">
                  {calendarData.total_trades} closed &middot; Net {calendarData.total_net_pnl}
                </span>
              )}
              <div className="flex gap-1">
                <button
                  type="button"
                  onClick={() => shiftMonth(-1)}
                  className="rounded border border-border bg-canvas px-2.5 py-1 text-xs hover:bg-elevated"
                >
                  Prev
                </button>
                <button
                  type="button"
                  onClick={() => shiftMonth(1)}
                  className="rounded border border-border bg-canvas px-2.5 py-1 text-xs hover:bg-elevated"
                >
                  Next
                </button>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-7 gap-2 text-xs">
            {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((day) => (
              <div key={day} className="px-2 py-1 text-center font-mono text-muted">
                {day}
              </div>
            ))}
            {Array.from({ length: firstWeekday }).map((_, i) => (
              <div key={`pad-${i}`} className="h-24 rounded border border-border/40 bg-canvas/40" />
            ))}
            {Array.from({ length: daysInMonth }).map((_, idx) => {
              const dayNum = idx + 1;
              const iso = `${calYear}-${String(calMonth).padStart(2, "0")}-${String(dayNum).padStart(2, "0")}`;
              const summary = calByDate.get(iso);
              const netNum = summary ? Number(summary.net_pnl) : 0;
              return (
                <button
                  key={iso}
                  type="button"
                  onClick={() => {
                    setSelectedCalDay(iso);
                    setJournalDate(iso);
                  }}
                  onDoubleClick={() => {
                    setJournalDate(iso);
                    setTab("daily");
                  }}
                  className={`flex h-28 flex-col justify-between rounded border p-2 text-left transition-colors hover:border-accent ${
                    selectedCalDay === iso ? "ring-1 ring-accent " : ""
                  }${
                    summary && summary.trade_count > 0
                      ? netNum > 0
                        ? "border-gain/40 bg-gain/10"
                        : netNum < 0
                          ? "border-loss/40 bg-loss/10"
                          : "border-border bg-surface"
                      : "border-border bg-surface"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1 font-mono text-[11px] text-muted">
                    <span>{dayNum}</span>
                    <div className="flex items-center gap-1">
                      {summary && summary.rule_violation_count > 0 && (
                        <span
                          className={`rounded px-1 text-[9px] font-semibold ${
                            (summary.critical_breach_count ?? 0) > 0
                              ? "bg-loss/20 text-loss"
                              : "bg-amber-500/20 text-amber-300"
                          }`}
                        >
                          BR {summary.rule_violation_count}
                        </span>
                      )}
                      {summary?.has_journal_entry && (
                        <span className="rounded bg-elevated px-1 text-[9px] text-accent">NOTE</span>
                      )}
                    </div>
                  </div>
                  {summary && summary.trade_count > 0 ? (
                    <div className="space-y-0.5 font-mono">
                      <div
                        className={`text-xs font-semibold ${
                          netNum > 0 ? "text-gain" : netNum < 0 ? "text-loss" : "text-ink"
                        }`}
                      >
                        {netNum > 0 ? "+" : ""}
                        {summary.net_pnl}
                      </div>
                      <div className="text-[10px] text-muted">
                        {summary.trade_count}T ({summary.win_count}W/{summary.loss_count}L)
                        {summary.daily_r ? ` · ${summary.daily_r}R` : ""}
                      </div>
                      <div className="flex items-center justify-between text-[9px] text-muted">
                        <span>{summary.adherence_score_pct ?? "100"}% rule</span>
                        <span>
                          {summary.pre_market_done ? "PRE✓ " : ""}
                          {summary.post_market_done ? "POST✓" : ""}
                        </span>
                      </div>
                    </div>
                  ) : (
                    <div className="text-[10px] text-muted/60">—</div>
                  )}
                </button>
              );
            })}
          </div>

          {selectedCalDay && calByDate.get(selectedCalDay) && (
            <div className="rounded-lg border border-border bg-surface p-4 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-mono font-semibold text-ink">
                  {selectedCalDay} &middot; Adherence{" "}
                  {calByDate.get(selectedCalDay)?.adherence_score_pct ?? "100"}%
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setJournalDate(selectedCalDay);
                    setTab("daily");
                  }}
                  className="text-accent hover:underline"
                >
                  Open Daily Journal &rarr;
                </button>
              </div>
              {(calByDate.get(selectedCalDay)?.breach_messages?.length ?? 0) > 0 ? (
                <ul className="mt-2 list-disc space-y-1 pl-4 text-loss">
                  {calByDate.get(selectedCalDay)?.breach_messages?.map((msg, i) => (
                    <li key={i}>{msg}</li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1 text-muted">No rule violations detected on this day.</p>
              )}
            </div>
          )}
        </div>
      )}

      {tab === "daily" && (
        <div className="grid gap-5 lg:grid-cols-3">
          <form
            onSubmit={(e) => void handleSaveJournal(e)}
            className="space-y-4 rounded-lg border border-border bg-surface p-5 lg:col-span-2"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
              <h2 className="text-sm font-semibold">Daily &amp; Session Journal</h2>
              {journalSavedMsg && <span className="text-xs text-gain">{journalSavedMsg}</span>}
              {journalError && (
                <span role="alert" className="text-xs text-loss">
                  {journalError}
                </span>
              )}
            </div>

            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="block text-xs text-muted">Date</label>
                <input
                  type="date"
                  value={journalDate}
                  onChange={(e) => setJournalDate(e.target.value)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 font-mono text-xs"
                />
              </div>
              <div>
                <label className="block text-xs text-muted">Session</label>
                <select
                  value={journalSession}
                  onChange={(e) => setJournalSession(e.target.value as JournalSession)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
                >
                  <option value="daily">Daily</option>
                  <option value="pre_market">Pre-Market</option>
                  <option value="asia">Asia</option>
                  <option value="london">London</option>
                  <option value="new_york">New York</option>
                </select>
              </div>
              <div>
                <label className="block text-xs text-muted">Fatigue (1–5)</label>
                <input
                  type="number"
                  min={1}
                  max={5}
                  value={fatigueLevel}
                  onChange={(e) => setFatigueLevel(e.target.value)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 font-mono text-xs"
                />
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-xs text-muted">Preparation &amp; Market Conditions</label>
                <textarea
                  rows={3}
                  value={preparation}
                  onChange={(e) => setPreparation(e.target.value)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-xs text-muted">Session Watchlist Notes</label>
                <textarea
                  rows={3}
                  value={watchlistNotes}
                  onChange={(e) => setWatchlistNotes(e.target.value)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
                />
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-xs text-muted">Emotional State</label>
                <input
                  type="text"
                  value={emotionalState}
                  onChange={(e) => setEmotionalState(e.target.value)}
                  placeholder="Calm, focused, impatient..."
                  className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-xs text-muted">Rule Violations (comma-separated)</label>
                <input
                  type="text"
                  value={violationsRaw}
                  onChange={(e) => setViolationsRaw(e.target.value)}
                  placeholder="Overtrading, moved stop..."
                  className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs text-muted">Daily Review &amp; Key Lesson</label>
              <textarea
                rows={3}
                value={dailyReview}
                onChange={(e) => setDailyReview(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-xs text-muted">Lesson</label>
                <input
                  type="text"
                  value={lessons}
                  onChange={(e) => setLessons(e.target.value)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-xs text-muted">Tomorrow&apos;s Focus</label>
                <input
                  type="text"
                  value={tomorrowsFocus}
                  onChange={(e) => setTomorrowsFocus(e.target.value)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
                />
              </div>
            </div>

            <div className="flex flex-wrap gap-4 text-xs">
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={preMarketDone}
                  onChange={(e) => setPreMarketDone(e.target.checked)}
                />
                Pre-Market Prep Checklist Completed
              </label>
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={postMarketDone}
                  onChange={(e) => setPostMarketDone(e.target.checked)}
                />
                Post-Market Review Completed
              </label>
            </div>

            <button
              type="submit"
              className="rounded bg-accent px-4 py-1.5 text-xs font-medium text-white hover:opacity-90"
            >
              Save Session Entry
            </button>
          </form>

          <div className="rounded-lg border border-border bg-surface p-4">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">
              Recent Entries
            </h3>
            <div className="mt-3 space-y-2">
              {journalList.length === 0 ? (
                <p className="text-xs text-muted">No daily notes saved yet.</p>
              ) : (
                journalList.map((entry) => (
                  <button
                    key={entry.id}
                    type="button"
                    onClick={() => {
                      setJournalDate(entry.date);
                      setJournalSession(entry.session);
                    }}
                    className="w-full rounded border border-border bg-canvas p-2.5 text-left text-xs hover:border-accent"
                  >
                    <div className="flex justify-between font-mono">
                      <span className="font-semibold text-ink">{entry.date}</span>
                      <span className="uppercase text-muted">{entry.session}</span>
                    </div>
                    {entry.lessons && (
                      <p className="mt-1 truncate text-muted">{entry.lessons}</p>
                    )}
                  </button>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      <LogTradeModal
        open={logOpen}
        accounts={accounts}
        instruments={instruments}
        strategies={strategies}
        onClose={() => setLogOpen(false)}
        onCreated={() => {
          void loadTradesList();
          if (tab === "calendar") void loadCalendar();
        }}
      />
    </div>
  );
}

export default function JournalPage() {
  return <AppShell>{({ user }) => <JournalContent user={user} />}</AppShell>;
}
