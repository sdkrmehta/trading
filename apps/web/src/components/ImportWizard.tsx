"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RotateCcw, Upload } from "lucide-react";
import {
  ApiError,
  commitImport,
  listImportBatches,
  previewImport,
  rollbackImportBatch,
} from "@/lib/api";
import type {
  DecimalFormat,
  ImportBatch,
  ImportPreset,
  ImportPreviewResponse,
  TradingAccount,
} from "@/lib/types";

const MAPPABLE_FIELDS = [
  "event_time",
  "symbol",
  "side",
  "deal_entry_type",
  "qty",
  "price",
  "commission",
  "swap",
  "broker_reported_pnl",
  "external_deal_id",
  "position_key",
  "note",
];

interface ImportWizardProps {
  accounts: TradingAccount[];
  onImported?: () => void;
}

export function ImportWizard({ accounts, onImported }: ImportWizardProps) {
  const [accountId, setAccountId] = useState(accounts[0]?.id ?? "");
  const [preset, setPreset] = useState<ImportPreset>("auto");
  const [sourceTimezone, setSourceTimezone] = useState("UTC");
  const [decimalFormat, setDecimalFormat] = useState<DecimalFormat>("dot");
  const [sheetName, setSheetName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [expectedNetPnl, setExpectedNetPnl] = useState("");
  const [expectedCommission, setExpectedCommission] = useState("");
  const [expectedSwap, setExpectedSwap] = useState("");
  const [expectedCashFlow, setExpectedCashFlow] = useState("");

  const [preview, setPreview] = useState<ImportPreviewResponse | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [batches, setBatches] = useState<ImportBatch[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const effectiveAccountId = accountId || accounts[0]?.id || "";

  const loadBatches = useCallback(async () => {
    try {
      const rows = await listImportBatches();
      setBatches(rows);
    } catch {
      // Ignore if unauthenticated or unavailable during SSR
    }
  }, []);

  useEffect(() => {
    void loadBatches();
  }, [loadBatches]);

  const buildExpectedTotals = () => {
    const out = {
      ...(expectedNetPnl.trim() ? { expected_net_pnl: expectedNetPnl.trim() } : {}),
      ...(expectedCommission.trim() ? { expected_commission: expectedCommission.trim() } : {}),
      ...(expectedSwap.trim() ? { expected_swap: expectedSwap.trim() } : {}),
      ...(expectedCashFlow.trim() ? { expected_cash_flow: expectedCashFlow.trim() } : {}),
    };
    return Object.keys(out).length > 0 ? out : undefined;
  };

  const handlePreview = async (customMap?: Record<string, string>) => {
    if (!file || !effectiveAccountId) {
      setError("Select a trading account and a CSV/XLSX file first.");
      return;
    }
    setError(null);
    setSuccessMsg(null);
    setBusy(true);
    try {
      const res = await previewImport({
        file,
        account_id: effectiveAccountId,
        preset,
        source_timezone: sourceTimezone,
        decimal_format: decimalFormat,
        sheet_name: sheetName || undefined,
        mapping: customMap,
        expected_totals: buildExpectedTotals(),
      });
      setPreview(res);
      setMapping(res.suggested_mapping);
      if (res.selected_sheet && !sheetName) {
        setSheetName(res.selected_sheet);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Import preview failed");
    } finally {
      setBusy(false);
    }
  };

  const handleCommit = async () => {
    if (!file || !effectiveAccountId) return;
    setError(null);
    setSuccessMsg(null);
    setBusy(true);
    try {
      const batch = await commitImport({
        file,
        account_id: effectiveAccountId,
        preset,
        source_timezone: sourceTimezone,
        decimal_format: decimalFormat,
        sheet_name: sheetName || undefined,
        mapping: Object.keys(mapping).length > 0 ? mapping : undefined,
        expected_totals: buildExpectedTotals(),
      });
      setSuccessMsg(
        `Committed batch "${batch.filename}": ${batch.imported_executions_count} executions, ` +
          `${batch.imported_cash_count} cash movements, ${batch.reconstructed_trades_count} round-trips, ` +
          `${batch.skipped_duplicate_count} duplicates skipped.`
      );
      setPreview(null);
      await loadBatches();
      onImported?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Import commit failed");
    } finally {
      setBusy(false);
    }
  };

  const handleRollback = async (batchId: string) => {
    setError(null);
    setSuccessMsg(null);
    try {
      await rollbackImportBatch(batchId);
      setSuccessMsg("Batch rolled back and trades reconstructed cleanly.");
      await loadBatches();
      onImported?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Rollback failed");
    }
  };

  return (
    <section className="space-y-4 rounded-lg border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
        <div>
          <h2 className="text-sm font-semibold">CSV / Excel Importer &amp; Reconciliation</h2>
          <p className="text-xs text-muted">
            Supports Exness MT5 deals, generic execution logs, and closed round-trip CSV/XLSX files with deduplication and rollback.
          </p>
        </div>
        <span className="rounded border border-border bg-elevated px-2 py-0.5 font-mono text-[10px] text-accent">
          PHASE 1B LIVE
        </span>
      </div>

      {error && (
        <div role="alert" className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
          {error}
        </div>
      )}
      {successMsg && (
        <div className="rounded border border-gain/40 bg-gain/10 px-3 py-2 text-xs text-gain">
          {successMsg}
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-4">
        <div>
          <label className="block text-[11px] text-muted">Target Account</label>
          <select
            value={effectiveAccountId}
            onChange={(e) => setAccountId(e.target.value)}
            className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 text-xs"
          >
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {a.account_name} ({a.accounting_mode})
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="block text-[11px] text-muted">Format Preset</label>
          <select
            value={preset}
            onChange={(e) => setPreset(e.target.value as ImportPreset)}
            className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 text-xs"
          >
            <option value="auto">Auto-Detect</option>
            <option value="exness_mt5_deals">Exness / MT5 Deals</option>
            <option value="generic_executions">Generic Executions</option>
            <option value="generic_roundtrips">Generic Round-Trips</option>
          </select>
        </div>
        <div>
          <label className="block text-[11px] text-muted">Source Timezone</label>
          <input
            type="text"
            value={sourceTimezone}
            onChange={(e) => setSourceTimezone(e.target.value)}
            placeholder="UTC"
            className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
          />
        </div>
        <div>
          <label className="block text-[11px] text-muted">Decimal Separator</label>
          <select
            value={decimalFormat}
            onChange={(e) => setDecimalFormat(e.target.value as DecimalFormat)}
            className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 text-xs"
          >
            <option value="dot">Dot (1,234.56)</option>
            <option value="comma">Comma (1.234,56)</option>
          </select>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-4">
        <input
          type="text"
          placeholder="Statement Net P&L (optional)"
          value={expectedNetPnl}
          onChange={(e) => setExpectedNetPnl(e.target.value)}
          className="rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
        />
        <input
          type="text"
          placeholder="Expected Commission"
          value={expectedCommission}
          onChange={(e) => setExpectedCommission(e.target.value)}
          className="rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
        />
        <input
          type="text"
          placeholder="Expected Swap"
          value={expectedSwap}
          onChange={(e) => setExpectedSwap(e.target.value)}
          className="rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
        />
        <input
          type="text"
          placeholder="Expected Cash Flow"
          value={expectedCashFlow}
          onChange={(e) => setExpectedCashFlow(e.target.value)}
          className="rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
        />
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <label className="inline-flex cursor-pointer items-center gap-2 rounded border border-dashed border-border bg-canvas px-3 py-2 text-xs text-ink hover:border-accent">
          <Upload className="h-3.5 w-3.5 text-accent" />
          <span>{file ? file.name : "Choose .csv or .xlsx file"}</span>
          <input
            type="file"
            accept=".csv,.tsv,.txt,.xlsx,.xlsm"
            className="hidden"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setPreview(null);
            }}
          />
        </label>
        <button
          type="button"
          disabled={busy || !file || !effectiveAccountId}
          onClick={() => void handlePreview()}
          className="rounded bg-elevated px-4 py-2 text-xs font-medium text-ink hover:bg-border disabled:opacity-40"
        >
          {busy ? "Processing..." : "Preview & Map"}
        </button>
      </div>

      {preview && (
        <div className="space-y-4 rounded border border-border bg-canvas p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="font-mono text-xs text-ink">
              Preset: <span className="text-accent">{preview.detected_preset}</span> &middot;{" "}
              {preview.computed_totals.execution_rows} executions &middot;{" "}
              {preview.computed_totals.cash_movement_rows} cash &middot;{" "}
              {preview.computed_totals.duplicate_rows} duplicates &middot;{" "}
              {preview.computed_totals.error_rows} errors
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => void handlePreview(mapping)}
                className="rounded border border-border bg-surface px-3 py-1 text-xs text-ink hover:bg-elevated"
              >
                Re-Preview Mapping
              </button>
              <button
                type="button"
                disabled={
                  busy ||
                  (preview.computed_totals.execution_rows === 0 &&
                    preview.computed_totals.cash_movement_rows === 0)
                }
                onClick={() => void handleCommit()}
                className="rounded bg-accent px-3.5 py-1 text-xs font-medium text-white hover:opacity-90 disabled:opacity-40"
              >
                Commit Import
              </button>
            </div>
          </div>

          {preview.reconciliation_warnings.length > 0 && (
            <div className="rounded border border-loss/40 bg-loss/10 p-3 text-xs text-loss">
              {preview.reconciliation_warnings.map((w) => (
                <div key={w}>{w}</div>
              ))}
            </div>
          )}

          {preview.detected_preset !== "generic_roundtrips" && (
            <div className="grid gap-2 sm:grid-cols-4">
              {MAPPABLE_FIELDS.map((field) => (
                <div key={field}>
                  <label className="block font-mono text-[10px] text-muted">{field}</label>
                  <select
                    value={mapping[field] ?? ""}
                    onChange={(e) =>
                      setMapping((prev) => ({ ...prev, [field]: e.target.value }))
                    }
                    className="mt-0.5 w-full rounded border border-border bg-surface px-1.5 py-1 text-[11px]"
                  >
                    <option value="">(unmapped)</option>
                    {preview.headers.map((h) => (
                      <option key={h} value={h}>
                        {h}
                      </option>
                    ))}
                  </select>
                </div>
              ))}
            </div>
          )}

          <div className="max-h-56 overflow-auto rounded border border-border bg-surface">
            <table className="w-full text-left font-mono text-[11px]">
              <thead className="border-b border-border bg-elevated text-muted">
                <tr>
                  <th className="px-2 py-1.5">#</th>
                  <th className="px-2 py-1.5">Status</th>
                  <th className="px-2 py-1.5">Symbol</th>
                  <th className="px-2 py-1.5">Side</th>
                  <th className="px-2 py-1.5">Qty</th>
                  <th className="px-2 py-1.5">Price</th>
                  <th className="px-2 py-1.5">UTC Time / Detail</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {preview.sample_rows.map((r) => (
                  <tr key={r.row_number}>
                    <td className="px-2 py-1 text-muted">{r.row_number}</td>
                    <td
                      className={`px-2 py-1 uppercase ${
                        r.status === "valid" || r.status === "cash_movement"
                          ? "text-gain"
                          : r.status === "duplicate"
                            ? "text-muted"
                            : "text-loss"
                      }`}
                    >
                      {r.status}
                    </td>
                    <td className="px-2 py-1">{r.symbol || "—"}</td>
                    <td className="px-2 py-1">{r.side || "—"}</td>
                    <td className="px-2 py-1">{r.qty || "—"}</td>
                    <td className="px-2 py-1">{r.price || "—"}</td>
                    <td className="px-2 py-1 text-muted">{r.error ?? r.event_time_utc}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Batch History */}
      <div className="space-y-2 pt-2">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">
          Import Batches ({batches.length})
        </h3>
        <div className="overflow-x-auto rounded border border-border bg-canvas">
          <table className="w-full text-left font-mono text-xs">
            <thead className="border-b border-border bg-elevated text-muted">
              <tr>
                <th className="px-3 py-2">File</th>
                <th className="px-3 py-2">Preset</th>
                <th className="px-3 py-2">Execs / Trades</th>
                <th className="px-3 py-2">Dupes / Errors</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {batches.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-3 py-4 text-center font-sans text-muted">
                    No CSV/Excel imports committed yet.
                  </td>
                </tr>
              ) : (
                batches.map((b) => (
                  <tr key={b.id}>
                    <td className="px-3 py-2 text-ink">{b.filename}</td>
                    <td className="px-3 py-2 text-muted">{b.preset_used}</td>
                    <td className="px-3 py-2">
                      {b.imported_executions_count} / {b.reconstructed_trades_count}
                    </td>
                    <td className="px-3 py-2 text-muted">
                      {b.skipped_duplicate_count} / {b.error_row_count}
                    </td>
                    <td
                      className={`px-3 py-2 uppercase ${
                        b.status === "committed" ? "text-gain" : "text-muted"
                      }`}
                    >
                      {b.status}
                    </td>
                    <td className="px-3 py-2">
                      {b.status === "committed" ? (
                        <button
                          type="button"
                          onClick={() => void handleRollback(b.id)}
                          className="inline-flex items-center gap-1 rounded border border-loss/40 px-2 py-0.5 text-[11px] text-loss hover:bg-loss/10"
                        >
                          <RotateCcw className="h-3 w-3" /> Rollback
                        </button>
                      ) : (
                        <span className="text-muted">Rolled back</span>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
