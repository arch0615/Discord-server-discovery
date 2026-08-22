import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Keywords" };

export default function KeywordsPage() {
  return (
    <>
      <PageHeader title="Keywords" description="Search terms the discovery engine uses to find communities." />
      <div className="placeholder">Keyword management arrives with the keyword phase.</div>
    </>
  );
}
