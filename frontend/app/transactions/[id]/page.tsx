import type { Metadata } from "next";
import Link from "next/link";

import { Pill, StatusPill, ToneIcon } from "@/components/badges";
import { CaseInvestigation } from "@/components/case-investigation";
import { EvidenceLanes } from "@/components/evidence-lanes";
import { PriorityReasons } from "@/components/priority";
import { ReviewForm } from "@/components/review-form";
import { TextLink } from "@/components/text-link";
import { allow, get } from "@/lib/api";
import {
  actionSentence, clock, count, dayAndTime, merchant, money, offset, stateTone, words, zoneLabel, type Tone,
} from "@/lib/format";
import type { CaseDetail, ReviewDecision, TimelineEntry } from "@/lib/types";

export async function generateMetadata({ params }: PageProps<"/transactions/[id]">): Promise<Metadata> {
  return { title: decodeURIComponent((await params).id) };
}

const REVIEW_LABELS: Record<ReviewDecision, string> = {
  ACKNOWLEDGED: "agreed",
  ESCALATED: "escalated",
  DISPUTED: "disagreed",
};

export default async function CasePage({ params }: PageProps<"/transactions/[id]">) {
  await allow("view");
  const { id } = await params;
  const detail = await get<CaseDetail>(`/api/transactions/${id}`);
  const { case: item, timeline, links, events, incident, investigations, reviews } = detail;
  const { snapshot, verdict, reconciliation } = item;
  const passed = verdict.checks.filter((check) => check.passed).length;
  const surrounding = timeline.filter((entry) => entry.context).length;

  return (
    <div className="wrap pt-8 pb-24 sm:pt-12">
      <header className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
        <div>
          <h1 className="display text-[clamp(38px,5.6vw,72px)] break-all">{item.case_id}</h1>
          <p className="mt-3 text-[17px] text-mut">
            {merchant(item.merchant_id)}, {dayAndTime(snapshot.first_event_at)} {zoneLabel}
            {item.batch_id && (
              <>
                , <TextLink href={`/transactions?batch=${item.batch_id}`}>{item.batch_id}</TextLink>
              </>
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
          <StatusPill status={item.status} />
          <span className="title text-[34px]">{money(snapshot.amount_minor, snapshot.currency)}</span>
          <a
            href={`/api/transactions/${encodeURIComponent(item.case_id)}/brief`}
            download
            className="grid h-11 place-items-center rounded-[14px] bg-white px-4 text-[15px] font-[620] transition-colors hover:bg-[#ebe5da]"
          >
            Download brief
          </a>
        </div>
      </header>

      <dl className="mt-8 grid grid-cols-2 gap-px overflow-hidden rounded-card bg-line sm:grid-cols-3 lg:grid-cols-6">
        <State system="Payment service" state={snapshot.payment_state} />
        <State system="Processor" state={snapshot.processor_state} />
        <State system="Database" state={snapshot.database_state} />
        <State system="Ledger" state={snapshot.ledger_state} />
        <State system="Settlement" state={snapshot.settlement_state} />
        <State system="Idempotency key" state={snapshot.idempotency_state} />
      </dl>

      <div className="mt-5 grid grid-cols-[minmax(0,1fr)] items-start gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="order-2 grid grid-cols-[minmax(0,1fr)] gap-5 lg:order-1">
          <CaseInvestigation caseId={item.case_id} latest={investigations[0] ?? null} timeline={timeline} />

          <section className="card p-6 sm:p-7">
            <h2 className="title mb-4 text-[27px]">Timeline</h2>
            <EvidenceLanes timeline={timeline} cited={investigations[0]?.root_cause.evidence_event_ids ?? []} />
            <ol className="mt-5 border-t border-line pt-6">
              {timeline.map((entry) => (
                <TimelineRow key={entry.event_id} entry={entry} />
              ))}
            </ol>
          </section>

          <section className="card p-6 sm:p-7">
            <h2 className="title text-[27px]">Records compared</h2>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-md text-left text-[15.5px]">
                <thead className="text-[14px] text-mut">
                  <tr>
                    <th className="pb-2 font-medium">System</th>
                    <th className="pb-2 font-medium">State</th>
                    <th className="pb-2 font-medium">Reference</th>
                    <th className="pb-2 text-right font-medium">Amount</th>
                  </tr>
                </thead>
                <tbody>
                  {reconciliation.records.map((record) => (
                    <tr key={record.system} className="border-t border-line">
                      <th className="py-3 font-[620]">{words(record.system)}</th>
                      <td className="py-3">
                        <Pill tone={stateTone(record.state)}>{words(record.state)}</Pill>
                      </td>
                      <td className="label py-3 text-[13px]">{record.reference ?? "None"}</td>
                      <td className="py-3 text-right tabular-nums">
                        {record.amount_minor === null ? "None" : money(record.amount_minor, snapshot.currency)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {reconciliation.discrepancies.length ? (
              <ul className="mt-4 space-y-2">
                {reconciliation.discrepancies.map((found) => (
                  <li key={found.code} className="flex gap-2.5 text-[15.5px] leading-snug text-critical">
                    <ToneIcon tone="critical" className="mt-0.5 size-4" />
                    {found.detail}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-4 text-[15.5px] text-mut">These records do not contradict each other.</p>
            )}
          </section>

          <section className="card p-6 sm:p-7">
            <h2 className="title text-[27px]">Evidence</h2>
            <p className="mt-2 max-w-[62ch] text-[15.5px] text-mut">
              {count(events.length - surrounding, "event")} joined into one payment by the identifiers they share
              {surrounding > 0 && `, plus ${count(surrounding, "infrastructure event")} from around the same time`}.
            </p>
            <ul className="mt-4 grid gap-x-8 gap-y-3 sm:grid-cols-2">
              {links.map((link) => (
                <li key={link.key + link.value} className="min-w-0">
                  <span className="block text-[14px] text-mut">
                    {words(link.key)}, {count(link.event_ids.length, "event")}
                  </span>
                  <span className="label block text-[13.5px] break-all">{link.value}</span>
                </li>
              ))}
            </ul>
            <details className="mt-5">
              <summary className="w-fit text-[15px] font-[600] text-mut hover:text-ink">Show the raw events</summary>
              <div className="mt-3 max-h-[420px] overflow-auto rounded-[16px] bg-soft p-4">
                <pre className="label text-[12px] leading-relaxed">
                  {events
                    .map((event) => JSON.stringify(Object.fromEntries(Object.entries(event).filter(([, value]) => value !== null && value !== ""))))
                    .join("\n")}
                </pre>
              </div>
            </details>
          </section>
        </div>

        <aside className="order-1 grid gap-5 lg:sticky lg:top-22 lg:order-2">
          <section className="ember rounded-card p-6 sm:p-7" aria-label="Safety verdict">
            <h2 className="title text-[33px]">{actionSentence(verdict.actions)}</h2>
            <p className="mt-3 text-[16.5px] leading-[1.42] text-white/90">{verdict.reason}</p>
            {incident && (
              <p className="mt-4 text-[15.5px] text-white/90">
                Part of{" "}
                <Link href={`/incidents/${incident.incident_id}`} className="font-[620] text-white underline underline-offset-4">
                  {incident.title.toLowerCase()}
                </Link>
                , with {count(incident.case_ids.length, "payment")}.
              </p>
            )}
            {item.suspected_duplicate_ids.length > 0 && (
              <p className="mt-4 text-[15.5px] text-white/90">
                Possible repeat of{" "}
                {item.suspected_duplicate_ids.map((other) => (
                  <Link key={other} href={`/transactions/${encodeURIComponent(other)}`} className="mr-1.5 font-[620] text-white underline underline-offset-4">
                    {other}
                  </Link>
                ))}
              </p>
            )}
          </section>

          <section className="card p-6">
            <h2 className="text-[19px] font-[660] tracking-[-0.03em]">
              {passed === verdict.checks.length ? "Safe to retry" : "Why a retry is blocked"}
            </h2>
            <p className="mt-1 text-[14.5px] text-mut">
              {passed} of {verdict.checks.length} checks passed. All must pass. Policy {verdict.policy_version}.
            </p>
            <ul className="mt-4 space-y-3">
              {verdict.checks.map((check) => (
                <li key={check.rule} className="grid grid-cols-[22px_minmax(0,1fr)] gap-2.5">
                  <span className={`mt-px grid size-[22px] place-items-center rounded-full ${check.passed ? "bg-good-tint text-good" : "bg-critical-tint text-critical"}`}>
                    <ToneIcon tone={check.passed ? "good" : "critical"} />
                    <span className="sr-only">{check.passed ? "Passed" : "Blocked"}</span>
                  </span>
                  <span>
                    <b className="block text-[15px] leading-snug font-[620]">{check.label}</b>
                    <span className="block text-[14px] leading-snug text-mut">{check.detail}</span>
                  </span>
                </li>
              ))}
            </ul>
          </section>

          {item.priority.factors.length > 0 && (
            <section className="card p-6">
              <h2 className="mb-3 text-[19px] font-[660] tracking-[-0.03em]">Why it is ranked here</h2>
              <PriorityReasons priority={item.priority} />
            </section>
          )}

          <section className="card p-6">
            <h2 className="mb-4 text-[19px] font-[660] tracking-[-0.03em]">Decision</h2>
            <ReviewForm caseId={item.case_id} />
            {reviews.length > 0 && (
              <ul className="mt-5 space-y-3 border-t border-line pt-4 text-[15px]">
                {reviews.map((review) => (
                  <li key={review.created_at}>
                    <b className="font-[620]">{review.reviewer}</b> {REVIEW_LABELS[review.decision]}, {dayAndTime(review.created_at)}
                    {review.note && <span className="block text-mut">{review.note}</span>}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}

const TONE_TEXT: Record<Tone, string> = {
  good: "text-good", warning: "text-warning", critical: "text-critical", neutral: "text-neutral",
};

function State({ system, state }: { system: string; state: string }) {
  const tone = stateTone(state);
  return (
    <div className="bg-white p-5">
      <dt className="text-[14px] text-mut">{system}</dt>
      <dd className={`mt-1.5 flex items-center gap-1.5 text-[16.5px] leading-tight font-[640] tracking-[-0.02em] ${TONE_TEXT[tone]}`}>
        <ToneIcon tone={tone} className="size-4" />
        {words(state)}
      </dd>
    </div>
  );
}

const DOTS: Record<TimelineEntry["tone"], string> = {
  good: "bg-good", warning: "bg-[#d98a00]", critical: "bg-hot", neutral: "bg-[#a29e97]",
};

/** Infrastructure events sit on the same line as the payment's own, in a hollow marker. */
function TimelineRow({ entry }: { entry: TimelineEntry }) {
  return (
    <li id={entry.event_id} className="timeline-row group grid grid-cols-[62px_14px_minmax(0,1fr)] gap-x-3 sm:grid-cols-[72px_14px_minmax(0,1fr)_auto]">
      <span className="label pt-1 text-right text-mut">{offset(entry.offset_ms)}</span>
      <span className="relative flex justify-center" aria-hidden>
        <span className="absolute inset-y-0 w-0.5 bg-line group-first:top-2.5 group-last:bottom-auto group-last:h-2.5" />
        <span className={`relative mt-1.5 size-3 rounded-full ring-4 ring-white ${entry.context ? "border-[3px] border-hot bg-white" : DOTS[entry.tone]}`} />
      </span>
      <span className="pb-5 group-last:pb-0">
        <b className="block text-[16px] leading-snug font-[620] tracking-[-0.015em]">{entry.title}</b>
        <span className="block text-[14.5px] leading-snug text-mut">
          {words(entry.service)}
          {entry.detail && `: ${entry.detail}`}
        </span>
      </span>
      <span className="label hidden pt-1 text-mut sm:block">{clock(entry.timestamp, true)}</span>
    </li>
  );
}
