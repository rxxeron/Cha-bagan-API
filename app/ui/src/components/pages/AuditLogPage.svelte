<script lang="ts">
  import { ops, type AuditLogEvent, type LedgerStats, type LedgerVerify } from '../../lib/ops';
  import { formatBST } from '../../lib/format';

  interface Props {
    onOpenIncident: (id: string) => void;
  }

  let { onOpenIncident }: Props = $props();

  const CATEGORIES: [string, string][] = [
    ['', 'Everything'],
    ['incident', 'Incident decisions'],
    ['agent', 'Agent activity'],
    ['llm', 'Model calls'],
    ['auth', 'Sign-ins'],
    ['config', 'Settings'],
    ['http', 'API requests'],
    ['system', 'System'],
  ];

  let events = $state<AuditLogEvent[]>([]);
  let nextBefore = $state<number | null>(null);
  let error = $state<string | null>(null);
  let verify = $state<LedgerVerify | null>(null);
  let verifying = $state(false);
  let stats = $state<LedgerStats | null>(null);
  let exporting = $state(false);
  let expanded = $state<string | null>(null);

  let category = $state('');
  let outcome = $state('');
  let actor = $state('');
  let incidentId = $state('');
  let q = $state('');

  function query(before?: number) {
    return {
      limit: 200,
      before_seq: before,
      category,
      outcome,
      actor: actor.trim(),
      incident_id: incidentId.trim(),
      q: q.trim(),
    };
  }

  async function load() {
    try {
      const res = await ops.getAuditLog(query());
      events = res.events;
      nextBefore = res.next_before_seq;
      error = null;
    } catch (err) {
      error = err instanceof Error ? err.message : 'Could not load the audit log';
    }
    try {
      stats = await ops.getAuditStats();
    } catch {
      /* stats are optional */
    }
  }

  async function loadMore() {
    if (nextBefore === null) return;
    try {
      const res = await ops.getAuditLog(query(nextBefore));
      events = [...events, ...res.events];
      nextBefore = res.next_before_seq;
    } catch (err) {
      error = err instanceof Error ? err.message : 'Could not load more entries';
    }
  }

  async function runVerify() {
    verifying = true;
    try {
      verify = await ops.verifyAuditLog();
    } catch (err) {
      error = err instanceof Error ? err.message : 'Verification failed to run';
    } finally {
      verifying = false;
    }
  }

  async function runExport() {
    exporting = true;
    try {
      await ops.exportAuditLog();
    } catch (err) {
      error = err instanceof Error ? err.message : 'Export failed';
    } finally {
      exporting = false;
    }
  }

  $effect(() => {
    void category;
    void outcome;
    void load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  });

  $effect(() => {
    void runVerify();
  });

  function outcomeTone(o: string | undefined): string {
    if (o === 'denied') return 'bg-red-400/15 text-red-200';
    if (o === 'error') return 'bg-orange-400/15 text-orange-200';
    if (o === 'rejected') return 'bg-amber-400/15 text-amber-200';
    return 'bg-emerald-400/10 text-emerald-200';
  }

  function categoryTone(c: string | undefined): string {
    switch (c) {
      case 'incident': return 'bg-sky-400/15 text-sky-200';
      case 'agent': return 'bg-violet-400/15 text-violet-200';
      case 'llm': return 'bg-fuchsia-400/15 text-fuchsia-200';
      case 'auth': return 'bg-amber-400/15 text-amber-200';
      case 'config': return 'bg-teal-400/15 text-teal-200';
      case 'system': return 'bg-stone-400/15 text-stone-200';
      default: return 'bg-white/[0.06] text-stone-300';
    }
  }

  function short(h: string | undefined): string {
    return h ? `${h.slice(0, 10)}…` : '';
  }
</script>

