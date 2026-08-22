import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
import { env } from "@/lib/env";

export const metadata: Metadata = { title: "Sign in" };

/**
 * Dark, minimal sign-in surface (design architecture.txt section 66). The
 * credential form is wired to the backend in the authentication phase; this
 * phase establishes the route and layout only.
 */
export default function LoginPage() {
  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      <div className="container-auth">
        <p className="text-center text-section font-semibold">{env.appName}</p>
        <p className="text-foreground-secondary mt-1 mb-7 text-center text-table">
          Discord Workforce Discovery Platform
        </p>
        <Placeholder>The sign-in form arrives with the authentication phase.</Placeholder>
      </div>
    </div>
  );
}
