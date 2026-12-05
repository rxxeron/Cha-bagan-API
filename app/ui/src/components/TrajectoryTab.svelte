<script lang="ts">
  import { AlertTriangle, CheckCircle2, ShieldAlert, ShieldCheck } from 'lucide-svelte';
  import type { AdapterConfig, IncidentDetail } from '../lib/types';
  import { formatBST, formatNum } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';
  import StepInsight from './StepInsight.svelte';

  interface Props {
    incident: IncidentDetail;
    adapters?: AdapterConfig;
  }

  let { incident, adapters }: Props = $props();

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
  const llmFallback = $derived(
    adapters?.reasoning === 'llm' && steps.length > 0 && budget.tokens_used === 0
  );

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
  {#if llmFallback}
    <div
      class="flex items-center gap-2.5 rounded-xl border border-amber-400/45 bg-amber-400/10 px-4 py-3 text-xs text-amber-200"
      role="status"
    >
      <AlertTriangle class="h-4 w-4 shrink-0 text-amber-300" />
      <span>
        <strong>LLM unavailable → rules fallback:</strong> reasoning adapter is set to
        <span class="font-mono">{adapters?.llm_model || 'llm'}</span>, but 0 tokens were consumed for this incident (deterministic rules ran instead).
      </span>
    </div>
  {/if}

  <!-- Budget Consumption Bars -->
  <div class="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
    {#each [
      { label: 'Agent Steps', used: budget.steps_used, max: budget.steps_max },
      { label: 'Tool Calls', used: budget.tool_calls_used, max: budget.tool_calls_max },
      { label: 'Token Budget', used: budget.tokens_used, max: budget.tokens_max },
      { label: 'Identical Plans (Loop)', used: budget.identical_plans_used, max: budget.identical_plans_max },
    ] as b (b.label)}
      {@const p = pct(b.used, b.max)}
      <div class="surface-card rounded-xl p-4">
        <div class="flex items-center justify-between text-xs">
          <span class="font-medium text-stone-300">{b.label}</span>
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
  <div class="surface-card flex flex-wrap items-center justify-between gap-2 rounded-xl px-4 py-3 text-xs">
    <div class="flex flex-wrap items-center gap-2">
      <ShieldCheck class="h-4 w-4 text-emerald-300" />
      <span class="font-display text-sm font-bold text-stone-100">Code-Enforced Guardrails</span>
      <ProvenanceBadge label="implemented" />
      <span class="text-xs text-stone-400">Output · Tool · Policy · Budget · Injection</span>
    </div>
    <div class="flex items-center gap-2 font-mono text-xs">
      <span class="inline-flex items-center gap-1 rounded-md border border-emerald-400/40 bg-emerald-400/15 px-2 py-0.5 text-emerald-300">
        <CheckCircle2 class="h-3.5 w-3.5" /> {passedVerdicts.length} PASS
      </span>
      <span
        class="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 {blockedVerdicts.length > 0
          ? 'border-red-500/50 bg-red-500/20 font-bold text-red-300'
          : 'border-white/10 bg-[#060908] text-stone-300'}"
      >
        <ShieldAlert class="h-3.5 w-3.5" /> {blockedVerdicts.length} BLOCKED
      </span>
    </div>
  </div>

  <!-- Step-by-Step Bounded Trajectory -->
  {#if steps.length === 0}
    <div class="surface-card rounded-xl border-dashed p-6 text-center text-sm text-stone-400">
      No agent trajectory steps recorded for this incident. Run Scenario <span class="font-mono text-emerald-300">R</span> to inspect guardrail interception.
    </div>
  {:else}
    <div class="space-y-2.5">
      {#each steps as step (step.step)}
        {@const hasBlock = step.guardrail_verdicts.some((v) => !v.passed)}
        <div
          class="rounded-xl border p-4 transition-colors duration-200 {hasBlock
            ? 'border-red-500/50 bg-red-950/20'
            : 'surface-card'}"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex flex-wrap items-center gap-2">
              <span class="flex h-6 w-6 items-center justify-center rounded-full border font-mono text-[11px] font-bold {hasBlock
                ? 'border-red-500/60 bg-red-500/20 text-red-300'
                : 'border-emerald-400/45 bg-emerald-400/15 text-emerald-300'}">
                {step.step}
              </span>
              <span class="font-mono text-xs font-bold text-stone-100">{step.tool}</span>
              {#if step.stage}
                <span class="rounded-md bg-white/[0.06] px-2 py-0.5 font-mono text-[11px] text-stone-300">
                  {step.stage}
                </span>
              {/if}
              {#if step.model}
                <span class="rounded-md border border-amber-400/40 bg-amber-400/15 px-2 py-0.5 font-mono text-[11px] font-bold text-amber-200">
                  model: {step.model}
                </span>
              {/if}
              {#if step.fault_code}
                <span class="rounded-md border border-red-500/50 bg-red-500/20 px-2 py-0.5 font-mono text-[11px] font-bold text-red-300">
                  FAULT: {step.fault_code}
                </span>
              {/if}
            </div>
            <div class="flex flex-wrap items-center gap-2 font-mono text-[11px] text-stone-300">
              {#if step.prompt_tokens != null || step.completion_tokens != null}
                <span class="rounded-md border border-sky-400/30 bg-sky-400/10 px-2 py-0.5 text-sky-200">
                  {formatNum(step.prompt_tokens ?? 0)}p + {formatNum(step.completion_tokens ?? 0)}c = {formatNum(step.tokens_used ?? ((step.prompt_tokens ?? 0) + (step.completion_tokens ?? 0)))} tok
                </span>
              {:else if step.tokens_used != null && step.tokens_used > 0}
                <span class="rounded-md bg-white/[0.06] px-2 py-0.5 text-stone-200">{formatNum(step.tokens_used)} tok</span>
              {/if}
              {#if step.duration_ms != null}
                <span class="rounded-md border border-emerald-400/30 bg-emerald-400/10 px-2 py-0.5 text-emerald-300">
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
                    <span class="font-sans text-xs opacity-95">— {v.reason}</span>
                  {/if}
                </div>
              {/each}
            </div>
          {/if}

          {#if step.args || step.result !== undefined}
            <div class="mt-2.5 grid grid-cols-1 gap-2 lg:grid-cols-2">
              {#if step.args}
                <div class="surface-inset rounded-xl p-2.5">
                  <div class="mb-1 text-[11px] font-medium text-stone-400">Arguments</div>
                  <pre class="max-h-32 overflow-auto font-mono text-xs text-emerald-200/90">{formatJson(step.args)}</pre>
                </div>
              {/if}
              {#if step.result !== undefined}
                <div class="surface-inset rounded-xl p-2.5">
                  <div class="mb-1 text-[11px] font-medium text-stone-400">Result</div>
                  <pre class="max-h-32 overflow-auto font-mono text-xs text-stone-200">{formatJson(step.result)}</pre>
                </div>
              {/if}
            </div>
          {/if}
          <StepInsight {incident} {step} />
          {#if step.reasoning_summary || step.model_thinking || step.model_output}
            <div class="mt-2 space-y-2 rounded-xl border border-amber-400/25 bg-amber-400/[0.05] p-2.5">
              {#if step.reasoning_summary}
                <div>
                  <div class="mb-1 text-[11px] font-medium text-amber-200">Model reasoning ({step.model ?? 'LLM'})</div>
                  <p class="text-xs leading-relaxed text-stone-200">{step.reasoning_summary}</p>
                </div>
              {/if}
              {#if step.model_thinking && step.model_thinking !== step.reasoning_summary}
                <details>
                  <summary class="cursor-pointer text-[11px] font-medium text-amber-200">Model's thinking (its own reasoning before answering)</summary>
                  <p class="mt-1 max-h-64 overflow-auto text-[11px] leading-relaxed whitespace-pre-wrap text-stone-300">{step.model_thinking}</p>
                </details>
              {/if}
              {#if step.model_output}
                <details>
                  <summary class="cursor-pointer text-[11px] font-medium text-amber-200">
                    Raw model response (untrusted; checked by the guardrails before use)
                  </summary>
                  <pre class="mt-1 max-h-64 overflow-auto font-mono text-[11px] text-stone-300">{step.model_output}</pre>
                </details>
              {/if}
            </div>
          {/if}
        </div>
      {/each}
    </div>
  {/if}
</div>
