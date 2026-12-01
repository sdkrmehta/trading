import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ThemeProvider } from "../../../components/ThemeProvider";
import AiCoachPage from "../page";

describe("AiCoachPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders grounded two-stage Q&A answer with sample warnings and evidence links", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/auth/me")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "u1",
              email: "trader@example.com",
              display_name: "Coach User",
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
      if (url.includes("/accounts") || url.includes("/strategies") || url.includes("/ai/reviews")) {
        return Promise.resolve(
          new Response(JSON.stringify([]), {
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
              has_gemini_key: true,
              gemini_key_masked: "****3456",
              gemini_key_source: "db",
              has_groq_key: false,
              groq_key_masked: null,
              groq_key_source: "none",
              has_openrouter_key: false,
              openrouter_key_masked: null,
              openrouter_key_source: "none",
              usage: {
                daily_spend_usd: "0.01",
                daily_cap_usd: "2.00",
                monthly_spend_usd: "0.01",
                monthly_cap_usd: "25.00",
                total_reviews: 1,
                cached_hits: 0,
                total_input_tokens: 400,
                total_output_tokens: 120,
                total_tokens: 520,
              },
              updated_at: "2026-12-01T00:00:00Z",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (url.includes("/ai/qa") && init?.method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "rev-qa-1",
              user_id: "u1",
              review_type: "qa_answer",
              schema_version: "1.0.0",
              provider: "gemini",
              model: "gemini-3.8-flash",
              status: "succeeded",
              cached: false,
              trade_ids: ["trade-123"],
              media_ids: [],
              input_hash: "abc123",
              redactions_applied: [],
              output_json: {
                schema_version: "1.0.0",
                question: "Why am I losing on Fridays?",
                query_filters_used: { weekday: "Friday" },
                answer: "Across 2 Friday trades, your net P&L was -150 USD due to late entries.",
                key_findings: ["Both Friday trades entered outside London window."],
                sample_size: 2,
                sample_warnings: ["Small sample size (2 trades < 30): directional findings only."],
                uncertainty: ["Need >= 30 trades for statistical significance."],
                evidence: [{ ref_type: "trade", ref_id: "trade-123", label: "EURUSD -75 USD" }],
              },
              token_usage: {
                input_tokens: 300,
                output_tokens: 100,
                total_tokens: 400,
                estimated_cost_usd: "0.000105",
              },
              error_message: null,
              created_at: "2026-12-01T12:00:00Z",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    });

    render(
      <ThemeProvider>
        <AiCoachPage />
      </ThemeProvider>
    );

    await waitFor(() => {
      expect(screen.getByText("Ask Grounded AI Coach")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Ask Grounded AI Coach" }));

    await waitFor(() => {
      expect(screen.getByText(/Stage-2 Sample Size: 2 closed trades/)).toBeInTheDocument();
      expect(screen.getByText(/Small sample size/)).toBeInTheDocument();
      expect(screen.getByText("EURUSD -75 USD")).toBeInTheDocument();
    });
  });
});
