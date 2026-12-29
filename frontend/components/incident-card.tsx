import Link from "next/link";

import { amounts, clock, count, duration } from "@/lib/format";
import type { Incident } from "@/lib/types";

const MAX_DOTS = 120;

/** Each dot is one affected payment, so the size of an incident is visible before it is read. */
export function IncidentCard({ incident, large }: { incident: Incident; large: boolean }) {
  const open = incident.ended_at === null;
  return (
    <Link
      href={`/incidents/${incident.incident_id}`}
      className={`ember group relative flex min-h-[310px] flex-col justify-between overflow-hidden rounded-card p-6 transition duration-300 hover:-translate-y-1.5 hover:shadow-[0_26px_44px_-22px_rgb(20_10_30/0.55)] sm:p-7 ${
        large ? "md:col-span-2" : ""
      }`}
    >
      <span className="flex items-start justify-between gap-4">
        <span className={`flex flex-wrap gap-[7px] ${large ? "max-w-[420px]" : "max-w-[190px]"}`} aria-hidden>
          {incident.case_ids.slice(0, MAX_DOTS).map((id, index) => (
            <span
              key={id}
              className="size-[13px] rounded-full bg-[#ff8a4c] transition-transform duration-300 ease-snap group-hover:scale-115"
              style={{ opacity: 0.55 + ((index * 37) % 46) / 100, transitionDelay: `${index * 6}ms` }}
            />
          ))}
        </span>
        <span className="flex h-9 shrink-0 items-center gap-2 rounded-full bg-black/35 px-3.5 text-[14.5px] font-[640] backdrop-blur-md">
          {open && <span className="pulse size-2 rounded-full bg-hot" aria-hidden />}
          {open ? "Open" : "Resolved"}
        </span>
      </span>
      <span>
        <span className={`title block text-balance ${large ? "text-[34px] sm:text-[44px]" : "text-[27px]"}`}>{incident.title}</span>
        <span className="mt-2.5 block text-[16px] leading-[1.35] text-white/85">
          {count(incident.case_ids.length, "payment")}, {amounts(incident.amounts_minor)}
        </span>
        <span className="label mt-3 block text-white/75">
          {incident.resource}, {clock(incident.started_at)}
          {incident.ended_at ? ` for ${duration(incident.started_at, incident.ended_at)}` : " and still down"}
        </span>
      </span>
    </Link>
  );
}
