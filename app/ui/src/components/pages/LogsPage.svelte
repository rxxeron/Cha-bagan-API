<script lang="ts">
  import { ops, type LogLineView } from '../../lib/ops';
  import { formatBST } from '../../lib/format';

  interface Props {
    services: string[];
  }

  let { services }: Props = $props();

  let service = $state('payments-api');
  let level = $state('');
  let query = $state('');
  let traceId = $state('');
  let logs = $state<LogLineView[]>([]);
  let error = $state<string | null>(null);
  let loading = $state(false);
  let live = $state(true);

  async function load() {
    loading = true;
    try {
      const res = await ops.getLogs({ service, level, q: query.trim(), trace_id: traceId.trim(), limit: 300 });
      logs = res.logs;
      error = null;
    } catch (err) {
      error = err instanceof Error ? err.message : 'Could not load logs';
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    void service;
    void level;
    void load();
  });

  $effect(() => {
    if (!live) return;
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  });

  function levelTone(l: string): string {
    const v = l.toUpperCase();
    if (v.startsWith('ERR') || v === 'FATAL') return 'text-red-300';
    if (v.startsWith('WARN')) return 'text-amber-200';
    return 'text-stone-400';
  }
</script>

<div class="mx-auto w-full max-w-6xl space-y-4 px-4 py-6 lg:px-8">
  <header>
    <h1 class="font-display text-xl font-bold text-stone-100">Logs</h1>
    <p class="text-sm text-stone-400">Service logs from Loki. Search the text, or paste a trace ID from a payment to follow one request.</p>
  </header>

  <form class="flex flex-wrap items-center gap-2" onsubmit={(e) => { e.preventDefault(); void load(); }}>
    <label class="sr-only" for="log-svc">Service</label>
    <select id="log-svc" bind:value={service} class="rounded-lg border border-white/10 bg-[#0A0F0D] px-2.5 py-1.5 text-xs text-stone-200">
      <option value="">All services</option>
      {#each services as s (s)}<option value={s}>{s}</option>{/each}
    </select>
    <label class="sr-only" for="log-level">Level</label>
    <select id="log-level" bind:value={level} class="rounded-lg border border-white/10 bg-[#0A0F0D] px-2.5 py-1.5 text-xs text-stone-200">
      <option value="">All levels</option><option value="ERROR">Errors</option><option value="WARN">Warnings</option><option value="INFO">Info</option>
    </select>
    <input id="log-q" type="search" bind:value={query} placeholder="Text, e.g. overflow or UO" aria-label="Search log text"
      class="min-w-40 flex-1 rounded-lg border border-white/10 bg-[#0A0F0D] px-3 py-1.5 text-xs text-stone-100 outline-none focus:border-emerald-400" />
    <input id="log-trace" type="search" bind:value={traceId} placeholder="Trace ID" aria-label="Filter by trace ID"
      class="w-44 rounded-lg border border-white/10 bg-[#0A0F0D] px-3 py-1.5 font-mono text-xs text-stone-100 outline-none focus:border-emerald-400" />
    <button type="submit" class="rounded-lg border border-emerald-400/45 bg-emerald-400/15 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-400/25">Search</button>
    <label class="flex items-center gap-1.5 text-xs text-stone-400"><input type="checkbox" bind:checked={live} class="accent-emerald-400" /> Auto-refresh</label>
  </form>

  {#if error}<p class="rounded-lg border border-red-400/30 bg-red-400/10 px-3 py-2 text-xs text-red-200">{error}</p>{/if}
  <p class="text-xs text-stone-500">{loading ? 'Loading…' : `${logs.length} lines, newest first`}</p>

  <div class="overflow-x-auto rounded-xl border border-white/[0.07] bg-[#0A0F0D]">
    <ul class="min-w-[720px] divide-y divide-white/[0.04] font-mono text-[11px]">
      {#each logs as ln (ln.id)}
        <li class="flex gap-3 px-3 py-1.5">
          <span class="shrink-0 text-stone-500">{formatBST(ln.timestamp, true)}</span>
          <span class="w-12 shrink-0 {levelTone(ln.level)}">{ln.level}</span>
          <span class="w-28 shrink-0 truncate text-sky-300">{ln.service}</span>
          <span class="min-w-0 flex-1 break-all text-stone-200">{ln.message}</span>
          {#if ln.trace_id}
            <button type="button" class="shrink-0 text-violet-300 hover:underline" onclick={() => { traceId = ln.trace_id ?? ''; void load(); }}>trace</button>
          {/if}
        </li>
      {:else}
        <li class="px-3 py-10 text-center text-stone-500">No log lines. Check that the Loki stack is running.</li>
      {/each}
    </ul>
  </div>
</div>
