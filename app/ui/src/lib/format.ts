import type { IncidentStatus, Severity } from './types';

/**
 * Format an ISO timestamp in Bangladesh Standard Time (UTC+6).
 * Display format: YYYY-MM-DD HH:mm:ss +06:00
 */
export function formatBST(input?: string | Date | null, compact = false): string {
  if (!input) return '—';
  const date = typeof input === 'string' ? new Date(input) : input;
  if (Number.isNaN(date.getTime())) return String(input);

  // Shift UTC ms by +6 hours
  const bstMs = date.getTime() + 6 * 60 * 60 * 1000;
  const d = new Date(bstMs);

  const yyyy = d.getUTCFullYear();
  const mm = String(d.getUTCMonth() + 1).padStart(2, '0');
  const dd = String(d.getUTCDate()).padStart(2, '0');
  const hh = String(d.getUTCHours()).padStart(2, '0');
  const mi = String(d.getUTCMinutes()).padStart(2, '0');
  const ss = String(d.getUTCSeconds()).padStart(2, '0');

  if (compact) {
    return `${hh}:${mi}:${ss} BST`;
  }
  return `${yyyy}-${mm}-${dd} ${hh}:${mi}:${ss} +06:00`;
}

export function formatUTC(input?: string | Date | null): string {
  if (!input) return '—';
  const date = typeof input === 'string' ? new Date(input) : input;
  if (Number.isNaN(date.getTime())) return String(input);
  return date.toISOString().replace('T', ' ').slice(0, 19) + ' UTC';
}

export function formatPct(value?: number | null, digits = 3): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  // If value looks like a fraction (e.g. 0.9994 or 0.012 when caller passes ratio), keep as-is
  // Normalizer converts ratios to percentages (0..100)
  return `${value.toFixed(digits)}%`;
}

export function formatNum(value?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  return new Intl.NumberFormat('en-US').format(Math.round(value));
}

export function formatBurn(value?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  return `${value.toFixed(2)}×`;
}

export function severityClass(sev: Severity | string): string {
  switch (sev) {
    case 'SEV-1':
      return 'bg-red-500/15 text-red-400 border-red-500/40';
    case 'SEV-2':
      return 'bg-amber-500/15 text-amber-300 border-amber-500/40';
    case 'SEV-3':
      return 'bg-cyan-500/15 text-cyan-300 border-cyan-500/40';
    case 'UNATTRIBUTED':
    default:
      return 'bg-slate-500/15 text-slate-300 border-slate-500/40';
  }
}

export function statusClass(status: IncidentStatus | string): string {
  switch (status) {
    case 'RESOLVED':
      return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40';
    case 'VERIFYING':
      return 'bg-teal-500/15 text-teal-300 border-teal-500/40';
    case 'EXECUTING':
      return 'bg-violet-500/15 text-violet-300 border-violet-500/40';
    case 'AWAITING_APPROVAL':
      return 'bg-amber-500/15 text-amber-300 border-amber-500/40';
    case 'NEEDS_REVIEW':
      return 'bg-orange-500/15 text-orange-300 border-orange-500/40';
    case 'ESCALATED':
      return 'bg-red-500/20 text-red-300 border-red-500/50';
    case 'ATTRIBUTED':
    case 'PLANNING':
      return 'bg-sky-500/15 text-sky-300 border-sky-500/40';
    case 'DETECTED':
    case 'ATTRIBUTING':
    default:
      return 'bg-slate-700/40 text-slate-300 border-slate-600/50';
  }
}

export const RECOVERY_LADDER = [
  { key: 'retry_with_backoff', label: '1. Retry w/ Backoff', invasiveness: 'Lowest' },
  { key: 'refresh', label: '2. Refresh / Re-sync', invasiveness: 'Low' },
  { key: 'circuit_break', label: '3. Circuit Break', invasiveness: 'Low-Med' },
  { key: 'fall_back', label: '4. Fall Back', invasiveness: 'Medium' },
  { key: 'roll_back', label: '5. Roll Back', invasiveness: 'Med-High' },
  { key: 'quarantine', label: '6. Quarantine', invasiveness: 'High' },
  { key: 'escalate', label: '7. Escalate', invasiveness: 'Human' },
];
