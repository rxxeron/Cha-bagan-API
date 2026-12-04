<script lang="ts">
  import type { IncidentDetail } from '../lib/types';
  import { formatBST, severityClass, statusClass } from '../lib/format';

  interface Props {
    incidents: IncidentDetail[];
    selectedIncidentId: string | null;
    onSelectIncident: (id: string) => void;
    onRefresh: () => Promise<void>;
    onOpenScenarioDrawer: () => void;
  }

  let {
    incidents,
    selectedIncidentId,
    onSelectIncident,
    onRefresh,
    onOpenScenarioDrawer,
  }: Props = $props();

  let severityFilter = $state<string>('ALL');
  let searchQuery = $state('');

  const filtered = $derived(
    incidents.filter((inc) => {
      if (severityFilter !== 'ALL' && inc.severity !== severityFilter) return false;
      const q = searchQuery.trim().toLowerCase();
      if (q) {
        return (
          inc.id.toLowerCase().includes(q) ||
          inc.title.toLowerCase().includes(q) ||
          inc.service.toLowerCase().includes(q) ||
          inc.status.toLowerCase().includes(q)
        );
      }
      return true;
    })
  );

  function accentBar(sev: string): string {
    if (sev === 'SEV-1') return 'bg-red-500';
    if (sev === 'SEV-2') return 'bg-amber-400';
    if (sev === 'SEV-3') return 'bg-emerald-400';
    return 'bg-stone-500';
  }
</script>

<aside class="flex w-full shrink-0 flex-col border-r border-white/[0.075] bg-[#080C0A] lg:w-[300px]">
  <!-- Queue Header -->
  <div class="space-y-2.5 border-b border-white/[0.07] p-3.5">
    <div class="flex items-center justify-between">
      <div class="flex items-center gap-2">
        <span class="font-display text-xs font-bold tracking-wider text-stone-200 uppercase">Incidents</span>
        <span class="rounded-full border border-white/10 bg-white/[0.04] px-2 py-0.5 font-mono text-[10px] font-semibold text-stone-300">
          {filtered.length}
        </span>
      </div>
      <button
        type="button"
        onclick={onRefresh}
        class="rounded-lg border border-white/[0.08] bg-[#0D1310] px-2 py-1 font-mono text-[10px] text-stone-400 transition hover:border-white/20 hover:text-white"
        title="Refresh incident queue"
      >↻</button>
    </div>

    <input
      type="search"
      bind:value={searchQuery}
      placeholder="Search ID, service, status..."
      class="w-full rounded-xl border border-white/[0.08] bg-[#060908] px-3 py-1.5 text-xs text-stone-200 outline-none placeholder:text-stone-500 focus:border-emerald-400/60"
    />

    <div class="flex items-center gap-1">
      {#each [
        { key: 'ALL', label: 'All' },
        { key: 'SEV-1', label: 'SEV-1' },
        { key: 'SEV-2', label: 'SEV-2' },
        { key: 'SEV-3', label: 'SEV-3' },
        { key: 'UNATTRIBUTED', label: 'UNATT' },
      ] as f (f.key)}
        <button
          type="button"
          onclick={() => (severityFilter = f.key)}
          class="flex-1 rounded-lg border py-1 font-mono text-[10px] font-medium transition {severityFilter === f.key
            ? 'border-emerald-400/50 bg-emerald-400/15 text-emerald-200'
            : 'border-white/[0.06] bg-[#060908] text-stone-400 hover:text-stone-200'}"
        >
          {f.label}
        </button>
      {/each}
    </div>
  </div>

  <!-- Incident Cards -->
  <div class="flex-1 space-y-2 overflow-y-auto p-3">
    {#if filtered.length === 0}
      <div class="surface-inset rounded-2xl border-dashed p-6 text-center">
        <p class="text-xs font-medium text-stone-300">No matching incidents</p>
        <p class="mt-1 text-[11px] text-stone-500">Launch a scenario to populate the queue.</p>
        <button
          type="button"
          onclick={onOpenScenarioDrawer}
          class="mt-3 rounded-xl bg-emerald-400/15 px-3 py-1.5 font-mono text-[11px] font-semibold text-emerald-300 hover:bg-emerald-400/25"
        >
          + Run Scenario
        </button>
      </div>
    {:else}
      {#each filtered as inc (inc.id)}
        {@const active = inc.id === selectedIncidentId}
        <button
          type="button"
          onclick={() => onSelectIncident(inc.id)}
          class="relative w-full overflow-hidden rounded-2xl border p-3 pl-3.5 text-left transition-all {active
            ? 'border-emerald-400/55 bg-gradient-to-br from-emerald-950/50 to-[#0E1512] shadow-[0_0_24px_-10px_rgba(52,211,153,0.45)]'
            : 'border-white/[0.07] bg-[#0C120F] hover:border-white/15 hover:bg-[#111815]'}"
        >
          <span class="absolute inset-y-0 left-0 w-1 {accentBar(inc.severity)}"></span>

          <div class="flex items-center justify-between gap-1.5">
            <div class="flex min-w-0 items-center gap-1.5">
              <span class="font-mono text-xs font-bold text-white">{inc.id}</span>
              {#if inc.scenario_id}
                <span class="rounded-md bg-white/[0.07] px-1.5 py-0.5 font-mono text-[9px] text-stone-300">
                  {inc.scenario_id}
                </span>
              {/if}
              {#if inc.prompt_injection_flagged}
                <span class="rounded-md bg-red-500/20 px-1 py-0.5 font-mono text-[9px] font-bold text-red-300">
                  ⚠ INJ
                </span>
              {/if}
            </div>
            <span class="shrink-0 rounded-md border px-1.5 py-0.5 font-mono text-[9px] font-bold {severityClass(inc.severity)}">
              {inc.severity}
            </span>
          </div>

          <div class="mt-1.5 line-clamp-2 text-xs leading-snug font-medium text-stone-200">
            {inc.title}
          </div>

          <div class="mt-2.5 flex items-center justify-between gap-2">
            <span class="rounded-md border px-1.5 py-0.5 font-mono text-[9px] font-semibold {statusClass(inc.status)}">
              {inc.status}
            </span>
            <span class="truncate font-mono text-[10px] text-stone-400">{inc.service}</span>
          </div>

          <div class="mt-1.5 flex items-center justify-between font-mono text-[10px] text-stone-500">
            <span>{formatBST(inc.created_at, true)}</span>
            {#if inc.slo?.burn_rate_5m != null}
              <span class="{inc.slo.burn_rate_5m >= 14.4 ? 'font-semibold text-red-400' : 'text-stone-400'}">
                {inc.slo.burn_rate_5m.toFixed(1)}× burn
              </span>
            {/if}
          </div>
        </button>
      {/each}
    {/if}
  </div>
</aside>
