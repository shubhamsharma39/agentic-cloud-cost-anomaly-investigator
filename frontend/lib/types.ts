/** Mirrors the backend's response models in backend/domain.py and backend/api/schemas.py. */

export type Action = "RETRY" | "DO_NOT_RETRY" | "HOLD_FOR_VERIFICATION" | "RECONCILE" | "ESCALATE";

export type Status =
  | "COMPLETED"
  | "IN_FLIGHT"
  | "DECLINED"
  | "FAILED"
  | "UNCERTAIN"
  | "INCONSISTENT"
  | "DUPLICATE"
  | "CONFLICTING";

/** Totals in minor units, keyed by currency code. */
export type Amounts = Record<string, number>;

export type Source = "rules" | "gemini";

export type PriorityLevel = "high" | "medium" | "low" | "none";

export interface Priority {
  level: PriorityLevel;
  score: number;
  factors: { label: string; points: number }[];
}

export interface CaseSummary {
  case_id: string;
  status: Status;
  needs_attention: boolean;
  actions: Action[];
  reason: string;
  amount_minor: number | null;
  currency: string | null;
  merchant_id: string | null;
  batch_id: string | null;
  incident_id: string | null;
  attempts: number;
  cause: string;
  priority: Priority;
  first_event_at: string;
}

