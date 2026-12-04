<script lang="ts">
  import { AlertTriangle, Layers, RefreshCw } from 'lucide-svelte';
  import type { IncidentDetail } from '../lib/types';
  import { formatBST, severityClass, statusClass } from '../lib/format';

  interface Props {
    incidents: IncidentDetail[];
    selectedIncidentId: string | null;
    flashedIds?: string[];
    onSelectIncident: (id: string) => void;
    onRefresh: () => Promise<void>;
    onOpenScenarioDrawer: () => void;
  }

  let {
    incidents,
    selectedIncidentId,
    flashedIds = [],
    onSelectIncident,
    onRefresh,
    onOpenScenarioDrawer,
  }: Props = $props();

  let severityFilter = $state<string>('ALL');
  let searchQuery = $state('');
  let groupDuplicates = $state(true);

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

  const displayItems = $derived.by(() => {
    if (!groupDuplicates) {
      return filtered.map((inc) => ({ lead: inc, count: 1, members: [inc] }));
    }
    const groups: Array<{ lead: IncidentDetail; count: number; members: IncidentDetail[] }> = [];
    const byKey = new Map<string, { lead: IncidentDetail; count: number; members: IncidentDetail[] }>();
    for (const inc of filtered) {
      const key = `${inc.service}::${inc.title}::${inc.status}`;
      const existing = byKey.get(key);
      if (existing) {
        existing.count += 1;
        existing.members.push(inc);
        // If the currently selected incident is in this group, show it as lead
        if (inc.id === selectedIncidentId) {
          existing.lead = inc;
        }
      } else {
        const entry = { lead: inc, count: 1, members: [inc] };
        byKey.set(key, entry);
        groups.push(entry);
      }
    }
    return groups;
  });

  function accentBar(sev: string): string {
    if (sev === 'SEV-1') return 'bg-red-500';
    if (sev === 'SEV-2') return 'bg-amber-400';
    if (sev === 'SEV-3') return 'bg-emerald-400';
    return 'bg-stone-500';
  }
</script>

