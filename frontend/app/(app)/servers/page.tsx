import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Servers" };

export default function ServersPage() {
  return (
    <div className="container-data">
      <PageHeader title="Servers" description="Every Discord community discovered across all sources." />
      <Placeholder>The filterable server data table arrives with the data-table phase.</Placeholder>
    </div>
  );
}
