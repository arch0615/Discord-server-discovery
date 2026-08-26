/**
 * Typed access to the frontend's public environment.
 *
 * Only `NEXT_PUBLIC_*` values may appear here — everything in this module is
 * inlined into the browser bundle at build time. Credentials, API keys, and
 * secrets must never be added.
 *
 * Next.js replaces `process.env.NEXT_PUBLIC_*` statically, so each variable has
 * to be referenced by its full literal name rather than looked up dynamically.
 */

function required(
  value: string | undefined,
  name: string,
  fallback: string,
): string {
  if (value && value.length > 0) {
    return value;
  }

  if (process.env.NODE_ENV === "production") {
    throw new Error(
      `Missing required environment variable ${name}. ` +
        `Add it to frontend/.env.local (see .env.example at the repository root).`,
    );
  }

  return fallback;
}

export const env = {
  /**
   * Origin the browser uses to reach the FastAPI backend — an origin only,
   * with no path.
   *
   * Every call site already asks for a path beginning `/api`, so this must not
   * end in one: setting it to `/api` produces `/api/api/auth/login`, which
   * 404s. That is not hypothetical — it shipped in the production compose
   * file and was only found when the stack was first run from another machine.
   *
   * Empty is the same-origin case, and the right value whenever something
   * proxies `/api` to the backend: Nginx in production, the Next rewrite in
   * next.config.ts otherwise. It is deliberately allowed to be empty, because
   * "" is a real configuration rather than a missing one.
   */
  apiBaseUrl: (process.env.NEXT_PUBLIC_API_BASE_URL ?? "").replace(/\/+$/, ""),

  /** Product name shown in the sidebar, header, and document title. */
  appName: required(
    process.env.NEXT_PUBLIC_APP_NAME,
    "NEXT_PUBLIC_APP_NAME",
    "Workforce Intel",
  ),

  /**
   * Error monitoring DSN. Optional: with none set, nothing is initialised and
   * nothing is sent. A DSN is a public write-only key by design, so it is safe
   * in the browser bundle — but the absence of one has to stay a working
   * configuration, not a build failure.
   */
  sentryDsn: process.env.NEXT_PUBLIC_SENTRY_DSN ?? "",

  /** Deployment this build is running in, used to separate reports. */
  environment: process.env.NEXT_PUBLIC_ENVIRONMENT ?? "development",
} as const;

export type Env = typeof env;
