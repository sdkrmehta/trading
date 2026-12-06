"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Plus, Sparkles, Trash2, Upload, X } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { TradeAiPanel } from "@/components/TradeAiPanel";
import { TradeReplayPanel } from "@/components/TradeReplayPanel";
import {
  ApiError,
  addTradeComment,
  addTradeExecution,
  deleteManualTrade,
  deleteMedia,
  getTradeDetail,
  listAiReviews,
  listMedia,
  uploadScreenshot,
  updateTrade,
} from "@/lib/api";
import type {
  AiReview,
  MediaAsset,
  PostTradeReview,
  PsychologyReport,
  ScreenshotStage,
  TagType,
  TradeExecution,
  TradeRoundTrip,
  TradeTagItem,
} from "@/lib/types";

const VALID_TAG_TYPES: ReadonlySet<TagType> = new Set<TagType>([
  "setup",
  "session",
  "mistake",
  "emotion",
  "market_regime",
  "catalyst",
  "custom",
]);

function formatEditableTag(tag: TradeTagItem): string {
  return tag.tag_type && tag.tag_type !== "setup" ? `${tag.tag_type}:${tag.value}` : tag.value;
}

function parseEditableTags(raw: string, existingTags: TradeTagItem[] = []): TradeTagItem[] {
  const existingByKey = new Map<string, TradeTagItem>();
  for (const tag of existingTags) {
    existingByKey.set(`${tag.tag_type}:${tag.value.toLowerCase()}`, tag);
    if (!existingByKey.has(tag.value.toLowerCase())) {
      existingByKey.set(tag.value.toLowerCase(), tag);
    }
  }
  return raw
    .split(",")
    .map((entry) => entry.trim())
    .filter(Boolean)
    .map((token) => {
      const colonIdx = token.indexOf(":");
      if (colonIdx > 0) {
        const prefix = token.slice(0, colonIdx).trim().toLowerCase() as TagType;
        const value = token.slice(colonIdx + 1).trim();
        if (VALID_TAG_TYPES.has(prefix) && value) {
          const matched = existingByKey.get(`${prefix}:${value.toLowerCase()}`);
          return {
            tag_type: prefix,
            value,
            source: matched?.source ?? ("user" as const),
          };
        }
      }
      const matched = existingByKey.get(token.toLowerCase());
      return {
        tag_type: matched?.tag_type ?? ("setup" as const),
        value: token,
        source: matched?.source ?? ("user" as const),
      };
    });
}

