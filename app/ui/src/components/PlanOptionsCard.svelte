<script lang="ts">
  import { CheckCircle2, Circle } from 'lucide-svelte';
  import type { PlanOptions } from '../lib/types';

  interface Props {
    options: PlanOptions;
  }
  let { options }: Props = $props();

  const LADDER_LABEL: Record<string, string> = {
    retry_with_backoff: 'Retry', refresh: 'Refresh', circuit_break: 'Circuit break', fall_back: 'Fall back',
    roll_back: 'Roll back', quarantine: 'Quarantine', escalate: 'Escalate',
  };
</script>

<section class="mt-3 rounded-xl border border-sky-400/25 bg-sky-400/[0.04] p-3.5">
  <h4 class="text-xs font-semibold text-sky-100">
    The AI weighed {options.options.length} fixes and chose one
    <span class="font-normal text-stone-400">· chosen by {options.chosen_by}</span>
  </h4>
  {#if options.why}
    <p class="mt-1 text-xs leading-relaxed text-stone-300"><span class="font-semibold text-stone-200">Why:</span> {options.why}</p>
  {/if}
  <ol class="mt-2.5 space-y-2">
    {#each options.options as o (o.action + o.ladder_level)}
      <li class="flex gap-2.5 rounded-lg border px-3 py-2 {o.chosen ? 'border-emerald-400/50 bg-emerald-400/10' : 'border-white/[0.07] bg-[#060908] opacity-80'}">
        {#if o.chosen}<CheckCircle2 class="mt-0.5 h-4 w-4 shrink-0 text-emerald-300" />{:else}<Circle class="mt-0.5 h-4 w-4 shrink-0 text-stone-500" />{/if}
        <div class="min-w-0">
          <p class="text-xs text-stone-100">
            <span class="font-semibold">{LADDER_LABEL[o.ladder_level] ?? o.ladder_level}</span>
            <span class="font-mono text-[11px] text-stone-400"> · {o.action}</span>
            {#if o.chosen}<span class="ml-1 rounded bg-emerald-400/25 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-200">CHOSEN</span>{/if}
          </p>
          {#if o.field}
            <p class="font-mono text-[11px] text-stone-400">{o.target}: {o.field} → {o.to_value}{o.extra_fields ? ` (+${o.extra_fields} more field${o.extra_fields > 1 ? 's' : ''})` : ''}</p>
          {/if}
          {#if o.summary}<p class="mt-0.5 text-[11px] leading-relaxed text-stone-300">{o.summary}</p>{/if}
        </div>
      </li>
    {/each}
  </ol>
</section>
