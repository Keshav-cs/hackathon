"use client";

import React, { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { AgentLogin } from "@/components/AgentLogin";
import { AgentScreen } from "@/components/AgentScreen";

function HomeRouter() {
  const searchParams = useSearchParams();
  // /?fake=1 or /?room=... still open the agent screen directly (old links keep working).
  if (searchParams.get("fake") === "1" || searchParams.get("room")) {
    return <AgentScreen />;
  }
  // The default screen is the agent sign-in, pre-filled, which goes straight to the agent screen.
  return <AgentLogin />;
}

export default function HomePage() {
  return (
    <Suspense
      fallback={
        <div className="customer-shell">
          <span>Loading Wiser…</span>
        </div>
      }
    >
      <HomeRouter />
    </Suspense>
  );
}
