export type RoleId = 'sre-oncall' | 'platform-engineer' | 'service-owner' | 'engineering-manager';

export interface AuthPermissions {
  can_approve?: boolean;
  can_execute?: boolean;
  can_close?: boolean;
  can_kill_switch?: boolean;
  can_swap_adapters?: boolean;
  [key: string]: boolean | undefined;
}

export interface AuthAccount {
  username: string;
  actor_id?: string;
  display_name: string;
  role: RoleId | string;
  team?: string;
  owns_team?: string;
  permissions: AuthPermissions | string[];
  demo_hint?: string;
}

export interface AuthUser {
  actor_id: string;
  username?: string;
  display_name: string;
  role: RoleId | string;
  team?: string;
  owns_team?: string;
  permissions: AuthPermissions | string[];
}

export interface AuthSession {
  access_token: string;
  expires_at?: string;
  user: AuthUser;
}

export interface RoleOption {
  id: RoleId;
  label: string;
  actor: string;
  badge: string;
  permissions: string;
}

export const ROLES: RoleOption[] = [
  {
    id: 'sre-oncall',
    label: 'SRE on call',
    actor: 'sre-oncall',
    badge: 'SRE',
    permissions: 'Triage, confirm attribution, approve/execute L1-L2, verify & close',
  },
  {
    id: 'platform-engineer',
    label: 'Platform engineer',
    actor: 'platform-engineer',
    badge: 'PLAT',
    permissions: 'Mesh/GitOps config, approve rollbacks, adapter & SLO control',
  },
  {
    id: 'service-owner',
    label: 'Service owner',
    actor: 'service-owner',
    badge: 'OWN',
    permissions: 'Approve service-level remediation, severity & SLO adjustments',
  },
  {
    id: 'engineering-manager',
    label: 'Engineering manager',
    actor: 'engineering-manager',
    badge: 'EM',
    permissions: 'Escalation sign-off, emergency override, kill switch & audit',
  },
];

export type AutonomyLevel = 'L0' | 'L1' | 'L2' | 'L3';
export type Severity = 'SEV-1' | 'SEV-2' | 'SEV-3' | 'UNATTRIBUTED';
export type IncidentStatus =
  | 'DETECTED'
  | 'ATTRIBUTING'
  | 'ATTRIBUTED'
  | 'PLANNING'
  | 'AWAITING_APPROVAL'
  | 'EXECUTING'
  | 'VERIFYING'
  | 'RESOLVED'
  | 'DISMISSED'
  | 'NEEDS_REVIEW'
  | 'ESCALATED';

export type TelemetryAdapter = 'fixture' | 'live' | 'mesh';
export type ReasoningAdapter = 'rules' | 'llm' | 'fault';
export type RemediationAdapter = 'simulated' | 'git_pr' | 'gitops';

export interface AdapterConfig {
  telemetry: TelemetryAdapter;
  reasoning: ReasoningAdapter;
  remediation: RemediationAdapter;
  store?: string;
  llm_model?: string;
  llm_provider?: string;
  supported_local_models?: string[];
}

export interface AgentStatus {
  autonomy: AutonomyLevel;
  kill_switch: boolean;
  kill_switch_reason?: string | null;
  kill_switch_at?: string | null;
  active_incidents?: number;
  budgets?: {
    max_agent_steps?: number;
    max_tool_calls?: number;
    max_tokens?: number;
    max_identical_plans?: number;
    max_actions_per_hour?: number;
  };
}

export interface HealthStatus {
  healthy: boolean;
  ready: boolean;
  status?: string;
  instance_id?: string;
  db_ok?: boolean;
  details?: Record<string, unknown>;
}

export interface ServiceInfo {
  name: string;
  owner: string;
  edge_path: boolean;
  tier?: string;
  repo?: string;
}

export interface ExclusionRuleConfig {
  id: string;
  name?: string;
  description?: string;
  enabled: boolean;
}

export interface SloConfig {
  service: string;
  objective: number; // e.g. 99.9 or 0.999
  window_days: number;
  page_threshold: number;
  mode?: 'occurrences' | 'timeslices';
  exclusions: ExclusionRuleConfig[];
}

export interface ExclusionImpact {
  rule_id: string;
  rule_name?: string;
  removed_requests: number;
  removed_errors: number;
  recomputed_sli_without?: number;
  recomputed_error_rate_without?: number;
  description?: string;
}

export interface BurnRateWindow {
  tier?: number;
  name?: string;
  long_window: string;
  short_window: string;
  threshold: number;
  burn_rate: number;
  long_burn_rate?: number;
  short_burn_rate?: number;
  exhaustion_window?: string;
  severity?: string;
  firing: boolean;
  window_eligible?: boolean;
}

