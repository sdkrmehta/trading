"use client";

import React, { useState } from "react";
import { Plus, Trash2, X } from "lucide-react";
import { ApiError, createManualTrade } from "@/lib/api";
import type {
  Instrument,
  StrategyPlaybook,
  TradeDirection,
  TradeRoundTrip,
  TradeTagItem,
  TradingAccount,
} from "@/lib/types";

interface LogTradeModalProps {
  open: boolean;
  accounts: TradingAccount[];
  instruments: Instrument[];
  strategies: StrategyPlaybook[];
  onClose: () => void;
  onCreated: (trade: TradeRoundTrip) => void;
}

interface FillDraft {
  side: "buy" | "sell";
  deal_entry_type: "in" | "out";
  qty: string;
  price: string;
  commission: string;
  event_time: string;
}

function defaultIsoLocal(offsetMinutes = 0): string {
  const dt = new Date(Date.now() + offsetMinutes * 60_000);
  return dt.toISOString().slice(0, 16);
}

export function LogTradeModal({
  open,
  accounts,
  instruments,
  strategies,
  onClose,
  onCreated,
}: LogTradeModalProps) {
  const [mode, setMode] = useState<"quick" | "multifill">("quick");
  const [accountId, setAccountId] = useState<string>(accounts[0]?.id ?? "");
  const [instrumentId, setInstrumentId] = useState<string>(instruments[0]?.id ?? "");
  const [strategyId, setStrategyId] = useState<string>("");
  const [direction, setDirection] = useState<TradeDirection>("long");

  // Quick mode fields
  const [qty, setQty] = useState("0.10");
  const [entryPrice, setEntryPrice] = useState("");
  const [exitPrice, setExitPrice] = useState("");
  const [openTime, setOpenTime] = useState(() => defaultIsoLocal(-60));
  const [closeTime, setCloseTime] = useState(() => defaultIsoLocal(0));
  const [commission, setCommission] = useState("0");
  const [swap, setSwap] = useState("0");

  // Multi-fill rows
  const [fills, setFills] = useState<FillDraft[]>([
    {
      side: "buy",
      deal_entry_type: "in",
      qty: "0.10",
      price: "",
      commission: "0",
      event_time: defaultIsoLocal(-60),
    },
    {
      side: "sell",
      deal_entry_type: "out",
      qty: "0.10",
      price: "",
      commission: "0",
      event_time: defaultIsoLocal(0),
    },
  ]);

  // Shared context
  const [plannedStop, setPlannedStop] = useState("");
  const [plannedTarget, setPlannedTarget] = useState("");
  const [initialRisk, setInitialRisk] = useState("");
  const [setup, setSetup] = useState("");
  const [timeframe, setTimeframe] = useState("15m");
  const [tagsRaw, setTagsRaw] = useState("");
  const [notes, setNotes] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const effectiveAccountId = accountId || accounts[0]?.id || "";
  const effectiveInstrumentId = instrumentId || instruments[0]?.id || "";

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!effectiveAccountId || !effectiveInstrumentId) {
      setError("Create at least one trading account and select an instrument first.");
      return;
    }

    setError(null);
    setSubmitting(true);

    const parsedTags: TradeTagItem[] = tagsRaw
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean)
      .map((value) => ({ tag_type: "setup" as const, value, source: "user" as const }));

    try {
      const created = await createManualTrade(
        mode === "quick"
          ? {
              account_id: effectiveAccountId,
              instrument_id: effectiveInstrumentId,
              direction,
              qty,
              entry_price: entryPrice,
              exit_price: exitPrice.trim() ? exitPrice.trim() : null,
              open_time: new Date(openTime).toISOString(),
              close_time: exitPrice.trim() ? new Date(closeTime).toISOString() : null,
              commission: commission || "0",
              swap: swap || "0",
              strategy_id: strategyId || null,
              planned_stop: plannedStop.trim() || null,
              planned_target: plannedTarget.trim() || null,
              initial_planned_risk: initialRisk.trim() || null,
              setup,
              timeframe,
              notes,
              tags: parsedTags,
            }
          : {
              account_id: effectiveAccountId,
              instrument_id: effectiveInstrumentId,
              executions: fills.map((f) => ({
                side: f.side,
                deal_entry_type: f.deal_entry_type,
                qty: f.qty,
                price: f.price,
                commission: f.commission || "0",
                event_time: new Date(f.event_time).toISOString(),
              })),
              strategy_id: strategyId || null,
              planned_stop: plannedStop.trim() || null,
              planned_target: plannedTarget.trim() || null,
              initial_planned_risk: initialRisk.trim() || null,
              setup,
              timeframe,
              notes,
              tags: parsedTags,
            }
      );
      onCreated(created);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save trade");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-lg border border-border bg-surface p-5">
        <div className="flex items-center justify-between border-b border-border pb-3">
          <div>
            <h2 className="text-base font-semibold text-ink">Log Manual Trade</h2>
            <p className="text-xs text-muted">
              Generates normalized execution records and reconstructs P&amp;L deterministically.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="rounded p-1 text-muted hover:bg-elevated hover:text-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 flex gap-2">
          <button
            type="button"
            onClick={() => setMode("quick")}
            className={`rounded px-3 py-1.5 text-xs font-medium ${
              mode === "quick"
                ? "bg-accent text-white"
                : "border border-border bg-canvas text-muted"
            }`}
          >
            Quick Round-Trip
          </button>
          <button
            type="button"
            onClick={() => setMode("multifill")}
            className={`rounded px-3 py-1.5 text-xs font-medium ${
              mode === "multifill"
                ? "bg-accent text-white"
                : "border border-border bg-canvas text-muted"
            }`}
          >
            Multi-Fill Ledger
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-4">
          {error && (
            <div
              role="alert"
              className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss"
            >
              {error}
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label className="block text-xs font-medium text-muted">Account</label>
              <select
                value={effectiveAccountId}
                onChange={(e) => setAccountId(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs text-ink"
              >
                {accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.account_name} ({a.accounting_mode})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-muted">Instrument</label>
              <select
                value={effectiveInstrumentId}
                onChange={(e) => setInstrumentId(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs text-ink"
              >
                {instruments.map((inst) => (
                  <option key={inst.id} value={inst.id}>
                    {inst.canonical_symbol} ({inst.asset_class})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-muted">Strategy Playbook</label>
              <select
                value={strategyId}
                onChange={(e) => setStrategyId(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs text-ink"
              >
                <option value="">None</option>
                {strategies.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} (v{s.version})
                  </option>
                ))}
              </select>
            </div>
          </div>

          {mode === "quick" ? (
            <div className="space-y-3 rounded border border-border bg-canvas p-3">
              <div className="grid gap-3 sm:grid-cols-4">
                <div>
                  <label className="block text-xs text-muted">Direction</label>
                  <select
                    value={direction}
                    onChange={(e) => setDirection(e.target.value as TradeDirection)}
                    className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5 text-xs"
                  >
                    <option value="long">Long</option>
                    <option value="short">Short</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs text-muted">Quantity / Lots</label>
                  <input
                    type="text"
                    required
                    value={qty}
                    onChange={(e) => setQty(e.target.value)}
                    className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs text-muted">Entry Price</label>
                  <input
                    type="text"
                    required
                    value={entryPrice}
                    onChange={(e) => setEntryPrice(e.target.value)}
                    placeholder="1.0800"
                    className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs text-muted">Exit Price (blank = Open)</label>
                  <input
                    type="text"
                    value={exitPrice}
                    onChange={(e) => setExitPrice(e.target.value)}
                    placeholder="1.0850"
                    className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5 font-mono text-xs"
                  />
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-4">
                <div>
                  <label className="block text-xs text-muted">Open Time</label>
                  <input
                    type="datetime-local"
                    required
                    value={openTime}
                    onChange={(e) => setOpenTime(e.target.value)}
                    className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs text-muted">Close Time</label>
                  <input
                    type="datetime-local"
                    value={closeTime}
                    disabled={!exitPrice.trim()}
                    onChange={(e) => setCloseTime(e.target.value)}
                    className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5 font-mono text-xs disabled:opacity-50"
                  />
                </div>
                <div>
                  <label className="block text-xs text-muted">Commission</label>
                  <input
                    type="text"
                    value={commission}
                    onChange={(e) => setCommission(e.target.value)}
                    className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs text-muted">Swap / Financing</label>
                  <input
                    type="text"
                    value={swap}
                    onChange={(e) => setSwap(e.target.value)}
                    className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5 font-mono text-xs"
                  />
                </div>
              </div>
            </div>
          ) : (
            <div className="space-y-2 rounded border border-border bg-canvas p-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-muted">Execution Fills</span>
                <button
                  type="button"
                  onClick={() =>
                    setFills((prev) => [
                      ...prev,
                      {
                        side: "sell",
                        deal_entry_type: "out",
                        qty: "0.10",
                        price: "",
                        commission: "0",
                        event_time: defaultIsoLocal(0),
                      },
                    ])
                  }
                  className="inline-flex items-center gap-1 rounded border border-border bg-surface px-2 py-1 text-xs hover:bg-elevated"
                >
                  <Plus className="h-3 w-3" /> Add Fill
                </button>
              </div>
              {fills.map((fill, idx) => (
                <div key={idx} className="grid grid-cols-12 items-center gap-2">
                  <select
                    value={fill.side}
                    onChange={(e) =>
                      setFills((prev) =>
                        prev.map((f, i) =>
                          i === idx ? { ...f, side: e.target.value as "buy" | "sell" } : f
                        )
                      )
                    }
                    className="col-span-2 rounded border border-border bg-surface px-1.5 py-1 text-xs"
                  >
                    <option value="buy">Buy</option>
                    <option value="sell">Sell</option>
                  </select>
                  <select
                    value={fill.deal_entry_type}
                    onChange={(e) =>
                      setFills((prev) =>
                        prev.map((f, i) =>
                          i === idx
                            ? { ...f, deal_entry_type: e.target.value as "in" | "out" }
                            : f
                        )
                      )
                    }
                    className="col-span-2 rounded border border-border bg-surface px-1.5 py-1 text-xs"
                  >
                    <option value="in">In</option>
                    <option value="out">Out</option>
                  </select>
                  <input
                    type="text"
                    required
                    placeholder="Qty"
                    value={fill.qty}
                    onChange={(e) =>
                      setFills((prev) =>
                        prev.map((f, i) => (i === idx ? { ...f, qty: e.target.value } : f))
                      )
                    }
                    className="col-span-2 rounded border border-border bg-surface px-1.5 py-1 font-mono text-xs"
                  />
                  <input
                    type="text"
                    required
                    placeholder="Price"
                    value={fill.price}
                    onChange={(e) =>
                      setFills((prev) =>
                        prev.map((f, i) => (i === idx ? { ...f, price: e.target.value } : f))
                      )
                    }
                    className="col-span-2 rounded border border-border bg-surface px-1.5 py-1 font-mono text-xs"
                  />
                  <input
                    type="datetime-local"
                    required
                    value={fill.event_time}
                    onChange={(e) =>
                      setFills((prev) =>
                        prev.map((f, i) => (i === idx ? { ...f, event_time: e.target.value } : f))
                      )
                    }
                    className="col-span-3 rounded border border-border bg-surface px-1.5 py-1 font-mono text-[11px]"
                  />
                  <button
                    type="button"
                    disabled={fills.length <= 1}
                    onClick={() => setFills((prev) => prev.filter((_, i) => i !== idx))}
                    className="col-span-1 flex justify-center text-muted hover:text-loss disabled:opacity-30"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label className="block text-xs text-muted">Planned Stop</label>
              <input
                type="text"
                value={plannedStop}
                onChange={(e) => setPlannedStop(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
              />
            </div>
            <div>
              <label className="block text-xs text-muted">Planned Target</label>
              <input
                type="text"
                value={plannedTarget}
                onChange={(e) => setPlannedTarget(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
              />
            </div>
            <div>
              <label className="block text-xs text-muted">Initial Risk ($)</label>
              <input
                type="text"
                value={initialRisk}
                onChange={(e) => setInitialRisk(e.target.value)}
                placeholder="100"
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
              />
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label className="block text-xs text-muted">Setup Label</label>
              <input
                type="text"
                value={setup}
                onChange={(e) => setSetup(e.target.value)}
                placeholder="Breakout / Retest"
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block text-xs text-muted">Timeframe</label>
              <input
                type="text"
                value={timeframe}
                onChange={(e) => setTimeframe(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
              />
            </div>
            <div>
              <label className="block text-xs text-muted">Tags (comma-separated)</label>
              <input
                type="text"
                value={tagsRaw}
                onChange={(e) => setTagsRaw(e.target.value)}
                placeholder="london, breakout"
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 text-xs"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs text-muted">Trade Notes</label>
            <textarea
              rows={2}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
              placeholder="Execution notes, thesis, or market context..."
            />
          </div>

          <div className="flex justify-end gap-2 border-t border-border pt-3">
            <button
              type="button"
              onClick={onClose}
              className="rounded border border-border bg-canvas px-4 py-1.5 text-xs text-muted hover:text-ink"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded bg-accent px-4 py-1.5 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              {submitting ? "Saving..." : "Save Trade"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
