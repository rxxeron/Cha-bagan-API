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
    <div class="flex max-h-[85vh] w-full max-w-2xl flex-col rounded-xl border border-slate-700 bg-[#0d1422] shadow-2xl">
      <div class="flex items-center justify-between border-b border-slate-800 px-5 py-3.5">
        <div class="flex items-center gap-2">
          <h2 class="text-sm font-bold text-slate-100">Observability Pipeline Health (R7 / R9 / R13)</h2>
          {#if pipelineHealth?.provenance}
            <ProvenanceBadge label={pipelineHealth.provenance} />
          {/if}
        </div>
        <div class="flex items-center gap-2">
          <button
            type="button"
            disabled={loading}
            onclick={onRefresh}
            class="rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-200 hover:border-cyan-500/50"
          >
            {loading ? 'Checking...' : '↻ Re-probe'}
          </button>
          <button
            type="button"
            onclick={onClose}
            class="rounded border border-slate-700 px-2 py-1 font-mono text-xs text-slate-400 hover:text-white"
          >✕</button>
        </div>
      </div>

      <div class="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
        {#if !pipelineHealth}
          <div class="py-10 text-center font-mono text-slate-400">
            Fetching <span class="text-cyan-300">GET /pipeline/health</span>...
          </div>
        {:else}
          <!-- Overall Status Banner -->
          <div
            class="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3 {pipelineHealth.degraded_mode || pipelineHealth.collector_offline
              ? 'border-amber-500/50 bg-amber-950/25 text-amber-200'
              : 'border-emerald-500/40 bg-emerald-950/20 text-emerald-200'}"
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
              <span class="rounded border border-slate-700 bg-slate-900 px-2 py-1 font-mono text-[10px] text-slate-200">
                Worker heartbeat: {pipelineHealth.worker_heartbeat_age_s.toFixed(1)}s ago
              </span>
            {/if}
          </div>

          <!-- Components (OTel Collector, Prometheus, Loki, Tempo) -->
          <div>
            <h3 class="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Telemetry Backends
            </h3>
            <div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {#each pipelineHealth.components as comp (comp.name)}
                <div class="rounded-md border border-slate-800 bg-slate-950/70 p-3">
                  <div class="flex items-center justify-between">
                    <span class="font-mono font-bold text-slate-100">{comp.name}</span>
                    <span
                      class="rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase {comp.reachable
                        ? 'bg-emerald-500/15 text-emerald-300'
                        : 'bg-red-500/20 text-red-300'}"
                    >
                      {comp.reachable ? 'REACHABLE' : 'OFFLINE'}
                    </span>
                  </div>
                  {#if comp.url}
                    <div class="mt-1 truncate font-mono text-[10px] text-slate-500">{comp.url}</div>
                  {/if}
                  {#if comp.detail}
                    <div class="mt-1 text-[11px] text-slate-400">{comp.detail}</div>
                  {/if}
                </div>
              {/each}
            </div>
          </div>

          <!-- Pipeline Fault Diagnostics (broken traceparent, split tail sampler, dropped exemplars) -->
          {#if pipelineHealth.diagnostics.length > 0}
            <div>
              <h3 class="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-400">
                Pipeline Fault Diagnostics
              </h3>
              <div class="space-y-1.5">
                {#each pipelineHealth.diagnostics as diag (diag.code)}
                  <div
                    class="flex items-start justify-between gap-2 rounded-md border p-2.5 {diag.detected
                      ? 'border-amber-500/50 bg-amber-950/20'
                      : 'border-slate-800 bg-slate-950/50'}"
                  >
                    <div>
                      <div class="font-mono font-semibold {diag.detected ? 'text-amber-300' : 'text-slate-200'}">
                        {diag.title}
                      </div>
                      <div class="mt-0.5 text-[11px] text-slate-400">{diag.detail}</div>
                    </div>
                    <span
                      class="shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase {diag.detected
                        ? 'bg-amber-500/20 text-amber-200'
                        : 'bg-emerald-500/15 text-emerald-300'}"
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
