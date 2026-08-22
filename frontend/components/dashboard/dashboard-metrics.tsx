"use client";

import { ErrorState } from "@/components/common/error-state";
import { LoadingCard } from "@/components/common/loading-state";
import { useDashboardStats } from "@/lib/api/hooks";

import { MetricCard } from "./metric-card";

/**
 * Headline counters (use case UC-02).
 *
 * Each card links to the server list pre-filtered to the population it counts,
 * so a number on the dashboard is a way into the data (use case UC-89, UC-90).
 */
export function DashboardMetrics() {
  const query = useDashboardStats();

  if (query.isError) {
    return (
      <ErrorState
        error={query.error}
        subject="dashboard metrics"
        onRetry={() => void query.refetch()}
      />
    );
  }

  if (query.isPending) {
    return (
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }, (_, index) => (
          <LoadingCard key={index} />
        ))}
      </div>
    );
  }

  const stats = query.data;

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <MetricCard
        label="Total servers"
        value={stats.total_servers}
        detail={`+${stats.servers_found_this_week.toLocaleString()} this week`}
        href="/servers"
      />
      <MetricCard
        label="Valid invites"
        value={stats.valid_invites}
        detail={`${stats.expired_invites.toLocaleString()} expired`}
        tone="success"
        href="/servers?invite_status=valid"
      />
      <MetricCard
        label="High-relevance servers"
        value={stats.high_relevance_servers}
        detail="Score 75 and above"
        href="/servers?min_relevance=75"
      />
      <MetricCard
        label="Found today"
        value={stats.servers_found_today}
        detail={`${stats.running_jobs} job${stats.running_jobs === 1 ? "" : "s"} running`}
        href="/servers?discovered_after=today"
      />
    </div>
  );
}
