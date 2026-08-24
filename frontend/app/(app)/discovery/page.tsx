import type { Metadata } from "next";
import Link from "next/link";

import { DiscoveryForm } from "@/components/discovery/discovery-form";
import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";

export const metadata: Metadata = { title: "Discovery" };

export default function DiscoveryPage() {
  return (
    <div className="container-data">
      <PageHeader
        title="New discovery"
        description="Configure a target and launch a run."
        actions={
          <Button variant="secondary" size="sm" asChild>
            <Link href="/discovery/history">Job history</Link>
          </Button>
        }
      />
      <DiscoveryForm />
    </div>
  );
}
