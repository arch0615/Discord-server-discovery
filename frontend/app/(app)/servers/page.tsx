import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Servers" };

export default function ServersPage() {
  return (
    <>
      <PageHeader title="Servers" description="Every Discord community discovered across all sources." />
      <div className="placeholder">The filterable server data table arrives with the data-table phase.</div>
    </>
  );
}
