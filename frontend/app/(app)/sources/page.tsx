import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Sources" };

export default function SourcesPage() {
  return (
    <>
      <PageHeader title="Sources" description="External discovery sources and their current health." />
      <div className="placeholder">Source health reporting arrives with the source adapter phase.</div>
    </>
  );
}
