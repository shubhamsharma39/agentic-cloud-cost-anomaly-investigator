import type { Metadata } from "next";

import { Clusters } from "@/components/clusters";
import { PageHeader } from "@/components/page-header";
import { allow, get } from "@/lib/api";
import { count } from "@/lib/format";
import type { Overview } from "@/lib/types";

export const metadata: Metadata = { title: "Incidents" };

export default async function IncidentsPage() {
  await allow("view");
  const { incidents, clusters, attention_count: total } = await get<Overview>("/api/overview");
  const shared = clusters.filter((cluster) => cluster.incident_id).reduce((sum, cluster) => sum + cluster.count, 0);
  const open = incidents.filter((incident) => incident.ended_at === null).length;
  return (
    <div className="wrap pt-8 pb-24 sm:pt-12">
      <PageHeader title="Incidents">
        {shared} of {total} problem payments trace back to {count(incidents.length, "shared incident")}
        {open > 0 && `, ${open} still open`}. The other {total - shared} failed on their own.
      </PageHeader>
      <Clusters incidents={incidents} clusters={clusters} />
    </div>
  );
}
