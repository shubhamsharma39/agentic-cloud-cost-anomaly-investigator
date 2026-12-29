"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { FILTER_ACTIONS, FILTER_PRIORITIES, FILTER_STATUSES, filterHref, type FilterValues } from "@/lib/filters";
import { actionLabel, priorityLabel, statusLabel } from "@/lib/format";

export function Filters({ values }: { values: FilterValues }) {
  const router = useRouter();
  const [query, setQuery] = useState(values.q ?? "");
  const [pending, startTransition] = useTransition();
  const go = (change: FilterValues) =>
    startTransition(() => router.push(filterHref({ ...values, q: query.trim() || undefined, ...change }), { scroll: false }));

  const field = "h-13 rounded-[16px] bg-white text-[15.5px] font-medium";
  return (
    <form
      className="grid grid-cols-2 gap-2.5 md:grid-cols-5"
      aria-busy={pending}
      onSubmit={(event) => {
        event.preventDefault();
        go({});
      }}
    >
      <div className="col-span-full flex gap-2.5">
        <label className="min-w-0 flex-1">
          <span className="sr-only">Search by transaction, idempotency key, processor reference or merchant</span>
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Transaction, key, reference or merchant"
            maxLength={128}
            className={`${field} w-full px-5 placeholder:text-mut`}
          />
        </label>
        <button className="h-13 rounded-[16px] bg-ink px-6 text-[15.5px] font-[640] text-white transition-colors hover:bg-black">
          {pending ? "Searching…" : "Search"}
        </button>
      </div>
      <Select label="Show" value={values.view ?? ""} onChange={(view) => go({ view })} className={field}>
        <option value="">All payments</option>
        <option value="attention">Needs a decision</option>
        <option value="settled">No action needed</option>
      </Select>
      <Select label="Action" value={values.action ?? ""} onChange={(action) => go({ action })} className={field}>
        <option value="">Any action</option>
        {FILTER_ACTIONS.map((action) => (
          <option key={action} value={action}>
            {actionLabel(action)}
          </option>
        ))}
      </Select>
      <Select label="Status" value={values.status ?? ""} onChange={(status) => go({ status })} className={field}>
        <option value="">Any status</option>
        {FILTER_STATUSES.map((status) => (
          <option key={status} value={status}>
            {statusLabel(status)}
          </option>
        ))}
      </Select>
      <Select label="Priority" value={values.priority ?? ""} onChange={(priority) => go({ priority })} className={field}>
        <option value="">Any priority</option>
        {FILTER_PRIORITIES.map((level) => (
          <option key={level} value={level}>
            {priorityLabel(level)} priority
          </option>
        ))}
      </Select>
      <Select label="Order" value={values.order ?? "newest"} onChange={(order) => go({ order })} className={field}>
        <option value="priority">Most urgent first</option>
        <option value="newest">Newest first</option>
        <option value="amount">Largest first</option>
      </Select>
    </form>
  );
}

function Select({
  label, value, onChange, className, children,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  className: string;
  children: React.ReactNode;
}) {
  return (
    <label>
      <span className="sr-only">{label}</span>
      <select value={value} onChange={(event) => onChange(event.target.value)} className={`${className} w-full cursor-pointer border-r-14 border-transparent pl-4`}>
        {children}
      </select>
    </label>
  );
}
