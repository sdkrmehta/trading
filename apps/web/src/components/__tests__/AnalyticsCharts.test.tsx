import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { EquityCurvePoint } from "@/lib/types";
import { computeTightDomain, EquityCurveChart } from "../AnalyticsCharts";

const MIXED_CASH_AND_TRADES: EquityCurvePoint[] = [
  {
    index: 1,
    timestamp: "2026-12-01T08:00:00Z",
    date_local: "2026-12-01",
    trade_id: null,
    symbol: null,
    event_type: "cash_movement",
    delta_pnl: "0",
    cumulative_trading_pnl: "0",
    realized_equity: "0",
    cash_flow_delta: "2000",
    cash_flow_adjusted_equity: "2000",
    drawdown: "0",
    drawdown_pct: null,
  },
  {
    index: 2,
    timestamp: "2026-12-01T10:00:00Z",
    date_local: "2026-12-01",
    trade_id: "t1",
    symbol: "EURUSD",
    event_type: "trade",
    delta_pnl: "-6.80",
    cumulative_trading_pnl: "-6.80",
    realized_equity: "-6.80",
    cash_flow_delta: "0",
    cash_flow_adjusted_equity: "1993.20",
    drawdown: "6.80",
    drawdown_pct: null,
  },
  {
    index: 3,
    timestamp: "2026-12-04T10:00:00Z",
    date_local: "2026-12-04",
    trade_id: "t2",
    symbol: "EURUSD",
    event_type: "trade",
    delta_pnl: "14.59",
    cumulative_trading_pnl: "7.79",
    realized_equity: "7.79",
    cash_flow_delta: "0",
    cash_flow_adjusted_equity: "2007.79",
    drawdown: "0",
    drawdown_pct: "0",
  },
];

describe("AnalyticsCharts", () => {
  it("computes tight padded domains without forcing zero baseline", () => {
    const [lo1, hi1] = computeTightDomain([-6.8, 7.79]);
    expect(lo1).toBeLessThan(-6.8);
    expect(lo1).toBeGreaterThan(-10);
    expect(hi1).toBeGreaterThan(7.79);
    expect(hi1).toBeLessThan(11);

    // High starting balance ($10,000) with small net move should stay zoomed in
    const [lo2, hi2] = computeTightDomain([9995, 10007.79]);
    expect(lo2).toBeGreaterThan(9990);
    expect(hi2).toBeLessThan(10012);

    // Single or flat points still produce a non-degenerate range
    const [lo3, hi3] = computeTightDomain([50]);
    expect(lo3).toBeLessThan(50);
    expect(hi3).toBeGreaterThan(50);
  });

  it("renders Realized / Cash-Adjusted / Dual Axis controls when cash flows exist", async () => {
    render(
      <EquityCurveChart
        data={MIXED_CASH_AND_TRADES}
        showCashAdjusted={true}
        defaultMode="realized"
      />
    );

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Realized Equity" })).toBeInTheDocument();
    });

    const realizedBtn = screen.getByRole("button", { name: "Realized Equity" });
    const cashBtn = screen.getByRole("button", { name: "Cash-Adjusted" });
    const dualBtn = screen.getByRole("button", { name: "Dual Axis" });

    expect(realizedBtn.className).toContain("text-accent");

    fireEvent.click(cashBtn);
    expect(cashBtn.className).toContain("text-accent");

    fireEvent.click(dualBtn);
    expect(dualBtn.className).toContain("text-accent");
  });
});
