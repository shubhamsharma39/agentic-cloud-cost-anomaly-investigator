import Link from "next/link";

import { cloudBadgeTone, cloudForCase } from "@/lib/cloud-domain";
import { actionSentence, dayAndTime, money } from "@/lib/format";
import type { CaseSummary } from "@/lib/types";

import { Pill, StatusPill } from "./badges";
import { PriorityMark } from "./priority";

export function PaymentTable({ items }: { items: CaseSummary[] }) {
  return (
    <div className="card overflow-hidden">
      <ul>
        {items.map((item) => {
          const cloud = cloudForCase(item.case_id);
          return (
            <li key={item.case_id} className="border-b border-line last:border-0">
              <Link
                href={`/transactions/${encodeURIComponent(item.case_id)}`}
                className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 gap-y-1.5 px-5 py-4 transition-colors hover:bg-[#f5f8fc] sm:px-7 md:grid-cols-[92px_minmax(0,1.25fr)_minmax(0,0.75fr)_175px_minmax(0,1.45fr)]"
              >
                <span className="order-2 md:order-none">{item.needs_attention && <PriorityMark level={item.priority.level} />}</span>
                <span className="min-w-0">
                  <span className="flex flex-wrap items-center gap-2">
                    <b className="text-[17px] leading-tight font-[640] tracking-[-0.02em]">{item.case_id}</b>
                    <Pill tone={cloudBadgeTone(cloud.provider)}>{cloud.provider}</Pill>
                  </span>
                  <span className="mt-1 block truncate text-[14px] text-mut">
                    {cloud.service} · <span className="font-mono text-[12.5px]">{cloud.region}</span> · {dayAndTime(item.first_event_at)}
                  </span>
                </span>
                <span className="order-3 text-[17px] font-[560] tracking-[-0.015em] tabular-nums md:order-none md:text-right">
                  {money(item.amount_minor, item.currency)}
                </span>
                <span className="order-4 md:order-none">
                  <StatusPill status={item.status} />
                </span>
                <span className="order-5 col-span-2 min-w-0 md:order-none md:col-span-1">
                  <b className="block text-[15.5px] leading-tight font-[620]">{actionSentence(item.actions)}</b>
                  <span className="mt-0.5 line-clamp-2 block text-[14.5px] leading-snug text-mut">{item.reason}</span>
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
