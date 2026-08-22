import type { Metadata } from "next";

import { KeywordTable } from "@/components/keywords/keyword-table";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Keywords" };

export default function KeywordsPage() {
  return (
    <div className="container-data">
      <PageHeader
        title="Keywords"
        description="Search terms the discovery engine uses to find communities."
      />
      <KeywordTable />
    </div>
  );
}
