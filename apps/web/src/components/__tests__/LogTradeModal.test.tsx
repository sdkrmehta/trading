import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { LogTradeModal } from "../LogTradeModal";
import type { Instrument, TradingAccount } from "@/lib/types";

const MOCK_ACCOUNT: TradingAccount = {
  id: "acct-1",
  user_id: "user-1",
  account_name: "Manual Journal",
  broker: "manual",
  account_type: "manual",
  account_currency: "USD",
  timezone: "UTC",
  starting_balance: "10000",
  accounting_mode: "hedging",
  cost_basis_method: "weighted_avg",
  external_account_id: null,
  status: "active",
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
};

const MOCK_INSTRUMENT: Instrument = {
  id: "inst-1",
  canonical_symbol: "EURUSD",
  display_name: "Euro / US Dollar",
  aliases: [],
  asset_class: "forex",
  quote_currency: "USD",
  base_currency: "EUR",
  exchange: "FX",
  contract_size: "100000",
  pip_size: "0.0001",
  tick_size: "0.00001",
  qty_precision: 2,
  price_precision: 5,
  profit_calc_mode: "forex",
  trading_timezone: "UTC",
  scope: "global",
  user_id: null,
  created_at: "2026-12-01T00:00:00Z",
};

describe("LogTradeModal", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("submits quick manual round-trip trade and switches to multi-fill mode", async () => {
    const onCreated = vi.fn();
    const onClose = vi.fn();

    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          id: "t1",
          symbol: "EURUSD",
          net_pnl: "100",
        }),
        { status: 201, headers: { "Content-Type": "application/json" } }
      )
    );

    render(
      <LogTradeModal
        open={true}
        accounts={[MOCK_ACCOUNT]}
        instruments={[MOCK_INSTRUMENT]}
        strategies={[]}
        onClose={onClose}
        onCreated={onCreated}
      />
    );

    // Switch to Multi-Fill Ledger mode and back to Quick Round-Trip
    fireEvent.click(screen.getByRole("button", { name: "Multi-Fill Ledger" }));
    expect(screen.getByText("Execution Fills")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Quick Round-Trip" }));
    fireEvent.change(screen.getByPlaceholderText("1.0800"), { target: { value: "1.0800" } });
    fireEvent.change(screen.getByPlaceholderText("1.0850"), { target: { value: "1.0810" } });

    fireEvent.click(screen.getByRole("button", { name: "Save Trade" }));

    await waitFor(() => {
      expect(onCreated).toHaveBeenCalledTimes(1);
    });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/trades/manual",
      expect.objectContaining({ method: "POST" })
    );
  });
});
