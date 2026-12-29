import type { Role } from "@/lib/types";

export const ROLES: Record<Role, { label: string; detail: string }> = {
  viewer: { label: "Viewer", detail: "View cloud spend, servers, Prometheus logs and anomalies" },
  operator: { label: "Operator", detail: "Also investigate spikes and record FinOps decisions" },
  admin: { label: "Admin", detail: "Also import logs, load datasets and run evaluations" },
  auditor: { label: "Auditor", detail: "Read and export the security audit log only" },
};

export const roleNames = (roles: Role[]) => roles.map((role) => ROLES[role].label).join(", ");
