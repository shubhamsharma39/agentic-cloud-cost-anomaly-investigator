"use client";

import { useState } from "react";

import { CLOUD_SERVERS, type CloudProvider, type ServerNode, cloudBadgeTone, pctTone, usd } from "@/lib/cloud-domain";
import type { Tone } from "@/lib/format";

import { Pill } from "./badges";

const BAR_COLORS: Record<Tone, string> = {
  good: "bg-good",
  warning: "bg-[#d97706]",
  critical: "bg-hot",
  neutral: "bg-neutral",
};

const FILTERS: ("ALL" | CloudProvider)[] = ["ALL", "AWS", "Azure", "GCP"];

function Meter({ label, value }: { label: string; value: number }) {
  const tone = pctTone(value);
  return (
    <div>
      <div className="flex items-baseline justify-between text-[13px]">
        <span className="text-mut">{label}</span>
        <span className="font-mono font-[600] tabular-nums">{value}%</span>
      </div>
      <div className="mt-1 h-2 overflow-hidden rounded-full bg-soft" aria-hidden>
        <div className={`h-full rounded-full ${BAR_COLORS[tone]}`} style={{ width: `${value}%` }} />
      </div>
    </div>
  );
}

export function ServerFleet({ compact = false }: { compact?: boolean }) {
  const [provider, setProvider] = useState<"ALL" | CloudProvider>("ALL");
  const [selected, setSelected] = useState<ServerNode | null>(compact ? null : (CLOUD_SERVERS[0] ?? null));

  const filtered = provider === "ALL" ? CLOUD_SERVERS : CLOUD_SERVERS.filter((s) => s.provider === provider);
  const items = compact ? filtered.slice(0, 4) : filtered;

  const totalVcpu = filtered.reduce((sum, s) => sum + s.vcpu, 0);
  const totalRam = filtered.reduce((sum, s) => sum + s.ramGb, 0);
  const totalMonthly = filtered.reduce((sum, s) => sum + s.monthlyEstUsd, 0);
  const avgCpu = Math.round(filtered.reduce((sum, s) => sum + s.cpuPct, 0) / Math.max(1, filtered.length));

  return (
    <div className="grid gap-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-wrap gap-2" role="tablist" aria-label="Filter servers by cloud provider">
          {FILTERS.map((item) => {
            const active = provider === item;
            return (
              <button
                key={item}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setProvider(item)}
                className={`h-9 rounded-full px-4 text-[14px] font-[620] transition-colors ${
                  active ? "bg-ink text-white" : "bg-white text-mut hover:text-ink"
                }`}
              >
                {item === "ALL" ? "All clouds" : item}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap gap-5 text-[14px] text-mut tabular-nums">
          <span>
            <b className="font-[640] text-ink">{totalVcpu}</b> vCPU
          </span>
          <span>
            <b className="font-[640] text-ink">{totalRam} GB</b> RAM
          </span>
          <span>
            Avg CPU <b className="font-[640] text-ink">{avgCpu}%</b>
          </span>
          <span>
            Est. <b className="font-[640] text-ink">{usd(totalMonthly)}/mo</b>
          </span>
        </div>
      </div>

      <div className="card overflow-hidden">
        <ul>
          {items.map((node) => {
            const isSelected = selected?.id === node.id;
            return (
              <li key={node.id} className="border-b border-line last:border-0">
                <button
                  type="button"
                  onClick={() => setSelected(isSelected ? null : node)}
                  className={`grid w-full grid-cols-1 items-center gap-4 px-5 py-4 text-left transition-colors sm:px-7 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1.2fr)_120px] ${
                    isSelected ? "bg-[#eef4fc]" : "hover:bg-[#f5f8fc]"
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <b className="text-[16.5px] font-[640] tracking-[-0.02em]">{node.name}</b>
                      <Pill tone={cloudBadgeTone(node.provider)}>{node.provider}</Pill>
                      <Pill tone={node.status === "healthy" ? "good" : node.status === "warning" ? "warning" : "critical"}>
                        {node.status === "healthy" ? "Healthy" : node.status === "warning" ? "Warning" : "Critical"}
                      </Pill>
                    </div>
                    <p className="mt-1 truncate font-mono text-[12.5px] text-mut">
                      {node.instanceType} · {node.region} · {node.env} · {node.id}
                    </p>
                  </div>

                  <div className="text-[14px]">
                    <p className="font-[620] text-ink">
                      {node.vcpu} vCPU · {node.ramGb} GB RAM · {node.diskGb} GB
                    </p>
                    <p className="mt-0.5 text-[13px] text-mut">
                      {node.os} · {node.diskType}
                    </p>
                  </div>

                  <div className="grid grid-cols-3 gap-3">
                    <Meter label="CPU" value={node.cpuPct} />
                    <Meter label="RAM" value={node.memPct} />
                    <Meter label="Disk" value={node.diskPct} />
                  </div>

                  <div className="text-left tabular-nums lg:text-right">
                    <p className="text-[16.5px] font-[640]">{usd(node.monthlyEstUsd)}/mo</p>
                    <p className="text-[13px] text-mut">${node.hourlyUsd.toFixed(2)}/hr</p>
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      </div>

      {!compact && selected && (
        <section className="rounded-card bg-char p-6 text-white sm:p-7" aria-label="Selected server Prometheus details">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <p className="label text-hot uppercase">Node exporter scrape target</p>
              <h3 className="title mt-1.5 text-[28px] text-white">{selected.name}</h3>
              <p className="mt-1 font-mono text-[13px] text-white/70">
                job=&quot;{selected.prometheusJob}&quot; · instance=&quot;{selected.id}&quot; · region=&quot;{selected.region}&quot;
              </p>
            </div>
            <div className="text-left font-mono text-[13px] text-white/80 lg:text-right">
              <p>Uptime: {selected.uptime}</p>
              <p>Load avg: {selected.loadAvg}</p>
              <p>Network: {selected.netMbps} Mbps</p>
            </div>
          </div>

          <p className="mt-4 max-w-[70ch] text-[15.5px] text-white/85">{selected.note}</p>

          <div className="mt-5 rounded-[16px] bg-white/8 p-4 font-mono text-[13px] leading-relaxed text-[#ffd7c2]">
            <p className="text-white/55"># PromQL check for this server</p>
            <p>
              100 - (avg(rate(node_cpu_seconds_total&#123;instance=&quot;{selected.id}&quot;,mode=&quot;idle&quot;&#125;[5m])) * 100)
            </p>
          </div>
        </section>
      )}
    </div>
  );
}
