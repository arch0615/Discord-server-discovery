"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { ReviewStatus } from "@/lib/domain";

import { api } from "../client";
import { queryKeys } from "../query-client";
import type { DiscordServerDetail } from "../types";

/** Everything known about one community (use case UC-33). */
export function useServerDetail(id: number) {
  return useQuery({
    queryKey: queryKeys.servers.detail(id),
    queryFn: () => api.get<DiscordServerDetail>(`/api/servers/${id}`),
    enabled: Number.isFinite(id) && id > 0,
  });
}

/** Records the operator's verdict (use cases UC-37 to UC-39). */
export function useReviewServerDetail(id: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (input: { review_status: ReviewStatus; note?: string }) =>
      api.patch<DiscordServerDetail>(`/api/servers/${id}`, input),
    onSuccess: (data) => {
      // Seed the detail cache from the response rather than refetching: the
      // endpoint already returns the updated community.
      queryClient.setQueryData(queryKeys.servers.detail(id), data);
      void queryClient.invalidateQueries({ queryKey: queryKeys.servers.all });
    },
  });
}

/** Queues an immediate recheck of this community's invites (use case UC-35). */
export function useRevalidateServerDetail(id: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: () =>
      api.post<{ message: string }>(`/api/servers/${id}/revalidate`),
    onSuccess: () => {
      // Validation is queued, not done. Refetching immediately would show the
      // old status; the operator refreshes when they want the outcome.
      void queryClient.invalidateQueries({
        queryKey: queryKeys.servers.detail(id),
      });
    },
  });
}
