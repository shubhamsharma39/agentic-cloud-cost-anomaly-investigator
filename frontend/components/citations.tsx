import { offset } from "@/lib/format";
import type { TimelineEntry } from "@/lib/types";

/** The log entries behind a claim. Each one jumps to its place in the timeline. */
export function Citations({ ids, timeline }: { ids: string[]; timeline: TimelineEntry[] }) {
  const entries = new Map(timeline.map((entry) => [entry.event_id, entry]));
  const unique = [...new Set(ids)];
  if (!unique.length) return null;
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label="Evidence">
      {unique.map((id) => {
        const entry = entries.get(id);
        return (
          <li key={id}>
            {entry ? (
              <a href={`#${id}`} title={id} className="flex items-baseline gap-2 rounded-full bg-soft px-3 py-1.5 text-[14px] leading-tight font-[560] transition-colors hover:bg-[#e2e0e7]">
                {entry.title}
                <span className="label text-mut">{offset(entry.offset_ms)}</span>
              </a>
            ) : (
              <span className="label block rounded-full bg-soft px-3 py-2 text-mut">{id}</span>
            )}
          </li>
        );
      })}
    </ul>
  );
}
