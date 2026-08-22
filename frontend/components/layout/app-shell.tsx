import { Sidebar } from "./sidebar";
import { Topbar } from "./topbar";

/**
 * Sidebar + header + content frame shared by every authenticated route.
 */
export function AppShell({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <div className="shell">
      <Sidebar />
      <div className="shell__main">
        <Topbar />
        <main className="shell__content">{children}</main>
      </div>
    </div>
  );
}
