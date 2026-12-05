<script lang="ts">
  import { onDestroy } from 'svelte';
  import { Loader2, CheckCircle2, Brain, Radar, ShieldCheck, ShieldX } from 'lucide-svelte';
  import { getStoredToken } from '../../lib/api';
  import { formatBST } from '../../lib/format';

  interface ActivityItem {
    seq: number;
    at: string;
    kind: string;
    text?: string;
    stage?: string;
    stage_index?: number;
    run_id?: string;
    incident_id?: string | null;
    service?: string;
    scenario?: string | null;
    actor?: string;
    action?: string;
    reasoning?: string;
    duration_ms?: number;
    tokens?: number;
    response_preview?: string;
    firing?: boolean;
    guardrail?: { layer: string; allowed: boolean; reason: string } | null;
  }

  interface Props {
    onOpenIncident: (id: string) => void;
  }

  let { onOpenIncident }: Props = $props();

  const STAGES = ['Collect', 'Observe', 'Correlate', 'Attribute', 'Decide', 'Remediate', 'Verify', 'Learn'];

  let items = $state<ActivityItem[]>([]);
  let lastSeq = 0;
  let paused = $state(false);
  let error = $state<string | null>(null);
  let timer: ReturnType<typeof setInterval> | null = null;

  async function poll() {
    if (paused) return;
    try {
      const token = getStoredToken();
      const res = await fetch(`/agent/activity?after=${lastSeq}&limit=400`, {
        headers: { Accept: 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      });
      if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
      const body = (await res.json()) as { items: ActivityItem[]; last_seq: number };
      if (body.items.length) {
        items = [...items, ...body.items].slice(-400);
        lastSeq = body.last_seq;
      }
      error = null;
    } catch (err) {
      error = err instanceof Error ? err.message : 'Activity feed unavailable';
    }
  }

  $effect(() => {
    void poll();
    timer = setInterval(poll, 1500);
  });
  onDestroy(() => {
    if (timer) clearInterval(timer);
  });

  // Group into runs (one pipeline execution each), newest first.
  const runs = $derived.by(() => {
    const map = new Map<string, { id: string; items: ActivityItem[] }>();
    let currentRun: string | null = null;
    for (const it of items) {
      if (it.kind === 'watch_check') continue;
      if (it.run_id) currentRun = it.run_id;
      const key = it.run_id ?? currentRun ?? 'misc';
      if (!map.has(key)) map.set(key, { id: key, items: [] });
      map.get(key)!.items.push(it);
    }
    return [...map.values()].reverse();
  });

  const checks = $derived(items.filter((i) => i.kind === 'watch_check').slice(-6).reverse());

  function runState(r: { items: ActivityItem[] }) {
    const started = r.items.find((i) => i.kind === 'run_started');
    const finished = r.items.find((i) => i.kind === 'run_finished');
    const lastStage = [...r.items].reverse().find((i) => i.kind === 'stage_started' || i.kind === 'stage_finished');
    const doneStages = new Set(r.items.filter((i) => i.kind === 'stage_finished').map((i) => i.stage));
    const runningStage = !finished && lastStage?.kind === 'stage_started' ? lastStage.stage : null;
    const incidentId = finished?.incident_id ?? r.items.find((i) => i.incident_id)?.incident_id ?? null;
    return { started, finished, doneStages, runningStage, incidentId };
  }

  function stepTone(it: ActivityItem): string {
    if (it.guardrail && !it.guardrail.allowed) return 'border-red-400/40 bg-red-400/[0.06]';
    if (it.kind.startsWith('model_call')) return 'border-amber-400/35 bg-amber-400/[0.05]';
    return 'border-white/[0.07] bg-[#0A0F0D]';
  }
</script>

<div class="mx-auto w-full max-w-6xl space-y-5 px-4 py-6 lg:px-8">
  <header class="flex flex-wrap items-end justify-between gap-3">
    <div>
      <h1 class="font-display text-xl font-bold text-stone-100">AI activity</h1>
      <p class="text-sm text-stone-400">
        What the agent is doing right now, stage by stage: what it read, what it concluded, what it asked the model,
        and what the guardrails allowed. Updates live.
      </p>
    </div>
    <button type="button" onclick={() => (paused = !paused)} aria-pressed={paused}
      class="rounded-lg border px-3 py-1.5 text-xs font-semibold {paused ? 'border-amber-400/50 text-amber-200' : 'border-white/10 text-stone-200 hover:bg-white/5'}">
      {paused ? 'Resume live updates' : 'Pause live updates'}
    </button>
  </header>

  {#if error}<p class="rounded-lg border border-red-400/30 bg-red-400/10 px-3 py-2 text-xs text-red-200">{error}</p>{/if}

  <section class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-4" aria-labelledby="watch-h">
    <h2 id="watch-h" class="mb-2 flex items-center gap-2 text-sm font-semibold text-stone-100"><Radar class="h-4 w-4 text-sky-300" /> Live mesh watcher</h2>
    {#if checks.length === 0}
      <p class="text-xs text-stone-500">No checks yet. The watcher runs when the server starts with LIVE_WATCH_INTERVAL_SECONDS set, and pauses while a live incident is open.</p>
    {:else}
      <ul class="space-y-1">
        {#each checks as c (c.seq)}
          <li class="flex gap-2 text-xs">
            <span class="font-mono text-stone-500">{formatBST(c.at, true)}</span>
            <span class="{c.firing ? 'text-red-300' : 'text-stone-300'}">{c.text}</span>
          </li>
        {/each}
      </ul>
    {/if}
  </section>

  {#if runs.length === 0}
    <div class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] px-4 py-12 text-center text-sm text-stone-400">
      Waiting for the agent. Run a scenario or detect from the live mesh, and each stage will appear here as it runs.
    </div>
  {/if}

  {#each runs as run, ri (run.id)}
    {@const st = runState(run)}
    <section class="space-y-3 rounded-xl border p-4 {ri === 0 && !st.finished ? 'border-emerald-400/40' : 'border-white/[0.07]'}" aria-label="Agent run {run.id}">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          {#if st.finished}<CheckCircle2 class="h-4 w-4 text-emerald-400" />{:else}<Loader2 class="h-4 w-4 animate-spin text-emerald-300 motion-reduce:animate-none" />{/if}
          <h2 class="text-sm font-semibold text-stone-100">{st.started?.text ?? 'Agent run'}</h2>
          <span class="font-mono text-[11px] text-stone-500">{st.started ? formatBST(st.started.at, true) : ''} · reasoning: {st.started?.reasoning ?? '—'}</span>
        </div>
        {#if st.incidentId}
          <button type="button" onclick={() => onOpenIncident(st.incidentId as string)} class="text-xs text-sky-300 hover:underline">
            {st.finished ? `Open ${st.finished.text}` : `Incident ${st.incidentId}`}
          </button>
        {/if}
      </div>

      <ol class="grid grid-cols-4 gap-1.5 sm:grid-cols-8" aria-label="Pipeline stages">
        {#each STAGES as s (s)}
          {@const done = st.doneStages.has(s)}
          {@const running = st.runningStage === s}
          <li class="rounded-md border px-2 py-1.5 text-center text-[11px] {running ? 'border-emerald-400/60 bg-emerald-400/10 text-emerald-200' : done ? 'border-emerald-500/25 text-emerald-300/90' : 'border-white/[0.07] text-stone-500'}">
            {s}{running ? '…' : ''}
          </li>
        {/each}
      </ol>

      <ul class="space-y-2">
        {#each run.items.filter((i) => i.kind === 'step' || i.kind.startsWith('model_call')) as it (it.seq)}
          <li class="rounded-lg border px-3 py-2 text-xs {stepTone(it)}">
            <div class="flex flex-wrap items-center gap-2">
              {#if it.kind.startsWith('model_call')}<Brain class="h-3.5 w-3.5 text-amber-300" />{:else if it.guardrail}{#if it.guardrail.allowed}<ShieldCheck class="h-3.5 w-3.5 text-emerald-300" />{:else}<ShieldX class="h-3.5 w-3.5 text-red-300" />{/if}{/if}
              <span class="font-mono text-[11px] text-stone-500">{formatBST(it.at, true)}</span>
              <span class="rounded bg-white/[0.06] px-1.5 font-mono text-[11px] text-stone-300">{it.stage}</span>
              <span class="font-mono text-[11px] text-stone-400">{it.actor}{it.action ? ` · ${it.action}` : ''}</span>
              {#if it.kind === 'model_call_started'}<span class="text-amber-200">thinking…</span>{/if}
              {#if it.duration_ms != null && it.kind === 'model_call_finished'}<span class="font-mono text-[11px] text-stone-500">{Math.round(it.duration_ms)} ms · {it.tokens ?? 0} tokens</span>{/if}
            </div>
            <p class="mt-1 text-stone-200">{it.text}</p>
            {#if it.guardrail && !it.guardrail.allowed}
              <p class="mt-1 text-red-200">Blocked by the {it.guardrail.layer} guardrail: {it.guardrail.reason}</p>
            {/if}
            {#if it.response_preview}
              <details class="mt-1">
                <summary class="cursor-pointer text-[11px] text-amber-200">Model's raw answer (untrusted until the guardrails accept it)</summary>
                <pre class="mt-1 max-h-48 overflow-auto font-mono text-[11px] text-stone-300">{it.response_preview}</pre>
              </details>
            {/if}
          </li>
        {/each}
      </ul>
    </section>
  {/each}
</div>
