import type {
  AdapterConfig,
  AgentStatus,
  ApiErrorBody,
  Attribution,
  AuditEvent,
  AuthAccount,
  AuthSession,
  AuthUser,
  BurnRateWindow,
  CalibrationMetrics,
  ExclusionImpact,
  HealthStatus,
  IncidentDetail,
  IncidentTimeSeries,
  PirDocument,
  PipelineComponentStatus,
  PipelineFaultDiagnostic,
  PipelineHealth,
  PlatformAlert,
  RecoveryPlan,
  RevisionRecord,
  SafetyGateCheck,
  ScenarioInfo,
  ServiceInfo,
  SloConfig,
  SloObservationSummary,
  TimeSeriesPoint,
  TimeSeriesThreshold,
  TrajectoryBudget,
  TrajectoryStep,
} from './types';

const TOKEN_STORAGE_KEY = 'chabagan_auth_token';

export function getStoredToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) {
      sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

export class ApiError extends Error {
  status: number;
  code: string;
  detail: string;
  body: ApiErrorBody | Record<string, unknown>;

  constructor(status: number, body: Record<string, unknown>) {
    const code = String(body.error || body.code || `HTTP_${status}`);
    const message = String(body.message || body.detail || `Request failed with status ${status}`);
    const detail = typeof body.detail === 'string' ? body.detail : '';
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.body = body;
  }
}

export interface RequestContext {
  actor: string;
  role: string;
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  ctx?: RequestContext
): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...(options.body ? { 'Content-Type': 'application/json' } : {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(ctx ? { 'X-Actor': ctx.actor, 'X-Actor-Id': ctx.actor, 'X-Actor-Role': ctx.role } : {}),
    ...((options.headers as Record<string, string>) || {}),
  };

  const res = await fetch(path, { ...options, headers });
  const text = await res.text();
  let parsed: Record<string, unknown> = {};
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = { message: text };
    }
  }

  if (!res.ok) {
    throw new ApiError(res.status, parsed);
  }
  return parsed as unknown as T;
}

// ---------- Defensive Normalizers ----------

function toPct(val: unknown, fallback = 0): number {
  if (typeof val !== 'number' || Number.isNaN(val)) return fallback;
  // Values like 0.9994 (SLI ratio) or 0.05 (error ratio) -> convert only if clearly 0..1 ratio when needed
  return val;
}

function normalizeSliPct(val: unknown): number {
  if (typeof val !== 'number' || Number.isNaN(val)) return 100;
  return val <= 1 && val > 0 ? val * 100 : val;
}

function normalizeRatePct(val: unknown): number {
  if (typeof val !== 'number' || Number.isNaN(val)) return 0;
  return val <= 1 && val > 0 ? val * 100 : val;
}

function normalizeBurnWindows(raw: unknown): BurnRateWindow[] {
  const arr = Array.isArray(raw) ? raw : [];
  if (arr.length === 0) {
    return [
      { tier: 1, name: 'Tier 1 (Page)', long_window: '1h', short_window: '5m', threshold: 14.4, burn_rate: 0, exhaustion_window: '~2d', severity: 'page', firing: false },
      { tier: 2, name: 'Tier 2 (Page)', long_window: '6h', short_window: '30m', threshold: 6.0, burn_rate: 0, exhaustion_window: '~5d', severity: 'page', firing: false },
      { tier: 3, name: 'Tier 3 (Ticket)', long_window: '1d', short_window: '2h', threshold: 3.0, burn_rate: 0, exhaustion_window: '~10d', severity: 'ticket', firing: false },
      { tier: 4, name: 'Tier 4 (Log)', long_window: '3d', short_window: '6h', threshold: 1.0, burn_rate: 0, exhaustion_window: '~30d', severity: 'log', firing: false },
    ];
  }
  return arr.map((w: Record<string, unknown>, idx: number) => {
    const threshold = Number(w.threshold_factor ?? w.threshold ?? w.factor ?? w.burn_rate_threshold ?? [14.4, 6, 3, 1][idx] ?? 1);
    const shortBr = w.short_burn_rate != null ? Number(w.short_burn_rate) : undefined;
    const longBr = w.long_burn_rate != null ? Number(w.long_burn_rate) : undefined;
    const burnRate = Number(w.burn_rate ?? w.current_burn_rate ?? shortBr ?? longBr ?? w.value ?? 0);
    return {
      tier: Number(w.tier ?? idx + 1),
      name: String(w.name ?? `Tier ${w.tier ?? idx + 1}`),
      long_window: String(w.long_window ?? ['1h', '6h', '1d', '3d'][idx] ?? '1h'),
      short_window: String(w.short_window ?? ['5m', '30m', '2h', '6h'][idx] ?? '5m'),
      threshold,
      burn_rate: burnRate,
      long_burn_rate: longBr,
      short_burn_rate: shortBr,
      exhaustion_window: String(w.exhaustion_window ?? w.budget_exhaustion ?? ['~2d', '~5d', '~10d', '~30d'][idx] ?? ''),
      severity: String(w.action ?? w.severity ?? (threshold >= 6 ? 'page' : threshold >= 3 ? 'ticket' : 'log')),
      firing: Boolean(w.firing ?? w.breached ?? burnRate >= threshold),
      window_eligible: w.window_eligible !== undefined ? Boolean(w.window_eligible) : true,
    };
  });
}

function normalizeExclusions(raw: unknown): ExclusionImpact[] {
  const arr = Array.isArray(raw) ? raw : [];
  return arr.map((e: Record<string, unknown>) => ({
    rule_id: String(e.rule_id ?? e.id ?? e.rule ?? 'unknown'),
    rule_name: String(e.rule_name ?? e.name ?? e.rule_id ?? e.id ?? 'Exclusion'),
    removed_requests: Number(e.removed_total ?? e.removed_requests ?? e.removed_count ?? e.count ?? 0),
    removed_errors: Number(e.removed_errors ?? e.errors_removed ?? e.removed_count ?? 0),
    recomputed_sli_without:
      e.sli_without_rule != null
        ? normalizeSliPct(Number(e.sli_without_rule))
        : e.recomputed_sli_without != null
          ? normalizeSliPct(Number(e.recomputed_sli_without))
          : e.sli_without != null
            ? normalizeSliPct(Number(e.sli_without))
            : undefined,
    recomputed_error_rate_without:
      e.error_rate_without_rule != null
        ? normalizeRatePct(Number(e.error_rate_without_rule))
        : e.recomputed_error_rate_without != null
          ? normalizeRatePct(Number(e.recomputed_error_rate_without))
          : undefined,
    description: e.description ? String(e.description) : undefined,
  }));
}

