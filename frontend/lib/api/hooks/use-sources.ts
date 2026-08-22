"use client";

import { useQuery } from "@tanstack/react-query";

import { api } from "../client";
import { queryKeys } from "../query-client";
import type { SourceHealth } from "../types";

/** Health of every configured discovery source (use case UC-47, UC-60). */
export function useSourceHealth() {
  return useQuery({
    queryKey: queryKeys.sources.health,
    queryFn: () => api.get<readonly SourceHealth[]>("/api/sources/health"),
    // Source health is operational data; refresh it on a slow interval.
    refetchInterval: 60_000,
  });
}
