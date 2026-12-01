import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ExnessConnectorPanel } from "../ExnessConnectorPanel";

describe("ExnessConnectorPanel", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders connected Exness account, triggers sync, and displays data quality metrics", async () => {
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify([
            {
              account_id: "acct-ex1",
              account_name: "Exness Pro",
              external_account_id: "998877",
              access_point_url: "https://api.exness-api.com",
              credential_mode: "encrypted_db",
              api_key_masked: "****9988",
              has_credentials: true,
              read_only_scope: true,
              accounting_mode: "netting",
              account_currency: "USD",
              history_max_days: 90,
              last_sync_at: null,
              last_sync_status: null,
              last_cursor: null,
              history_coverage_warning: null,
              reconciliation_warnings: [],
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            total_trades: 4,
            complete_fees_pct: "100",
            broker_linked_pct: "75",
            unresolved_symbols: ["TSLA_UNSUPPORTED"],
            unknown_timezone_accounts: 0,
            duplicate_events_prevented: 2,
            unclassified_trades: 1,
            sync_failures_count: 0,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            id: "job-1",
            account_id: "acct-ex1",
            connector: "exness",
            status: "succeeded",
            started_at: "2026-12-01T10:00:00Z",
            completed_at: "2026-12-01T10:00:05Z",
            cursor: "c2",
            deals_fetched: 5,
            orders_fetched: 3,
            executions_imported: 2,
            cash_imported: 1,
            duplicates_skipped: 0,
            reconstructed_trades: 1,
            unknown_symbols: [],
            reconciliation_warnings: [],
            errors: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            account: {
              account_id: "acct-ex1",
              account_name: "Exness Pro",
              external_account_id: "998877",
              access_point_url: "https://api.exness-api.com",
              credential_mode: "encrypted_db",
              api_key_masked: "****9988",
              has_credentials: true,
              read_only_scope: true,
              accounting_mode: "netting",
              account_currency: "USD",
              history_max_days: 90,
              last_sync_at: "2026-12-01T10:00:05Z",
              last_sync_status: "succeeded",
              last_cursor: "c2",
              history_coverage_warning: null,
              reconciliation_warnings: [],
            },
            recent_jobs: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            total_trades: 5,
            complete_fees_pct: "100",
            broker_linked_pct: "80",
            unresolved_symbols: [],
            unknown_timezone_accounts: 0,
            duplicate_events_prevented: 2,
            unclassified_trades: 1,
            sync_failures_count: 0,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );

    render(<ExnessConnectorPanel />);

    await waitFor(() => {
      expect(screen.getByText(/Exness Pro \(998877\)/)).toBeInTheDocument();
      expect(screen.getByText("75%")).toBeInTheDocument();
      expect(screen.getByText(/TSLA_UNSUPPORTED/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Sync Now" }));

    await waitFor(() => {
      expect(screen.getByText(/Sync succeeded: 2 executions/)).toBeInTheDocument();
    });
  });
});
