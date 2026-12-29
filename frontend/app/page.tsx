import { redirect } from "next/navigation";

import { BatchHealth } from "@/components/batch-health";
import { CloudSpendCards } from "@/components/cloud-spend-cards";
import { Clusters } from "@/components/clusters";
import { Counters } from "@/components/counters";
import { Hero } from "@/components/hero";
import { LiveScenarios } from "@/components/live-scenarios";
import { LoadDataset } from "@/components/load-dataset";
import { PaymentFlow } from "@/components/payment-flow";
import { PaymentTable } from "@/components/payment-table";
import { PrometheusLogs } from "@/components/prometheus-logs";
import { Section } from "@/components/section";
import { ServerFleet } from "@/components/server-fleet";
import { TextLink } from "@/components/text-link";
import { VolumeChart } from "@/components/volume-chart";
import { allow, currentUser, get } from "@/lib/api";
import { count, zoneLabel } from "@/lib/format";
import type { CasePage, Flow, Overview } from "@/lib/types";

/** Representative spike case present in each seeded dataset. */
const EXAMPLES = ["TXN-500000", "TXN-1001"];

export default async function OverviewPage() {
  if ((await currentUser())?.permissions.join() === "audit") redirect("/audit");
  const { permissions } = await allow("view");
  const canManage = permissions.includes("manage");
  const [overview, flow, urgent, ...examples] = await Promise.all([
    get<Overview>("/api/overview"),
    get<Flow>("/api/flow"),
    get<CasePage>("/api/transactions", { needs_attention: "true", order: "priority", limit: "6" }),
    ...EXAMPLES.map((q) => get<CasePage>("/api/transactions", { q, limit: "1" })),
  ]);
  const exampleId = EXAMPLES.find((_, index) => examples[index]?.total) ?? null;
  const hours = (overview.volume.length * overview.bucket_minutes) / 60;

  return (
    <>
      <Hero overview={overview} exampleId={exampleId} canInvestigate={permissions.includes("decide")} />
      <div className="wrap pt-10 pb-24">
        <Counters counters={overview.counters} />

        <Section title="Cloud billing & budget" note="AWS, Azure and GCP monthly burn vs budget">
          <CloudSpendCards />
        </Section>

        <Section title="Server CPU & monitoring" note={<TextLink href="/servers">See all servers &amp; specs</TextLink>}>
          <ServerFleet compact />
        </Section>

        <Section title="Prometheus-style logs" note={<TextLink href="/logs">Open PromQL explorer</TextLink>}>
          <PrometheusLogs compact />
        </Section>

        <Section title="Where the cloud spend goes" note={<TextLink href="/flow">Replay the day</TextLink>}>
          <PaymentFlow flow={flow} incidents={overview.incidents} compact />
        </Section>

        <Section
          title="Anomalies to check first"
          note={<TextLink href="/transactions?view=attention&order=priority">See all {overview.attention_count}</TextLink>}
        >
          {urgent.items.length ? (
            <PaymentTable items={urgent.items} />
          ) : (
            <p className="card p-7 text-mut">No active anomalies. Every cloud service is inside its budget threshold.</p>
          )}
        </Section>

        <Section title="What is spiking" note="Shared infrastructure incidents first, then single-node anomalies">
          <Clusters incidents={overview.incidents} clusters={overview.clusters} />
        </Section>

        <div className="grid gap-x-10 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
          <Section title="Usage & spike volume" note={`${hours} hours to the latest event, ${zoneLabel}`}>
            <div className="card p-6 sm:p-7">
              <VolumeChart buckets={overview.volume} minutes={overview.bucket_minutes} />
            </div>
          </Section>
          <Section title="Billing sync batches">
            <BatchHealth batches={overview.batches} />
          </Section>
        </div>

        {canManage && (
          <Section title="Simulate a live outage" note="Streams ~20 seconds of synthetic cloud & billing events">
            <LiveScenarios />
          </Section>
        )}

        <footer className="mt-20 flex flex-wrap items-center justify-between gap-4 border-t border-line pt-6 text-[15px] text-mut">
          <p>
            {count(overview.event_count, "synthetic observability event")}. Read-only mode: no cloud resource is modified.{" "}
            {canManage && <TextLink href="/import">Import logs</TextLink>}
          </p>
          {canManage && <LoadDataset />}
        </footer>
      </div>
    </>
  );
}
