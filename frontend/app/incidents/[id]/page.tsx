import type { Metadata } from "next";
import Link from "next/link";

import { PaymentTable } from "@/components/payment-table";
import { Section } from "@/components/section";
import { allow, get } from "@/lib/api";
import { filterHref, groupFilters } from "@/lib/filters";
import { actionSentence, amounts, clock, count, dayAndTime, duration, words, zoneLabel } from "@/lib/format";
import type { IncidentDetail } from "@/lib/types";

export const metadata: Metadata = { title: "Incident" };

const SHOWN = 10;

export default async function IncidentPage({ params }: PageProps<"/incidents/[id]">) {
  const { id } = await params;
  await allow("view");
  const { incident, evidence, action_groups: groups, cases } = await get<IncidentDetail>(`/api/incidents/${id}`);

  return (
    <div className="wrap pt-6 pb-24 sm:pt-8">
      <header className="ember rounded-[34px] p-7 sm:p-10">
        <p className="label text-white/80">{incident.incident_id}</p>
        <h1 className="display mt-14 max-w-[14ch] text-[clamp(40px,6.4vw,84px)]">{incident.title}</h1>
        <p className="mt-6 max-w-[56ch] text-[18px] leading-[1.42] text-white/90">
          {count(incident.case_ids.length, "payment")} worth {amounts(incident.amounts_minor)} failed on {incident.resource}. It started at{" "}
          {dayAndTime(incident.started_at)} {zoneLabel}
          {incident.ended_at ? ` and lasted ${duration(incident.started_at, incident.ended_at)}.` : " and has not recovered."}
        </p>
      </header>

      <Section title="What to do" note="Fix the shared cause first, then work through these">
        <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {groups.map((group) => (
            <li key={group.actions.join()}>
              <Link
                href={filterHref({ incident: incident.incident_id, ...groupFilters(group.actions) })}
                className="card block h-full p-6 transition duration-300 hover:-translate-y-1"
              >
                <span className="title block text-[46px]">{group.count}</span>
                <span className="mt-2 block text-[18px] font-[640] tracking-[-0.02em]">{actionSentence(group.actions)}</span>
                <span className="mt-0.5 block text-[15px] text-mut">{amounts(group.amounts_minor)}</span>
              </Link>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Evidence" note={`First ${count(evidence.length, "event")}`}>
        <ol className="card max-h-[380px] overflow-auto px-6 py-3 sm:px-7">
          {evidence.map((event) => (
            <li key={event.event_id} className="grid gap-x-6 border-b border-line py-3 last:border-0 sm:grid-cols-[84px_220px_minmax(0,1fr)]">
              <span className="label pt-0.5 text-mut">{clock(event.timestamp, true)}</span>
              <b className="text-[15.5px] font-[620]">{words(event.event_type)}</b>
              <span className="text-[15px] text-mut">{event.message}</span>
            </li>
          ))}
        </ol>
      </Section>

      <Section
        title="Payments affected"
        note={
          cases.length > SHOWN && (
            <Link href={filterHref({ incident: incident.incident_id })} className="font-[600] text-ink underline decoration-2 decoration-black/20 underline-offset-4 hover:decoration-hot">
              See all {cases.length}
            </Link>
          )
        }
      >
        {cases.length ? <PaymentTable items={cases.slice(0, SHOWN)} /> : <p className="card p-7 text-mut">No payments were affected.</p>}
      </Section>
    </div>
  );
}
