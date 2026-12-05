<script lang="ts">
  import { onDestroy } from 'svelte';
  import { Loader2, CheckCircle2, XCircle, ExternalLink } from 'lucide-svelte';
  import { getStoredToken } from '../lib/api';
  import DiffView from './DiffView.svelte';

  interface WorkEvent {
    step: string;
    detail: string;
    status: string;
    at: number;
    code?: string;
    file?: string;
    commit?: string;
    pr_url?: string;
    pr_number?: number;
  }
  interface Props {
    incidentId: string;
    busy: boolean;
  }
  let { incidentId, busy }: Props = $props();

  let events = $state<WorkEvent[]>([]);
  let timer: ReturnType<typeof setTimeout> | null = null;

  const LABELS: Record<string, string> = {
    start: 'Plan approved', read: 'Reading the config', write: 'Writing the fix',
    branch: 'Creating a branch', commit: 'Committing and pushing', pr: 'Opening the pull request', error: 'Stopped',
  };
  const NEXT: Record<string, string> = {
    start: 'Reading the config from GitHub…', read: 'Writing the fix…', write: 'Creating a branch…',
    branch: 'Committing and pushing the change…', commit: 'Opening the pull request…',
  };
  const finished = $derived(events.length > 0 && ['pr', 'error'].includes(events[events.length - 1].step));
  const working = $derived(events.length > 0 && !finished);

  async function load() {
    try {
      const token = getStoredToken();
      const res = await fetch(`/incidents/${encodeURIComponent(incidentId)}/work-log`, {
        headers: { Accept: 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      });
      if (res.ok) events = (await res.json()).events ?? [];
    } catch {
      /* keep the last view */
    }
    schedule();
  }
  function schedule() {
    if (timer) clearTimeout(timer);
    timer = setTimeout(load, busy || working ? 700 : 5000);
  }
  $effect(() => {
    void incidentId;
    void busy;
    void load();
  });
  onDestroy(() => {
    if (timer) clearTimeout(timer);
  });
  function time(t: number) {
    return new Date(t * 1000).toLocaleTimeString();
  }
</script>

{#if events.length}
  <section class="rounded-xl border border-emerald-400/25 bg-emerald-400/[0.04] p-4" aria-live="polite">
    <h3 class="mb-3 flex items-center gap-2 text-sm font-semibold text-emerald-100">
      {#if working}<Loader2 class="h-4 w-4 animate-spin motion-reduce:animate-none" /> The AI is working on the fix{:else}AI work log{/if}
    </h3>
    <ol class="space-y-3">
      {#each events as e, i (i)}
        <li class="flex gap-3">
          {#if e.status === 'error'}<XCircle class="mt-0.5 h-4 w-4 shrink-0 text-red-300" />{:else}<CheckCircle2 class="mt-0.5 h-4 w-4 shrink-0 text-emerald-300" />{/if}
          <div class="min-w-0 flex-1">
            <p class="text-sm text-stone-100"><span class="font-semibold">{LABELS[e.step] ?? e.step}</span> <span class="text-[11px] text-stone-500">{time(e.at)}</span></p>
            <p class="text-xs text-stone-300">{e.detail}</p>
            {#if e.code}
              <div class="mt-2"><DiffView patch={e.code} filename={e.file ?? ''} /></div>
            {/if}
            {#if e.pr_url}
              <a href={e.pr_url} target="_blank" rel="noreferrer" class="mt-1 inline-flex items-center gap-1 text-xs text-sky-300 hover:underline">View PR #{e.pr_number} on GitHub <ExternalLink class="h-3 w-3" /></a>
            {/if}
          </div>
        </li>
      {/each}
      {#if working}
        <li class="flex gap-3 text-xs text-stone-400"><Loader2 class="h-4 w-4 animate-spin motion-reduce:animate-none" /> {NEXT[events[events.length - 1].step] ?? 'Working…'}</li>
      {/if}
    </ol>
  </section>
{/if}
