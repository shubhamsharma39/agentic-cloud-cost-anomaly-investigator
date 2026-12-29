import Link from "next/link";

import { clock } from "@/lib/format";
import type { Batch } from "@/lib/types";

/** One bar per batch: the filled part is what still needs a decision. */
export function BatchHealth({ batches }: { batches: Batch[] }) {
  if (!batches.length) return <p className="card p-7 text-mut">No batches in this data.</p>;
  return (
    <ul>
      {batches.map((batch) => (
        <li key={batch.batch_id} className="border-b border-line last:border-0">
          <Link href={`/transactions?batch=${encodeURIComponent(batch.batch_id)}&order=priority`} className="group block py-3.5">
            <span className="flex items-baseline justify-between gap-4">
              <b className="text-[17px] leading-tight font-[630] tracking-[-0.022em] group-hover:underline">{batch.batch_id}</b>
              <span className={`text-[14.5px] font-[600] ${batch.attention ? "text-critical" : "text-good"}`}>
                {batch.attention ? `${batch.attention} of ${batch.total} to fix` : `All ${batch.total} fine`}
              </span>
            </span>
            <span className="mt-2 flex h-2 gap-0.5 overflow-hidden rounded-full" aria-hidden>
              {batch.attention > 0 && <span className="rounded-full bg-hot" style={{ flex: batch.attention }} />}
              {batch.total > batch.attention && <span className="rounded-full bg-[#d5d0c6]" style={{ flex: batch.total - batch.attention }} />}
            </span>
            <span className="mt-1.5 block text-[14.5px] text-mut">
              {clock(batch.started_at)}, {batch.outcome.charAt(0).toLowerCase() + batch.outcome.slice(1)}
              {batch.worker_crashed && ", worker crashed"}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
