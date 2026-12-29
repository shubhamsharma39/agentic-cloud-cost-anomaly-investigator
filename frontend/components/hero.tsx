import Link from "next/link";

import { CLOUD_SERVERS, CLOUD_SPEND_BREAKDOWN, usd } from "@/lib/cloud-domain";
import { actionLabel, count, mainAction } from "@/lib/format";
import type { Action, Overview } from "@/lib/types";

import { Ember } from "./ember";
import { InvestigationCard } from "./investigation-card";

const TILES: Action[] = ["RECONCILE", "RETRY", "HOLD_FOR_VERIFICATION", "ESCALATE"];

export function Hero({ overview, exampleId, canInvestigate }: { overview: Overview; exampleId: string | null; canInvestigate: boolean }) {
  const byAction = new Map<Action, number>();
  for (const group of overview.action_groups) {
    const action = mainAction(group.actions);
    byAction.set(action, (byAction.get(action) ?? 0) + group.count);
  }
  const totalSpend = CLOUD_SPEND_BREAKDOWN.reduce((sum, item) => sum + item.currentSpendUsd, 0);
  const totalBudget = CLOUD_SPEND_BREAKDOWN.reduce((sum, item) => sum + item.monthlyBudgetUsd, 0);
  const hotServers = CLOUD_SERVERS.filter((s) => s.status !== "healthy").length;

  return (
    <section className="ember relative isolate overflow-hidden">
      <Ember className="absolute inset-0 -z-10 size-full" />
      <div className="wrap grid min-h-svh items-center gap-10 pt-24 pb-12 lg:grid-cols-[minmax(0,1fr)_460px] lg:gap-14">
        <div>
          <p className="label mb-5 inline-flex items-center gap-2 rounded-full bg-white/10 px-3.5 py-1.5 text-white/90 uppercase inset-ring inset-ring-white/15">
            <span className="pulse size-2 rounded-full bg-hot" aria-hidden />
            AWS · Azure · GCP · Prometheus
          </p>
          <h1 className="font-[680]" style={{ "--h": "clamp(36px, 5vw, 68px)" } as React.CSSProperties}>
            <span className="block leading-[1.02] tracking-[-0.048em]" style={{ fontSize: "var(--h)" }}>
              Cloud Cost{" "}
            </span>
            <span
              className="mt-[0.06em] -ml-[0.04em] block leading-[0.82] tracking-[-0.055em] text-hot"
              style={{ fontSize: "calc(var(--h) * 2.15)" }}
            >
              ANOMALY
            </span>
            <span className="mt-[0.14em] block text-white/92 leading-none tracking-[-0.045em]" style={{ fontSize: "calc(var(--h) * 0.72)" }}>
              Investigator
            </span>
          </h1>
          <p className="mt-8 max-w-[34ch] text-[18.5px] leading-[1.45] tracking-[-0.015em] text-white/80 sm:max-w-[46ch]">
            <b className="font-[640] text-white">
              {overview.attention_count.toLocaleString("en-IN")} of {count(overview.case_count, "usage event")} need a FinOps decision.
            </b>
            <br />
            Current multi-cloud spend is <b className="font-[640] text-white">{usd(totalSpend)}</b> vs {usd(totalBudget)} budget, with{" "}
            {hotServers} servers needing CPU/RAM attention. Every recommendation is backed by Prometheus logs and safety checks.
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            <Link
              href="/servers"
              className="inline-flex h-12 items-center rounded-full bg-white px-5 text-[15px] font-[640] text-ink transition-transform hover:-translate-y-0.5"
            >
              View server CPU & monitoring
            </Link>
            <Link
              href="/logs"
              className="inline-flex h-12 items-center rounded-full bg-white/12 px-5 text-[15px] font-[620] text-white inset-ring inset-ring-white/20 transition-colors hover:bg-white/20"
            >
              Open Prometheus logs
            </Link>
          </div>
        </div>

        <div className="grid gap-3.5">
          <div className="rounded-[26px] bg-[#0f2947]/60 p-3 inset-ring inset-ring-white/15 backdrop-blur-xl backdrop-saturate-150">
            <p className="label flex items-center gap-2.5 px-2 pt-1 pb-3 uppercase">
              <span className="pulse size-2 rounded-full bg-hot" aria-hidden />
              Recommended actions
            </p>
            <ul className="grid grid-cols-4 gap-2">
              {TILES.map((action) => (
                <li key={action}>
                  <Link
                    href={`/transactions?action=${action}&view=attention`}
                    className="group block text-center"
                    aria-label={`${actionLabel(action)}: ${count(byAction.get(action) ?? 0, "anomaly")}`}
                  >
                    <span className="grid h-16 place-items-center rounded-[18px] bg-white text-[32px] leading-none font-[640] tracking-[-0.04em] text-ink transition-transform duration-300 ease-snap group-hover:-translate-y-1">
                      {byAction.get(action) ?? 0}
                    </span>
                    <span className="label mt-2 block text-[11px]">{actionLabel(action).split(" ")[0]}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
          {canInvestigate && <InvestigationCard exampleId={exampleId} />}
          <p className="label px-2 text-white/75">Read-only observability & FinOps mode. No cloud resource is modified automatically.</p>
        </div>
      </div>
    </section>
  );
}
