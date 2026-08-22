import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";

interface DiscoveryJobPageProps {
  readonly params: Promise<{ jobId: string }>;
}

export async function generateMetadata({
  params,
}: DiscoveryJobPageProps): Promise<Metadata> {
  const { jobId } = await params;
  return { title: `Discovery #${jobId}` };
}

export default async function DiscoveryJobPage({ params }: DiscoveryJobPageProps) {
  const { jobId } = await params;

  return (
    <>
      <PageHeader
        title={`Discovery #${jobId}`}
        description="Live pipeline progress for this discovery job."
      />
      <div className="placeholder">
        Job monitoring arrives with the discovery dashboard phase.
      </div>
    </>
  );
}
