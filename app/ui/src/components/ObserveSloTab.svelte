<script lang="ts">
  import { CheckCircle2, ChevronDown, ChevronRight, Flame, MinusCircle, SlidersHorizontal } from 'lucide-svelte';
  import type { IncidentDetail, IncidentTimeSeries, SloConfig } from '../lib/types';
  import { formatBurn, formatNum, formatPct, severityClass } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';
  import TimeSeriesChart from './TimeSeriesChart.svelte';
  import ServiceMeshMap from './ServiceMeshMap.svelte';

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
  let exclusionsExpanded = $state(false);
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

  const budgetRemaining = $derived(Math.max(0, Math.min(100, slo?.error_budget_remaining_pct ?? 100)));
  const budgetColor = $derived(
    budgetRemaining <= 10 ? '#f87171' : budgetRemaining <= 40 ? '#fbbf24' : '#34d399'
  );
  const burnHeadline = $derived(
    slo?.burn_rate_5m ?? slo?.burn_windows?.[0]?.burn_rate ?? 0
  );
  const anyExclusionRemoved = $derived(
    (slo?.exclusion_impacts ?? []).some((e) => e.removed_requests > 0 || e.removed_errors > 0)
  );

  // Radial SVG arc math (r=28, circumference=2*pi*28 ≈ 175.93)
  const ARC_R = 28;
  const ARC_C = 2 * Math.PI * ARC_R;
  const arcOffset = $derived(ARC_C * (1 - budgetRemaining / 100));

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
  <ServiceMeshMap {incident} />

  {#if !slo}
    <div class="surface-card rounded-xl border-dashed p-8 text-center text-sm text-stone-400">
      No SLO observation data attached to this incident yet.
    </div>
  {:else}
    <!-- KPI Strip -->
    <div class="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-12">
      <!-- 1. Edge SLI -->
      <div class="surface-card rounded-xl p-5 xl:col-span-3">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-medium text-stone-300">Edge SLI (User-Visible)</span>
          <ProvenanceBadge label={slo.provenance || 'measured'} />
        </div>
        <div
          class="mt-2 font-mono text-3xl font-bold tracking-tight tabular-nums {slo.edge_sli < slo.objective
            ? 'text-red-400'
            : 'text-emerald-300'}"
        >
          {formatPct(slo.edge_sli, 2)}
        </div>
        <div class="mt-2 flex items-center justify-between font-mono text-xs text-stone-400">
          <span>Obj {slo.objective.toFixed(2)}%</span>
          <span>Raw err <strong class="text-amber-300">{formatPct(slo.raw_error_rate, 2)}</strong></span>
        </div>
      </div>

      <!-- 2. 5m Burn Rate -->
      <div class="surface-card rounded-xl p-5 xl:col-span-3">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-medium text-stone-300">5m Burn Rate</span>
          <span class="font-mono text-[11px] text-stone-400">Retry {slo.retry_amplification.toFixed(2)}×</span>
        </div>
        <div
          class="mt-2 font-mono text-3xl font-bold tracking-tight tabular-nums {burnHeadline >= 14.4
            ? 'text-red-400'
            : burnHeadline >= 6
              ? 'text-amber-300'
              : 'text-emerald-300'}"
        >
          {formatBurn(burnHeadline)}
        </div>
        <div class="mt-2 font-mono text-xs text-stone-400">
          {formatNum(slo.user_visible_errors)} errs / {formatNum(slo.user_visible_total)} reqs
        </div>
      </div>

      <!-- 3. 30d Error Budget Gauge -->
      <div class="surface-card flex items-center justify-between gap-4 rounded-xl p-5 xl:col-span-3">
        <div>
          <span class="text-xs font-medium text-stone-300">{slo.window_days}d Error Budget</span>
          <div class="mt-1.5 font-mono text-3xl font-bold tracking-tight tabular-nums" style="color: {budgetColor}">
            {budgetRemaining.toFixed(1)}%
          </div>
          <div class="mt-1 text-xs text-stone-400">User-visible budget left</div>
        </div>
        <svg viewBox="0 0 72 72" class="h-16 w-16 shrink-0 -rotate-90" aria-hidden="true">
          <circle cx="36" cy="36" r={ARC_R} fill="none" stroke="rgba(255,255,255,0.08)" stroke-width="6" />
          <circle
            cx="36"
            cy="36"
            r={ARC_R}
            fill="none"
            stroke={budgetColor}
            stroke-width="6"
            stroke-linecap="round"
            stroke-dasharray={ARC_C}
            stroke-dashoffset={arcOffset}
          />
        </svg>
      </div>

      <!-- 4. Severity & Blast Radius -->
      <div class="surface-card rounded-xl p-5 xl:col-span-3">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-medium text-stone-300">Blast Radius</span>
          <span class="rounded-md border px-2 py-0.5 font-mono text-[11px] font-bold {severityClass(incident.severity)}">
            {incident.severity}
          </span>
        </div>
        <div class="mt-2.5 truncate font-mono text-sm font-bold text-white">
          {incident.blast_radius?.affected_services?.length
            ? incident.blast_radius.affected_services.join(', ')
            : incident.service}
        </div>
        <div class="mt-2 flex flex-wrap gap-1.5 font-mono text-[11px]">
          {#if slo.p99_latency_ms != null}
            <span class="rounded-md bg-white/[0.07] px-2 py-0.5 text-sky-300">p99 {slo.p99_latency_ms.toFixed(0)}ms</span>
          {/if}
          {#if slo.shed_rate_pct != null && slo.shed_rate_pct > 0}
            <span class="rounded-md bg-sky-500/15 px-2 py-0.5 text-sky-300">shed {slo.shed_rate_pct.toFixed(1)}%</span>
          {/if}
          {#if slo.scrape_gap_detected}
            <span class="rounded-md bg-amber-400/15 px-2 py-0.5 text-amber-300">scrape-gap</span>
          {/if}
          {#if slo.counter_reset_handled}
            <span class="rounded-md bg-emerald-500/15 px-2 py-0.5 text-emerald-300">reset-ok</span>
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

    <!-- 4-Tier MWMB Burn-Rate Ladder -->
    <div>
      <div class="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <h3 class="font-display text-sm font-bold text-stone-100">
          Multi-Window Burn-Rate Ladder
        </h3>
        <span class="text-xs text-stone-400">Long &amp; short windows must both breach to fire</span>
      </div>
      <div class="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {#each slo.burn_windows as w, idx (w.tier ?? idx)}
          {@const eligible = w.window_eligible !== false}
          {@const showSplit =
            eligible &&
            w.long_burn_rate != null &&
            w.short_burn_rate != null &&
            Math.abs(w.long_burn_rate - w.short_burn_rate) > 0.05}
          <div
            class="rounded-xl border p-4 transition-colors duration-200 {w.firing
              ? 'border-red-500/50 bg-gradient-to-b from-red-950/35 to-[#0B100E]'
              : !eligible
                ? 'border-white/[0.06] bg-[#090D0B] opacity-80'
                : 'surface-card'}"
          >
            <div class="flex items-center justify-between gap-2">
              <span class="font-mono text-xs font-bold {w.firing ? 'text-red-300' : 'text-stone-200'}">
                {w.threshold}× <span class="font-normal text-stone-400">({w.long_window}/{w.short_window})</span>
              </span>
              {#if w.firing}
                <span class="inline-flex items-center gap-1 rounded-md bg-red-500/20 px-2 py-0.5 font-mono text-[11px] font-bold text-red-300">
                  <Flame class="h-3 w-3" /> FIRING
                </span>
              {:else if !eligible}
                <span
                  class="inline-flex items-center gap-1 rounded-md bg-white/[0.06] px-2 py-0.5 font-mono text-[11px] font-semibold text-stone-400"
                  title="Observed telemetry window is shorter than this tier's {w.short_window} short window"
                >
                  <MinusCircle class="h-3 w-3" /> N/A
                </span>
              {:else}
                <span class="inline-flex items-center gap-1 rounded-md bg-emerald-500/15 px-2 py-0.5 font-mono text-[11px] font-bold text-emerald-300">
                  <CheckCircle2 class="h-3 w-3" /> OK
                </span>
              {/if}
            </div>

            <div class="mt-2.5 flex items-baseline justify-between">
              <span class="font-mono text-2xl font-bold tabular-nums {w.firing ? 'text-red-400' : !eligible ? 'text-stone-400' : 'text-white'}">
                {eligible ? formatBurn(w.burn_rate) : '—'}
              </span>
              <span class="font-mono text-[11px] text-stone-400 uppercase">{w.severity || 'page'}</span>
            </div>

            {#if !eligible}
              <div class="mt-2 border-t border-white/[0.06] pt-2 text-xs text-stone-400">
                Needs ≥{w.short_window} data window
              </div>
            {:else if showSplit}
              <div class="mt-2 flex justify-between border-t border-white/[0.06] pt-2 font-mono text-[11px] text-stone-400">
                <span>long: {formatBurn(w.long_burn_rate)}</span>
                <span>short: {formatBurn(w.short_burn_rate)}</span>
              </div>
            {/if}
          </div>
        {/each}
      </div>
    </div>

    <!-- Exclusion Breakdown (collapses to 1 line when all 0) -->
    <div class="surface-card rounded-xl p-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <h3 class="font-display text-sm font-bold text-stone-100">Exclusions</h3>
          <span class="font-mono text-xs text-stone-400">
            Raw {formatNum(slo.raw_total_requests)} → User-visible {formatNum(slo.user_visible_total)}
          </span>
          {#if !anyExclusionRemoved}
            <span class="rounded-md bg-white/[0.06] px-2 py-0.5 text-xs text-stone-300">
              {slo.exclusion_impacts.length} rules evaluated · 0 requests excluded
            </span>
          {/if}
        </div>
        {#if slo.exclusion_impacts.length > 0 && !anyExclusionRemoved}
          <button
            type="button"
            onclick={() => (exclusionsExpanded = !exclusionsExpanded)}
            class="inline-flex items-center gap-1 rounded-lg border border-white/10 px-2.5 py-1 text-xs text-stone-300 hover:border-white/25 hover:text-white"
          >
            {#if exclusionsExpanded}
              <ChevronDown class="h-3.5 w-3.5" /> Hide rules
            {:else}
              <ChevronRight class="h-3.5 w-3.5" /> Show rules
            {/if}
          </button>
        {/if}
      </div>

      {#if slo.exclusion_impacts.length > 0 && (anyExclusionRemoved || exclusionsExpanded)}
        <div class="mt-3 space-y-2.5">
          {#each slo.exclusion_impacts as ex (ex.rule_id)}
            {@const sharePct =
              slo.raw_error_requests > 0
                ? Math.min(100, (ex.removed_errors / slo.raw_error_requests) * 100)
                : 0}
            <div class="surface-inset rounded-xl p-3.5">
              <div class="flex flex-wrap items-center justify-between gap-2 font-mono text-xs">
                <span class="font-semibold text-stone-100">{ex.rule_name || ex.rule_id}</span>
                <div class="flex items-center gap-4 text-xs">
                  <span class="text-stone-400">Reqs: <strong class="text-stone-200">{formatNum(ex.removed_requests)}</strong></span>
                  <span class="text-stone-400">Errs: <strong class="text-amber-300">{formatNum(ex.removed_errors)}</strong></span>
                  <span class="text-stone-400">
                    SLI w/o rule: <strong class="text-emerald-300">{ex.recomputed_sli_without != null ? formatPct(ex.recomputed_sli_without, 2) : '—'}</strong>
                  </span>
                </div>
              </div>
              <div class="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.08]">
                <div class="h-full rounded-full bg-amber-400/85 transition-all" style="width: {sharePct}%"></div>
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </div>

    <!-- Collapsible Live SLO Objective Editor -->
    <div class="surface-card rounded-xl">
      <button
        type="button"
        onclick={() => (editorOpen = !editorOpen)}
        class="flex w-full items-center justify-between px-4 py-3 text-left transition-colors duration-200 hover:bg-white/[0.02]"
        title="PUT /slo — Recompute without re-ingest"
      >
        <div class="flex items-center gap-2">
          <SlidersHorizontal class="h-4 w-4 text-emerald-300" />
          <span class="font-display text-sm font-bold text-stone-100">SLO Policy Editor</span>
          <span class="text-xs text-stone-400">Recompute without re-ingest</span>
        </div>
        <span class="inline-flex items-center gap-1 text-xs text-stone-300">
          {#if editorOpen}
            <ChevronDown class="h-4 w-4" /> Collapse
          {:else}
            <ChevronRight class="h-4 w-4" /> Configure
          {/if}
        </span>
      </button>

      {#if editorOpen}
        <form onsubmit={saveSlo} class="space-y-4 border-t border-white/[0.08] p-4 text-xs">
          <div class="grid grid-cols-1 gap-3 sm:grid-cols-4">
            <label class="block">
              <span class="text-[11px] font-medium text-stone-300">Objective (%)</span>
              <input
                type="number"
                step="0.01"
                min="90"
                max="99.999"
                bind:value={editObjective}
                class="mt-1 w-full rounded-xl border border-white/10 bg-[#060908] px-3 py-2 font-mono text-xs text-stone-100 outline-none focus:border-emerald-400"
              />
            </label>
            <label class="block">
              <span class="text-[11px] font-medium text-stone-300">Window (days)</span>
              <input
                type="number"
                min="1"
                max="90"
                bind:value={editWindowDays}
                class="mt-1 w-full rounded-xl border border-white/10 bg-[#060908] px-3 py-2 font-mono text-xs text-stone-100 outline-none focus:border-emerald-400"
              />
            </label>
            <label class="block">
              <span class="text-[11px] font-medium text-stone-300">Page Burn (×)</span>
              <input
                type="number"
                step="0.1"
                min="1"
                bind:value={editPageThreshold}
                class="mt-1 w-full rounded-xl border border-white/10 bg-[#060908] px-3 py-2 font-mono text-xs text-stone-100 outline-none focus:border-emerald-400"
              />
            </label>
            <div class="block">
              <span class="text-[11px] font-medium text-stone-300">Budgeting Mode</span>
              <div class="mt-1 grid grid-cols-2 rounded-xl border border-white/10 bg-[#060908] p-0.5 font-mono text-xs">
                <button
                  type="button"
                  onclick={() => (editMode = 'occurrences')}
                  class="rounded-lg py-1.5 {editMode === 'occurrences' ? 'bg-emerald-400/20 text-emerald-300' : 'text-stone-400'}"
                >occurrences</button>
                <button
                  type="button"
                  onclick={() => (editMode = 'timeslices')}
                  class="rounded-lg py-1.5 {editMode === 'timeslices' ? 'bg-emerald-400/20 text-emerald-300' : 'text-stone-400'}"
                >timeslices</button>
              </div>
            </div>
          </div>

          <div class="surface-inset flex flex-wrap items-center justify-between gap-3 rounded-xl px-3.5 py-2.5">
            <div class="flex flex-wrap items-center gap-4">
              {#each editExclusions as ex (ex.id)}
                <label class="flex cursor-pointer items-center gap-2 text-xs text-stone-200">
                  <input type="checkbox" bind:checked={ex.enabled} class="h-3.5 w-3.5 accent-emerald-400" />
                  <span>{ex.name}</span>
                </label>
              {/each}
            </div>
            <button
              type="submit"
              disabled={busy}
              class="rounded-xl bg-emerald-400 px-4 py-1.5 text-xs font-bold text-stone-950 transition-colors duration-200 hover:bg-emerald-300 disabled:opacity-50"
            >
              {busy ? 'Recomputing...' : 'Apply & Recompute'}
            </button>
          </div>
        </form>
      {/if}
    </div>
  {/if}
</div>
