import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";
import { SourceHealthPanel } from "@/components/sources/source-health";

export const metadata: Metadata = { title: "Sources" };

export default function SourcesPage() {
  return (
    <div className="container-data">
      <PageHeader
        title="Sources"
        description="External discovery sources and their current health."
      />
      <SourceHealthPanel />
    </div>
  );
}
