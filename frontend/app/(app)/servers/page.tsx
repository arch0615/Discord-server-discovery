import type { Metadata } from "next";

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
          <>
            <Button variant="secondary" size="sm">
              Export
            </Button>
            <Button size="sm">Discover servers</Button>
          </>
        }
      />
      <ServerTable />
    </div>
  );
}
