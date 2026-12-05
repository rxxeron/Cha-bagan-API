<script lang="ts">
  import type { AuthUser, IncidentDetail } from '../../lib/types';
  import { formatBST, severityClass, statusClass } from '../../lib/format';
  import { ops, isClosedStatus, type ServiceBudget } from '../../lib/ops';

  interface Props {
    user: AuthUser;
    incidents: IncidentDetail[];
    onOpenIncident: (id: string, tab?: 'observe' | 'attribution' | 'remediate') => void;
    onOpenService: (svc: string) => void;
  }

  let { user, incidents, onOpenIncident, onOpenService }: Props = $props();

  let teams = $state<Record<string, string[]>>({});
  let budgets = $state<ServiceBudget[]>([]);
  let mesh = $state<{ services?: { service: string; online?: boolean; requests?: number; errors?: number; last_latency_ms?: number }[] } | null>(null);
  let chosenTeam = $state('');
  let error = $state<string | null>(null);

  async function load() {
    try {
      const [own, bud, live] = await Promise.all([ops.getOwnership(), ops.getErrorBudget(), ops.getLiveMeshState()]);
      teams = own.teams;
      budgets = bud.services;
      mesh = live as typeof mesh;
      error = null;
    } catch (err) {
      error = err instanceof Error ? err.message : 'Could not load team data';
    }
  }

  $effect(() => {
    void load();
    const t = setInterval(load, 20000);
    return () => clearInterval(t);
  });

  const team = $derived(chosenTeam || user.owns_team || Object.keys(teams)[0] || '');
  const myServices = $derived(teams[team] ?? []);

  function named(inc: IncidentDetail): boolean {
    const a = inc.attribution;
    return Boolean(a && a.object_name && myServices.includes(String(a.object_name)));
  }
  function touches(inc: IncidentDetail): boolean {
    const br = (inc.blast_radius as { affected_services?: string[] } | null)?.affected_services ?? [];
    return myServices.includes(inc.service) || br.some((s) => myServices.includes(s));
  }

  const blamed = $derived(incidents.filter((i) => !isClosedStatus(i.status) && named(i)));
  const affected = $derived(incidents.filter((i) => !isClosedStatus(i.status) && !named(i) && touches(i)));
  const myBudgets = $derived(budgets.filter((b) => myServices.includes(b.service)));
  const liveFor = (svc: string) => mesh?.services?.find((s) => s.service === svc);
</script>

