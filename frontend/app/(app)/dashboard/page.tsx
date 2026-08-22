import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Dashboard" };

/**
 * Dashboard layout (design architecture.txt sections 15 and 67).
 *
 * Establishes the responsive grid only — metric values, charts, and health
 * data are filled in by the phases that introduce their backing endpoints.
 *
 *   metrics      4 across on desktop, 2 on tablet, 1 on mobile
 *   activity     2/3 + 1/3 split on desktop, stacked below
 *   recent       2/3 + 1/3 split on desktop, stacked below
 */
export default function DashboardPage() {
  return (
    <div className="container-data">
      <PageHeader
        title="Dashboard"
        description="Overview of discovery activity, server totals, and source health."
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Placeholder className="h-28">Total Servers</Placeholder>
        <Placeholder className="h-28">Valid Invites</Placeholder>
        <Placeholder className="h-28">High-Relevance Servers</Placeholder>
        <Placeholder className="h-28">Servers Found Today</Placeholder>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Placeholder className="h-72 xl:col-span-2">Discovery Activity</Placeholder>
        <Placeholder className="h-72">Servers by Occupation</Placeholder>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Placeholder className="h-72 xl:col-span-2">Recent Discoveries</Placeholder>
        <Placeholder className="h-72">Source Health</Placeholder>
      </div>
    </div>
  );
}
