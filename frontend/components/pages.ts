import type { User } from "@/lib/types";

/** Every page, in the order the navigation shows them, and what a person needs to open it. */
export const PAGES = [
  { href: "/", label: "Overview", detail: "Cloud spend spikes, server health and active anomalies", needs: "view", main: true },
  { href: "/servers", label: "Servers", detail: "CPU, RAM, disk specs and live usage across AWS, Azure & GCP", needs: "view", main: true },
  { href: "/logs", label: "Logs", detail: "Prometheus-style metrics, PromQL presets and alert logs", needs: "view", main: true },
  { href: "/flow", label: "Flow", detail: "Trace cloud spend from service to billing ledger", needs: "view", main: true },
  { href: "/transactions", label: "Anomalies", detail: "Every cost & usage anomaly, filterable by status and action", needs: "view", main: true },
  { href: "/incidents", label: "Incidents", detail: "Shared infrastructure spikes and single-node anomalies", needs: "view", main: true },
  { href: "/simulator", label: "Simulator", detail: "Try to push an unsafe scale/stop action past the policy engine", needs: "view", main: true },
  { href: "/evaluation", label: "Evaluation", detail: "Accuracy, red-team attacks and safety score", needs: "view", main: false },
  { href: "/audit", label: "Audit", detail: "Every investigation, override and engineer decision", needs: "audit", main: false },
  { href: "/import", label: "Import logs", detail: "Paste or upload raw billing or Prometheus log records", needs: "manage", main: false },
] as const;

export const pagesFor = (user: User | null) => PAGES.filter((page) => user?.permissions.includes(page.needs));
