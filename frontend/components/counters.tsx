import Link from "next/link";

import type { Overview } from "@/lib/types";

/** The four headline totals a DevOps / FinOps engineer checks first. */
export function Counters({ counters }: { counters: Overview["counters"] }) {
  const tiles = [
    { label: "Billing & usage events", value: counters.total, href: "/transactions" },
    { label: "Cost anomalies", value: counters.exceptions, href: "/transactions?view=attention&order=priority" },
    { label: "Need inspection", value: counters.needs_verification, href: "/transactions?view=attention&action=HOLD_FOR_VERIFICATION" },
    { label: "Within budget", value: counters.reconciled, href: "/transactions?view=settled&status=COMPLETED" },
  ];
  return (
    <ul className="grid grid-cols-2 gap-px overflow-hidden rounded-card bg-line lg:grid-cols-4">
      {tiles.map(({ label, value, href }) => (
        <li key={label}>
          <Link href={href} className="block h-full bg-white px-6 py-6 transition-colors hover:bg-[#f5f8fc] sm:px-7">
            <span className="title block text-[46px] sm:text-[54px]">{value.toLocaleString("en-IN")}</span>
            <span className="mt-1.5 block text-[16px] text-mut">{label}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