function TradeDetailContent({ tradeId }: { tradeId: string }) {
  const router = useRouter();
  const [trade, setTrade] = useState<TradeRoundTrip | null>(null);
  const [executions, setExecutions] = useState<TradeExecution[]>([]);
  const [mediaList, setMediaList] = useState<MediaAsset[]>([]);
  const [aiReviews, setAiReviews] = useState<AiReview[]>([]);
  const [selectedAiMediaId, setSelectedAiMediaId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);

  // Add execution form
  const [execSide, setExecSide] = useState<"buy" | "sell">("sell");
  const [execType, setExecType] = useState<"in" | "out">("out");
  const [execQty, setExecQty] = useState("");
  const [execPrice, setExecPrice] = useState("");
  const [execComm, setExecComm] = useState("0");
  const [execTime, setExecTime] = useState(() => new Date().toISOString().slice(0, 16));

  // Screenshot upload form
  const [stage, setStage] = useState<ScreenshotStage>("post_trade");
  const [imgTimeframe, setImgTimeframe] = useState("15m");
  const [imgCaption, setImgCaption] = useState("");
  const [uploading, setUploading] = useState(false);
  const [lightboxUrl, setLightboxUrl] = useState<string | null>(null);

  // In-trade comment form
  const [commentType, setCommentType] = useState<
    "management" | "stop_move" | "partial_exit" | "add_on" | "missed_action" | "note"
  >("note");
  const [commentText, setCommentText] = useState("");

  // Editable review & psychology state
  const [notes, setNotes] = useState("");
  const [initialRisk, setInitialRisk] = useState("");
  const [plannedStop, setPlannedStop] = useState("");
  const [plannedTarget, setPlannedTarget] = useState("");
  const [maePrice, setMaePrice] = useState("");
  const [mfePrice, setMfePrice] = useState("");
  const [tagsRaw, setTagsRaw] = useState("");
  const [psychology, setPsychology] = useState<PsychologyReport>({
    emotion_pre: "",
    emotion_during: "",
    emotion_post: "",
    confidence_score: null,
    fatigue_level: null,
    rule_followed: null,
    psychology_notes: "",
  });
  const [review, setReview] = useState<PostTradeReview>({
    execution_grade: null,
    plan_adherence: null,
    exit_quality: null,
    what_went_well: "",
    what_failed: "",
    lesson: "",
    next_action: "",
  });

  const loadAll = useCallback(async () => {
    try {
      const [detail, imgs, revs] = await Promise.all([
        getTradeDetail(tradeId),
        listMedia({ trade_id: tradeId }),
        listAiReviews({ trade_id: tradeId }).catch(() => []),
      ]);
      setTrade(detail.trade);
      setExecutions(detail.executions);
      setMediaList(imgs);
      setAiReviews(revs);
      setNotes(detail.trade.notes);
      setInitialRisk(detail.trade.initial_planned_risk ?? "");
      setPlannedStop(detail.trade.planned_stop ?? "");
      setPlannedTarget(detail.trade.planned_target ?? "");
      setMaePrice(detail.trade.mae_price ?? "");
      setMfePrice(detail.trade.mfe_price ?? "");
      setTagsRaw(detail.trade.tags.map(formatEditableTag).join(", "));
      setPsychology(detail.trade.psychology);
      setReview(detail.trade.post_trade_review);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load trade");
    } finally {
      setLoading(false);
    }
  }, [tradeId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleSaveReview = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaveMessage(null);
    setError(null);
    try {
      const parsedTags = parseEditableTags(tagsRaw, trade?.tags ?? []);

      await updateTrade(tradeId, {
        notes,
        initial_planned_risk: initialRisk.trim() || null,
        planned_stop: plannedStop.trim() || null,
        planned_target: plannedTarget.trim() || null,
        mae_price: maePrice.trim() || null,
        mfe_price: mfePrice.trim() || null,
        tags: parsedTags,
        psychology,
        post_trade_review: review,
      });
      await loadAll();
      setSaveMessage("Trade review and psychology saved to audit log.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Save failed");
    }
  };

  const handleAddExecution = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await addTradeExecution(tradeId, {
        side: execSide,
        deal_entry_type: execType,
        qty: execQty,
        price: execPrice,
        commission: execComm || "0",
        event_time: new Date(execTime).toISOString(),
      });
      setExecQty("");
      setExecPrice("");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add fill");
    }
  };

  const handleFileUpload = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    setUploading(true);
    try {
      await uploadScreenshot({
        file,
        stage,
        trade_id: tradeId,
        timeframe: imgTimeframe,
        caption: imgCaption,
      });
      setImgCaption("");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Screenshot upload failed");
    } finally {
      setUploading(false);
    }
  };

  const handleAddComment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!commentText.trim()) return;
    setError(null);
    try {
      await addTradeComment(tradeId, { event_type: commentType, comment: commentText });
      setCommentText("");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add comment");
    }
  };

  const handleDeleteTrade = async () => {
    setError(null);
    try {
      await deleteManualTrade(tradeId);
      router.replace("/journal");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete trade");
    }
  };

  const handleDeleteMedia = async (mediaId: string) => {
    setError(null);
    try {
      await deleteMedia(mediaId);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete screenshot");
    }
  };

  if (loading) {
    return <div className="text-sm text-muted">Loading trade detail...</div>;
  }

  if (!trade) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-loss">{error ?? "Trade not found"}</p>
        <Link href="/journal" className="text-xs text-accent hover:underline">
          &larr; Back to Journal
        </Link>
      </div>
    );
  }

  const netNum = Number(trade.net_pnl);

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-col justify-between gap-3 border-b border-border pb-4 sm:flex-row sm:items-center">
        <div className="space-y-1">
          <Link
            href="/journal"
            className="inline-flex items-center gap-1 text-xs text-muted hover:text-ink"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Journal
          </Link>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="font-mono text-xl font-semibold text-ink">{trade.symbol}</h1>
            <span className="rounded bg-elevated px-2 py-0.5 font-mono text-xs uppercase text-ink">
              {trade.direction}
            </span>
            <span className="rounded border border-border px-2 py-0.5 font-mono text-xs uppercase text-muted">
              {trade.status}
            </span>
            <span className="rounded border border-border px-2 py-0.5 font-mono text-[11px] text-muted">
              {trade.accounting_mode} / {trade.cost_basis_method}
            </span>
            <span className="rounded border border-border px-2 py-0.5 font-mono text-[11px] text-accent">
              PROVENANCE: {trade.provenance}
            </span>
            {trade.strategy_group_name && (
              <span className="rounded border border-accent/40 bg-accent/10 px-2 py-0.5 font-mono text-[11px] text-accent">
                GROUP: {trade.strategy_group_name} ({trade.strategy_group_type})
              </span>
            )}
          </div>
        </div>

        {trade.provenance === "manual" && (
          <button
            type="button"
            onClick={() => void handleDeleteTrade()}
            className="inline-flex items-center gap-1.5 rounded border border-loss/40 bg-loss/10 px-3 py-1.5 text-xs text-loss hover:bg-loss/20"
          >
            <Trash2 className="h-3.5 w-3.5" /> Delete Trade
          </button>
        )}
      </div>

      {error && (
        <div role="alert" className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
          {error}
        </div>
      )}
      {saveMessage && (
        <div className="rounded border border-gain/40 bg-gain/10 px-3 py-2 text-xs text-gain">
          {saveMessage}
        </div>
      )}

      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
        <div className="rounded-lg border border-border bg-surface p-3.5">
          <div className="text-[11px] uppercase text-muted">Net P&amp;L</div>
          <div
            className={`mt-1 font-mono text-lg font-semibold ${
              netNum > 0 ? "text-gain" : netNum < 0 ? "text-loss" : "text-ink"
            }`}
          >
            {netNum > 0 ? "+" : ""}
            {trade.net_pnl} {trade.currency}
          </div>
        </div>
        <div className="rounded-lg border border-border bg-surface p-3.5">
          <div className="text-[11px] uppercase text-muted">Gross / Fees</div>
          <div className="mt-1 font-mono text-sm font-semibold text-ink">
            {trade.gross_pnl} / comm {trade.commission}
          </div>
        </div>
        <div className="rounded-lg border border-border bg-surface p-3.5">
          <div className="text-[11px] uppercase text-muted">R-Multiple</div>
          <div className="mt-1 font-mono text-lg font-semibold text-ink">
            {trade.r_multiple ? `${trade.r_multiple}R` : "N/A"}
          </div>
        </div>
        <div className="rounded-lg border border-border bg-surface p-3.5">
          <div className="text-[11px] uppercase text-muted">MAE / MFE (R)</div>
          <div className="mt-1 font-mono text-sm font-semibold text-ink">
            {trade.mae_r ? `${trade.mae_r}R` : "—"} / {trade.mfe_r ? `${trade.mfe_r}R` : "—"}
          </div>
        </div>
        <div className="rounded-lg border border-border bg-surface p-3.5">
          <div className="text-[11px] uppercase text-muted">Avg Entry &rarr; Exit</div>
          <div className="mt-1 font-mono text-sm font-semibold text-ink">
            {trade.avg_entry_price} &rarr; {trade.avg_exit_price ?? "OPEN"}
          </div>
        </div>
        <div className="rounded-lg border border-border bg-surface p-3.5">
          <div className="text-[11px] uppercase text-muted">Qty (In / Out)</div>
          <div className="mt-1 font-mono text-sm font-semibold text-ink">
            {trade.total_entry_qty} / {trade.total_exit_qty}
          </div>
        </div>
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Executions Ledger */}
        <section className="space-y-3 rounded-lg border border-border bg-surface p-4">
          <h2 className="text-sm font-semibold">Normalized Execution Ledger</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-left font-mono text-xs">
              <thead className="border-b border-border text-muted">
                <tr>
                  <th className="py-1.5">Time (UTC)</th>
                  <th className="py-1.5">Side</th>
                  <th className="py-1.5">Type</th>
                  <th className="py-1.5">Qty</th>
                  <th className="py-1.5">Price</th>
                  <th className="py-1.5">Comm</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {executions.map((ex) => (
                  <tr key={ex.id}>
                    <td className="py-1.5 text-muted">
                      {ex.event_time.slice(0, 16).replace("T", " ")}
                    </td>
                    <td className="py-1.5 uppercase text-ink">{ex.side}</td>
                    <td className="py-1.5 uppercase text-muted">{ex.deal_entry_type}</td>
                    <td className="py-1.5">{ex.qty}</td>
                    <td className="py-1.5">{ex.price}</td>
                    <td className="py-1.5 text-muted">{ex.commission}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {trade.provenance === "manual" && (
            <form
              onSubmit={(e) => void handleAddExecution(e)}
              className="space-y-2 border-t border-border pt-3"
            >
              <div className="text-xs font-medium text-muted">Add Scale-In or Partial Exit Fill</div>
              <div className="grid grid-cols-5 gap-2">
                <select
                  value={execSide}
                  onChange={(e) => setExecSide(e.target.value as "buy" | "sell")}
                  className="rounded border border-border bg-canvas px-2 py-1 text-xs"
                >
                  <option value="buy">Buy</option>
                  <option value="sell">Sell</option>
                </select>
                <select
                  value={execType}
                  onChange={(e) => setExecType(e.target.value as "in" | "out")}
                  className="rounded border border-border bg-canvas px-2 py-1 text-xs"
                >
                  <option value="in">In</option>
                  <option value="out">Out</option>
                </select>
                <input
                  type="text"
                  required
                  placeholder="Qty"
                  value={execQty}
                  onChange={(e) => setExecQty(e.target.value)}
                  className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
                />
                <input
                  type="text"
                  required
                  placeholder="Price"
                  value={execPrice}
                  onChange={(e) => setExecPrice(e.target.value)}
                  className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
                />
                <input
                  type="text"
                  placeholder="Comm"
                  value={execComm}
                  onChange={(e) => setExecComm(e.target.value)}
                  className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
                />
              </div>
              <div className="flex items-center gap-2">
                <input
                  type="datetime-local"
                  value={execTime}
                  onChange={(e) => setExecTime(e.target.value)}
                  className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
                />
                <button
                  type="submit"
                  className="inline-flex items-center gap-1 rounded bg-elevated px-3 py-1 text-xs font-medium text-ink hover:bg-border"
                >
                  <Plus className="h-3 w-3" /> Add Fill
                </button>
              </div>
            </form>
          )}
        </section>

        {/* Chart Screenshots */}
        <section className="space-y-3 rounded-lg border border-border bg-surface p-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold">Chart Screenshots ({mediaList.length})</h2>
              <p className="text-[11px] text-muted">
                Images are EXIF-stripped (PNG/JPEG/WebP). Crop out visible account IDs/balances before running AI vision.
              </p>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2">
            <select
              value={stage}
              onChange={(e) => setStage(e.target.value as ScreenshotStage)}
              className="rounded border border-border bg-canvas px-2 py-1 text-xs"
            >
              <option value="pre_trade">Pre-trade</option>
              <option value="entry">Entry</option>
              <option value="in_trade">In-trade</option>
              <option value="exit">Exit</option>
              <option value="post_trade">Post-trade</option>
            </select>
            <input
              type="text"
              placeholder="Timeframe (15m)"
              value={imgTimeframe}
              onChange={(e) => setImgTimeframe(e.target.value)}
              className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
            />
            <input
              type="text"
              placeholder="Caption"
              value={imgCaption}
              onChange={(e) => setImgCaption(e.target.value)}
              className="rounded border border-border bg-canvas px-2 py-1 text-xs"
            />
          </div>

          <label className="flex cursor-pointer items-center justify-center gap-2 rounded border border-dashed border-border bg-canvas p-4 text-xs text-muted hover:border-accent hover:text-ink">
            <Upload className="h-4 w-4" />
            <span>{uploading ? "Uploading & stripping EXIF..." : "Select chart PNG / JPEG / WebP"}</span>
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp"
              className="hidden"
              disabled={uploading}
              onChange={(e) => void handleFileUpload(e.target.files?.[0])}
            />
          </label>

          {mediaList.length > 0 && (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              {mediaList.map((img) => (
                <div key={img.id} className="rounded border border-border bg-canvas p-2">
                  <button
                    type="button"
                    onClick={() => setLightboxUrl(img.original_url)}
                    className="block w-full overflow-hidden rounded"
                  >
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={img.thumbnail_url}
                      alt={img.caption || `${img.stage} chart`}
                      className="h-24 w-full object-cover"
                    />
                  </button>
                  <div className="mt-1.5 flex items-center justify-between font-mono text-[10px] text-muted">
                    <span className="uppercase text-accent">{img.stage}</span>
                    <span>{img.timeframe || `${img.width}x${img.height}`}</span>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => setSelectedAiMediaId(img.id)}
                        title="Select for AI Vision Extraction"
                        className={`inline-flex items-center gap-0.5 ${
                          selectedAiMediaId === img.id ? "text-accent" : "text-muted hover:text-ink"
                        }`}
                      >
                        <Sparkles className="h-3 w-3" />
                        AI
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDeleteMedia(img.id)}
                        aria-label="Delete screenshot"
                        className="text-muted hover:text-loss"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      {/* Phase 4 AI Trade Review & Vision Extraction */}
      <TradeAiPanel
        tradeId={tradeId}
        mediaList={mediaList}
        reviews={aiReviews}
        selectedMediaId={selectedAiMediaId}
        onSelectMediaId={setSelectedAiMediaId}
        onRefresh={loadAll}
      />

      {/* Phase 7 Candle Replay & What-If Simulator */}
      <TradeReplayPanel trade={trade} />

      {/* Post-Trade Review & Psychology */}
      <div className="grid gap-6 lg:grid-cols-3">
        <form
          onSubmit={(e) => void handleSaveReview(e)}
          className="space-y-4 rounded-lg border border-border bg-surface p-4 lg:col-span-2"
        >
          <h2 className="text-sm font-semibold">Post-Trade Review &amp; Psychology Questionnaire</h2>

          <div className="grid gap-3 sm:grid-cols-4">
            <div>
              <label htmlFor="trade-initial-risk" className="block text-xs text-muted">
                Initial Risk ($)
              </label>
              <input
                id="trade-initial-risk"
                type="text"
                value={initialRisk}
                onChange={(e) => setInitialRisk(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
              />
            </div>
            <div>
              <label htmlFor="trade-execution-grade" className="block text-xs text-muted">
                Execution Grade
              </label>
              <select
                id="trade-execution-grade"
                value={review.execution_grade ?? ""}
                onChange={(e) =>
                  setReview((r) => ({
                    ...r,
                    execution_grade: (e.target.value || null) as PostTradeReview["execution_grade"],
                  }))
                }
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              >
                <option value="">—</option>
                <option value="A">A</option>
                <option value="B">B</option>
                <option value="C">C</option>
                <option value="D">D</option>
                <option value="F">F</option>
              </select>
            </div>
            <div>
              <label htmlFor="trade-plan-adherence" className="block text-xs text-muted">
                Plan Adherence
              </label>
              <select
                id="trade-plan-adherence"
                value={review.plan_adherence ?? ""}
                onChange={(e) =>
                  setReview((r) => ({
                    ...r,
                    plan_adherence: (e.target.value || null) as PostTradeReview["plan_adherence"],
                  }))
                }
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              >
                <option value="">—</option>
                <option value="followed">Followed</option>
                <option value="partial">Partial</option>
                <option value="violated">Violated</option>
                <option value="no_plan">No Plan</option>
              </select>
            </div>
            <div>
              <label htmlFor="trade-exit-quality" className="block text-xs text-muted">
                Exit Quality
              </label>
              <select
                id="trade-exit-quality"
                value={review.exit_quality ?? ""}
                onChange={(e) =>
                  setReview((r) => ({
                    ...r,
                    exit_quality: (e.target.value || null) as PostTradeReview["exit_quality"],
                  }))
                }
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              >
                <option value="">—</option>
                <option value="planned">Planned</option>
                <option value="early">Early</option>
                <option value="late">Late</option>
                <option value="stopped">Stopped</option>
                <option value="manual">Manual</option>
              </select>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="trade-planned-stop" className="block text-xs text-muted">
                Planned Stop Loss
              </label>
              <input
                id="trade-planned-stop"
                type="text"
                placeholder="Optional stop price"
                value={plannedStop}
                onChange={(e) => setPlannedStop(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
              />
            </div>
            <div>
              <label htmlFor="trade-planned-target" className="block text-xs text-muted">
                Planned Take Profit
              </label>
              <input
                id="trade-planned-target"
                type="text"
                placeholder="Optional target price"
                value={plannedTarget}
                onChange={(e) => setPlannedTarget(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
              />
            </div>
            <div>
              <label htmlFor="trade-tags" className="block text-xs text-muted">
                Tags (comma-separated, optional type:value)
              </label>
              <input
                id="trade-tags"
                type="text"
                placeholder="e.g. breakout, mistake:chasing"
                value={tagsRaw}
                onChange={(e) => setTagsRaw(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              />
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="trade-mae-price" className="block text-xs text-muted">
                MAE Adverse Price (worst fill/wick)
              </label>
              <input
                id="trade-mae-price"
                type="text"
                placeholder="Optional adverse price"
                value={maePrice}
                onChange={(e) => setMaePrice(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
              />
            </div>
            <div>
              <label htmlFor="trade-mfe-price" className="block text-xs text-muted">
                MFE Favorable Price (best price reached)
              </label>
              <input
                id="trade-mfe-price"
                type="text"
                placeholder="Optional favorable price"
                value={mfePrice}
                onChange={(e) => setMfePrice(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
              />
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="trade-emotion-pre" className="block text-xs text-muted">
                Pre-Trade Emotion
              </label>
              <input
                id="trade-emotion-pre"
                type="text"
                value={psychology.emotion_pre}
                onChange={(e) => setPsychology((p) => ({ ...p, emotion_pre: e.target.value }))}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              />
            </div>
            <div>
              <label htmlFor="trade-emotion-during" className="block text-xs text-muted">
                During-Trade Emotion
              </label>
              <input
                id="trade-emotion-during"
                type="text"
                value={psychology.emotion_during}
                onChange={(e) => setPsychology((p) => ({ ...p, emotion_during: e.target.value }))}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              />
            </div>
            <div>
              <label htmlFor="trade-emotion-post" className="block text-xs text-muted">
                Post-Trade Emotion
              </label>
              <input
                id="trade-emotion-post"
                type="text"
                value={psychology.emotion_post}
                onChange={(e) => setPsychology((p) => ({ ...p, emotion_post: e.target.value }))}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              />
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="trade-confidence" className="block text-xs text-muted">
                Confidence (1–5)
              </label>
              <input
                id="trade-confidence"
                type="number"
                min={1}
                max={5}
                value={psychology.confidence_score ?? ""}
                onChange={(e) =>
                  setPsychology((p) => ({
                    ...p,
                    confidence_score: e.target.value ? Number(e.target.value) : null,
                  }))
                }
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
              />
            </div>
            <div>
              <label htmlFor="trade-fatigue" className="block text-xs text-muted">
                Fatigue Level (1–5)
              </label>
              <input
                id="trade-fatigue"
                type="number"
                min={1}
                max={5}
                value={psychology.fatigue_level ?? ""}
                onChange={(e) =>
                  setPsychology((p) => ({
                    ...p,
                    fatigue_level: e.target.value ? Number(e.target.value) : null,
                  }))
                }
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
              />
            </div>
            <div>
              <label htmlFor="trade-rule-followed" className="block text-xs text-muted">
                Rules Followed?
              </label>
              <select
                id="trade-rule-followed"
                value={
                  psychology.rule_followed === null
                    ? ""
                    : psychology.rule_followed
                      ? "true"
                      : "false"
                }
                onChange={(e) =>
                  setPsychology((p) => ({
                    ...p,
                    rule_followed:
                      e.target.value === "" ? null : e.target.value === "true",
                  }))
                }
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              >
                <option value="">—</option>
                <option value="true">Yes</option>
                <option value="false">No</option>
              </select>
            </div>
          </div>

          <div>
            <label htmlFor="trade-psychology-notes" className="block text-xs text-muted">
              Psychology Notes
            </label>
            <textarea
              id="trade-psychology-notes"
              rows={2}
              value={psychology.psychology_notes}
              onChange={(e) =>
                setPsychology((p) => ({ ...p, psychology_notes: e.target.value }))
              }
              className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="trade-went-well" className="block text-xs text-muted">
                What Went Well
              </label>
              <textarea
                id="trade-went-well"
                rows={2}
                value={review.what_went_well}
                onChange={(e) => setReview((r) => ({ ...r, what_went_well: e.target.value }))}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              />
            </div>
            <div>
              <label htmlFor="trade-what-failed" className="block text-xs text-muted">
                What Failed
              </label>
              <textarea
                id="trade-what-failed"
                rows={2}
                value={review.what_failed}
                onChange={(e) => setReview((r) => ({ ...r, what_failed: e.target.value }))}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              />
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="trade-lesson" className="block text-xs text-muted">
                Key Lesson
              </label>
              <textarea
                id="trade-lesson"
                rows={2}
                value={review.lesson}
                onChange={(e) => setReview((r) => ({ ...r, lesson: e.target.value }))}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              />
            </div>
            <div>
              <label htmlFor="trade-next-action" className="block text-xs text-muted">
                Next Action
              </label>
              <textarea
                id="trade-next-action"
                rows={2}
                value={review.next_action}
                onChange={(e) => setReview((r) => ({ ...r, next_action: e.target.value }))}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              />
            </div>
          </div>

          <div>
            <label htmlFor="trade-notes" className="block text-xs text-muted">
              General Written Notes
            </label>
            <textarea
              id="trade-notes"
              rows={2}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
            />
          </div>

          <button
            type="submit"
            className="rounded bg-accent px-4 py-1.5 text-xs font-medium text-white hover:opacity-90"
          >
            Save Review &amp; Psychology
          </button>
        </form>

        {/* In-Trade Management Comments */}
        <section className="space-y-3 rounded-lg border border-border bg-surface p-4">
          <h2 className="text-sm font-semibold">In-Trade Comments</h2>
          <form onSubmit={(e) => void handleAddComment(e)} className="space-y-2">
            <select
              value={commentType}
              onChange={(e) => setCommentType(e.target.value as typeof commentType)}
              className="w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
            >
              <option value="note">Note</option>
              <option value="stop_move">Stop Move</option>
              <option value="partial_exit">Partial Exit</option>
              <option value="add_on">Add-On</option>
              <option value="management">Management</option>
              <option value="missed_action">Missed Action</option>
            </select>
            <div className="flex gap-2">
              <input
                type="text"
                value={commentText}
                onChange={(e) => setCommentText(e.target.value)}
                placeholder="Log management action..."
                className="flex-1 rounded border border-border bg-canvas px-2 py-1 text-xs"
              />
              <button
                type="submit"
                className="rounded bg-elevated px-3 py-1 text-xs font-medium text-ink hover:bg-border"
              >
                Add
              </button>
            </div>
          </form>

          <div className="space-y-2">
            {trade.in_trade_comments.length === 0 ? (
              <p className="text-xs text-muted">No management events logged.</p>
            ) : (
              trade.in_trade_comments.map((c) => (
                <div key={c.id} className="rounded border border-border bg-canvas p-2 text-xs">
                  <div className="flex justify-between font-mono text-[10px] text-muted">
                    <span className="uppercase text-accent">{c.event_type}</span>
                    <span>{c.event_time.slice(0, 16).replace("T", " ")}</span>
                  </div>
                  <p className="mt-1 text-ink">{c.comment}</p>
                </div>
              ))
            )}
          </div>
        </section>
      </div>

      {lightboxUrl && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-6"
          onClick={() => setLightboxUrl(null)}
        >
          <button
            type="button"
            onClick={() => setLightboxUrl(null)}
            aria-label="Close image preview"
            className="absolute right-4 top-4 rounded bg-surface p-2 text-ink"
          >
            <X className="h-4 w-4" />
          </button>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={lightboxUrl}
            alt="Full chart screenshot"
            className="max-h-[90vh] max-w-[90vw] rounded border border-border"
          />
        </div>
      )}
    </div>
  );
}

export default function TradeDetailPage() {
  const params = useParams<{ tradeId: string }>();
  return <AppShell>{() => <TradeDetailContent tradeId={params.tradeId} />}</AppShell>;
}