<aside class="flex w-full shrink-0 flex-col border-r border-white/[0.08] bg-[#080C0A] lg:w-[300px]">
  <!-- Queue Header -->
  <div class="space-y-2.5 border-b border-white/[0.08] p-3.5">
    <div class="flex items-center justify-between">
      <div class="flex items-center gap-2">
        <span class="font-display text-xs font-bold tracking-wider text-stone-100 uppercase">Incidents</span>
        <span class="rounded-full border border-white/10 bg-white/[0.05] px-2 py-0.5 font-mono text-[11px] font-semibold text-stone-200">
          {filtered.length}
        </span>
      </div>
      <div class="flex items-center gap-1">
        <button
          type="button"
          onclick={() => (groupDuplicates = !groupDuplicates)}
          class="inline-flex items-center gap-1 rounded-lg border px-2 py-1 font-mono text-[11px] transition-colors duration-200 {groupDuplicates
            ? 'border-emerald-400/45 bg-emerald-400/12 text-emerald-200'
            : 'border-white/10 bg-[#0D1310] text-stone-300 hover:text-white'}"
          title="Group identical repeated incidents"
          aria-pressed={groupDuplicates}
        >
          <Layers class="h-3 w-3" />
          <span>{groupDuplicates ? 'Grouped' : 'All'}</span>
        </button>
        <button
          type="button"
          onclick={onRefresh}
          class="rounded-lg border border-white/10 bg-[#0D1310] p-1.5 text-stone-300 transition-colors duration-200 hover:border-white/25 hover:text-white"
          title="Refresh incident queue"
          aria-label="Refresh incident queue"
        >
          <RefreshCw class="h-3.5 w-3.5" />
        </button>
      </div>
    </div>

    <input
      type="search"
      bind:value={searchQuery}
      placeholder="Search ID, service, status..."
      aria-label="Search incidents"
      class="w-full rounded-xl border border-white/10 bg-[#060908] px-3 py-1.5 text-xs text-stone-100 outline-none placeholder:text-stone-400 focus:border-emerald-400/60"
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
          class="flex-1 rounded-lg border py-1 font-mono text-[11px] font-medium transition-colors duration-200 {severityFilter === f.key
            ? 'border-emerald-400/50 bg-emerald-400/15 text-emerald-200'
            : 'border-white/[0.08] bg-[#060908] text-stone-400 hover:text-stone-200'}"
        >
          {f.label}
        </button>
      {/each}
    </div>
  </div>

  <!-- Incident Cards -->
  <div class="flex-1 space-y-2 overflow-y-auto p-3" aria-live="polite">
    {#if displayItems.length === 0}
      <div class="surface-inset rounded-xl border-dashed p-6 text-center">
        <p class="text-xs font-medium text-stone-200">No matching incidents</p>
        <p class="mt-1 text-xs text-stone-400">Run a scenario to populate the queue.</p>
        <button
          type="button"
          onclick={onOpenScenarioDrawer}
          class="mt-3 rounded-xl bg-emerald-400/15 px-3 py-1.5 font-mono text-xs font-semibold text-emerald-200 hover:bg-emerald-400/25"
        >
          + Run Scenario
        </button>
      </div>
    {:else}
      {#each displayItems as item (item.lead.id)}
        {@const inc = item.lead}
        {@const active = inc.id === selectedIncidentId}
        {@const flashed = flashedIds.includes(inc.id)}
        <button
          type="button"
          onclick={() => onSelectIncident(inc.id)}
          class="relative w-full overflow-hidden rounded-xl border p-3 pl-3.5 text-left transition-colors duration-200 {flashed ? 'animate-row-flash' : ''} {active
            ? 'border-emerald-400/60 bg-gradient-to-br from-emerald-950/50 to-[#0E1512]'
            : 'border-white/[0.08] bg-[#0C120F] hover:border-white/20 hover:bg-[#111815]'}"
        >
          <span class="absolute inset-y-0 left-0 w-1 {accentBar(inc.severity)}"></span>

          <div class="flex items-center justify-between gap-1.5">
            <div class="flex min-w-0 items-center gap-1.5">
              <span class="font-mono text-xs font-bold text-white">{inc.id}</span>
              {#if item.count > 1}
                <span class="rounded-md bg-white/10 px-1.5 py-0.5 font-mono text-[10px] font-bold text-stone-200">
                  ×{item.count}
                </span>
              {/if}
              {#if inc.prompt_injection_flagged}
                <span class="inline-flex items-center gap-0.5 rounded-md bg-red-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-red-200">
                  <AlertTriangle class="h-3 w-3" /> INJ
                </span>
              {/if}
            </div>
            <span class="shrink-0 rounded-md border px-1.5 py-0.5 font-mono text-[10px] font-bold {severityClass(inc.severity)}">
              {inc.severity}
            </span>
          </div>

          <div class="mt-1.5 line-clamp-2 text-[13px] leading-snug font-medium text-stone-100">
            {inc.title}
          </div>

          <div class="mt-2 flex items-center justify-between gap-2">
            <span class="rounded-md border px-1.5 py-0.5 font-mono text-[10px] font-semibold {statusClass(inc.status)}">
              {inc.status}
            </span>
            <span class="truncate font-mono text-[11px] text-stone-300">{inc.service}</span>
          </div>

          <div class="mt-1.5 flex items-center justify-between font-mono text-[11px] text-stone-400">
            <span>{formatBST(inc.created_at, true)}</span>
            {#if inc.slo?.burn_rate_5m != null}
              <span class="{inc.slo.burn_rate_5m >= 14.4 ? 'font-semibold text-red-300' : 'text-stone-300'}">
                {inc.slo.burn_rate_5m.toFixed(1)}× burn
              </span>
            {/if}
          </div>
        </button>
      {/each}
    {/if}
  </div>
</aside>
