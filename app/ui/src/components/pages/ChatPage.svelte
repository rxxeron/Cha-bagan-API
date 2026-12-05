<script lang="ts">
  import { tick, onMount } from 'svelte';
  import { Send, Loader2, Bot, User, Trash2 } from 'lucide-svelte';
  import { getStoredToken } from '../../lib/api';

  interface Source {
    id: string;
    label: string;
  }
  interface Turn {
    role: 'user' | 'assistant';
    text: string;
    sources?: Source[];
    mode?: string;
    model?: string;
    duration_ms?: number;
    rejected?: string[];
    error?: boolean;
  }

  interface Props {
    onOpenIncident: (id: string) => void;
    onOpenService: (svc: string) => void;
    /** When set, the chat is this incident's shared research thread. */
    incidentId?: string | null;
  }

  let { onOpenIncident, onOpenService, incidentId = null }: Props = $props();

  let turns = $state<Turn[]>([]);
  let draft = $state('');
  let sending = $state(false);
  let listEl: HTMLDivElement | undefined = $state();

  function authHeaders(): Record<string, string> {
    const token = getStoredToken();
    return { Accept: 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) };
  }
  const historyUrl = $derived(`/assistant/history${incidentId ? `?incident_id=${encodeURIComponent(incidentId)}` : ''}`);
  let loadingHistory = $state(true);

  async function loadHistory() {
    loadingHistory = true;
    try {
      const res = await fetch(historyUrl, { headers: authHeaders() });
      if (!res.ok) return;
      const body = await res.json();
      turns = (body.messages ?? []).map((m: { role: 'user' | 'assistant'; text: string; meta?: Record<string, unknown> }) => ({
        role: m.role,
        text: m.text,
        sources: m.meta?.sources as Source[] | undefined,
        mode: m.meta?.mode as string | undefined,
        model: m.meta?.model as string | undefined,
        duration_ms: m.meta?.duration_ms as number | undefined,
        rejected: m.meta?.rejected_citations as string[] | undefined,
      }));
    } finally {
      loadingHistory = false;
      await tick();
      listEl?.scrollTo({ top: listEl.scrollHeight });
    }
  }
  onMount(() => { void loadHistory(); });

  async function clearHistory() {
    if (!confirm('Delete this saved conversation?')) return;
    await fetch(historyUrl, { method: 'DELETE', headers: authHeaders() });
    turns = [];
  }

  const generalSuggestions = [
    'Why is payments-api failing right now?',
    'What is the fix for the open incident, and what still needs a human?',
    'Which commit caused the latest incident, and who made it?',
    'Who approved or merged anything in the last hour?',
    'Is the mesh healthy right now?',
  ];
  const incidentSuggestions = [
    'Summarise this incident: what broke, when, and what evidence proves it?',
    'Why did the agent pick this root cause over the alternatives?',
    'What exactly does the plan change, and how would we roll it back?',
    'Which logs and metrics support the diagnosis? Anything that contradicts it?',
    'What still needs a human before this can be closed?',
  ];
  const suggestions = $derived(incidentId ? incidentSuggestions : generalSuggestions);

  async function ask(question: string) {
    const q = question.trim();
    if (!q || sending) return;
    turns = [...turns, { role: 'user', text: q }];
    draft = '';
    sending = true;
    await tick();
    listEl?.scrollTo({ top: listEl.scrollHeight });
    try {
      const res = await fetch('/assistant/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify(incidentId ? { question: q, incident_id: incidentId } : { question: q }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.message ?? `${res.status}`);
      turns = [
        ...turns,
        {
          role: 'assistant',
          text: body.answer,
          sources: body.sources,
          mode: body.mode,
          model: body.model,
          duration_ms: body.duration_ms,
          rejected: body.rejected_citations,
        },
      ];
    } catch (err) {
      turns = [...turns, { role: 'assistant', text: `Could not answer: ${err instanceof Error ? err.message : 'unknown error'}`, error: true }];
    } finally {
      sending = false;
      await tick();
      listEl?.scrollTo({ top: listEl.scrollHeight, behavior: 'smooth' });
    }
  }

  function openSource(s: Source) {
    if (s.id.startsWith('INC-')) onOpenIncident(s.id);
    else if (s.id.startsWith('mesh:')) onOpenService(s.id.slice(5));
  }
  function clickable(s: Source): boolean {
    return s.id.startsWith('INC-') || s.id.startsWith('mesh:');
  }
</script>

<div class="mx-auto flex h-full w-full max-w-4xl min-h-0 flex-1 flex-col {incidentId ? 'py-2' : 'px-4 py-6 lg:px-8'}">
  <header class="mb-4 flex items-start justify-between gap-3">
   <div>
    <h1 class="font-display text-xl font-bold text-stone-100">{incidentId ? `Research ${incidentId} with the AI` : 'Ask CHA-BAGAN'}</h1>
    <p class="text-sm text-stone-400">
      {#if incidentId}Dig into this incident: the AI sees its evidence, diagnosis, plan, agent log, live changes and logs. This thread is saved and shared with everyone on the incident. {/if}Questions are answered only from this platform's data: incidents, the live mesh, Git changes, the audit log and
      logs. Every claim cites its source. The assistant is read-only and cannot approve, execute or merge anything. Conversations are saved.
    </p>
   </div>
    {#if turns.length}
      <button type="button" onclick={clearHistory} class="flex shrink-0 items-center gap-1 rounded-lg border border-white/10 px-2.5 py-1.5 text-xs text-stone-300 hover:border-red-400/50 hover:text-red-200"><Trash2 class="h-3.5 w-3.5" /> Clear</button>
    {/if}
  </header>

  <div bind:this={listEl} class="min-h-[320px] flex-1 space-y-4 overflow-y-auto rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-4" aria-live="polite">
    {#if loadingHistory}
      <div class="flex items-center gap-2 text-xs text-stone-400"><Loader2 class="h-4 w-4 animate-spin motion-reduce:animate-none" /> Loading saved conversation…</div>
    {:else if turns.length === 0}
      <div class="space-y-3">
        <p class="text-sm text-stone-400">Try one of these:</p>
        <div class="flex flex-wrap gap-2">
          {#each suggestions as s (s)}
            <button type="button" onclick={() => ask(s)} class="rounded-lg border border-white/10 px-3 py-1.5 text-left text-xs text-stone-200 hover:border-emerald-400/50 hover:bg-emerald-400/5">{s}</button>
          {/each}
        </div>
      </div>
    {/if}

    {#each turns as t, i (i)}
      <div class="flex gap-3 {t.role === 'user' ? 'justify-end' : ''}">
        {#if t.role === 'assistant'}<Bot class="mt-1 h-4 w-4 shrink-0 text-emerald-300" />{/if}
        <div class="max-w-[85%] min-w-0 rounded-xl px-3.5 py-2.5 text-sm {t.role === 'user' ? 'bg-emerald-400/15 text-emerald-50' : t.error ? 'border border-red-400/30 bg-red-400/10 text-red-100' : 'border border-white/[0.07] bg-[#060908] text-stone-100'}">
          <p class="whitespace-pre-wrap break-words leading-relaxed">{t.text}</p>
          {#if t.sources && t.sources.length}
            <div class="mt-2 flex flex-wrap gap-1.5 border-t border-white/[0.06] pt-2">
              <span class="text-[11px] text-stone-500">Sources:</span>
              {#each t.sources as s (s.id)}
                {#if clickable(s)}
                  <button type="button" onclick={() => openSource(s)} title={s.label} class="rounded-md border border-sky-400/35 px-1.5 py-0.5 font-mono text-[11px] text-sky-200 hover:bg-sky-400/10">{s.id}</button>
                {:else}
                  <span title={s.label} class="rounded-md border border-white/10 px-1.5 py-0.5 font-mono text-[11px] text-stone-300">{s.id}</span>
                {/if}
              {/each}
            </div>
          {/if}
          {#if t.role === 'assistant' && !t.error}
            <p class="mt-1.5 text-[11px] text-stone-500">
              {t.mode === 'fallback' ? 'Model unavailable: showing matched data' : `Answered by ${t.model ?? 'the model'}${t.duration_ms ? ` in ${(t.duration_ms / 1000).toFixed(1)} s` : ''}`}
              {#if t.rejected && t.rejected.length} · {t.rejected.length} unverifiable citation(s) removed{/if}
            </p>
          {/if}
        </div>
        {#if t.role === 'user'}<User class="mt-1 h-4 w-4 shrink-0 text-stone-400" />{/if}
      </div>
    {/each}

    {#if sending}
      <div class="flex items-center gap-2 text-xs text-stone-400"><Loader2 class="h-4 w-4 animate-spin motion-reduce:animate-none" /> Reading the data and asking the model (can take ~20 s on the local model)…</div>
    {/if}
  </div>

  <form class="mt-3 flex gap-2" onsubmit={(e) => { e.preventDefault(); void ask(draft); }}>
    <label for="chat-input" class="sr-only">Your question</label>
    <input id="chat-input" type="text" bind:value={draft} maxlength="1000" disabled={sending} autocomplete="off"
      placeholder="Ask about incidents, services, changes, or who did what…"
      class="min-w-0 flex-1 rounded-xl border border-white/10 bg-[#0A0F0D] px-3.5 py-2.5 text-sm text-stone-100 outline-none focus:border-emerald-400 disabled:opacity-50" />
    <button type="submit" disabled={sending || !draft.trim()} aria-label="Send question"
      class="flex items-center gap-1.5 rounded-xl bg-emerald-400 px-4 py-2.5 text-sm font-semibold text-stone-950 hover:bg-emerald-300 disabled:opacity-40">
      <Send class="h-4 w-4" /> Ask
    </button>
  </form>
</div>
