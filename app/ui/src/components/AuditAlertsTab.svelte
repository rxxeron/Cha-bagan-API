<script lang="ts">
  import type {
    AuditEvent,
    CalibrationMetrics,
    IncidentDetail,
    PlatformAlert,
    RevisionRecord,
  } from '../lib/types';
  import { formatBST, formatPct } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';

  interface Props {
    incident: IncidentDetail;
    history: AuditEvent[];
    alerts: PlatformAlert[];
    revisions: RevisionRecord[];
    calibration: CalibrationMetrics | null;
    onRefreshHistory: () => Promise<void>;
  }

  let { incident, history, alerts, revisions, calibration, onRefreshHistory }: Props = $props();

  const mergedEvents = $derived(
    (history.length > 0 ? history : incident.history ?? []).slice().sort((a, b) => {
      return (a.seq ?? 0) - (b.seq ?? 0) || a.timestamp.localeCompare(b.timestamp);
    })
  );

  function eventBadgeClass(type: string): string {
    const t = type.toLowerCase();
    if (t.includes('refused') || t.includes('kill_switch') || t.includes('injection') || t.includes('guardrail')) {
      return 'bg-red-500/15 text-red-300 border-red-500/40';
    }
    if (t.includes('approved') || t.includes('verified') || t.includes('closed') || t.includes('resolved') || t.includes('removed')) {
      return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40';
    }
    if (t.includes('replayed') || t.includes('executed')) {
      return 'bg-violet-500/15 text-violet-300 border-violet-500/40';
    }
    return 'bg-cyan-500/15 text-cyan-300 border-cyan-500/40';
  }
</script>

