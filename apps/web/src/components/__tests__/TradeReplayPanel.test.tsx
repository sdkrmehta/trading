import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TradeReplayPanel } from "../TradeReplayPanel";
import type { TradeRoundTrip } from "../../lib/types";

const BASE_TRADE: TradeRoundTrip = {
  id: "tr-1",
  user_id: "u1",
  account_id: "a1",
  instrument_id: "i1",
  symbol: "AAPL",
  asset_class: "stocks_etfs",
  accounting_mode: "netting",
  cost_basis_method: "weighted_avg",
  direction: "long",
  status: "closed",
  open_time: "2026-12-01T14:30:00Z",
  close_time: "2026-12-01T15:00:00Z",
  hold_duration_seconds: 1800,
  total_entry_qty: "10",
  total_exit_qty: "10",
  remaining_qty: "0",
  avg_entry_price: "200.00",
  avg_exit_price: "205.00",
  gross_pnl: "50.00",
  commission: "2.00",
  swap_financing: "0",
  other_fees: "0",
  taxes: "0",
  net_pnl: "48.00",
  broker_reported_pnl: null,
  planned_stop: "198.00",
  planned_target: "208.00",
  initial_planned_risk: "20.00",
  r_multiple: "2.40",
  mae_price: null,
  mfe_price: null,
  mae_amount: null,
  mfe_amount: null,
  mae_r: null,
  mfe_r: null,
  strategy_id: null,
  strategy_version: null,
  strategy_group_id: null,
  strategy_group_name: null,
  strategy_group_type: null,
  setup: "",
  timeframe: "15m",
  calculation_version: "1.0.0",
  trade_plan_id: null,
  execution_ids: [],
  is_breakeven: false,
  currency: "USD",
  provenance: "manual",
  has_user_overrides: false,
  tags: [],
  checklist_responses: [],
  psychology: {
    emotion_pre: "",
    emotion_during: "",
    emotion_post: "",
    confidence_score: null,
    fatigue_level: null,
    rule_followed: null,
    psychology_notes: "",
  },
  post_trade_review: {
    execution_grade: null,
    plan_adherence: null,
    exit_quality: null,
    what_went_well: "",
    what_failed: "",
    lesson: "",
    next_action: "",
  },
  notes: "",
  in_trade_comments: [],
  screenshot_count: 0,
  created_at: "2026-12-01T14:30:00Z",
  updated_at: "2026-12-01T15:00:00Z",
};

describe("TradeReplayPanel", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("runs candle replay simulation, displays provenance and limitations, and steps bar scrubber", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          trade_id: "tr-1",
          symbol: "AAPL",
          direction: "long",
          timeframe: "15m",
          candles: [
            {
              index: 1,
              timestamp: "2026-12-01T14:30:00Z",
              open: "200.00",
              high: "203.00",
              low: "199.50",
              close: "202.50",
              volume: "1000",
              running_pnl: "23.00",
              running_r: "1.15",
              triggered_event: "none",
            },
            {
              index: 2,
              timestamp: "2026-12-01T14:45:00Z",
              open: "202.50",
              high: "209.00",
              low: "202.00",
              close: "208.50",
              volume: "1400",
              running_pnl: "78.00",
              running_r: "3.90",
              triggered_event: "target",
            },
          ],
          fill_markers: [],
          comparison: {
            actual_net_pnl: "48.00",
            actual_r_multiple: "2.40",
            simulated_exit_time: "2026-12-01T14:45:00Z",
            simulated_exit_price: "208.00",
            simulated_exit_reason: "target",
            simulated_gross_pnl: "80.00",
            simulated_fees: "2.00",
            simulated_net_pnl: "78.00",
            simulated_r_multiple: "3.90",
            delta_net_pnl: "30.00",
            bar_conflict_count: 0,
          },
          data_provenance: ["csv_import"],
          license_notices: ["Exchange CSV owned by trader"],
          assumptions: {
            timeframe: "15m",
            contract_size: "1",
            slippage_points: "0",
            simulated_fees: "2.00",
            same_bar_ordering: "stop_first_conservative",
          },
          limitations: ["Bar-level OHLC only; intrabar tick sequence is unknown."],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );

    render(<TradeReplayPanel trade={BASE_TRADE} />);

    fireEvent.click(screen.getByRole("button", { name: "Run Replay & What-If" }));

    await waitFor(() => {
      expect(screen.getByLabelText("Candle replay chart")).toBeInTheDocument();
      expect(screen.getByText("Bar 2 / 2")).toBeInTheDocument();
      expect(screen.getByText(/Exchange CSV owned by trader/)).toBeInTheDocument();
      expect(screen.getByText(/intrabar tick sequence is unknown/)).toBeInTheDocument();
      expect(screen.getByText("+30.00")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Step back" }));
    expect(screen.getByText("Bar 1 / 2")).toBeInTheDocument();
  });
});
