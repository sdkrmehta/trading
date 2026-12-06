import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ThemeProvider } from "@/components/ThemeProvider";
import PlanPage from "../page";

describe("PlanPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("opens Playbook Edit / New Version modal and sends updated rules", async () => {
    let patchedStrategyBody: Record<string, unknown> = {};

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
      if (url.includes("/accounts") || url.includes("/instruments") || url.includes("/plans")) {
        return Promise.resolve(
          new Response("[]", { status: 200, headers: { "Content-Type": "application/json" } })
        );
      }
      if (url.endsWith("/strategies/strat-1") && init?.method === "PATCH") {
        patchedStrategyBody = JSON.parse(String(init.body)) as Record<string, unknown>;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "strat-2",
              user_id: "u1",
              strategy_key: "london-bo",
              version: 2,
              is_active: true,
              name: "London Breakout v2",
              description: "Updated breakout description",
              entry_rules: ["Breakout retest"],
              exit_rules: [],
              invalidation_rules: ["Below VWAP"],
              checklist_items: [{ id: "chk-1", label: "HTF bias clear", required: true }],
              preferred_market_conditions: [],
              preferred_timeframes: [],
              created_at: "2026-12-02T00:00:00Z",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      if (url.includes("/strategies")) {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                id: "strat-1",
                user_id: "u1",
                strategy_key: "london-bo",
                version: 1,
                is_active: true,
                name: "London Breakout",
                description: "Original summary",
                entry_rules: ["Sweep high"],
                exit_rules: [],
                invalidation_rules: ["Close back in range"],
                checklist_items: [{ id: "chk-1", label: "Session open", required: true }],
                preferred_market_conditions: [],
                preferred_timeframes: [],
                created_at: "2026-12-01T00:00:00Z",
              },
            ]),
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
        <PlanPage />
      </ThemeProvider>
    );

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Strategy Playbooks/ })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Strategy Playbooks/ }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Edit / New Version" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Edit / New Version" }));
    fireEvent.change(screen.getByLabelText("Playbook Name"), {
      target: { value: "London Breakout v2" },
    });
    fireEvent.change(screen.getByLabelText("Entry Rules (one per line)"), {
      target: { value: "Breakout retest" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save v2" }));

    await waitFor(() => {
      expect(patchedStrategyBody.name).toBe("London Breakout v2");
      expect(patchedStrategyBody.entry_rules).toEqual(["Breakout retest"]);
    });
  });

  it("displays an error alert if skipping a plan fails", async () => {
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
      if (url.endsWith("/plans/plan-1") && init?.method === "PATCH") {
        return Promise.resolve(
          new Response(JSON.stringify({ detail: "Plan update rejected" }), {
            status: 409,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url.includes("/plans")) {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                id: "plan-1",
                user_id: "u1",
                account_id: "a1",
                instrument_id: "i1",
                symbol: "EURUSD",
                strategy_id: null,
                strategy_version: null,
                trade_id: null,
                side: "long",
                thesis: "Range reclaim",
                market_context: "",
                setup: "",
                entry_trigger: "",
                invalidation: "",
                skip_criteria: "",
                planned_entry: "1.1000",
                planned_stop: "1.0980",
                planned_target: "1.1040",
                planned_risk_amount: "100",
                planned_size: "0.10",
                expected_r: "2.0",
                checklist_responses: [],
                status: "watching",
                created_at: "2026-12-01T00:00:00Z",
                updated_at: "2026-12-01T00:00:00Z",
              },
            ]),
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
        <PlanPage />
      </ThemeProvider>
    );

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Mark Skipped" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Mark Skipped" }));
    await waitFor(() => {
      expect(screen.getByText("Plan update rejected")).toBeInTheDocument();
    });
  });
});
