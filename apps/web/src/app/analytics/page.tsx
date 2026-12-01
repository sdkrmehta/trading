"use client";

import { AppShell } from "@/components/AppShell";
import { PhaseGateNotice } from "@/components/PhaseGateNotice";

export default function AnalyticsPage() {
  return (
    <AppShell>
      {() => (
        <PhaseGateNotice
          title="Deterministic Analytics & Risk Reports"
          phase="PHASE 3 / 6"
          description="Decimal-exact Python financial metrics with full filter drill-down to source trades."
          items={[
            "Gross & net realized P&L, commissions, swaps, funding, and equity curves",
            "Win rate, profit factor, expectancy, R-multiples, maximum drawdown, and SQN",
            "Time-of-day, weekday, session, instrument, and strategy version breakdowns",
            "Phase 6 expansion: MAE/MFE, multi-currency FX conversion, options spreads, and prop-firm rules",
          ]}
        />
      )}
    </AppShell>
  );
}
