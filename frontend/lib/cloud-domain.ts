/**
 * Cloud Billing, Server Fleet & Prometheus-style observability data model.
 * Keeps the exact UI/logic style of the platform while translating every view
 * into AWS / Azure / GCP cost anomaly & DevOps monitoring language.
 */

import type { Tone } from "./format";

export type CloudProvider = "AWS" | "Azure" | "GCP";

export interface CloudMeta {
  provider: CloudProvider;
  service: string;
  region: string;
  resourceId: string;
  env: "prod" | "staging" | "dev";
}

export interface ServerNode {
  id: string;
  name: string;
  provider: CloudProvider;
  service: string;
  instanceType: string;
  region: string;
  env: "prod" | "staging" | "dev";
  vcpu: number;
  ramGb: number;
  diskGb: number;
  diskType: string;
  os: string;
  cpuPct: number;
  memPct: number;
  diskPct: number;
  netMbps: number;
  loadAvg: string;
  hourlyUsd: number;
  monthlyEstUsd: number;
  uptime: string;
  prometheusJob: string;
  status: "healthy" | "warning" | "critical";
  note: string;
}

export interface PromLogEntry {
  id: string;
  timestamp: string;
  level: "INFO" | "WARN" | "ERROR";
  provider: CloudProvider;
  service: string;
  job: string;
  instance: string;
  region: string;
  metric: string;
  value: string;
  message: string;
}

export interface PromqlPreset {
  title: string;
  description: string;
  query: string;
  provider: CloudProvider | "ALL";
  currentValue: string;
  tone: Tone;
}

export interface CloudSpendSummary {
  provider: CloudProvider;
  account: string;
  monthlyBudgetUsd: number;
  currentSpendUsd: number;
  forecastUsd: number;
  anomalyCount: number;
  idleResources: number;
  topDriver: string;
  tone: Tone;
}

const PROVIDERS: CloudProvider[] = ["AWS", "Azure", "GCP"];

const PROVIDER_META: Record<CloudProvider, { services: string[]; regions: string[]; prefixes: string[] }> = {
  AWS: {
    services: ["EC2 Auto Scaling", "RDS PostgreSQL", "EKS Node Group", "NAT Gateway", "S3 Transfer"],
    regions: ["us-east-1", "ap-south-1", "eu-west-1"],
    prefixes: ["i-0a4f", "db-rds", "eks-ng", "nat-0b"],
  },
  Azure: {
    services: ["AKS Node Pool", "Azure VM Scale Set", "Azure SQL MI", "App Gateway", "Blob Egress"],
    regions: ["eastus", "centralindia", "westeurope"],
    prefixes: ["vm-aks", "sql-mi", "agw-01", "vmss-p"],
  },
  GCP: {
    services: ["GKE Standard Pool", "Compute Engine", "Cloud SQL", "BigQuery Slots", "Cloud NAT"],
    regions: ["us-central1", "asia-south1", "europe-west1"],
    prefixes: ["gke-p1", "gce-04", "bq-job", "nat-gcp"],
  },
};

function hashText(text: string): number {
  let hash = 0;
  for (let i = 0; i < text.length; i++) {
    hash = (hash * 31 + text.charCodeAt(i)) >>> 0;
  }
  return hash;
}

/** Deterministically map any backend case ID to a realistic AWS / Azure / GCP resource. */
export function cloudForCase(caseId: string): CloudMeta {
  const h = hashText(caseId);
  const provider: CloudProvider = PROVIDERS[h % PROVIDERS.length] ?? "AWS";
  const meta = PROVIDER_META[provider];
  const service = meta.services[(h >>> 3) % meta.services.length] ?? "EC2 Auto Scaling";
  const region = meta.regions[(h >>> 6) % meta.regions.length] ?? "us-east-1";
  const prefix = meta.prefixes[(h >>> 9) % meta.prefixes.length] ?? "i-0a4f";
  const envs: CloudMeta["env"][] = ["prod", "prod", "staging", "dev"];
  const env: CloudMeta["env"] = envs[(h >>> 12) % envs.length] ?? "prod";
  const suffix = (h % 0xffff).toString(16).padStart(4, "0");
  return {
    provider,
    service,
    region,
    resourceId: `${prefix}-${suffix}`,
    env,
  };
}

export function cloudBadgeTone(provider: CloudProvider): Tone {
  if (provider === "AWS") return "warning";
  if (provider === "Azure") return "neutral";
  return "good";
}

