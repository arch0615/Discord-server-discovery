import { QueryClient, type DefaultOptions } from "@tanstack/react-query";

import { ApiError } from "./client";

/**
 * Shared query defaults.
 *
 * Retry policy is deliberately selective: a 4xx means the request itself was
 * wrong, so repeating it only adds load. Authentication failures and other
 * client errors fail fast; transient faults get two more attempts with
 * exponential backoff.
 */
const defaultOptions: DefaultOptions = {
  queries: {
    // Discovery data changes on a worker's schedule, not per keystroke.
    staleTime: 30_000,
    gcTime: 5 * 60_000,
    refetchOnWindowFocus: false,
    retry: (failureCount, error) => {
      if (error instanceof ApiError && error.isClientError) {
        return false;
      }
      return failureCount < 2;
    },
    retryDelay: (attempt) => Math.min(1000 * 2 ** attempt, 10_000),
  },
  mutations: {
    // Mutations are not idempotent; never retry them automatically.
    retry: false,
  },
};

/** Creates a client. A fresh instance per request avoids cross-user leakage. */
export function createQueryClient(): QueryClient {
  return new QueryClient({ defaultOptions });
}

/**
 * Query key factory.
 *
 * Centralising keys keeps invalidation honest — a mutation can invalidate
 * `queryKeys.servers.all` without every call site agreeing on a string shape.
 */
export const queryKeys = {
  dashboard: {
    stats: ["dashboard", "stats"] as const,
    activity: (days: number) => ["dashboard", "activity", days] as const,
    byOccupation: ["dashboard", "by-occupation"] as const,
    byCountry: ["dashboard", "by-country"] as const,
    bySource: ["dashboard", "by-source"] as const,
    relevanceDistribution: ["dashboard", "relevance-distribution"] as const,
  },
  servers: {
    all: ["servers"] as const,
    list: (filters: unknown) => ["servers", "list", filters] as const,
    detail: (id: number) => ["servers", "detail", id] as const,
  },
  occupations: {
    all: ["occupations"] as const,
    list: ["occupations", "list"] as const,
    detail: (id: number) => ["occupations", "detail", id] as const,
  },
  keywords: {
    all: ["keywords"] as const,
    list: (filters: unknown) => ["keywords", "list", filters] as const,
  },
  discovery: {
    all: ["discovery"] as const,
    jobs: ["discovery", "jobs"] as const,
    job: (id: number) => ["discovery", "job", id] as const,
  },
  exports: {
    all: ["exports"] as const,
    columns: ["exports", "columns"] as const,
  },
  sources: {
    all: ["sources"] as const,
    catalogue: ["sources", "catalogue"] as const,
    adapters: ["sources", "adapters"] as const,
    health: ["sources", "health"] as const,
  },
} as const;
