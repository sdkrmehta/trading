import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ThemeProvider } from "../../../components/ThemeProvider";
import AnalyticsPage from "../page";

describe("AnalyticsPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders analytics KPIs, sample warnings, and supports slice click-through drill-down", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/auth/me")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "u1",
              email: "t@example.com",
              display_name: "Trader",
              role: "owner",
              timezone: "UTC",
              base_currency: "USD",
              preferences: { theme: "dark", default_risk_percent: "1.0" },
              created_at: "2026-12-01T00:00:00Z",
              last_login_at: null,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (
        url.includes("/accounts") ||
        (url.includes("/strategies") && !url.includes("/analytics/"))
      ) {
        return Promise.resolve(
          new Response(JSON.stringify([]), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url.includes("/trades")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: "trade-abc12345",
                  symbol: "EURUSD",
                  direction: "long",
                  net_pnl: "250",
                  currency: "USD",
                  r_multiple: "2.5",
                  provenance: "manual",
                },
              ],
              total: 1,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (url.includes("/analytics/overview")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              assumptions: {
                calculation_version: "1.0.0",
                display_timezone: "UTC",
                breakeven_rule: "net_pnl == 0",
                equity_curve_basis: "realized_equity",
                sharpe_return_interval: "daily_active_trading_days",
                annualization_days: 252,
                risk_free_rate: "0",
                slippage_reference: "trade_plan.planned_entry",
                multi_currency_warning: null,
                sample_warnings: ["Small daily sample (1 trading days < 20): Sharpe/Sortino are noisy."],
              },
              kpis: {
                total_closed_trades: 1,
                open_trades_count: 0,
                win_count: 1,
                loss_count: 0,
                breakeven_count: 0,
                gross_pnl: "255",
                total_commission: "5",
                total_swap: "0",
                total_other_fees: "0",
                total_taxes: "0",
                total_fees: "5",
                net_pnl: "250",
                win_rate_pct: "100",
                profit_factor: null,
                expectancy: "250",
                expectancy_r: "2.5",
                r_sample_count: 1,
                avg_win: "250",
                avg_loss: null,
                largest_win: "250",
                largest_loss: null,
                avg_hold_seconds: 1800,
                max_drawdown: "0",
                max_drawdown_pct: "0",
                recovery_factor: null,
                max_consecutive_wins: 1,
                max_consecutive_losses: 0,
                current_streak: 1,
                sharpe_ratio: null,
                sortino_ratio: null,
                trading_days_count: 1,
                sqn: null,
                avg_execution_slippage: null,
                slippage_sample_count: 0,
                currencies_present: ["USD"],
              },
              best_setup: null,
              worst_setup: null,
              equity_curve: [
                {
                  index: 1,
                  timestamp: "2026-12-01T10:00:00Z",
                  date_local: "2026-12-01",
                  trade_id: "trade-abc12345",
                  symbol: "EURUSD",
                  event_type: "trade",
                  delta_pnl: "250",
                  cumulative_trading_pnl: "250",
                  realized_equity: "10250",
                  cash_flow_delta: "0",
                  cash_flow_adjusted_equity: "10250",
                  drawdown: "0",
                  drawdown_pct: "0",
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (url.includes("/analytics/strategies")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              assumptions: {
                calculation_version: "1.0.0",
                display_timezone: "UTC",
                breakeven_rule: "net_pnl == 0",
                equity_curve_basis: "realized_equity",
                sharpe_return_interval: "daily_active_trading_days",
                annualization_days: 252,
                risk_free_rate: "0",
                slippage_reference: "trade_plan.planned_entry",
                multi_currency_warning: null,
                sample_warnings: [],
              },
              by_strategy: [
                {
                  key: "s1:v1",
                  label: "London Breakout (v1)",
                  trade_count: 1,
                  win_count: 1,
                  loss_count: 0,
                  breakeven_count: 0,
                  win_rate_pct: "100",
                  gross_pnl: "255",
                  total_fees: "5",
                  net_pnl: "250",
                  profit_factor: null,
                  expectancy: "250",
                  avg_r: "2.5",
                  checklist_adherence_pct: "100",
                  supporting_trade_ids: ["trade-abc12345"],
                },
              ],
              by_setup: [],
              by_tag: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            assumptions: {
              calculation_version: "1.0.0",
              display_timezone: "UTC",
              breakeven_rule: "net_pnl == 0",
              equity_curve_basis: "realized_equity",
              sharpe_return_interval: "daily_active_trading_days",
              annualization_days: 252,
              risk_free_rate: "0",
              slippage_reference: "trade_plan.planned_entry",
              multi_currency_warning: null,
              sample_warnings: [],
            },
            by_hour: [],
            by_weekday: [],
            by_session: [],
            by_hold_bucket: [],
            by_direction: [],
            by_execution_grade: [],
            by_plan_adherence: [],
            by_account: [],
            by_instrument: [],
            by_asset_class: [],
            by_provenance: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );
    });

    render(
      <ThemeProvider>
        <AnalyticsPage />
      </ThemeProvider>
    );

    await waitFor(() => {
      expect(screen.getByText("100%")).toBeInTheDocument();
      expect(screen.getByText(/Small daily sample/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Strategy & Playbooks" }));
    await waitFor(() => {
      expect(screen.getByText("London Breakout (v1)")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText("London Breakout (v1)"));
    await waitFor(() => {
      expect(screen.getByText(/Supporting Trades for/)).toBeInTheDocument();
      expect(screen.getByText("EURUSD")).toBeInTheDocument();
    });

    expect(fetchSpy).toHaveBeenCalled();
  });

  it("renders psychology and mistake tag slices on Risk tab and paginates trade metadata", async () => {
    const tradeOffsets: number[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/auth/me")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "u1",
              email: "t@example.com",
              display_name: "Trader",
              role: "owner",
              timezone: "UTC",
              base_currency: "USD",
              preferences: { theme: "dark", default_risk_percent: "1.0" },
              created_at: "2026-12-01T00:00:00Z",
              last_login_at: null,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (url.includes("/accounts") || (url.includes("/strategies") && !url.includes("/analytics/"))) {
        return Promise.resolve(
          new Response(JSON.stringify([]), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url.includes("/trades")) {
        const parsed = new URL(url, "http://localhost");
        const offset = Number(parsed.searchParams.get("offset") ?? "0");
        tradeOffsets.push(offset);
        const count = offset === 0 ? 200 : 1;
        const items = Array.from({ length: count }, (_, idx) => ({
          id: `tr-${offset + idx}`,
          symbol: offset === 0 ? "EURUSD" : "XAUUSD",
          direction: "long",
          net_pnl: "100",
          currency: "USD",
          r_multiple: "1.0",
          provenance: "manual",
        }));
        return Promise.resolve(
          new Response(JSON.stringify({ items, total: 201 }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url.includes("/analytics/overview")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              assumptions: {
                calculation_version: "1.0.0",
                display_timezone: "UTC",
                breakeven_rule: "net_pnl == 0",
                equity_curve_basis: "realized_equity",
                sharpe_return_interval: "daily_active_trading_days",
                annualization_days: 252,
                risk_free_rate: "0",
                slippage_reference: "trade_plan.planned_entry",
                multi_currency_warning: null,
                sample_warnings: [],
              },
              kpis: {
                total_closed_trades: 1,
                open_trades_count: 0,
                win_count: 1,
                loss_count: 0,
                breakeven_count: 0,
                gross_pnl: "100",
                total_commission: "0",
                total_swap: "0",
                total_other_fees: "0",
                total_taxes: "0",
                total_fees: "0",
                net_pnl: "100",
                win_rate_pct: "100",
                profit_factor: null,
                expectancy: "100",
                expectancy_r: "1.0",
                r_sample_count: 1,
                avg_win: "100",
                avg_loss: null,
                largest_win: "100",
                largest_loss: null,
                avg_hold_seconds: 600,
                max_drawdown: "0",
                max_drawdown_pct: "0",
                recovery_factor: null,
                max_consecutive_wins: 1,
                max_consecutive_losses: 0,
                current_streak: 1,
                sharpe_ratio: null,
                sortino_ratio: null,
                trading_days_count: 1,
                sqn: null,
                avg_execution_slippage: null,
                slippage_sample_count: 0,
                currencies_present: ["USD"],
              },
              best_setup: null,
              worst_setup: null,
              equity_curve: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (url.includes("/analytics/risk-execution")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              assumptions: {
                calculation_version: "1.0.0",
                display_timezone: "UTC",
                breakeven_rule: "net_pnl == 0",
                equity_curve_basis: "realized_equity",
                sharpe_return_interval: "daily_active_trading_days",
                annualization_days: 252,
                risk_free_rate: "0",
                slippage_reference: "trade_plan.planned_entry",
                multi_currency_warning: null,
                sample_warnings: [],
              },
              kpis: {
                max_consecutive_wins: 1,
                max_consecutive_losses: 0,
                recovery_factor: null,
                avg_win: "100",
                avg_loss: null,
                avg_execution_slippage: null,
                slippage_sample_count: 0,
                currencies_present: ["USD"],
              },
              by_direction: [],
              by_execution_grade: [],
              by_plan_adherence: [],
              by_account: [],
              by_instrument: [],
              by_asset_class: [],
              by_provenance: [],
              by_emotion: [
                {
                  key: "Calm",
                  label: "Calm",
                  trade_count: 1,
                  win_count: 1,
                  loss_count: 0,
                  breakeven_count: 0,
                  win_rate_pct: "100",
                  gross_pnl: "100",
                  total_fees: "0",
                  net_pnl: "100",
                  profit_factor: null,
                  expectancy: "100",
                  avg_r: "1.0",
                  checklist_adherence_pct: null,
                  supporting_trade_ids: ["tr-200"],
                },
              ],
              by_confidence: [
                {
                  key: "4",
                  label: "4/5",
                  trade_count: 1,
                  win_count: 1,
                  loss_count: 0,
                  breakeven_count: 0,
                  win_rate_pct: "100",
                  gross_pnl: "100",
                  total_fees: "0",
                  net_pnl: "100",
                  profit_factor: null,
                  expectancy: "100",
                  avg_r: "1.0",
                  checklist_adherence_pct: null,
                  supporting_trade_ids: ["tr-200"],
                },
              ],
              by_mistake_tag: [
                {
                  key: "mistake:chasing",
                  label: "mistake:chasing",
                  trade_count: 1,
                  win_count: 0,
                  loss_count: 1,
                  breakeven_count: 0,
                  win_rate_pct: "0",
                  gross_pnl: "-50",
                  total_fees: "0",
                  net_pnl: "-50",
                  profit_factor: null,
                  expectancy: "-50",
                  avg_r: "-0.5",
                  checklist_adherence_pct: null,
                  supporting_trade_ids: ["tr-200"],
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            assumptions: {
              calculation_version: "1.0.0",
              display_timezone: "UTC",
              breakeven_rule: "net_pnl == 0",
              equity_curve_basis: "realized_equity",
              sharpe_return_interval: "daily_active_trading_days",
              annualization_days: 252,
              risk_free_rate: "0",
              slippage_reference: "trade_plan.planned_entry",
              multi_currency_warning: null,
              sample_warnings: [],
            },
            by_strategy: [],
            by_setup: [],
            by_tag: [],
            by_hour: [],
            by_weekday: [],
            by_session: [],
            by_hold_bucket: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );
    });

    render(
      <ThemeProvider>
        <AnalyticsPage />
      </ThemeProvider>
    );

    await waitFor(() => {
      expect(tradeOffsets).toEqual([0, 200]);
    });

    fireEvent.click(screen.getByRole("button", { name: "Risk, Execution & Accounts" }));
    await waitFor(() => {
      expect(screen.getByText("Pre-Trade Emotion")).toBeInTheDocument();
      expect(screen.getByText("Calm")).toBeInTheDocument();
      expect(screen.getByText("4/5")).toBeInTheDocument();
      expect(screen.getByText("mistake:chasing")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText("Calm"));
    await waitFor(() => {
      expect(screen.getByText("XAUUSD")).toBeInTheDocument();
    });
  });
});
