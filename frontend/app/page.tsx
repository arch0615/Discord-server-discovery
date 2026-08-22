import { redirect } from "next/navigation";

/**
 * The application has no marketing surface — the root path sends an operator
 * straight to the dashboard. Authentication redirects are added in the
 * authentication phase.
 */
export default function RootPage(): never {
  redirect("/dashboard");
}
