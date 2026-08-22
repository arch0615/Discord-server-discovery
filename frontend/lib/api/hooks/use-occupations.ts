"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../client";
import { queryKeys } from "../query-client";
import type { Occupation } from "../types";

export interface OccupationInput {
  readonly name: string;
  readonly category: string;
  readonly description?: string | null;
  readonly active?: boolean;
}

/** All occupations, used by tables and by filter selects. */
export function useOccupations(activeOnly = false) {
  return useQuery({
    queryKey: [...queryKeys.occupations.list, { activeOnly }],
    queryFn: () =>
      api.get<readonly Occupation[]>("/api/occupations", {
        active_only: activeOnly || undefined,
      }),
    // Occupations change rarely; a longer stale window avoids refetching them
    // on every filter interaction.
    staleTime: 5 * 60_000,
  });
}

function useInvalidateOccupations() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.occupations.all });
  };
}

/** Adds a discovery target (use case UC-03). */
export function useCreateOccupation() {
  const invalidate = useInvalidateOccupations();

  return useMutation({
    mutationFn: (input: OccupationInput) =>
      api.post<Occupation>("/api/occupations", input),
    onSuccess: invalidate,
  });
}

/** Applies a partial update (use case UC-04). */
export function useUpdateOccupation() {
  const invalidate = useInvalidateOccupations();

  return useMutation({
    mutationFn: ({ id, ...input }: OccupationInput & { id: number }) =>
      api.patch<Occupation>(`/api/occupations/${id}`, input),
    onSuccess: invalidate,
  });
}

/**
 * Retires an occupation without deleting its history (use case UC-05).
 *
 * Preferred over deletion: new automated discovery stops while the servers,
 * searches, keywords, and metrics already gathered are preserved.
 */
export function useSetOccupationActive() {
  const invalidate = useInvalidateOccupations();

  return useMutation({
    mutationFn: ({ id, active }: { id: number; active: boolean }) =>
      api.patch<Occupation>(`/api/occupations/${id}`, { active }),
    onSuccess: invalidate,
  });
}

/** Permanently removes an occupation and its keywords. */
export function useDeleteOccupation() {
  const invalidate = useInvalidateOccupations();

  return useMutation({
    mutationFn: (id: number) => api.delete<void>(`/api/occupations/${id}`),
    onSuccess: invalidate,
  });
}