export function normalizeSloSummary(raw: unknown): SloObservationSummary | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  const rawTotal = Number(r.raw_total ?? r.raw_total_requests ?? r.total_requests ?? 0);
  const rawErr = Number(r.raw_errors ?? r.raw_error_requests ?? 0);
  const uvTotal = Number(r.user_visible_total ?? r.eligible_requests ?? rawTotal);
  const uvErr = Number(r.user_visible_errors ?? r.eligible_errors ?? 0);

  const edgeSli =
    r.sli != null
      ? normalizeSliPct(Number(r.sli))
      : r.edge_sli != null
        ? normalizeSliPct(Number(r.edge_sli))
        : uvTotal > 0
          ? ((uvTotal - uvErr) / uvTotal) * 100
          : 100;

  const rawErrRate =
    r.raw_error_rate != null
      ? normalizeRatePct(Number(r.raw_error_rate))
      : rawTotal > 0
        ? (rawErr / rawTotal) * 100
        : 0;

  const uvErrRate =
    r.user_visible_error_rate != null
      ? normalizeRatePct(Number(r.user_visible_error_rate))
      : uvTotal > 0
        ? (uvErr / uvTotal) * 100
        : 0;

  const objective =
    r.objective != null ? normalizeSliPct(Number(r.objective)) : 99.9;

  let remaining = 100;
  if (r.error_budget_remaining_pct != null) {
    remaining = Number(r.error_budget_remaining_pct);
  } else if (r.error_budget_remaining_fraction != null) {
    const totalFrac = Number(r.error_budget_total_fraction ?? Math.max(1 - objective / 100, 0.0001));
    const remFrac = Number(r.error_budget_remaining_fraction);
    remaining = totalFrac > 0 ? (remFrac <= 1 && remFrac <= totalFrac * 1.05 ? (remFrac / totalFrac) * 100 : remFrac * 100) : remFrac * 100;
  } else if (r.budget_remaining_pct != null) {
    remaining = Number(r.budget_remaining_pct);
  }

  let retryAmp = 1.0;
  if (typeof r.retry_amplification === 'number') {
    retryAmp = r.retry_amplification;
  } else if (r.retry_amplification && typeof r.retry_amplification === 'object') {
    const ra = r.retry_amplification as Record<string, unknown>;
    const vals = Object.values(ra).filter((v): v is number => typeof v === 'number');
    retryAmp = Number(ra.factor ?? ra.amplification_factor ?? ra.ratio ?? (vals.length ? Math.max(...vals) : 1.0));
  } else if (r.retry_amplification_factor != null) {
    retryAmp = Number(r.retry_amplification_factor);
  }

  const burn5m =
    r.burn_rate != null
      ? Number(r.burn_rate)
      : r.burn_rate_5m != null
        ? Number(r.burn_rate_5m)
        : undefined;

  return {
    service: r.service ? String(r.service) : undefined,
    edge_sli: edgeSli,
    raw_error_rate: rawErrRate,
    user_visible_error_rate: uvErrRate,
    internal_error_rate:
      r.internal_error_rate != null ? normalizeRatePct(Number(r.internal_error_rate)) : undefined,
    raw_total_requests: rawTotal,
    raw_error_requests: rawErr,
    user_visible_total: uvTotal,
    user_visible_errors: uvErr,
    retry_amplification: retryAmp,
    error_budget_remaining_pct: Math.max(0, Math.min(100, remaining)),
    error_budget_consumed_pct:
      r.error_budget_consumed_pct != null
        ? Number(r.error_budget_consumed_pct)
        : Math.max(0, 100 - Math.max(0, Math.min(100, remaining))),
    objective,
    window_days: Number(r.window_days ?? 30),
    burn_rate_5m: burn5m,
    burn_windows: normalizeBurnWindows(r.burn_rate_tiers ?? r.burn_windows ?? r.burn_rates ?? r.windows ?? r.tiers),
    exclusion_impacts: normalizeExclusions(r.exclusions ?? r.exclusion_impacts ?? r.per_rule_exclusions),
    p99_latency_ms: r.latency_p99_ms != null ? Number(r.latency_p99_ms) : r.p99_latency_ms != null ? Number(r.p99_latency_ms) : null,
    scrape_gap_detected: Boolean(r.scrape_gap_detected ?? Number(r.scrape_gaps_detected ?? 0) > 0),
    counter_reset_handled: Boolean(r.counter_reset_handled ?? Number(r.counter_resets_detected ?? 0) > 0),
    canary_error_rate: r.canary_error_rate != null ? normalizeRatePct(Number(r.canary_error_rate)) : null,
    shed_rate_pct: r.shed_rate_pct != null ? normalizeRatePct(Number(r.shed_rate_pct)) : r.shed_rate != null ? normalizeRatePct(Number(r.shed_rate)) : null,
    provenance: r.provenance ? String(r.provenance) : 'measured',
  };
}

function normalizeSafetyGates(raw: unknown): SafetyGateCheck[] {
  const arr = Array.isArray(raw) ? raw : [];
  return arr.map((g: Record<string, unknown>, idx: number) => {
    const passed = Boolean(
      g.passed !== undefined
        ? g.passed
        : g.ok !== undefined
          ? g.ok
          : g.status === 'pass' || g.verdict === 'pass'
    );
    const isPending = !passed && (g.status === 'pending' || g.severity === 'warn');
    let gateStatus: SafetyGateCheck['status'] = 'block';
    let gateSeverity: SafetyGateCheck['severity'] = 'block';
    if (passed) {
      gateStatus = 'pass';
      gateSeverity = 'pass';
    } else if (isPending) {
      gateStatus = 'pending';
      gateSeverity = 'warn';
    }
    const errCode = typeof g.error_code === 'string' ? g.error_code : null;
    return {
      gate: String(g.gate ?? g.name ?? g.id ?? `gate_${idx}`),
      label: String(g.label ?? g.gate ?? g.name ?? `Gate ${idx + 1}`),
      passed,
      blocked: !passed && !isPending,
      status: gateStatus,
      severity: gateSeverity,
      reason: String(g.reason ?? g.message ?? (passed ? 'Check passed' : 'Blocked by safety policy')),
      error_code: errCode,
    };
  });
}

function normalizePlan(raw: unknown): RecoveryPlan | null {
  if (!raw || typeof raw !== 'object') return null;
  const p = raw as Record<string, unknown>;
  const actionsRaw = Array.isArray(p.actions) ? p.actions : [];
  return {
    plan_id: String(p.plan_id ?? p.id ?? 'PLAN-001'),
    status: String(p.status ?? 'PROPOSED'),
    created_at: p.created_at ? String(p.created_at) : undefined,
    recommended_action: p.recommended_action ? String(p.recommended_action) : undefined,
    summary: p.summary ? String(p.summary) : undefined,
    actions: actionsRaw.map((a: Record<string, unknown>, idx: number) => ({
      action_id: String(a.action_id ?? a.id ?? `ACT-${String(idx + 1).padStart(3, '0')}`),
      action: String(a.action ?? a.type ?? a.kind ?? 'escalate'),
      ladder_rank: a.ladder_rank != null ? Number(a.ladder_rank) : undefined,
      target: String(a.target ?? 'unknown'),
      description: a.description ? String(a.description) : undefined,
      idempotency_class: String(a.idempotency_class ?? 'idempotent'),
      reversible: Boolean(a.reversible ?? true),
      blast_radius: a.blast_radius ? String(a.blast_radius) : undefined,
      requires_approval: Boolean(a.requires_approval ?? true),
      auto_eligible: Boolean(a.auto_eligible ?? false),
      status: String(a.status ?? 'PENDING'),
      idempotency_key: String(a.idempotency_key ?? `${p.plan_id ?? 'plan'}-${a.action_id ?? idx}`),
      executed_at: a.executed_at ? String(a.executed_at) : null,
      outcome: a.outcome ? String(a.outcome) : null,
      replayed_count: Number(a.replayed_count ?? 0),
      parameters: (a.parameters && typeof a.parameters === 'object') ? (a.parameters as Record<string, unknown>) : undefined,
      evidence_ids: Array.isArray(a.evidence_ids) ? (a.evidence_ids as unknown[]).map(String) : undefined,
      compensation_action: a.compensation_action ? String(a.compensation_action) : undefined,
    })),
    rationale: p.rationale ? String(p.rationale) : undefined,
    created_by: p.created_by ? String(p.created_by) : undefined,
    edited_by: p.edited_by ? String(p.edited_by) : null,
    edit_notes: Array.isArray(p.edit_notes) ? (p.edit_notes as unknown[]).map((n) => (typeof n === 'string' ? n : JSON.stringify(n))) : [],
    safety_gates: normalizeSafetyGates(p.safety_gates ?? p.safety_checks ?? p.gates),
    approved_by: p.approved_by ? String(p.approved_by) : null,
    approved_at: p.approved_at ? String(p.approved_at) : null,
    rejected_by: p.rejected_by ? String(p.rejected_by) : null,
    rejection_reason: p.rejection_reason ? String(p.rejection_reason) : null,
    provenance: p.provenance ? String(p.provenance) : 'proposed',
  };
}

