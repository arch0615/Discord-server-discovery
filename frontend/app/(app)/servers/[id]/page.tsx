import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PageHeader } from "@/components/layout/page-header";
import { ServerDetail } from "@/components/servers/server-detail";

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
  const serverId = Number(id);

  // A non-numeric path is not a server that exists, so it is a 404 rather than
  // a request the API should be asked to reject.
  if (!Number.isInteger(serverId) || serverId <= 0) {
    notFound();
  }

  return (
    <div className="container-data">
      <PageHeader
        title="Community"
        description="Metadata, relevance, invites, sources, and review."
      />
      <ServerDetail serverId={serverId} />
    </div>
  );
}
