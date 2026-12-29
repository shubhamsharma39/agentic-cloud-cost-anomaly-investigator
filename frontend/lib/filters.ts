import { mainAction } from "./format";
import type { Action, PriorityLevel, Status } from "./types";

export const FILTER_ACTIONS: Action[] = ["RECONCILE", "RETRY", "HOLD_FOR_VERIFICATION", "ESCALATE"];
export const FILTER_STATUSES: Status[] = [
  "INCONSISTENT", "FAILED", "UNCERTAIN", "DUPLICATE", "CONFLICTING", "DECLINED", "IN_FLIGHT", "COMPLETED",
];

export const FILTER_PRIORITIES: PriorityLevel[] = ["high", "medium", "low"];
export const FILTER_ORDERS = ["priority", "newest", "amount"] as const;

export interface FilterValues {
  view?: string;
  action?: string;
  status?: string;
  incident?: string;
  batch?: string;
  cause?: string;
  priority?: string;
  order?: string;
  q?: string;
}

/** Reads filters from the address bar, dropping values that do not exist. */
export function parseFilters(params: Record<string, string | string[] | undefined>): FilterValues {
  const one = (key: string) => (typeof params[key] === "string" && params[key] ? params[key] : undefined);
  const known = (key: string, options: string[]) => options.find((option) => option === one(key));
  return {
    view: known("view", ["attention", "settled"]),
    action: known("action", FILTER_ACTIONS),
    status: known("status", FILTER_STATUSES),
    incident: one("incident"),
    batch: one("batch"),
    cause: one("cause")?.match(/^[A-Z_]{1,48}$/)?.[0],
    priority: known("priority", FILTER_PRIORITIES),
    order: known("order", [...FILTER_ORDERS]),
    q: one("q")?.slice(0, 128),
  };
}

/** Filters that select exactly the payments in one action group. */
export function groupFilters(actions: Action[]): FilterValues {
  const action = mainAction(actions);
  return action === "DO_NOT_RETRY" ? { view: "settled" } : { action };
}

export function filterHref(values: FilterValues & { page?: string }): string {
  const query = new URLSearchParams(Object.entries(values).filter((entry): entry is [string, string] => Boolean(entry[1])));
  return `/transactions${query.size ? `?${query}` : ""}`;
}
