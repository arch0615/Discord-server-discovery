"use client";

/**
 * Last-resort boundary.
 *
 * Catches an error thrown by the root layout itself, where no application
 * chrome exists to render into — so this supplies its own <html> and <body>.
 * Anything reaching here has already lost the app shell, which is why the only
 * offer is a reload.
 */
import * as Sentry from "@sentry/nextjs";
import { useEffect } from "react";

export default function GlobalError({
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
    <html lang="en">
      <body
        style={{
          background: "#0b0b0f",
          color: "#e4e4e7",
          fontFamily: "system-ui, sans-serif",
          display: "flex",
          minHeight: "100vh",
          alignItems: "center",
          justifyContent: "center",
          margin: 0,
        }}
      >
        <main
          style={{ maxWidth: "32rem", padding: "2rem", textAlign: "center" }}
        >
          <h1 style={{ fontSize: "1.25rem", marginBottom: "0.75rem" }}>
            Something went wrong
          </h1>
          <p
            style={{ color: "#a1a1aa", fontSize: "0.875rem", lineHeight: 1.6 }}
          >
            The page could not be displayed. Nothing you were looking at has
            been lost — discovery runs and stored communities are unaffected.
          </p>
          {/* The digest is what identifies this exact failure in the logs. */}
          {error.digest ? (
            <p
              style={{
                color: "#71717a",
                fontSize: "0.75rem",
                marginTop: "1rem",
                fontFamily: "ui-monospace, monospace",
              }}
            >
              Reference: {error.digest}
            </p>
          ) : null}
          <button
            type="button"
            onClick={reset}
            style={{
              marginTop: "1.5rem",
              background: "#6366f1",
              color: "white",
              border: "none",
              borderRadius: "0.5rem",
              padding: "0.5rem 1rem",
              fontSize: "0.875rem",
              cursor: "pointer",
            }}
          >
            Try again
          </button>
        </main>
      </body>
    </html>
  );
}
