<script lang="ts">
  import type { IncidentDetail } from '../lib/types';
  import { formatBST, formatNum } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';

  interface Props {
    incident: IncidentDetail;
  }

  let { incident }: Props = $props();

  const steps = $derived(incident.trajectory ?? []);
  const budget = $derived(
    incident.trajectory_budget ?? {
      steps_used: steps.length,
      steps_max: 12,
      tool_calls_used: steps.length,
      tool_calls_max: 30,
      tokens_used: steps.reduce((acc, s) => acc + (s.tokens_used ?? 0), 0),
      tokens_max: 60000,
      identical_plans_used: 0,
      identical_plans_max: 2,
      actions_per_hour_used: 0,
      actions_per_hour_max: 3,
    }
  );

  const allVerdicts = $derived(steps.flatMap((s) => s.guardrail_verdicts ?? []));
  const blockedVerdicts = $derived(allVerdicts.filter((v) => !v.passed));
  const passedVerdicts = $derived(allVerdicts.filter((v) => v.passed));

  function pct(used: number, max: number): number {
    if (!max) return 0;
    return Math.min(100, Math.round((used / max) * 100));
  }

  function barColor(p: number): string {
    if (p >= 90) return 'bg-red-500';
    if (p >= 65) return 'bg-amber-400';
    return 'bg-emerald-400';
  }

  function formatJson(val: unknown): string {
    if (val === undefined || val === null) return '';
    if (typeof val === 'string') return val;
    try {
      return JSON.stringify(val, null, 2);
    } catch {
      return String(val);
    }
  }
</script>

