"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../client";
import { queryKeys } from "../query-client";
import type { Keyword, KeywordType, Page } from "../types";

export interface KeywordFilters {
  readonly occupation_id?: number;
  readonly keyword_type?: KeywordType;
  readonly search?: string;
  readonly active_only?: boolean;
  readonly page?: number;
  readonly page_size?: number;
}

export interface KeywordBulkResult {
  readonly created: number;
  readonly skipped_duplicates: number;
  readonly keywords: readonly Keyword[];
}

/** Filtered, paginated keyword list. */
export function useKeywords(filters: KeywordFilters) {
  return useQuery({
    queryKey: queryKeys.keywords.list(filters),
    queryFn: () =>
      api.get<Page<Keyword>>("/api/keywords", {
        ...filters,
      } as Record<string, string | number | boolean | undefined>),
    placeholderData: (previous) => previous,
  });
}

function useInvalidateKeywords() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.keywords.all });
    // Keyword counts appear on the occupations table too.
    void queryClient.invalidateQueries({ queryKey: queryKeys.occupations.all });
  };
}

/** Adds one keyword (use case UC-06). */
export function useCreateKeyword() {
  const invalidate = useInvalidateKeywords();

  return useMutation({
    mutationFn: (input: {
      occupation_id: number;
      keyword: string;
      keyword_type: KeywordType;
      priority: number;
    }) => api.post<Keyword>("/api/keywords", input),
    onSuccess: invalidate,
  });
}

/** Pastes many keywords at once (use case UC-07). */
export function useBulkCreateKeywords() {
  const invalidate = useInvalidateKeywords();

  return useMutation({
    mutationFn: (input: {
      occupation_id: number;
      keywords: readonly string[];
      keyword_type: KeywordType;
      priority: number;
    }) => api.post<KeywordBulkResult>("/api/keywords/bulk", input),
    onSuccess: invalidate,
  });
}

/** Changes a keyword's text, type, priority, or active state. */
export function useUpdateKeyword() {
  const invalidate = useInvalidateKeywords();

  return useMutation({
    mutationFn: ({
      id,
      ...input
    }: {
      id: number;
      keyword?: string;
      keyword_type?: KeywordType;
      priority?: number;
      active?: boolean;
    }) => api.patch<Keyword>(`/api/keywords/${id}`, input),
    onSuccess: invalidate,
  });
}

/** Removes a keyword permanently. */
export function useDeleteKeyword() {
  const invalidate = useInvalidateKeywords();

  return useMutation({
    mutationFn: (id: number) => api.delete<void>(`/api/keywords/${id}`),
    onSuccess: invalidate,
  });
}
