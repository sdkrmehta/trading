"use client";

import React, { useState } from "react";
import { Bot, CheckCircle2, RefreshCw, Sparkles } from "lucide-react";
import {
  ApiError,
  applyExtraction,
  extractScreenshot,
  reviewTradeWithAi,
  submitAiReviewFeedback,
} from "@/lib/api";
import type {
  AiReview,
  AiReviewFeedbackRating,
  MediaAsset,
  ScreenshotExtractionData,
  TradeReviewReport,
} from "@/lib/types";

interface TradeAiPanelProps {
  tradeId: string;
  mediaList: MediaAsset[];
  reviews: AiReview[];
  selectedMediaId: string | null;
  onSelectMediaId: (id: string | null) => void;
  onRefresh: () => Promise<void>;
}

export function TradeAiPanel({
  tradeId,
  mediaList,
  reviews,
  selectedMediaId,
  onSelectMediaId,
  onRefresh,
}: TradeAiPanelProps) {
  const [focusPrompt, setFocusPrompt] = useState("");
  const [forceRefresh, setForceRefresh] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const [activeExtract, setActiveExtract] = useState<AiReview | null>(null);
  const [confirmTimeframe, setConfirmTimeframe] = useState("");
  const [confirmStop, setConfirmStop] = useState("");
  const [confirmTarget, setConfirmTarget] = useState("");

  const latestTradeReview = reviews.find((r) => r.review_type === "trade_review") ?? null;
  const parsedTradeReport = latestTradeReview
    ? (latestTradeReview.output_json as unknown as TradeReviewReport)
    : null;

  const latestExtract =
    activeExtract ?? reviews.find((r) => r.review_type === "screenshot_extract") ?? null;
  const parsedExtract = latestExtract
    ? (latestExtract.output_json as unknown as ScreenshotExtractionData)
    : null;

  const handleExtractScreenshot = async (mediaId: string) => {
    setBusy(true);
    setError(null);
    setStatusMsg(null);
    try {
      const res = await extractScreenshot({
        media_id: mediaId,
        trade_id: tradeId,
        force_refresh: forceRefresh,
      });
      setActiveExtract(res);
      onSelectMediaId(mediaId);
      const data = res.output_json as unknown as ScreenshotExtractionData;
      setConfirmTimeframe(data.detected_timeframe?.value ?? "");
      setConfirmStop(data.candidate_stop_loss?.value ?? "");
      setConfirmTarget(data.candidate_take_profit?.value ?? "");
      setStatusMsg(
        res.cached
          ? "Loaded cached screenshot extraction ($0)."
          : "Screenshot vision extraction completed."
      );
      await onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Screenshot extraction failed");
    } finally {
      setBusy(false);
    }
  };

  const handleApplyToTrade = async (e: React.FormEvent) => {
    e.preventDefault();
    const targetMedia = parsedExtract?.media_id || selectedMediaId || mediaList[0]?.id;
    if (!targetMedia) return;
    setBusy(true);
    setError(null);
    setStatusMsg(null);
    try {
      const res = await applyExtraction({
        media_id: targetMedia,
        review_id: latestExtract?.id ?? null,
        trade_id: tradeId,
        timeframe: confirmTimeframe.trim() || null,
        planned_stop: confirmStop.trim() || null,
        planned_target: confirmTarget.trim() || null,
      });
      setStatusMsg(res.message);
      await onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to apply extracted levels");
    } finally {
      setBusy(false);
    }
  };

  const handleRunTradeReview = async () => {
    setBusy(true);
    setError(null);
    setStatusMsg(null);
    try {
      const res = await reviewTradeWithAi(tradeId, {
        include_screenshots: true,
        focus_prompt: focusPrompt.trim(),
        force_refresh: forceRefresh,
      });
      setStatusMsg(
        res.cached ? "Loaded cached AI trade review ($0)." : "AI trade review generated and saved."
      );
      await onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "AI review failed");
    } finally {
      setBusy(false);
    }
  };

  const handleFeedback = async (reviewId: string, rating: AiReviewFeedbackRating) => {
    setBusy(true);
    setError(null);
    setStatusMsg(null);
    try {
      await submitAiReviewFeedback(reviewId, { rating });
      setStatusMsg(`Saved feedback rating: ${rating}.`);
      await onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save AI review feedback");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="space-y-4 rounded-lg border border-border bg-surface p-4">
      <div className="flex flex-col justify-between gap-3 border-b border-border pb-3 sm:flex-row sm:items-center">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
            <Bot className="h-4 w-4 text-accent" />
            AI Screenshot Extraction &amp; Trade Review
          </h2>
          <p className="text-[11px] text-muted">
            Tool-free evidence-grounded analysis. Broker executions and P&amp;L are never modified by AI.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1.5 text-xs text-muted">
            <input
              type="checkbox"
              checked={forceRefresh}
              onChange={(e) => setForceRefresh(e.target.checked)}
            />
            Bypass cache
          </label>
          {mediaList.length > 0 && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleExtractScreenshot(selectedMediaId ?? mediaList[0].id)}
              className="inline-flex items-center gap-1 rounded border border-border bg-canvas px-3 py-1.5 text-xs font-medium text-ink hover:bg-elevated disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5 text-accent" />
              Extract Screenshot
            </button>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleRunTradeReview()}
            className="inline-flex items-center gap-1 rounded bg-accent px-3 py-1.5 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
            {busy ? "Analyzing..." : "Run AI Trade Review"}
          </button>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
          {error}
        </div>
      )}
      {statusMsg && (
        <div className="rounded border border-gain/40 bg-gain/10 px-3 py-2 text-xs text-gain">
          {statusMsg}
        </div>
      )}

      <div className="flex gap-2">
        <input
          type="text"
          value={focusPrompt}
          onChange={(e) => setFocusPrompt(e.target.value)}
          placeholder="Optional coaching focus (e.g., Evaluate my entry timing and stop placement)..."
          className="flex-1 rounded border border-border bg-canvas px-3 py-1.5 text-xs text-ink"
        />
      </div>

      {parsedExtract && (
        <div className="space-y-3 rounded border border-accent/30 bg-canvas p-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-accent">
              Vision Extraction (Confirm Before Saving Metadata)
            </span>
            <span className="font-mono text-[10px] text-muted">
              {latestExtract?.provider}/{latestExtract?.model}
              {latestExtract?.cached ? " · CACHED ($0)" : ` · $${latestExtract?.token_usage.estimated_cost_usd}`}
            </span>
          </div>

          {parsedExtract.timezone_warning && (
            <div className="rounded border border-amber-500/40 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-300">
              {parsedExtract.timezone_warning}
            </div>
          )}

          <div className="grid gap-2 font-mono text-[11px] sm:grid-cols-4">
            <div className="rounded border border-border bg-surface p-2">
              <div className="text-[10px] text-muted">SYMBOL / DIR</div>
              <div className="font-semibold text-ink">
                {parsedExtract.detected_symbol?.value ?? "?"} ·{" "}
                {parsedExtract.detected_direction?.value ?? "?"}
              </div>
            </div>
            <div className="rounded border border-border bg-surface p-2">
              <div className="text-[10px] text-muted">ENTRY ({parsedExtract.candidate_entry_price?.confidence})</div>
              <div className="font-semibold text-ink">
                {parsedExtract.candidate_entry_price?.value ?? "—"}
              </div>
            </div>
            <div className="rounded border border-border bg-surface p-2">
              <div className="text-[10px] text-muted">SL ({parsedExtract.candidate_stop_loss?.confidence})</div>
              <div className="font-semibold text-ink">
                {parsedExtract.candidate_stop_loss?.value ?? "—"}
              </div>
            </div>
            <div className="rounded border border-border bg-surface p-2">
              <div className="text-[10px] text-muted">TP ({parsedExtract.candidate_take_profit?.confidence})</div>
              <div className="font-semibold text-ink">
                {parsedExtract.candidate_take_profit?.value ?? "—"}
              </div>
            </div>
          </div>

          {parsedExtract.broker_cross_check.length > 0 && (
            <div className="text-[11px] text-muted">
              <span className="font-semibold text-ink">Broker cross-check:</span>{" "}
              {parsedExtract.broker_cross_check.join(" ")}
            </div>
          )}

          <form onSubmit={(e) => void handleApplyToTrade(e)} className="grid gap-2 border-t border-border pt-2 sm:grid-cols-4">
            <input
              type="text"
              placeholder="Timeframe"
              value={confirmTimeframe}
              onChange={(e) => setConfirmTimeframe(e.target.value)}
              className="rounded border border-border bg-surface px-2 py-1 font-mono text-xs"
            />
            <input
              type="text"
              placeholder="Confirm Stop"
              value={confirmStop}
              onChange={(e) => setConfirmStop(e.target.value)}
              className="rounded border border-border bg-surface px-2 py-1 font-mono text-xs"
            />
            <input
              type="text"
              placeholder="Confirm Target"
              value={confirmTarget}
              onChange={(e) => setConfirmTarget(e.target.value)}
              className="rounded border border-border bg-surface px-2 py-1 font-mono text-xs"
            />
            <button
              type="submit"
              disabled={busy}
              className="inline-flex items-center justify-center gap-1 rounded bg-elevated px-2.5 py-1 text-xs font-medium text-ink hover:bg-border"
            >
              <CheckCircle2 className="h-3.5 w-3.5 text-gain" />
              Confirm &amp; Apply Metadata
            </button>
          </form>
        </div>
      )}

      {parsedTradeReport ? (
        <div className="space-y-3 rounded border border-border bg-canvas p-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2">
            <span className="font-semibold text-ink">Latest Evidence-Grounded Review</span>
            <span className="font-mono text-[10px] text-muted">
              {latestTradeReview?.provider}/{latestTradeReview?.model} ·{" "}
              {latestTradeReview?.token_usage.total_tokens} tok
              {latestTradeReview?.cached
                ? " · CACHED ($0)"
                : ` · $${latestTradeReview?.token_usage.estimated_cost_usd}`}
            </span>
          </div>

          <p className="text-sm text-ink">{parsedTradeReport.summary}</p>

          <div className="grid gap-3 md:grid-cols-2">
            <div className="rounded border border-gain/30 bg-gain/5 p-3">
              <div className="font-semibold text-gain">What Went Well</div>
              <ul className="mt-1 list-disc space-y-1 pl-4 text-ink">
                {parsedTradeReport.what_went_well.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
            </div>
            <div className="rounded border border-loss/30 bg-loss/5 p-3">
              <div className="font-semibold text-loss">What Failed / Risks</div>
              <ul className="mt-1 list-disc space-y-1 pl-4 text-ink">
                {parsedTradeReport.what_went_wrong.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
            </div>
          </div>

          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <div className="font-semibold text-muted">Checklist &amp; Broker Cross-Check</div>
              <ul className="mt-1 list-disc space-y-1 pl-4 text-ink">
                {[...parsedTradeReport.checklist_alignment, ...parsedTradeReport.broker_cross_check].map(
                  (item, idx) => (
                    <li key={idx}>{item}</li>
                  )
                )}
              </ul>
            </div>
            <div>
              <div className="font-semibold text-muted">Screenshots &amp; Psychology</div>
              <ul className="mt-1 list-disc space-y-1 pl-4 text-ink">
                {[...parsedTradeReport.screenshot_observations, ...parsedTradeReport.psychology_flags].map(
                  (item, idx) => (
                    <li key={idx}>{item}</li>
                  )
                )}
              </ul>
            </div>
          </div>

          {parsedTradeReport.uncertainty.length > 0 && (
            <div className="rounded border border-amber-500/40 bg-amber-500/10 p-2.5 text-[11px] text-amber-200">
              <span className="font-semibold">Explicit Uncertainty: </span>
              {parsedTradeReport.uncertainty.join(" · ")}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-2">
            <div>
              <span className="font-semibold text-accent">Next Action: </span>
              <span className="text-ink">{parsedTradeReport.next_action}</span>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {parsedTradeReport.evidence.map((ev, i) => (
                <span
                  key={`${ev.ref_id}-${i}`}
                  className="rounded border border-border bg-surface px-2 py-0.5 font-mono text-[10px] text-muted"
                >
                  {ev.ref_type}: {ev.label}
                </span>
              ))}
            </div>
          </div>
          {latestTradeReview && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-2 text-[11px]">
              <span className="text-muted">
                Review feedback:{" "}
                <strong className="text-ink">
                  {latestTradeReview.feedback?.rating ?? "not rated"}
                </strong>
              </span>
              <div className="flex items-center gap-1.5">
                {(["useful", "uncertain", "wrong"] as const).map((rating) => {
                  const active = latestTradeReview.feedback?.rating === rating;
                  return (
                    <button
                      key={rating}
                      type="button"
                      disabled={busy}
                      onClick={() => void handleFeedback(latestTradeReview.id, rating)}
                      className={`rounded border px-2 py-0.5 capitalize transition ${
                        active
                          ? "border-accent bg-accent/15 font-medium text-accent"
                          : "border-border bg-surface text-muted hover:text-ink"
                      } disabled:opacity-50`}
                    >
                      {rating}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      ) : (
        <p className="text-xs text-muted">
          No AI trade review generated for this trade yet. Click &ldquo;Run AI Trade Review&rdquo; above.
        </p>
      )}
    </section>
  );
}
