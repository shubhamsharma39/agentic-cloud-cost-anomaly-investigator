import { PageHeader } from "@/components/page-header";
import { PrometheusLogs } from "@/components/prometheus-logs";
import { Section } from "@/components/section";
import { TextLink } from "@/components/text-link";
import { allow } from "@/lib/api";

export const metadata = { title: "Prometheus Logs" };

export default async function LogsPage() {
  await allow("view");
  return (
    <div className="wrap pt-8 pb-24 sm:pt-12">
      <PageHeader
        title="Metrics & logs"
        action={
          <TextLink href="/servers">View server specs</TextLink>
        }
      >
        Prometheus-style metric alerts, structured exporter logs and ready-to-copy PromQL queries across AWS, Azure and GCP.
      </PageHeader>

      <Section title="PromQL queries & live alert stream" note="Click Copy PromQL to use in Grafana or Prometheus">
        <PrometheusLogs />
      </Section>
    </div>
  );
}
