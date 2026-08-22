import { env } from "@/lib/env";

import type { ApiErrorBody } from "./types";

/**
 * Error thrown for any non-2xx API response.
 *
 * Carries the HTTP status so callers and the retry policy can distinguish a
 * client mistake (never retry) from a transient server or network fault.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string | undefined;

  constructor(status: number, message: string, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }

  /** 401/403 — the caller must re-authenticate. */
  get isAuthError(): boolean {
    return this.status === 401 || this.status === 403;
  }

  /** 4xx other than 408/429 — retrying will not help. */
  get isClientError(): boolean {
    return (
      this.status >= 400 &&
      this.status < 500 &&
      this.status !== 408 &&
      this.status !== 429
    );
  }
}

/** Thrown when the request never reached the server. */
export class NetworkError extends Error {
  constructor(cause: unknown) {
    super("Unable to reach the server. Check your connection and try again.");
    this.name = "NetworkError";
    this.cause = cause;
  }
}

type QueryValue = string | number | boolean | undefined | null;

/**
 * Builds a query string, dropping undefined, null, and empty values so absent
 * filters do not appear in the URL.
 */
export function buildQueryString(params: Record<string, QueryValue>): string {
  const search = new URLSearchParams();

  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") {
      continue;
    }
    search.set(key, String(value));
  }

  const query = search.toString();
  return query ? `?${query}` : "";
}

interface RequestOptions extends Omit<RequestInit, "body"> {
  /** Serialised as JSON. Omit for GET and DELETE. */
  readonly body?: unknown;
  /** Appended to the path as a query string. */
  readonly query?: Record<string, QueryValue>;
}

/**
 * Performs a request against the backend.
 *
 * `credentials: "include"` is required: authentication uses an httpOnly cookie
 * rather than a bearer token held in JavaScript, so the browser must be allowed
 * to attach it. This works because the API is served same-site behind the
 * reverse proxy (see docs/CONVENTIONS.md section 10).
 */
export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const { body, query, headers, ...rest } = options;
  const url = `${env.apiBaseUrl}${path}${query ? buildQueryString(query) : ""}`;

  let response: Response;

  try {
    response = await fetch(url, {
      ...rest,
      credentials: "include",
      headers: {
        Accept: "application/json",
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...headers,
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
  } catch (cause) {
    throw new NetworkError(cause);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  const parsed: unknown = text.length > 0 ? safeJsonParse(text) : undefined;

  if (!response.ok) {
    const errorBody = parsed as ApiErrorBody | undefined;
    throw new ApiError(
      response.status,
      errorBody?.detail ?? `Request failed with status ${response.status}`,
      errorBody?.code,
    );
  }

  return parsed as T;
}

function safeJsonParse(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}

/** Convenience wrappers so call sites read as intent rather than plumbing. */
export const api = {
  get: <T>(path: string, query?: Record<string, QueryValue>) =>
    apiRequest<T>(path, { method: "GET", query }),

  post: <T>(path: string, body?: unknown) =>
    apiRequest<T>(path, { method: "POST", body }),

  patch: <T>(path: string, body?: unknown) =>
    apiRequest<T>(path, { method: "PATCH", body }),

  delete: <T>(path: string) => apiRequest<T>(path, { method: "DELETE" }),
} as const;
