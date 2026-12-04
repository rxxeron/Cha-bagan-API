<script lang="ts">
  import type { PirDocument } from '../lib/types';
  import { formatBST } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';

  interface Props {
    open: boolean;
    pir: PirDocument | null;
    loading: boolean;
    onClose: () => void;
    onDownload: () => Promise<void>;
  }

  let { open, pir, loading, onClose, onDownload }: Props = $props();
  let copied = $state(false);

  async function copyMarkdown() {
    if (!pir?.markdown) return;
    await navigator.clipboard.writeText(pir.markdown);
    copied = true;
    setTimeout(() => (copied = false), 2000);
  }
</script>

{#if open}
  <div
    class="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
    role="dialog"
    aria-modal="true"
    aria-label="Post-Incident Review Viewer"
  >
    <div class="flex max-h-[88vh] w-full max-w-3xl flex-col rounded-xl border border-slate-700 bg-[#0d1422] shadow-2xl">
      <!-- Header -->
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-5 py-3.5">
        <div class="flex items-center gap-2">
          <h2 class="text-sm font-bold text-slate-100">
            {pir?.title || 'Post-Incident Review (PIR)'}
          </h2>
          {#if pir?.provenance}
            <ProvenanceBadge label={pir.provenance} />
          {/if}
          {#if pir?.operator_corrections_reused != null && pir.operator_corrections_reused > 0}
            <span class="rounded border border-cyan-500/40 bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[10px] text-cyan-300">
              R14: {pir.operator_corrections_reused} correction(s) reused
            </span>
          {/if}
        </div>
        <div class="flex items-center gap-2">
          <button
            type="button"
            disabled={!pir?.markdown}
            onclick={copyMarkdown}
            class="rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs font-medium text-slate-200 hover:border-slate-600 disabled:opacity-40"
          >
            {copied ? '✓ Copied' : 'Copy MD'}
          </button>
          <button
            type="button"
            disabled={loading || !pir}
            onclick={onDownload}
            class="rounded bg-cyan-600 px-3 py-1 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-40"
          >
            ↓ Download pir-{pir?.incident_id || 'report'}.md
          </button>
          <button
            type="button"
            onclick={onClose}
            class="rounded border border-slate-700 px-2 py-1 font-mono text-xs text-slate-400 hover:text-white"
          >✕</button>
        </div>
      </div>

      <!-- Body -->
      <div class="flex-1 overflow-y-auto p-5">
        {#if loading}
          <div class="py-12 text-center font-mono text-xs text-slate-400">
            Generating Post-Incident Review from event store...
          </div>
        {:else if !pir}
          <div class="py-12 text-center text-xs text-slate-400">
            No PIR data available.
          </div>
        {:else}
          {#if pir.generated_at}
            <div class="mb-3 font-mono text-[11px] text-slate-500">
              Generated: {formatBST(pir.generated_at)}
            </div>
          {/if}
          <pre class="whitespace-pre-wrap rounded-lg border border-slate-800 bg-[#080c14] p-4 font-mono text-xs leading-relaxed text-slate-200">{pir.markdown}</pre>
        {/if}
      </div>
    </div>
  </div>
{/if}
