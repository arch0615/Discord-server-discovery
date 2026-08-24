/**
 * Stubs the API client rather than the network.
 *
 * These are component tests: what matters is how a component behaves given a
 * loading, empty, populated or failed response. Standing up a fetch mock would
 * test the client's plumbing again — which has its own tests — and make every
 * component test depend on it.
 */
import { vi } from "vitest";

import { ApiError } from "@/lib/api/client";

export interface ApiStub {
  get: ReturnType<typeof vi.fn>;
  post: ReturnType<typeof vi.fn>;
  patch: ReturnType<typeof vi.fn>;
  delete: ReturnType<typeof vi.fn>;
}

/** Build a response map keyed by the path each hook requests. */
export function routes(map: Record<string, unknown>) {
  return vi.fn((path: string) => {
    if (path in map) {
      const value = map[path];
      return value instanceof Error
        ? Promise.reject(value)
        : Promise.resolve(value);
    }
    return Promise.reject(
      new ApiError(404, `No stub for ${path}`, "not_found"),
    );
  });
}

/** A request that never settles, for asserting a loading state. */
export function pending() {
  return new Promise(() => {});
}

export { ApiError };
