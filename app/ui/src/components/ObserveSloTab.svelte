<script lang="ts">
  import type { IncidentDetail, IncidentTimeSeries, SloConfig } from '../lib/types';
  import { formatBurn, formatNum, formatPct, severityClass } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';
  import TimeSeriesChart from './TimeSeriesChart.svelte';

  interface Props {
    incident: IncidentDetail;
    sloConfig: SloConfig | null;
    timeseries: IncidentTimeSeries | null;
    timeseriesLoading?: boolean;
    onUpdateSlo: (payload: Partial<SloConfig> & { service: string }) => Promise<void>;
    busy: boolean;
  }

  let { incident, sloConfig, timeseries, timeseriesLoading = false, onUpdateSlo, busy }: Props = $props();

  const slo = $derived(incident.slo);

  let editorOpen = $state(false);
  let editObjective = $state(99.9);
  let editWindowDays = $state(30);
  let editPageThreshold = $state(14.4);
  let editMode = $state<'occurrences' | 'timeslices'>('occurrences');
  let editExclusions = $state<Array<{ id: string; name: string; enabled: boolean }>>([
    { id: 'canary-route', name: 'Canary Route', enabled: true },
    { id: 'mesh-local-rate-limit', name: 'Mesh Local Rate-Limit (429)', enabled: true },
    { id: 'retried-attempt', name: 'Retried Attempts', enabled: true },
  ]);

  $effect(() => {
    if (sloConfig) {
      editObjective = sloConfig.objective;
      editWindowDays = sloConfig.window_days;
      editPageThreshold = sloConfig.page_threshold;
      editMode = sloConfig.mode ?? 'occurrences';
      if (sloConfig.exclusions?.length) {
        editExclusions = sloConfig.exclusions.map((e) => ({
          id: e.id,
          name: e.name ?? e.id,
          enabled: e.enabled,
        }));
      }
    } else if (slo) {
      editObjective = slo.objective;
      editWindowDays = slo.window_days;
    }
  });

  const budgetRemaining = $derived(slo?.error_budget_remaining_pct ?? 100);
  const budgetColor = $derived(
    budgetRemaining <= 10 ? '#ef4444' : budgetRemaining <= 40 ? '#f59e0b' : '#10b981'
  );
  const burnHeadline = $derived(
    slo?.burn_rate_5m ?? slo?.burn_windows?.[0]?.burn_rate ?? 0
  );

  async function saveSlo(e: SubmitEvent) {
    e.preventDefault();
    await onUpdateSlo({
      service: sloConfig?.service ?? incident.service ?? 'payments-api',
      objective: Number(editObjective),
      window_days: Number(editWindowDays),
      page_threshold: Number(editPageThreshold),
      mode: editMode,
      exclusions: editExclusions,
    });
  }
</script>

