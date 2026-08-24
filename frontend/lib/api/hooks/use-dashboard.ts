"use client";

import { useQuery } from "@tanstack/react-query";

import { api } from "../client";
import { queryKeys } from "../query-client";
import type { CategoryCount, DashboardStats, TimeSeriesPoint } from "../types";

/** Headline counters for the dashboard (use case UC-02). */
export function useDashboardStats() {
  return useQuery({
    queryKey: queryKeys.dashboard.stats,
    queryFn: () => api.get<DashboardStats>("/api/dashboard/stats"),
  });
}

/** Servers discovered per day over the given window. */
export function useDiscoveryActivity(days = 30) {
  return useQuery({
    queryKey: queryKeys.dashboard.activity(days),
    queryFn: () =>
      api.get<readonly TimeSeriesPoint[]>("/api/dashboard/activity", { days }),
  });
}

/** Server counts grouped by occupation. */
export function useServersByOccupation() {
  return useQuery({
    queryKey: queryKeys.dashboard.byOccupation,
    queryFn: () =>
      api.get<readonly CategoryCount[]>("/api/dashboard/by-occupation"),
  });
}

/** Server counts grouped by discovery source. */
export function useServersBySource() {
  return useQuery({
    queryKey: queryKeys.dashboard.bySource,
    queryFn: () =>
      api.get<readonly CategoryCount[]>("/api/dashboard/by-source"),
  });
}

/** Server counts grouped by inferred country. */
export function useServersByCountry() {
  return useQuery({
    queryKey: queryKeys.dashboard.byCountry,
    queryFn: () =>
      api.get<readonly CategoryCount[]>("/api/dashboard/by-country"),
  });
}

/** Distribution of servers across the five relevance bands. */
export function useRelevanceDistribution() {
  return useQuery({
    queryKey: queryKeys.dashboard.relevanceDistribution,
    queryFn: () =>
      api.get<readonly CategoryCount[]>(
        "/api/dashboard/relevance-distribution",
      ),
  });
}
