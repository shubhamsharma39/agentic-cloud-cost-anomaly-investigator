import type { Action, Amounts, PriorityLevel, Status } from "./types";

/** Fixed, so the server and the browser always render the same text. */
const TIME_ZONE = process.env.NEXT_PUBLIC_TIME_ZONE ?? "Asia/Kolkata";

const parts = new Intl.DateTimeFormat("en-GB", {
  timeZone: TIME_ZONE,
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});

function split(iso: string) {
  const found = Object.fromEntries(parts.formatToParts(new Date(iso)).map((part) => [part.type, part.value]));
  return found as Record<"day" | "month" | "hour" | "minute" | "second", string>;
}

export const zoneLabel = TIME_ZONE === "Asia/Kolkata" ? "IST" : TIME_ZONE;

export function clock(iso: string, seconds = false): string {
  const p = split(iso);
  return `${p.hour}:${p.minute}${seconds ? `:${p.second}` : ""}`;
}

export function dayAndTime(iso: string): string {
  const p = split(iso);
  return `${p.day} ${p.month}, ${p.hour}:${p.minute}`;
}

export function money(minor: number | null, currency: string | null, compact = false): string {
  if (minor === null || currency === null) return "Unknown amount";
  const whole = compact || minor % 100 === 0;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency,
    minimumFractionDigits: whole ? 0 : 2,
    maximumFractionDigits: whole ? 0 : 2,
  }).format(minor / 100);
}

/** "₹5,00,000 + $1,200". Compact, because it is always a total. */
export function amounts(totals: Amounts): string {
  const each = Object.entries(totals).map(([currency, minor]) => money(minor, currency, true));
  return each.join(" + ") || "No amount";
}

/** "+2.0 s", "−40 s", "+8 min". */
export function offset(ms: number): string {
  const sign = ms < 0 ? "−" : "+";
  const seconds = Math.abs(ms) / 1000;
  if (seconds < 10) return `${sign}${seconds.toFixed(1)} s`;
  if (seconds < 120) return `${sign}${Math.round(seconds)} s`;
  if (seconds < 7200) return `${sign}${Math.round(seconds / 60)} min`;
  return `${sign}${Math.round(seconds / 3600)} h`;
}

export function duration(from: string, to: string): string {
  return offset(new Date(to).getTime() - new Date(from).getTime()).slice(1);
}

export function count(n: number, noun: string): string {
  return `${n.toLocaleString("en-IN")} ${noun}${n === 1 ? "" : "s"}`;
}

const SPELLED_OUT: Record<string, string> = { db: "database", id: "ID", ref: "reference", ack: "answer" };

/** "NOT_POSTED" to "Not posted". */
export function words(code: string): string {
  const text = code
    .toLowerCase()
    .split(/[_-]/)
    .map((word) => SPELLED_OUT[word] ?? word)
    .join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function merchant(id: string | null): string {
  if (!id) return "Unknown merchant";
  return id
    .replace(/^mer_/, "")
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

const ACTIONS: Record<Action, string> = {
  RETRY: "Auto-scale",
  DO_NOT_RETRY: "No action",
  HOLD_FOR_VERIFICATION: "Hold & inspect",
  RECONCILE: "Reconcile bill",
  ESCALATE: "Escalate FinOps",
};

export function actionLabel(action: Action): string {
  return ACTIONS[action];
}

/** The one word that tells the operator what to do. "Do not retry" matters only on its own. */
export function mainAction(actions: Action[]): Action {
  return actions.find((action) => action !== "DO_NOT_RETRY") ?? "DO_NOT_RETRY";
}

export function actionSentence(actions: Action[]): string {
  return actions.map((action, i) => (i === 0 ? ACTIONS[action] : ACTIONS[action].toLowerCase())).join(", ");
}

const PRIORITIES: Record<PriorityLevel, string> = { high: "High", medium: "Medium", low: "Low", none: "None" };

export function priorityLabel(level: PriorityLevel): string {
  return PRIORITIES[level];
}

/** "8 ms", "1.4 s". Used for measured times. */
export function elapsed(ms: number): string {
  if (ms < 1) return "<1 ms";
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

const STATUSES: Record<Status, string> = {
  COMPLETED: "Within budget",
  IN_FLIGHT: "Collecting metrics",
  DECLINED: "Budget capped",
  FAILED: "Idle / wasted",
  UNCERTAIN: "Usage unconfirmed",
  INCONSISTENT: "Bill mismatch",
  DUPLICATE: "Double-billed",
  CONFLICTING: "Telemetry conflict",
};

export function statusLabel(status: Status): string {
  return STATUSES[status];
}

export type Tone = "neutral" | "good" | "warning" | "critical";

export function statusTone(status: Status): Tone {
  if (status === "COMPLETED") return "good";
  if (status === "IN_FLIGHT" || status === "DECLINED") return "neutral";
  return status === "FAILED" || status === "UNCERTAIN" ? "warning" : "critical";
}

const GOOD = new Set(["ACCEPTED", "POSTED", "SETTLED", "HEALTHY", "COMPLETED", "UNIQUE", "REUSED"]);
const WARNING = new Set(["TIMEOUT", "NO_ACK", "NOT_POSTED", "CHANGED", "NOT_SENT", "UNKNOWN", "UNREACHABLE"]);
const NEUTRAL = new Set(["PENDING", "NONE", "INITIATED"]);

export function stateTone(state: string): Tone {
  if (GOOD.has(state)) return "good";
  if (NEUTRAL.has(state)) return "neutral";
  return WARNING.has(state) ? "warning" : "critical";
}
