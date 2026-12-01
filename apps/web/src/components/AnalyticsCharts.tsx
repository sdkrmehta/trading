"use client";

import React, { useEffect, useState } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { EquityCurvePoint, SliceBreakdownItem } from "@/lib/types";

export function EquityCurveChart({
  data,
  showCashAdjusted = false,
}: {
  data: EquityCurvePoint[];
  showCashAdjusted?: boolean;
}) {
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    setMounted(true);
  }, []);

  if (!mounted || data.length === 0) {
    return (
      <div className="flex h-64 items-center justify-center text-xs text-muted">
        {data.length === 0 ? "No closed trades in selected period." : "Loading chart..."}
      </div>
    );
  }

  const chartData = data.map((pt) => ({
    label: `${pt.index}. ${pt.date_local}`,
    realizedEquity: Number(pt.realized_equity),
    cashAdjustedEquity: Number(pt.cash_flow_adjusted_equity),
    drawdown: -Number(pt.drawdown),
    symbol: pt.symbol ?? "Cash Flow",
  }));

  return (
    <div className="h-64 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={chartData} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(148, 163, 184, 0.2)" />
          <XAxis dataKey="label" tick={{ fontSize: 10 }} stroke="#94a3b8" />
          <YAxis tick={{ fontSize: 10 }} stroke="#94a3b8" width={60} />
          <Tooltip
            contentStyle={{
              backgroundColor: "#0f172a",
              borderColor: "#334155",
              fontSize: "12px",
              color: "#f1f5f9",
            }}
          />
          <Area
            type="monotone"
            dataKey="realizedEquity"
            name="Realized Trading Equity"
            stroke="#14b8a6"
            fill="#14b8a6"
            fillOpacity={0.18}
            strokeWidth={2}
          />
          {showCashAdjusted && (
            <Area
              type="monotone"
              dataKey="cashAdjustedEquity"
              name="Cash-Flow-Adjusted Equity"
              stroke="#38bdf8"
              fill="none"
              strokeDasharray="4 4"
              strokeWidth={1.5}
            />
          )}
        </AreaChart>
      </ResponsiveContainer>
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

  return (
    <div className="h-48 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={chartData} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(148, 163, 184, 0.2)" />
          <XAxis dataKey="label" tick={{ fontSize: 10 }} stroke="#94a3b8" />
          <YAxis tick={{ fontSize: 10 }} stroke="#94a3b8" width={60} />
          <Tooltip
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
