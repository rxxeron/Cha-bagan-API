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
      return 'bg-emerald-400/15 text-emerald-300 border-emerald-400/40';
    }
    if (t.includes('replayed') || t.includes('executed')) {
      return 'bg-amber-400/15 text-amber-200 border-amber-400/40';
    }
    return 'bg-sky-400/15 text-sky-300 border-sky-400/40';
  }
</script>

<div class="space-y-4">
  <!-- Live R14 Calibration & Learning Metrics -->
  {#if calibration}
    <div class="surface-card rounded-2xl p-5">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <h3 class="font-display text-xs font-bold tracking-wider text-stone-200 uppercase">
            R14 Calibration &amp; Operator Learning
          </h3>
          <ProvenanceBadge label="measured" />
        </div>
        <span class="font-mono text-[10px] text-stone-400">
          GET /calibration · {calibration.total_incidents} incident(s) evaluated
        </span>
      </div>
      <div class="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <div class="surface-inset rounded-xl p-3.5">
          <div class="text-[10px] tracking-wider text-stone-400 uppercase">Attribution Precision</div>
          <div class="mt-1 font-mono text-xl font-bold tabular-nums text-emerald-300">
            {formatPct(calibration.attribution_precision, 1)}
          </div>
        </div>
        <div class="surface-inset rounded-xl p-3.5">
          <div class="text-[10px] tracking-wider text-stone-400 uppercase">Abstention Rate</div>
          <div class="mt-1 font-mono text-xl font-bold tabular-nums text-sky-300">
            {formatPct(calibration.abstention_rate, 1)}
          </div>
        </div>
        <div class="surface-inset rounded-xl p-3.5">
          <div class="text-[10px] tracking-wider text-stone-400 uppercase">Evidence Validity</div>
          <div class="mt-1 font-mono text-xl font-bold tabular-nums text-emerald-300">
            {formatPct(calibration.evidence_validity_rate, 1)}
          </div>
        </div>
        <div class="surface-inset rounded-xl p-3.5">
          <div class="text-[10px] tracking-wider text-stone-400 uppercase">Corrections Reused</div>
          <div class="mt-1 font-mono text-xl font-bold tabular-nums text-amber-300">
            {calibration.operator_corrections_reused}
          </div>
        </div>
      </div>
    </div>
  {/if}

  <!-- Live R13 / 14B Platform Alerts (3 alerts) -->
  <div class="surface-card rounded-2xl p-5">
    <div class="mb-3 flex items-center justify-between">
      <div>
        <h3 class="font-display text-xs font-bold tracking-wider text-stone-200 uppercase">
          Live Platform Alerts (R13 / 14B)
        </h3>
        <p class="text-[11px] text-stone-400">Real-time operational alerts from <span class="font-mono">GET /alerts</span></p>
      </div>
      <span class="font-mono text-[10px] text-stone-400">{alerts.length} configured</span>
    </div>

    {#if alerts.length === 0}
      <div class="surface-inset rounded-xl p-3 text-xs text-stone-500">
        No alerts reported by backend yet.
      </div>
    {:else}
      <div class="grid grid-cols-1 gap-2.5 md:grid-cols-3">
        {#each alerts as al (al.id)}
          {@const firing = al.status.toLowerCase() === 'firing'}
          <div
            class="rounded-xl border p-3.5 {firing
              ? 'border-red-500/60 bg-red-950/25'
              : 'surface-inset'}"
          >
            <div class="flex items-center justify-between gap-2">
              <span class="font-mono text-xs font-bold {firing ? 'text-red-300' : 'text-stone-200'}">
                {al.name}
              </span>
              <span
                class="rounded-md px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase {firing
                  ? 'animate-pulse bg-red-500/25 text-red-200'
                  : 'bg-emerald-400/15 text-emerald-300'}"
              >
                {al.status}
              </span>
            </div>
            <p class="mt-1 text-[11px] text-stone-400">{al.description}</p>
            <div class="mt-2 flex items-center justify-between font-mono text-[10px] text-stone-400">
              <span>val: <strong class="text-stone-200">{al.current_value ?? '0'}</strong></span>
              <span>thresh: {al.threshold ?? '—'}</span>
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </div>

  <!-- Event-Sourced Audit Log -->
  <div class="surface-card rounded-2xl p-5">
    <div class="mb-3 flex items-center justify-between">
      <div>
        <h3 class="font-display text-xs font-bold tracking-wider text-stone-200 uppercase">
          Event-Sourced Audit Trail ({mergedEvents.length})
        </h3>
        <p class="text-[11px] text-stone-400">
          Append-only history for <span class="font-mono text-stone-200">{incident.id}</span> · Displayed in UTC+6 (BST)
        </p>
      </div>
      <button
        type="button"
        onclick={onRefreshHistory}
        class="rounded-xl border border-white/10 bg-[#060908] px-2.5 py-1 text-[11px] text-stone-300 hover:border-white/25 hover:text-white"
      >
        ↻ Refresh Trail
      </button>
    </div>

    {#if mergedEvents.length === 0}
      <div class="surface-inset rounded-xl p-4 text-center text-xs text-stone-500">
        No audit events recorded yet.
      </div>
    {:else}
      <div class="space-y-2">
        {#each mergedEvents as ev, i (ev.event_id ?? i)}
          <div class="surface-inset rounded-xl p-3 text-xs">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center gap-2">
                <span class="font-mono text-[10px] text-stone-500">#{ev.seq ?? i + 1}</span>
                <span class="rounded-md border px-1.5 py-0.5 font-mono text-[10px] font-bold {eventBadgeClass(ev.event_type)}">
                  {ev.event_type}
                </span>
                <span class="font-mono text-[11px] text-stone-300">by {ev.actor}</span>
                {#if ev.role}
                  <span class="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-[9px] text-stone-400">{ev.role}</span>
                {/if}
              </div>
              <span class="font-mono text-[10px] text-stone-400">{formatBST(ev.timestamp)}</span>
            </div>
            {#if ev.message}
              <p class="mt-1.5 text-xs text-stone-300">{ev.message}</p>
            {/if}
            {#if ev.payload && Object.keys(ev.payload).length > 0}
              <details class="mt-1.5">
                <summary class="cursor-pointer font-mono text-[10px] text-stone-500 hover:text-stone-300">
                  payload ({Object.keys(ev.payload).length} fields)
                </summary>
                <pre class="mt-1 max-h-36 overflow-auto rounded-lg bg-[#040605] p-2 font-mono text-[10px] text-stone-300">{JSON.stringify(ev.payload, null, 2)}</pre>
              </details>
            {/if}
          </div>
        {/each}
      </div>
    {/if}
  </div>

  <!-- Configuration Revisions -->
  {#if revisions.length > 0}
    <div class="surface-card rounded-2xl p-5">
      <h3 class="mb-3 font-display text-xs font-bold tracking-wider text-stone-200 uppercase">
        Repository &amp; Control-Plane Revisions ({revisions.length})
      </h3>
      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead>
            <tr class="border-b border-white/[0.08] text-[10px] tracking-wider text-stone-400 uppercase">
              <th class="pr-3 pb-2">Rev</th>
              <th class="pr-3 pb-2">Repo / Source</th>
              <th class="pr-3 pb-2">Author</th>
              <th class="pr-3 pb-2">Message</th>
              <th class="pb-2 text-right">Committed (BST)</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-white/[0.05] font-mono text-[11px]">
            {#each revisions as rev (rev.revision + rev.committed_at)}
              <tr class="hover:bg-white/[0.02]">
                <td class="py-2 pr-3 font-bold text-emerald-300">{rev.revision}</td>
                <td class="py-2 pr-3 text-stone-300">{rev.repo} <span class="text-stone-500">({rev.source || 'git'})</span></td>
                <td class="py-2 pr-3 text-stone-200">{rev.author}</td>
                <td class="py-2 pr-3 font-sans text-stone-300">{rev.message}</td>
                <td class="py-2 text-right text-stone-400">{formatBST(rev.committed_at, true)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </div>
  {/if}
</div>
