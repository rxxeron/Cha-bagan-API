<script lang="ts">
  import { onDestroy } from 'svelte';
  import type { IncidentDetail } from '../../lib/types';
  import { ops, type SeriesPoint, isClosedStatus } from '../../lib/ops';
  import LineChart from './LineChart.svelte';

  interface MeshService {
    service: string;
    status?: string;
    online?: boolean;
    edge_path?: boolean;
    requests?: number;
    errors?: number;
    last_latency_ms?: number;
    max_connections?: number;
    store?: string;
    build_version?: string;
    git_revision?: string;
    url?: string;
  }

  interface Props {
    incidents: IncidentDetail[];
    owners: Record<string, string>;
    selected: string | null;
    onSelect: (svc: string | null) => void;
    onOpenIncident: (id: string) => void;
  }

  let { incidents, owners, selected, onSelect, onOpenIncident }: Props = $props();

  let mesh = $state<{ connected?: boolean; services?: MeshService[]; edge_sli_pct?: number; status?: string } | null>(null);
  let points = $state<SeriesPoint[]>([]);
  let minutes = $state(60);
  let loadingSeries = $state(false);
  let seriesError = $state<string | null>(null);
  let timer: ReturnType<typeof setInterval> | null = null;

  async function loadMesh() {
    mesh = (await ops.getLiveMeshState()) as typeof mesh;
  }

  async function loadSeries() {
    if (!selected) return;
    loadingSeries = true;
    try {
      points = (await ops.getServiceSeries(selected, minutes)).points;
      seriesError = null;
    } catch (err) {
      seriesError = err instanceof Error ? err.message : 'Could not load charts';
    } finally {
      loadingSeries = false;
    }
  }

  $effect(() => {
    void loadMesh();
    if (timer) clearInterval(timer);
    timer = setInterval(() => {
      void loadMesh();
      void loadSeries();
    }, 15000);
  });

  $effect(() => {
    void selected;
    void minutes;
    points = [];
    void loadSeries();
  });

  onDestroy(() => {
    if (timer) clearInterval(timer);
  });

  const meshServices = $derived<MeshService[]>(mesh?.services ?? []);
  const current = $derived(meshServices.find((s) => s.service === selected) ?? null);
  const serviceIncidents = $derived(incidents.filter((i) => i.service === selected || (i.blast_radius as { affected_services?: string[] } | null)?.affected_services?.includes(selected ?? '')));

  function errPct(s: MeshService): string {
    if (!s.requests) return '0.0%';
    return `${((100 * (s.errors ?? 0)) / s.requests).toFixed(1)}%`;
  }
  function openCount(svc: string): number {
    return incidents.filter((i) => !isClosedStatus(i.status) && (i.service === svc || (i.blast_radius as { affected_services?: string[] } | null)?.affected_services?.includes(svc))).length;
  }
</script>

