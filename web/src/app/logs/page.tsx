import React, { Suspense } from "react";
import { OpsDashboard } from "@/components/OpsDashboard";

export const metadata = { title: "Ops monitoring · Wiser" };

export default function LogsPage() {
  return (
    <Suspense fallback={<main style={{ padding: 24 }}>Loading…</main>}>
      <OpsDashboard />
    </Suspense>
  );
}
