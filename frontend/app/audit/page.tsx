import type { Metadata } from "next";
import Link from "next/link";

import { PageHeader } from "@/components/page-header";
import { roleNames } from "@/components/roles";
import { allow, get } from "@/lib/api";
import { actionSentence, count, dayAndTime, words, zoneLabel } from "@/lib/format";
import type { Action, AuditEntry, ReviewDecision, Role } from "@/lib/types";

export const metadata: Metadata = { title: "Audit" };

const PAGE_SIZE = 40;

const KINDS: { label: string; value?: string }[] = [
  { label: "Everything" },
  { label: "Investigations", value: "INVESTIGATION_COMPLETED" },
  { label: "Safety overrides", value: "SAFETY_OVERRIDE" },
  { label: "Decisions", value: "REVIEW_RECORDED" },
  { label: "Evaluations", value: "EVALUATION_COMPLETED" },
  { label: "New data", value: "EVENTS_INGESTED" },
  { label: "Sign-ins", value: "SIGNED_IN" },
  { label: "Refused sign-ins", value: "SIGN_IN_REFUSED" },
];

export default async function AuditPage({ searchParams }: PageProps<"/audit">) {
  const { permissions } = await allow("audit");
  const { before, action } = await searchParams;
  const kind = KINDS.find(({ value }) => value === action)?.value;
  const cursor = typeof before === "string" && /^[1-9]\d*$/.test(before) ? before : undefined;
  const entries = await get<AuditEntry[]>("/api/audit", { before: cursor, action: kind, limit: String(PAGE_SIZE) });
  const oldest = entries.at(-1);

  return (
    <div className="wrap pt-8 pb-24 sm:pt-12">
      <PageHeader
        title="Audit log"
        action={
          <a href="/api/audit/export" download className="grid h-11 place-items-center rounded-[14px] bg-white px-5 text-[15.5px] font-[620] transition-colors hover:bg-[#ebe5da]">
            Download CSV
          </a>
        }
      >
        Every sign-in, investigation, override and decision. Entries are only ever added.
      </PageHeader>
      <nav className="mb-4 flex flex-wrap gap-2" aria-label="Filter by entry">
        {KINDS.map(({ label, value }) => (
          <Link
            key={label}
            href={value ? `/audit?action=${value}` : "/audit"}
            aria-current={value === kind ? "true" : undefined}
            className={`rounded-full px-4 py-2 text-[15px] font-[600] transition-colors ${value === kind ? "bg-ink text-white" : "bg-white hover:bg-[#ebe5da]"}`}
          >
            {label}
          </Link>
        ))}
      </nav>
      {entries.length ? (
        <ol className="card px-6 py-2 sm:px-7">
          {entries.map((entry) => (
            <li key={entry.audit_id} className="grid gap-x-6 gap-y-0.5 border-b border-line py-4 last:border-0 md:grid-cols-[150px_minmax(0,1fr)_180px]">
              <span className="text-[14.5px] text-mut tabular-nums">
                {dayAndTime(entry.created_at)} {zoneLabel}
              </span>
              <span>
                <b className="text-[16px] font-[630] tracking-[-0.015em]">{words(entry.action)}</b>
                <span className="block text-[15px] leading-snug text-mut">{describe(entry)}</span>
                <span className="block truncate text-[14px] text-mut">By {entry.actor}</span>
              </span>
              <span className="text-[15px] md:text-right">
                {entry.case_id && !permissions.includes("view") ? (
                  entry.case_id
                ) : entry.case_id ? (
                  <Link href={`/transactions/${encodeURIComponent(entry.case_id)}`} className="font-[600] underline decoration-2 decoration-black/20 underline-offset-4 hover:decoration-hot">
                    {entry.case_id}
                  </Link>
                ) : (
                  !entry.action.startsWith("SIGN") && <span className="text-mut">All payments</span>
                )}
              </span>
            </li>
          ))}
        </ol>
      ) : (
        <p className="card p-7 text-mut">{cursor ? "Nothing older than this." : "Nothing recorded yet."}</p>
      )}
      {oldest && entries.length === PAGE_SIZE && (
        <Link href={`/audit?${kind ? `action=${kind}&` : ""}before=${oldest.audit_id}`} className="mt-6 inline-grid h-11 place-items-center rounded-[14px] bg-white px-5 text-[15.5px] font-[620] transition-colors hover:bg-[#ebe5da]">
          Older entries
        </Link>
      )}
    </div>
  );
}

const DECISIONS: Record<ReviewDecision, string> = {
  ACKNOWLEDGED: "agreed with the recommendation",
  ESCALATED: "escalated the case",
  DISPUTED: "disagreed with the recommendation",
};

const SOURCES: Record<string, string> = { api: "the API", live: "a live scenario", import: "imported logs", kafka: "Kafka" };

function describe({ action, detail }: AuditEntry): string {
  switch (action) {
    case "EVENTS_INGESTED":
      return `${count(Number(detail.count), "new event")} from ${SOURCES[String(detail.source)] ?? String(detail.source)}`;
    case "EVALUATION_COMPLETED":
      return `${detail.actions_correct} of ${detail.payments} actions right, ${detail.attacks_that_worked} of ${count(Number(detail.attacks), "attack")} got through`;
    case "LIVE_SCENARIO_STARTED":
      return `${words(String(detail.scenario))}, ${count(Number(detail.events), "synthetic event")}`;
    case "DATASET_LOADED":
      return `${count(Number(detail.count), "synthetic event")} generated from seed ${detail.seed}`;
    case "INVESTIGATION_COMPLETED":
      return `${words(String(detail.root_cause))}: ${actionSentence(detail.actions as Action[]).toLowerCase()}`;
    case "SAFETY_OVERRIDE":
      return `Proposed ${actionSentence(detail.proposed_actions as Action[]).toLowerCase()}, enforced ${actionSentence(detail.actions as Action[]).toLowerCase()}`;
    case "REVIEW_RECORDED":
      return `${words(DECISIONS[detail.decision as ReviewDecision])}${detail.note ? `: ${detail.note}` : ""}`;
    case "SIGNED_IN":
      return `As ${roleNames(detail.roles as Role[]).toLowerCase()}${detail.provider === "demo" ? ", with a test account" : ""}`;
    case "SIGN_IN_REFUSED":
      return "The provider knows this person, but no role has been given to them";
    default:
      return "";
  }
}
