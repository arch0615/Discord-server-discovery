import { Sidebar } from "./sidebar";
import { Topbar } from "./topbar";

/**
 * Sidebar + header + content frame shared by every authenticated route.
 *
 * The content column is `min-w-0` so wide data tables scroll inside their own
 * container instead of forcing the page body to scroll horizontally.
 */
export function AppShell({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <div className="flex min-h-screen">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <main className="flex-1 p-(--content-padding)">{children}</main>
      </div>
    </div>
  );
}
