import type { Metadata } from "next";
import Link from "next/link";

import { PageHeader } from "@/components/layout/page-header";
import { ServerTable } from "@/components/servers/server-table";
import { Button } from "@/components/ui/button";

export const metadata: Metadata = { title: "Servers" };

export default function ServersPage() {
  return (
    <div className="container-data">
      <PageHeader
        title="Servers"
        description="Every Discord community discovered across all sources."
        actions={
          // Export lives in the table's own toolbar rather than here: it needs
          // the filters and the row selection, and this is a server component.
          <Button size="sm" asChild>
            <Link href="/discovery">Discover servers</Link>
          </Button>
        }
      />
      <ServerTable />
    </div>
  );
}
