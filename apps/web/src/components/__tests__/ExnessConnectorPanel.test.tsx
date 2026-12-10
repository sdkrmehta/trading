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

  it("allows updating credentials on an unkeyed Exness account and shows sync failure errors", async () => {
    let postedConnectBody: Record<string, unknown> = {};

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/connectors/exness") && !init?.method) {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                account_id: "acct-revoked",
                account_name: "Exness Trading Account",
                external_account_id: "22000015604",
                access_point_url: "https://api.exness-api.com",
                credential_mode: "none",
                api_key_masked: null,
                has_credentials: false,
                read_only_scope: true,
                accounting_mode: "hedging",
                account_currency: "USC",
                history_max_days: 90,
                last_sync_at: "2026-12-08T02:01:00Z",
                last_sync_status: "failed",
                last_cursor: null,
                history_coverage_warning: null,
                reconciliation_warnings: [],
              },
            ]),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (url.endsWith("/connectors/exness/acct-revoked/health")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              account: {
                account_id: "acct-revoked",
                account_name: "Exness Trading Account",
                external_account_id: "22000015604",
                access_point_url: "https://api.exness-api.com",
                credential_mode: "none",
                api_key_masked: null,
                has_credentials: false,
                read_only_scope: true,
                accounting_mode: "hedging",
                account_currency: "USC",
                history_max_days: 90,
                last_sync_at: "2026-12-08T02:01:00Z",
                last_sync_status: "failed",
                last_cursor: null,
                history_coverage_warning: null,
                reconciliation_warnings: [],
              },
              recent_jobs: [
                {
                  id: "job-fail-1",
                  account_id: "acct-revoked",
                  connector: "exness",
                  status: "failed",
                  started_at: "2026-12-10T02:16:00Z",
                  completed_at: "2026-12-10T02:16:01Z",
                  cursor: null,
                  deals_fetched: 0,
                  orders_fetched: 0,
                  executions_imported: 0,
                  cash_imported: 0,
                  duplicates_skipped: 0,
                  reconstructed_trades: 0,
                  unknown_symbols: [],
                  reconciliation_warnings: [],
                  errors: ["AUTH_INVALID_SIGNATURE: API key expired"],
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (url.endsWith("/connectors/exness/connect") && init?.method === "POST") {
        postedConnectBody = JSON.parse(String(init.body)) as Record<string, unknown>;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              account_id: "acct-revoked",
              account_name: "Exness Trading Account",
              external_account_id: "22000015604",
              access_point_url: "https://api.exness-api.com",
              credential_mode: "encrypted_db",
              api_key_masked: "****5678",
              has_credentials: true,
              read_only_scope: true,
              accounting_mode: "hedging",
              account_currency: "USC",
              history_max_days: 90,
              last_sync_at: null,
              last_sync_status: null,
              last_cursor: null,
              history_coverage_warning: null,
              reconciliation_warnings: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            total_trades: 0,
            complete_fees_pct: "0",
            broker_linked_pct: "0",
            unresolved_symbols: [],
            unknown_timezone_accounts: 0,
            duplicate_events_prevented: 0,
            unclassified_trades: 0,
            sync_failures_count: 1,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );
    });

    render(<ExnessConnectorPanel />);

    await waitFor(() => {
      expect(screen.getByText(/missing \/ expired/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Sync Health" }));
    await waitFor(() => {
      expect(screen.getByText("AUTH_INVALID_SIGNATURE: API key expired")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Update Key" }));
    expect(screen.getByText(/Update Credentials \(22000015604\)/)).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("EXN-API-KEY (e.g. exnsk-...)"), {
      target: { value: "exnsk-new-key-5678" },
    });
    fireEvent.change(
      screen.getByPlaceholderText("Ed25519 Private Key (PEM, 64-char hex, or base64 seed)"),
      { target: { value: "01".repeat(32) } }
    );
    fireEvent.click(screen.getByRole("button", { name: "Update Read-Only Connection" }));

    await waitFor(() => {
      expect(postedConnectBody.account_id).toBe("acct-revoked");
      expect(postedConnectBody.external_account_id).toBe("22000015604");
      expect(screen.getByText(/Updated Exness account 22000015604/)).toBeInTheDocument();
    });
  });

  it("triggers full_sync=true when clicking Full Resync", async () => {
    const requestedUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      requestedUrls.push(`${init?.method ?? "GET"} ${url}`);
      if (url.endsWith("/connectors/exness") && !init?.method) {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                account_id: "acct-usc",
                account_name: "Exness Cent",
                external_account_id: "22000015604",
                access_point_url: "https://api.exness-api.com",
                credential_mode: "env_vars",
                api_key_masked: "env:****1234",
                has_credentials: true,
                read_only_scope: true,
                accounting_mode: "hedging",
                account_currency: "USC",
                history_max_days: 90,
                last_sync_at: "2026-12-08T02:01:00Z",
                last_sync_status: "succeeded",
                last_cursor: null,
                history_coverage_warning: null,
                reconciliation_warnings: [],
              },
            ]),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (url.includes("/connectors/exness/acct-usc/sync")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "job-full",
              account_id: "acct-usc",
              connector: "exness",
              status: "succeeded",
              started_at: "2026-12-10T10:00:00Z",
              completed_at: "2026-12-10T10:00:02Z",
              cursor: null,
              deals_fetched: 6,
              orders_fetched: 4,
              executions_imported: 4,
              cash_imported: 1,
              duplicates_skipped: 1,
              reconstructed_trades: 2,
              unknown_symbols: [],
              reconciliation_warnings: [],
              errors: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (url.endsWith("/connectors/exness/acct-usc/health")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              account: {
                account_id: "acct-usc",
                account_name: "Exness Cent",
                external_account_id: "22000015604",
                access_point_url: "https://api.exness-api.com",
                credential_mode: "env_vars",
                api_key_masked: "env:****1234",
                has_credentials: true,
                read_only_scope: true,
                accounting_mode: "hedging",
                account_currency: "USC",
                history_max_days: 90,
                last_sync_at: "2026-12-10T10:00:02Z",
                last_sync_status: "succeeded",
                last_cursor: null,
                history_coverage_warning: null,
                reconciliation_warnings: [],
              },
              recent_jobs: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            total_trades: 2,
            complete_fees_pct: "100",
            broker_linked_pct: "100",
            unresolved_symbols: [],
            unknown_timezone_accounts: 0,
            duplicate_events_prevented: 1,
            unclassified_trades: 0,
            sync_failures_count: 0,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );
    });

    render(<ExnessConnectorPanel />);
    const fullBtn = await screen.findByRole("button", { name: "Full Resync" });
    fireEvent.click(fullBtn);

    await waitFor(() => {
      expect(
        requestedUrls.some((u) => u.includes("/connectors/exness/acct-usc/sync?full_sync=true"))
      ).toBe(true);
      expect(screen.getByText(/Sync succeeded: 4 executions, 1 cash movements/)).toBeInTheDocument();
    });
  });
});
