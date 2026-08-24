"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../client";
import { queryKeys } from "../query-client";
import type {
  DiscordServer,
  DiscordServerDetail,
  Page,
  ServerFilters,
} from "../types";
import type { ReviewStatus } from "@/lib/domain";

/** Paginated, filtered server list (use case UC-25 through UC-32). */
export function useServers(filters: ServerFilters) {
  return useQuery({
    queryKey: queryKeys.servers.list(filters),
    queryFn: () =>
      api.get<Page<DiscordServer>>("/api/servers", {
        ...filters,
      } as Record<string, string | number | boolean | undefined>),
    // Keeps the previous page visible while the next one loads, so the table
    // does not flash empty during pagination.
    placeholderData: (previous) => previous,
  });
}

/** Full detail for one community (use case UC-33). */
export function useServer(id: number) {
  return useQuery({
    queryKey: queryKeys.servers.detail(id),
    queryFn: () => api.get<DiscordServerDetail>(`/api/servers/${id}`),
    enabled: Number.isFinite(id) && id > 0,
  });
}

/** Records the operator's manual verdict (use case UC-37 through UC-39). */
export function useReviewServer() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, review }: { id: number; review: ReviewStatus }) =>
      api.patch<DiscordServer>(`/api/servers/${id}`, { review_status: review }),
    onSuccess: (_data, variables) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.servers.all });
      void queryClient.invalidateQueries({
        queryKey: queryKeys.servers.detail(variables.id),
      });
    },
  });
}

/** Re-checks an invite on demand (use case UC-35). */
export function useRevalidateServer() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: number) =>
      api.post<DiscordServer>(`/api/servers/${id}/revalidate`),
    onSuccess: (_data, id) => {
      void queryClient.invalidateQueries({
        queryKey: queryKeys.servers.detail(id),
      });
      void queryClient.invalidateQueries({ queryKey: queryKeys.servers.all });
    },
  });
}
