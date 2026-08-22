"use client";

import { useQuery } from "@tanstack/react-query";

import { api } from "../client";
import { queryKeys } from "../query-client";
import type { Occupation } from "../types";

/** All occupations, used by tables and by filter selects. */
export function useOccupations() {
  return useQuery({
    queryKey: queryKeys.occupations.list,
    queryFn: () => api.get<readonly Occupation[]>("/api/occupations"),
    // Occupations change rarely; a longer stale window avoids refetching them
    // on every filter interaction.
    staleTime: 5 * 60_000,
  });
}