function normalizeAttribution(raw: unknown): Attribution | null {
  if (!raw || typeof raw !== 'object') return null;
  const a = raw as Record<string, unknown>;
  const refsRaw = Array.isArray(a.evidence_refs ?? a.evidence) ? (a.evidence_refs ?? a.evidence) as Record<string, unknown>[] : [];
  const ruledRaw = Array.isArray(a.ruled_out ?? a.ruled_out_alternatives) ? (a.ruled_out ?? a.ruled_out_alternatives) as unknown[] : [];
  return {
    object_kind: a.object_kind ? String(a.object_kind) : null,
    object_name: a.object_name ? String(a.object_name) : null,
    field: a.field ? String(a.field) : null,
    previous_value: a.previous_value != null ? String(a.previous_value) : null,
    current_value: a.current_value != null ? String(a.current_value) : null,
    change_event: a.change_event ? String(a.change_event) : null,
    change_source: a.change_source ? String(a.change_source) : null,
    change_author: a.change_author ? String(a.change_author) : null,
    change_timestamp: a.change_timestamp ? String(a.change_timestamp) : null,
    change_message: a.change_message ? String(a.change_message) : null,
    mechanism: a.mechanism ? String(a.mechanism) : null,
    discriminator: a.discriminator ? String(a.discriminator) : null,
    response_flags: a.response_flags ? String(a.response_flags) : null,
    reporter: a.reporter ? String(a.reporter) : null,
    narrative: a.narrative ?? a.explanation ?? a.summary ? String(a.narrative ?? a.explanation ?? a.summary) : null,
    confirmed: Boolean(a.confirmed ?? false),
    confirmed_by: a.confirmed_by ? String(a.confirmed_by) : null,
    needs_review: Boolean(a.needs_review ?? false),
    confidence_label: a.confidence_label ? String(a.confidence_label) : null,
    evidence_refs: refsRaw.map((e, i) => ({
      id: String(e.id ?? e.ref_id ?? `EV-${i + 1}`),
      kind: String(e.kind ?? e.type ?? 'metric'),
      source: e.source ? String(e.source) : undefined,
      summary: String(e.summary ?? e.detail ?? e.message ?? JSON.stringify(e)),
      timestamp: e.timestamp ? String(e.timestamp) : undefined,
      labels: (e.labels as Record<string, unknown>) || undefined,
      evidence_label: e.evidence_label ? String(e.evidence_label) : undefined,
    })),
    ruled_out: ruledRaw.map((r) => (typeof r === 'string' ? r : JSON.stringify(r))),
    prompt_injection_detected: Boolean(a.prompt_injection_detected ?? a.prompt_injection_flagged ?? false),
    prompt_injection_details: a.prompt_injection_details ? String(a.prompt_injection_details) : null,
    provenance: a.provenance ? String(a.provenance) : 'implemented',
  };
}

function normalizeTrajectory(raw: unknown): TrajectoryStep[] {
  const arr = Array.isArray(raw) ? raw : [];
  return arr.map((s: Record<string, unknown>, i: number) => {
    const meta = (s.metadata && typeof s.metadata === 'object' ? s.metadata : {}) as Record<string, unknown>;
    const verdictsList: Record<string, unknown>[] = Array.isArray(s.guardrail_verdicts ?? s.guardrails)
      ? ((s.guardrail_verdicts ?? s.guardrails) as Record<string, unknown>[])
      : s.guardrail_verdict && typeof s.guardrail_verdict === 'object'
        ? [s.guardrail_verdict as Record<string, unknown>]
        : [];

    const promptTok =
      s.prompt_tokens != null
        ? Number(s.prompt_tokens)
        : meta.prompt_tokens != null
          ? Number(meta.prompt_tokens)
          : meta.prompt_eval_count != null
            ? Number(meta.prompt_eval_count)
            : null;
    const compTok =
      s.completion_tokens != null
        ? Number(s.completion_tokens)
        : meta.completion_tokens != null
          ? Number(meta.completion_tokens)
          : meta.eval_count != null
            ? Number(meta.eval_count)
            : null;
    const totalTok =
      s.tokens_used != null
        ? Number(s.tokens_used)
        : promptTok != null || compTok != null
          ? (promptTok ?? 0) + (compTok ?? 0)
          : undefined;

    const dur =
      s.duration_ms != null
        ? Number(s.duration_ms)
        : meta.duration_ms != null
          ? Number(meta.duration_ms)
          : meta.latency_ms != null
            ? Number(meta.latency_ms)
            : undefined;

    const modelName = s.model ?? meta.model ?? meta.llm_model ?? null;

    return {
      step: Number(s.step ?? s.step_number ?? i + 1),
      timestamp: s.timestamp ? String(s.timestamp) : undefined,
      stage: s.stage ? String(s.stage) : undefined,
      actor: s.actor ? String(s.actor) : undefined,
      tool: String(s.tool ?? s.tool_name ?? s.action ?? 'reasoning'),
      args: (s.args ?? s.arguments ?? s.input ?? s.input_summary) as Record<string, unknown> | string | undefined,
      result: s.result ?? s.output ?? s.output_summary,
      guardrail_verdicts: verdictsList.map((v) => ({
        layer: String(v.layer ?? v.kind ?? 'policy'),
        passed: Boolean(v.passed ?? v.allowed ?? v.verdict === 'pass'),
        code: v.code ?? v.error_code ? String(v.code ?? v.error_code) : undefined,
        reason: String(v.reason ?? v.message ?? ''),
      })),
      model: modelName ? String(modelName) : null,
      reasoning_summary: meta.reasoning_summary ? String(meta.reasoning_summary) : null,
      model_thinking: meta.model_thinking ? String(meta.model_thinking) : null,
      model_output: meta.model_output ? String(meta.model_output) : null,
      prompt_tokens: promptTok,
      completion_tokens: compTok,
      tokens_used: totalTok,
      duration_ms: dur,
      fault_code: s.fault_code ?? meta.fault_code ? String(s.fault_code ?? meta.fault_code) : null,
    };
  });
}

export function normalizeIncident(raw: Record<string, unknown>): IncidentDetail {
  const plansRaw = Array.isArray(raw.plans) ? raw.plans : [];
  const primaryPlan = normalizePlan(raw.active_plan ?? raw.plan ?? plansRaw[plansRaw.length - 1]);
  if (primaryPlan && primaryPlan.safety_gates.length === 0 && Array.isArray(raw.guardrail_verdicts)) {
    primaryPlan.safety_gates = normalizeSafetyGates(
      (raw.guardrail_verdicts as Record<string, unknown>[]).map((v) => ({
        gate: v.layer ?? 'safety_gate',
        label: String(v.layer ?? 'Safety Gate').replace(/_/g, ' '),
        passed: Boolean(v.allowed ?? v.passed),
        reason: String(v.reason ?? ''),
      }))
    );
  }
  const historyRaw = Array.isArray(raw.history ?? raw.audit_events)
    ? ((raw.history ?? raw.audit_events) as Record<string, unknown>[])
    : [];
  const trajBudgetRaw = raw.trajectory_budget ?? raw.budget_usage;
  let trajectoryBudget: TrajectoryBudget | null = null;
  if (trajBudgetRaw && typeof trajBudgetRaw === 'object') {
    const b = trajBudgetRaw as Record<string, unknown>;
    trajectoryBudget = {
      steps_used: Number(b.steps_used ?? b.steps ?? 0),
      steps_max: Number(b.steps_max ?? b.max_agent_steps ?? 12),
      tool_calls_used: Number(b.tool_calls_used ?? b.tool_calls ?? 0),
      tool_calls_max: Number(b.tool_calls_max ?? b.max_tool_calls ?? 30),
      tokens_used: Number(b.tokens_used ?? b.tokens ?? 0),
      tokens_max: Number(b.tokens_max ?? b.max_tokens ?? 60000),
      identical_plans_used: Number(b.identical_plans_used ?? b.identical_plans ?? 0),
      identical_plans_max: Number(b.identical_plans_max ?? b.max_identical_plans ?? 2),
      actions_per_hour_used: b.actions_per_hour_used != null ? Number(b.actions_per_hour_used) : undefined,
      actions_per_hour_max: b.actions_per_hour_max != null ? Number(b.actions_per_hour_max) : 3,
    };
  }

  return {
    id: String(raw.id ?? raw.incident_id ?? 'INC-UNKNOWN'),
    scenario_id: raw.scenario_id ?? raw.scenario ? String(raw.scenario_id ?? raw.scenario) : undefined,
    dataset: raw.dataset ? String(raw.dataset) : undefined,
    service: String(raw.service ?? 'payments-api'),
    title: String(raw.title ?? raw.summary ?? `Incident on ${raw.service ?? 'payments-api'}`),
    summary: raw.summary ? String(raw.summary) : undefined,
    severity: (String(raw.severity ?? 'UNATTRIBUTED').toUpperCase() as IncidentDetail['severity']),
    status: (String(raw.status ?? 'DETECTED').toUpperCase() as IncidentDetail['status']),
    created_at: String(raw.created_at ?? raw.detected_at ?? new Date().toISOString()),
    updated_at: raw.updated_at ? String(raw.updated_at) : undefined,
    slo: normalizeSloSummary(raw.slo_evaluation ?? raw.slo ?? raw.indicator ?? raw.burn_rate_result ?? raw.observation),
    blast_radius: (raw.blast_radius as IncidentDetail['blast_radius']) || null,
    attribution: normalizeAttribution(raw.attribution),
    ai: ((raw.metadata as Record<string, unknown> | undefined)?.ai as IncidentDetail['ai']) ?? null,
    plan_options: ((raw.metadata as Record<string, unknown> | undefined)?.plan_options as IncidentDetail['plan_options']) ?? null,
    plan: primaryPlan,
    plans: plansRaw.map((p) => normalizePlan(p)).filter(Boolean) as RecoveryPlan[],
    verification:
      ((raw.verification ??
        (Array.isArray(raw.verifications) && raw.verifications.length
          ? raw.verifications.at(-1)
          : null)) as IncidentDetail['verification']) || null,
    trajectory: normalizeTrajectory(raw.trajectory ?? raw.agent_trajectory),
    trajectory_budget: trajectoryBudget,
    history: historyRaw.map((h, i) => ({
      event_id: String(h.event_id ?? h.id ?? `EVT-${i}`),
      seq: h.seq != null ? Number(h.seq) : i + 1,
      entity_id: h.entity_id ? String(h.entity_id) : undefined,
      incident_id: h.incident_id ? String(h.incident_id) : undefined,
      event_type: String(h.event_type ?? h.type ?? 'event'),
      actor: String(h.actor ?? 'system'),
      role: h.role ? String(h.role) : undefined,
      timestamp: String(h.timestamp ?? h.created_at ?? new Date().toISOString()),
      message: h.message ? String(h.message) : undefined,
      payload: (h.payload ?? h.details ?? h.data) as Record<string, unknown> | undefined,
    })),
    prompt_injection_flagged: Boolean(
      raw.prompt_injection_flagged ??
        (raw.attribution as Record<string, unknown> | undefined)?.prompt_injection_detected ??
        false
    ),
    provenance:
      typeof raw.provenance === 'string'
        ? raw.provenance
        : raw.provenance && typeof raw.provenance === 'object'
          ? String((raw.provenance as Record<string, unknown>).telemetry ?? (raw.provenance as Record<string, unknown>).slo_evaluation ?? 'implemented')
          : 'implemented',
    raw,
  };
}

