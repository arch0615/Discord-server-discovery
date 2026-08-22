"use client";

import { CategoryBarChart } from "@/components/charts/category-bar-chart";
import { DiscoveryActivityChart } from "@/components/charts/activity-chart";
import { RelevanceDistributionChart } from "@/components/charts/relevance-distribution-chart";
import { DashboardMetrics } from "@/components/dashboard/dashboard-metrics";
import { PageHeader } from "@/components/layout/page-header";
import {
  useServersByCountry,
  useServersByOccupation,
  useServersBySource,
} from "@/lib/api/hooks";

/**
 * Dashboard (design architecture.txt sections 15 and 67).
 *
 * Every panel fetches independently, so one failing endpoint degrades a single
 * card rather than the page (use case UC-98).
 */
export default function DashboardPage() {
  const byOccupation = useServersByOccupation();
  const bySource = useServersBySource();
  const byCountry = useServersByCountry();

  return (
    <div className="container-data">
      <PageHeader
        title="Dashboard"
        description="Overview of discovery activity, server totals, and source health."
      />

      <DashboardMetrics />

      <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-3">
        <DiscoveryActivityChart days={30} className="xl:col-span-2" />
        <CategoryBarChart
          title="Servers by occupation"
          subtitle="Top occupations by discovered communities"
          query={byOccupation}
        />
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-3">
        <RelevanceDistributionChart />
        <CategoryBarChart
          title="Servers by source"
          subtitle="Which sources produce communities"
          query={bySource}
        />
        <CategoryBarChart
          title="Servers by country"
          subtitle="Inferred geographic focus"
          query={byCountry}
        />
      </div>
    </div>
  );
}
