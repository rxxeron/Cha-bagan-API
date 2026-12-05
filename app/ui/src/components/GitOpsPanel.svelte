<script lang="ts">
  import { onDestroy } from 'svelte';
  import { api, type GitopsActionStatus } from '../lib/api';
  import DiffView from './DiffView.svelte';

  interface Props {
    incidentId: string;
    canMerge: boolean;
  }

  let { incidentId, canMerge }: Props = $props();

  let items = $state<GitopsActionStatus[]>([]);
  let adapterName = $state('');
  let loadError = $state<string | null>(null);
  let loading = $state(false);
  let code = $state('');
  let reason = $state('');
  let merging = $state(false);
  let mergeMessage = $state<{ ok: boolean; text: string } | null>(null);
  let timer: ReturnType<typeof setInterval> | null = null;

  async function load() {
    loading = true;
    try {
      const res = await api.getIncidentGitops(incidentId);
      items = res.actions ?? [];
      adapterName = res.remediation_adapter ?? '';
      loadError = null;
    } catch (err) {
      loadError = err instanceof Error ? err.message : 'Could not load GitOps status';
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    const id = incidentId;
    if (!id) return;
    items = [];
    mergeMessage = null;
    void load();
    if (timer) clearInterval(timer);
    timer = setInterval(load, 10000);
  });

  onDestroy(() => {
    if (timer) clearInterval(timer);
  });

  type Step = { label: string; detail: string; done: boolean };

  function steps(item: GitopsActionStatus): Step[] {
    const fixSha = item.fix_commits?.[item.fix_commits.length - 1]?.sha ?? item.agent_commit_sha ?? item.head_sha;
    return [
      { label: 'Found the bad change', detail: item.cause?.sha ? `${item.cause.sha.slice(0, 7)} by ${item.cause.author ?? 'unknown'}` : 'from attribution', done: Boolean(item.cause?.sha) },
      { label: 'Wrote the fix', detail: 'field-level patch of the mesh manifest', done: Boolean(item.fix_files?.length || item.agent_diff) },
      { label: 'Pushed a branch', detail: item.branch, done: Boolean(fixSha) },
      { label: 'Committed', detail: fixSha ? fixSha.slice(0, 7) : '—', done: Boolean(fixSha) },
      { label: 'Opened the PR', detail: item.pr_number ? `#${item.pr_number}` : '—', done: Boolean(item.pr_number) },
      { label: 'Checks passed', detail: `${(item.checks ?? []).length} required`, done: Boolean(item.checks_passed) },
      { label: 'Human merged', detail: item.merged_by ?? '—', done: Boolean(item.merged) },
      { label: 'Controller applied it', detail: item.controller?.synced_revision?.slice(0, 7) ?? '—', done: Boolean(item.sync_confirmed) },
    ];
  }

  async function merge(item: GitopsActionStatus) {
    if (!code.trim()) {
      mergeMessage = { ok: false, text: 'Enter the approval code to merge.' };
      return;
    }
    merging = true;
    mergeMessage = null;
    try {
      const res = await api.mergeGitopsPr(incidentId, {
        action_id: item.action_id,
        code: code.trim(),
        reason: reason.trim() || 'Reviewed diff and checks in CHA-BAGAN',
      });
      mergeMessage = {
        ok: true,
        text: `Merged PR #${res.pr_number ?? item.pr_number}. The GitOps controller applies it on its next sync.`,
      };
      await load();
    } catch (err) {
      mergeMessage = { ok: false, text: err instanceof Error ? err.message : 'Merge failed' };
    } finally {
      code = '';
      merging = false;
    }
  }

  function checkTone(state: string): string {
    if (['success', 'neutral', 'skipped'].includes(state)) return 'text-emerald-300 border-emerald-400/40 bg-emerald-400/10';
    if (['failure', 'error', 'cancelled', 'timed_out', 'action_required'].includes(state)) return 'text-red-300 border-red-400/40 bg-red-400/10';
    return 'text-amber-200 border-amber-400/40 bg-amber-400/10';
  }
</script>