<div class="mx-auto w-full max-w-6xl space-y-5 px-4 py-6 lg:px-8">
  <header class="flex flex-wrap items-end justify-between gap-3">
    <div>
      <h1 class="font-display text-xl font-bold text-stone-100">My team: {team || '—'}</h1>
      <p class="text-sm text-stone-400">
        For the service owner: what your services are doing, every incident that names one of them as the cause
        (review the evidence and accept or reject it), and your error budget.
      </p>
    </div>
    <label class="flex items-center gap-2 text-xs text-stone-400">
      Team
      <select bind:value={chosenTeam} class="rounded-lg border border-white/10 bg-[#0A0F0D] px-2.5 py-1.5 text-xs text-stone-200">
        <option value="">{user.owns_team ? `${user.owns_team} (mine)` : 'Choose a team'}</option>
        {#each Object.keys(teams) as t (t)}<option value={t}>{t}</option>{/each}
      </select>
    </label>
  </header>
  {#if error}<p class="rounded-lg border border-red-400/30 bg-red-400/10 px-3 py-2 text-xs text-red-200">{error}</p>{/if}

  <section aria-labelledby="blamed-h" class="rounded-xl border {blamed.length ? 'border-red-400/40 bg-red-400/[0.04]' : 'border-white/[0.07] bg-[#0A0F0D]'} p-4">
    <h2 id="blamed-h" class="mb-1 text-sm font-semibold text-stone-100">Incidents that name your service as the cause ({blamed.length})</h2>
    <p class="mb-3 text-xs text-stone-400">Check the object, field, change and evidence. If it is wrong, reject it on the Diagnose tab: the correction is recorded and reused.</p>
    {#if blamed.length === 0}
      <p class="text-xs text-stone-500">None open.</p>
    {:else}
      <ul class="space-y-2">
        {#each blamed as inc (inc.id)}
          <li class="flex flex-wrap items-center gap-2 rounded-lg border border-white/[0.07] bg-[#060908] px-3 py-2 text-xs">
            <span class="rounded-md border px-1.5 py-0.5 font-mono text-[11px] whitespace-nowrap {severityClass(inc.severity)}">{inc.severity}</span>
            <span class="min-w-0 flex-1 text-stone-100">
              <span class="font-mono text-stone-400">{inc.id}</span> ·
              {inc.attribution?.object_kind}/{inc.attribution?.object_name}
              <span class="font-mono">{inc.attribution?.field}</span>
              {inc.attribution?.previous_value} → {inc.attribution?.current_value}
              {#if inc.attribution?.change_event}(change <span class="font-mono">{inc.attribution?.change_event}</span>){/if}
            </span>
            <button type="button" onclick={() => onOpenIncident(inc.id, 'attribution')}
              class="rounded-lg border border-amber-400/45 bg-amber-400/10 px-2.5 py-1 font-semibold text-amber-200 hover:bg-amber-400/20">
              Review: accept or reject
            </button>
          </li>
        {/each}
      </ul>
    {/if}
  </section>

  <section aria-labelledby="svc-h">
    <h2 id="svc-h" class="mb-2 text-sm font-semibold text-stone-100">Your services</h2>
    <div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {#each myServices as svc (svc)}
        {@const live = liveFor(svc)}
        {@const errPct = live && live.requests ? (100 * (live.errors ?? 0)) / live.requests : 0}
        <button type="button" onclick={() => onOpenService(svc)} class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-3 text-left hover:border-emerald-400/40">
          <div class="flex items-center gap-2">
            <span class="h-2 w-2 rounded-full {!live ? 'bg-stone-500' : !live.online ? 'bg-red-500' : errPct > 1 ? 'bg-amber-400' : 'bg-emerald-400'}" aria-hidden="true"></span>
            <span class="font-mono text-sm text-stone-100">{svc}</span>
          </div>
          <p class="mt-1 text-xs text-stone-400">
            {#if live}{live.requests ?? 0} requests · {errPct.toFixed(1)}% errors · {Math.round(live.last_latency_ms ?? 0)} ms{:else}Not in the live mesh{/if}
          </p>
        </button>
      {:else}
        <p class="text-xs text-stone-500">No services for this team.</p>
      {/each}
    </div>
  </section>

  <div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
    <section aria-labelledby="aff-h" class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-4">
      <h2 id="aff-h" class="mb-2 text-sm font-semibold text-stone-100">Other open incidents touching your services ({affected.length})</h2>
      <ul class="space-y-1.5 text-xs">
        {#each affected as inc (inc.id)}
          <li>
            <button type="button" onclick={() => onOpenIncident(inc.id)} class="text-left text-sky-300 hover:underline">{inc.id} · {inc.title}</button>
            <span class="ml-1 rounded-md border px-1.5 py-0.5 font-mono text-[11px] {statusClass(inc.status)}">{inc.status}</span>
            <span class="ml-1 text-stone-500">{formatBST(inc.created_at, true)}</span>
          </li>
        {:else}
          <li class="text-stone-500">None.</li>
        {/each}
      </ul>
    </section>

    <section aria-labelledby="bud-h" class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-4">
      <h2 id="bud-h" class="mb-2 text-sm font-semibold text-stone-100">Your error budget</h2>
      {#each myBudgets as b (b.service)}
        <div class="mb-2 text-xs">
          <div class="flex justify-between"><span class="font-mono text-stone-200">{b.service}</span><span class="tabular-nums text-stone-300">{(b.remaining_fraction * 100).toFixed(1)}% left of {b.window_days} days</span></div>
          <div class="mt-1 h-2 rounded bg-white/[0.06]"><div class="h-2 rounded {b.remaining_fraction < 0.25 ? 'bg-red-400' : b.remaining_fraction < 0.5 ? 'bg-amber-400' : 'bg-emerald-400'}" style="width:{Math.max(0, Math.min(100, b.remaining_fraction * 100)).toFixed(1)}%"></div></div>
        </div>
      {:else}
        <p class="text-xs text-stone-500">No SLO is configured for this team's services yet (add one in slo.yaml).</p>
      {/each}
    </section>
  </div>
</div>
