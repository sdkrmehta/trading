"use client";

import { AppShell } from "@/components/AppShell";
import { PhaseGateNotice } from "@/components/PhaseGateNotice";

export default function PlanPage() {
  return (
    <AppShell>
      {() => (
        <PhaseGateNotice
          title="Trade Planner, Watchlists & Playbooks"
          phase="PHASE 1 / 5"
          description="Pre-trade hypothesis, invalidation rules, checklists, and versioned strategy playbooks."
          items={[
            "Versioned strategy playbooks with entry/exit/invalidation criteria and checklists",
            "Pre-trade plans with planned stop, target, monetary risk, and skip conditions",
            "Daily session preparation, loss caps, max-trade limits, and checklists",
          ]}
        />
      )}
    </AppShell>
  );
}