export interface SloObservationSummary {
  service?: string;
  edge_sli: number; // percentage 0..100
  raw_error_rate: number; // percentage 0..100
  user_visible_error_rate: number; // percentage 0..100
  internal_error_rate?: number;
  raw_total_requests: number;
  raw_error_requests: number;
  user_visible_total: number;
  user_visible_errors: number;
  retry_amplification: number;
  error_budget_total_pct?: number;
  error_budget_remaining_pct: number;
  error_budget_consumed_pct?: number;
  objective: number;
  window_days: number;
  burn_rate_5m?: number;
  burn_windows: BurnRateWindow[];
  exclusion_impacts: ExclusionImpact[];
  p99_latency_ms?: number | null;
  scrape_gap_detected?: boolean;
  counter_reset_handled?: boolean;
  canary_error_rate?: number | null;
  shed_rate_pct?: number | null;
  provenance?: ProvenanceLabel;
}

export interface EvidenceRef {
  id: string;
  kind: 'metric' | 'log' | 'trace' | 'change' | string;
  source?: string;
  summary: string;
  timestamp?: string;
  labels?: Record<string, unknown>;
  evidence_label?: 'implemented' | 'simulated' | 'measured' | 'proposed' | string;
}

export interface Attribution {
  object_kind?: string | null;
  object_name?: string | null;
  field?: string | null;
  previous_value?: string | null;
  current_value?: string | null;
  change_event?: string | null;
  change_source?: string | null;
  change_author?: string | null;
  change_timestamp?: string | null;
  change_message?: string | null;
  mechanism?: string | null;
  discriminator?: string | null;
  response_flags?: string | null;
  reporter?: string | null;
  narrative?: string | null;
  confirmed?: boolean;
  confirmed_by?: string | null;
  needs_review?: boolean;
  confidence_label?: string | null;
  evidence_refs: EvidenceRef[];
  ruled_out: string[];
  prompt_injection_detected?: boolean;
  prompt_injection_details?: string | null;
  provenance?: ProvenanceLabel;
}

export interface SafetyGateCheck {
  gate: string;
  label: string;
  passed: boolean;
  blocked?: boolean;
  status?: 'pass' | 'block' | 'pending';
  severity?: 'pass' | 'block' | 'warn';
  reason: string;
  error_code?: string | null;
}

export interface RecoveryAction {
  action_id: string;
  action: string;
  ladder_rank?: number;
  target: string;
  description?: string;
  idempotency_class: 'idempotent' | 'non-idempotent' | 'irreversible' | string;
  reversible: boolean;
  blast_radius?: string;
  requires_approval?: boolean;
  auto_eligible?: boolean;
  status?: string;
  idempotency_key?: string;
  executed_at?: string | null;
  outcome?: string | null;
  replayed_count?: number;
  parameters?: Record<string, unknown>;
  evidence_ids?: string[];
  compensation_action?: string;
}

export interface RecoveryPlan {
  plan_id: string;
  status: string;
  created_at?: string;
  recommended_action?: string;
  summary?: string;
  actions: RecoveryAction[];
  safety_gates: SafetyGateCheck[];
  approved_by?: string | null;
  approved_at?: string | null;
  rejected_by?: string | null;
  rejection_reason?: string | null;
  provenance?: ProvenanceLabel;
  rationale?: string;
  created_by?: string;
  edited_by?: string | null;
  edit_notes?: string[];
}

export interface VerificationRecord {
  verified: boolean;
  cause_removed: boolean;
  symptom_resolved: boolean;
  verified_by?: string;
  verified_at?: string;
  notes?: string;
  budget_consumed_pct?: number;
  post_error_rate?: number | null;
  post_burn_rate?: number | null;
  recommended_next_step?: string;
}

export interface GuardrailVerdict {
  layer: 'output' | 'tool' | 'policy' | 'budget' | 'prompt_injection' | string;
  passed: boolean;
  code?: string;
  reason: string;
}

export interface TrajectoryStep {
  step: number;
  timestamp?: string;
  stage?: string;
  actor?: string;
  tool: string;
  args?: Record<string, unknown> | string;
  result?: unknown;
  guardrail_verdicts: GuardrailVerdict[];
  model?: string | null;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  tokens_used?: number;
  duration_ms?: number;
  fault_code?: string | null;
  reasoning_summary?: string | null;
  model_thinking?: string | null;
  model_output?: string | null;
}

export interface TrajectoryBudget {
  steps_used: number;
  steps_max: number;
  tool_calls_used: number;
  tool_calls_max: number;
  tokens_used: number;
  tokens_max: number;
  identical_plans_used: number;
  identical_plans_max: number;
  actions_per_hour_used?: number;
  actions_per_hour_max?: number;
}

export interface AuditEvent {
  event_id?: string;
  seq?: number;
  entity_id?: string;
  incident_id?: string;
  event_type: string;
  actor: string;
  role?: string;
  timestamp: string;
  message?: string;
  payload?: Record<string, unknown>;
}

