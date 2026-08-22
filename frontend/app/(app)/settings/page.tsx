import type { Metadata } from "next";

import { PageHeader } from "@/components/layout/page-header";

export const metadata: Metadata = { title: "Settings" };

export default function SettingsPage() {
  return (
    <>
      <PageHeader title="Settings" description="Application, provider, worker, and security configuration." />
      <div className="placeholder">Settings sections arrive with the phases that introduce their configuration.</div>
    </>
  );
}