export const CLOUD_SPEND_BREAKDOWN: CloudSpendSummary[] = [
  {
    provider: "AWS",
    account: "prod-core-849201",
    monthlyBudgetUsd: 18500,
    currentSpendUsd: 21420,
    forecastUsd: 24900,
    anomalyCount: 7,
    idleResources: 4,
    topDriver: "EC2 c6i.4xlarge autoscaling spike + NAT Gateway egress",
    tone: "critical",
  },
  {
    provider: "Azure",
    account: "sub-finops-eastus",
    monthlyBudgetUsd: 11200,
    currentSpendUsd: 11890,
    forecastUsd: 12740,
    anomalyCount: 4,
    idleResources: 2,
    topDriver: "AKS Standard_D8s_v5 memory leak holding extra nodes",
    tone: "warning",
  },
  {
    provider: "GCP",
    account: "proj-analytics-prod",
    monthlyBudgetUsd: 9800,
    currentSpendUsd: 8940,
    forecastUsd: 9320,
    anomalyCount: 2,
    idleResources: 3,
    topDriver: "Unscheduled BigQuery full-table scan in staging",
    tone: "good",
  },
];

export const CLOUD_SERVERS: ServerNode[] = [
  {
    id: "i-0a4f9c2e8b1d7032",
    name: "aws-prod-api-01",
    provider: "AWS",
    service: "EC2 Auto Scaling",
    instanceType: "c6i.4xlarge",
    region: "us-east-1",
    env: "prod",
    vcpu: 16,
    ramGb: 32,
    diskGb: 500,
    diskType: "gp3 NVMe (6000 IOPS)",
    os: "Ubuntu 24.04 LTS",
    cpuPct: 91,
    memPct: 78,
    diskPct: 64,
    netMbps: 842,
    loadAvg: "14.2 / 12.8 / 9.4",
    hourlyUsd: 0.68,
    monthlyEstUsd: 496,
    uptime: "42d 11h",
    prometheusJob: "node_exporter_aws_prod",
    status: "critical",
    note: "Sustained CPU >90% after deploy #418; autoscaler added 6 extra nodes.",
  },
  {
    id: "i-0c81b2f3a9e04411",
    name: "aws-prod-rds-primary",
    provider: "AWS",
    service: "RDS PostgreSQL",
    instanceType: "db.r6g.2xlarge",
    region: "ap-south-1",
    env: "prod",
    vcpu: 8,
    ramGb: 64,
    diskGb: 1000,
    diskType: "io2 (12000 IOPS)",
    os: "PostgreSQL 17.2",
    cpuPct: 76,
    memPct: 89,
    diskPct: 71,
    netMbps: 510,
    loadAvg: "6.4 / 5.9 / 5.2",
    hourlyUsd: 1.14,
    monthlyEstUsd: 832,
    uptime: "118d 04h",
    prometheusJob: "postgres_exporter_aws",
    status: "warning",
    note: "Connection pool saturation driving high RAM pressure during batch hours.",
  },
  {
    id: "i-0d55e11c4f9b2209",
    name: "aws-staging-worker-04",
    provider: "AWS",
    service: "EKS Node Group",
    instanceType: "m6i.2xlarge",
    region: "eu-west-1",
    env: "staging",
    vcpu: 8,
    ramGb: 32,
    diskGb: 250,
    diskType: "gp3 SSD",
    os: "Amazon Linux 2023",
    cpuPct: 4,
    memPct: 16,
    diskPct: 22,
    netMbps: 12,
    loadAvg: "0.18 / 0.21 / 0.19",
    hourlyUsd: 0.38,
    monthlyEstUsd: 277,
    uptime: "19d 22h",
    prometheusJob: "kube_state_metrics_aws",
    status: "warning",
    note: "Idle candidate: CPU below 5% for 72h. Safe to downsize or stop after hours.",
  },
  {
    id: "vm-aks-pool-02",
    name: "azure-prod-aks-node-02",
    provider: "Azure",
    service: "AKS Node Pool",
    instanceType: "Standard_D8s_v5",
    region: "eastus",
    env: "prod",
    vcpu: 8,
    ramGb: 32,
    diskGb: 512,
    diskType: "Premium SSD LRS",
    os: "Ubuntu 22.04 LTS",
    cpuPct: 68,
    memPct: 92,
    diskPct: 58,
    netMbps: 620,
    loadAvg: "5.7 / 5.4 / 4.8",
    hourlyUsd: 0.44,
    monthlyEstUsd: 321,
    uptime: "61d 08h",
    prometheusJob: "azure_aks_node_exporter",
    status: "critical",
    note: "Pod memory leak on billing-sync container triggered 4 OOMKill restarts.",
  },
  {
    id: "vm-sql-eastus-01",
    name: "azure-prod-sql-mi",
    provider: "Azure",
    service: "Azure SQL MI",
    instanceType: "GP_Gen5_8",
    region: "centralindia",
    env: "prod",
    vcpu: 8,
    ramGb: 40,
    diskGb: 1024,
    diskType: "Managed SSD",
    os: "Azure SQL Engine",
    cpuPct: 44,
    memPct: 61,
    diskPct: 53,
    netMbps: 245,
    loadAvg: "2.1 / 2.3 / 2.0",
    hourlyUsd: 1.38,
    monthlyEstUsd: 1007,
    uptime: "95d 15h",
    prometheusJob: "azure_monitor_exporter",
    status: "healthy",
    note: "Operating inside budget baseline with steady query latency.",
  },
  {
    id: "vmss-dev-batch-09",
    name: "azure-dev-vmss-09",
    provider: "Azure",
    service: "Azure VM Scale Set",
    instanceType: "Standard_D4s_v5",
    region: "westeurope",
    env: "dev",
    vcpu: 4,
    ramGb: 16,
    diskGb: 128,
    diskType: "Standard SSD",
    os: "Ubuntu 24.04 LTS",
    cpuPct: 3,
    memPct: 12,
    diskPct: 18,
    netMbps: 5,
    loadAvg: "0.09 / 0.11 / 0.10",
    hourlyUsd: 0.19,
    monthlyEstUsd: 139,
    uptime: "14d 03h",
    prometheusJob: "node_exporter_azure_dev",
    status: "healthy",
    note: "Scheduled night shutdown not attached — easy savings win.",
  },
  {
    id: "gke-prod-pool-07",
    name: "gcp-prod-gke-07",
    provider: "GCP",
    service: "GKE Standard Pool",
    instanceType: "n2-standard-8",
    region: "us-central1",
    env: "prod",
    vcpu: 8,
    ramGb: 32,
    diskGb: 300,
    diskType: "pd-balanced",
    os: "Container-Optimized OS",
    cpuPct: 52,
    memPct: 64,
    diskPct: 47,
    netMbps: 390,
    loadAvg: "3.9 / 3.7 / 3.5",
    hourlyUsd: 0.39,
    monthlyEstUsd: 285,
    uptime: "77d 02h",
    prometheusJob: "gcp_gke_prometheus",
    status: "healthy",
    note: "Well-balanced node pool; committed-use discount covers 80% of spend.",
  },
  {
    id: "gce-analytics-03",
    name: "gcp-staging-analytics-03",
    provider: "GCP",
    service: "Compute Engine",
    instanceType: "c2-standard-16",
    region: "asia-south1",
    env: "staging",
    vcpu: 16,
    ramGb: 64,
    diskGb: 800,
    diskType: "pd-ssd",
    os: "Debian 12",
    cpuPct: 84,
    memPct: 73,
    diskPct: 66,
    netMbps: 910,
    loadAvg: "11.6 / 9.8 / 7.1",
    hourlyUsd: 0.84,
    monthlyEstUsd: 613,
    uptime: "6d 19h",
    prometheusJob: "node_exporter_gcp",
    status: "warning",
    note: "Ad-hoc ETL job kept running past QA window, spiking egress charges.",
  },
];

