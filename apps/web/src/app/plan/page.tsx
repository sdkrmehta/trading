"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { RulesCoachingPanel } from "@/components/RulesCoachingPanel";
import {
  ApiError,
  convertPlanToTrade,
  createPlan,
  createStrategy,
  listAccounts,
  listInstruments,
  listPlans,
  listStrategies,
  updatePlan,
  updateStrategy,
} from "@/lib/api";
import type {
  Instrument,
  StrategyPlaybook,
  TradeDirection,
  TradePlan,
  TradingAccount,
} from "@/lib/types";

function PlanContent() {
  const [tab, setTab] = useState<"plans" | "playbooks" | "rules">("plans");

  useEffect(() => {
    if (typeof window !== "undefined") {
      const param = new URLSearchParams(window.location.search).get("tab");
      if (param === "rules" || param === "playbooks" || param === "plans") {
        setTab(param);
      }
    }
  }, []);
  const [accounts, setAccounts] = useState<TradingAccount[]>([]);
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [strategies, setStrategies] = useState<StrategyPlaybook[]>([]);
  const [plans, setPlans] = useState<TradePlan[]>([]);
  const [error, setError] = useState<string | null>(null);

  // Plan form
  const [planAcctId, setPlanAcctId] = useState("");
  const [planInstId, setPlanInstId] = useState("");
  const [planStratId, setPlanStratId] = useState("");
  const [planSide, setPlanSide] = useState<TradeDirection>("long");
  const [thesis, setThesis] = useState("");
  const [skipCriteria, setSkipCriteria] = useState("");
  const [plannedEntry, setPlannedEntry] = useState("");
  const [plannedStop, setPlannedStop] = useState("");
  const [plannedTarget, setPlannedTarget] = useState("");
  const [plannedRisk, setPlannedRisk] = useState("100");
  const [plannedSize, setPlannedSize] = useState("0.10");

  // Playbook form
  const [stratName, setStratName] = useState("");
  const [stratDesc, setStratDesc] = useState("");
  const [entryRulesRaw, setEntryRulesRaw] = useState("");
  const [invalidationRaw, setInvalidationRaw] = useState("");
  const [checklistRaw, setChecklistRaw] = useState("");

  // Playbook edit / version bump state
  const [editingStrategy, setEditingStrategy] = useState<StrategyPlaybook | null>(null);
  const [editStratName, setEditStratName] = useState("");
  const [editStratDesc, setEditStratDesc] = useState("");
  const [editEntryRulesRaw, setEditEntryRulesRaw] = useState("");
  const [editInvalidationRaw, setEditInvalidationRaw] = useState("");
  const [editChecklistRaw, setEditChecklistRaw] = useState("");

  // Conversion state
  const [convertingPlan, setConvertingPlan] = useState<TradePlan | null>(null);
  const [convExitPrice, setConvExitPrice] = useState("");

  const loadAll = useCallback(async () => {
    const [accts, insts, strats, plList] = await Promise.all([
      listAccounts(),
      listInstruments(),
      listStrategies(false),
      listPlans(),
    ]);
    setAccounts(accts);
    setInstruments(insts);
    setStrategies(strats);
    setPlans(plList);
    if (!planAcctId && accts[0]) setPlanAcctId(accts[0].id);
    if (!planInstId && insts[0]) setPlanInstId(insts[0].id);
  }, [planAcctId, planInstId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleCreatePlan = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const activeAcct = planAcctId || accounts[0]?.id;
    const activeInst = planInstId || instruments[0]?.id;
    if (!activeAcct || !activeInst) {
      setError("Create a trading account under Connections first.");
      return;
    }
    try {
      const selectedStrat = strategies.find((s) => s.id === planStratId);
      await createPlan({
        account_id: activeAcct,
        instrument_id: activeInst,
        strategy_id: planStratId || null,
        side: planSide,
        thesis,
        skip_criteria: skipCriteria,
        planned_entry: plannedEntry.trim() || null,
        planned_stop: plannedStop.trim() || null,
        planned_target: plannedTarget.trim() || null,
        planned_risk_amount: plannedRisk.trim() || null,
        planned_size: plannedSize.trim() || null,
        checklist_responses:
          selectedStrat?.checklist_items.map((item) => ({
            item_id: item.id,
            label_snapshot: item.label,
            checked: false,
            note: "",
          })) ?? [],
      });
      setThesis("");
      setSkipCriteria("");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save plan");
    }
  };

  const handleCreateStrategy = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const checklistItems = checklistRaw
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean)
        .map((label, idx) => ({ id: `chk-${idx + 1}`, label, required: true }));

      await createStrategy({
        name: stratName,
        description: stratDesc,
        entry_rules: entryRulesRaw
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
        invalidation_rules: invalidationRaw
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
        checklist_items: checklistItems,
      });
      setStratName("");
      setStratDesc("");
      setEntryRulesRaw("");
      setInvalidationRaw("");
      setChecklistRaw("");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create playbook");
    }
  };

  const handleConvert = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!convertingPlan) return;
    setError(null);
    try {
      const nowIso = new Date().toISOString();
      await convertPlanToTrade(convertingPlan.id, {
        open_time: nowIso,
        exit_price: convExitPrice.trim() || null,
        close_time: convExitPrice.trim() ? nowIso : null,
      });
      setConvertingPlan(null);
      setConvExitPrice("");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to convert plan to trade");
    }
  };

  const handleSkipPlan = async (planId: string) => {
    setError(null);
    try {
      await updatePlan(planId, { status: "skipped" });
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to skip plan");
    }
  };

  const openEditStrategy = (strategy: StrategyPlaybook) => {
    setEditingStrategy(strategy);
    setEditStratName(strategy.name);
    setEditStratDesc(strategy.description);
    setEditEntryRulesRaw(strategy.entry_rules.join("\n"));
    setEditInvalidationRaw(strategy.invalidation_rules.join("\n"));
    setEditChecklistRaw(strategy.checklist_items.map((c) => c.label).join("\n"));
  };

  const handleUpdateStrategy = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingStrategy) return;
    setError(null);
    try {
      const checklistItems = editChecklistRaw
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean)
        .map((label, idx) => ({
          id: editingStrategy.checklist_items[idx]?.id ?? `chk-${idx + 1}`,
          label,
          required: editingStrategy.checklist_items[idx]?.required ?? true,
        }));
      await updateStrategy(editingStrategy.id, {
        name: editStratName.trim() || editingStrategy.name,
        description: editStratDesc.trim(),
        entry_rules: editEntryRulesRaw
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
        invalidation_rules: editInvalidationRaw
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
        checklist_items: checklistItems,
      });
      setEditingStrategy(null);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update playbook version");
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="border-b border-border pb-4">
        <h1 className="text-xl font-semibold tracking-tight">Pre-Trade Plans &amp; Playbooks</h1>
        <p className="mt-1 text-xs text-muted">
          Define versioned strategy rules, capture pre-trade theses, and convert executed plans into trades.
        </p>
      </div>

      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => setTab("plans")}
          className={`rounded-md px-3 py-1.5 text-xs font-medium ${
            tab === "plans" ? "bg-elevated text-ink" : "text-muted hover:text-ink"
          }`}
        >
          Pre-Trade Plans ({plans.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("playbooks")}
          className={`rounded-md px-3 py-1.5 text-xs font-medium ${
            tab === "playbooks" ? "bg-elevated text-ink" : "text-muted hover:text-ink"
          }`}
        >
          Strategy Playbooks ({strategies.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("rules")}
          className={`rounded-md px-3 py-1.5 text-xs font-medium ${
            tab === "rules" ? "bg-elevated text-ink" : "text-muted hover:text-ink"
          }`}
        >
          Rules &amp; Coaching Loop
        </button>
      </div>

      {error && (
        <div role="alert" className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
          {error}
        </div>
      )}

      {tab === "plans" && (
        <div className="grid gap-6 lg:grid-cols-3">
          <form
            onSubmit={(e) => void handleCreatePlan(e)}
            className="space-y-3 rounded-lg border border-border bg-surface p-4"
          >
            <h2 className="text-sm font-semibold">New Pre-Trade Plan</h2>
            <select
              value={planAcctId}
              onChange={(e) => setPlanAcctId(e.target.value)}
              className="w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
            >
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.account_name}
                </option>
              ))}
            </select>
            <div className="grid grid-cols-2 gap-2">
              <select
                value={planInstId}
                onChange={(e) => setPlanInstId(e.target.value)}
                className="rounded border border-border bg-canvas px-2 py-1.5 text-xs"
              >
                {instruments.map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.canonical_symbol}
                  </option>
                ))}
              </select>
              <select
                value={planSide}
                onChange={(e) => setPlanSide(e.target.value as TradeDirection)}
                className="rounded border border-border bg-canvas px-2 py-1.5 text-xs"
              >
                <option value="long">Long</option>
                <option value="short">Short</option>
              </select>
            </div>
            <select
              value={planStratId}
              onChange={(e) => setPlanStratId(e.target.value)}
              className="w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
            >
              <option value="">No linked playbook</option>
              {strategies.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} (v{s.version})
                </option>
              ))}
            </select>
            <textarea
              required
              rows={2}
              placeholder="Trade thesis & setup..."
              value={thesis}
              onChange={(e) => setThesis(e.target.value)}
              className="w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
            />
            <input
              type="text"
              placeholder="What would make me skip this trade?"
              value={skipCriteria}
              onChange={(e) => setSkipCriteria(e.target.value)}
              className="w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
            />
            <div className="grid grid-cols-3 gap-2">
              <input
                type="text"
                placeholder="Entry"
                value={plannedEntry}
                onChange={(e) => setPlannedEntry(e.target.value)}
                className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
              />
              <input
                type="text"
                placeholder="Stop"
                value={plannedStop}
                onChange={(e) => setPlannedStop(e.target.value)}
                className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
              />
              <input
                type="text"
                placeholder="Target"
                value={plannedTarget}
                onChange={(e) => setPlannedTarget(e.target.value)}
                className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input
                type="text"
                placeholder="Planned Risk ($)"
                value={plannedRisk}
                onChange={(e) => setPlannedRisk(e.target.value)}
                className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
              />
              <input
                type="text"
                placeholder="Planned Size"
                value={plannedSize}
                onChange={(e) => setPlannedSize(e.target.value)}
                className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
              />
            </div>
            <button
              type="submit"
              className="w-full rounded bg-accent px-4 py-1.5 text-xs font-medium text-white hover:opacity-90"
            >
              Save Trade Plan
            </button>
          </form>

          <div className="space-y-3 lg:col-span-2">
            {plans.length === 0 ? (
              <div className="rounded-lg border border-border bg-surface p-6 text-center text-xs text-muted">
                No pre-trade plans recorded yet.
              </div>
            ) : (
              plans.map((p) => (
                <div key={p.id} className="rounded-lg border border-border bg-surface p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 font-mono text-xs">
                      <span className="font-semibold text-ink">{p.symbol}</span>
                      <span className="uppercase text-muted">{p.side}</span>
                      <span className="rounded border border-border px-1.5 py-0.5 uppercase text-accent">
                        {p.status}
                      </span>
                      {p.expected_r && (
                        <span className="text-muted">Expected {p.expected_r}R</span>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      {p.trade_id ? (
                        <Link
                          href={`/journal/${p.trade_id}`}
                          className="text-xs text-accent hover:underline"
                        >
                          View Linked Trade &rarr;
                        </Link>
                      ) : (
                        <>
                          <button
                            type="button"
                            onClick={() => void handleSkipPlan(p.id)}
                            className="rounded border border-border px-2 py-1 text-[11px] text-muted hover:text-ink"
                          >
                            Mark Skipped
                          </button>
                          <button
                            type="button"
                            onClick={() => setConvertingPlan(p)}
                            className="rounded bg-accent px-2.5 py-1 text-[11px] font-medium text-white hover:opacity-90"
                          >
                            Convert to Trade
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                  <p className="mt-2 text-xs text-ink">{p.thesis}</p>
                  {p.skip_criteria && (
                    <p className="mt-1 text-[11px] text-muted">Skip rule: {p.skip_criteria}</p>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {tab === "playbooks" && (
        <div className="grid gap-6 lg:grid-cols-3">
          <form
            onSubmit={(e) => void handleCreateStrategy(e)}
            className="space-y-3 rounded-lg border border-border bg-surface p-4"
          >
            <h2 className="text-sm font-semibold">Create Strategy Playbook</h2>
            <input
              type="text"
              required
              placeholder="Playbook Name (e.g. London Breakout)"
              value={stratName}
              onChange={(e) => setStratName(e.target.value)}
              className="w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
            />
            <textarea
              rows={2}
              placeholder="Playbook summary..."
              value={stratDesc}
              onChange={(e) => setStratDesc(e.target.value)}
              className="w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
            />
            <textarea
              rows={2}
              placeholder="Entry rules (one per line)"
              value={entryRulesRaw}
              onChange={(e) => setEntryRulesRaw(e.target.value)}
              className="w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
            />
            <textarea
              rows={2}
              placeholder="Invalidation rules (one per line)"
              value={invalidationRaw}
              onChange={(e) => setInvalidationRaw(e.target.value)}
              className="w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
            />
            <textarea
              rows={2}
              placeholder="Checklist items (one per line)"
              value={checklistRaw}
              onChange={(e) => setChecklistRaw(e.target.value)}
              className="w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
            />
            <button
              type="submit"
              className="w-full rounded bg-accent px-4 py-1.5 text-xs font-medium text-white hover:opacity-90"
            >
              Create Playbook v1
            </button>
          </form>

          <div className="space-y-3 lg:col-span-2">
            {strategies.map((s) => (
              <div key={s.id} className="rounded-lg border border-border bg-surface p-4">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-semibold text-ink">{s.name}</h3>
                    <span className="rounded bg-elevated px-1.5 py-0.5 font-mono text-[11px] text-accent">
                      v{s.version}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => openEditStrategy(s)}
                    className="rounded border border-border px-2.5 py-1 text-[11px] text-muted hover:text-ink"
                  >
                    Edit / New Version
                  </button>
                </div>
                {s.description && <p className="mt-1 text-xs text-muted">{s.description}</p>}
                {s.checklist_items.length > 0 && (
                  <ul className="mt-2 list-disc pl-5 text-xs text-ink">
                    {s.checklist_items.map((c) => (
                      <li key={c.id}>{c.label}</li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "rules" && <RulesCoachingPanel accounts={accounts} />}

      {convertingPlan && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <form
            onSubmit={(e) => void handleConvert(e)}
            className="w-full max-w-sm space-y-3 rounded-lg border border-border bg-surface p-5"
          >
            <h3 className="text-sm font-semibold">
              Convert {convertingPlan.symbol} Plan to Trade
            </h3>
            <p className="text-xs text-muted">
              Uses planned entry ({convertingPlan.planned_entry ?? "—"}) and size (
              {convertingPlan.planned_size ?? "—"}). Leave exit blank to create an open trade.
            </p>
            <input
              type="text"
              placeholder="Exit price (optional)"
              value={convExitPrice}
              onChange={(e) => setConvExitPrice(e.target.value)}
              className="w-full rounded border border-border bg-canvas px-2.5 py-1.5 font-mono text-xs"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConvertingPlan(null)}
                className="rounded border border-border px-3 py-1 text-xs text-muted"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="rounded bg-accent px-3 py-1 text-xs font-medium text-white"
              >
                Create Trade
              </button>
            </div>
          </form>
        </div>
      )}

      {editingStrategy && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <form
            onSubmit={(e) => void handleUpdateStrategy(e)}
            className="w-full max-w-md space-y-3 rounded-lg border border-border bg-surface p-5"
          >
            <h3 className="text-sm font-semibold">
              Update Playbook &rarr; v{editingStrategy.version + 1}
            </h3>
            <p className="text-xs text-muted">
              Saving creates an immutable new playbook version while preserving older trades on v
              {editingStrategy.version}.
            </p>
            <div>
              <label htmlFor="edit-strat-name" className="block text-xs text-muted">
                Playbook Name
              </label>
              <input
                id="edit-strat-name"
                type="text"
                required
                value={editStratName}
                onChange={(e) => setEditStratName(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label htmlFor="edit-strat-desc" className="block text-xs text-muted">
                Description
              </label>
              <textarea
                id="edit-strat-desc"
                rows={2}
                value={editStratDesc}
                onChange={(e) => setEditStratDesc(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label htmlFor="edit-strat-entry" className="block text-xs text-muted">
                Entry Rules (one per line)
              </label>
              <textarea
                id="edit-strat-entry"
                rows={2}
                value={editEntryRulesRaw}
                onChange={(e) => setEditEntryRulesRaw(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label htmlFor="edit-strat-invalid" className="block text-xs text-muted">
                Invalidation Rules (one per line)
              </label>
              <textarea
                id="edit-strat-invalid"
                rows={2}
                value={editInvalidationRaw}
                onChange={(e) => setEditInvalidationRaw(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label htmlFor="edit-strat-checklist" className="block text-xs text-muted">
                Checklist Items (one per line)
              </label>
              <textarea
                id="edit-strat-checklist"
                rows={2}
                value={editChecklistRaw}
                onChange={(e) => setEditChecklistRaw(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setEditingStrategy(null)}
                className="rounded border border-border px-3 py-1 text-xs text-muted"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="rounded bg-accent px-3 py-1 text-xs font-medium text-white"
              >
                Save v{editingStrategy.version + 1}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

export default function PlanPage() {
  return <AppShell>{() => <PlanContent />}</AppShell>;
}
