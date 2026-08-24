import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { JobProgress } from "@/components/discovery/job-progress";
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
  const id = Number(jobId);

  if (!Number.isInteger(id) || id <= 0) {
    notFound();
  }

  return (
    <div className="container-data">
      <PageHeader
        title="Discovery job"
        description="Live progress through the pipeline."
      />
      <JobProgress jobId={id} />
    </div>
  );
}
