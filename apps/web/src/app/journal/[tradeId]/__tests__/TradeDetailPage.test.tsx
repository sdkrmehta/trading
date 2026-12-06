import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ThemeProvider } from "@/components/ThemeProvider";

vi.mock("next/navigation", () => ({
  useParams: () => ({ tradeId: "tr-1" }),
  usePathname: () => "/journal/tr-1",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

import TradeDetailPage from "../page";

const BASE_TRADE = {
  id: "tr-1",
  user_id: "u1",
  account_id: "a1",
  instrument_id: "i1",
  symbol: "EURUSD",
  asset_class: "forex",
  accounting_mode: "hedging",
  cost_basis_method: "fifo",
  direction: "long",
  status: "closed",
  open_time: "2026-12-01T09:00:00Z",
  close_time: "2026-12-01T10:00:00Z",
  hold_duration_seconds: 3600,
  total_entry_qty: "0.10",
  total_exit_qty: "0.10",
  remaining_qty: "0",
  avg_entry_price: "1.1000",
  avg_exit_price: "1.1020",
  planned_stop: "1.0980",
  planned_target: "1.1040",
  initial_planned_risk: "50",
  gross_pnl: "20",
  commission: "0",
  swap_financing: "0",
  other_fees: "0",
  taxes: "0",
  net_pnl: "20",
  broker_reported_pnl: null,
  r_multiple: "0.4",
  is_breakeven: false,
  currency: "USD",
  provenance: "manual",
  has_user_overrides: true,
  calculation_version: "1.0.0",
  trade_plan_id: null,
  strategy_id: null,
  strategy_version: null,
  setup: "",
  timeframe: "15m",
  notes: "Good trade",
  tags: [
    { tag_type: "mistake", value: "chasing", source: "user" },
    { tag_type: "setup", value: "breakout", source: "ai" },
  ],
  checklist_responses: [],
  psychology: {
    emotion_pre: "Calm",
    emotion_during: "Focused",
    emotion_post: "Neutral",
    confidence_score: 4,
    fatigue_level: 2,
    rule_followed: true,
    psychology_notes: "Initial psych note",
  },
  post_trade_review: {
    execution_grade: "B",
    plan_adherence: "followed",
    exit_quality: "planned",
    what_went_well: "Waited for retest",
    what_failed: "Initial hesitation",
    lesson: "Trust level",
    next_action: "Hold target",
  },
  in_trade_comments: [],
  execution_ids: [],
  screenshot_count: 0,
  created_at: "2026-12-01T09:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
};

describe("TradeDetailPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("preserves existing tag_type values and saves complete review and psychology fields", async () => {
    let savedPatch: Record<string, unknown> = {};

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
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
      if (url.endsWith("/trades/tr-1") && init?.method === "PATCH") {
        savedPatch = JSON.parse(String(init.body)) as Record<string, unknown>;
        return Promise.resolve(
          new Response(JSON.stringify(BASE_TRADE), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url.endsWith("/trades/tr-1")) {
        return Promise.resolve(
          new Response(JSON.stringify({ trade: BASE_TRADE, executions: [] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url.includes("/ai/settings")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              default_provider: "gemini",
              default_model: "gemini-3.8-flash",
              daily_cost_cap_usd: "2.00",
              monthly_cost_cap_usd: "25.00",
              has_gemini_key: false,
              gemini_key_masked: null,
              gemini_key_source: "none",
              has_groq_key: false,
              groq_key_masked: null,
              groq_key_source: "none",
              has_openrouter_key: false,
              openrouter_key_masked: null,
              openrouter_key_source: "none",
              usage: {
                daily_spend_usd: "0",
                daily_cap_usd: "2.00",
                monthly_spend_usd: "0",
                monthly_cap_usd: "25.00",
                total_reviews: 0,
                cached_hits: 0,
                total_input_tokens: 0,
                total_output_tokens: 0,
                total_tokens: 0,
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      return Promise.resolve(
        new Response("[]", { status: 200, headers: { "Content-Type": "application/json" } })
      );
    });

    render(
      <ThemeProvider>
        <TradeDetailPage />
      </ThemeProvider>
    );

    await waitFor(() => {
      expect(screen.getByLabelText("Planned Stop Loss")).toHaveValue("1.0980");
    });

    fireEvent.change(screen.getByLabelText("Planned Stop Loss"), { target: { value: "1.0975" } });
    fireEvent.change(screen.getByLabelText("Exit Quality"), { target: { value: "early" } });
    fireEvent.change(screen.getByLabelText("Confidence (1–5)"), { target: { value: "5" } });
    fireEvent.change(screen.getByLabelText("Rules Followed?"), { target: { value: "false" } });
    fireEvent.change(screen.getByLabelText("Next Action"), {
      target: { value: "Trail below higher low" },
    });

    fireEvent.click(screen.getByRole("button", { name: /Save Review & Psychology/ }));

    await waitFor(() => {
      expect(savedPatch.planned_stop).toBe("1.0975");
      expect(savedPatch.tags).toEqual([
        { tag_type: "mistake", value: "chasing", source: "user" },
        { tag_type: "setup", value: "breakout", source: "ai" },
      ]);
      const psych = savedPatch.psychology as Record<string, unknown>;
      expect(psych.confidence_score).toBe(5);
      expect(psych.rule_followed).toBe(false);
      const rev = savedPatch.post_trade_review as Record<string, unknown>;
      expect(rev.exit_quality).toBe("early");
      expect(rev.next_action).toBe("Trail below higher low");
    });
  });
});
