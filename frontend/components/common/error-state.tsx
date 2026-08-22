"use client";

import { AlertTriangle } from "lucide-react";

import { ApiError, NetworkError } from "@/lib/api/client";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

interface ErrorStateProps {
  readonly error: unknown;
  /** What failed, e.g. "dashboard metrics". Used to phrase the message. */
  readonly subject?: string;
  readonly onRetry?: () => void;
  readonly className?: string;
}

/**
 * Failure surface for a single panel (design architecture.txt section 64).
 *
 * Explains what failed, whether the operator can retry, and — critically —
 * stays scoped to its own panel so one failing request never takes down the
 * whole page.
 */
export function ErrorState({ error, subject, onRetry, className }: ErrorStateProps) {
  return (
    <div
      role="alert"
      className={cn(
        "rounded-card border-border bg-surface flex flex-col items-start gap-3 border p-6",
        className,
      )}
    >
      <div className="flex items-start gap-2.5">
        <AlertTriangle className="text-warning mt-0.5 size-4 shrink-0" aria-hidden="true" />
        <div>
          <p className="text-body font-medium">
            {subject ? `Unable to load ${subject}` : "Something went wrong"}
          </p>
          <p className="text-foreground-secondary mt-1 text-table">
            {describeError(error)}
          </p>
        </div>
      </div>

      {onRetry ? (
        <Button variant="secondary" size="sm" onClick={onRetry}>
          Retry
        </Button>
      ) : null}
    </div>
  );
}

/**
 * Turns an unknown thrown value into an operator-facing sentence.
 *
 * Never surfaces a raw stack trace or server internals.
 */
export function describeError(error: unknown): string {
  if (error instanceof NetworkError) {
    return error.message;
  }

  if (error instanceof ApiError) {
    if (error.isAuthError) {
      // The backend distinguishes these — "Incorrect email or password" on a
      // failed sign-in, "Your session has expired" on a dead token — so its
      // message is passed through. Flattening both to "session expired" tells
      // someone mistyping a password to sign in again, which is not the
      // problem.
      return error.message;
    }
    if (error.status === 404) {
      return "That record no longer exists.";
    }
    if (error.status === 429) {
      return "Too many requests. Wait a moment and try again.";
    }
    if (error.status >= 500) {
      return "The server reported an error. The problem has been logged.";
    }
    return error.message;
  }

  return "An unexpected error occurred.";
}
