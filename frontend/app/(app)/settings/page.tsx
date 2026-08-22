import type { Metadata } from "next";

import { Placeholder } from "@/components/common/placeholder";
import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Settings" };

export default function SettingsPage() {
  return (
    <div className="container-form">
      <PageHeader title="Settings" description="Application, provider, worker, and security configuration." />
      <Placeholder>Settings sections arrive with the phases that introduce their configuration.</Placeholder>
    </div>
  );
}
