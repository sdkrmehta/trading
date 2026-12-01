"use client";

import { AppShell } from "@/components/AppShell";
import { PhaseGateNotice } from "@/components/PhaseGateNotice";

export default function JournalPage() {
  return (
    <AppShell>
      {() => (
        <PhaseGateNotice
          title="Trade Journal & Calendar"
          phase="PHASE 1"
          description="Manual trade capture, multi-screenshot attachments, calendar P&L heatmap, and CSV imports."
          items={[
            "Multiple trading accounts (live, demo/paper, manual) and canonical instrument registry",
            "Manual round-trip & multi-fill entry with synthetic execution ledger convergence",
            "Pre-trade, entry, in-trade, exit, and post-trade chart screenshot uploads",
            "Monthly/weekly P&L calendar and daily session notes",
            "CSV/Excel importer with column mapping, duplicate detection, reconciliation, and rollback",
          ]}
        />
      )}
    </AppShell>
  );
}
