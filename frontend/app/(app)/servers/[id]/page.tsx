import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
import { PageHeader } from "@/components/layout/page-header";

interface ServerDetailPageProps {
  readonly params: Promise<{ id: string }>;
}

export async function generateMetadata({
  params,
}: ServerDetailPageProps): Promise<Metadata> {
  const { id } = await params;
  return { title: `Server ${id}` };
}

/**
 * Server detail layout (design architecture.txt section 23): a wide primary
 * column for community information beside a narrow relevance column, with
 * invite, source, and classification panels beneath.
 */
export default async function ServerDetailPage({ params }: ServerDetailPageProps) {
  const { id } = await params;

  return (
    <div className="container-data">
      <PageHeader
        title={`Server ${id}`}
        description="Community metadata, relevance, invites, sources, and classification history."
      />

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Placeholder className="h-64 xl:col-span-2">Server Information</Placeholder>
        <Placeholder className="h-64">Relevance</Placeholder>
      </div>

      <Placeholder className="mt-4 h-40">Invite Information</Placeholder>

      <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Placeholder className="h-56">Discovery Sources</Placeholder>
        <Placeholder className="h-56">Classification History</Placeholder>
      </div>
    </div>
  );
}
