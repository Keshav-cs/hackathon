"use client";

import React, { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { AgentScreen } from "@/components/AgentScreen";
import { Home } from "@/components/Home";

function HomeRouter() {
  const searchParams = useSearchParams();
  // /?fake=1 or /?room=... still open the agent screen directly (old links keep working).
  if (searchParams.get("fake") === "1" || searchParams.get("room")) {
    return <AgentScreen />;
  }
  // The home screen explains the product and works with no keys; the agent sign-in lives at /login.
  return <Home />;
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
