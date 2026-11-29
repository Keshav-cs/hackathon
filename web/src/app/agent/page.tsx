import React, { Suspense } from "react";
import { AgentScreen } from "@/components/AgentScreen";

export default function AgentPage() {
  return (
    <Suspense
      fallback={
        <div className="customer-shell">
          <span>Loading Wiser…</span>
        </div>
      }
    >
      <AgentScreen />
    </Suspense>
  );
}
