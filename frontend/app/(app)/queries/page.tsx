import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Queries" };

export default function QueriesPage() {
  return (
    <div className="container-data">
      <PageHeader title="Queries" description="Generated search queries and their measured performance." />
      <Placeholder>Query performance reporting arrives with the query generator phase.</Placeholder>
    </div>
  );
}
