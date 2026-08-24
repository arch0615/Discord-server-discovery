/**
 * Options shared by every Sentry runtime in this app.
 *
 * The scrubbing here mirrors the backend's. A frontend report can carry a
 * session cookie in a breadcrumb, an operator's email in a form value, or an
 * API key in a request URL, and none of those may leave the browser.
 */
import type { BrowserOptions } from "@sentry/nextjs";

import { env } from "@/lib/env";

const REDACTED = "[redacted]";

const EMAIL = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;
const CREDENTIAL = /\b(token|secret|password|api_key)=[^\s&"']+/gi;

/** Redact anything in a string that no field name protects. */
function scrubText(value: string): string {
  return value.replace(EMAIL, "[email]").replace(CREDENTIAL, "$1=[redacted]");
}

const SENSITIVE = [
  "authorization",
  "cookie",
  "token",
  "secret",
  "password",
  "api_key",
  "apikey",
  "session",
  "email",
];

function isSensitive(key: string): boolean {
  const lowered = key.toLowerCase();
  return SENSITIVE.some((marker) => lowered.includes(marker));
}

/** Recursively redact an event payload. Depth-limited so a cycle cannot hang. */
function scrub(value: unknown, depth = 0): unknown {
  if (depth > 12) return value;
  if (typeof value === "string") return scrubText(value);
  if (Array.isArray(value)) return value.map((item) => scrub(item, depth + 1));
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>).map(([key, item]) => [
        key,
        isSensitive(key) ? REDACTED : scrub(item, depth + 1),
      ]),
    );
  }
  return value;
}

export const sharedOptions: BrowserOptions = {
  dsn: env.sentryDsn,
  environment: env.environment,
  // Never on. The defaults would attach IP addresses and form values.
  sendDefaultPii: false,
  // Errors are always sent; performance traces are not sampled by default.
  tracesSampleRate: 0,
  beforeSend(event) {
    delete event.user;
    if (event.request) {
      delete event.request.cookies;
      delete event.request.data;
      if (event.request.url) {
        // Strip the query string wholesale: it can carry a token.
        event.request.url = event.request.url.split("?")[0];
      }
    }
    return scrub(event) as typeof event;
  },
  beforeBreadcrumb(breadcrumb) {
    // Console breadcrumbs replay whatever was logged, including request
    // bodies during development. Dropped rather than scrubbed.
    if (breadcrumb.category === "console") return null;
    return scrub(breadcrumb) as typeof breadcrumb;
  },
};

/** Whether monitoring should start at all. */
export const monitoringEnabled = env.sentryDsn.length > 0;
