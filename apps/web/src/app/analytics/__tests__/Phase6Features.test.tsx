import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ThemeProvider } from "../../../components/ThemeProvider";
import AnalyticsPage from "../page";

function jsonResponse(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    })
  );
}

describe("AnalyticsPage Phase 6 Multi-Currency, MAE/MFE, Multi-Leg & Reports", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders FX normalization, MAE/MFE metrics, report export links, and handles currency/grouping toggles + FX sync", async () => {
    const requestedUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      requestedUrls.push(`${init?.method ?? "GET"} ${url}`);

      if (url.includes("/auth/me")) {
        return jsonResponse({
          id: "u1",
          email: "t@example.com",
          display_name: "Trader",
          role: "owner",
          timezone: "UTC",
          base_currency: "USD",
          preferences: { theme: "dark", default_risk_percent: "1.0" },
          created_at: "2026-12-01T00:00:00Z",
          last_login_at: null,
        });
      }
      if (url.includes("/accounts") || (url.includes("/strategies") && !url.includes("/analytics/"))) {
        return jsonResponse([]);
      }
      if (url.includes("/trades")) {
        return jsonResponse({ items: [], total: 0 });
      }
      if (url.includes("/fx-rates/sync")) {
        return jsonResponse({
          base_currency: "EUR",
          synced_count: 5,
          rates: [],
        });
      }
      if (url.includes("/analytics/overview")) {
        return jsonResponse({
          assumptions: {
            calculation_version: "1.0.0",
            display_timezone: "UTC",
            breakeven_rule: "net_pnl == 0",
            equity_curve_basis: "realized_equity",
            sharpe_return_interval: "daily_active_trading_days",
            annualization_days: 252,
            risk_free_rate: "0",
            slippage_reference: "trade_plan.planned_entry",
            reporting_currency: "EUR",
            fx_conversion_applied: true,
            fx_sources_used: ["frankfurter"],
            fx_missing_pairs: [],
            multi_leg_grouping_applied: true,
            multi_currency_warning: null,
            sample_warnings: [],
          },
          kpis: {
            total_closed_trades: 2,
            open_trades_count: 0,
            win_count: 2,
            loss_count: 0,
            breakeven_count: 0,
            gross_pnl: "450.00",
            total_commission: "10.00",
            total_swap: "0",
            total_other_fees: "0",
            total_taxes: "0",
            total_fees: "10.00",
            net_pnl: "440.00",
            win_rate_pct: "100",
            profit_factor: null,
            expectancy: "220.00",
            expectancy_r: "2.20",
            r_sample_count: 2,
            avg_win: "220.00",
            avg_loss: null,
            largest_win: "250.00",
            largest_loss: null,
            avg_hold_seconds: 3600,
            max_drawdown: "0",
            max_drawdown_pct: "0",
            recovery_factor: null,
            max_consecutive_wins: 2,
            max_consecutive_losses: 0,
            current_streak: 2,
            sharpe_ratio: null,
            sortino_ratio: null,
            trading_days_count: 2,
            sqn: null,
            avg_execution_slippage: null,
            slippage_sample_count: 0,
            avg_mae_r: "-0.45",
            avg_mfe_r: "2.80",
            avg_capture_efficiency_pct: "78.57",
            excursion_sample_count: 2,
            currencies_present: ["USD", "EUR"],
          },
          best_setup: null,
          worst_setup: null,
          equity_curve: [],
        });
      }
      if (url.includes("/analytics/strategies")) {
        return jsonResponse({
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
        });
      }
      return jsonResponse({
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
          max_consecutive_wins: 2,
          max_consecutive_losses: 0,
          recovery_factor: null,
          avg_win: "220.00",
          avg_loss: null,
          avg_execution_slippage: null,
          slippage_sample_count: 0,
          avg_mae_r: "-0.45",
          avg_mfe_r: "2.80",
          avg_capture_efficiency_pct: "78.57",
          excursion_sample_count: 2,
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
      });
    });

    render(
      <ThemeProvider>
        <AnalyticsPage />
      </ThemeProvider>
    );

    await waitFor(() => {
      expect(screen.getByText("-0.45R")).toBeInTheDocument();
      expect(screen.getByText("2.80R")).toBeInTheDocument();
      expect(screen.getByText("78.57%")).toBeInTheDocument();
      expect(screen.getByText(/Reporting: EUR/)).toBeInTheDocument();
      expect(screen.getByText("MULTI-LEG CONSOLIDATION ACTIVE")).toBeInTheDocument();
    });

    const currencySelect = screen.getByLabelText("Reporting currency");
    fireEvent.change(currencySelect, { target: { value: "EUR" } });

    await waitFor(() => {
      expect(requestedUrls.some((u) => u.includes("reporting_currency=EUR"))).toBe(true);
    });

    const htmlLink = screen.getByRole("link", { name: "Printable Report" });
    const pdfLink = screen.getByRole("link", { name: "Download PDF" });
    expect(htmlLink).toHaveAttribute(
      "href",
      "/api/v1/exports/report.html?reporting_currency=EUR&group_multi_leg=true"
    );
    expect(pdfLink).toHaveAttribute(
      "href",
      "/api/v1/exports/report.pdf?reporting_currency=EUR&group_multi_leg=true"
    );

    const groupCheckbox = screen.getByRole("checkbox", { name: /Group Multi-Leg Strategies/ });
    fireEvent.click(groupCheckbox);

    await waitFor(() => {
      expect(requestedUrls.some((u) => u.includes("group_multi_leg=false"))).toBe(true);
    });

    fireEvent.click(screen.getByRole("button", { name: "Sync FX Rates" }));
    await waitFor(() => {
      expect(screen.getByText(/Synced 5 FX rates/)).toBeInTheDocument();
    });
  });
});
