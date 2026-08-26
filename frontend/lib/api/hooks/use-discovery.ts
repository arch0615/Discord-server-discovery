"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../client";
import { queryKeys } from "../query-client";
import type { DiscoveryJob, Page } from "../types";

/** Discovery job history (use case UC-74). */
export function useDiscoveryJobs(pageSize = 20) {
  return useQuery({
    queryKey: [...queryKeys.discovery.jobs, pageSize],
    queryFn: () =>
      api.get<Page<DiscoveryJob>>("/api/discovery/jobs", {
        page_size: pageSize,
      }),
    // A running job's counters change constantly; the history list is how an
    // operator watches without opening each job.
    refetchInterval: 10_000,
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
    // Poll while the job is live and stop at a terminal state, so a finished
    // job does not keep generating requests forever.
    refetchInterval: (query) =>
      query.state.data?.is_terminal === false ? 3_000 : false,
  });
}

export interface StartDiscoveryInput {
  /**
   * One run is created per occupation, and they share `max_queries` rather
   * than each receiving it. Ticking five must not cost five times as much.
   */
  readonly occupation_ids: readonly number[];
  readonly country?: string;
  readonly language?: string;
  readonly sources: readonly string[];
  readonly max_queries: number;
  readonly min_relevance: number;
  /** Re-run queries executed recently. Off by default (use case UC-76). */
  readonly force_refresh?: boolean;
}

/**
 * Launches discovery, one run per occupation named (use case UC-09).
 *
 * Always resolves to a list, even for a single occupation — a job is scoped to
 * one occupation throughout, so a launch covering several is several runs.
 */
export function useStartDiscovery() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (input: StartDiscoveryInput) =>
      api.post<DiscoveryJob[]>("/api/discovery/start", input),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.discovery.all });
    },
  });
}

/** Stops a running job (use case UC-43). */
export function useStopDiscovery() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: number) =>
      api.post<DiscoveryJob>(`/api/discovery/jobs/${id}/stop`),
    onSuccess: (_data, id) => {
      void queryClient.invalidateQueries({
        queryKey: queryKeys.discovery.job(id),
      });
      void queryClient.invalidateQueries({
        queryKey: queryKeys.discovery.jobs,
      });
    },
  });
}
