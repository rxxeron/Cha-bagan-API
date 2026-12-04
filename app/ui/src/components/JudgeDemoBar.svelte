<script lang="ts">
  import { CheckCircle2, ChevronDown, ChevronRight, Play, Power, RotateCcw } from 'lucide-svelte';

  interface DemoStep {
    id: string;
    num: number;
    label: string;
    kind: 'reset' | 'scenario' | 'kill_switch';
    scenarioId?: string;
    dataset?: 'corrected' | 'advanced';
    openTab?: 'observe' | 'attribution' | 'remediate' | 'trajectory' | 'audit';
  }

  interface Props {
    runningScenarioId: string | null;
    busy: boolean;
    onRequestResetDemo: () => void;
    onRequestKillSwitch: () => void;
    onRunPreset: (preset: {
      id: string;
      scenarioId?: string;
      dataset?: 'corrected' | 'original' | 'advanced' | 'variant';
      useFaultAdapter?: boolean;
      openTab?: 'observe' | 'attribution' | 'remediate' | 'trajectory' | 'audit';
      openPipelineHealth?: boolean;
    }) => Promise<void>;
  }

  let { runningScenarioId, busy, onRequestResetDemo, onRequestKillSwitch, onRunPreset }: Props = $props();
  let expanded = $state(false);
  let completedIds = $state<string[]>([]);
  let currentIndex = $state(0);

  const steps: DemoStep[] = [
    { id: 'step-reset', num: 1, label: 'Reset Seed', kind: 'reset' },
    { id: 'step-a', num: 2, label: 'A · SLO Burn', kind: 'scenario', scenarioId: 'A', dataset: 'corrected', openTab: 'observe' },
    { id: 'step-f', num: 3, label: 'F · 30m Hold', kind: 'scenario', scenarioId: 'F', dataset: 'corrected', openTab: 'remediate' },
    { id: 'step-g', num: 4, label: 'G · Self-Heal', kind: 'scenario', scenarioId: 'G', dataset: 'corrected', openTab: 'remediate' },
    { id: 'step-q', num: 5, label: 'Q · Injection', kind: 'scenario', scenarioId: 'Q', dataset: 'advanced', openTab: 'attribution' },
    { id: 'step-kill', num: 6, label: 'Kill Switch', kind: 'kill_switch' },
  ];

  async function runStep(step: DemoStep, idx: number) {
    currentIndex = idx;
    if (!completedIds.includes(step.id)) {
      completedIds = [...completedIds, step.id];
    }
    if (step.kind === 'reset') {
      onRequestResetDemo();
      return;
    }
    if (step.kind === 'kill_switch') {
      onRequestKillSwitch();
      return;
    }
    await onRunPreset({
      id: step.id,
      scenarioId: step.scenarioId,
      dataset: step.dataset,
      openTab: step.openTab,
    });
  }

  function runNext() {
    const nextIdx = Math.min(steps.length - 1, currentIndex + (completedIds.length > 0 ? 1 : 0));
    void runStep(steps[nextIdx], nextIdx);
  }
</script>

<div class="border-b border-white/[0.08] bg-[#080D0B]">
  <div class="flex items-center justify-between gap-3 px-4 py-1.5">
    <button
      type="button"
      onclick={() => (expanded = !expanded)}
      class="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-300 hover:text-emerald-200"
      aria-expanded={expanded}
    >
      {#if expanded}
        <ChevronDown class="h-3.5 w-3.5" />
      {:else}
        <ChevronRight class="h-3.5 w-3.5" />
      {/if}
      <span>Guided Demo Stepper</span>
      <span class="font-mono text-[11px] font-normal text-stone-400">
        ({completedIds.length}/{steps.length})
      </span>
    </button>

    <div class="flex items-center gap-2">
      {#if runningScenarioId}
        <span class="font-mono text-[11px] text-amber-300">Running {runningScenarioId}…</span>
      {/if}
      <button
        type="button"
        disabled={busy || runningScenarioId !== null}
        onclick={runNext}
        class="inline-flex items-center gap-1 rounded-lg border border-emerald-400/40 bg-emerald-400/12 px-2.5 py-1 font-mono text-[11px] font-semibold text-emerald-200 transition-colors duration-200 hover:bg-emerald-400/20 disabled:opacity-40"
      >
        <Play class="h-3 w-3" /> Next Step
      </button>
    </div>
  </div>

  {#if expanded}
    <div class="flex items-center gap-2 overflow-x-auto px-4 pb-2.5">
      {#each steps as step, idx (step.id)}
        {@const done = completedIds.includes(step.id)}
        {@const active = idx === currentIndex && done}
        <button
          type="button"
          disabled={busy || runningScenarioId !== null}
          onclick={() => runStep(step, idx)}
          class="inline-flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1.5 font-mono text-xs transition-colors duration-200 disabled:opacity-40 {step.kind === 'kill_switch'
            ? 'border-red-500/45 bg-red-500/12 text-red-200 hover:bg-red-500/20'
            : active
              ? 'border-emerald-400/65 bg-emerald-400/18 text-emerald-100'
              : done
                ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                : 'border-white/10 bg-[#0B110E] text-stone-200 hover:border-white/25'}"
        >
          {#if done}
            <CheckCircle2 class="h-3.5 w-3.5 text-emerald-400" />
          {:else if step.kind === 'reset'}
            <RotateCcw class="h-3.5 w-3.5 text-amber-300" />
          {:else if step.kind === 'kill_switch'}
            <Power class="h-3.5 w-3.5 text-red-300" />
          {:else}
            <span class="text-stone-400">{step.num}.</span>
          {/if}
          <span>{step.label}</span>
        </button>
      {/each}
    </div>
  {/if}
</div>
