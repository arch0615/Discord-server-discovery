import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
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
    <div className="container-data">
      <PageHeader
        title={`Discovery #${jobId}`}
        description="Live pipeline progress for this discovery job."
      />
      <Placeholder className="h-40">Job status and counters</Placeholder>
      <Placeholder className="mt-4 h-32">
        Pipeline: queries to results to pages to invites to unique servers to relevant
      </Placeholder>
    </div>
  );
}
