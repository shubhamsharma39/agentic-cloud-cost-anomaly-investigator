import { PageHeader } from "@/components/page-header";
import { Section } from "@/components/section";
import { ServerFleet } from "@/components/server-fleet";
import { TextLink } from "@/components/text-link";
import { allow } from "@/lib/api";

export const metadata = { title: "Servers" };

export default async function ServersPage() {
  await allow("view");
  return (
    <div className="wrap pt-8 pb-24 sm:pt-12">
      <PageHeader
        title="Servers"
        action={
          <TextLink href="/logs">Open Prometheus logs</TextLink>
        }
      >
        CPU, memory, disk configuration and live utilization across AWS, Azure and GCP nodes. Select any server to inspect its
        Prometheus scrape target, load average and PromQL check.
      </PageHeader>

      <Section title="Fleet configuration & monitoring" note="Filter by cloud provider or click a node for details">
        <ServerFleet />
      </Section>
    </div>
  );
}
