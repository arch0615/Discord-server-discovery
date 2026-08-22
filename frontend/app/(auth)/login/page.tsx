import type { Metadata } from "next";

import { Suspense } from "react";

import { LoginForm } from "@/components/auth/login-form";
import { env } from "@/lib/env";

export const metadata: Metadata = { title: "Sign in" };

/**
 * Dark, minimal sign-in surface (design architecture.txt section 66).
 * Deliberately free of marketing content.
 */
export default function LoginPage() {
  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      <div className="container-auth">
        <div className="mb-7 text-center">
          <p className="text-section font-semibold">{env.appName}</p>
          <p className="text-foreground-secondary mt-1 text-table">
            Discord Workforce Discovery Platform
          </p>
        </div>

        <div className="rounded-card border-border bg-surface border p-6">
          {/* useSearchParams opts the subtree out of prerendering, so the
              form is wrapped rather than the whole page. */}
          <Suspense fallback={null}>
            <LoginForm />
          </Suspense>
        </div>

        <p className="text-foreground-muted mt-6 text-center text-caption">
          Accounts are provisioned by an administrator.
        </p>
      </div>
    </div>
  );
}