<div class="space-y-5">
  {#if !slo}
    <div class="rounded-xl border border-dashed border-white/10 bg-[#0F1624] p-8 text-center text-xs text-slate-400">
      No SLO observation data attached to this incident yet.
    </div>
  {:else}
    <!-- 4-Card Hero KPI Strip -->
    <div class="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-4">
      <!-- 1. Edge SLI -->
      <div class="rounded-xl border border-white/[0.08] bg-[#0F1624] p-4">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[11px] font-medium text-slate-400">Edge SLI (User-Visible)</span>
          <ProvenanceBadge label={slo.provenance || 'measured'} />
        </div>
        <div
          class="mt-2 font-mono text-2xl font-bold tabular-nums {slo.edge_sli < slo.objective
            ? 'text-red-400'
            : 'text-emerald-400'}"
        >
          {formatPct(slo.edge_sli, 3)}
        </div>
        <div class="mt-1.5 flex items-center justify-between font-mono text-[11px] text-slate-400">
          <span>Obj {slo.objective.toFixed(2)}%</span>
          <span>Raw err: <strong class="text-amber-300">{formatPct(slo.raw_error_rate, 2)}</strong></span>
        </div>
      </div>

      <!-- 2. 5m Burn Rate -->
      <div class="rounded-xl border border-white/[0.08] bg-[#0F1624] p-4">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[11px] font-medium text-slate-400">5m Burn Rate</span>
          <span class="font-mono text-[10px] text-slate-500">Retry {slo.retry_amplification.toFixed(2)}×</span>
        </div>
        <div
          class="mt-2 font-mono text-2xl font-bold tabular-nums {burnHeadline >= 14.4
            ? 'text-red-400'
            : burnHeadline >= 6
              ? 'text-amber-300'
              : 'text-emerald-400'}"
        >
          {formatBurn(burnHeadline)}
        </div>
        <div class="mt-1.5 font-mono text-[11px] text-slate-400">
          {formatNum(slo.user_visible_errors)} errs / {formatNum(slo.user_visible_total)} reqs
        </div>
      </div>

      <!-- 3. 30d Error Budget -->
      <div class="rounded-xl border border-white/[0.08] bg-[#0F1624] p-4">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[11px] font-medium text-slate-400">{slo.window_days}d Error Budget</span>
          <span class="font-mono text-[10px] text-slate-500">UV-only</span>
        </div>
        <div class="mt-2 font-mono text-2xl font-bold tabular-nums" style="color: {budgetColor}">
          {budgetRemaining.toFixed(1)}%
        </div>
        <div class="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.08]">
          <div
            class="h-full rounded-full transition-all"
            style="width: {Math.max(2, budgetRemaining)}%; background-color: {budgetColor};"
          ></div>
        </div>
      </div>

      <!-- 4. Severity & Blast Radius -->
      <div class="rounded-xl border border-white/[0.08] bg-[#0F1624] p-4">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[11px] font-medium text-slate-400">Severity &amp; Blast Radius</span>
          <span class="rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold {severityClass(incident.severity)}">
            {incident.severity}
          </span>
        </div>
        <div class="mt-2 truncate font-mono text-sm font-bold text-slate-100">
          {incident.blast_radius?.affected_services?.length
            ? incident.blast_radius.affected_services.join(', ')
            : incident.service}
        </div>
        <div class="mt-1.5 flex flex-wrap gap-1.5 font-mono text-[10px]">
          {#if slo.p99_latency_ms != null}
            <span class="rounded bg-white/[0.06] px-1.5 py-0.5 text-cyan-300">p99 {slo.p99_latency_ms.toFixed(0)}ms</span>
          {/if}
          {#if slo.shed_rate_pct != null && slo.shed_rate_pct > 0}
            <span class="rounded bg-sky-500/15 px-1.5 py-0.5 text-sky-300">shed {slo.shed_rate_pct.toFixed(1)}%</span>
          {/if}
          {#if slo.scrape_gap_detected}
            <span class="rounded bg-violet-500/15 px-1.5 py-0.5 text-violet-300">scrape-gap</span>
          {/if}
          {#if slo.counter_reset_handled}
            <span class="rounded bg-emerald-500/15 px-1.5 py-0.5 text-emerald-300">reset-ok</span>
          {/if}
        </div>
      </div>
    </div>

    <!-- Interactive SVG Time-Series Chart -->
    <TimeSeriesChart
      {timeseries}
      fallbackBurnWindows={slo.burn_windows}
      loading={timeseriesLoading}
    />

    <!-- 4-Tier MWMB Burn-Rate Cards -->
    <div>
      <div class="mb-2.5 flex items-center justify-between">
        <h3 class="text-xs font-bold uppercase tracking-wider text-slate-300">
          4-Tier Multi-Window Burn-Rate Ladder
        </h3>
        <span class="font-mono text-[11px] text-slate-500">Long &amp; short windows must both breach</span>
      </div>
      <div class="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {#each slo.burn_windows as w, idx (w.tier ?? idx)}
          <div
            class="rounded-xl border p-3.5 transition {w.firing
              ? 'border-red-500/50 bg-red-950/20'
              : 'border-white/[0.08] bg-[#0F1624]'}"
          >
            <div class="flex items-center justify-between">
              <span class="font-mono text-xs font-bold {w.firing ? 'text-red-300' : 'text-slate-200'}">
                {w.threshold}× <span class="font-normal text-slate-400">({w.long_window}/{w.short_window})</span>
              </span>
              <span
                class="rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase {w.firing
                  ? 'bg-red-500/20 text-red-300'
                  : 'bg-emerald-500/15 text-emerald-300'}"
              >
                {w.firing ? 'FIRING' : 'OK'}
              </span>
            </div>
            <div class="mt-2 flex items-baseline justify-between">
              <span class="font-mono text-xl font-bold tabular-nums {w.firing ? 'text-red-400' : 'text-slate-100'}">
                {formatBurn(w.burn_rate)}
              </span>
              <span class="font-mono text-[10px] text-slate-400 uppercase">{w.severity || 'page'}</span>
            </div>
            {#if w.long_burn_rate != null || w.short_burn_rate != null}
              <div class="mt-2 flex justify-between border-t border-white/[0.06] pt-2 font-mono text-[10px] text-slate-400">
                <span>long: {formatBurn(w.long_burn_rate)}</span>
                <span>short: {formatBurn(w.short_burn_rate)}</span>
              </div>
            {/if}
          </div>
        {/each}
      </div>
    </div>

    <!-- Per-Rule Exclusion Breakdown (Visual Bars + Exact Counts) -->
    <div class="rounded-xl border border-white/[0.08] bg-[#0F1624] p-5">
      <div class="mb-3.5 flex items-center justify-between">
        <div>
          <h3 class="text-xs font-bold uppercase tracking-wider text-slate-300">
            Per-Rule Exclusion Impact Breakdown
          </h3>
          <p class="mt-0.5 text-[11px] text-slate-500">
            Raw requests ({formatNum(slo.raw_total_requests)}) → User-Visible ({formatNum(slo.user_visible_total)})
          </p>
        </div>
        <span class="font-mono text-[10px] text-slate-400">{slo.exclusion_impacts.length} rules evaluated</span>
      </div>

      {#if slo.exclusion_impacts.length === 0}
        <div class="rounded-lg border border-white/[0.06] bg-[#080C14] p-4 text-center text-xs text-slate-500">
          No exclusion rules removed requests in this window.
        </div>
      {:else}
        <div class="space-y-3">
          {#each slo.exclusion_impacts as ex (ex.rule_id)}
            {@const sharePct =
              slo.raw_error_requests > 0
                ? Math.min(100, (ex.removed_errors / slo.raw_error_requests) * 100)
                : 0}
            <div class="rounded-lg border border-white/[0.06] bg-[#080C14] p-3">
              <div class="flex flex-wrap items-center justify-between gap-2 font-mono text-xs">
                <div class="flex items-center gap-2">
                  <span class="font-semibold text-slate-100">{ex.rule_name || ex.rule_id}</span>
                  <span class="text-[10px] text-slate-500">{ex.rule_id}</span>
                </div>
                <div class="flex items-center gap-4 text-[11px]">
                  <span class="text-slate-400">Reqs: <strong class="text-slate-200">{formatNum(ex.removed_requests)}</strong></span>
                  <span class="text-slate-400">Errs: <strong class="text-amber-300">{formatNum(ex.removed_errors)}</strong></span>
                  <span class="text-slate-400">
                    SLI w/o rule: <strong class="text-cyan-300">{ex.recomputed_sli_without != null ? formatPct(ex.recomputed_sli_without, 3) : '—'}</strong>
                  </span>
                </div>
              </div>
              <div class="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.07]">
                <div class="h-full rounded-full bg-amber-400/80 transition-all" style="width: {sharePct}%"></div>
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </div>

    <!-- Collapsible Live SLO Objective Editor -->
    <div class="rounded-xl border border-white/[0.08] bg-[#0F1624]">
      <button
        type="button"
        onclick={() => (editorOpen = !editorOpen)}
        class="flex w-full items-center justify-between px-5 py-3.5 text-left transition hover:bg-white/[0.02]"
      >
        <div class="flex items-center gap-2.5">
          <span class="text-xs font-bold uppercase tracking-wider text-slate-200">
            Live SLO Objective Editor
          </span>
          <span class="rounded bg-cyan-500/15 px-2 py-0.5 font-mono text-[10px] text-cyan-300">
            PUT /slo · Recompute Without Re-Ingest
          </span>
        </div>
        <span class="font-mono text-xs text-slate-400">{editorOpen ? '▾ Collapse' : '▸ Configure'}</span>
      </button>

      {#if editorOpen}
        <form onsubmit={saveSlo} class="space-y-4 border-t border-white/[0.07] p-5 text-xs">
          <div class="grid grid-cols-1 gap-3 sm:grid-cols-4">
            <label class="block">
              <span class="text-[10px] uppercase tracking-wider text-slate-400">Objective (%)</span>
              <input
                type="number"
                step="0.01"
                min="90"
                max="99.999"
                bind:value={editObjective}
                class="mt-1 w-full rounded-lg border border-white/10 bg-[#080C14] px-3 py-2 font-mono text-xs text-slate-100 outline-none focus:border-cyan-500"
              />
            </label>
            <label class="block">
              <span class="text-[10px] uppercase tracking-wider text-slate-400">Window (days)</span>
              <input
                type="number"
                min="1"
                max="90"
                bind:value={editWindowDays}
                class="mt-1 w-full rounded-lg border border-white/10 bg-[#080C14] px-3 py-2 font-mono text-xs text-slate-100 outline-none focus:border-cyan-500"
              />
            </label>
            <label class="block">
              <span class="text-[10px] uppercase tracking-wider text-slate-400">Page Burn (×)</span>
              <input
                type="number"
                step="0.1"
                min="1"
                bind:value={editPageThreshold}
                class="mt-1 w-full rounded-lg border border-white/10 bg-[#080C14] px-3 py-2 font-mono text-xs text-slate-100 outline-none focus:border-cyan-500"
              />
            </label>
            <div class="block">
              <span class="text-[10px] uppercase tracking-wider text-slate-400">Budgeting Mode</span>
              <div class="mt-1 grid grid-cols-2 rounded-lg border border-white/10 bg-[#080C14] p-0.5 font-mono text-[11px]">
                <button
                  type="button"
                  onclick={() => (editMode = 'occurrences')}
                  class="rounded-md py-1.5 {editMode === 'occurrences' ? 'bg-cyan-500/20 text-cyan-300' : 'text-slate-400'}"
                >occurrences</button>
                <button
                  type="button"
                  onclick={() => (editMode = 'timeslices')}
                  class="rounded-md py-1.5 {editMode === 'timeslices' ? 'bg-cyan-500/20 text-cyan-300' : 'text-slate-400'}"
                >timeslices</button>
              </div>
            </div>
          </div>

          <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-white/[0.06] bg-[#080C14] px-3.5 py-2.5">
            <div class="flex flex-wrap items-center gap-4">
              {#each editExclusions as ex (ex.id)}
                <label class="flex cursor-pointer items-center gap-2 text-xs text-slate-300">
                  <input type="checkbox" bind:checked={ex.enabled} class="h-3.5 w-3.5 accent-cyan-500" />
                  <span>{ex.name}</span>
                </label>
              {/each}
            </div>
            <button
              type="submit"
              disabled={busy}
              class="rounded-lg bg-cyan-500 px-4 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:opacity-50"
            >
              {busy ? 'Recomputing...' : 'Apply & Recompute'}
            </button>
          </div>
        </form>
      {/if}
    </div>
  {/if}
</div>