export const PROMETHEUS_LOGS: PromLogEntry[] = [
  {
    id: "log-101",
    timestamp: "2026-12-29T10:42:18Z",
    level: "ERROR",
    provider: "AWS",
    service: "ec2-autoscaler",
    job: "node_exporter_aws_prod",
    instance: "i-0a4f9c2e8b1d7032",
    region: "us-east-1",
    metric: "node_cpu_utilization_ratio",
    value: "0.91",
    message: "CPU threshold 0.85 breached for 15m; scaled ASG desired=14 (+6 c6i.4xlarge nodes, +$4.08/hr)",
  },
  {
    id: "log-102",
    timestamp: "2026-12-29T10:41:54Z",
    level: "ERROR",
    provider: "Azure",
    service: "aks-billing-sync",
    job: "azure_aks_node_exporter",
    instance: "vm-aks-pool-02",
    region: "eastus",
    metric: "kube_pod_container_status_restarts_total",
    value: "4",
    message: "OOMKilled detected on pod/billing-sync-7d8f9; working set reached 92% of 32Gi limit",
  },
  {
    id: "log-103",
    timestamp: "2026-12-29T10:41:21Z",
    level: "WARN",
    provider: "AWS",
    service: "cost-exporter",
    job: "aws_billing_exporter",
    instance: "prod-core-849201",
    region: "us-east-1",
    metric: "cloud_billing_hourly_burn_usd",
    value: "31.40",
    message: "Hourly burn rate +29.4% above 7d moving baseline ($24.26/hr); attributed to EC2 + NAT egress",
  },
  {
    id: "log-104",
    timestamp: "2026-12-29T10:40:47Z",
    level: "WARN",
    provider: "GCP",
    service: "bigquery-slots",
    job: "gcp_billing_exporter",
    instance: "gce-analytics-03",
    region: "asia-south1",
    metric: "gcp_bigquery_bytes_billed_total",
    value: "4.82TB",
    message: "Unpartitioned full-table scan executed by job_id=bq-job-8941 in staging project",
  },
  {
    id: "log-105",
    timestamp: "2026-12-29T10:40:12Z",
    level: "WARN",
    provider: "AWS",
    service: "eks-worker",
    job: "kube_state_metrics_aws",
    instance: "i-0d55e11c4f9b2209",
    region: "eu-west-1",
    metric: "node_cpu_utilization_ratio",
    value: "0.04",
    message: "Idle instance flagged: avg CPU 4% over 72h; projected monthly waste $277",
  },
  {
    id: "log-106",
    timestamp: "2026-12-29T10:39:50Z",
    level: "ERROR",
    provider: "AWS",
    service: "rds-postgres",
    job: "postgres_exporter_aws",
    instance: "i-0c81b2f3a9e04411",
    region: "ap-south-1",
    metric: "pg_stat_activity_count",
    value: "498/500",
    message: "Connection pool 99.6% exhausted; memory pressure at 89% during invoice reconciliation",
  },
  {
    id: "log-107",
    timestamp: "2026-12-29T10:39:11Z",
    level: "INFO",
    provider: "Azure",
    service: "azure-sql-mi",
    job: "azure_monitor_exporter",
    instance: "vm-sql-eastus-01",
    region: "centralindia",
    metric: "azure_sql_dtu_consumption_percent",
    value: "44.0",
    message: "Scrape OK (200) in 18ms; storage 53% used, spend within daily budget guardrail",
  },
  {
    id: "log-108",
    timestamp: "2026-12-29T10:38:44Z",
    level: "INFO",
    provider: "GCP",
    service: "gke-pool",
    job: "gcp_gke_prometheus",
    instance: "gke-prod-pool-07",
    region: "us-central1",
    metric: "container_memory_working_set_bytes",
    value: "20.4Gi",
    message: "Cluster autoscaler steady at 7 nodes; committed-use discount utilization at 94%",
  },
  {
    id: "log-109",
    timestamp: "2026-12-29T10:38:03Z",
    level: "WARN",
    provider: "Azure",
    service: "vmss-scheduler",
    job: "node_exporter_azure_dev",
    instance: "vmss-dev-batch-09",
    region: "westeurope",
    metric: "cloud_idle_instance_hours_total",
    value: "339h",
    message: "Dev VM running without auto-shutdown tag; eligible for off-hours schedule",
  },
  {
    id: "log-110",
    timestamp: "2026-12-29T10:37:29Z",
    level: "INFO",
    provider: "AWS",
    service: "safety-engine",
    job: "finops_policy_engine",
    instance: "policy-2026-12-01",
    region: "us-east-1",
    metric: "cost_safety_auto_action_blocked_total",
    value: "1",
    message: "Blocked automatic termination on i-0a4f9c2e8b1d7032: prod traffic active and incident still open",
  },
];

