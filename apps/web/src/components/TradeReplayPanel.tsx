"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Pause, Play, RotateCcw, SkipBack, SkipForward, Upload } from "lucide-react";
import {
  ApiError,
  fetchExnessCandlesForTrade,
  importCandlesCsv,
  simulateTradeReplay,
} from "@/lib/api";
import type {
  CandleSource,
  CandleTimeframe,
  ReplayBarPoint,
  ReplaySimulationResponse,
  TradeRoundTrip,
} from "@/lib/types";

function CandleChartSvg({
  candles,
  stepCount,
  entryPrice,
  stopPrice,
  targetPrice,
  simulatedExitIndex,
}: {
  candles: ReplayBarPoint[];
  stepCount: number;
  entryPrice: string;
  stopPrice: string;
  targetPrice: string;
  simulatedExitIndex: number | null;
}) {
  const visible = candles.slice(0, Math.max(1, stepCount));
  if (visible.length === 0) return null;

  const width = 760;
  const height = 220;
  const padX = 24;
  const padY = 18;

  const prices: number[] = [];
  for (const b of visible) {
    prices.push(Number(b.high), Number(b.low));
  }
  const entryNum = Number(entryPrice);
  if (Number.isFinite(entryNum)) prices.push(entryNum);
  const stopNum = stopPrice.trim() ? Number(stopPrice) : NaN;
  if (Number.isFinite(stopNum)) prices.push(stopNum);
  const targetNum = targetPrice.trim() ? Number(targetPrice) : NaN;
  if (Number.isFinite(targetNum)) prices.push(targetNum);

  const minPrice = Math.min(...prices);
  const maxPrice = Math.max(...prices);
  const span = Math.max(maxPrice - minPrice, 1e-6);

  const yFor = (val: number) =>
    padY + ((maxPrice - val) / span) * (height - padY * 2);

  const slotW = (width - padX * 2) / Math.max(candles.length, 1);
  const candleW = Math.max(4, Math.min(18, slotW * 0.65));

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label="Candle replay chart"
      className="h-56 w-full rounded border border-border bg-canvas"
    >
      {/* Entry Line */}
      {Number.isFinite(entryNum) && (
        <line
          x1={padX}
          x2={width - padX}
          y1={yFor(entryNum)}
          y2={yFor(entryNum)}
          stroke="currentColor"
          strokeDasharray="4 4"
          className="text-accent/70"
        />
      )}
      {/* Hypothetical / Planned Stop Line */}
      {Number.isFinite(stopNum) && (
        <line
          x1={padX}
          x2={width - padX}
          y1={yFor(stopNum)}
          y2={yFor(stopNum)}
          stroke="#ef4444"
          strokeDasharray="3 3"
        />
      )}
      {/* Hypothetical / Planned Target Line */}
      {Number.isFinite(targetNum) && (
        <line
          x1={padX}
          x2={width - padX}
          y1={yFor(targetNum)}
          y2={yFor(targetNum)}
          stroke="#22c55e"
          strokeDasharray="3 3"
        />
      )}

      {visible.map((bar, i) => {
        const xCenter = padX + i * slotW + slotW / 2;
        const o = Number(bar.open);
        const c = Number(bar.close);
        const h = Number(bar.high);
        const lowVal = Number(bar.low);
        const bullish = c >= o;
        const top = yFor(Math.max(o, c));
        const bottom = yFor(Math.min(o, c));
        const bodyH = Math.max(2, bottom - top);
        const fill = bullish ? "#22c55e" : "#ef4444";
        const isExitBar = simulatedExitIndex !== null && bar.index === simulatedExitIndex;

        return (
          <g key={bar.index}>
            <line
              x1={xCenter}
              x2={xCenter}
              y1={yFor(h)}
              y2={yFor(lowVal)}
              stroke={fill}
              strokeWidth={1.5}
            />
            <rect
              x={xCenter - candleW / 2}
              y={top}
              width={candleW}
              height={bodyH}
              fill={fill}
              opacity={0.9}
            />
            {isExitBar && (
              <circle cx={xCenter} cy={yFor(c)} r={4.5} fill="#f59e0b" />
            )}
          </g>
        );
      })}
    </svg>
  );
}

