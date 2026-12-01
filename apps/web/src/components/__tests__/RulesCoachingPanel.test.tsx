import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { RulesCoachingPanel } from "../RulesCoachingPanel";

describe("RulesCoachingPanel", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders adherence score, clean-day streak, breach log, and saves a new rule set", async () => {
    let created = false;
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/rules/evaluate")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              window_label: "Last 30 Days",
              date_from: "2026-11-01",
              date_to: "2026-12-01",
              display_timezone: "UTC",
              active_rule_set_names: ["Live Discipline Guardrails"],
              total_trading_days: 3,
              green_days_no_breach: 2,
              current_clean_day_streak: 2,
              best_clean_day_streak: 2,
              overall_adherence_score_pct: "87.50",
              total_breaches: 1,
              critical_breaches: 1,
              top_violated_rules: [
                {
                  rule_code: "MISSING_STOP_LOSS",
                  count: 1,
                  label: "Entered without planned stop-loss",
                },
              ],
              habit_completion: {
                pre_market_pct: "66.67",
                post_market_pct: "66.67",
                post_review_pct: "100.00",
                checklist_pct: null,
                trading_days: 3,
                closed_trades: 3,
              },
              weekly_pnl: "450",
              weekly_pnl_target: "500",
              weekly_target_progress_pct: "90.00",
              day_evaluations: [
                {
                  date: "2026-11-28",
                  trade_count: 1,
                  net_pnl: "-50",
                  adherence_score_pct: "50.00",
                  breach_count: 1,
                  critical_breach_count: 1,
                  breaches: [
                    {
                      rule_code: "MISSING_STOP_LOSS",
                      severity: "critical",
                      scope: "trade",
                      date_local: "2026-11-28",
                      trade_id: "trade-99",
                      account_id: "acct-1",
                      rule_set_name: "Live Discipline Guardrails",
                      message: "EURUSD: missing planned_stop.",
                    },
                  ],
                  has_pre_market_done: false,
                  has_post_market_done: true,
                  has_daily_journal: true,
                },
              ],
              action_items: [
                "Priority guardrail fix: Entered without planned stop-loss (1x in window).",
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (url.includes("/rules") && init?.method === "POST") {
        created = true;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "rule-1",
              user_id: "u1",
              account_id: null,
              name: "Live Discipline Guardrails",
              effective_from: "2026-01-01T00:00:00Z",
              effective_to: null,
              max_daily_loss: "250",
              max_trades_per_day: 4,
              max_consecutive_losses_per_day: 2,
              max_risk_per_trade: "100",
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
        new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );
    });

    render(<RulesCoachingPanel accounts={[]} />);

    await waitFor(() => {
      expect(screen.getByText("87.50%")).toBeInTheDocument();
      expect(screen.getByText("2d")).toBeInTheDocument();
      expect(screen.getByText(/EURUSD: missing planned_stop/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Save Rule Set" }));
    await waitFor(() => {
      expect(created).toBe(true);
      expect(screen.getByText(/Versioned trading guardrail rule set saved/)).toBeInTheDocument();
    });
    expect(fetchSpy).toHaveBeenCalled();
  });
});
