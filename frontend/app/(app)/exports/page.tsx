import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Exports" };

export default function ExportsPage() {
  return (
    <>
      <PageHeader title="Exports" description="Generated CSV and JSON extracts of discovered servers." />
      <div className="placeholder">Export generation arrives with the export phase.</div>
    </>
  );
}
