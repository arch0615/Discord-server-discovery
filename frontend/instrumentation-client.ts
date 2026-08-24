/**
 * Browser error monitoring.
 *
 * Next.js runs this before the app hydrates. It does nothing at all without a
 * DSN, which is the normal configuration for a self-hosted deployment.
 */
import * as Sentry from "@sentry/nextjs";

import { monitoringEnabled, sharedOptions } from "./sentry.shared";

if (monitoringEnabled) {
  Sentry.init(sharedOptions);
}

export const onRouterTransitionStart = Sentry.captureRouterTransitionStart;
