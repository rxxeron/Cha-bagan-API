<script lang="ts">
  import { ops, type ChangesView } from '../../lib/ops';
  import { formatBST } from '../../lib/format';

  let data = $state<ChangesView | null>(null);
  let error = $state<string | null>(null);
  let loading = $state(false);

  async function load() {
    loading = true;
    try {
      data = await ops.getChanges();
      error = null;
    } catch (err) {
      error = err instanceof Error ? err.message : 'Could not load changes';
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    void load();
    const t = setInterval(load, 20000);
    return () => clearInterval(t);
  });

  const commits = $derived.by(() => {
    const bySha = new Map<string, { sha: string; message: string; author: string; at: string; fields: string[] }>();
    for (const c of data?.changes ?? []) {
      const entry = bySha.get(c.sha) ?? { sha: c.sha, message: c.message, author: c.author_email, at: c.committed_at, fields: [] };
      entry.fields.push(`${c.object_kind}/${c.object_name} ${c.field}: ${c.previous_value || '∅'} → ${c.current_value || '∅'}`);
      bySha.set(c.sha, entry);
    }
    return [...bySha.values()];
  });

  function prTone(state: string): string {
    if (state === 'merged') return 'border-violet-400/40 text-violet-200';
    if (state === 'open') return 'border-emerald-400/40 text-emerald-200';
    return 'border-white/15 text-stone-400';
  }
</script>

<div class="mx-auto w-full max-w-6xl space-y-5 px-4 py-6 lg:px-8">
  <header class="flex flex-wrap items-end justify-between gap-3">
    <div>
      <h1 class="font-display text-xl font-bold text-stone-100">Changes</h1>
      <p class="text-sm text-stone-400">What changed in the mesh config, who changed it, and what the GitOps controller applied.</p>
    </div>
    <button type="button" onclick={load} disabled={loading} class="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-stone-200 hover:bg-white/5 disabled:opacity-40">
      {loading ? 'Refreshing…' : 'Refresh'}
    </button>
  </header>
  {#if error}<p class="rounded-lg border border-red-400/30 bg-red-400/10 px-3 py-2 text-xs text-red-200">{error}</p>{/if}

  <section class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-4" aria-labelledby="ctrl-h">
    <h2 id="ctrl-h" class="mb-2 text-sm font-semibold text-stone-100">GitOps controller</h2>
    {#if data?.controller}
      <dl class="grid grid-cols-1 gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
        <div class="flex gap-2"><dt class="text-stone-400">Watching</dt><dd class="font-mono text-stone-200">{data.controller.branch}:{data.controller.path}</dd></div>
        <div class="flex gap-2"><dt class="text-stone-400">Synced</dt><dd class="font-mono text-stone-200">{data.controller.synced_revision?.slice(0, 7)} · {data.controller.synced_commit?.message}</dd></div>
        <div class="flex gap-2"><dt class="text-stone-400">Self-heal</dt><dd class="font-mono {data.controller.self_heal ? 'text-emerald-200' : 'text-amber-200'}">{data.controller.self_heal ? 'on: drift is reverted' : 'off: drift is reported only'}</dd></div>
        <div class="flex gap-2"><dt class="text-stone-400">Last sync</dt><dd class="font-mono text-stone-200">{formatBST(data.controller.last_sync_at, true)}</dd></div>
      </dl>
    {:else}
      <p class="text-xs text-stone-500">The GitOps controller is not reachable on :9108.</p>
    {/if}
  </section>

  <div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
    <section class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-4" aria-labelledby="pr-h">
      <h2 id="pr-h" class="mb-2 text-sm font-semibold text-stone-100">Pull requests on the config repo</h2>
      {#if data?.pull_requests_error}
        <p class="text-xs text-stone-500">Pull requests need the server's GitHub token: {data.pull_requests_error}</p>
      {/if}
      <ul class="space-y-2">
        {#each data?.pull_requests ?? [] as pr (pr.number)}
          <li class="flex flex-wrap items-start gap-2 text-xs">
            <span class="rounded-md border px-1.5 py-0.5 font-mono text-[11px] {prTone(pr.state)}">{pr.state}</span>
            <a href={pr.url} target="_blank" rel="noopener noreferrer" class="min-w-0 flex-1 text-stone-200 hover:underline">#{pr.number} {pr.title}</a>
            {#if pr.by_platform}<span class="rounded-md bg-sky-400/15 px-1.5 py-0.5 text-[11px] text-sky-200">CHA-BAGAN fix</span>{/if}
          </li>
        {/each}
      </ul>
    </section>

    <section class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-4" aria-labelledby="sync-h">
      <h2 id="sync-h" class="mb-2 text-sm font-semibold text-stone-100">Controller activity</h2>
      <ul class="max-h-80 space-y-2 overflow-y-auto">
        {#each data?.sync_history ?? [] as ev, i (i)}
          <li class="text-xs">
            <span class="font-mono text-stone-500">{formatBST(ev.at, true)}</span>
            <span class="ml-1 rounded-md px-1.5 py-0.5 font-mono text-[11px] {ev.event === 'sync' ? 'bg-emerald-400/15 text-emerald-200' : ev.event === 'self_heal' ? 'bg-violet-400/15 text-violet-200' : 'bg-amber-400/15 text-amber-200'}">{ev.event}</span>
            <span class="ml-1 text-stone-300">
              {#if ev.event === 'sync'}{ev.revision?.slice(0, 7)} · {ev.message}{:else if ev.drift}{Object.entries(ev.drift).map(([k, d]) => `${k}: live ${d.live}, desired ${d.desired}`).join('; ')}{/if}
            </span>
          </li>
        {:else}
          <li class="text-xs text-stone-500">No activity since the controller started.</li>
        {/each}
      </ul>
    </section>
  </div>

  <section class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-4" aria-labelledby="commits-h">
    <h2 id="commits-h" class="mb-2 text-sm font-semibold text-stone-100">Commits that changed the mesh manifest</h2>
    <ul class="space-y-3">
      {#each commits as c (c.sha)}
        <li class="text-xs">
          <div class="flex flex-wrap gap-2">
            <span class="font-mono text-sky-300">{c.sha.slice(0, 7)}</span>
            <span class="text-stone-100">{c.message}</span>
            <span class="text-stone-500">{c.author} · {formatBST(c.at, true)}</span>
          </div>
          <ul class="mt-1 space-y-0.5 pl-4 font-mono text-[11px] text-stone-400">
            {#each c.fields as f (f)}<li>{f}</li>{/each}
          </ul>
        </li>
      {:else}
        <li class="text-xs text-stone-500">No manifest history yet.</li>
      {/each}
    </ul>
  </section>
</div>
