import type { Metadata } from "next";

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

export default async function ServerDetailPage({ params }: ServerDetailPageProps) {
  const { id } = await params;

  return (
    <>
      <PageHeader
        title={`Server ${id}`}
        description="Community metadata, relevance, invites, sources, and classification history."
      />
      <div className="placeholder">
        The server detail view arrives with the server dashboard phase.
      </div>
    </>
  );
}