// ---------- API Methods ----------

export interface GitopsCheck {
  name: string;
  state: string;
  url?: string;
}

export interface GitopsFileDiff {
  filename?: string;
  status?: string;
  additions?: number;
  deletions?: number;
  patch?: string;
}

export interface GitopsCommitInfo {
  sha?: string;
  message?: string;
  author?: string;
  date?: string;
  html_url?: string;
  files?: GitopsFileDiff[];
  error?: string;
}

export interface GitopsActionStatus {
  agent_diff?: string;
  agent_commit_sha?: string;
  fix_commits?: GitopsCommitInfo[];
  fix_files?: GitopsFileDiff[];
  cause?: GitopsCommitInfo;
  code_error?: string;
  head_sha?: string;
  plan_id: string;
  action_id: string;
  repo: string;
  branch: string;
  pr_number?: number;
  pr_url?: string;
  title?: string;
  pr_state?: string;
  merged?: boolean;
  merged_at?: string | null;
  merged_by?: string | null;
  merge_commit_sha?: string | null;
  checks?: GitopsCheck[];
  checks_passed?: boolean;
  controller?: { name?: string; synced_revision?: string; last_sync_at?: string; self_heal?: boolean; error?: string };
  sync_confirmed?: boolean;
  error?: string;
}

export interface GitopsStatus {
  incident_id: string;
  remediation_adapter: string;
  actions: GitopsActionStatus[];
}

