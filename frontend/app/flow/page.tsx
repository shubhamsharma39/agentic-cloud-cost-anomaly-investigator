import type { Metadata } from "next";

import { LiveScenarios } from "@/components/live-scenarios";
import { PageHeader } from "@/components/page-header";
import { PaymentFlow } from "@/components/payment-flow";
import { Section } from "@/components/section";
import { allow, get } from "@/lib/api";
import { count } from "@/lib/format";
import type { Flow, Incident } from "@/lib/types";

export const metadata: Metadata = { title: "Flow" };

export default async function FlowPage() {
  const { permissions } = await allow("view");
  const [flow, incidents] = await Promise.all([get<Flow>("/api/flow"), get<Incident[]>("/api/incidents")]);
  return (
    <div className="wrap pt-8 pb-24 sm:pt-12">
      <PageHeader title="Flow">
        <p>
          Every payment, from the merchant to settlement. The ones that fail pour out where they broke.
          {flow.total > flow.payments.length && ` Showing the newest ${flow.payments.length.toLocaleString("en-IN")} of ${count(flow.total, "payment")}.`}
        </p>
      </PageHeader>
      <PaymentFlow flow={flow} incidents={incidents} />
      {permissions.includes("manage") && (
        <Section title="Break something" note="Plays about 20 seconds of synthetic logs. Watch them arrive above.">
          <LiveScenarios showAt="flow-map" />
        </Section>
      )}
    </div>
  );
}
