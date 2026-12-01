"use client";

import { AppShell } from "@/components/AppShell";
import { PhaseGateNotice } from "@/components/PhaseGateNotice";

export default function AiCoachPage() {
  return (
    <AppShell>
      {() => (
        <PhaseGateNotice
          title="Screenshot-Aware AI Review & Coach"
          phase="PHASE 4 / 5"
          description="Provider-independent AI analysis grounded strictly in verified executions, screenshots, and user playbooks."
          items={[
            "Vision extraction of chart timeframe, symbol, levels, and annotations with human confirmation",
            "Cross-checking screenshot observations against broker executions and flagging uncertainty",
            "Structured JSON review output citing exact trade IDs, execution IDs, and evidence",
            "Conversational journal Q&A powered by deterministic aggregates and sample-size warnings",
          ]}
        />
      )}
    </AppShell>
  );
}
