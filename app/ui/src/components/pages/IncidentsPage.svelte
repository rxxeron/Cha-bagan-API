<script lang="ts">
  import type { IncidentDetail } from '../../lib/types';
  import { formatBST, severityClass, statusClass } from '../../lib/format';
  import { INCIDENT_TYPE_LABEL, incidentSource, incidentType, isClosedStatus, type IncidentType } from '../../lib/ops';

  interface Props {
    incidents: IncidentDetail[];
    onOpen: (id: string) => void;
    onDetectLive: () => void;
    onOpenScenarios: () => void;
    busy: boolean;
  }

  let { incidents, onOpen, onDetectLive, onOpenScenarios, busy }: Props = $props();

  let level = $state<'all' | 'SEV-1' | 'SEV-2' | 'SEV-3'>('all');
  let type = $state<'all' | IncidentType>('all');
  let statusFilter = $state<'open' | 'closed' | 'all'>('open');
  let source = $state<'all' | 'live' | 'scenario'>('all');
  let query = $state('');

  const rows = $derived(
    incidents
      .filter((i) => level === 'all' || i.severity === level)
      .filter((i) => type === 'all' || incidentType(i) === type)
      .filter((i) => (statusFilter === 'all' ? true : statusFilter === 'open' ? !isClosedStatus(i.status) : isClosedStatus(i.status)))
      .filter((i) => source === 'all' || incidentSource(i) === source)
      .filter((i) => {
        const q = query.trim().toLowerCase();
        return !q || `${i.id} ${i.title} ${i.service}`.toLowerCase().includes(q);
      })
      .sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)))
  );

  const counts = $derived({
    open: incidents.filter((i) => !isClosedStatus(i.status)).length,
    sev1: incidents.filter((i) => !isClosedStatus(i.status) && i.severity === 'SEV-1').length,
    review: incidents.filter((i) => i.status === 'NEEDS_REVIEW').length,
    awaiting: incidents.filter((i) => i.status === 'AWAITING_APPROVAL').length,
  });

  const typeOptions = Object.entries(INCIDENT_TYPE_LABEL) as [IncidentType, string][];
  const selectCls =
    'rounded-lg border border-white/10 bg-[#0A0F0D] px-2.5 py-1.5 text-xs text-stone-200 outline-none focus:border-emerald-400';
</script>

