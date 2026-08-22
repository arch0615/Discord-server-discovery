import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Logs" };

export default function LogsPage() {
  return (
    <div className="container-data">
      <PageHeader title="Logs" description="Structured application, worker, and crawler activity." />
      <Placeholder>Log browsing arrives with the observability phase.</Placeholder>
    </div>
  );
}
