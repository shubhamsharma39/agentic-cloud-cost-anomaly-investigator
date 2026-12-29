"use client";

import { useState } from "react";

import { clock, offset, words, zoneLabel } from "@/lib/format";
import type { TimelineEntry } from "@/lib/types";

const ROW = 46;
const ORDER = [
  "payment-service", "retry-service", "batch-processor", "safety-policy", "processor-gateway", "database", "ledger", "settlement",
];
/** Failures are diamonds, so they stand out without relying on colour. */
const FILL: Record<TimelineEntry["tone"], string> = {
  good: "rounded-full bg-good", warning: "rounded-full bg-[#d98a00]", critical: "rotate-45 rounded-[3px] bg-hot", neutral: "rounded-full bg-[#a29e97]",
};

/** One row per service and one column per event, so the hand-over that went wrong can be seen at a glance. */
export function EvidenceLanes({ timeline, cited }: { timeline: TimelineEntry[]; cited: string[] }) {
  const [active, setActive] = useState<number | null>(null);
  const lanes = [...new Set(timeline.map((entry) => entry.service))].sort((a, b) => rank(a) - rank(b));
  const evidence = new Set(cited);
  const x = (index: number) => ((index + 0.5) / timeline.length) * 100;
  const y = (service: string) => (lanes.indexOf(service) + 0.5) * ROW;
  const path = timeline.flatMap((entry, index) => (entry.context ? [] : [`${x(index)},${y(entry.service)}`])).join(" ");
  const shown = active === null ? null : timeline[active];

  return (
    <figure>
      <div className="overflow-x-auto pt-1 pb-2">
        <div className="grid grid-cols-[112px_minmax(0,1fr)] sm:grid-cols-[136px_minmax(0,1fr)]" style={{ minWidth: 136 + timeline.length * 34 }}>
          <div aria-hidden>
            {lanes.map((lane) => (
              <span key={lane} className="flex items-center text-[14.5px] font-[560]" style={{ height: ROW }}>
                {words(lane)}
              </span>
            ))}
          </div>
          <div className="relative" style={{ height: lanes.length * ROW }} onMouseLeave={() => setActive(null)}>
            {lanes.map((lane, index) => (
              <span key={lane} className="absolute inset-x-0 border-t border-[#ebe7df]" style={{ top: (index + 0.5) * ROW }} aria-hidden />
            ))}
            <svg viewBox={`0 0 100 ${lanes.length * ROW}`} preserveAspectRatio="none" className="absolute inset-0 size-full" aria-hidden>
              <polyline points={path} fill="none" stroke="#1b1a1d" strokeOpacity="0.32" strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
            </svg>
            {timeline.map((entry, index) => (
              <a
                key={entry.event_id}
                href={`#${entry.event_id}`}
                aria-label={`${words(entry.service)}, ${offset(entry.offset_ms)}: ${entry.title}${evidence.has(entry.event_id) ? ", cited as evidence" : ""}`}
                onMouseEnter={() => setActive(index)}
                onFocus={() => setActive(index)}
                onBlur={() => setActive(null)}
                className="absolute grid size-8 -translate-1/2 place-items-center rounded-full"
                style={{ left: `${x(index)}%`, top: y(entry.service) }}
              >
                <span
                  className={`block size-3.5 outline-2 outline-white ${entry.context ? "rounded-full border-[3px] border-hot bg-white" : FILL[entry.tone]} ${
                    evidence.has(entry.event_id) ? "ring-[3px] ring-ink ring-offset-[3px] ring-offset-white outline-0" : ""
                  }`}
                />
              </a>
            ))}
          </div>
        </div>
      </div>
      <figcaption className="mt-2 min-h-11 text-[14.5px] leading-snug text-mut" aria-hidden={shown ? undefined : true}>
        {shown ? (
          <>
            <b className="font-[620] text-ink">{shown.title}</b>, {offset(shown.offset_ms)}, {clock(shown.timestamp, true)} {zoneLabel}
            {shown.detail && <span className="block">{shown.detail}</span>}
          </>
        ) : (
          <span className="flex flex-wrap gap-x-5 gap-y-1">
            <Key className={FILL.good}>Went well</Key>
            <Key className={FILL.warning}>Warning</Key>
            <Key className={FILL.critical}>Failed</Key>
            <Key className="rounded-full border-[3px] border-hot bg-white">Shared infrastructure</Key>
            {evidence.size > 0 && <Key className="mx-1 rounded-full bg-[#a29e97] ring-2 ring-ink ring-offset-2">Cited as evidence</Key>}
            <span>In order, not to scale</span>
          </span>
        )}
      </figcaption>
    </figure>
  );
}

function Key({ className, children }: { className: string; children: React.ReactNode }) {
  return (
    <span className="flex items-center gap-2">
      <i className={`size-3 ${className}`} />
      {children}
    </span>
  );
}

function rank(service: string): number {
  const position = ORDER.indexOf(service);
  return position < 0 ? ORDER.length : position;
}
