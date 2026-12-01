"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useState } from "react";
import { Bot, FileSearch, History, MessageSquare, Sparkles, Upload } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import {
  ApiError,
  applyExtraction,
  askAiCoach,
  extractScreenshot,
  getAiSettings,
  listAccounts,
  listAiReviews,
  listStrategies,
  summarizePeriodWithAi,
  uploadScreenshot,
} from "@/lib/api";
import type {
  AiReview,
  AiSettings,
  JournalQaResponseReport,
  ScreenshotExtractionData,
  SessionSummaryReport,
  StrategyPlaybook,
  TradeDirection,
  TradingAccount,
} from "@/lib/types";

type CoachTab = "qa" | "summary" | "extract" | "history";

function AiCoachContent() {
  const [tab, setTab] = useState<CoachTab>("qa");
  const [accounts, setAccounts] = useState<TradingAccount[]>([]);
  const [strategies, setStrategies] = useState<StrategyPlaybook[]>([]);
  const [aiSettings, setAiSettings] = useState<AiSettings | null>(null);
  const [reviews, setReviews] = useState<AiReview[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Tab 1: Journal Q&A
  const [question, setQuestion] = useState("Why am I losing on Fridays?");
  const [qaAccountId, setQaAccountId] = useState("");
  const [qaResult, setQaResult] = useState<AiReview | null>(null);

  // Tab 2: Period Summary
  const [periodLabel, setPeriodLabel] = useState("Recent 30 Days");
  const [sumAccountId, setSumAccountId] = useState("");
  const [sumStrategyId, setSumStrategyId] = useState("");
  const [sumSymbol, setSumSymbol] = useState("");
  const [sumResult, setSumResult] = useState<AiReview | null>(null);

  // Tab 3: Standalone Screenshot -> Draft Plan
  const [extractMediaId, setExtractMediaId] = useState<string | null>(null);
  const [extractReview, setExtractReview] = useState<AiReview | null>(null);
  const [draftAccountId, setDraftAccountId] = useState("");
  const [draftSymbol, setDraftSymbol] = useState("EURUSD");
  const [draftDirection, setDraftDirection] = useState<TradeDirection>("long");
  const [draftTimeframe, setDraftTimeframe] = useState("15m");
  const [draftEntry, setDraftEntry] = useState("");
  const [draftStop, setDraftStop] = useState("");
  const [draftTarget, setDraftTarget] = useState("");
  const [draftNotes, setDraftNotes] = useState("");

  const loadWorkspace = useCallback(async () => {
    try {
      const [accts, strats, cfg, hist] = await Promise.all([
        listAccounts(),
        listStrategies(),
        getAiSettings().catch(() => null),
        listAiReviews({ limit: 30 }),
      ]);
      setAccounts(accts);
      if (accts.length > 0 && !draftAccountId) {
        setDraftAccountId(accts[0].id);
      }
      setStrategies(strats);
      setAiSettings(cfg);
      setReviews(hist);
      const lastQa = hist.find((r) => r.review_type === "qa_answer") ?? null;
      if (lastQa) setQaResult((prev) => prev ?? lastQa);
      const lastSum = hist.find((r) => r.review_type === "session_summary") ?? null;
      if (lastSum) setSumResult((prev) => prev ?? lastSum);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to initialize AI Coach");
    }
  }, [draftAccountId]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  const handleAskQa = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!question.trim()) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await askAiCoach({
        question: question.trim(),
        account_id: qaAccountId || null,
      });
      setQaResult(res);
      await loadWorkspace();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Journal Q&A failed");
    } finally {
      setBusy(false);
    }
  };

  const handleSummarize = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await summarizePeriodWithAi({
        period_label: periodLabel.trim() || "Selected Period",
        account_id: sumAccountId || null,
        strategy_id: sumStrategyId || null,
        symbol: sumSymbol.trim() || null,
      });
      setSumResult(res);
      await loadWorkspace();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Period summary failed");
    } finally {
      setBusy(false);
    }
  };

  const handleUploadAndExtract = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const media = await uploadScreenshot({
        file,
        stage: "pre_trade",
        timeframe: draftTimeframe,
        caption: "Standalone AI chart intake",
      });
      setExtractMediaId(media.id);
      const res = await extractScreenshot({ media_id: media.id });
      setExtractReview(res);
      const ext = res.output_json as unknown as ScreenshotExtractionData;
      if (ext.detected_symbol?.value) setDraftSymbol(ext.detected_symbol.value);
      if (ext.detected_direction?.value === "short" || ext.detected_direction?.value === "long") {
        setDraftDirection(ext.detected_direction.value);
      }
      if (ext.detected_timeframe?.value) setDraftTimeframe(ext.detected_timeframe.value);
      setDraftEntry(ext.candidate_entry_price?.value ?? "");
      setDraftStop(ext.candidate_stop_loss?.value ?? "");
      setDraftTarget(ext.candidate_take_profit?.value ?? "");
      setNotice("Chart parsed by AI vision. Review every field and confirm below before creating a draft plan.");
      await loadWorkspace();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Vision extraction failed");
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmDraft = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!extractMediaId) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await applyExtraction({
        media_id: extractMediaId,
        review_id: extractReview?.id ?? null,
        account_id: draftAccountId || null,
        symbol: draftSymbol.trim(),
        direction: draftDirection,
        timeframe: draftTimeframe.trim() || null,
        planned_entry: draftEntry.trim() || null,
        planned_stop: draftStop.trim() || null,
        planned_target: draftTarget.trim() || null,
        notes: draftNotes.trim(),
      });
      setNotice(`${res.message} View it on the Plan page.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save draft plan");
    } finally {
      setBusy(false);
    }
  };

  const parsedQa = qaResult ? (qaResult.output_json as unknown as JournalQaResponseReport) : null;
  const parsedSum = sumResult ? (sumResult.output_json as unknown as SessionSummaryReport) : null;
  const parsedExt = extractReview
    ? (extractReview.output_json as unknown as ScreenshotExtractionData)
    : null;

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-col justify-between gap-3 border-b border-border pb-4 sm:flex-row sm:items-end">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight">
            <Bot className="h-5 w-5 text-accent" />
            AI Coach &amp; Vision Analyst
          </h1>
          <p className="mt-1 text-sm text-muted">
            Two-stage deterministic Journal Q&amp;A, verified period summaries, and screenshot-to-draft extraction.
          </p>
        </div>
        {aiSettings && (
          <div className="rounded border border-border bg-surface px-3 py-2 font-mono text-[11px] text-muted">
            <div>
              {aiSettings.default_provider}/{aiSettings.default_model}
            </div>
            <div>
              Today: ${aiSettings.usage.daily_spend_usd} / ${aiSettings.usage.daily_cap_usd}
            </div>
          </div>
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

      <div className="flex flex-wrap gap-2 border-b border-border pb-3">
        {(
          [
            { id: "qa", label: "Journal Q&A", icon: MessageSquare },
            { id: "summary", label: "Period Summary", icon: FileSearch },
            { id: "extract", label: "Screenshot -> Draft Plan", icon: Sparkles },
            { id: "history", label: `AI Audit (${reviews.length})`, icon: History },
          ] as const
        ).map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium ${
                active
                  ? "bg-accent text-white"
                  : "border border-border bg-surface text-muted hover:text-ink"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {item.label}
            </button>
          );
        })}
      </div>

      {tab === "qa" && (
        <div className="space-y-4">
          <form
            onSubmit={(e) => void handleAskQa(e)}
            className="space-y-3 rounded-lg border border-border bg-surface p-4"
          >
            <div className="flex flex-wrap gap-2">
              {[
                "Why am I losing on Fridays?",
                "How does London session compare against New York?",
                "Which playbook performs best across my trades?",
              ].map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => setQuestion(preset)}
                  className="rounded border border-border bg-canvas px-2.5 py-1 text-[11px] text-muted hover:text-ink"
                >
                  {preset}
                </button>
              ))}
            </div>

            <div className="grid gap-3 sm:grid-cols-4">
              <input
                type="text"
                required
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Ask a question about your journal..."
                className="rounded border border-border bg-canvas px-3 py-2 text-sm text-ink sm:col-span-3"
              />
              <select
                aria-label="Filter account"
                value={qaAccountId}
                onChange={(e) => setQaAccountId(e.target.value)}
                className="rounded border border-border bg-canvas px-3 py-2 text-xs text-ink"
              >
                <option value="">All Accounts</option>
                {accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.account_name}
                  </option>
                ))}
              </select>
            </div>

            <button
              type="submit"
              disabled={busy}
              className="rounded bg-accent px-4 py-2 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              {busy ? "Running Stage-1 Filter & Stage-2 Aggregates..." : "Ask Grounded AI Coach"}
            </button>
          </form>

          {parsedQa && (
            <div className="space-y-3 rounded-lg border border-border bg-surface p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2">
                <span className="font-mono text-accent">
                  Stage-2 Sample Size: {parsedQa.sample_size} closed trades
                </span>
                <span className="font-mono text-[10px] text-muted">
                  {qaResult?.provider}/{qaResult?.model} · ${qaResult?.token_usage.estimated_cost_usd}
                </span>
              </div>

              {parsedQa.sample_warnings.length > 0 && (
                <div className="rounded border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
                  {parsedQa.sample_warnings.join(" · ")}
                </div>
              )}

              <p className="text-sm text-ink">{parsedQa.answer}</p>

              {parsedQa.key_findings.length > 0 && (
                <div>
                  <div className="font-semibold text-muted">Verified Findings</div>
                  <ul className="mt-1 list-disc space-y-1 pl-4 text-ink">
                    {parsedQa.key_findings.map((f, i) => (
                      <li key={i}>{f}</li>
                    ))}
                  </ul>
                </div>
              )}

              {parsedQa.uncertainty.length > 0 && (
                <div className="text-[11px] text-muted">
                  <span className="font-semibold text-ink">Uncertainty:</span>{" "}
                  {parsedQa.uncertainty.join(" · ")}
                </div>
              )}

              {parsedQa.evidence.length > 0 && (
                <div className="flex flex-wrap gap-2 border-t border-border pt-2">
                  {parsedQa.evidence.map((ev, idx) =>
                    ev.ref_type === "trade" ? (
                      <Link
                        key={`${ev.ref_id}-${idx}`}
                        href={`/journal/${ev.ref_id}`}
                        className="rounded border border-border bg-canvas px-2 py-0.5 font-mono text-[11px] text-accent hover:underline"
                      >
                        {ev.label}
                      </Link>
                    ) : (
                      <span
                        key={`${ev.ref_id}-${idx}`}
                        className="rounded border border-border bg-canvas px-2 py-0.5 font-mono text-[11px] text-muted"
                      >
                        {ev.ref_type}: {ev.label}
                      </span>
                    )
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {tab === "summary" && (
        <div className="space-y-4">
          <form
            onSubmit={(e) => void handleSummarize(e)}
            className="grid gap-3 rounded-lg border border-border bg-surface p-4 text-xs sm:grid-cols-5"
          >
            <input
              type="text"
              value={periodLabel}
              onChange={(e) => setPeriodLabel(e.target.value)}
              placeholder="Period label"
              className="rounded border border-border bg-canvas px-2.5 py-2 text-ink"
            />
            <select
              value={sumAccountId}
              onChange={(e) => setSumAccountId(e.target.value)}
              className="rounded border border-border bg-canvas px-2.5 py-2 text-ink"
            >
              <option value="">All Accounts</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.account_name}
                </option>
              ))}
            </select>
            <select
              value={sumStrategyId}
              onChange={(e) => setSumStrategyId(e.target.value)}
              className="rounded border border-border bg-canvas px-2.5 py-2 text-ink"
            >
              <option value="">All Playbooks</option>
              {strategies.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} (v{s.version})
                </option>
              ))}
            </select>
            <input
              type="text"
              value={sumSymbol}
              onChange={(e) => setSumSymbol(e.target.value.toUpperCase())}
              placeholder="Symbol (optional)"
              className="rounded border border-border bg-canvas px-2.5 py-2 font-mono text-ink"
            />
            <button
              type="submit"
              disabled={busy}
              className="rounded bg-accent px-4 py-2 font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              {busy ? "Summarizing..." : "Generate Period Summary"}
            </button>
          </form>

          {parsedSum && (
            <div className="space-y-3 rounded-lg border border-border bg-surface p-4 text-xs">
              <div className="flex items-center justify-between border-b border-border pb-2">
                <span className="text-sm font-semibold">{parsedSum.period_label}</span>
                <span className="font-mono text-[10px] text-muted">
                  {sumResult?.cached ? "CACHED ($0)" : `$${sumResult?.token_usage.estimated_cost_usd}`}
                </span>
              </div>
              {parsedSum.sample_warnings.length > 0 && (
                <div className="rounded border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
                  {parsedSum.sample_warnings.join(" · ")}
                </div>
              )}
              <p className="text-sm text-ink">{parsedSum.summary}</p>
              <div className="grid gap-3 md:grid-cols-2">
                <div>
                  <div className="font-semibold text-gain">Strengths</div>
                  <ul className="mt-1 list-disc space-y-1 pl-4">
                    {parsedSum.strengths.map((s, i) => (
                      <li key={i}>{s}</li>
                    ))}
                  </ul>
                </div>
                <div>
                  <div className="font-semibold text-loss">Leaks &amp; Risks</div>
                  <ul className="mt-1 list-disc space-y-1 pl-4">
                    {parsedSum.leaks_and_risks.map((l, i) => (
                      <li key={i}>{l}</li>
                    ))}
                  </ul>
                </div>
              </div>
              <div className="border-t border-border pt-2">
                <span className="font-semibold text-accent">Next Focus: </span>
                <span>{parsedSum.next_focus}</span>
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "extract" && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="space-y-3 rounded-lg border border-border bg-surface p-4 text-xs">
            <h2 className="text-sm font-semibold">1. Upload Chart Screenshot</h2>
            <p className="text-muted">
              Security reminder: crop out visible broker account IDs or equity balances before uploading for external AI vision analysis.
            </p>
            <label className="flex cursor-pointer items-center justify-center gap-2 rounded border border-dashed border-border bg-canvas p-6 text-muted hover:border-accent hover:text-ink">
              <Upload className="h-4 w-4" />
              <span>{busy ? "Uploading & extracting levels..." : "Select PNG / JPEG / WebP chart"}</span>
              <input
                type="file"
                accept="image/png,image/jpeg,image/webp"
                disabled={busy}
                className="hidden"
                onChange={(e) => void handleUploadAndExtract(e.target.files?.[0])}
              />
            </label>

            {parsedExt && (
              <div className="space-y-2 rounded border border-border bg-canvas p-3">
                <div className="font-semibold text-accent">Vision Observations</div>
                {parsedExt.timezone_warning && (
                  <div className="rounded bg-amber-500/10 p-2 text-amber-200">
                    {parsedExt.timezone_warning}
                  </div>
                )}
                <ul className="list-disc space-y-1 pl-4">
                  {parsedExt.chart_structure_observations.map((obs, idx) => (
                    <li key={idx}>{obs}</li>
                  ))}
                </ul>
                {parsedExt.uncertainties.length > 0 && (
                  <div className="text-[11px] text-muted">
                    Uncertainties: {parsedExt.uncertainties.join(" · ")}
                  </div>
                )}
              </div>
            )}
          </div>

          <form
            onSubmit={(e) => void handleConfirmDraft(e)}
            className="space-y-3 rounded-lg border border-border bg-surface p-4 text-xs"
          >
            <h2 className="text-sm font-semibold">2. Confirm &amp; Create Draft Trade Plan</h2>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-muted">Account</label>
                <select
                  value={draftAccountId}
                  onChange={(e) => setDraftAccountId(e.target.value)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5"
                >
                  {accounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.account_name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-muted">Symbol</label>
                <input
                  type="text"
                  value={draftSymbol}
                  onChange={(e) => setDraftSymbol(e.target.value.toUpperCase())}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block text-muted">Direction</label>
                <select
                  value={draftDirection}
                  onChange={(e) => setDraftDirection(e.target.value as TradeDirection)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5"
                >
                  <option value="long">Long</option>
                  <option value="short">Short</option>
                </select>
              </div>
              <div>
                <label className="block text-muted">Timeframe</label>
                <input
                  type="text"
                  value={draftTimeframe}
                  onChange={(e) => setDraftTimeframe(e.target.value)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block text-muted">Planned Entry</label>
                <input
                  type="text"
                  value={draftEntry}
                  onChange={(e) => setDraftEntry(e.target.value)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block text-muted">Planned Stop</label>
                <input
                  type="text"
                  value={draftStop}
                  onChange={(e) => setDraftStop(e.target.value)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block text-muted">Planned Target</label>
                <input
                  type="text"
                  value={draftTarget}
                  onChange={(e) => setDraftTarget(e.target.value)}
                  className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5 font-mono"
                />
              </div>
            </div>
            <div>
              <label className="block text-muted">Confirmed Notes / Thesis</label>
              <textarea
                rows={2}
                value={draftNotes}
                onChange={(e) => setDraftNotes(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1.5"
              />
            </div>
            <button
              type="submit"
              disabled={busy || !extractMediaId}
              className="rounded bg-accent px-4 py-2 font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              Confirm &amp; Create Draft Plan
            </button>
          </form>
        </div>
      )}

      {tab === "history" && (
        <section className="rounded-lg border border-border bg-surface">
          <div className="overflow-x-auto">
            <table className="w-full text-left font-mono text-xs">
              <thead className="border-b border-border bg-elevated text-muted">
                <tr>
                  <th className="px-4 py-2">Type</th>
                  <th className="px-4 py-2">Provider / Model</th>
                  <th className="px-4 py-2">Tokens</th>
                  <th className="px-4 py-2">Est. Cost</th>
                  <th className="px-4 py-2">Redactions</th>
                  <th className="px-4 py-2">Created</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {reviews.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-4 text-center font-sans text-muted">
                      No AI runs recorded yet.
                    </td>
                  </tr>
                ) : (
                  reviews.map((rev) => (
                    <tr key={rev.id}>
                      <td className="px-4 py-2 uppercase text-accent">{rev.review_type}</td>
                      <td className="px-4 py-2">
                        {rev.provider}/{rev.model}
                      </td>
                      <td className="px-4 py-2">{rev.token_usage.total_tokens}</td>
                      <td className="px-4 py-2">${rev.token_usage.estimated_cost_usd}</td>
                      <td className="px-4 py-2 text-muted">
                        {rev.redactions_applied.length > 0
                          ? rev.redactions_applied.join(", ")
                          : "none"}
                      </td>
                      <td className="px-4 py-2 text-muted">{rev.created_at.slice(0, 16)}</td>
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

export default function AiCoachPage() {
  return <AppShell>{() => <AiCoachContent />}</AppShell>;
}
