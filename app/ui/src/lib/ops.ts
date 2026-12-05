// Operator views: audit log, changes, logs, per-service charts, incident categories.
import { api, getStoredToken } from './api';
import type { IncidentDetail } from './types';

async function getJson<T>(path: string): Promise<T> {
  const token = getStoredToken();
  const res = await fetch(path, {
    headers: { Accept: 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
  });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      msg = body.message ?? body.detail ?? msg;
    } catch {
      /* keep status text */
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

function qs(params: Record<string, string | number | undefined | null>): string {
  const parts = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`);
  return parts.length ? `?${parts.join('&')}` : '';
}

export interface AuditLogEvent {
  id: string;
  entity_id: string;
  incident_id: string;
  event_type: string;
  timestamp: string;
  actor: string;
  summary: string;
  details: Record<string, unknown>;
  seq?: number;
  category?: string;
  action?: string;
  role?: string;
  outcome?: string;
  request_id?: string;
  method?: string;
  path?: string;
  status_code?: number;
  duration_ms?: number;
  client_ip?: string;
  prev_hash?: string;
  hash?: string;
}

export interface ChangeRecordView {
  sha: string;
  author_email: string;
  committer_email: string;
  committed_at: string;
  message: string;
  object_kind: string;
  object_name: string;
  field: string;
  previous_value: string;
  current_value: string;
}

export interface SyncEvent {
  at: string;
  event: string;
  revision?: string;
  message?: string;
  author?: string;
  drift?: Record<string, { live: unknown; desired: unknown }>;
  applied?: Record<string, unknown>;
  result?: string;
}

export interface PullRequestView {
  number: number;
  title: string;
  url: string;
  state: string;
  author: string;
  branch: string;
  created_at: string;
  merged_at: string | null;
  by_platform: boolean;
}

export interface ChangesView {
  controller: {
    controller?: string;
    repo?: string;
    branch?: string;
    path?: string;
    self_heal?: boolean;
    interval_seconds?: number;
    synced_revision?: string;
    synced_commit?: { message?: string; author_email?: string; committed_at?: string };
    desired?: Record<string, unknown>;
    last_sync_at?: string;
    last_error?: string | null;
  } | null;
  sync_history: SyncEvent[];
  changes: ChangeRecordView[];
  pull_requests: PullRequestView[];
  pull_requests_error: string | null;
}

export interface LogLineView {
  id: string;
  timestamp: string;
  service: string;
  level: string;
  message: string;
  trace_id?: string | null;
  response_flags?: string | null;
}

export interface SeriesPoint {
  t: number;
  rps: number | null;
  error_rate: number | null;
  latency_ms: number | null;
}

export interface BudgetConsumer {
  id: string;
  title: string;
  severity: string;
  status: string;
  scenario?: string | null;
  created_at: string;
  burn_rate: number;
  budget_consumed_fraction: number;
  share_of_budget_used: number;
}

export interface ServiceBudget {
  service: string;
  owner: string;
  objective: number;
  window_days: number;
  budgeting_method: string;
  consumed_fraction: number;
  remaining_fraction: number;
  updated_at?: string | null;
  open_incidents: number;
  consumers: BudgetConsumer[];
}

export interface LedgerVerify {
  ok: boolean;
  entries: number;
  broken_at_seq: number | null;
  reason: string;
  head_hash: string;
  verified_at: string;
}

export interface LedgerStats {
  total: number;
  by_category: Record<string, number>;
  by_outcome: Record<string, number>;
}

export interface AuditLogQuery {
  limit?: number;
  before_seq?: number;
  category?: string;
  outcome?: string;
  actor?: string;
  event_type?: string;
  incident_id?: string;
  q?: string;
}

async function downloadAuditExport(): Promise<void> {
  const token = getStoredToken();
  const res = await fetch('/audit-log/export', { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  const disposition = res.headers.get('Content-Disposition') ?? '';
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? 'chabagan-audit.ndjson';
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

export const ops = {
  getOwnership: () =>
    getJson<{ services: { id: string; owner: string; edge_path: boolean }[]; teams: Record<string, string[]> }>('/ownership'),
  getErrorBudget: () => getJson<{ services: ServiceBudget[]; provenance: string }>('/error-budget'),
  getAuditLog: (p: AuditLogQuery = {}) =>
    getJson<{ events: AuditLogEvent[]; count: number; next_before_seq: number | null }>(`/audit-log${qs({ ...p })}`),
  verifyAuditLog: () => getJson<LedgerVerify>('/audit-log/verify'),
  getAuditStats: () => getJson<LedgerStats>('/audit-log/stats'),
  exportAuditLog: downloadAuditExport,
  getChanges: () => getJson<ChangesView>('/changes'),
  getLogs: (p: { service?: string; level?: string; q?: string; trace_id?: string; limit?: number } = {}) =>
    getJson<{ logs: LogLineView[]; count: number }>(`/logs${qs(p)}`),
  getServiceSeries: (service: string, minutes = 60) =>
    getJson<{ service: string; points: SeriesPoint[] }>(
      `/services/${encodeURIComponent(service)}/series${qs({ minutes })}`
    ),
  getLiveMeshState: () => api.getLiveMeshState(),
};

// --- Incident categories ------------------------------------------------------

export type IncidentType =
  | 'config-change'
  | 'capacity'
  | 'canary'
  | 'rate-limit'
  | 'upstream-app'
  | 'pod-crash'
  | 'latency'
  | 'unknown';

export const INCIDENT_TYPE_LABEL: Record<IncidentType, string> = {
  'config-change': 'Config change',
  capacity: 'Capacity / overflow',
  canary: 'Canary',
  'rate-limit': 'Rate limit',
  'upstream-app': 'Upstream app',
  'pod-crash': 'Pod crash',
  latency: 'Latency',
  unknown: 'Needs review',
};

export function incidentType(inc: IncidentDetail): IncidentType {
  const mech = String(inc.attribution?.mechanism ?? '').toLowerCase();
  const kind = String(inc.attribution?.object_kind ?? '').toLowerCase();
  const hasChange = Boolean(inc.attribution?.change_event);
  if (!mech || mech.includes('insufficient')) return 'unknown';
  if (mech.includes('canary')) return 'canary';
  if (mech.includes('rate_limit')) return 'rate-limit';
  if (mech.includes('pod')) return 'pod-crash';
  if (mech.includes('latency')) return 'latency';
  if (mech.includes('upstream_application') || kind === 'upstreamdependency') return 'upstream-app';
  if (mech.includes('non_mesh_config') || ((kind === 'destinationrule' || kind === 'virtualservice') && hasChange))
    return 'config-change';
  if (mech.includes('overflow') || mech.includes('outlier') || mech.includes('no_healthy') || mech.includes('timeout'))
    return 'capacity';
  return 'unknown';
}

export function incidentSource(inc: IncidentDetail): 'live' | 'scenario' {
  const sc = String(inc.scenario_id ?? '');
  return sc === 'live-mesh' ? 'live' : 'scenario';
}

export function isClosedStatus(status: string): boolean {
  return status === 'RESOLVED' || status === 'DISMISSED';
}
