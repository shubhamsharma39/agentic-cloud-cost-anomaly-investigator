"use client";

import { useState } from "react";

import { PROMETHEUS_LOGS, PROMQL_PRESETS, type CloudProvider } from "@/lib/cloud-domain";
import type { Tone } from "@/lib/format";

import { Pill } from "./badges";

const LEVEL_STYLES: Record<"INFO" | "WARN" | "ERROR", string> = {
  INFO: "bg-good/20 text-[#7be3a2]",
  WARN: "bg-[#d97706]/25 text-[#ffd27d]",
  ERROR: "bg-hot/25 text-[#ffb299]",
};

const LEVEL_FILTERS: ("ALL" | "ERROR" | "WARN" | "INFO")[] = ["ALL", "ERROR", "WARN", "INFO"];
const CLOUD_FILTERS: ("ALL" | CloudProvider)[] = ["ALL", "AWS", "Azure", "GCP"];

export function PrometheusLogs({ compact = false }: { compact?: boolean }) {
  const [level, setLevel] = useState<"ALL" | "ERROR" | "WARN" | "INFO">("ALL");
  const [cloud, setCloud] = useState<"ALL" | CloudProvider>("ALL");
  const [query, setQuery] = useState("");
  const [copied, setCopied] = useState<string | null>(null);

  const filtered = PROMETHEUS_LOGS.filter((log) => {
    if (level !== "ALL" && log.level !== level) return false;
    if (cloud !== "ALL" && log.provider !== cloud) return false;
    if (query.trim()) {
      const hay = `${log.service} ${log.job} ${log.instance} ${log.metric} ${log.message} ${log.region}`.toLowerCase();
      if (!hay.includes(query.trim().toLowerCase())) return false;
    }
    return true;
  });

  const rows = compact ? filtered.slice(0, 5) : filtered;

  async function copyPromql(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(text);
      setTimeout(() => setCopied(null), 1500);
    } catch {
      setCopied(null);
    }
  }

  return (
    <div className="grid gap-6">
      {!compact && (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {PROMQL_PRESETS.map((preset) => (
            <div key={preset.title} className="card flex flex-col justify-between p-5">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <Pill tone={preset.tone as Tone}>{preset.provider === "ALL" ? "Multi-cloud" : preset.provider}</Pill>
                  <span className="font-mono text-[15px] font-[640] tabular-nums">{preset.currentValue}</span>
                </div>
                <h3 className="mt-3 text-[17px] font-[640] tracking-[-0.02em]">{preset.title}</h3>
                <p className="mt-1 text-[13.5px] text-mut">{preset.description}</p>
                <code className="mt-3 block overflow-x-auto rounded-[14px] bg-soft px-3 py-2.5 font-mono text-[12px] leading-snug text-ink">
                  {preset.query}
                </code>
              </div>
              <button
                type="button"
                onClick={() => void copyPromql(preset.query)}
                className="mt-3 h-9 w-full rounded-[12px] bg-ink text-[13.5px] font-[600] text-white transition-colors hover:bg-black"
              >
                {copied === preset.query ? "Copied PromQL" : "Copy PromQL"}
              </button>
            </div>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2">
          {LEVEL_FILTERS.map((item) => (
            <button
              key={item}
              type="button"
              onClick={() => setLevel(item)}
              className={`h-8 rounded-full px-3.5 font-mono text-[12px] font-[600] transition-colors ${
                level === item ? "bg-ink text-white" : "bg-white text-mut hover:text-ink"
              }`}
            >
              {item}
            </button>
          ))}
          <span className="mx-1 hidden h-8 w-px bg-line sm:inline-block" aria-hidden />
          {CLOUD_FILTERS.map((item) => (
            <button
              key={item}
              type="button"
              onClick={() => setCloud(item)}
              className={`h-8 rounded-full px-3.5 text-[13px] font-[600] transition-colors ${
                cloud === item ? "bg-hot text-white" : "bg-white text-mut hover:text-ink"
              }`}
            >
              {item === "ALL" ? "All clouds" : item}
            </button>
          ))}
        </div>

        {!compact && (
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Filter metric, instance, job..."
            className="h-9 w-full rounded-full bg-white px-4 font-mono text-[12.5px] outline-offset-0 placeholder:text-[#8b8892] sm:w-72"
          />
        )}
      </div>

      <div className="overflow-hidden rounded-card bg-char text-white">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 px-5 py-3.5 sm:px-6">
          <div className="flex items-center gap-2.5">
            <span className="pulse size-2 rounded-full bg-hot" aria-hidden />
            <span className="label text-white/85 uppercase">prometheus / alertmanager stream</span>
          </div>
          <span className="font-mono text-[12px] text-white/55">
            {rows.length} of {PROMETHEUS_LOGS.length} lines · scrape_interval=10s
          </span>
        </div>

        <ul className="divide-y divide-white/8 font-mono text-[12.5px] leading-relaxed">
          {rows.length ? (
            rows.map((log) => (
              <li key={log.id} className="px-5 py-3.5 transition-colors hover:bg-white/4 sm:px-6">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="text-white/45 tabular-nums">{log.timestamp.replace("T", " ").replace("Z", " UTC")}</span>
                  <span className={`rounded px-1.5 py-0.5 text-[11px] font-[700] ${LEVEL_STYLES[log.level]}`}>{log.level}</span>
                  <span className="text-[#ffd27d]">cloud={log.provider.toLowerCase()}</span>
                  <span className="text-white/75">job={log.job}</span>
                  <span className="text-white/75">instance={log.instance}</span>
                  <span className="text-[#9ae6ff]">
                    {log.metric}={log.value}
                  </span>
                </div>
                <p className="mt-1 text-white/88">msg=&quot;{log.message}&quot;</p>
              </li>
            ))
          ) : (
            <li className="px-6 py-8 text-center text-white/55">No Prometheus log lines match the current filter.</li>
          )}
        </ul>
      </div>
    </div>
  );
}
