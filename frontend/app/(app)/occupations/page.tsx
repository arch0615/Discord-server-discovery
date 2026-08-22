import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";
import { OccupationTable } from "@/components/occupations/occupation-table";

export const metadata: Metadata = { title: "Occupations" };

export default function OccupationsPage() {
  return (
    <div className="container-data">
      <PageHeader
        title="Occupations"
        description="Workforce occupations targeted by discovery."
      />
      <OccupationTable />
    </div>
  );
}
