import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ImportWizard } from "../ImportWizard";
import type { TradingAccount } from "@/lib/types";

const MOCK_ACCOUNT: TradingAccount = {
  id: "acct-1",
  user_id: "u1",
  account_name: "Exness MT5",
  broker: "exness",
  account_type: "demo",
  account_currency: "USD",
  timezone: "UTC",
  starting_balance: "5000",
  accounting_mode: "hedging",
  cost_basis_method: "weighted_avg",
  external_account_id: null,
  status: "active",
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
};

describe("ImportWizard", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("previews CSV import, displays mapped rows, and commits batch", async () => {
    const onImported = vi.fn();
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            filename: "deals.csv",
            file_hash: "abc",
            detected_preset: "exness_mt5_deals",
            sheet_names: [],
            selected_sheet: null,
            headers: ["Time", "Symbol", "Type", "Volume", "Price"],
            suggested_mapping: { event_time: "Time", symbol: "Symbol", side: "Type" },
            total_rows: 1,
            unknown_symbols: [],
            computed_totals: {
              execution_rows: 1,
              cash_movement_rows: 0,
              duplicate_rows: 0,
              error_rows: 0,
              unknown_symbol_rows: 0,
              total_commission: "3.5",
              total_swap: "0",
              total_other_fees: "0",
              total_broker_pnl: "100",
              total_cash_flow: "0",
            },
            reconciliation_warnings: [],
            sample_rows: [
              {
                row_number: 1,
                status: "valid",
                symbol: "EURUSD",
                side: "buy",
                qty: "0.5",
                price: "1.08",
                event_time_utc: "2026-12-01T09:00:00+00:00",
                commission: "3.5",
                swap: "0",
                broker_reported_pnl: "100",
                error: null,
              },
            ],
            raw_sample_rows: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            id: "b1",
            user_id: "u1",
            account_id: "acct-1",
            filename: "deals.csv",
            file_hash: "abc",
            preset_used: "exness_mt5_deals",
            source_timezone: "UTC",
            decimal_format: "dot",
            status: "committed",
            total_rows: 1,
            imported_executions_count: 1,
            imported_cash_count: 0,
            reconstructed_trades_count: 1,
            skipped_duplicate_count: 0,
            error_row_count: 0,
            unknown_symbols: [],
            skipped_rows: [],
            computed_totals: {
              execution_rows: 1,
              cash_movement_rows: 0,
              duplicate_rows: 0,
              error_rows: 0,
              unknown_symbol_rows: 0,
              total_commission: "3.5",
              total_swap: "0",
              total_other_fees: "0",
              total_broker_pnl: "100",
              total_cash_flow: "0",
            },
            statement_expected_totals: null,
            reconciliation_warnings: [],
            created_at: "2026-12-01T10:00:00Z",
            rolled_back_at: null,
          }),
          { status: 201, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );

    const { container } = render(
      <ImportWizard accounts={[MOCK_ACCOUNT]} onImported={onImported} />
    );

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    const csvFile = new File(["Time,Symbol,Type,Volume,Price\n"], "deals.csv", {
      type: "text/csv",
    });
    fireEvent.change(input, { target: { files: [csvFile] } });

    fireEvent.click(screen.getByRole("button", { name: "Preview & Map" }));

    await waitFor(() => {
      expect(screen.getByText("exness_mt5_deals")).toBeInTheDocument();
      expect(screen.getByText("EURUSD")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Commit Import" }));

    await waitFor(() => {
      expect(onImported).toHaveBeenCalledTimes(1);
    });
  });
});
