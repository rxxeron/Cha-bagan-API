<script lang="ts">
  import type { PipelineHealth } from '../lib/types';
  import { formatBST } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';

  interface Props {
    open: boolean;
    pipelineHealth: PipelineHealth | null;
    loading: boolean;
    onClose: () => void;
    onRefresh: () => Promise<void>;
  }

  let { open, pipelineHealth, loading, onClose, onRefresh }: Props = $props();
</script>

{#if open}
  <div
    class="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
    role="dialog"
    aria-modal="true"
    aria-label="Telemetry Pipeline Health"
  >
    <div class="surface-card flex max-h-[85vh] w-full max-w-2xl flex-col rounded-2xl shadow-2xl">
      <div class="flex items-center justify-between border-b border-white/[0.07] px-5 py-3.5">
        <div class="flex items-center gap-2">
          <h2 class="font-display text-sm font-bold text-white">Observability Pipeline Health (R7 / R9 / R13)</h2>
          {#if pipelineHealth?.provenance}
            <ProvenanceBadge label={pipelineHealth.provenance} />
          {/if}
        </div>
        <div class="flex items-center gap-2">
          <button
            type="button"
            disabled={loading}
            onclick={onRefresh}
            class="rounded-xl border border-white/10 bg-[#060908] px-2.5 py-1 text-xs text-stone-200 hover:border-emerald-400/50"
          >
            {loading ? 'Checking...' : '↻ Re-probe'}
          </button>
          <button
            type="button"
            onclick={onClose}
            class="rounded-lg border border-white/10 px-2 py-1 font-mono text-xs text-stone-400 hover:text-white"
          >✕</button>
        </div>
      </div>

      <div class="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
        {#if !pipelineHealth}
          <div class="py-10 text-center font-mono text-stone-400">
            Fetching <span class="text-emerald-300">GET /pipeline/health</span>...
          </div>
        {:else}
          <div
            class="flex flex-wrap items-center justify-between gap-2 rounded-xl border p-3.5 {pipelineHealth.degraded_mode || pipelineHealth.collector_offline
              ? 'border-amber-400/45 bg-amber-950/25 text-amber-200'
              : 'border-emerald-400/40 bg-emerald-950/25 text-emerald-200'}"
          >
            <div>
              <div class="font-mono text-xs font-bold uppercase">
                STATUS: {pipelineHealth.status} {pipelineHealth.degraded_mode ? '• DEGRADED MODE ACTIVE' : ''}
              </div>
              <div class="mt-0.5 text-[11px] opacity-85">
                {#if pipelineHealth.collector_offline}
                  OTel Collector unreachable — preserving buffered state and falling back cleanly without double-counting.
                {:else}
                  Checked at {formatBST(pipelineHealth.checked_at)}
                {/if}
              </div>
            </div>
            {#if pipelineHealth.worker_heartbeat_age_s != null}
              <span class="rounded-lg border border-white/10 bg-[#060908] px-2.5 py-1 font-mono text-[10px] text-stone-200">
                Worker heartbeat: {pipelineHealth.worker_heartbeat_age_s.toFixed(1)}s ago
              </span>
            {/if}
          </div>

          <div>
            <h3 class="mb-2 font-display text-[11px] font-bold tracking-wider text-stone-400 uppercase">
              Telemetry Backends
            </h3>
            <div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {#each pipelineHealth.components as comp (comp.name)}
                <div class="surface-inset rounded-xl p-3">
                  <div class="flex items-center justify-between">
                    <span class="font-mono font-bold text-stone-100">{comp.name}</span>
                    <span
                      class="rounded-md px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase {comp.reachable
                        ? 'bg-emerald-400/15 text-emerald-300'
                        : 'bg-red-500/20 text-red-300'}"
                    >
                      {comp.reachable ? 'REACHABLE' : 'OFFLINE'}
                    </span>
                  </div>
                  {#if comp.url}
                    <div class="mt-1 truncate font-mono text-[10px] text-stone-500">{comp.url}</div>
                  {/if}
                  {#if comp.detail}
                    <div class="mt-1 text-[11px] text-stone-400">{comp.detail}</div>
                  {/if}
                </div>
              {/each}
            </div>
          </div>

          {#if pipelineHealth.diagnostics.length > 0}
            <div>
              <h3 class="mb-2 font-display text-[11px] font-bold tracking-wider text-stone-400 uppercase">
                Pipeline Fault Diagnostics
              </h3>
              <div class="space-y-1.5">
                {#each pipelineHealth.diagnostics as diag (diag.code)}
                  <div
                    class="flex items-start justify-between gap-2 rounded-xl border p-3 {diag.detected
                      ? 'border-amber-400/45 bg-amber-950/20'
                      : 'border-white/[0.06] bg-[#060908]'}"
                  >
                    <div>
                      <div class="font-mono font-semibold {diag.detected ? 'text-amber-300' : 'text-stone-200'}">
                        {diag.title}
                      </div>
                      <div class="mt-0.5 text-[11px] text-stone-400">{diag.detail}</div>
                    </div>
                    <span
                      class="shrink-0 rounded-md px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase {diag.detected
                        ? 'bg-amber-400/20 text-amber-200'
                        : 'bg-emerald-400/15 text-emerald-300'}"
                    >
                      {diag.detected ? 'FAULT' : 'OK'}
                    </span>
                  </div>
                {/each}
              </div>
            </div>
          {/if}
        {/if}
      </div>
    </div>
  </div>
{/if}