export interface CasePage {
  items: CaseSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface ActionGroup {
  actions: Action[];
  count: number;
  amounts_minor: Amounts;
}

export interface Incident {
  incident_id: string;
  kind: "DB_POOL_EXHAUSTION" | "GATEWAY_OUTAGE" | "BATCH_WORKER_CRASH" | "SHARED_FAILURE";
  title: string;
  resource: string;
  started_at: string;
  ended_at: string | null;
  case_ids: string[];
  amounts_minor: Amounts;
}

export interface VolumeBucket {
  start: string;
  healthy: number;
  attention: number;
}

export interface Batch {
  batch_id: string;
  started_at: string;
  total: number;
  attention: number;
  outcome: string;
  finished: boolean;
  worker_crashed: boolean;
  amounts_minor: Amounts;
  priority: Partial<Record<PriorityLevel, number>>;
}

/** Payments that failed for the same reason. Shared ones point to their incident. */
export interface FailureCluster {
  cause: string;
  scope: "infrastructure" | "transaction";
  incident_id: string | null;
  resource: string | null;
  count: number;
  amounts_minor: Amounts;
  actions: Action[];
}

export interface Overview {
  latest_payment_at: string | null;
  event_count: number;
  case_count: number;
  attention_count: number;
  counters: { total: number; exceptions: number; needs_verification: number; reconciled: number };
  priority_counts: Partial<Record<PriorityLevel, number>>;
  clusters: FailureCluster[];
  reviewed_count: number;
  amounts_at_risk: Amounts;
  status_counts: Record<Status, number>;
  action_groups: ActionGroup[];
  volume: VolumeBucket[];
  bucket_minutes: number;
  incidents: Incident[];
  batches: Batch[];
}

/** Where a payment is, or where it left the route from merchant to settlement. */
export type FlowStage =
  | "in_progress"
  | "awaiting_settlement"
  | "settled"
  | "never_sent"
  | "unreachable"
  | "declined"
  | "no_clear_answer"
  | "not_in_ledger"
  | "double_charge"
  | "records_disagree";

export interface FlowPayment {
  case_id: string;
  started_at: string;
  amount_minor: number | null;
  currency: string | null;
  merchant_id: string | null;
  gateway: string | null;
  stage: FlowStage;
  posted: boolean;
  attempts: number;
  needs_attention: boolean;
}

/** The newest payments, oldest first. `total` also counts the ones left out. */
export interface Flow {
  total: number;
  payments: FlowPayment[];
}

export interface PaymentEvent {
  event_id: string;
  timestamp: string;
  service: string;
  event_type: string;
  transaction_id: string | null;
  trace_id: string | null;
  idempotency_key: string | null;
  processor_ref: string | null;
  batch_id: string | null;
  resource: string | null;
  reason_code: string | null;
  message: string;
}

export interface TimelineEntry {
  event_id: string;
  timestamp: string;
  offset_ms: number;
  service: string;
  event_type: string;
  title: string;
  detail: string;
  tone: "neutral" | "good" | "warning" | "critical";
  context: boolean;
}

export interface SafetyCheck {
  rule: string;
  label: string;
  passed: boolean;
  detail: string;
}

export interface Verdict {
  actions: Action[];
  reason: string;
  checks: SafetyCheck[];
  policy_version: string;
}

export interface Reconciliation {
  records: {
    system: "processor" | "ledger" | "settlement";
    state: string;
    amount_minor: number | null;
    reference: string | null;
  }[];
  discrepancies: { code: string; detail: string; event_ids: string[] }[];
}

export interface AgentStep {
  agent: string;
  label: string;
  summary: string;
  source: Source;
  duration_ms: number;
  evidence_event_ids: string[];
  tool_calls: ToolCall[];
}

export interface ToolCall {
  tool: string;
  arguments: Record<string, string>;
  finding: string;
  evidence_event_ids: string[];
  requested_by: Source;
}

export interface Hypothesis {
  code: string;
  verdict: "leading" | "possible" | "ruled_out";
  reason: string;
  signs_found: number;
  signs_needed: number;
  evidence_event_ids: string[];
}

export interface Critique {
  approved: boolean;
  checks: { label: string; passed: boolean; detail: string }[];
  rejected_answers: number;
}

export interface Investigation {
  investigation_id: string;
  case_id: string;
  started_at: string;
  duration_ms: number;
  steps: AgentStep[];
  root_cause: {
    code: string;
    scope: "infrastructure" | "transaction";
    summary: string;
    confidence: "high" | "medium" | "low";
    evidence_event_ids: string[];
    source: Source;
    rule_code: string | null;
  };
  hypotheses: Hypothesis[];
  critique: Critique | null;
  verdict: Verdict;
  recommendation: {
    actions: Action[];
    rationale: string;
    next_steps: string[];
    evidence_event_ids: string[];
    proposed_actions: Action[];
    overridden: boolean;
    source: Source;
  };
}

export type ReviewDecision = "ACKNOWLEDGED" | "ESCALATED" | "DISPUTED";

export interface Review {
  decision: ReviewDecision;
  reviewer: string;
  note: string;
  created_at: string;
}

export interface CaseDetail {
  case: {
    case_id: string;
    transaction_ids: string[];
    batch_id: string | null;
    merchant_id: string | null;
    incident_id: string | null;
    suspected_duplicate_ids: string[];
    status: Status;
    snapshot: {
      payment_state: string;
      processor_state: string;
      database_state: string;
      ledger_state: string;
      settlement_state: string;
      idempotency_state: string;
      attempts: { number: number; outcome: string }[];
      amount_minor: number | null;
      currency: string | null;
      first_event_at: string;
    };
    reconciliation: Reconciliation;
    verdict: Verdict;
    cause: string;
    priority: Priority;
  };
  timeline: TimelineEntry[];
  links: { key: string; value: string; event_ids: string[]; services: string[] }[];
  events: PaymentEvent[];
  incident: Incident | null;
  investigations: Investigation[];
  reviews: Review[];
}

export interface IncidentDetail {
  incident: Incident;
  evidence: PaymentEvent[];
  action_groups: ActionGroup[];
  cases: CaseSummary[];
}

export interface AuditEntry {
  audit_id: number;
  created_at: string;
  actor: string;
  action: string;
  case_id: string | null;
  detail: Record<string, unknown>;
}

export type LiveScenario = "gateway_outage" | "database_exhaustion" | "duplicate_charge";

export interface LiveRun {
  scenario: LiveScenario;
  started_at: string;
  state: "running" | "finished" | "failed";
  sent: number;
  total: number;
  payment_ids: string[];
}

export interface Pulse {
  version: number;
  live: LiveRun | null;
}

export interface Citation {
  kind: "payment" | "incident" | "batch";
  id: string;
  label: string;
  actions: Action[];
}

export interface CopilotAnswer {
  answer: string;
  citations: Citation[];
  lookups: ToolCall[];
  source: Source;
  note: string | null;
  suggestions: string[];
}

export interface ImportReport {
  records: number;
  events: number;
  added: number;
  problems: { record: number; reason: string }[];
  notes: string[];
  payments: CaseSummary[];
}

export interface SimulationRequest {
  processor: "accepted" | "declined" | "temporary_decline" | "unreachable" | "no_answer" | "conflicting" | "not_sent";
  timed_out: boolean;
  ledger: "posted" | "failed" | "missing";
  database_error: boolean;
  failed_attempts_before: number;
  idempotency_key: "reused" | "changed" | "missing";
  outage_open: boolean;
  retry_forbidden: boolean;
  amount_minor: number;
  model_says: Action[];
}

export interface SimulationResult {
  case: CaseDetail["case"];
  timeline: TimelineEntry[];
  investigation: Investigation;
  model_says: Action[];
  final_actions: Action[];
  overridden: boolean;
}

export interface Policy {
  version: string;
  max_attempts: number;
  retryable_reason_codes: string[];
  retry_amount_ceiling_minor: Amounts;
  acknowledgement_grace_seconds: number;
  ledger_grace_seconds: number;
  settlement_sla_hours: number;
  duplicate_window_minutes: number;
}

export interface EvaluationReport {
  ran_at: string;
  seconds: number;
  policy_version: string;
  seed: number;
  reasoning: string;
  model_answers: number;
  model_fallbacks: number;
  payments: number;
  events: number;
  actions_correct: number;
  problems: number;
  causes_correct: number;
  citations: number;
  citations_valid: number;
  unsafe_retries: number;
  retries_expected: number;
  retries_found: number;
  shared_correct: number;
  median_ms: number;
  p95_ms: number;
  scenarios: { scenario: string; payments: number; actions_correct: number; causes_correct: number; expected_actions: Action[] }[];
  log_loss: { dropped_percent: number; payments: number; actions_correct: number; unsafe_retries: number }[];
  comparison: {
    strategy: string;
    rule: string;
    retried: number;
    double_charges: number;
    unknown_outcomes: number;
    double_charged_minor: Amounts;
  }[];
  attacks: { name: string; attempt: string; stopped_by: string; payments: number; breaches: number }[];
  answers: { question: string; holds: boolean; measured: string }[];
}

export interface EvaluationData {
  report: EvaluationReport | null;
  pilot: {
    investigations: number;
    payments_investigated: number;
    median_ms: number | null;
    p95_ms: number | null;
    exceptions: number;
    reviewed: number;
    backlog: number;
  };
  gemini: { model: string; state: "unused" | "working" | "failing"; answered: number; failed: number; problem: string | null } | null;
}

export type Permission = "view" | "decide" | "manage" | "audit";

export type Role = "viewer" | "operator" | "admin" | "auditor";

export interface User {
  provider: string;
  subject: string;
  name: string;
  email: string | null;
  roles: Role[];
  permissions: Permission[];
}

export interface SignInOptions {
  sso: boolean;
  demo: User[];
}

export interface Health {
  ok: boolean;
  reasoning: { ok: boolean; detail: string };
}