export interface BlastRadius {
  affected_services: string[];
  affected_routes?: string[];
  user_visible_requests?: number;
  user_visible_error_rate?: number;
  internal_error_rate?: number;
  retry_amplification?: number;
  summary?: string;
}

export interface AiAssessment {
  model: string;
  narrative: string;
  unknowns: string[];
  change_intent: 'mistake' | 'mitigation' | 'unclear' | string;
  decision?: {
    status: 'adopted' | 'kept_rules' | string;
    reasons: string[];
    model_ladder_level?: string;
    model_target?: string;
    model_field?: string;
    model_to_value?: string;
    rationale?: string;
  } | null;
}

export interface PlanOption {
  ladder_level: string;
  action: string;
  target: string;
  field: string;
  to_value: string;
  extra_fields: number;
  summary: string;
  chosen: boolean;
  idempotency_key?: string;
  parameters?: Record<string, unknown>;
  compensation_action?: string | null;
}

export interface PlanOptions {
  chosen_by: string;
  why: string;
  options: PlanOption[];
}

export interface IncidentDetail {
  ai?: AiAssessment | null;
  plan_options?: PlanOptions | null;
  has_counter_telemetry?: boolean;
  id: string;
  scenario_id?: string;
  dataset?: string;
  service: string;
  title: string;
  summary?: string;
  severity: Severity;
  status: IncidentStatus;
  created_at: string;
  updated_at?: string;
  slo?: SloObservationSummary | null;
  blast_radius?: BlastRadius | null;
  attribution?: Attribution | null;
  plan?: RecoveryPlan | null;
  plans?: RecoveryPlan[];
  verification?: VerificationRecord | null;
  trajectory?: TrajectoryStep[];
  trajectory_budget?: TrajectoryBudget | null;
  history?: AuditEvent[];
  prompt_injection_flagged?: boolean;
  provenance?: ProvenanceLabel;
  raw?: Record<string, unknown>;
}

export interface ScenarioInfo {
  id: string;
  name: string;
  part: 'I' | 'II' | 'variant';
  dataset?: 'corrected' | 'original' | 'advanced' | 'variant';
  description: string;
  expected_severity?: string;
  tag?: string;
}

export interface PlatformAlert {
  id: string;
  name: string;
  severity: 'critical' | 'warning' | 'info' | string;
  status: 'firing' | 'ok' | 'resolved' | string;
  metric?: string;
  current_value?: string | number;
  threshold?: string | number;
  description: string;
  fired_at?: string | null;
}

export interface RevisionRecord {
  revision: string;
  repo: string;
  path?: string;
  author: string;
  author_type?: string;
  message: string;
  committed_at: string;
  merged_at?: string | null;
  synced_at?: string | null;
  source?: string;
}

export type ProvenanceLabel = 'implemented' | 'simulated' | 'measured' | 'proposed' | string;

export interface TimeSeriesPoint {
  timestamp: string;
  error_rate: number; // 0..100 %
  burn_rate: number;
  latency_p99_ms?: number | null;
  scrape_gap?: boolean;
}

export interface TimeSeriesThreshold {
  label: string;
  value: number;
  severity?: string;
}

export interface IncidentTimeSeries {
  incident_id: string;
  window_label?: string;
  points: TimeSeriesPoint[];
  scrape_gap_indices: number[];
  thresholds: TimeSeriesThreshold[];
  provenance?: ProvenanceLabel;
}

export interface PirDocument {
  incident_id: string;
  title?: string;
  markdown: string;
  generated_at?: string;
  provenance?: ProvenanceLabel;
  operator_corrections_reused?: number;
}

export interface PipelineComponentStatus {
  name: string;
  reachable: boolean;
  status: string;
  url?: string;
  latency_ms?: number | null;
  detail?: string;
}

export interface PipelineFaultDiagnostic {
  code: string;
  title: string;
  detected: boolean;
  severity?: 'critical' | 'warning' | 'info' | string;
  detail: string;
}

export interface PipelineHealth {
  status: 'healthy' | 'degraded' | 'offline' | string;
  degraded_mode: boolean;
  collector_offline?: boolean;
  components: PipelineComponentStatus[];
  diagnostics: PipelineFaultDiagnostic[];
  worker_heartbeat_age_s?: number | null;
  checked_at?: string;
  provenance?: ProvenanceLabel;
}

export interface CalibrationMetrics {
  total_incidents: number;
  attributed_count?: number;
  confirmed_attribution_count?: number;
  attribution_precision: number; // 0..100 %
  abstention_rate: number; // 0..100 %
  evidence_validity_rate: number; // 0..100 %
  approval_acceptance_rate: number; // 0..100 %
  operator_corrections_reused: number;
  guardrails_triggered: number;
  prompt_injections_flagged: number;
}

export interface ApiErrorBody {
  error: string;
  message: string;
  detail?: string;
}
