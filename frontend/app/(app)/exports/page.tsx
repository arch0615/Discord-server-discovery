import type { Metadata } from "next";

import { ExportBuilder } from "@/components/exports/export-builder";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Exports" };

export default function ExportsPage() {
  return (
    <div className="container-data">
      <PageHeader
        title="Exports"
        description="Build a CSV or JSON extract of discovered communities."
      />
      <ExportBuilder />
    </div>
  );
}
