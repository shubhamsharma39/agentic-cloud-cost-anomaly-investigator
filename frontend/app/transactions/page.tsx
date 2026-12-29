import type { Metadata } from "next";
import Link from "next/link";

import { Filters } from "@/components/filters";
import { PageHeader } from "@/components/page-header";
import { PaymentTable } from "@/components/payment-table";
import { TextLink } from "@/components/text-link";
import { allow, get } from "@/lib/api";
import { filterHref, parseFilters } from "@/lib/filters";
import { count, words } from "@/lib/format";
import type { CasePage } from "@/lib/types";

export const metadata: Metadata = { title: "Anomalies" };

const PAGE_SIZE = 25;

export default async function PaymentsPage({ searchParams }: PageProps<"/transactions">) {
  await allow("view");
  const params = await searchParams;
  const values = parseFilters(params);
  const page = Math.max(1, Number.parseInt(String(params.page ?? "1"), 10) || 1);

  const result = await get<CasePage>("/api/transactions", {
    needs_attention: values.view && String(values.view === "attention"),
    action: values.action,
    status: values.status,
    incident_id: values.incident,
    batch_id: values.batch,
    cause: values.cause,
    priority: values.priority,
    order: values.order,
    q: values.q,
    limit: String(PAGE_SIZE),
    offset: String((page - 1) * PAGE_SIZE),
  });
  const pages = Math.max(1, Math.ceil(result.total / PAGE_SIZE));
  const scope = values.batch ?? values.incident;

  return (
    <div className="wrap pt-8 pb-24 sm:pt-12">
      <PageHeader title="Anomalies">
        <p role="status">
          {count(result.total, "cloud cost & usage anomaly")}
          {scope && ` in ${scope}`}
          {values.cause && `, cause: ${words(values.cause).toLowerCase()}`}
          {Object.values(values).some(Boolean) && (
            <>
              . <TextLink href="/transactions">Clear filters</TextLink>
            </>
          )}
        </p>
      </PageHeader>
      <Filters key={values.q} values={values} />
      <div className="mt-5">
        {result.items.length ? (
          <PaymentTable items={result.items} />
        ) : (
          <p className="card p-7 text-mut">No payments match. Remove a filter or check the ID.</p>
        )}
      </div>
      {pages > 1 && (
        <nav className="mt-6 flex items-center justify-between text-[15.5px]" aria-label="Pages">
          <PageLink href={filterHref({ ...values, page: String(page - 1) })} enabled={page > 1}>
            Previous
          </PageLink>
          <span className="text-mut tabular-nums">
            Page {page} of {pages}
          </span>
          <PageLink href={filterHref({ ...values, page: String(page + 1) })} enabled={page < pages}>
            Next
          </PageLink>
        </nav>
      )}
    </div>
  );
}

function PageLink({ href, enabled, children }: { href: string; enabled: boolean; children: React.ReactNode }) {
  const style = "grid h-11 min-w-24 place-items-center rounded-[14px] px-4 font-[620]";
  return enabled ? (
    <Link href={href} className={`${style} bg-white transition-colors hover:bg-[#ebe5da]`}>
      {children}
    </Link>
  ) : (
    <span className={`${style} text-mut/60`} aria-disabled>
      {children}
    </span>
  );
}
