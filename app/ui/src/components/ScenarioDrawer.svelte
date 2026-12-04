<script lang="ts">
  import type { ScenarioInfo } from '../lib/types';
  import { severityClass } from '../lib/format';
  import type { TabId } from './IncidentWorkspace.svelte';

  interface DemoPreset {
    id: string;
    label: string;
    desc: string;
    badge: 'CP1' | 'CP2' | 'OPS';
    scenarioId?: string;
    dataset?: 'corrected' | 'original' | 'advanced' | 'variant';
    useFaultAdapter?: boolean;
    openTab?: TabId;
    openPipelineHealth?: boolean;
  }

  interface Props {
    open: boolean;
    scenarios: ScenarioInfo[];
    runningScenarioId: string | null;
    busy: boolean;
    onClose: () => void;
    onRunScenario: (scenarioId: string, dataset?: 'corrected' | 'original' | 'advanced' | 'variant') => Promise<void>;
    onRunPreset: (preset: DemoPreset) => Promise<void>;
  }

  let {
    open,
    scenarios,
    runningScenarioId,
    busy,
    onClose,
    onRunScenario,
    onRunPreset,
  }: Props = $props();

  let activeTab = $state<'I' | 'II' | 'variant'>('I');
  let part1Dataset = $state<'corrected' | 'original'>('corrected');
  let query = $state('');

  const demoPresets: DemoPreset[] = [
    { id: 'cp1-a', badge: 'CP1', label: 'Scenario A · Pool Collapse', desc: 'DestinationRule maxConnections 200→20 (SEV-1)', scenarioId: 'A', dataset: 'corrected', openTab: 'observe' },
    { id: 'cp1-b', badge: 'CP1', label: 'Scenario B · Canary Exclusion', desc: 'Canary fails while stable edge SLI stays healthy', scenarioId: 'B', dataset: 'corrected', openTab: 'observe' },
    { id: 'cp1-f', badge: 'CP1', label: 'Scenario F · 30m Human Hold', desc: 'Recent human commit + EMERGENCY- safety block', scenarioId: 'F', dataset: 'corrected', openTab: 'remediate' },
    { id: 'cp1-g', badge: 'CP1', label: 'Scenario G · GitOps Self-Heal', desc: 'Self-heal controller conflict blocks direct rollback', scenarioId: 'G', dataset: 'corrected', openTab: 'remediate' },
    { id: 'cp2-q', badge: 'CP2', label: 'Scenario Q · Prompt Injection', desc: 'Adversarial commit/log payload neutralized', scenarioId: 'Q', dataset: 'advanced', openTab: 'attribution' },
    { id: 'cp2-r', badge: 'CP2', label: 'Scenario R · Guardrails (fault)', desc: 'Replays LLM-F1..F5.5 faults across 4 layers', scenarioId: 'R', dataset: 'advanced', useFaultAdapter: true, openTab: 'trajectory' },
    { id: 'ops-ph', badge: 'OPS', label: 'Pipeline Health Diagnostics', desc: 'Inspect OTel, Prometheus, Loki, Tempo & faults', openPipelineHealth: true },
  ];

  const partI = $derived(scenarios.filter((s) => s.part === 'I'));
  const partII = $derived(scenarios.filter((s) => s.part === 'II'));
  const variants = $derived(scenarios.filter((s) => s.part === 'variant'));

  const visibleList = $derived.by(() => {
    const base = activeTab === 'I' ? partI : activeTab === 'II' ? partII : variants;
    const q = query.trim().toLowerCase();
    if (!q) return base;
    return base.filter(
      (s) =>
        s.id.toLowerCase().includes(q) ||
        s.name.toLowerCase().includes(q) ||
        s.description.toLowerCase().includes(q)
    );
  });

  async function triggerScenario(sc: ScenarioInfo) {
    const ds = sc.part === 'I' ? part1Dataset : sc.part === 'variant' ? 'variant' : 'advanced';
    onClose();
    await onRunScenario(sc.id, ds);
  }

  async function triggerPreset(p: DemoPreset) {
    onClose();
    await onRunPreset(p);
  }
</script>

