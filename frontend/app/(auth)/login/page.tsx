import type { Metadata } from "next";

import { env } from "@/lib/env";

export const metadata: Metadata = { title: "Sign in" };

/**
 * Dark, minimal sign-in surface. The credential form is wired to the backend in
 * the authentication phase; this phase establishes the route and layout only.
 */
export default function LoginPage() {
  return (
    <div className="auth">
      <div className="auth__card">
        <p className="auth__brand">{env.appName}</p>
        <p className="auth__subtitle">Discord Workforce Discovery Platform</p>
        <div className="placeholder">
          The sign-in form arrives with the authentication phase.
        </div>
      </div>
    </div>
  );
}
