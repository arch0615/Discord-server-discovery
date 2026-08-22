import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Logs" };

export default function LogsPage() {
  return (
    <>
      <PageHeader title="Logs" description="Structured application, worker, and crawler activity." />
      <div className="placeholder">Log browsing arrives with the observability phase.</div>
    </>
  );
}