<div class="space-y-4">
  <!-- Budget Consumption Bars -->
  <div class="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
    {#each [
      { label: 'Agent Steps', used: budget.steps_used, max: budget.steps_max },
      { label: 'Tool Calls', used: budget.tool_calls_used, max: budget.tool_calls_max },
      { label: 'Token Budget', used: budget.tokens_used, max: budget.tokens_max },
      { label: 'Identical Plans (Loop)', used: budget.identical_plans_used, max: budget.identical_plans_max },
    ] as b (b.label)}
      {@const p = pct(b.used, b.max)}
      <div class="surface-card rounded-2xl p-4">
        <div class="flex items-center justify-between text-[11px]">
          <span class="font-medium text-stone-400">{b.label}</span>
          <span class="font-mono font-bold {p >= 90 ? 'text-red-400' : 'text-stone-100'}">
            {formatNum(b.used)} / {formatNum(b.max)}
          </span>
        </div>
        <div class="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.08]">
          <div class="h-full rounded-full transition-all {barColor(p)}" style="width: {p}%"></div>
        </div>
      </div>
    {/each}
  </div>

  <!-- Guardrail Summary Strip -->
  <div class="surface-card flex flex-wrap items-center justify-between gap-2 rounded-2xl px-4 py-3 text-xs">
    <div class="flex items-center gap-2">
      <span class="font-display font-bold tracking-wider text-stone-200 uppercase">Code-Enforced Guardrails</span>
      <ProvenanceBadge label="implemented" />
      <span class="font-mono text-[11px] text-stone-500">(Output · Tool · Policy · Budget · Injection)</span>
    </div>
    <div class="flex items-center gap-2 font-mono text-[11px]">
      <span class="rounded-md border border-emerald-400/40 bg-emerald-400/15 px-2 py-0.5 text-emerald-300">
        {passedVerdicts.length} PASS
      </span>
      <span
        class="rounded-md border px-2 py-0.5 {blockedVerdicts.length > 0
          ? 'border-red-500/50 bg-red-500/20 font-bold text-red-300'
          : 'border-white/10 bg-[#060908] text-stone-400'}"
      >
        {blockedVerdicts.length} BLOCKED / HALTED
      </span>
    </div>
  </div>

  <!-- Step-by-Step Bounded Trajectory -->
  {#if steps.length === 0}
    <div class="surface-card rounded-2xl border-dashed p-6 text-center text-xs text-stone-400">
      No agent trajectory steps recorded for this incident. Run Scenario <span class="font-mono text-emerald-300">R</span> (or switch Reasoning adapter to <span class="font-mono text-red-300">fault</span>) to inspect live guardrail interception.
    </div>
  {:else}
    <div class="space-y-2.5">
      {#each steps as step (step.step)}
        {@const hasBlock = step.guardrail_verdicts.some((v) => !v.passed)}
        <div
          class="rounded-2xl border p-4 transition {hasBlock
            ? 'border-red-500/50 bg-red-950/20'
            : 'surface-card'}"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <span class="flex h-6 w-6 items-center justify-center rounded-full border font-mono text-[11px] font-bold {hasBlock
                ? 'border-red-500/60 bg-red-500/20 text-red-300'
                : 'border-emerald-400/45 bg-emerald-400/15 text-emerald-300'}">
                {step.step}
              </span>
              <span class="font-mono text-xs font-bold text-stone-100">{step.tool}</span>
              {#if step.stage}
                <span class="rounded-md bg-white/[0.06] px-1.5 py-0.5 font-mono text-[10px] text-stone-400">
                  {step.stage}
                </span>
              {/if}
              {#if step.model}
                <span class="rounded-md border border-amber-400/40 bg-amber-400/15 px-2 py-0.5 font-mono text-[10px] font-bold text-amber-200">
                  model: {step.model}
                </span>
              {/if}
              {#if step.fault_code}
                <span class="rounded-md border border-red-500/50 bg-red-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-red-300">
                  FAULT: {step.fault_code}
                </span>
              {/if}
            </div>
            <div class="flex flex-wrap items-center gap-2 font-mono text-[10px] text-stone-300">
              {#if step.prompt_tokens != null || step.completion_tokens != null}
                <span class="rounded-md border border-sky-400/30 bg-sky-400/10 px-1.5 py-0.5 text-sky-200">
                  tok: {formatNum(step.prompt_tokens ?? 0)}p + {formatNum(step.completion_tokens ?? 0)}c = {formatNum(step.tokens_used ?? ((step.prompt_tokens ?? 0) + (step.completion_tokens ?? 0)))}
                </span>
              {:else if step.tokens_used != null && step.tokens_used > 0}
                <span class="rounded-md bg-white/[0.06] px-1.5 py-0.5 text-stone-200">{formatNum(step.tokens_used)} tok</span>
              {/if}
              {#if step.duration_ms != null}
                <span class="rounded-md border border-emerald-400/30 bg-emerald-400/10 px-1.5 py-0.5 text-emerald-300">
                  {step.duration_ms.toFixed(0)}ms
                </span>
              {/if}
              {#if step.timestamp}
                <span class="text-stone-400">{formatBST(step.timestamp, true)}</span>
              {/if}
            </div>
          </div>

          {#if step.guardrail_verdicts.length > 0}
            <div class="mt-2.5 flex flex-wrap gap-1.5">
              {#each step.guardrail_verdicts as v, idx (idx)}
                <div
                  class="flex items-center gap-1.5 rounded-lg border px-2.5 py-1 font-mono text-[11px] {v.passed
                    ? 'border-emerald-400/30 bg-emerald-400/10 text-emerald-300'
                    : 'border-red-500/50 bg-red-500/20 text-red-200'}"
                >
                  <span class="font-bold uppercase">[{v.layer}]</span>
                  <span>{v.passed ? 'PASS' : 'BLOCK'}</span>
                  {#if v.code}
                    <span class="opacity-80">({v.code})</span>
                  {/if}
                  {#if v.reason}
                    <span class="font-sans text-[11px] opacity-90">— {v.reason}</span>
                  {/if}
                </div>
              {/each}
            </div>
          {/if}

          {#if step.args || step.result !== undefined}
            <div class="mt-2.5 grid grid-cols-1 gap-2 lg:grid-cols-2">
              {#if step.args}
                <div class="surface-inset rounded-xl p-2.5">
                  <div class="mb-1 font-mono text-[9px] font-semibold tracking-wider text-stone-500 uppercase">Arguments</div>
                  <pre class="max-h-32 overflow-auto font-mono text-[11px] text-emerald-200/90">{formatJson(step.args)}</pre>
                </div>
              {/if}
              {#if step.result !== undefined}
                <div class="surface-inset rounded-xl p-2.5">
                  <div class="mb-1 font-mono text-[9px] font-semibold tracking-wider text-stone-500 uppercase">Result</div>
                  <pre class="max-h-32 overflow-auto font-mono text-[11px] text-stone-300">{formatJson(step.result)}</pre>
                </div>
              {/if}
            </div>
          {/if}
        </div>
      {/each}
    </div>
  {/if}
</div>
