import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Keywords" };

export default function KeywordsPage() {
  return (
    <div className="container-data">
      <PageHeader title="Keywords" description="Search terms the discovery engine uses to find communities." />
      <Placeholder>Keyword management arrives with the keyword phase.</Placeholder>
    </div>
  );
}
