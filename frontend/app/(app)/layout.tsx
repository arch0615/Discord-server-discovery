import { AppShell } from "@/components/layout/app-shell";

/**
 * Layout for every operator-facing route. The authentication guard that
 * redirects unauthenticated visitors to /login is added in the authentication
 * phase.
 */
export default function AppLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return <AppShell>{children}</AppShell>;
}