<div class="mx-auto w-full max-w-7xl space-y-4 px-4 py-6 lg:px-8">
  <header class="flex flex-wrap items-start justify-between gap-4">
    <div>
      <h1 class="font-display text-xl font-bold text-stone-100">Audit log</h1>
      <p class="max-w-3xl text-sm text-stone-400">
        Every API request, sign-in, setting change, agent step, model prompt and answer, and incident decision, stored in
        the database as an append-only ledger. Each entry is chained to the one before it with SHA-256, so an edited or
        deleted entry breaks the chain. The database refuses updates and deletes, and a demo reset never clears it.
      </p>
    </div>
    <div class="flex items-center gap-2">
      <button type="button" onclick={runVerify} disabled={verifying}
        class="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-stone-200 hover:bg-white/5 disabled:opacity-50">
        {verifying ? 'Verifying…' : 'Verify chain'}
      </button>
      <button type="button" onclick={runExport} disabled={exporting}
        class="rounded-lg border border-emerald-400/45 bg-emerald-400/15 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-400/25 disabled:opacity-50">
        {exporting ? 'Exporting…' : 'Export NDJSON'}
      </button>
    </div>
  </header>

  {#if verify}
    <div role="status"
      class="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border px-4 py-3 text-xs {verify.ok
        ? 'border-emerald-400/30 bg-emerald-400/[0.07] text-emerald-100'
        : 'border-red-400/40 bg-red-400/10 text-red-100'}">
      <span class="font-semibold">
        {verify.ok ? `Chain intact: all ${verify.entries} entries verified` : `Chain broken at entry #${verify.broken_at_seq}`}
      </span>
      {#if !verify.ok}<span>{verify.reason}</span>{/if}
      <span class="font-mono text-[11px] opacity-80" title={verify.head_hash}>head {short(verify.head_hash)}</span>
      <span class="opacity-70">checked {formatBST(verify.verified_at, true)}</span>
    </div>
  {/if}

  {#if stats}
    <div class="flex flex-wrap gap-2 text-[11px]">
      <span class="rounded-md bg-white/[0.06] px-2 py-1 text-stone-300">{stats.total} entries</span>
      {#each Object.entries(stats.by_category).sort((a, b) => b[1] - a[1]) as [c, n] (c)}
        <span class="rounded-md px-2 py-1 {categoryTone(c)}">{c} {n}</span>
      {/each}
      {#each Object.entries(stats.by_outcome).filter(([o]) => o !== 'success') as [o, n] (o)}
        <span class="rounded-md px-2 py-1 {outcomeTone(o)}">{o} {n}</span>
      {/each}
    </div>
  {/if}

  <form class="flex flex-wrap items-center gap-2" onsubmit={(e) => { e.preventDefault(); void load(); }}>
    <label class="sr-only" for="a-cat">Category</label>
    <select id="a-cat" bind:value={category} class="rounded-lg border border-white/10 bg-[#0A0F0D] px-2.5 py-1.5 text-xs text-stone-200">
      {#each CATEGORIES as [id, label] (id)}<option value={id}>{label}</option>{/each}
    </select>
    <label class="sr-only" for="a-out">Outcome</label>
    <select id="a-out" bind:value={outcome} class="rounded-lg border border-white/10 bg-[#0A0F0D] px-2.5 py-1.5 text-xs text-stone-200">
      <option value="">Any outcome</option>
      <option value="success">Succeeded</option>
      <option value="denied">Denied</option>
      <option value="rejected">Rejected</option>
      <option value="error">Error</option>
    </select>
    <input type="search" bind:value={q} placeholder="Search summary, path, action" aria-label="Search"
      class="w-56 rounded-lg border border-white/10 bg-[#0A0F0D] px-3 py-1.5 text-xs text-stone-100 outline-none focus:border-emerald-400" />
    <input type="search" bind:value={actor} placeholder="Actor" aria-label="Filter by actor"
      class="w-32 rounded-lg border border-white/10 bg-[#0A0F0D] px-3 py-1.5 text-xs text-stone-100 outline-none focus:border-emerald-400" />
    <input type="search" bind:value={incidentId} placeholder="Incident ID" aria-label="Filter by incident"
      class="w-32 rounded-lg border border-white/10 bg-[#0A0F0D] px-3 py-1.5 font-mono text-xs text-stone-100 outline-none focus:border-emerald-400" />
    <button type="submit" class="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-stone-200 hover:bg-white/5">Apply</button>
  </form>

  {#if error}<p class="rounded-lg border border-red-400/30 bg-red-400/10 px-3 py-2 text-xs text-red-200">{error}</p>{/if}

  <div class="overflow-x-auto rounded-xl border border-white/[0.07]">
    <table class="w-full min-w-[900px] text-left text-xs">
      <thead class="bg-[#0A0F0D] text-[11px] tracking-wide text-stone-400 uppercase">
        <tr>
          <th class="px-3 py-2 font-medium">#</th>
          <th class="px-3 py-2 font-medium">Time</th>
          <th class="px-3 py-2 font-medium">Kind</th>
          <th class="px-3 py-2 font-medium">Action</th>
          <th class="px-3 py-2 font-medium">Actor</th>
          <th class="px-3 py-2 font-medium">Outcome</th>
          <th class="px-3 py-2 font-medium">What happened</th>
          <th class="px-3 py-2 font-medium">Incident</th>
        </tr>
      </thead>
      <tbody>
        {#each events as e (e.id)}
          <tr class="cursor-pointer border-t border-white/[0.05] align-top hover:bg-white/[0.02]"
            onclick={() => (expanded = expanded === e.id ? null : e.id)}>
            <td class="px-3 py-2 font-mono text-[11px] text-stone-500">{e.seq}</td>
            <td class="px-3 py-2 font-mono text-[11px] whitespace-nowrap text-stone-400">{formatBST(e.timestamp, true)}</td>
            <td class="px-3 py-2"><span class="rounded-md px-1.5 py-0.5 text-[11px] whitespace-nowrap {categoryTone(e.category)}">{e.category}</span></td>
            <td class="px-3 py-2 font-mono text-[11px] text-stone-200">{e.action ?? e.event_type}</td>
            <td class="px-3 py-2 font-mono text-[11px] text-stone-300">{e.actor}{#if e.role}<span class="text-stone-500"> · {e.role}</span>{/if}</td>
            <td class="px-3 py-2"><span class="rounded-md px-1.5 py-0.5 text-[11px] {outcomeTone(e.outcome)}">{e.outcome}{#if e.status_code} {e.status_code}{/if}</span></td>
            <td class="px-3 py-2 text-stone-200">{e.summary}</td>
            <td class="px-3 py-2">
              {#if e.incident_id && e.incident_id.startsWith('INC-')}
                <button type="button" onclick={(ev) => { ev.stopPropagation(); onOpenIncident(e.incident_id); }}
                  class="font-mono text-[11px] text-sky-300 hover:underline">{e.incident_id}</button>
              {/if}
            </td>
          </tr>
          {#if expanded === e.id}
            <tr class="border-t border-white/[0.03] bg-black/30">
              <td colspan="8" class="px-4 py-3">
                <dl class="mb-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 font-mono text-[11px] text-stone-400">
                  {#if e.request_id}<dt>request</dt><dd class="text-stone-200">{e.request_id}</dd>{/if}
                  {#if e.method}<dt>http</dt><dd class="text-stone-200">{e.method} {e.path} · {e.duration_ms} ms · {e.client_ip}</dd>{/if}
                  <dt>hash</dt><dd class="break-all text-stone-200">{e.hash}</dd>
                  <dt>prev</dt><dd class="break-all text-stone-500">{e.prev_hash}</dd>
                </dl>
                <pre class="max-h-96 overflow-auto rounded-lg bg-[#050807] p-3 text-[11px] whitespace-pre-wrap text-stone-300">{JSON.stringify(e.details, null, 2)}</pre>
              </td>
            </tr>
          {/if}
        {:else}
          <tr><td colspan="8" class="px-3 py-10 text-center text-stone-500">No audit entries match.</td></tr>
        {/each}
      </tbody>
    </table>
  </div>

  {#if nextBefore !== null}
    <div class="flex justify-center">
      <button type="button" onclick={loadMore} class="rounded-lg border border-white/10 px-4 py-1.5 text-xs text-stone-200 hover:bg-white/5">Load older entries</button>
    </div>
  {/if}
</div>