<div class="space-y-4">
  <!-- Live R14 Calibration & Learning Metrics -->
  {#if calibration}
    <div class="rounded-xl border border-white/[0.08] bg-[#0F1624] p-4">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <h3 class="text-xs font-bold uppercase tracking-wider text-slate-200">
            R14 Calibration &amp; Operator Learning
          </h3>
          <ProvenanceBadge label="measured" />
        </div>
        <span class="font-mono text-[10px] text-slate-400">
          GET /calibration · {calibration.total_incidents} incident(s) evaluated
        </span>
      </div>
      <div class="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <div class="rounded-lg border border-white/[0.06] bg-[#080C14] p-3">
          <div class="text-[10px] uppercase tracking-wider text-slate-400">Attribution Precision</div>
          <div class="mt-1 font-mono text-lg font-bold text-emerald-400 tabular-nums">
            {formatPct(calibration.attribution_precision, 1)}
          </div>
        </div>
        <div class="rounded-lg border border-white/[0.06] bg-[#080C14] p-3">
          <div class="text-[10px] uppercase tracking-wider text-slate-400">Abstention Rate</div>
          <div class="mt-1 font-mono text-lg font-bold text-cyan-300 tabular-nums">
            {formatPct(calibration.abstention_rate, 1)}
          </div>
        </div>
        <div class="rounded-lg border border-white/[0.06] bg-[#080C14] p-3">
          <div class="text-[10px] uppercase tracking-wider text-slate-400">Evidence Validity</div>
          <div class="mt-1 font-mono text-lg font-bold text-emerald-300 tabular-nums">
            {formatPct(calibration.evidence_validity_rate, 1)}
          </div>
        </div>
        <div class="rounded-lg border border-white/[0.06] bg-[#080C14] p-3">
          <div class="text-[10px] uppercase tracking-wider text-slate-400">Corrections Reused</div>
          <div class="mt-1 font-mono text-lg font-bold text-violet-300 tabular-nums">
            {calibration.operator_corrections_reused}
          </div>
        </div>
      </div>
    </div>
  {/if}

  <!-- Live R13 / 14B Platform Alerts (3 alerts) -->
  <div class="rounded-lg border border-slate-800 bg-[#0f1623] p-4">
    <div class="mb-3 flex items-center justify-between">
      <div>
        <h3 class="text-xs font-bold uppercase tracking-wider text-slate-300">
          Live Platform Alerts (R13 / 14B)
        </h3>
        <p class="text-[11px] text-slate-500">Real-time operational alerts from <span class="font-mono">GET /alerts</span></p>
      </div>
      <span class="font-mono text-[10px] text-slate-400">{alerts.length} configured</span>
    </div>

    {#if alerts.length === 0}
      <div class="rounded border border-slate-800 bg-slate-950/40 p-3 text-xs text-slate-500">
        No alerts reported by backend yet.
      </div>
    {:else}
      <div class="grid grid-cols-1 gap-2.5 md:grid-cols-3">
        {#each alerts as al (al.id)}
          {@const firing = al.status.toLowerCase() === 'firing'}
          <div
            class="rounded-md border p-3 {firing
              ? 'border-red-500/60 bg-red-950/20'
              : 'border-slate-800 bg-slate-950/60'}"
          >
            <div class="flex items-center justify-between gap-2">
              <span class="font-mono text-xs font-bold {firing ? 'text-red-300' : 'text-slate-200'}">
                {al.name}
              </span>
              <span
                class="rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase {firing
                  ? 'bg-red-500/25 text-red-200 animate-pulse'
                  : 'bg-emerald-500/15 text-emerald-300'}"
              >
                {al.status}
              </span>
            </div>
            <p class="mt-1 text-[11px] text-slate-400">{al.description}</p>
            <div class="mt-2 flex items-center justify-between font-mono text-[10px] text-slate-400">
              <span>val: <strong class="text-slate-200">{al.current_value ?? '0'}</strong></span>
              <span>thresh: {al.threshold ?? '—'}</span>
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </div>

  <!-- Event-Sourced Audit Log -->
  <div class="rounded-lg border border-slate-800 bg-[#0f1623] p-4">
    <div class="mb-3 flex items-center justify-between">
      <div>
        <h3 class="text-xs font-bold uppercase tracking-wider text-slate-300">
          Event-Sourced Audit Trail ({mergedEvents.length})
        </h3>
        <p class="text-[11px] text-slate-500">
          Append-only history for <span class="font-mono text-slate-300">{incident.id}</span> • Displayed in UTC+6 (BST)
        </p>
      </div>
      <button
        type="button"
        onclick={onRefreshHistory}
        class="rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-300 hover:border-slate-600 hover:text-white"
      >
        ↻ Refresh Trail
      </button>
    </div>

    {#if mergedEvents.length === 0}
      <div class="rounded border border-slate-800 bg-slate-950/40 p-4 text-center text-xs text-slate-500">
        No audit events recorded yet.
      </div>
    {:else}
      <div class="space-y-2">
        {#each mergedEvents as ev, i (ev.event_id ?? i)}
          <div class="rounded-md border border-slate-800/80 bg-slate-950/70 p-2.5 text-xs">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center gap-2">
                <span class="font-mono text-[10px] text-slate-500">#{ev.seq ?? i + 1}</span>
                <span class="rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold {eventBadgeClass(ev.event_type)}">
                  {ev.event_type}
                </span>
                <span class="font-mono text-[11px] text-slate-300">by {ev.actor}</span>
                {#if ev.role}
                  <span class="rounded bg-slate-800 px-1 py-0.5 font-mono text-[9px] text-slate-400">{ev.role}</span>
                {/if}
              </div>
              <span class="font-mono text-[10px] text-slate-400">{formatBST(ev.timestamp)}</span>
            </div>
            {#if ev.message}
              <p class="mt-1 text-xs text-slate-300">{ev.message}</p>
            {/if}
            {#if ev.payload && Object.keys(ev.payload).length > 0}
              <details class="mt-1.5">
                <summary class="cursor-pointer font-mono text-[10px] text-slate-500 hover:text-slate-300">
                  payload ({Object.keys(ev.payload).length} fields)
                </summary>
                <pre class="mt-1 max-h-36 overflow-auto rounded bg-[#080c14] p-2 font-mono text-[10px] text-slate-300">{JSON.stringify(ev.payload, null, 2)}</pre>
              </details>
            {/if}
          </div>
        {/each}
      </div>
    {/if}
  </div>

  <!-- Configuration Revisions -->
  {#if revisions.length > 0}
    <div class="rounded-lg border border-slate-800 bg-[#0f1623] p-4">
      <h3 class="mb-3 text-xs font-bold uppercase tracking-wider text-slate-300">
        Repository &amp; Control-Plane Revisions ({revisions.length})
      </h3>
      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead>
            <tr class="border-b border-slate-800 text-[10px] uppercase tracking-wider text-slate-400">
              <th class="pb-2 pr-3">Rev</th>
              <th class="pb-2 pr-3">Repo / Source</th>
              <th class="pb-2 pr-3">Author</th>
              <th class="pb-2 pr-3">Message</th>
              <th class="pb-2 text-right">Committed (BST)</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-800/70 font-mono text-[11px]">
            {#each revisions as rev (rev.revision + rev.committed_at)}
              <tr class="hover:bg-slate-900/50">
                <td class="py-2 pr-3 font-bold text-cyan-300">{rev.revision}</td>
                <td class="py-2 pr-3 text-slate-300">{rev.repo} <span class="text-slate-500">({rev.source || 'git'})</span></td>
                <td class="py-2 pr-3 text-slate-200">{rev.author}</td>
                <td class="py-2 pr-3 font-sans text-slate-300">{rev.message}</td>
                <td class="py-2 text-right text-slate-400">{formatBST(rev.committed_at, true)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </div>
  {/if}
</div>
