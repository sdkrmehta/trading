"use client";

import React, { useEffect, useState } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { EquityCurvePoint, SliceBreakdownItem } from "@/lib/types";

export type EquityChartMode = "realized" | "cash_adjusted" | "both";

export function computeTightDomain(values: number[]): [number, number] {
  const finite = values.filter((v) => Number.isFinite(v));
  if (finite.length === 0) return [0, 1];
  const min = Math.min(...finite);
  const max = Math.max(...finite);
  const span = max - min;
  if (span === 0) {
    const pad = Math.max(Math.abs(max) * 0.05, 1);
    return [Number((min - pad).toFixed(4)), Number((max + pad).toFixed(4))];
  }
  const pad = span * 0.12;
  return [Number((min - pad).toFixed(4)), Number((max + pad).toFixed(4))];
}

function formatAxisValue(value: number): string {
  if (!Number.isFinite(value)) return "0";
  const abs = Math.abs(value);
  const decimals = abs >= 1000 ? 0 : abs >= 10 ? 2 : 3;
  return Number(value.toFixed(decimals)).toLocaleString("en-US", {
    maximumFractionDigits: decimals,
  });
}

export function EquityCurveChart({
  data,
  showCashAdjusted = false,
  defaultMode,
}: {
  data: EquityCurvePoint[];
  showCashAdjusted?: boolean;
  defaultMode?: EquityChartMode;
}) {
  const [mounted, setMounted] = useState(false);
  const hasCashFlows = data.some(
    (pt) => pt.event_type === "cash_movement" || pt.cash_flow_adjusted_equity !== pt.realized_equity
  );
  const resolvedDefault: EquityChartMode =
    defaultMode ?? (showCashAdjusted && hasCashFlows ? "both" : "realized");
  const [mode, setMode] = useState<EquityChartMode>(resolvedDefault);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    setMode(defaultMode ?? (showCashAdjusted && hasCashFlows ? "both" : "realized"));
  }, [defaultMode, showCashAdjusted, hasCashFlows]);

  if (!mounted || data.length === 0) {
    return (
      <div className="flex h-64 items-center justify-center text-xs text-muted">
        {data.length === 0 ? "No closed trades in selected period." : "Loading chart..."}
      </div>
    );
  }

  const activeMode: EquityChartMode = hasCashFlows ? mode : "realized";
  const tradeOnlyPoints = data.filter((pt) => pt.event_type !== "cash_movement");
  const visiblePoints =
    activeMode === "realized" && tradeOnlyPoints.length > 0 ? tradeOnlyPoints : data;

  const chartData = visiblePoints.map((pt, idx) => ({
    label: `${activeMode === "realized" ? idx + 1 : pt.index}. ${pt.date_local}`,
    realizedEquity: Number(pt.realized_equity),
    cashAdjustedEquity: Number(pt.cash_flow_adjusted_equity),
    drawdown: -Number(pt.drawdown),
    symbol: pt.symbol ?? "Cash Flow",
  }));

  const realizedDomain = computeTightDomain(chartData.map((d) => d.realizedEquity));
  const cashDomain = computeTightDomain(chartData.map((d) => d.cashAdjustedEquity));
  const showZeroRef =
    activeMode !== "cash_adjusted" && realizedDomain[0] < 0 && realizedDomain[1] > 0;

  return (
    <div className="space-y-2">
      {hasCashFlows && (
        <div className="flex flex-wrap items-center justify-end gap-1.5 text-[11px]">
          {(
            [
              { id: "realized", label: "Realized Equity" },
              { id: "cash_adjusted", label: "Cash-Adjusted" },
              { id: "both", label: "Dual Axis" },
            ] as const
          ).map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setMode(opt.id)}
              className={`rounded border px-2 py-0.5 transition-colors ${
                activeMode === opt.id
                  ? "border-accent bg-accent/15 font-medium text-accent"
                  : "border-border text-muted hover:text-ink"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      )}

      <div className="h-64 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={chartData} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(148, 163, 184, 0.2)" />
            <XAxis dataKey="label" tick={{ fontSize: 10 }} stroke="#94a3b8" />

            {activeMode !== "cash_adjusted" && (
              <YAxis
                yAxisId="realized"
                type="number"
                domain={realizedDomain}
                tickFormatter={formatAxisValue}
                tick={{ fontSize: 10 }}
                stroke="#14b8a6"
                width={64}
              />
            )}

            {activeMode !== "realized" && (
              <YAxis
                yAxisId="cash"
                orientation={activeMode === "both" ? "right" : "left"}
                type="number"
                domain={cashDomain}
                tickFormatter={formatAxisValue}
                tick={{ fontSize: 10 }}
                stroke="#38bdf8"
                width={64}
              />
            )}

            <Tooltip
              formatter={(value) => formatAxisValue(Number(value))}
              contentStyle={{
                backgroundColor: "#0f172a",
                borderColor: "#334155",
                fontSize: "12px",
                color: "#f1f5f9",
              }}
            />
            {activeMode === "both" && <Legend wrapperStyle={{ fontSize: "11px" }} />}

            {showZeroRef && (
              <ReferenceLine
                yAxisId="realized"
                y={0}
                stroke="rgba(148, 163, 184, 0.45)"
                strokeDasharray="3 3"
              />
            )}

            {activeMode !== "cash_adjusted" && (
              <Area
                yAxisId="realized"
                type="monotone"
                dataKey="realizedEquity"
                name="Realized Trading Equity"
                stroke="#14b8a6"
                fill="#14b8a6"
                fillOpacity={0.18}
                strokeWidth={2}
                dot={{ r: 3, fill: "#14b8a6", strokeWidth: 0 }}
                activeDot={{ r: 5 }}
              />
            )}

            {activeMode !== "realized" && (
              <Area
                yAxisId="cash"
                type="monotone"
                dataKey="cashAdjustedEquity"
                name="Cash-Flow-Adjusted Equity"
                stroke="#38bdf8"
                fill={activeMode === "cash_adjusted" ? "#38bdf8" : "none"}
                fillOpacity={activeMode === "cash_adjusted" ? 0.14 : 0}
                strokeDasharray={activeMode === "both" ? "4 4" : undefined}
                strokeWidth={activeMode === "cash_adjusted" ? 2 : 1.75}
                dot={{ r: 2.5, fill: "#38bdf8", strokeWidth: 0 }}
                activeDot={{ r: 5 }}
              />
            )}
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function DrawdownChart({ data }: { data: EquityCurvePoint[] }) {
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    setMounted(true);
  }, []);

  if (!mounted || data.length === 0) {
    return (
      <div className="flex h-48 items-center justify-center text-xs text-muted">
        {data.length === 0 ? "No drawdown series available." : "Loading chart..."}
      </div>
    );
  }

  const chartData = data.map((pt) => ({
    label: `${pt.index}. ${pt.date_local}`,
    drawdown: -Number(pt.drawdown),
  }));
  const minDd = Math.min(...chartData.map((d) => d.drawdown), 0);
  const ddPad = minDd === 0 ? 1 : Math.abs(minDd) * 0.12;
  const ddDomain: [number, number] = [Number((minDd - ddPad).toFixed(4)), 0];

  return (
    <div className="h-48 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={chartData} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(148, 163, 184, 0.2)" />
          <XAxis dataKey="label" tick={{ fontSize: 10 }} stroke="#94a3b8" />
          <YAxis
            type="number"
            domain={ddDomain}
            tickFormatter={formatAxisValue}
            tick={{ fontSize: 10 }}
            stroke="#94a3b8"
            width={60}
          />
          <Tooltip
            formatter={(value) => formatAxisValue(Number(value))}
            contentStyle={{
              backgroundColor: "#0f172a",
              borderColor: "#334155",
              fontSize: "12px",
              color: "#f1f5f9",
            }}
          />
          <Area
            type="monotone"
            dataKey="drawdown"
            name="Drawdown"
            stroke="#ef4444"
            fill="#ef4444"
            fillOpacity={0.2}
            strokeWidth={1.5}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

export function SlicePnlBarChart({
  items,
  onSelectSlice,
}: {
  items: SliceBreakdownItem[];
  onSelectSlice?: (slice: SliceBreakdownItem) => void;
}) {
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    setMounted(true);
  }, []);

  if (!mounted || items.length === 0) {
    return (
      <div className="flex h-52 items-center justify-center text-xs text-muted">
        {items.length === 0 ? "No slice data." : "Loading chart..."}
      </div>
    );
  }

  const chartData = items.map((s) => ({
    label: s.label,
    netPnl: Number(s.net_pnl),
    raw: s,
  }));

  return (
    <div className="h-52 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={chartData} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(148, 163, 184, 0.2)" />
          <XAxis dataKey="label" tick={{ fontSize: 10 }} stroke="#94a3b8" />
          <YAxis tick={{ fontSize: 10 }} stroke="#94a3b8" width={55} />
          <Tooltip
            contentStyle={{
              backgroundColor: "#0f172a",
              borderColor: "#334155",
              fontSize: "12px",
              color: "#f1f5f9",
            }}
          />
          <Bar
            dataKey="netPnl"
            name="Net P&L"
            onClick={(entry) => {
              const payload = (entry as { payload?: { raw?: SliceBreakdownItem } })?.payload;
              if (payload?.raw && onSelectSlice) {
                onSelectSlice(payload.raw);
              }
            }}
            className="cursor-pointer"
          >
            {chartData.map((entry, index) => (
              <Cell
                key={`cell-${index}`}
                fill={entry.netPnl >= 0 ? "#22c55e" : "#ef4444"}
              />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
