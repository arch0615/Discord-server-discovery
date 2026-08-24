"use client";

import { useQuery } from "@tanstack/react-query";

import { api } from "../client";
import { queryKeys } from "../query-client";
import type { Source, SourceAdapterHealth, SourceHealth } from "../types";

/** Health of every configured discovery source (use case UC-47, UC-60). */
export function useSourceHealth() {
  return useQuery({
    queryKey: queryKeys.sources.health,
    queryFn: () => api.get<readonly SourceHealth[]>("/api/sources/health"),
    // Source health is operational data; refresh it on a slow interval.
    refetchInterval: 60_000,
  });
}

/**
 * The source catalogue: what exists and what can actually run.
 *
 * Cheap by design — it answers a configuration question, so the discovery form
 * can render its checkboxes without waiting on any adapter's network call.
 */
export function useSources() {
  return useQuery({
    queryKey: queryKeys.sources.catalogue,
    queryFn: () => api.get<readonly Source[]>("/api/sources"),
    // Availability changes only when the deployment's configuration does.
    staleTime: 5 * 60_000,
  });
}

/** Live health of every source adapter (use cases UC-47, UC-60). */
export function useSourceAdapterHealth() {
  return useQuery({
    queryKey: queryKeys.sources.adapters,
    queryFn: () =>
      api.get<readonly SourceAdapterHealth[]>("/api/sources/health"),
    refetchInterval: 60_000,
  });
}
