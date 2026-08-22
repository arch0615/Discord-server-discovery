import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Queries" };

export default function QueriesPage() {
  return (
    <>
      <PageHeader title="Queries" description="Generated search queries and their measured performance." />
      <div className="placeholder">Query performance reporting arrives with the query generator phase.</div>
    </>
  );
}
