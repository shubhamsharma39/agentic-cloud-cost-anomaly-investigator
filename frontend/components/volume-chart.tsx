"use client";

import { useState } from "react";

import { clock, count, zoneLabel } from "@/lib/format";
import type { VolumeBucket } from "@/lib/types";

const HEIGHT = 300;

/** Payments started per interval. Orange is what still needs a decision; grey is everything else. */
export function VolumeChart({ buckets, minutes }: { buckets: VolumeBucket[]; minutes: number }) {
  const [active, setActive] = useState<number | null>(null);
  const top = niceCeiling(Math.max(1, ...buckets.map((b) => b.healthy + b.attention)));
  const scale = (value: number) => (value / top) * HEIGHT;
  const shown = active === null ? null : buckets[active];

  return (
    <figure>
      <figcaption className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[14.5px] text-mut">
        <span className="flex items-center gap-2">
          <i className="size-3 rounded-[3px] bg-hot" /> Needs a decision
        </span>
        <span className="flex items-center gap-2">
          <i className="size-3 rounded-[3px] bg-[#8f8a82]" /> No action needed
        </span>
      </figcaption>

      <div className="relative mt-6 ml-7" style={{ height: HEIGHT }} onMouseLeave={() => setActive(null)}>
        {[0, 0.5, 1].map((part) => (
          <span key={part} className="absolute inset-x-0 border-t border-[#ebe7df]" style={{ bottom: part * HEIGHT }}>
            <span className="absolute -left-7 -translate-y-1/2 text-[12.5px] text-mut tabular-nums">{top * part}</span>
          </span>
        ))}
        <div className="absolute inset-0 flex">
          {buckets.map((bucket, index) => (
            <button
              key={bucket.start}
              type="button"
              onMouseEnter={() => setActive(index)}
              onFocus={() => setActive(index)}
              onBlur={() => setActive(null)}
              aria-label={`${clock(bucket.start)}: ${bucket.attention} need a decision, ${bucket.healthy} need no action`}
              className={`flex h-full flex-1 cursor-default flex-col items-center justify-end gap-0.5 rounded-md ${active === index ? "bg-black/4" : ""}`}
            >
              {bucket.attention > 0 && (
                <span className="w-[62%] max-w-6 rounded-t-[4px] bg-hot" style={{ height: scale(bucket.attention) }} />
              )}
              {bucket.healthy > 0 && (
                <span
                  className={`w-[62%] max-w-6 bg-[#8f8a82] ${bucket.attention ? "" : "rounded-t-[4px]"}`}
                  style={{ height: scale(bucket.healthy) }}
                />
              )}
            </button>
          ))}
        </div>
        {shown && active !== null && (
          <div
            className="pointer-events-none absolute -top-3 z-10 w-44 -translate-x-1/2 -translate-y-full rounded-2xl bg-ink p-3.5 text-[13.5px] leading-snug text-white"
            style={{ left: `clamp(60px, ${((active + 0.5) / buckets.length) * 100}%, calc(100% - 88px))` }}
          >
            <b className="font-[640]">
              {clock(shown.start)} {zoneLabel}
            </b>
            <br />
            {shown.attention} need a decision
            <br />
            {shown.healthy} need no action
          </div>
        )}
      </div>
      <div className="mt-2 ml-7 flex text-[12.5px] text-mut tabular-nums" aria-hidden>
        {buckets.map((bucket, index) => (
          <span key={bucket.start} className="flex-1 text-center whitespace-nowrap">
            <span className={index % 6 === 0 ? "" : index % 3 === 0 ? "hidden md:inline" : "hidden"}>{clock(bucket.start)}</span>
          </span>
        ))}
      </div>

      <details className="mt-5 text-[14.5px]">
        <summary className="w-fit font-[600] text-mut hover:text-ink">Show as a table</summary>
        <div className="mt-3 max-h-64 overflow-auto">
          <table className="w-full max-w-md text-left tabular-nums">
            <caption className="sr-only">Payments started every {count(minutes, "minute")}</caption>
            <thead className="text-mut">
              <tr>
                <th className="py-1.5 font-medium">Start ({zoneLabel})</th>
                <th className="py-1.5 text-right font-medium">Needs a decision</th>
                <th className="py-1.5 text-right font-medium">No action</th>
              </tr>
            </thead>
            <tbody>
              {buckets.map((bucket) => (
                <tr key={bucket.start} className="border-t border-line">
                  <td className="py-1.5">{clock(bucket.start)}</td>
                  <td className="py-1.5 text-right">{bucket.attention}</td>
                  <td className="py-1.5 text-right">{bucket.healthy}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}

/** Rounds up to an even number with one leading digit, so the halfway gridline is whole. */
function niceCeiling(value: number): number {
  const unit = 10 ** Math.floor(Math.log10(value));
  return Math.max(2, [1, 2, 4, 6, 8, 10].map((step) => step * unit).find((step) => step >= value) ?? value);
}
