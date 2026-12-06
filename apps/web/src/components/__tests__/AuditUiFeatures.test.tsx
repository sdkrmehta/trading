import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TradeAiPanel } from "../TradeAiPanel";
import { RulesCoachingPanel } from "../RulesCoachingPanel";
import type { AiReview } from "@/lib/types";

describe("Audit P3 UI enhancements", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("submits useful/wrong feedback on AI trade reviews and refreshes", async () => {
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    let capturedRating: string | null = null;

    const review: AiReview = {
      id: "rev-1",
      user_id: "u1",
      review_type: "trade_review",
      schema_version: "1.0.0",
      provider: "gemini",
      model: "gemini-3.8-flash",
      status: "succeeded",
      cached: false,
      trade_ids: ["tr-1"],
      media_ids: [],
      input_hash: "abc",
      redactions_applied: [],
      output_json: {
        schema_version: "1.0.0",
        summary: "Clean London breakout execution.",
        what_went_well: ["Entered on pullback"],
        what_went_wrong: [],
        checklist_alignment: ["All checked"],
        screenshot_observations: [],
        broker_cross_check: ["Matches fill"],
        psychology_flags: [],
        uncertainty: [],
        evidence: [{ ref_type: "trade", ref_id: "tr-1", label: "EURUSD #1" }],
        next_action: "Keep fixed risk sizing.",
        suggested_tags: [],
      },
      token_usage: {
        input_tokens: 100,
        output_tokens: 50,
        total_tokens: 150,
        estimated_cost_usd: "0.0001",
      },
      error_message: null,
      feedback: null,
      created_at: "2026-12-01T10:00:00Z",
    };

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/ai/reviews/rev-1/feedback") && init?.method === "POST") {
        const parsed = JSON.parse(String(init.body)) as { rating: string };
        capturedRating = parsed.rating;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              ...review,
              feedback: {
                rating: parsed.rating,
                comment: "",
                updated_at: "2026-12-01T10:05:00Z",
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    render(
      <TradeAiPanel
        tradeId="tr-1"
        mediaList={[]}
        reviews={[review]}
        selectedMediaId={null}
        onSelectMediaId={() => undefined}
        onRefresh={onRefresh}
      />
    );

    const usefulBtn = screen.getByRole("button", { name: "useful" });
    fireEvent.click(usefulBtn);

    await waitFor(() => {
      expect(capturedRating).toBe("useful");
      expect(onRefresh).toHaveBeenCalledTimes(1);
      expect(screen.getByText(/Saved feedback rating: useful/)).toBeInTheDocument();
    });
    expect(fetchSpy).toHaveBeenCalled();
  });

  it("submits optional prop-firm drawdown and consistency rule fields", async () => {
    let postedBody: Record<string, unknown> = {};

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/rules/evaluate")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              window_label: "Last 30 Days",
              date_from: "2026-11-01",
              date_to: "2026-12-01",
              display_timezone: "UTC",
              active_rule_set_names: [],
              total_trading_days: 0,
              green_days_no_breach: 0,
              current_clean_day_streak: 0,
              best_clean_day_streak: 0,
              overall_adherence_score_pct: "100",
              total_breaches: 0,
              critical_breaches: 0,
              top_violated_rules: [],
              habit_completion: {
                pre_market_pct: null,
                post_market_pct: null,
                post_review_pct: null,
                checklist_pct: null,
                trading_days: 0,
                closed_trades: 0,
              },
              weekly_pnl: "0",
              weekly_pnl_target: null,
              weekly_target_progress_pct: null,
              day_evaluations: [],
              action_items: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (url.endsWith("/rules") && init?.method === "POST") {
        postedBody = JSON.parse(String(init.body)) as Record<string, unknown>;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "rule-prop-1",
              user_id: "u1",
              account_id: null,
              name: "Live Discipline Guardrails",
              effective_from: "2026-12-01T00:00:00Z",
              effective_to: null,
              max_daily_loss: "250",
              max_trades_per_day: 4,
              max_consecutive_losses_per_day: 2,
              max_risk_per_trade: "100",
              max_total_drawdown: "2000",
              max_trailing_drawdown: "1200",
              max_best_day_profit_share_pct: "35",
              require_stop_loss: true,
              require_initial_risk: true,
              require_playbook: false,
              require_pre_trade_checklist: false,
              require_post_trade_review: true,
              require_daily_journal: false,
              weekly_pnl_target: "500",
              weekly_min_adherence_pct: "85",
              is_active: true,
              created_at: "2026-12-01T00:00:00Z",
              updated_at: "2026-12-01T00:00:00Z",
            }),
            { status: 201, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      return Promise.resolve(
        new Response("[]", {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );
    });

    render(<RulesCoachingPanel accounts={[]} />);

    await waitFor(() => {
      expect(screen.getByPlaceholderText("e.g. 30")).toBeInTheDocument();
    });

    const optInputs = screen.getAllByPlaceholderText("Optional");
    fireEvent.change(optInputs[0], { target: { value: "2000" } });
    fireEvent.change(optInputs[1], { target: { value: "1200" } });
    fireEvent.change(screen.getByPlaceholderText("e.g. 30"), { target: { value: "35" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Rule Set" }));

    await waitFor(() => {
      expect(postedBody.max_total_drawdown).toBe("2000");
      expect(postedBody.max_trailing_drawdown).toBe("1200");
      expect(postedBody.max_best_day_profit_share_pct).toBe("35");
    });
  });
});
