import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Discovery" };

export default function DiscoveryPage() {
  return (
    <div className="container-form">
      <PageHeader title="Discovery" description="Configure a target and launch a discovery job." />
      <Placeholder>Discovery configuration and live job progress arrive with the discovery dashboard phase.</Placeholder>
    </div>
  );
}
