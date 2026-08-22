"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../client";
import { queryKeys } from "../query-client";
import type { DiscoveryJob, Page } from "../types";

/** Discovery job history (use case UC-74). */
export function useDiscoveryJobs() {
  return useQuery({
    queryKey: queryKeys.discovery.jobs,
    queryFn: () => api.get<Page<DiscoveryJob>>("/api/discovery/jobs"),
  });
}

/**
 * One job's live progress (use case UC-40).
 *
 * Polls while the job is active and stops once it reaches a terminal state, so
 * a finished job does not keep generating requests.
 */
export function useDiscoveryJob(id: number) {
  return useQuery({
    queryKey: queryKeys.discovery.job(id),
    queryFn: () => api.get<DiscoveryJob>(`/api/discovery/jobs/${id}`),
    enabled: Number.isFinite(id) && id > 0,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "running" || status === "queued" ? 3_000 : false;
    },
  });
}

export interface StartDiscoveryInput {
  readonly occupation_id: number;
  readonly country?: string;
  readonly language?: string;
  readonly sources: readonly string[];
  readonly max_queries: number;
  readonly min_relevance: number;
}

/** Launches a discovery job (use case UC-09). */
export function useStartDiscovery() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (input: StartDiscoveryInput) =>
      api.post<DiscoveryJob>("/api/discovery/start", input),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.discovery.all });
    },
  });
}

/** Stops a running job (use case UC-43). */
export function useStopDiscovery() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: number) => api.post<DiscoveryJob>(`/api/discovery/jobs/${id}/stop`),
    onSuccess: (_data, id) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.discovery.job(id) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.discovery.jobs });
    },
  });
}
