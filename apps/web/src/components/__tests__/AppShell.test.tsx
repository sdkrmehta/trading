import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell, NAV_ITEMS } from "../AppShell";
import { ThemeProvider } from "../ThemeProvider";

describe("AppShell", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders all 7 blueprint navigation items once authenticated", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          id: "u1",
          email: "owner@example.com",
          display_name: "Alex Trader",
          role: "owner",
          timezone: "Asia/Kolkata",
          base_currency: "INR",
          preferences: { theme: "dark", default_risk_percent: "1.0" },
          created_at: "2026-12-01T00:00:00Z",
          last_login_at: null,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );

    render(
      <ThemeProvider>
        <AppShell>{({ user }) => <div>Welcome {user.display_name}</div>}</AppShell>
      </ThemeProvider>
    );

    await waitFor(() => {
      expect(screen.getByText("Welcome Alex Trader")).toBeInTheDocument();
    });

    for (const item of NAV_ITEMS) {
      expect(screen.getAllByText(item.label).length).toBeGreaterThanOrEqual(1);
    }
    expect(screen.getAllByAltText("Trading Journal logo").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("TRADING WORKSTATION")).toBeInTheDocument();
    expect(screen.getByText("TZ: Asia/Kolkata")).toBeInTheDocument();
    expect(screen.getByText("BASE: INR")).toBeInTheDocument();
  });
});
