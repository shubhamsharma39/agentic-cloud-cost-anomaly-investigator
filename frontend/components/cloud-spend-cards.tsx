import Link from "next/link";

import { CLOUD_SPEND_BREAKDOWN, cloudBadgeTone, usd } from "@/lib/cloud-domain";

import { Pill } from "./badges";

export function CloudSpendCards() {
  return (
    <div className="grid gap-4 md:grid-cols-3">
      {CLOUD_SPEND_BREAKDOWN.map((cloud) => {
        const pct = Math.round((cloud.currentSpendUsd / cloud.monthlyBudgetUsd) * 100);
        const over = cloud.currentSpendUsd > cloud.monthlyBudgetUsd;
        return (
          <Link
            key={cloud.provider}
            href="/servers"
            className="card group flex flex-col justify-between p-6 transition-transform duration-200 hover:-translate-y-0.5 sm:p-7"
          >
            <div>
              <div className="flex items-center justify-between gap-3">
                <Pill tone={cloudBadgeTone(cloud.provider)}>{cloud.provider}</Pill>
                <span className="label text-mut">{cloud.account}</span>
              </div>
              <div className="mt-5 flex items-baseline justify-between gap-3">
                <span className="title text-[36px] tabular-nums">{usd(cloud.currentSpendUsd)}</span>
                <span className={`text-[14px] font-[640] tabular-nums ${over ? "text-critical" : "text-good"}`}>
                  {pct}% of budget
                </span>
              </div>
              <p className="mt-1 text-[14px] text-mut">
                Budget {usd(cloud.monthlyBudgetUsd)} · Forecast {usd(cloud.forecastUsd)}
              </p>
              <div className="mt-4 h-2.5 overflow-hidden rounded-full bg-soft" aria-hidden>
                <div
                  className={`h-full rounded-full ${over ? "bg-hot" : "bg-good"}`}
                  style={{ width: `${Math.min(100, pct)}%` }}
                />
              </div>
            </div>

            <div className="mt-5 border-t border-line pt-4 text-[14px]">
              <div className="flex justify-between gap-3 text-mut">
                <span>
                  <b className="font-[640] text-ink">{cloud.anomalyCount}</b> active anomalies
                </span>
                <span>
                  <b className="font-[640] text-ink">{cloud.idleResources}</b> idle resources
                </span>
              </div>
              <p className="mt-2 line-clamp-2 text-[13.5px] leading-snug text-mut">{cloud.topDriver}</p>
            </div>
          </Link>
        );
      })}
    </div>
  );
}
