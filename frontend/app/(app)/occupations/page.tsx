import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Occupations" };

export default function OccupationsPage() {
  return (
    <>
      <PageHeader title="Occupations" description="Workforce occupations targeted by discovery." />
      <div className="placeholder">Occupation management arrives with the occupation phase.</div>
    </>
  );
}
