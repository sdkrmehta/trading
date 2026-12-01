"use client";

import { AppShell } from "@/components/AppShell";
import { PhaseGateNotice } from "@/components/PhaseGateNotice";

export default function ConnectionsPage() {
  return (
    <AppShell>
      {() => (
        <PhaseGateNotice
          title="Broker Connections & Sync Health"
          phase="PHASE 2"
          description="Read-only Exness Trading API synchronization, CSV imports, and data quality monitoring."
          items={[
            "Ed25519 request-signed read-only Exness API connector with Access Point host resolution",
            "Idempotent incremental deal/order sync, open position snapshots, and cursor tracking",
            "Sync health dashboard and data quality diagnostics (missing fees, unmapped symbols)",
          ]}
        />
      )}
    </AppShell>
  );
}
