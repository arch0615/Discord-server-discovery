import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Dashboard" };

export default function DashboardPage() {
  return (
    <>
      <PageHeader title="Dashboard" description="Overview of discovery activity, server totals, and source health." />
      <div className="placeholder">Metric cards, discovery activity chart, and source health arrive with the dashboard analytics phase.</div>
    </>
  );
}