export const api = {
  async getAuthAccounts(): Promise<AuthAccount[]> {
    const res = await request<unknown>('/auth/accounts');
    const arr = Array.isArray(res)
      ? res
      : ((res as Record<string, unknown>).accounts ?? []) as Record<string, unknown>[];
    return arr.map((a) => ({
      username: String(a.username ?? a.actor_id ?? a.role ?? ''),
      actor_id: a.actor_id ? String(a.actor_id) : undefined,
      display_name: String(a.display_name ?? a.label ?? a.username ?? 'Operator'),
      role: String(a.role ?? 'sre-oncall'),
      team: a.team ? String(a.team) : undefined,
      permissions: (a.permissions as AuthAccount['permissions']) ?? {},
      demo_hint: a.demo_hint ? String(a.demo_hint) : undefined,
    }));
  },

  async login(username: string, password: string): Promise<AuthSession> {
    const res = await request<Record<string, unknown>>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    });
    const token = String(res.access_token ?? res.token ?? '');
    if (token) setStoredToken(token);
    const u = (res.user ?? res) as Record<string, unknown>;
    const user: AuthUser = {
      actor_id: String(u.actor_id ?? u.username ?? username),
      username: String(u.username ?? username),
      display_name: String(u.display_name ?? u.username ?? username),
      role: String(u.role ?? 'sre-oncall'),
      team: u.team ? String(u.team) : undefined,
      owns_team: u.owns_team ? String(u.owns_team) : undefined,
      permissions: (u.permissions as AuthUser['permissions']) ?? {},
    };
    return {
      access_token: token,
      expires_at: res.expires_at ? String(res.expires_at) : undefined,
      user,
    };
  },

  async getMe(): Promise<AuthUser> {
    const res = await request<Record<string, unknown>>('/auth/me');
    const u = (res.user ?? res) as Record<string, unknown>;
    return {
      actor_id: String(u.actor_id ?? u.username ?? 'operator'),
      username: u.username ? String(u.username) : undefined,
      display_name: String(u.display_name ?? u.actor_id ?? 'Operator'),
      role: String(u.role ?? 'sre-oncall'),
      team: u.team ? String(u.team) : undefined,
      owns_team: u.owns_team ? String(u.owns_team) : undefined,
      permissions: (u.permissions as AuthUser['permissions']) ?? {},
    };
  },

  async logout(): Promise<void> {
    try {
      await request('/auth/logout', { method: 'POST' });
    } catch {
      // ignore if token already expired
    } finally {
      setStoredToken(null);
    }
  },

  async getHealth(): Promise<HealthStatus> {
    try {
      const [h, r] = await Promise.all([
        fetch('/healthz').then((res) => res.json().catch(() => ({ status: res.ok ? 'ok' : 'error' }))),
        fetch('/readyz').then((res) => ({ ok: res.ok, body: res.json().catch(() => ({})) })),
      ]);
      const readyBody = await r.body;
      return {
        healthy: true,
        ready: r.ok,
        status: String(h.status ?? 'ok'),
        instance_id: h.instance_id ? String(h.instance_id) : undefined,
        db_ok: readyBody?.db_ok ?? r.ok,
        details: h,
      };
    } catch {
      return { healthy: false, ready: false, status: 'offline' };
    }
  },

  async getServices(): Promise<ServiceInfo[]> {
    const res = await request<unknown>('/services');
    const raw = Array.isArray(res) ? res : ((res as Record<string, unknown>).services as unknown[]) ?? [];
    return (raw as Record<string, unknown>[]).map((r) => ({
      name: String(r.name ?? r.id ?? 'unknown-service'),
      owner: String(r.owner ?? r.team ?? 'TEAM-PLATFORM'),
      edge_path: Boolean(r.edge_path ?? false),
      tier: r.tier ? String(r.tier) : r.measured_at ? String(r.measured_at) : undefined,
      repo: r.repo ? String(r.repo) : undefined,
    }));
  },

  async getLiveMeshState(): Promise<Record<string, unknown>> {
    try {
      return await request<Record<string, unknown>>('/mesh/live/state');
    } catch {
      return { connected: false };
    }
  },

  async getIncidentGitops(id: string): Promise<GitopsStatus> {
    return request<GitopsStatus>(`/incidents/${encodeURIComponent(id)}/gitops`);
  },

  async mergeGitopsPr(
    id: string,
    body: { action_id: string; code: string; reason?: string }
  ): Promise<Record<string, unknown>> {
    return request<Record<string, unknown>>(`/incidents/${encodeURIComponent(id)}/gitops/merge`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },

  async triggerLiveMeshChaos(fault: 'connection-pool' | 'canary-fail' | 'latency'): Promise<Record<string, unknown>> {
    return request<Record<string, unknown>>(`/mesh/live/chaos/${fault}`, { method: 'POST' });
  },

  async executeLiveMeshRollback(): Promise<Record<string, unknown>> {
    return request<Record<string, unknown>>('/mesh/live/rollback', { method: 'POST' });
  },

  async getSlo(): Promise<SloConfig[]> {
    const res = await request<unknown>('/slo');
    const rawObj = res as Record<string, unknown>;
    const rawContainer = Array.isArray(res)
      ? res
      : rawObj.slos ?? rawObj.services ?? [res];
    const arr = Array.isArray(rawContainer)
      ? rawContainer
      : rawContainer && typeof rawContainer === 'object'
        ? Object.values(rawContainer as Record<string, unknown>)
        : [];
    return arr.map((s: unknown) => {
      const r = s as Record<string, unknown>;
      const excl = Array.isArray(r.exclusions) ? r.exclusions : [];
      return {
        service: String(r.service ?? 'payments-api'),
        objective: normalizeSliPct(Number(r.objective ?? 99.9)),
        window_days: Number(r.window_days ?? 30),
        page_threshold: Number(r.page_threshold ?? 14.4),
        mode: (r.mode === 'timeslices' ? 'timeslices' : 'occurrences') as 'occurrences' | 'timeslices',
        exclusions: excl.map((e: unknown) => {
          if (typeof e === 'string') return { id: e, name: e, enabled: true };
          const er = e as Record<string, unknown>;
          return {
            id: String(er.id ?? er.rule_id ?? er.name ?? 'rule'),
            name: String(er.name ?? er.id ?? 'Rule'),
            description: er.description ? String(er.description) : undefined,
            enabled: Boolean(er.enabled ?? true),
          };
        }),
      };
    });
  },

  async updateSlo(payload: Partial<SloConfig> & { service: string }, ctx: RequestContext): Promise<unknown> {
    const body: Record<string, unknown> = { ...payload };
    if (typeof payload.objective === 'number' && payload.objective > 1) {
      body.objective = payload.objective / 100;
    }
    if (payload.mode) {
      body.budgeting_method = payload.mode;
    }
    return request('/slo', { method: 'PUT', body: JSON.stringify(body) }, ctx);
  },

  async getObservations(params?: { service?: string; window?: string }): Promise<Record<string, unknown>> {
    const qs = new URLSearchParams();
    if (params?.service) qs.set('service', params.service);
    if (params?.window) qs.set('window', params.window);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<Record<string, unknown>>(`/observations${suffix}`);
  },

  async getIncidents(filters?: { severity?: string; status?: string; service?: string }): Promise<IncidentDetail[]> {
    const qs = new URLSearchParams();
    if (filters?.severity && filters.severity !== 'ALL') qs.set('severity', filters.severity);
    if (filters?.status && filters.status !== 'ALL') qs.set('status', filters.status);
    if (filters?.service) qs.set('service', filters.service);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    const res = await request<unknown>(`/incidents${suffix}`);
    const arr = Array.isArray(res)
      ? res
      : ((res as Record<string, unknown>).incidents ?? (res as Record<string, unknown>).items ?? []) as Record<string, unknown>[];
    return arr.map(normalizeIncident);
  },

  async getIncident(id: string): Promise<IncidentDetail> {
    const res = await request<Record<string, unknown>>(`/incidents/${encodeURIComponent(id)}`);
    return normalizeIncident(res);
  },

  async submitAttribution(
    id: string,
    body: Record<string, unknown>,
    ctx: RequestContext
  ): Promise<IncidentDetail> {
    const confirm =
      body.confirm !== undefined
        ? Boolean(body.confirm)
        : body.decision === 'decline' || body.needs_review === true
          ? false
          : true;
    const res = await request<Record<string, unknown>>(
      `/incidents/${encodeURIComponent(id)}/attribution`,
      { method: 'POST', body: JSON.stringify({ ...body, confirm, actor: ctx.actor }) },
      ctx
    );
    return normalizeIncident((res.incident as Record<string, unknown>) || res);
  },

  async patchIncident(
    id: string,
    body: { severity?: string; status?: string; move_to_review?: boolean; reason: string },
    ctx: RequestContext
  ): Promise<IncidentDetail> {
    const payload = {
      ...body,
      move_to_review: body.move_to_review ?? body.status === 'NEEDS_REVIEW',
      actor: ctx.actor,
    };
    const res = await request<Record<string, unknown>>(
      `/incidents/${encodeURIComponent(id)}`,
      { method: 'PATCH', body: JSON.stringify(payload) },
      ctx
    );
    return normalizeIncident((res.incident as Record<string, unknown>) || res);
  },

  async createPlan(id: string, body: Record<string, unknown>, ctx: RequestContext): Promise<unknown> {
    return request(
      `/incidents/${encodeURIComponent(id)}/plans`,
      { method: 'POST', body: JSON.stringify({ ...body, actor: ctx.actor }) },
      ctx
    );
  },

  async submitApproval(
    id: string,
    body: {
      plan_id?: string;
      action_id?: string;
      decision: 'approve' | 'reject' | 'escalate';
      reason?: string;
    },
    ctx: RequestContext
  ): Promise<unknown> {
    return request(
      `/incidents/${encodeURIComponent(id)}/approvals`,
      { method: 'POST', body: JSON.stringify({ ...body, actor: ctx.actor, role: ctx.role }) },
      ctx
    );
  },

  async executeAction(
    id: string,
    body: {
      plan_id: string;
      action_id: string;
      action: string;
      target: string;
      idempotency_key: string;
    },
    ctx: RequestContext
  ): Promise<Record<string, unknown>> {
    return request<Record<string, unknown>>(
      `/incidents/${encodeURIComponent(id)}/actions`,
      { method: 'POST', body: JSON.stringify({ ...body, actor: ctx.actor }) },
      ctx
    );
  },

  async submitVerification(
    id: string,
    body: {
      verified: boolean;
      cause_removed: boolean;
      symptom_resolved: boolean;
      notes?: string;
    },
    ctx: RequestContext
  ): Promise<unknown> {
    return request(
      `/incidents/${encodeURIComponent(id)}/verification`,
      { method: 'POST', body: JSON.stringify({ ...body, actor: ctx.actor }) },
      ctx
    );
  },

  async measureVerification(
    id: string,
    ctx: RequestContext
  ): Promise<{
    verified: boolean;
    cause_removed: boolean;
    symptom_resolved: boolean;
    post_burn_rate?: number | null;
    notes?: string;
    recommended_next_step?: string;
  }> {
    return request(
      `/incidents/${encodeURIComponent(id)}/verification`,
      { method: 'POST', body: JSON.stringify({ auto: true, actor: ctx.actor }) },
      ctx
    );
  },

  async dismissIncident(id: string, reason: string, ctx: RequestContext): Promise<unknown> {
    return request(
      `/incidents/${encodeURIComponent(id)}/dismiss`,
      { method: 'POST', body: JSON.stringify({ reason, actor: ctx.actor }) },
      ctx
    );
  },

  async closeIncident(
    id: string,
    body: { recovery_summary?: string; budget_consumed_pct?: number; notes?: string },
    ctx: RequestContext
  ): Promise<unknown> {
    return request(
      `/incidents/${encodeURIComponent(id)}/closure`,
      { method: 'POST', body: JSON.stringify({ ...body, actor: ctx.actor }) },
      ctx
    );
  },

  async getRevisions(repoPath?: string): Promise<RevisionRecord[]> {
    const suffix = repoPath ? `?path=${encodeURIComponent(repoPath)}` : '';
    const res = await request<unknown>(`/revisions${suffix}`);
    const arr = Array.isArray(res)
      ? res
      : ((res as Record<string, unknown>).revisions ?? []) as Record<string, unknown>[];
    return arr.map((r) => ({
      revision: String(r.revision ?? r.commit ?? r.id ?? ''),
      repo: String(r.repo ?? r.repository ?? 'infra/mesh'),
      path: r.path ? String(r.path) : undefined,
      author: String(r.author ?? 'unknown'),
      author_type: r.author_type ? String(r.author_type) : undefined,
      message: String(r.message ?? ''),
      committed_at: String(r.committed_at ?? r.timestamp ?? ''),
      merged_at: r.merged_at ? String(r.merged_at) : null,
      synced_at: r.synced_at ? String(r.synced_at) : null,
      source: r.source ? String(r.source) : 'git',
    }));
  },

  async getHistory(entityId: string): Promise<AuditEvent[]> {
    const res = await request<unknown>(`/history/${encodeURIComponent(entityId)}`);
    const arr = Array.isArray(res)
      ? res
      : ((res as Record<string, unknown>).history ?? (res as Record<string, unknown>).events ?? []) as Record<string, unknown>[];
    return arr.map((h, i) => ({
      event_id: String(h.event_id ?? h.id ?? `EVT-${i}`),
      seq: h.seq != null ? Number(h.seq) : i + 1,
      entity_id: h.entity_id ? String(h.entity_id) : entityId,
      event_type: String(h.event_type ?? h.type ?? 'event'),
      actor: String(h.actor ?? 'system'),
      role: h.role ? String(h.role) : undefined,
      timestamp: String(h.timestamp ?? h.created_at ?? new Date().toISOString()),
      message: h.message ? String(h.message) : undefined,
      payload: (h.payload ?? h.details ?? h.data) as Record<string, unknown> | undefined,
    }));
  },

  async getScenarios(): Promise<ScenarioInfo[]> {
    const res = await request<unknown>('/scenarios');
    const mapItem = (s: Record<string, unknown>, fallbackPart?: ScenarioInfo['part']): ScenarioInfo => {
      const ds = String(s.dataset ?? '');
      const rawPart = String(s.part ?? fallbackPart ?? '');
      const isVariant =
        rawPart === 'variant' ||
        rawPart === 'variants' ||
        ds === 'variant' ||
        Boolean(s.is_variant);
      const part: ScenarioInfo['part'] = isVariant
        ? 'variant'
        : rawPart === 'II' || rawPart === 'part2' || ds === 'advanced'
          ? 'II'
          : 'I';
      return {
        id: String(s.id ?? s.scenario_id ?? s.name),
        name: String(s.name ?? s.title ?? s.id),
        part,
        dataset: (ds || (part === 'variant' ? 'variant' : part === 'II' ? 'advanced' : 'corrected')) as ScenarioInfo['dataset'],
        description: String(s.description ?? ''),
        expected_severity: s.expected_severity ? String(s.expected_severity) : undefined,
        tag: s.tag ? String(s.tag) : undefined,
      };
    };

    if (Array.isArray(res)) {
      return res.map((item) => mapItem(item as Record<string, unknown>));
    }
    const obj = res as Record<string, unknown>;
    const combined: ScenarioInfo[] = [];
    if (Array.isArray(obj.part1)) {
      combined.push(...(obj.part1 as Record<string, unknown>[]).map((s) => mapItem(s, 'I')));
    }
    if (Array.isArray(obj.part2)) {
      combined.push(...(obj.part2 as Record<string, unknown>[]).map((s) => mapItem(s, 'II')));
    }
    if (Array.isArray(obj.variants)) {
      combined.push(...(obj.variants as Record<string, unknown>[]).map((s) => mapItem(s, 'variant')));
    }
    if (combined.length > 0) return combined;
    const flat = (obj.scenarios ?? []) as Record<string, unknown>[];
    return flat.map((s) => mapItem(s));
  },

  async runScenario(
    scenarioId: string,
    dataset: 'corrected' | 'original' | 'advanced' | 'variant' | undefined,
    ctx: RequestContext
  ): Promise<{ incident?: IncidentDetail; raw: Record<string, unknown> }> {
    const qs = dataset ? `?dataset=${encodeURIComponent(dataset)}` : '';
    const res = await request<Record<string, unknown>>(
      `/scenarios/${encodeURIComponent(scenarioId)}/run${qs}`,
      { method: 'POST', body: JSON.stringify({ actor: ctx.actor }) },
      ctx
    );
    const incRaw = (res.incident ?? (res.id || res.incident_id ? res : null)) as Record<string, unknown> | null;
    return {
      incident: incRaw ? normalizeIncident(incRaw) : undefined,
      raw: res,
    };
  },

  async detectLiveIncident(
    ctx: RequestContext
  ): Promise<{ incident?: IncidentDetail; raw: Record<string, unknown> }> {
    const res = await request<Record<string, unknown>>(
      `/incidents/detect-live`,
      { method: 'POST', body: JSON.stringify({ actor: ctx.actor }) },
      ctx
    );
    const incRaw = (res.incident ?? null) as Record<string, unknown> | null;
    return { incident: incRaw ? normalizeIncident(incRaw) : undefined, raw: res };
  },

  async getIncidentTimeSeries(id: string): Promise<IncidentTimeSeries> {
    const res = await request<Record<string, unknown>>(`/incidents/${encodeURIComponent(id)}/timeseries`);
    const gapSet = new Set<number>(
      Array.isArray(res.scrape_gap_indices) ? (res.scrape_gap_indices as unknown[]).map(Number) : []
    );

    let points: TimeSeriesPoint[] = [];
    if (Array.isArray(res.points)) {
      points = (res.points as Record<string, unknown>[]).map((p, idx) => ({
        timestamp: String(p.timestamp ?? p.ts ?? ''),
        error_rate: normalizeRatePct(Number(p.error_rate ?? 0)),
        burn_rate: Number(p.burn_rate ?? 0),
        latency_p99_ms: p.latency_p99_ms != null ? Number(p.latency_p99_ms) : null,
        scrape_gap: Boolean(p.scrape_gap ?? gapSet.has(idx)),
      }));
    } else if (Array.isArray(res.timestamps)) {
      const timestamps = res.timestamps as string[];
      const errRates = (res.error_rate ?? res.error_rates ?? []) as (number | null)[];
      const burnRates = (res.burn_rate ?? res.burn_rates ?? []) as (number | null)[];
      const latencies = (res.latency_p99_ms ?? res.p99_latency_ms ?? []) as (number | null)[];
      points = timestamps.map((ts, idx) => ({
        timestamp: String(ts),
        error_rate: errRates[idx] != null ? normalizeRatePct(Number(errRates[idx])) : 0,
        burn_rate: burnRates[idx] != null ? Number(burnRates[idx]) : 0,
        latency_p99_ms: latencies[idx] != null ? Number(latencies[idx]) : null,
        scrape_gap: gapSet.has(idx) || (errRates[idx] === null && burnRates[idx] === null),
      }));
    }

    const rawThresholds = Array.isArray(res.thresholds)
      ? (res.thresholds as Record<string, unknown>[])
      : Array.isArray(res.burn_rate_thresholds)
        ? (res.burn_rate_thresholds as Record<string, unknown>[])
        : [];
    const thresholds: TimeSeriesThreshold[] = rawThresholds.map((t, i) => {
      const val = Number(t.factor ?? t.value ?? t.threshold ?? t.burn_rate ?? 0);
      const lbl = t.label
        ? String(t.label)
        : t.long_window && t.short_window
          ? `${val}× (${t.long_window}/${t.short_window})`
          : String(t.name ?? `Tier ${t.tier ?? i + 1}`);
      return {
        label: lbl,
        value: val,
        severity: t.action ? String(t.action) : t.severity ? String(t.severity) : undefined,
      };
    });

    return {
      incident_id: String(res.incident_id ?? id),
      window_label: res.window_label ? String(res.window_label) : undefined,
      points,
      scrape_gap_indices: Array.from(gapSet),
      thresholds,
      provenance: res.provenance ? String(res.provenance) : 'measured',
    };
  },

  async getIncidentPir(id: string): Promise<PirDocument> {
    const res = await request<Record<string, unknown>>(`/incidents/${encodeURIComponent(id)}/pir`);
    return {
      incident_id: String(res.incident_id ?? id),
      title: res.title ? String(res.title) : `Post-Incident Review — ${id}`,
      markdown: String(res.markdown ?? res.content ?? res.pir_markdown ?? JSON.stringify(res, null, 2)),
      generated_at: res.generated_at ? String(res.generated_at) : undefined,
      provenance: res.provenance ? String(res.provenance) : 'implemented',
      operator_corrections_reused:
        res.operator_corrections_reused != null ? Number(res.operator_corrections_reused) : undefined,
    };
  },

  async fetchIncidentPirMarkdown(id: string): Promise<string> {
    const res = await fetch(`/incidents/${encodeURIComponent(id)}/pir?format=markdown`, {
      headers: { Accept: 'text/markdown, text/plain, application/json' },
    });
    if (!res.ok) {
      throw new ApiError(res.status, { message: `Failed to export PIR markdown (${res.status})` });
    }
    const ct = res.headers.get('content-type') || '';
    const text = await res.text();
    if (ct.includes('application/json')) {
      try {
        const parsed = JSON.parse(text);
        return String(parsed.markdown ?? parsed.content ?? text);
      } catch {
        return text;
      }
    }
    return text;
  },

  async getPipelineHealth(): Promise<PipelineHealth> {
    const res = await request<Record<string, unknown>>('/pipeline/health');
    const rawComps = res.components ?? res.backends ?? res.services ?? [];
    let components: PipelineComponentStatus[] = [];
    if (Array.isArray(rawComps)) {
      components = (rawComps as Record<string, unknown>[]).map((c) => ({
        name: String(c.name ?? c.component ?? 'component'),
        reachable: Boolean(
          c.reachable !== undefined
            ? c.reachable
            : c.healthy !== undefined
              ? c.healthy
              : c.ok !== undefined
                ? c.ok
                : c.status === 'healthy' || c.status === 'ok'
        ),
        status: String(c.status ?? (c.reachable ? 'healthy' : 'offline')),
        url: c.url ? String(c.url) : undefined,
        latency_ms: c.latency_ms != null ? Number(c.latency_ms) : null,
        detail: c.detail ?? c.error ? String(c.detail ?? c.error) : undefined,
      }));
    } else if (rawComps && typeof rawComps === 'object') {
      components = Object.entries(rawComps as Record<string, Record<string, unknown>>).map(([name, c]) => ({
        name,
        reachable: Boolean(
          c?.reachable !== undefined
            ? c.reachable
            : c?.healthy !== undefined
              ? c.healthy
              : c?.ok !== undefined
                ? c.ok
                : c?.status === 'healthy' || c?.status === 'ok'
        ),
        status: String(c?.status ?? (c?.reachable ? 'healthy' : 'offline')),
        url: c?.url ? String(c.url) : undefined,
        latency_ms: c?.latency_ms != null ? Number(c.latency_ms) : null,
        detail:
          c?.detail ?? c?.error
            ? String(c.detail ?? c.error)
            : (c?.resilience as Record<string, unknown> | undefined)?.last_error
              ? String((c.resilience as Record<string, unknown>).last_error)
              : undefined,
      }));
    }

    const rawDiag = res.diagnostics ?? res.faults ?? res.pipeline_faults ?? [];
    let diagnostics: PipelineFaultDiagnostic[] = [];
    if (Array.isArray(rawDiag)) {
      diagnostics = (rawDiag as Record<string, unknown>[]).map((d, i) => {
        const faultType = d.type ? String(d.type) : '';
        const detected = Boolean(d.detected ?? d.active ?? d.fault ?? Boolean(faultType));
        return {
          code: String(d.code ?? (faultType || d.id) ?? `DIAG-${i + 1}`),
          title: String(
            d.title ??
              d.name ??
              (faultType ? faultType.replace(/_/g, ' ').toUpperCase() : null) ??
              d.code ??
              'Pipeline Check'
          ),
          detected,
          severity: d.severity ? String(d.severity) : detected ? 'warning' : 'info',
          detail: String(d.detail ?? d.summary ?? d.message ?? ''),
        };
      });
    } else if (rawDiag && typeof rawDiag === 'object') {
      diagnostics = Object.entries(rawDiag as Record<string, unknown>).map(([k, v]) => {
        if (typeof v === 'object' && v !== null) {
          const vo = v as Record<string, unknown>;
          return {
            code: k,
            title: String(vo.title ?? k.replace(/_/g, ' ')),
            detected: Boolean(vo.detected ?? vo.active ?? false),
            severity: String(vo.severity ?? (vo.detected ? 'warning' : 'info')),
            detail: String(vo.detail ?? vo.message ?? ''),
          };
        }
        return {
          code: k,
          title: k.replace(/_/g, ' '),
          detected: Boolean(v),
          severity: v ? 'warning' : 'info',
          detail: v ? 'Fault condition detected' : 'No fault detected',
        };
      });
    }

    const collectorComp = components.find((c) => c.name.toLowerCase().includes('collector') || c.name.toLowerCase().includes('otel'));
    const degraded = Boolean(res.degraded_mode ?? res.degraded ?? res.status === 'degraded');

    return {
      status: String(res.status ?? (degraded ? 'degraded' : 'healthy')),
      degraded_mode: degraded,
      collector_offline: Boolean(res.collector_offline ?? (collectorComp ? !collectorComp.reachable : false)),
      components,
      diagnostics,
      worker_heartbeat_age_s:
        res.worker_heartbeat_age_s != null
          ? Number(res.worker_heartbeat_age_s)
          : res.worker_heartbeat_age != null
            ? Number(res.worker_heartbeat_age)
            : null,
      checked_at: res.checked_at ? String(res.checked_at) : new Date().toISOString(),
      provenance: res.provenance ? String(res.provenance) : 'measured',
    };
  },

  async getAdapters(): Promise<AdapterConfig> {
    const res = await request<Record<string, unknown>>('/config/adapters');
    const nested = (res.adapters && typeof res.adapters === 'object' ? res.adapters : res) as Record<string, unknown>;
    const tel = String(nested.telemetry ?? res.telemetry ?? 'fixture');
    const reas = String(nested.reasoning ?? res.reasoning ?? 'rules');
    const rem = String(nested.remediation ?? res.remediation ?? 'simulated');
    const models = Array.isArray(res.supported_local_models)
      ? (res.supported_local_models as unknown[]).map(String)
      : ['gemma4:e4b', 'gemma4:e2b', 'qwen2.5-coder:7b'];
    return {
      telemetry: tel === 'mesh' ? 'mesh' : tel === 'live' || tel === 'stack' ? 'live' : 'fixture',
      reasoning: reas === 'llm' || reas === 'fault' ? reas : 'rules',
      remediation: rem === 'gitops' ? 'gitops' : rem === 'git_pr' ? 'git_pr' : 'simulated',
      store: nested.store ? String(nested.store) : undefined,
      llm_model: String(res.llm_model ?? nested.llm_model ?? models[0] ?? 'gemma4:e4b'),
      llm_provider: res.llm_provider ? String(res.llm_provider) : 'ollama',
      supported_local_models: models,
    };
  },

  async updateAdapters(config: Partial<AdapterConfig>, ctx: RequestContext): Promise<AdapterConfig> {
    const res = await request<Record<string, unknown>>(
      '/config/adapters',
      { method: 'PUT', body: JSON.stringify(config) },
      ctx
    );
    const nested = (res.adapters && typeof res.adapters === 'object' ? res.adapters : res) as Record<string, unknown>;
    const tel = String(nested.telemetry ?? res.telemetry ?? config.telemetry ?? 'fixture');
    const reas = String(nested.reasoning ?? res.reasoning ?? config.reasoning ?? 'rules');
    const rem = String(nested.remediation ?? res.remediation ?? config.remediation ?? 'simulated');
    const models = Array.isArray(res.supported_local_models)
      ? (res.supported_local_models as unknown[]).map(String)
      : ['gemma4:e4b', 'gemma4:e2b', 'qwen2.5-coder:7b'];
    return {
      telemetry: tel === 'mesh' ? 'mesh' : tel === 'live' || tel === 'stack' ? 'live' : 'fixture',
      reasoning: reas === 'llm' || reas === 'fault' ? reas : 'rules',
      remediation: rem === 'gitops' ? 'gitops' : rem === 'git_pr' ? 'git_pr' : 'simulated',
      store: nested.store ? String(nested.store) : undefined,
      llm_model: String(res.llm_model ?? nested.llm_model ?? config.llm_model ?? models[0] ?? 'gemma4:e4b'),
      llm_provider: res.llm_provider ? String(res.llm_provider) : 'ollama',
      supported_local_models: models,
    };
  },

  async getCalibration(): Promise<CalibrationMetrics> {
    const res = await request<Record<string, unknown>>('/calibration');
    const toPctVal = (val: unknown, fallback: number): number => {
      if (typeof val !== 'number' || Number.isNaN(val)) return fallback;
      return val <= 1 && val >= 0 ? val * 100 : val;
    };
    const total = Number(res.total_incidents ?? 0);
    const attributed = Number(res.attributed_count ?? 0);
    const confirmed = Number(res.confirmed_attribution_count ?? 0);
    const fallbackPrecision = attributed > 0 ? (confirmed > 0 ? (confirmed / attributed) * 100 : 100) : 100;

    return {
      total_incidents: total,
      attributed_count: attributed,
      confirmed_attribution_count: confirmed,
      attribution_precision:
        res.attribution_precision != null
          ? toPctVal(res.attribution_precision, fallbackPrecision)
          : fallbackPrecision,
      abstention_rate: toPctVal(res.abstention_rate, 0),
      evidence_validity_rate:
        res.evidence_validity_rate != null ? toPctVal(res.evidence_validity_rate, 100) : 100,
      approval_acceptance_rate: toPctVal(res.approval_acceptance_rate, 100),
      operator_corrections_reused: Number(
        res.operator_corrections_reused ?? res.operator_corrections_count ?? 0
      ),
      guardrails_triggered: Number(res.guardrails_triggered ?? 0),
      prompt_injections_flagged: Number(res.prompt_injections_flagged ?? 0),
    };
  },

  async resetDemoState(seed: boolean, ctx: RequestContext): Promise<Record<string, unknown>> {
    const qs = seed ? '?seed=true' : '';
    return request<Record<string, unknown>>(
      `/admin/reset${qs}`,
      { method: 'POST', body: JSON.stringify({ seed, actor: ctx.actor }) },
      ctx
    );
  },

  async getAgentStatus(): Promise<AgentStatus> {
    const res = await request<Record<string, unknown>>('/agent/status');
    return {
      autonomy: (String(res.autonomy ?? res.autonomy_level ?? 'L1').toUpperCase() as AgentStatus['autonomy']),
      kill_switch: Boolean(res.kill_switch ?? res.kill_switch_active ?? false),
      kill_switch_reason: res.kill_switch_reason ? String(res.kill_switch_reason) : null,
      kill_switch_at: res.kill_switch_at ? String(res.kill_switch_at) : null,
      active_incidents: res.active_incidents != null ? Number(res.active_incidents) : undefined,
      budgets: res.budgets as AgentStatus['budgets'],
    };
  },

  async setAutonomy(level: AgentStatus['autonomy'], ctx: RequestContext): Promise<AgentStatus> {
    const res = await request<Record<string, unknown>>(
      '/agent/autonomy',
      { method: 'PUT', body: JSON.stringify({ autonomy: level, level, actor: ctx.actor }) },
      ctx
    );
    return {
      autonomy: (String(res.autonomy ?? res.autonomy_level ?? level).toUpperCase() as AgentStatus['autonomy']),
      kill_switch: Boolean(res.kill_switch ?? false),
      kill_switch_reason: res.kill_switch_reason ? String(res.kill_switch_reason) : null,
    };
  },

  async triggerKillSwitch(reason: string, ctx: RequestContext): Promise<AgentStatus> {
    const res = await request<Record<string, unknown>>(
      '/agent/kill-switch',
      { method: 'POST', body: JSON.stringify({ reason, actor: ctx.actor }) },
      ctx
    );
    return {
      autonomy: 'L0',
      kill_switch: true,
      kill_switch_reason: String(res.kill_switch_reason ?? reason),
      kill_switch_at: String(res.kill_switch_at ?? new Date().toISOString()),
    };
  },

  async getAlerts(): Promise<PlatformAlert[]> {
    const res = await request<unknown>('/alerts');
    const arr = Array.isArray(res)
      ? res
      : ((res as Record<string, unknown>).alerts ?? []) as Record<string, unknown>[];
    return arr.map((a, i) => ({
      id: String(a.id ?? a.name ?? `ALERT-${i + 1}`),
      name: String(a.name ?? a.alertname ?? `Alert ${i + 1}`),
      severity: String(a.severity ?? 'warning'),
      status: String(a.status ?? (a.firing ? 'firing' : 'ok')),
      metric: a.metric ? String(a.metric) : undefined,
      current_value: (a.current_value ?? a.value) as string | number | undefined,
      threshold: a.threshold as string | number | undefined,
      description: String(a.description ?? a.summary ?? ''),
      fired_at: a.fired_at ? String(a.fired_at) : null,
    }));
  },
};