export const PROMQL_PRESETS: PromqlPreset[] = [
  {
    title: "Cluster CPU usage (%)",
    description: "Average non-idle CPU across all monitored cloud nodes over 5m",
    query: '100 - (avg by (instance, cloud) (rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)',
    provider: "ALL",
    currentValue: "61.4%",
    tone: "warning",
  },
  {
    title: "Hourly cloud burn rate",
    description: "Combined AWS, Azure, and GCP spend rate vs baseline",
    query: 'sum by (cloud) (cloud_billing_hourly_burn_usd{env="prod"})',
    provider: "ALL",
    currentValue: "$58.65/hr",
    tone: "critical",
  },
  {
    title: "AWS EC2 high-CPU instances",
    description: "Instances over 85% CPU that may trigger runaway autoscaling",
    query: 'aws_ec2_cpu_utilization_ratio{env="prod"} > 0.85',
    provider: "AWS",
    currentValue: "1 node",
    tone: "critical",
  },
  {
    title: "Azure AKS OOMKill restarts",
    description: "Containers killed by memory limits in the last 1 hour",
    query: 'increase(kube_pod_container_status_restarts_total{cloud="azure",reason="OOMKilled"}[1h])',
    provider: "Azure",
    currentValue: "4 restarts",
    tone: "warning",
  },
  {
    title: "GCP BigQuery bytes billed",
    description: "Daily query scan volume to catch expensive unpartitioned SQL",
    query: 'sum(increase(gcp_bigquery_bytes_billed_total[24h])) / 1e12',
    provider: "GCP",
    currentValue: "4.82 TB",
    tone: "good",
  },
];

export function usd(amount: number): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: amount >= 100 ? 0 : 2,
  }).format(amount);
}

export function pctTone(pct: number): Tone {
  if (pct >= 85) return "critical";
  if (pct >= 70) return "warning";
  return "good";
}
