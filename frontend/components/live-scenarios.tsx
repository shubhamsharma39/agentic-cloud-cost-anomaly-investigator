"use client";

import Link from "next/link";
import { useState } from "react";

import type { LiveScenario } from "@/lib/types";

import { useLive } from "./live";

const SCENARIOS: { id: LiveScenario; title: string; detail: string }[] = [
  { id: "gateway_outage", title: "Gateway outage", detail: "8 payments never reach the processor" },
  { id: "database_exhaustion", title: "Database out of connections", detail: "8 payments are charged but not recorded" },
  { id: "duplicate_charge", title: "Duplicate charge", detail: "3 retries charge the customer again" },
];

/** Starts a short incident that arrives in real time. `showAt` is the element to scroll to, where it can be watched. */
export function LiveScenarios({ showAt }: { showAt?: string }) {
  const { run, play } = useLive();
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const running = run?.state === "running";
  const current = SCENARIOS.find(({ id }) => id === run?.scenario);

  return (
    <div className="card p-6 sm:p-7">
      <ul className="grid gap-2.5 md:grid-cols-3">
        {SCENARIOS.map(({ id, title, detail }) => (
          <li key={id}>
            <button
              type="button"
              disabled={running || starting}
              onClick={async () => {
                setStarting(true);
                const problem = await play(id);
                setError(problem);
                if (!problem && showAt) document.getElementById(showAt)?.scrollIntoView();
                setStarting(false);
              }}
              className="flex h-full w-full items-center gap-3.5 rounded-[18px] bg-soft p-4 text-left transition-colors enabled:hover:bg-[#e6e4ea] disabled:opacity-55"
            >
              <span className="grid size-10 shrink-0 place-items-center rounded-full bg-ink text-white" aria-hidden>
                <svg viewBox="0 0 16 16" className="ml-0.5 size-4" fill="currentColor">
                  <path d="M4 2.5v11l9-5.5z" />
                </svg>
              </span>
              <span>
                <b className="block text-[16px] leading-tight font-[640] tracking-[-0.02em]">{title}</b>
                <span className="mt-0.5 block text-[14.5px] leading-snug text-mut">{detail}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
      <div role="status" className="text-[15px]">
        {error && <p className="mt-4 text-critical">{error}</p>}
        {run && current && !error && (
          <div className="mt-5">
            <div className="flex flex-wrap items-baseline justify-between gap-x-5 gap-y-1">
              <p>
                <b className="font-[640]">{current.title}</b>
                {running && ` is happening now. ${run.sent} of ${run.total} log events have arrived.`}
                {run.state === "finished" && ` has finished. All ${run.total} log events arrived.`}
                {run.state === "failed" && " stopped early. Check the API log."}
              </p>
              {run.sent > 0 && (
                <span className="flex flex-wrap gap-x-4 gap-y-1">
                  {run.payment_ids.slice(0, 3).map((id) => (
                    <Link key={id} href={`/transactions/${id}`} className="font-[600] underline decoration-2 decoration-black/20 underline-offset-4 hover:decoration-hot">
                      {id}
                    </Link>
                  ))}
                </span>
              )}
            </div>
            <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-[#ececef]" aria-hidden>
              <span className="block h-full rounded-full bg-hot transition-[width] duration-500" style={{ width: `${(run.sent / run.total) * 100}%` }} />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
