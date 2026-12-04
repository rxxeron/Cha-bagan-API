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
    if (sev === 'SEV-2') return 'bg-amber-500';
    if (sev === 'SEV-3') return 'bg-cyan-500';
    return 'bg-slate-500';
  }
</script>

<aside class="flex w-full shrink-0 flex-col border-r border-white/[0.08] bg-[#0B111E] lg:w-[300px]">
  <!-- Queue Header -->
  <div class="border-b border-white/[0.07] p-3.5 space-y-2.5">
    <div class="flex items-center justify-between">
      <div class="flex items-center gap-2">
        <span class="text-xs font-bold uppercase tracking-wider text-slate-200">Incidents</span>
        <span class="rounded-full bg-white/[0.06] px-2 py-0.5 font-mono text-[10px] font-semibold text-slate-300">
          {filtered.length}
        </span>
      </div>
      <button
        type="button"
        onclick={onRefresh}
        class="rounded-md border border-white/[0.08] bg-[#0F1624] px-2 py-1 font-mono text-[10px] text-slate-400 transition hover:border-white/20 hover:text-white"
        title="Refresh incident queue"
      >↻</button>
    </div>

    <input
      type="search"
      bind:value={searchQuery}
      placeholder="Search ID, service, status..."
      class="w-full rounded-lg border border-white/[0.08] bg-[#080C14] px-2.5 py-1.5 text-xs text-slate-200 outline-none placeholder:text-slate-500 focus:border-cyan-500/60"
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
          class="flex-1 rounded-md border py-1 font-mono text-[10px] font-medium transition {severityFilter === f.key
            ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-200'
            : 'border-white/[0.06] bg-[#080C14] text-slate-400 hover:text-slate-200'}"
        >
          {f.label}
        </button>
      {/each}
    </div>
  </div>

  <!-- Incident Cards -->
  <div class="flex-1 space-y-2 overflow-y-auto p-3">
    {#if filtered.length === 0}
      <div class="rounded-xl border border-dashed border-white/10 bg-[#0F1624]/50 p-6 text-center">
        <p class="text-xs font-medium text-slate-300">No matching incidents</p>
        <p class="mt-1 text-[11px] text-slate-500">Launch a scenario to populate the queue.</p>
        <button
          type="button"
          onclick={onOpenScenarioDrawer}
          class="mt-3 rounded-lg bg-cyan-500/15 px-3 py-1.5 font-mono text-[11px] font-semibold text-cyan-300 hover:bg-cyan-500/25"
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
          class="relative w-full overflow-hidden rounded-xl border p-3 pl-3.5 text-left transition {active
            ? 'border-cyan-500/60 bg-[#142033] shadow-md'
            : 'border-white/[0.07] bg-[#0F1624] hover:border-white/15 hover:bg-[#131C2E]'}"
        >
          <span class="absolute inset-y-0 left-0 w-1 {accentBar(inc.severity)}"></span>

          <div class="flex items-center justify-between gap-1.5">
            <div class="flex items-center gap-1.5 min-w-0">
              <span class="font-mono text-xs font-bold text-white">{inc.id}</span>
              {#if inc.scenario_id}
                <span class="rounded bg-white/[0.07] px-1.5 py-0.5 font-mono text-[9px] text-slate-300">
                  {inc.scenario_id}
                </span>
              {/if}
              {#if inc.prompt_injection_flagged}
                <span class="rounded bg-red-500/20 px-1 py-0.5 font-mono text-[9px] font-bold text-red-300">
                  ⚠ INJ
                </span>
              {/if}
            </div>
            <span class="shrink-0 rounded border px-1.5 py-0.5 font-mono text-[9px] font-bold {severityClass(inc.severity)}">
              {inc.severity}
            </span>
          </div>

          <div class="mt-1.5 line-clamp-2 text-xs font-medium leading-snug text-slate-200">
            {inc.title}
          </div>

          <div class="mt-2.5 flex items-center justify-between gap-2">
            <span class="rounded border px-1.5 py-0.5 font-mono text-[9px] font-semibold {statusClass(inc.status)}">
              {inc.status}
            </span>
            <span class="truncate font-mono text-[10px] text-slate-400">{inc.service}</span>
          </div>

          <div class="mt-1.5 flex items-center justify-between font-mono text-[10px] text-slate-500">
            <span>{formatBST(inc.created_at, true)}</span>
            {#if inc.slo?.burn_rate_5m != null}
              <span class="{inc.slo.burn_rate_5m >= 14.4 ? 'text-red-400 font-semibold' : 'text-slate-400'}">
                {inc.slo.burn_rate_5m.toFixed(1)}× burn
              </span>
            {/if}
          </div>
        </button>
      {/each}
    {/if}
  </div>
</aside>