<div class="mx-auto w-full max-w-6xl space-y-5 px-4 py-6 lg:px-8">
  <header class="flex flex-wrap items-end justify-between gap-3">
    <div>
      <h1 class="font-display text-xl font-bold text-stone-100">Incidents</h1>
      <p class="text-sm text-stone-400">Every incident, live or from a recorded scenario, with its level and type.</p>
    </div>
    <div class="flex flex-wrap gap-2">
      <button type="button" onclick={onDetectLive} disabled={busy}
        class="rounded-lg border border-sky-400/45 bg-sky-400/15 px-3 py-1.5 text-xs font-semibold text-sky-200 hover:bg-sky-400/25 disabled:opacity-40">
        Detect from live mesh
      </button>
      <button type="button" onclick={onOpenScenarios}
        class="rounded-lg border border-white/10 px-3 py-1.5 text-xs font-semibold text-stone-200 hover:bg-white/5">
        Run a scenario
      </button>
    </div>
  </header>

  <section class="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-label="Summary">
    {#each [
      { label: 'Open', value: counts.open, tone: 'text-stone-100' },
      { label: 'Open SEV-1', value: counts.sev1, tone: 'text-red-300' },
      { label: 'Awaiting approval', value: counts.awaiting, tone: 'text-amber-200' },
      { label: 'Needs review', value: counts.review, tone: 'text-sky-200' },
    ] as s (s.label)}
      <div class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] px-4 py-3">
        <div class="text-xs text-stone-400">{s.label}</div>
        <div class="font-mono text-2xl tabular-nums {s.tone}">{s.value}</div>
      </div>
    {/each}
  </section>

  <section class="flex flex-wrap items-center gap-2" aria-label="Filters">
    <input type="search" bind:value={query} placeholder="Search ID, title, service" aria-label="Search incidents"
      class="min-w-48 flex-1 rounded-lg border border-white/10 bg-[#0A0F0D] px-3 py-1.5 text-xs text-stone-100 outline-none focus:border-emerald-400" />
    <label class="sr-only" for="f-state">Status</label>
    <select id="f-state" bind:value={statusFilter} class={selectCls}>
      <option value="open">Open</option><option value="closed">Closed / dismissed</option><option value="all">All statuses</option>
    </select>
    <label class="sr-only" for="f-level">Level</label>
    <select id="f-level" bind:value={level} class={selectCls}>
      <option value="all">All levels</option><option value="SEV-1">SEV-1</option><option value="SEV-2">SEV-2</option><option value="SEV-3">SEV-3</option>
    </select>
    <label class="sr-only" for="f-type">Type</label>
    <select id="f-type" bind:value={type} class={selectCls}>
      <option value="all">All types</option>
      {#each typeOptions as [id, label] (id)}<option value={id}>{label}</option>{/each}
    </select>
    <label class="sr-only" for="f-source">Source</label>
    <select id="f-source" bind:value={source} class={selectCls}>
      <option value="all">Live + scenarios</option><option value="live">Live mesh</option><option value="scenario">Recorded scenarios</option>
    </select>
  </section>

  <div class="overflow-x-auto rounded-xl border border-white/[0.07]">
    <table class="w-full min-w-[760px] text-left text-sm">
      <thead class="bg-[#0A0F0D] text-[11px] tracking-wide text-stone-400 uppercase">
        <tr>
          <th class="px-3 py-2 font-medium">Level</th>
          <th class="px-3 py-2 font-medium">Incident</th>
          <th class="px-3 py-2 font-medium">Type</th>
          <th class="px-3 py-2 font-medium">Status</th>
          <th class="px-3 py-2 font-medium">Source</th>
          <th class="px-3 py-2 text-right font-medium">Burn</th>
          <th class="px-3 py-2 font-medium">Detected</th>
        </tr>
      </thead>
      <tbody>
        {#each rows as inc (inc.id)}
          <tr class="cursor-pointer border-t border-white/[0.05] hover:bg-white/[0.03]" onclick={() => onOpen(inc.id)}>
            <td class="px-3 py-2.5"><span class="rounded-md border px-2 py-0.5 font-mono text-[11px] whitespace-nowrap {severityClass(inc.severity)}">{inc.severity}</span></td>
            <td class="px-3 py-2.5">
              <button type="button" class="text-left" onclick={(e) => { e.stopPropagation(); onOpen(inc.id); }}>
                <span class="block font-medium text-stone-100">{inc.title}</span>
                <span class="font-mono text-[11px] text-stone-500">{inc.id} · {inc.service}</span>
              </button>
            </td>
            <td class="px-3 py-2.5 text-xs text-stone-300">{INCIDENT_TYPE_LABEL[incidentType(inc)]}</td>
            <td class="px-3 py-2.5"><span class="rounded-md border px-2 py-0.5 font-mono text-[11px] whitespace-nowrap {statusClass(inc.status)}">{inc.status}</span></td>
            <td class="px-3 py-2.5 text-xs {incidentSource(inc) === 'live' ? 'text-sky-200' : 'text-stone-400'}">{incidentSource(inc) === 'live' ? 'Live mesh' : 'Scenario'}</td>
            <td class="px-3 py-2.5 text-right font-mono text-xs tabular-nums text-stone-200">{inc.slo?.burn_rate_5m != null ? `${Number(inc.slo.burn_rate_5m).toFixed(1)}×` : '—'}</td>
            <td class="px-3 py-2.5 font-mono text-[11px] text-stone-400">{formatBST(inc.created_at, true)}</td>
          </tr>
        {:else}
          <tr><td colspan="7" class="px-3 py-10 text-center text-sm text-stone-400">
            No incidents match these filters. When the live mesh starts failing, the watcher opens one here automatically.
          </td></tr>
        {/each}
      </tbody>
    </table>
  </div>
</div>