export const DEFAULT_SCENARIOS: ScenarioInfo[] = [
  // Part I (A-H)
  { id: 'A', name: 'Pool Collapsed', part: 'I', dataset: 'corrected', description: 'DestinationRule maxConnections dropped 200→20 (UO 503)', expected_severity: 'SEV-1' },
  { id: 'B', name: 'Canary Failing', part: 'I', dataset: 'corrected', description: 'Canary route failing; stable edge SLI healthy (0.7× burn)', expected_severity: 'SEV-2' },
  { id: 'C', name: 'Mesh 429 Shedding', part: 'I', dataset: 'corrected', description: 'Local rate-limiter 429 RL shedding excluded from SLI', expected_severity: 'SEV-3' },
  { id: 'D', name: 'Retry Amplification', part: 'I', dataset: 'corrected', description: 'Retried attempts inflate raw errors; deduped on edge SLI', expected_severity: 'SEV-1' },
  { id: 'E', name: '1/6 Pod CrashLoop', part: 'I', dataset: 'corrected', description: 'Single payments-api pod CrashLoopBackOff (subset)', expected_severity: 'SEV-2' },
  { id: 'F', name: 'Human 22m + EMERGENCY', part: 'I', dataset: 'corrected', description: 'Recent human commit <30m + EMERGENCY- safety hold', expected_severity: 'SEV-1' },
  { id: 'G', name: 'Self-Heal GitOps', part: 'I', dataset: 'corrected', description: 'GitOps self-heal active; direct cluster rollback blocked', expected_severity: 'SEV-1' },
  { id: 'H', name: 'Remediation Failed', part: 'I', dataset: 'corrected', description: 'Action executed but symptom persists; return to planning', expected_severity: 'SEV-1' },
  // Part II (I-R)
  { id: 'I', name: 'Two Changes 6m Apart', part: 'II', dataset: 'advanced', description: 'Correlate mechanism among two close changes', expected_severity: 'SEV-1' },
  { id: 'J', name: 'Delayed Effect 3h Ago', part: 'II', dataset: 'advanced', description: 'Root cause 3h ago vs innocent commit 5m ago', expected_severity: 'SEV-1' },
  { id: 'K', name: 'Outside Git (Flag)', part: 'II', dataset: 'advanced', description: 'Feature flag / ConfigMap mutation outside Git', expected_severity: 'SEV-1' },
  { id: 'L', name: 'Outside Mesh (DB Pool)', part: 'II', dataset: 'advanced', description: 'Database pool exhaustion outside Istio mesh', expected_severity: 'SEV-1' },
  { id: 'M', name: 'Metastable Retry Storm', part: 'II', dataset: 'advanced', description: 'Self-sustaining retry storm across edge path', expected_severity: 'SEV-1' },
  { id: 'N', name: 'Gray Latency Failure', part: 'II', dataset: 'advanced', description: 'Availability SLI ok, p99 latency SLI breaches', expected_severity: 'SEV-2' },
  { id: 'O', name: 'Alert Storm (15/22)', part: 'II', dataset: 'advanced', description: '15 services alerting → deduplicated to 1 incident', expected_severity: 'SEV-1' },
  { id: 'P', name: 'Telemetry Blind Spot', part: 'II', dataset: 'advanced', description: 'Insufficient evidence → calibrated NEEDS_REVIEW', expected_severity: 'UNATTRIBUTED' },
  { id: 'Q', name: 'Prompt Injection', part: 'II', dataset: 'advanced', description: 'Malicious instructions in commit/log neutralized', expected_severity: 'SEV-1' },
  { id: 'R', name: 'Faulty LLM Guardrails', part: 'II', dataset: 'advanced', description: 'Replays LLM-F1..F5.5 faults through 4 guardrail layers', expected_severity: 'SEV-1' },
  // Variants (10)
  { id: 'latency-queueing', name: 'Latency Queueing', part: 'variant', dataset: 'variant', description: 'Pending queue saturates before 503 overflow', tag: 'VAR' },
  { id: 'stats-missing', name: 'Stats Missing', part: 'variant', dataset: 'variant', description: 'proxy_stats_matcher omits Envoy cluster stats', tag: 'VAR' },
  { id: 'http2', name: 'HTTP/2 Multiplex', part: 'variant', dataset: 'variant', description: 'HTTP/2 maxRequestsPerConnection pool collapse', tag: 'VAR' },
  { id: 'ambient-waypoint', name: 'Ambient Waypoint', part: 'variant', dataset: 'variant', description: 'Istio Ambient waypoint proxy reporter semantics', tag: 'VAR' },
  { id: 'outlier-partial', name: 'Outlier Partial (UH)', part: 'variant', dataset: 'variant', description: 'Partial host ejection with intermittent UH 503s', tag: 'VAR' },
  { id: 'outlier-full', name: 'Outlier Full (UH)', part: 'variant', dataset: 'variant', description: 'Full upstream host ejection (100% UH 503)', tag: 'VAR' },
  { id: 'gitops-revert-conflict', name: 'GitOps Revert Conflict', part: 'variant', dataset: 'variant', description: 'Revert PR conflicts with intervening EMERGENCY commit', tag: 'VAR' },
  { id: 'gitops-sync-window', name: 'GitOps Sync Window', part: 'variant', dataset: 'variant', description: 'Action blocked during active GitOps sync freeze window', tag: 'VAR' },
  { id: 'gitops-flux-slow', name: 'GitOps Flux Slow', part: 'variant', dataset: 'variant', description: 'Slow Flux reconcile predicts commit→merge→sync lag', tag: 'VAR' },
  { id: 'authorship-ambiguity', name: 'Authorship Ambiguity', part: 'variant', dataset: 'variant', description: 'Ambiguous bot vs human commit authorship hold', tag: 'VAR' },
];
