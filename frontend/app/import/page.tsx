import type { Metadata } from "next";

import { ImportLogs } from "@/components/import-logs";
import { PageHeader } from "@/components/page-header";
import { Section } from "@/components/section";
import { allow } from "@/lib/api";

export const metadata: Metadata = { title: "Import logs" };

const SOURCES = [
  { name: "Payment and retry", fields: "transaction_id, trace_id, attempt, timestamp, status" },
  { name: "Processor gateway", fields: "transaction_id, processor_reference, status, timestamp" },
  { name: "Batch and database", fields: "batch_id, transaction_id, job_status, database_status" },
  { name: "Ledger and settlement", fields: "transaction_id, ledger_status, settlement_status" },
  { name: "Safety policy", fields: "transaction_id, idempotency_key, retry_limit, retry_allowed" },
];

export default async function ImportPage() {
  await allow("manage");
  return (
    <div className="wrap pt-8 pb-24 sm:pt-12">
      <PageHeader title="Import logs">
        Bring raw records from any of the five log sources. You see every payment and verdict before anything is stored.
      </PageHeader>
      <ImportLogs />
      <Section title="What it reads">
        <dl className="card px-6 py-2 sm:px-7">
          {SOURCES.map(({ name, fields }) => (
            <div key={name} className="grid gap-x-8 gap-y-1 border-b border-line py-3.5 last:border-0 sm:grid-cols-[240px_minmax(0,1fr)]">
              <dt className="text-[16px] font-[620]">{name}</dt>
              <dd className="label pt-1 text-[13.5px] leading-normal text-mut">{fields}</dd>
            </div>
          ))}
        </dl>
      </Section>
    </div>
  );
}
