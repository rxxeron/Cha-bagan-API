<script lang="ts">
  import { Bell, Bot, CheckCircle2, Flame, RefreshCw, User } from 'lucide-svelte';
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

  function isAgentActor(actor: string): boolean {
    const a = (actor || '').toLowerCase();
    return (
      a.includes('agent') ||
      a.includes('guardrail') ||
      a.includes('rules') ||
      a.includes('llm') ||
      a.includes('fault') ||
      a === 'system'
    );
  }

  function eventBadgeClass(type: string): string {
    const t = type.toLowerCase();
    if (t.includes('refused') || t.includes('kill_switch') || t.includes('injection') || t.includes('guardrail')) {
      return 'bg-red-500/15 text-red-300 border-red-500/40';
    }
    if (t.includes('approved') || t.includes('verified') || t.includes('closed') || t.includes('resolved') || t.includes('removed')) {
      return 'bg-emerald-400/15 text-emerald-300 border-emerald-400/40';
    }
    if (t.includes('replayed') || t.includes('executed') || t.includes('escalated')) {
      return 'bg-amber-400/15 text-amber-200 border-amber-400/40';
    }
    return 'bg-sky-400/15 text-sky-300 border-sky-400/40';
  }
</script>

<div class="space-y-4">
  <!-- Calibration & Operator Learning -->
  {#if calibration}
    {@const confirmedCount = calibration.confirmed_attribution_count ?? 0}
    {@const attributedCount = calibration.attributed_count ?? calibration.total_incidents}
    <div class="surface-card rounded-xl p-5">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <h3 class="font-display text-sm font-bold text-stone-100">
            Calibration &amp; Operator Learning
          </h3>
          <ProvenanceBadge label="measured" />
        </div>
        <span class="font-mono text-xs text-stone-400" title="GET /calibration">
          {calibration.total_incidents} incident(s) evaluated
        </span>
      </div>
      <div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div class="surface-inset rounded-xl p-3.5">
          <div class="text-xs font-medium text-stone-300">Operator-Confirmed</div>
          <div class="mt-1 font-mono text-xl font-bold tabular-nums text-emerald-300">
            {confirmedCount} / {attributedCount}
          </div>
          <div class="mt-0.5 text-[11px] text-stone-400">attributions verified</div>
        </div>
        <div class="surface-inset rounded-xl p-3.5">
          <div class="text-xs font-medium text-stone-300">Abstention Rate</div>
          <div class="mt-1 font-mono text-xl font-bold tabular-nums text-sky-300">
            {formatPct(calibration.abstention_rate, 1)}
          </div>
          <div class="mt-0.5 text-[11px] text-stone-400">blind-spot deferrals</div>
        </div>
        <div class="surface-inset rounded-xl p-3.5">
          <div class="text-xs font-medium text-stone-300">Evidence Validity</div>
          <div class="mt-1 font-mono text-xl font-bold tabular-nums text-emerald-300">
            {formatPct(calibration.evidence_validity_rate, 1)}
          </div>
          <div class="mt-0.5 text-[11px] text-stone-400">cited IDs grounded</div>
        </div>
        <div class="surface-inset rounded-xl p-3.5">
          <div class="text-xs font-medium text-stone-300">Corrections Reused</div>
          <div class="mt-1 font-mono text-xl font-bold tabular-nums text-amber-300">
            {calibration.operator_corrections_reused}
          </div>
          <div class="mt-0.5 text-[11px] text-stone-400">learned from operators</div>
        </div>
      </div>
    </div>
  {/if}

  <!-- Platform Self-Alerts -->
  <div class="surface-card rounded-xl p-5">
    <div class="mb-3 flex items-center justify-between">
      <div class="flex items-center gap-2">
        <Bell class="h-4 w-4 text-amber-300" />
        <h3 class="font-display text-sm font-bold text-stone-100" title="R13 / 14B operational self-alerts from GET /alerts">
          Platform Self-Alerts
        </h3>
      </div>
      <span class="font-mono text-xs text-stone-400">{alerts.length} configured</span>
    </div>

    {#if alerts.length === 0}
      <div class="surface-inset rounded-xl p-3 text-sm text-stone-400">
        No alerts reported by backend yet.
      </div>
    {:else}
      <div class="grid grid-cols-1 gap-3 md:grid-cols-3">
        {#each alerts as al (al.id)}
          {@const firing = al.status.toLowerCase() === 'firing'}
          <div
            class="rounded-xl border p-3.5 {firing
              ? 'border-red-500/60 bg-red-950/25'
              : 'surface-inset'}"
          >
            <div class="flex items-center justify-between gap-2">
              <span class="text-xs font-bold {firing ? 'text-red-200' : 'text-stone-100'}">
                {al.name}
              </span>
              <span
                class="inline-flex shrink-0 items-center gap-1 rounded-md px-2 py-0.5 font-mono text-[11px] font-bold uppercase {firing
                  ? 'bg-red-500/25 text-red-200'
                  : 'bg-emerald-400/15 text-emerald-300'}"
              >
                {#if firing}
                  <Flame class="h-3 w-3" /> FIRING
                {:else}
                  <CheckCircle2 class="h-3 w-3" /> OK
                {/if}
              </span>
            </div>
            <p class="mt-1.5 text-xs leading-relaxed text-stone-300">{al.description}</p>
            {#if al.current_value !== undefined || al.threshold !== undefined}
              <div class="mt-2.5 flex items-center justify-between border-t border-white/[0.06] pt-2 font-mono text-[11px] text-stone-400">
                {#if al.current_value !== undefined}
                  <span>value: <strong class="text-stone-100">{al.current_value}</strong></span>
                {/if}
                {#if al.threshold !== undefined}
                  <span>threshold: <strong class="text-stone-200">{al.threshold}</strong></span>
                {/if}
              </div>
            {/if}
          </div>
        {/each}
      </div>
    {/if}
  </div>

  <!-- Event-Sourced Audit Log -->
  <div class="surface-card rounded-xl p-5">
    <div class="mb-3 flex items-center justify-between">
      <div>
        <h3 class="font-display text-sm font-bold text-stone-100">
          Audit Trail ({mergedEvents.length})
        </h3>
        <p class="text-xs text-stone-400">
          Append-only history for <span class="font-mono text-stone-200">{incident.id}</span> · UTC+6 (BST)
        </p>
      </div>
      <button
        type="button"
        onclick={onRefreshHistory}
        class="inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-[#060908] px-3 py-1.5 text-xs text-stone-200 transition-colors duration-200 hover:border-white/25 hover:text-white"
      >
        <RefreshCw class="h-3.5 w-3.5" /> Refresh
      </button>
    </div>

    {#if mergedEvents.length === 0}
      <div class="surface-inset rounded-xl p-4 text-center text-sm text-stone-400">
        No audit events recorded yet.
      </div>
    {:else}
      <div class="space-y-2">
        {#each mergedEvents as ev, i (ev.event_id ?? i)}
          {@const agent = isAgentActor(ev.actor)}
          <div class="surface-inset rounded-xl p-3 text-xs">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex flex-wrap items-center gap-2">
                <span class="font-mono text-[11px] text-stone-400">#{ev.seq ?? i + 1}</span>
                <span class="rounded-md border px-2 py-0.5 font-mono text-[11px] font-bold {eventBadgeClass(ev.event_type)}">
                  {ev.event_type}
                </span>
                <span
                  class="inline-flex items-center gap-1 rounded-md px-2 py-0.5 font-mono text-[11px] {agent
                    ? 'bg-sky-400/12 text-sky-200'
                    : 'bg-emerald-400/12 text-emerald-200'}"
                >
                  {#if agent}
                    <Bot class="h-3 w-3" />
                  {:else}
                    <User class="h-3 w-3" />
                  {/if}
                  {ev.actor}
                </span>
                {#if ev.role}
                  <span class="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-[11px] text-stone-300">{ev.role}</span>
                {/if}
              </div>
              <span class="font-mono text-[11px] text-stone-400">{formatBST(ev.timestamp)}</span>
            </div>
            {#if ev.message}
              <p class="mt-1.5 text-[13px] leading-relaxed text-stone-200">{ev.message}</p>
            {/if}
            {#if ev.payload && Object.keys(ev.payload).length > 0}
              <details class="mt-1.5">
                <summary class="cursor-pointer font-mono text-[11px] text-stone-400 hover:text-stone-200">
                  payload ({Object.keys(ev.payload).length} fields)
                </summary>
                <pre class="mt-1 max-h-36 overflow-auto rounded-lg bg-[#040605] p-2 font-mono text-[11px] text-stone-200">{JSON.stringify(ev.payload, null, 2)}</pre>
              </details>
            {/if}
          </div>
        {/each}
      </div>
    {/if}
  </div>

  <!-- Configuration Revisions -->
  {#if revisions.length > 0}
    <div class="surface-card rounded-xl p-5">
      <h3 class="mb-3 font-display text-sm font-bold text-stone-100">
        Control-Plane Revisions ({revisions.length})
      </h3>
      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead>
            <tr class="border-b border-white/[0.08] text-[11px] font-medium text-stone-400">
              <th class="pr-3 pb-2">Rev</th>
              <th class="pr-3 pb-2">Repo / Source</th>
              <th class="pr-3 pb-2">Author</th>
              <th class="pr-3 pb-2">Message</th>
              <th class="pb-2 text-right">Committed (BST)</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-white/[0.06] font-mono text-xs">
            {#each revisions as rev (rev.revision + rev.committed_at)}
              <tr class="hover:bg-white/[0.02]">
                <td class="py-2 pr-3 font-bold text-emerald-300">{rev.revision}</td>
                <td class="py-2 pr-3 text-stone-200">{rev.repo} <span class="text-stone-400">({rev.source || 'git'})</span></td>
                <td class="py-2 pr-3 text-stone-200">{rev.author}</td>
                <td class="py-2 pr-3 font-sans text-stone-200">{rev.message || rev.path || '—'}</td>
                <td class="py-2 text-right text-stone-400">{formatBST(rev.committed_at, true)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </div>
  {/if}
</div>
