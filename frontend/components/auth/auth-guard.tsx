"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { ErrorState } from "@/components/common/error-state";
import { useSession } from "@/lib/api/hooks";

/**
 * Gate for every operator-facing route (use case UC-97).
 *
 * The middleware already turns away requests with no session cookie, which
 * avoids a flash of the application shell. This check is the authoritative one:
 * a cookie can be present but expired, revoked, or belong to a disabled
 * account, and only the backend can say.
 */
export function AuthGuard({ children }: Readonly<{ children: React.ReactNode }>) {
  const session = useSession();
  const router = useRouter();
  const isSignedOut = session.isSuccess && session.data === null;

  useEffect(() => {
    if (isSignedOut) {
      router.replace("/login");
    }
  }, [isSignedOut, router]);

  if (session.isPending || isSignedOut) {
    // A spinner rather than the shell: rendering the sidebar and then yanking
    // it away reads as a broken page.
    return (
      <div className="flex min-h-screen items-center justify-center" aria-busy="true">
        <span className="sr-only">Checking your session…</span>
      </div>
    );
  }

  if (session.isError) {
    // A failed session check is not the same as being signed out. Redirecting
    // here would bounce an operator to the sign-in page every time the backend
    // hiccups, where signing in would fail too.
    return (
      <div className="flex min-h-screen items-center justify-center p-6">
        <ErrorState
          error={session.error}
          subject="your session"
          onRetry={() => void session.refetch()}
          className="max-w-md"
        />
      </div>
    );
  }

  return <>{children}</>;
}
