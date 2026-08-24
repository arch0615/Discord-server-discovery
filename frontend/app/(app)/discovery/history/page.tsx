import type { Metadata } from "next";

import { JobHistory } from "@/components/discovery/job-history";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Discovery history" };

export default function DiscoveryHistoryPage() {
  return (
    <div className="container-data">
      <PageHeader
        title="Discovery history"
        description="Past runs and what each one produced."
      />
      <JobHistory />
    </div>
  );
}