export function TradeReplayPanel({ trade }: { trade: TradeRoundTrip }) {
  const [timeframe, setTimeframe] = useState<CandleTimeframe>("15m");
  const [source, setSource] = useState<CandleSource>("csv_import");
  const [licenseNote, setLicenseNote] = useState(
    "User-imported OHLC CSV (personal historical research)"
  );
  const [hypStop, setHypStop] = useState(trade.planned_stop ?? "");
  const [hypTarget, setHypTarget] = useState(trade.planned_target ?? "");
  const [trailingPts, setTrailingPts] = useState("");
  const [slippagePts, setSlippagePts] = useState("0");
  const [simComm, setSimComm] = useState("");
  const [stopFirst, setStopFirst] = useState(true);

  const [sim, setSim] = useState<ReplaySimulationResponse | null>(null);
  const [stepIndex, setStepIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const runSimulation = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await simulateTradeReplay(trade.id, {
        timeframe,
        hypothetical_stop_price: hypStop.trim() || null,
        hypothetical_target_price: hypTarget.trim() || null,
        trailing_stop_points: trailingPts.trim() || null,
        slippage_points: slippagePts.trim() || "0",
        simulated_commission: simComm.trim() || null,
        conservative_stop_first: stopFirst,
      });
      setSim(res);
      setStepIndex(res.candles.length);
      setPlaying(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to run replay simulation");
    } finally {
      setBusy(false);
    }
  }, [trade.id, timeframe, hypStop, hypTarget, trailingPts, slippagePts, simComm, stopFirst]);

  useEffect(() => {
    if (!playing || !sim || sim.candles.length === 0) return;
    const timer = window.setInterval(() => {
      setStepIndex((prev) => {
        if (prev >= sim.candles.length) {
          setPlaying(false);
          return prev;
        }
        return prev + 1;
      });
    }, 450);
    return () => window.clearInterval(timer);
  }, [playing, sim]);

  const handleUploadCsv = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    setError(null);
    setStatusMsg(null);
    try {
      const res = await importCandlesCsv({
        file,
        symbol: trade.symbol,
        timeframe,
        source,
        license_note: licenseNote,
      });
      setStatusMsg(
        `Loaded ${res.inserted_count} new / ${res.updated_count} updated ${res.timeframe} OHLC bars for ${res.symbol}.`
      );
      await runSimulation();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "OHLC CSV import failed");
      setBusy(false);
    }
  };

  const handleFetchExness = async () => {
    setBusy(true);
    setError(null);
    setStatusMsg(null);
    try {
      const res = await fetchExnessCandlesForTrade(trade.id, timeframe);
      setStatusMsg(
        `Synced ${res.inserted_count} new / ${res.updated_count} updated Exness candles.`
      );
      await runSimulation();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Exness candle sync failed");
      setBusy(false);
    }
  };

  const activeBar = useMemo(() => {
    if (!sim || sim.candles.length === 0 || stepIndex <= 0) return null;
    return sim.candles[Math.min(stepIndex - 1, sim.candles.length - 1)];
  }, [sim, stepIndex]);

  const exitBarIndex = useMemo(() => {
    if (!sim) return null;
    const hit = sim.candles.find((b) => b.triggered_event !== "none");
    return hit ? hit.index : null;
  }, [sim]);

  return (
    <section className="space-y-4 rounded-lg border border-border bg-surface p-4">
      <div className="flex flex-col justify-between gap-2 border-b border-border pb-3 sm:flex-row sm:items-center">
        <div>
          <h2 className="text-sm font-semibold">Phase 7 Candle Replay &amp; What-If Simulator</h2>
          <p className="text-xs text-muted">
            Step through bar-level OHLC candles with timestamp-aligned fills and test hypothetical exit scenarios.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded border border-border bg-canvas px-2.5 py-1 text-xs font-medium text-ink hover:bg-elevated">
            <Upload className="h-3.5 w-3.5" />
            <span>Import OHLC CSV</span>
            <input
              type="file"
              accept=".csv,text/csv"
              className="hidden"
              onChange={(e) => void handleUploadCsv(e.target.files?.[0])}
            />
          </label>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleFetchExness()}
            className="rounded border border-border bg-canvas px-2.5 py-1 text-xs font-medium text-ink hover:bg-elevated disabled:opacity-50"
          >
            Fetch Exness Candles
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void runSimulation()}
            className="rounded bg-accent px-3 py-1 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
          >
            {busy ? "Simulating..." : "Run Replay & What-If"}
          </button>
        </div>
      </div>

      {statusMsg && (
        <div className="rounded border border-gain/40 bg-gain/10 px-3 py-2 text-xs text-gain">
          {statusMsg}
        </div>
      )}
      {error && (
        <div role="alert" className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
          {error}
        </div>
      )}

      {/* Parameters */}
      <div className="grid gap-2 sm:grid-cols-4 lg:grid-cols-8">
        <div>
          <label className="block text-[11px] text-muted">Timeframe</label>
          <select
            aria-label="Replay timeframe"
            value={timeframe}
            onChange={(e) => setTimeframe(e.target.value as CandleTimeframe)}
            className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
          >
            <option value="1m">1m</option>
            <option value="5m">5m</option>
            <option value="15m">15m</option>
            <option value="1h">1h</option>
            <option value="4h">4h</option>
            <option value="1d">1d</option>
          </select>
        </div>
        <div>
          <label className="block text-[11px] text-muted">What-If Stop</label>
          <input
            type="text"
            aria-label="Hypothetical stop price"
            placeholder="Price"
            value={hypStop}
            onChange={(e) => setHypStop(e.target.value)}
            className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
          />
        </div>
        <div>
          <label className="block text-[11px] text-muted">What-If Target</label>
          <input
            type="text"
            aria-label="Hypothetical target price"
            placeholder="Price"
            value={hypTarget}
            onChange={(e) => setHypTarget(e.target.value)}
            className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
          />
        </div>
        <div>
          <label className="block text-[11px] text-muted">Trailing Dist (Pts)</label>
          <input
            type="text"
            aria-label="Trailing stop points"
            placeholder="Optional"
            value={trailingPts}
            onChange={(e) => setTrailingPts(e.target.value)}
            className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
          />
        </div>
        <div>
          <label className="block text-[11px] text-muted">Slippage (Pts)</label>
          <input
            type="text"
            aria-label="Slippage points"
            value={slippagePts}
            onChange={(e) => setSlippagePts(e.target.value)}
            className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
          />
        </div>
        <div>
          <label className="block text-[11px] text-muted">Simulated Fees</label>
          <input
            type="text"
            aria-label="Simulated commission"
            placeholder="Actual"
            value={simComm}
            onChange={(e) => setSimComm(e.target.value)}
            className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
          />
        </div>
        <div>
          <label className="block text-[11px] text-muted">Source Tag</label>
          <select
            aria-label="Candle source"
            value={source}
            onChange={(e) => setSource(e.target.value as CandleSource)}
            className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
          >
            <option value="csv_import">CSV Import</option>
            <option value="manual">Manual</option>
            <option value="other">Other</option>
          </select>
        </div>
        <div className="flex flex-col justify-end pb-1">
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-ink">
            <input
              type="checkbox"
              checked={stopFirst}
              onChange={(e) => setStopFirst(e.target.checked)}
            />
            <span>Stop-First Tie</span>
          </label>
        </div>
      </div>

      <input
        type="text"
        aria-label="Historical data license note"
        value={licenseNote}
        onChange={(e) => setLicenseNote(e.target.value)}
        placeholder="Data provenance & license note"
        className="w-full rounded border border-border bg-canvas px-2.5 py-1 text-xs text-muted"
      />

      {sim && (
        <div className="space-y-4">
          {sim.candles.length > 0 && (
            <>
              <CandleChartSvg
                candles={sim.candles}
                stepCount={stepIndex}
                entryPrice={trade.avg_entry_price}
                stopPrice={hypStop}
                targetPrice={hypTarget}
                simulatedExitIndex={exitBarIndex}
              />

              {/* Replay Scrubber */}
              <div className="flex flex-wrap items-center gap-2 rounded border border-border bg-canvas px-3 py-2 font-mono text-xs">
                <button
                  type="button"
                  aria-label="Reset replay"
                  onClick={() => {
                    setPlaying(false);
                    setStepIndex(1);
                  }}
                  className="rounded border border-border p-1 text-muted hover:text-ink"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  aria-label="Step back"
                  onClick={() => setStepIndex((s) => Math.max(1, s - 1))}
                  className="rounded border border-border p-1 text-muted hover:text-ink"
                >
                  <SkipBack className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  aria-label={playing ? "Pause replay" : "Play replay"}
                  onClick={() => {
                    if (stepIndex >= sim.candles.length) setStepIndex(1);
                    setPlaying((p) => !p);
                  }}
                  className="rounded bg-accent px-2 py-1 text-white hover:opacity-90"
                >
                  {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                </button>
                <button
                  type="button"
                  aria-label="Step forward"
                  onClick={() => setStepIndex((s) => Math.min(sim.candles.length, s + 1))}
                  className="rounded border border-border p-1 text-muted hover:text-ink"
                >
                  <SkipForward className="h-3.5 w-3.5" />
                </button>
                <input
                  type="range"
                  aria-label="Replay bar slider"
                  min={1}
                  max={sim.candles.length}
                  value={Math.max(1, stepIndex)}
                  onChange={(e) => setStepIndex(Number(e.target.value))}
                  className="flex-1"
                />
                <span>
                  Bar {stepIndex} / {sim.candles.length}
                </span>
                {activeBar && (
                  <span className="text-muted">
                    O:{activeBar.open} H:{activeBar.high} L:{activeBar.low} C:{activeBar.close} | PnL:{" "}
                    {activeBar.running_pnl}
                    {activeBar.running_r ? ` (${activeBar.running_r}R)` : ""}
                  </span>
                )}
              </div>
            </>
          )}

          {/* Comparison Cards */}
          <div className="grid gap-3 font-mono text-xs sm:grid-cols-4">
            <div className="rounded border border-border bg-canvas p-3">
              <div className="text-[10px] text-muted">ACTUAL NET P&amp;L / R</div>
              <div className="mt-1 font-semibold text-ink">
                {sim.comparison.actual_net_pnl}{" "}
                {sim.comparison.actual_r_multiple ? `(${sim.comparison.actual_r_multiple}R)` : ""}
              </div>
            </div>
            <div className="rounded border border-border bg-canvas p-3">
              <div className="text-[10px] text-muted">WHAT-IF NET P&amp;L / R</div>
              <div className="mt-1 font-semibold text-ink">
                {sim.comparison.simulated_net_pnl}{" "}
                {sim.comparison.simulated_r_multiple
                  ? `(${sim.comparison.simulated_r_multiple}R)`
                  : ""}
              </div>
            </div>
            <div className="rounded border border-border bg-canvas p-3">
              <div className="text-[10px] text-muted">DELTA VS ACTUAL</div>
              <div
                className={`mt-1 font-semibold ${
                  Number(sim.comparison.delta_net_pnl) >= 0 ? "text-gain" : "text-loss"
                }`}
              >
                {Number(sim.comparison.delta_net_pnl) > 0 ? "+" : ""}
                {sim.comparison.delta_net_pnl}
              </div>
            </div>
            <div className="rounded border border-border bg-canvas p-3">
              <div className="text-[10px] text-muted">EXIT TRIGGER &amp; PRICE</div>
              <div className="mt-1 font-semibold uppercase text-ink">
                {sim.comparison.simulated_exit_reason}{" "}
                {sim.comparison.simulated_exit_price
                  ? `@ ${sim.comparison.simulated_exit_price}`
                  : ""}
              </div>
            </div>
          </div>

          {/* Mandatory Provenance, Licensing & Limitations Banner */}
          <div className="space-y-1 rounded border border-border bg-elevated p-3 text-xs text-muted">
            <div>
              <span className="font-semibold text-ink">Data Provenance:</span>{" "}
              {sim.data_provenance.join(", ")} &middot;{" "}
              <span className="font-semibold text-ink">Licenses:</span>{" "}
              {sim.license_notices.join(" | ")}
            </div>
            <div>
              <span className="font-semibold text-ink">Assumptions:</span>{" "}
              Contract {sim.assumptions.contract_size} &middot; Slippage{" "}
              {sim.assumptions.slippage_points} pts &middot; Fees {sim.assumptions.simulated_fees}{" "}
              &middot; Same-bar order: {sim.assumptions.same_bar_ordering}
            </div>
            <div>
              <span className="font-semibold text-ink">Limitations:</span>{" "}
              {sim.limitations.join(" ")}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
