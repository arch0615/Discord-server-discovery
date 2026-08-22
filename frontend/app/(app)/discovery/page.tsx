import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Discovery" };

export default function DiscoveryPage() {
  return (
    <>
      <PageHeader title="Discovery" description="Configure a target and launch a discovery job." />
      <div className="placeholder">Discovery configuration and live job progress arrive with the discovery dashboard phase.</div>
    </>
  );
}
