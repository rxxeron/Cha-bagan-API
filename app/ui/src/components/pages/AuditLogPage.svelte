<script lang="ts">
  import { ops, type AuditLogEvent } from '../../lib/ops';
  import { formatBST } from '../../lib/format';

  interface Props {
    onOpenIncident: (id: string) => void;
  }

  let { onOpenIncident }: Props = $props();

  let events = $state<AuditLogEvent[]>([]);
  let error = $state<string | null>(null);
  let actor = $state('');
  let eventType = $state('');
  let incidentId = $state('');
  let category = $state<'all' | 'human' | 'agent' | 'guardrail'>('all');

  async function load() {
    try {
      const res = await ops.getAuditLog({ limit: 500, actor: actor.trim(), event_type: eventType, incident_id: incidentId.trim() });
      events = res.events;
      error = null;
    } catch (err) {
      error = err instanceof Error ? err.message : 'Could not load the audit log';
    }
  }

  $effect(() => {
    void eventType;
    void load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  });

  function who(e: AuditLogEvent): 'human' | 'agent' | 'guardrail' {
    const a = e.actor.toLowerCase();
    if (a.startsWith('guardrail') || e.event_type.includes('guardrail') || e.event_type.includes('injection')) return 'guardrail';
    if (a.includes('agent') || a.startsWith('llm') || a === 'live-watch' || a === 'system') return 'agent';
    return 'human';
  }

  const shown = $derived(events.filter((e) => category === 'all' || who(e) === category));
  const types = $derived([...new Set(events.map((e) => e.event_type))].sort());

  function tone(e: AuditLogEvent): string {
    const t = e.event_type;
    if (t.includes('refused') || t.includes('guardrail') || t.includes('injection') || t.includes('escalated') || t.includes('kill'))
      return 'bg-red-400/15 text-red-200';
    if (t.includes('merged') || t.includes('executed') || t.includes('closed') || t.includes('granted')) return 'bg-emerald-400/15 text-emerald-200';
    if (t.includes('dismissed') || t.includes('rejected')) return 'bg-amber-400/15 text-amber-200';
    return 'bg-white/[0.06] text-stone-300';
  }
</script>

<div class="mx-auto w-full max-w-6xl space-y-4 px-4 py-6 lg:px-8">
  <header>
    <h1 class="font-display text-xl font-bold text-stone-100">Audit log</h1>
    <p class="text-sm text-stone-400">
      Every action across all incidents: approvals, PR merges and refused codes, executions, dismissals, guardrail blocks
      and what the agent did. Read-only; nothing here can be edited or deleted.
    </p>
  </header>

  <form class="flex flex-wrap items-center gap-2" onsubmit={(e) => { e.preventDefault(); void load(); }}>
    <div class="flex overflow-hidden rounded-lg border border-white/10" role="group" aria-label="Who acted">
      {#each [['all', 'Everyone'], ['human', 'Humans'], ['agent', 'Agent'], ['guardrail', 'Guardrails']] as [id, label] (id)}
        <button type="button" onclick={() => (category = id as typeof category)} aria-pressed={category === id}
          class="px-3 py-1.5 text-xs {category === id ? 'bg-emerald-400/15 text-emerald-200' : 'text-stone-400 hover:bg-white/5'}">{label}</button>
      {/each}
    </div>
    <label class="sr-only" for="a-type">Event type</label>
    <select id="a-type" bind:value={eventType} class="rounded-lg border border-white/10 bg-[#0A0F0D] px-2.5 py-1.5 text-xs text-stone-200">
      <option value="">All event types</option>
      {#each types as t (t)}<option value={t}>{t}</option>{/each}
    </select>
    <input type="search" bind:value={actor} placeholder="Actor, e.g. sre-oncall" aria-label="Filter by actor"
      class="w-40 rounded-lg border border-white/10 bg-[#0A0F0D] px-3 py-1.5 text-xs text-stone-100 outline-none focus:border-emerald-400" />
    <input type="search" bind:value={incidentId} placeholder="Incident ID" aria-label="Filter by incident"
      class="w-36 rounded-lg border border-white/10 bg-[#0A0F0D] px-3 py-1.5 font-mono text-xs text-stone-100 outline-none focus:border-emerald-400" />
    <button type="submit" class="rounded-lg border border-emerald-400/45 bg-emerald-400/15 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-400/25">Apply</button>
  </form>

  {#if error}<p class="rounded-lg border border-red-400/30 bg-red-400/10 px-3 py-2 text-xs text-red-200">{error}</p>{/if}

  <div class="overflow-x-auto rounded-xl border border-white/[0.07]">
    <table class="w-full min-w-[760px] text-left text-xs">
      <thead class="bg-[#0A0F0D] text-[11px] tracking-wide text-stone-400 uppercase">
        <tr><th class="px-3 py-2 font-medium">Time</th><th class="px-3 py-2 font-medium">Event</th><th class="px-3 py-2 font-medium">Actor</th><th class="px-3 py-2 font-medium">What happened</th><th class="px-3 py-2 font-medium">Incident</th></tr>
      </thead>
      <tbody>
        {#each shown as e (e.id)}
          <tr class="border-t border-white/[0.05] align-top">
            <td class="px-3 py-2 font-mono text-[11px] whitespace-nowrap text-stone-400">{formatBST(e.timestamp, true)}</td>
            <td class="px-3 py-2"><span class="rounded-md px-1.5 py-0.5 font-mono text-[11px] whitespace-nowrap {tone(e)}">{e.event_type}</span></td>
            <td class="px-3 py-2 font-mono text-[11px] text-stone-300">{e.actor}</td>
            <td class="px-3 py-2 text-stone-200">{e.summary}</td>
            <td class="px-3 py-2"><button type="button" onclick={() => onOpenIncident(e.incident_id)} class="font-mono text-[11px] text-sky-300 hover:underline">{e.incident_id}</button></td>
          </tr>
        {:else}
          <tr><td colspan="5" class="px-3 py-10 text-center text-stone-500">No audit events match.</td></tr>
        {/each}
      </tbody>
    </table>
  </div>
</div>