{#if items.length > 0 || loadError}
  <section class="surface-card rounded-xl p-5" aria-labelledby="gitops-heading">
    <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
      <div>
        <h3 id="gitops-heading" class="font-display text-sm font-bold text-stone-100">GitOps pull request</h3>
        <p class="text-xs text-stone-400">
          The fix is a PR on the config repo. Merging it is the human approval; the GitOps controller then applies it.
        </p>
      </div>
      <button
        type="button"
        onclick={load}
        disabled={loading}
        class="rounded-lg border border-white/10 px-2.5 py-1 font-mono text-[11px] text-stone-300 hover:bg-white/5 disabled:opacity-40"
      >{loading ? 'Refreshing…' : 'Refresh'}</button>
    </div>

    {#if loadError}
      <p class="rounded-lg border border-red-400/30 bg-red-400/10 px-3 py-2 text-xs text-red-200">{loadError}</p>
    {/if}

    {#each items as item (item.action_id)}
      <div class="space-y-3 rounded-xl border border-white/10 bg-[#060908] p-4 text-xs">
        {#if item.error}
          <p class="text-red-200">{item.error}</p>
        {:else if !item.pr_number}
          <p class="text-stone-300">No PR found yet for branch <span class="font-mono">{item.branch}</span>.</p>
        {:else}
          <div class="flex flex-wrap items-center gap-2">
            <a href={item.pr_url} target="_blank" rel="noopener noreferrer" class="font-mono font-semibold text-sky-300 underline-offset-2 hover:underline">
              {item.repo}#{item.pr_number}
            </a>
            <span class="rounded-md border px-2 py-0.5 font-mono text-[11px] {item.merged ? 'border-emerald-400/40 text-emerald-300' : item.pr_state === 'open' ? 'border-amber-400/40 text-amber-200' : 'border-white/15 text-stone-400'}">
              {item.merged ? 'MERGED' : (item.pr_state ?? 'unknown').toUpperCase()}
            </span>
          </div>
          {#if item.title}<p class="text-stone-200">{item.title}</p>{/if}

          <ol class="grid grid-cols-2 gap-1.5 sm:grid-cols-4" aria-label="What the agent did">
            {#each steps(item) as step, i (step.label)}
              <li class="rounded-lg border px-2 py-1.5 {step.done ? 'border-emerald-400/35 bg-emerald-400/5' : 'border-white/10'}">
                <p class="font-mono text-[10px] {step.done ? 'text-emerald-300' : 'text-stone-500'}">{step.done ? '✓' : '○'} {i + 1}. {step.label}</p>
                <p class="truncate font-mono text-[10px] text-stone-400" title={step.detail}>{step.detail}</p>
              </li>
            {/each}
          </ol>

          {#if item.cause}
            <div class="space-y-1.5">
              <p class="font-mono text-[11px] tracking-wide text-red-200/90 uppercase">The change the AI blamed</p>
              {#if item.cause.error}
                <p class="text-stone-400">Commit <span class="font-mono">{item.cause.sha?.slice(0, 7)}</span>: {item.cause.error}</p>
              {:else}
                <p class="text-stone-300">
                  <a href={item.cause.html_url} target="_blank" rel="noopener noreferrer" class="font-mono text-sky-300 hover:underline">{item.cause.sha?.slice(0, 7)}</a>
                  by <span class="font-semibold">{item.cause.author ?? 'unknown'}</span>{item.cause.date ? ` at ${new Date(item.cause.date).toLocaleString()}` : ''}:
                  <span class="text-stone-200">{item.cause.message?.split('\n')[0]}</span>
                </p>
                {#each item.cause.files ?? [] as file (file.filename)}
                  {#if file.patch}<DiffView patch={file.patch} filename={file.filename} tone="cause" />{/if}
                {/each}
              {/if}
            </div>
          {/if}

          <div class="space-y-1.5">
            <p class="font-mono text-[11px] tracking-wide text-emerald-200/90 uppercase">The fix the AI wrote and pushed</p>
            {#each item.fix_commits ?? [] as commit (commit.sha)}
              <p class="text-stone-300">
                <a href={commit.html_url} target="_blank" rel="noopener noreferrer" class="font-mono text-sky-300 hover:underline">{commit.sha?.slice(0, 7)}</a>
                on <span class="font-mono">{item.branch}</span>: <span class="text-stone-200">{commit.message?.split('\n')[0]}</span>
              </p>
            {/each}
            {#if (item.fix_files ?? []).some((f) => f.patch)}
              {#each item.fix_files ?? [] as file (file.filename)}
                {#if file.patch}<DiffView patch={file.patch} filename={file.filename} tone="fix" />{/if}
              {/each}
            {:else if item.agent_diff}
              <DiffView patch={item.agent_diff} tone="fix" />
            {:else if item.code_error}
              <p class="text-stone-400">Could not load the PR diff: {item.code_error}</p>
            {:else}
              <p class="text-stone-400">Loading the PR diff…</p>
            {/if}
          </div>

          <div>
            <p class="mb-1.5 font-mono text-[11px] tracking-wide text-stone-400 uppercase">Required checks</p>
            {#if (item.checks ?? []).length === 0}
              <p class="text-stone-400">No checks reported yet.</p>
            {:else}
              <div class="flex flex-wrap gap-1.5">
                {#each item.checks ?? [] as check (check.name)}
                  <span class="rounded-md border px-2 py-0.5 font-mono text-[11px] {checkTone(check.state)}">{check.name} · {check.state}</span>
                {/each}
              </div>
            {/if}
          </div>

          <dl class="grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-2">
            <div class="flex gap-2"><dt class="text-stone-400">Merged by</dt><dd class="font-mono text-stone-200">{item.merged_by ?? '—'}</dd></div>
            <div class="flex gap-2"><dt class="text-stone-400">Merge commit</dt><dd class="font-mono text-stone-200">{item.merge_commit_sha ? item.merge_commit_sha.slice(0, 7) : '—'}</dd></div>
            <div class="flex gap-2"><dt class="text-stone-400">Controller synced</dt><dd class="font-mono text-stone-200">{item.controller?.synced_revision ? item.controller.synced_revision.slice(0, 7) : item.controller?.error ? 'unreachable' : '—'}</dd></div>
            <div class="flex gap-2"><dt class="text-stone-400">Sync confirmed</dt><dd class="font-mono {item.sync_confirmed ? 'text-emerald-300' : 'text-amber-200'}">{item.sync_confirmed ? 'yes, fix is live' : item.merged ? 'waiting for controller' : 'not merged yet'}</dd></div>
          </dl>

          {#if !item.merged && item.pr_state === 'open'}
            <div class="space-y-2 border-t border-white/10 pt-3">
              <p class="font-mono text-[11px] tracking-wide text-stone-400 uppercase">Human merge</p>
              {#if !canMerge}
                <p class="text-stone-400">Only an operator with approval rights can merge here.</p>
              {:else}
                <label class="block text-stone-300" for="gitops-merge-code">Approval code</label>
                <input
                  id="gitops-merge-code"
                  type="password"
                  autocomplete="off"
                  bind:value={code}
                  disabled={merging}
                  placeholder="Secret code held by the on-call lead"
                  class="w-full rounded-xl border border-white/10 bg-[#0A0F0D] px-3 py-2 font-mono text-xs text-stone-100 outline-none focus:border-emerald-400 disabled:opacity-50"
                />
                <label class="block text-stone-300" for="gitops-merge-reason">Reason (recorded in the audit trail)</label>
                <input
                  id="gitops-merge-reason"
                  type="text"
                  bind:value={reason}
                  disabled={merging}
                  placeholder="Reviewed the one-line diff and checks"
                  class="w-full rounded-xl border border-white/10 bg-[#0A0F0D] px-3 py-2 text-xs text-stone-100 outline-none focus:border-emerald-400 disabled:opacity-50"
                />
                <button
                  type="button"
                  onclick={() => merge(item)}
                  disabled={merging || !item.checks_passed}
                  class="w-full rounded-xl border border-emerald-400/45 bg-emerald-400/15 px-3 py-2 text-xs font-bold text-emerald-200 transition-colors duration-200 hover:bg-emerald-400/25 disabled:opacity-40"
                >
                  {merging ? 'Merging…' : item.checks_passed ? `Merge PR #${item.pr_number}` : 'Waiting for required checks'}
                </button>
              {/if}
            </div>
          {/if}
        {/if}
      </div>
    {/each}

    {#if mergeMessage}
      <p class="mt-3 rounded-lg border px-3 py-2 text-xs {mergeMessage.ok ? 'border-emerald-400/30 bg-emerald-400/10 text-emerald-200' : 'border-red-400/30 bg-red-400/10 text-red-200'}" role="status">
        {mergeMessage.text}
      </p>
    {/if}
    {#if adapterName && adapterName !== 'gitops'}
      <p class="mt-2 text-[11px] text-stone-500">Active remediation adapter is <span class="font-mono">{adapterName}</span>; new actions will not open real PRs.</p>
    {/if}
  </section>
{/if}
