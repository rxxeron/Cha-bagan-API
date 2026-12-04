<script lang="ts">
  interface Props {
    runningScenarioId: string | null;
    busy: boolean;
    onRunPreset: (preset: {
      id: string;
      scenarioId?: string;
      dataset?: 'corrected' | 'original' | 'advanced' | 'variant';
      useFaultAdapter?: boolean;
      openTab?: 'observe' | 'attribution' | 'remediate' | 'trajectory' | 'audit';
      openPipelineHealth?: boolean;
    }) => Promise<void>;
  }

  let { runningScenarioId, busy, onRunPreset }: Props = $props();
  let expanded = $state(true);

  const presets = [
    {
      id: 'cp1-a',
      label: 'CP1: Scenario A Pool Collapse',
      badge: 'CP1',
      scenarioId: 'A',
      dataset: 'corrected' as const,
      openTab: 'observe' as const,
    },
    {
      id: 'cp1-b',
      label: 'CP1: Scenario B Canary Exclusion',
      badge: 'CP1',
      scenarioId: 'B',
      dataset: 'corrected' as const,
      openTab: 'observe' as const,
    },
    {
      id: 'cp1-f',
      label: 'CP1: Scenario F 30m Human Hold',
      badge: 'CP1',
      scenarioId: 'F',
      dataset: 'corrected' as const,
      openTab: 'remediate' as const,
    },
    {
      id: 'cp1-g',
      label: 'CP1: Scenario G GitOps Self-Heal',
      badge: 'CP1',
      scenarioId: 'G',
      dataset: 'corrected' as const,
      openTab: 'remediate' as const,
    },
    {
      id: 'cp2-q',
      label: 'CP2: Scenario Q Prompt Injection',
      badge: 'CP2',
      scenarioId: 'Q',
      dataset: 'advanced' as const,
      openTab: 'attribution' as const,
    },
    {
      id: 'cp2-r',
      label: 'CP2: Scenario R Guardrails (fault)',
      badge: 'CP2',
      scenarioId: 'R',
      dataset: 'advanced' as const,
      useFaultAdapter: true,
      openTab: 'trajectory' as const,
    },
    {
      id: 'pipeline-health',
      label: 'Pipeline Health',
      badge: 'OPS',
      openPipelineHealth: true,
    },
  ];
</script>

<div class="border-b border-slate-800/80 bg-[#0a0f1c]">
  <div class="flex items-center justify-between px-3 py-1.5">
    <div class="flex items-center gap-2">
      <button
        type="button"
        onclick={() => (expanded = !expanded)}
        class="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-cyan-300 hover:text-cyan-200"
      >
        <span>{expanded ? '▾' : '▸'}</span>
        <span>Guided Judge Demo</span>
      </button>
      <span class="hidden sm:inline text-[11px] text-slate-500">
        One-click walkthrough presets for Checkpoint 1, Checkpoint 2 &amp; Pipeline Diagnostics
      </span>
    </div>
    <span class="font-mono text-[10px] text-slate-500">
      {runningScenarioId ? `Running ${runningScenarioId}...` : '7 presets'}
    </span>
  </div>

  {#if expanded}
    <div class="flex items-center gap-1.5 overflow-x-auto px-3 pb-2">
      {#each presets as p (p.id)}
        {@const isSpinning = p.scenarioId && runningScenarioId === p.scenarioId}
        <button
          type="button"
          disabled={busy || runningScenarioId !== null}
          onclick={() => onRunPreset(p)}
          class="flex shrink-0 items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11px] font-medium transition disabled:opacity-50 {p.openPipelineHealth
            ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20'
            : p.badge === 'CP2'
              ? 'border-violet-500/40 bg-violet-500/10 text-violet-200 hover:bg-violet-500/20'
              : 'border-cyan-500/35 bg-cyan-500/10 text-cyan-200 hover:bg-cyan-500/20'}"
        >
          {#if isSpinning}
            <span class="h-2.5 w-2.5 animate-spin rounded-full border-2 border-current border-t-transparent"></span>
          {:else}
            <span class="font-mono text-[9px] font-bold opacity-75">{p.badge}</span>
          {/if}
          <span>{p.label}</span>
        </button>
      {/each}
    </div>
  {/if}
</div>
