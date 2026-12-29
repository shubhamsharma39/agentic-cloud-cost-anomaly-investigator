import { statusLabel, statusTone, type Tone } from "@/lib/format";
import type { Status } from "@/lib/types";

const TONES: Record<Tone, string> = {
  good: "bg-good-tint text-good",
  warning: "bg-warning-tint text-warning",
  critical: "bg-critical-tint text-critical",
  neutral: "bg-neutral-tint text-neutral",
};

const ICONS: Record<Tone, string> = {
  good: "M3.5 8.5l3 3 6-7",
  warning: "M8 2.2a5.8 5.8 0 1 1 0 11.6A5.8 5.8 0 0 1 8 2.2M8 5v3.2l2 1.2",
  critical: "M8 2.8v6.2M8 12.8v.2",
  neutral: "M4 8h8",
};

/** Every tone has its own shape, so meaning never rests on colour. */
export function ToneIcon({ tone, className = "size-3.5" }: { tone: Tone; className?: string }) {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth={tone === "warning" ? 1.7 : 2.3} strokeLinecap="round" strokeLinejoin="round" className={`shrink-0 ${className}`} aria-hidden>
      <path d={ICONS[tone]} />
    </svg>
  );
}

export function Pill({ tone, children }: { tone: Tone; children: React.ReactNode }) {
  return (
    <span className={`inline-flex h-7 items-center gap-1.5 rounded-full px-2.5 text-[13.5px] leading-none font-[600] whitespace-nowrap ${TONES[tone]}`}>
      <ToneIcon tone={tone} />
      {children}
    </span>
  );
}

export function StatusPill({ status }: { status: Status }) {
  return <Pill tone={statusTone(status)}>{statusLabel(status)}</Pill>;
}
