/**
 * Server-side error monitoring for the Next.js runtime.
 *
 * This covers exceptions thrown while rendering on the server, which the
 * browser SDK never sees. The FastAPI backend reports separately, under its own
 * component tag.
 */
import * as Sentry from "@sentry/nextjs";

export async function register() {
  const { monitoringEnabled, sharedOptions } = await import("./sentry.shared");
  if (!monitoringEnabled) return;

  Sentry.init({ ...sharedOptions });
}

export const onRequestError = Sentry.captureRequestError;
