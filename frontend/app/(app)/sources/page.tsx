import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Sources" };

export default function SourcesPage() {
  return (
    <div className="container-data">
      <PageHeader title="Sources" description="External discovery sources and their current health." />
      <Placeholder>Source health reporting arrives with the source adapter phase.</Placeholder>
    </div>
  );
}
