import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Occupations" };

export default function OccupationsPage() {
  return (
    <div className="container-data">
      <PageHeader title="Occupations" description="Workforce occupations targeted by discovery." />
      <Placeholder>Occupation management arrives with the occupation phase.</Placeholder>
    </div>
  );
}