<div class="mx-auto w-full max-w-6xl space-y-5 px-4 py-6 lg:px-8">
  <header class="flex flex-wrap items-end justify-between gap-3">
    <div>
      <h1 class="font-display text-xl font-bold text-stone-100">Services</h1>
      <p class="text-sm text-stone-400">
        The Kolapata Pay mesh, probed live. Pick a service for its request rate, errors and latency from Prometheus.
      </p>
    </div>
    <span class="rounded-md border px-2 py-1 font-mono text-[11px] {mesh?.connected ? 'border-emerald-400/40 text-emerald-200' : 'border-red-400/40 text-red-200'}">
      {mesh?.connected ? `Live mesh · edge SLI ${Number(mesh.edge_sli_pct ?? 0).toFixed(2)}%` : 'Live mesh not reachable'}
    </span>
  </header>

  <div class="overflow-x-auto rounded-xl border border-white/[0.07]">
    <table class="w-full min-w-[720px] text-left text-sm">
      <thead class="bg-[#0A0F0D] text-[11px] tracking-wide text-stone-400 uppercase">
        <tr>
          <th class="px-3 py-2 font-medium">Service</th>
          <th class="px-3 py-2 font-medium">Owner</th>
          <th class="px-3 py-2 font-medium">Path</th>
          <th class="px-3 py-2 text-right font-medium">Requests</th>
          <th class="px-3 py-2 text-right font-medium">Errors</th>
          <th class="px-3 py-2 text-right font-medium">Latency</th>
          <th class="px-3 py-2 font-medium">Open incidents</th>
        </tr>
      </thead>
      <tbody>
        {#each meshServices as s (s.service)}
          <tr class="cursor-pointer border-t border-white/[0.05] {selected === s.service ? 'bg-emerald-400/[0.06]' : 'hover:bg-white/[0.03]'}"
            onclick={() => onSelect(s.service)}>
            <td class="px-3 py-2.5">
              <button type="button" class="flex items-center gap-2 text-left" onclick={(e) => { e.stopPropagation(); onSelect(s.service); }}>
                <span class="h-2 w-2 rounded-full {s.online ? ((s.errors ?? 0) / Math.max(1, s.requests ?? 1) > 0.01 ? 'bg-amber-400' : 'bg-emerald-400') : 'bg-red-500'}" aria-hidden="true"></span>
                <span class="font-mono text-xs text-stone-100">{s.service}</span>
              </button>
            </td>
            <td class="px-3 py-2.5 text-xs text-stone-300">{owners[s.service] ?? '—'}</td>
            <td class="px-3 py-2.5 text-xs text-stone-400">{s.edge_path ? 'User path' : 'Off path'}</td>
            <td class="px-3 py-2.5 text-right font-mono text-xs tabular-nums">{s.requests ?? '—'}</td>
            <td class="px-3 py-2.5 text-right font-mono text-xs tabular-nums {(s.errors ?? 0) > 0 ? 'text-red-300' : 'text-stone-300'}">{s.errors ?? 0} ({errPct(s)})</td>
            <td class="px-3 py-2.5 text-right font-mono text-xs tabular-nums">{s.last_latency_ms != null ? `${Math.round(s.last_latency_ms)} ms` : '—'}</td>
            <td class="px-3 py-2.5 text-xs">{openCount(s.service) || '—'}</td>
          </tr>
        {:else}
          <tr><td colspan="7" class="px-3 py-10 text-center text-sm text-stone-400">The live mesh is not answering on :9100. Start Kolapata Pay to see services.</td></tr>
        {/each}
      </tbody>
    </table>
  </div>

  {#if selected}
    <section class="space-y-3" aria-labelledby="svc-detail">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h2 id="svc-detail" class="font-display text-base font-bold text-stone-100">
          <span class="font-mono">{selected}</span>
          {#if current}<span class="ml-2 text-xs font-normal text-stone-400">{current.build_version} · pool {current.max_connections} · {current.store}</span>{/if}
        </h2>
        <div class="flex items-center gap-2">
          <label for="svc-window" class="text-xs text-stone-400">Window</label>
          <select id="svc-window" bind:value={minutes} class="rounded-lg border border-white/10 bg-[#0A0F0D] px-2 py-1 text-xs text-stone-200">
            <option value={15}>15 min</option><option value={60}>1 hour</option><option value={180}>3 hours</option>
          </select>
          <button type="button" onclick={() => onSelect(null)} class="rounded-lg border border-white/10 px-2.5 py-1 text-xs text-stone-300 hover:bg-white/5">Close</button>
        </div>
      </div>
      {#if seriesError}<p class="text-xs text-red-300">{seriesError}</p>{/if}
      {#if loadingSeries && points.length === 0}<p class="text-xs text-stone-400">Loading charts…</p>{/if}
      <div class="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <LineChart title="Requests per second" values={points.map((p) => p.rps)} times={points.map((p) => p.t)} format={(v) => v.toFixed(1)} color="#60a5fa" />
        <LineChart title="Error rate (5xx)" values={points.map((p) => (p.error_rate == null ? null : p.error_rate * 100))} times={points.map((p) => p.t)} unit="%" format={(v) => v.toFixed(1)} color="#f87171" threshold={1.44} thresholdLabel="page 1.44%" />
        <LineChart title="Latency" values={points.map((p) => p.latency_ms)} times={points.map((p) => p.t)} unit=" ms" format={(v) => Math.round(v).toString()} color="#fbbf24" />
      </div>
      <div class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-3">
        <h3 class="mb-2 text-xs font-medium text-stone-300">Incidents touching this service</h3>
        {#if serviceIncidents.length === 0}
          <p class="text-xs text-stone-500">None.</p>
        {:else}
          <ul class="space-y-1">
            {#each serviceIncidents as inc (inc.id)}
              <li><button type="button" onclick={() => onOpenIncident(inc.id)} class="text-xs text-sky-300 hover:underline">{inc.id} · {inc.title} · {inc.status}</button></li>
            {/each}
          </ul>
        {/if}
      </div>
    </section>
  {/if}
</div>
