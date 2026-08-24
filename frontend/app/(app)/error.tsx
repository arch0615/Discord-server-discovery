"use client";

/**
 * Boundary for the application shell.
 *
 * Keeps the sidebar and header — the navigation still works, so a failure on
 * one page does not strand the operator. Reporting is unconditional here rather
 * than left to a global handler: an error caught by a boundary never reaches
 * `window.onerror`, so without this it would be invisible.
 */
import * as Sentry from "@sentry/nextjs";
import { AlertTriangle } from "lucide-react";
import { useEffect } from "react";

import { Button } from "@/components/ui/button";

export default function AppError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    Sentry.captureException(error);
  }, [error]);

  return (
    <div className="container-data">
      <div className="rounded-card border-border bg-surface mx-auto mt-12 max-w-xl border p-8 text-center">
        <AlertTriangle
          className="text-warning mx-auto mb-4 size-8"
          aria-hidden
        />
        <h1 className="mb-2 text-lg font-semibold">
          This page could not be shown
        </h1>
        <p className="text-muted-foreground text-sm leading-relaxed">
          Something failed while rendering. Discovery runs and stored
          communities are unaffected — the rest of the application still works,
          and the navigation on the left is still good.
        </p>

        {error.digest ? (
          <p className="text-muted-foreground mt-4 font-mono text-xs">
            Reference: {error.digest}
          </p>
        ) : null}

        <div className="mt-6 flex justify-center gap-2">
          <Button onClick={reset}>Try again</Button>
          <Button variant="secondary" asChild>
            <a href="/dashboard">Back to dashboard</a>
          </Button>
        </div>
      </div>
    </div>
  );
}
