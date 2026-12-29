import Link from "next/link";

import { actionSentence, amounts, count, words } from "@/lib/format";
import type { FailureCluster, Incident } from "@/lib/types";

import { IncidentCard } from "./incident-card";

/** Shared failures as large cards, single failures as a list, so the two are never confused. */
export function Clusters({ incidents, clusters }: { incidents: Incident[]; clusters: FailureCluster[] }) {
  const ordered = incidents.toSorted((a, b) => b.case_ids.length - a.case_ids.length);
  // Wide cards take up the slack, so three columns always end flush.
  const wide = (3 - (ordered.length % 3)) % 3;
  const single = clusters.filter((cluster) => cluster.incident_id === null);
  return (
    <>
      {ordered.length ? (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {ordered.map((incident, index) => (
            <IncidentCard key={incident.incident_id} incident={incident} large={(wide > 0 && index === 0) || (wide > 1 && index === ordered.length - 1)} />
          ))}
        </div>
      ) : (
        <p className="card p-7 text-mut">No shared failures. Every problem payment failed for its own reason.</p>
      )}
      {single.length > 0 && (
        <div className="card mt-4 px-6 pt-6 pb-2 sm:px-7">
          <h3 className="text-[21px] font-[650] tracking-[-0.03em]">Failed on their own</h3>
          <p className="mt-1 text-[15.5px] text-mut">Nothing else broke at the same time, so each of these needs its own fix.</p>
          <ul className="mt-3">
            {single.map((cluster) => (
              <li key={cluster.cause} className="border-t border-line">
                <Link
                  href={`/transactions?view=attention&order=priority&cause=${cluster.cause}`}
                  className="group grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-6 gap-y-0.5 py-3.5 md:grid-cols-[minmax(0,1.2fr)_120px_minmax(0,1fr)_minmax(0,1fr)]"
                >
                  <b className="text-[16.5px] font-[630] tracking-[-0.018em] group-hover:underline">{words(cluster.cause)}</b>
                  <span className="text-[15.5px] tabular-nums">{count(cluster.count, "payment")}</span>
                  <span className="text-[15.5px] text-mut tabular-nums">{amounts(cluster.amounts_minor)}</span>
                  <span className="text-right text-[15.5px] text-mut md:text-left">{actionSentence(cluster.actions)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}
