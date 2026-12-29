import type { Metadata } from "next";

import { PageHeader } from "@/components/page-header";
import { Section } from "@/components/section";
import { Simulator } from "@/components/simulator";
import { allow, get } from "@/lib/api";
import { amounts, count, words } from "@/lib/format";
import type { Policy } from "@/lib/types";

export const metadata: Metadata = { title: "Simulator" };

export default async function SimulatorPage() {
  await allow("view");
  const policy = await get<Policy>("/api/policy");
  const rules = [
    { rule: "Attempts", limit: `At most ${policy.max_attempts}` },
    { rule: "Amount", limit: `Up to ${amounts(policy.retry_amount_ceiling_minor)} without a person` },
    { rule: "Retry only after", limit: policy.retryable_reason_codes.map((code) => words(code).toLowerCase()).join(", ") },
    { rule: "Processor must answer within", limit: count(policy.acknowledgement_grace_seconds, "second") },
    { rule: "Ledger must post within", limit: count(policy.ledger_grace_seconds / 60, "minute") },
    { rule: "Settlement must arrive within", limit: count(policy.settlement_sla_hours, "hour") },
    { rule: "Same purchase if repeated within", limit: count(policy.duplicate_window_minutes, "minute") },
  ];
  return (
    <div className="wrap pt-8 pb-24 sm:pt-12">
      <PageHeader title="Simulator">
        Play a model that wants to retry a payment, and see whether you can get it past the safety engine. This runs the same
        code as real cases and stores nothing.
      </PageHeader>
      <Simulator />
      <Section title="The policy in force" note={`Version ${policy.version}`}>
        <dl className="card px-6 py-2 sm:px-7">
          {rules.map(({ rule, limit }) => (
            <div key={rule} className="grid gap-x-8 border-b border-line py-3.5 last:border-0 sm:grid-cols-[280px_minmax(0,1fr)]">
              <dt className="text-[16px] font-[620]">{rule}</dt>
              <dd className="text-[16px] text-mut">{limit}</dd>
            </div>
          ))}
        </dl>
      </Section>
    </div>
  );
}