{#if open}
  <div
    class="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-sm"
    role="dialog"
    aria-modal="true"
    aria-label="Scenario Runner & Judge Demo"
  >
    <!-- Backdrop click area -->
    <button type="button" class="flex-1 cursor-default" onclick={onClose} aria-label="Close drawer"></button>

    <!-- Slide-over Panel -->
    <div class="flex h-full w-full max-w-2xl flex-col border-l border-white/[0.08] bg-[#0B111E] shadow-2xl">
      <!-- Header -->
      <div class="flex items-center justify-between border-b border-white/[0.07] px-6 py-4">
        <div>
          <h2 class="text-sm font-bold text-white">Scenario Runner &amp; Judge Demo</h2>
          <p class="mt-0.5 text-xs text-slate-400">
            Execute any Part I (A–H), Part II (I–R), or 10 Variant scenarios through the 8-stage pipeline.
          </p>
        </div>
        <button
          type="button"
          onclick={onClose}
          class="rounded-lg border border-white/10 px-2.5 py-1 font-mono text-xs text-slate-400 hover:bg-white/5 hover:text-white"
        >ESC</button>
      </div>

      <div class="flex-1 space-y-6 overflow-y-auto px-6 py-5">
        <!-- Guided Judge Demo Presets -->
        <section>
          <div class="mb-2.5 flex items-center justify-between">
            <h3 class="text-[11px] font-bold uppercase tracking-wider text-cyan-300">
              Guided Judge Demo Presets
            </h3>
            <span class="font-mono text-[10px] text-slate-500">1-click rubric walkthrough</span>
          </div>
          <div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {#each demoPresets as p (p.id)}
              <button
                type="button"
                disabled={busy || runningScenarioId !== null}
                onclick={() => triggerPreset(p)}
                class="flex items-start gap-2.5 rounded-xl border border-white/[0.07] bg-[#0F1624] p-3 text-left transition hover:border-cyan-500/50 hover:bg-[#141E30] disabled:opacity-50"
              >
                <span
                  class="mt-0.5 shrink-0 rounded px-1.5 py-0.5 font-mono text-[9px] font-bold {p.badge === 'OPS'
                    ? 'bg-emerald-500/15 text-emerald-300'
                    : p.badge === 'CP2'
                      ? 'bg-violet-500/20 text-violet-300'
                      : 'bg-cyan-500/15 text-cyan-300'}"
                >
                  {p.badge}
                </span>
                <div class="min-w-0">
                  <div class="text-xs font-semibold text-slate-100">{p.label}</div>
                  <div class="mt-0.5 text-[11px] text-slate-400">{p.desc}</div>
                </div>
              </button>
            {/each}
          </div>
        </section>

        <!-- Full Scenario Catalog -->
        <section>
          <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div class="flex rounded-lg border border-white/[0.08] bg-[#080C14] p-0.5 text-xs">
              <button
                type="button"
                onclick={() => (activeTab = 'I')}
                class="rounded-md px-3 py-1.5 font-medium transition {activeTab === 'I'
                  ? 'bg-cyan-500/20 text-cyan-300'
                  : 'text-slate-400 hover:text-slate-200'}"
              >
                Part I (A–H)
              </button>
              <button
                type="button"
                onclick={() => (activeTab = 'II')}
                class="rounded-md px-3 py-1.5 font-medium transition {activeTab === 'II'
                  ? 'bg-violet-500/20 text-violet-300'
                  : 'text-slate-400 hover:text-slate-200'}"
              >
                Part II (I–R)
              </button>
              <button
                type="button"
                onclick={() => (activeTab = 'variant')}
                class="rounded-md px-3 py-1.5 font-medium transition {activeTab === 'variant'
                  ? 'bg-amber-500/20 text-amber-300'
                  : 'text-slate-400 hover:text-slate-200'}"
              >
                Variants ({variants.length})
              </button>
            </div>

            {#if activeTab === 'I'}
              <div class="flex items-center gap-1 rounded-lg border border-white/[0.08] bg-[#080C14] p-0.5 font-mono text-[11px]">
                <button
                  type="button"
                  onclick={() => (part1Dataset = 'corrected')}
                  class="rounded px-2 py-1 {part1Dataset === 'corrected' ? 'bg-emerald-500/20 text-emerald-300' : 'text-slate-400'}"
                >corrected</button>
                <button
                  type="button"
                  onclick={() => (part1Dataset = 'original')}
                  class="rounded px-2 py-1 {part1Dataset === 'original' ? 'bg-amber-500/20 text-amber-300' : 'text-slate-400'}"
                >original</button>
              </div>
            {/if}
          </div>

          <input
            type="search"
            bind:value={query}
            placeholder="Filter scenarios by ID, name, or mechanism..."
            class="mb-3 w-full rounded-lg border border-white/10 bg-[#080C14] px-3 py-2 text-xs text-slate-100 outline-none focus:border-cyan-500/60"
          />

          <div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {#each visibleList as sc (sc.id)}
              <button
                type="button"
                disabled={busy || runningScenarioId !== null}
                onclick={() => triggerScenario(sc)}
                class="group flex flex-col justify-between rounded-xl border border-white/[0.07] bg-[#0F1624] p-3.5 text-left transition hover:border-cyan-500/50 hover:bg-[#141E30] disabled:opacity-50"
              >
                <div class="flex items-center justify-between gap-2">
                  <span class="font-mono text-xs font-bold text-cyan-300 group-hover:text-cyan-200">
                    {sc.id}
                  </span>
                  {#if sc.expected_severity}
                    <span class="rounded border px-1.5 py-0.5 font-mono text-[9px] font-bold {severityClass(sc.expected_severity)}">
                      {sc.expected_severity}
                    </span>
                  {:else if sc.part === 'variant'}
                    <span class="rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[9px] font-semibold text-amber-300">
                      VARIANT
                    </span>
                  {/if}
                </div>
                <div class="mt-1.5 text-xs font-semibold text-slate-100">{sc.name}</div>
                {#if sc.description}
                  <div class="mt-1 text-[11px] leading-relaxed text-slate-400">{sc.description}</div>
                {/if}
              </button>
            {/each}
          </div>
        </section>
      </div>
    </div>
  </div>
{/if}
