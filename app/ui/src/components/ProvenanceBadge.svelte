<script lang="ts">
  import type { ProvenanceLabel } from '../lib/types';

  interface Props {
    label?: ProvenanceLabel | null;
    prefix?: string;
  }

  let { label, prefix = '' }: Props = $props();

  const normalized = $derived((label || 'implemented').toLowerCase());

  const styleMap: Record<string, { cls: string; dot: string; title: string }> = {
    implemented: {
      cls: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300',
      dot: 'bg-emerald-400',
      title: 'Section 14D Provenance: Implemented in running code',
    },
    measured: {
      cls: 'border-cyan-500/40 bg-cyan-500/10 text-cyan-300',
      dot: 'bg-cyan-400',
      title: 'Section 14D Provenance: Directly measured from telemetry',
    },
    simulated: {
      cls: 'border-amber-500/40 bg-amber-500/10 text-amber-300',
      dot: 'bg-amber-400',
      title: 'Section 14D Provenance: Simulated cluster / fixture execution',
    },
    proposed: {
      cls: 'border-violet-500/40 bg-violet-500/10 text-violet-300',
      dot: 'bg-violet-400',
      title: 'Section 14D Provenance: Proposed by reasoning / planning stage',
    },
  };

  const meta = $derived(styleMap[normalized] ?? styleMap.implemented);
</script>

{#if label}
  <span
    title={meta.title}
    class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[9px] font-semibold uppercase tracking-wide {meta.cls}"
  >
    <span class="h-1.5 w-1.5 rounded-full {meta.dot}"></span>
    {#if prefix}
      <span class="opacity-70">{prefix}:</span>
    {/if}
    <span>{normalized}</span>
  </span>
{/if}
