"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";

import { ApiError, api } from "../client";

/** The signed-in account, as returned by GET /api/auth/me. */
export interface AuthUser {
  readonly id: number;
  readonly email: string;
  readonly full_name: string | null;
  readonly role: "admin" | "researcher" | "viewer";
  readonly is_active: boolean;
  readonly last_login_at: string | null;
  readonly created_at: string;
}

export interface LoginCredentials {
  readonly email: string;
  readonly password: string;
}

export const sessionQueryKey = ["auth", "session"] as const;

/**
 * The current session.
 *
 * A 401 is a legitimate answer — "nobody is signed in" — not an error to retry,
 * so it resolves to null rather than throwing. Anything else still surfaces as
 * an error, so a backend outage is not silently reported as "signed out".
 */
export function useSession() {
  return useQuery<AuthUser | null>({
    queryKey: sessionQueryKey,
    queryFn: async () => {
      try {
        return await api.get<AuthUser>("/api/auth/me");
      } catch (error) {
        if (error instanceof ApiError && error.isAuthError) {
          return null;
        }
        throw error;
      }
    },
    staleTime: 60_000,
    retry: false,
  });
}

/**
 * Restricts a post-login redirect to somewhere inside this application.
 *
 * The target arrives as a query parameter, so anyone can put anything in it.
 * Without this check, a crafted link would bounce an operator to an attacker's
 * page immediately after signing in — an open redirect, and a convincing one
 * because it happens right after a legitimate login.
 */
export function safeRedirectTarget(next: string | null): string {
  const fallback = "/dashboard";
  if (!next) {
    return fallback;
  }
  // Must be a site-relative path. "//evil.test" and "https://evil.test" are
  // both absolute despite the leading slash on the first.
  if (!next.startsWith("/") || next.startsWith("//") || next.includes("\\")) {
    return fallback;
  }
  if (next.startsWith("/login")) {
    return fallback;
  }
  return next;
}

/** Signs in and primes the session cache from the response. */
export function useLogin() {
  const queryClient = useQueryClient();
  const router = useRouter();
  const searchParams = useSearchParams();

  return useMutation({
    mutationFn: (credentials: LoginCredentials) =>
      api.post<{ user: AuthUser }>("/api/auth/login", credentials),
    onSuccess: (data) => {
      // Seed the cache from the login response so the app renders immediately
      // instead of waiting on a second round trip to /me.
      queryClient.setQueryData(sessionQueryKey, data.user);
      router.replace(safeRedirectTarget(searchParams.get("next")));
    },
  });
}

/**
 * Signs out.
 *
 * The cache is cleared regardless of whether the request succeeded: the browser
 * should not keep showing another operator's data because the network was down
 * when they pressed sign out.
 */
export function useLogout() {
  const queryClient = useQueryClient();
  const router = useRouter();

  return useMutation({
    mutationFn: () => api.post<{ message: string }>("/api/auth/logout"),
    onSettled: () => {
      queryClient.setQueryData(sessionQueryKey, null);
      queryClient.clear();
      router.replace("/login");
    },
  });
}
