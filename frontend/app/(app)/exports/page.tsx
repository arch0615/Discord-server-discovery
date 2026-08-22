import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Exports" };

export default function ExportsPage() {
  return (
    <div className="container-data">
      <PageHeader title="Exports" description="Generated CSV and JSON extracts of discovered servers." />
      <Placeholder>Export generation arrives with the export phase.</Placeholder>
    </div>
  );
}
