<script lang="ts">
  import { AlertTriangle, RotateCcw, Zap } from 'lucide-svelte';
  import { api } from '../lib/api';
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
  let chaosBusy = $state<string | null>(null);
  let chaosNotice = $state<string | null>(null);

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

  async function runLiveFault(fault: 'connection-pool' | 'canary-fail') {
    chaosBusy = fault;
    chaosNotice = null;
    try {
      await api.triggerLiveMeshChaos(fault);
      chaosNotice = `Injected ${fault} on live target mesh (localhost:9100).`;
    } catch {
      chaosNotice = 'Live target mesh not reachable on localhost:9100.';
    } finally {
      chaosBusy = null;
    }
  }

  async function runLiveHeal() {
    chaosBusy = 'rollback';
    chaosNotice = null;
    try {
      await api.executeLiveMeshRollback();
      chaosNotice = 'Live target mesh rolled back to healthy baseline.';
    } catch {
      chaosNotice = 'Live target mesh not reachable on localhost:9100.';
    } finally {
      chaosBusy = null;
    }
  }
</script>

{#if open}
  <div
    class="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm"
    role="dialog"
    aria-modal="true"
    aria-label="Scenario Runner & Fault Injection"
  >
    <button type="button" class="flex-1 cursor-default" onclick={onClose} aria-label="Close drawer"></button>

    <div class="flex h-full w-full max-w-2xl flex-col border-l border-white/[0.08] bg-[#080C0A] shadow-2xl">
      <div class="flex items-center justify-between border-b border-white/[0.08] bg-[#0A0F0D] px-6 py-4">
        <div>
          <h2 class="font-display text-sm font-bold text-white">Scenario Runner &amp; Demo Controls</h2>
          <p class="mt-0.5 text-xs text-stone-400">
            Run Part I (A–H), Part II (I–R), Variants, or live target fault injection.
          </p>
        </div>
        <button
          type="button"
          onclick={onClose}
          class="rounded-lg border border-white/10 px-2.5 py-1 font-mono text-xs text-stone-300 hover:bg-white/5 hover:text-white"
        >ESC</button>
      </div>

      <div class="flex-1 space-y-6 overflow-y-auto px-6 py-5">
        <!-- Live mesh detection (real telemetry + real Git history) -->
        <section class="rounded-xl border border-sky-400/30 bg-sky-400/[0.06] p-4">
          <h3 class="font-display text-xs font-bold tracking-wider text-sky-300 uppercase">Live Kolapata Pay mesh</h3>
          <p class="mt-1 text-xs text-stone-300">
            Runs the full pipeline on real Prometheus, Loki and Tempo data and the GitOps controller's commit history.
            Switches telemetry to <span class="font-mono">mesh</span>.
          </p>
          <button
            type="button"
            disabled={busy || runningScenarioId !== null}
            onclick={() => onRunScenario('live-mesh')}
            class="mt-3 w-full rounded-xl border border-sky-400/45 bg-sky-400/15 px-3 py-2 text-xs font-bold text-sky-200 transition-colors duration-200 hover:bg-sky-400/25 disabled:opacity-40"
          >
            {runningScenarioId === 'live-mesh' ? 'Analysing live mesh…' : 'Detect from live mesh'}
          </button>
        </section>

        <!-- Guided Judge Demo Presets -->
        <section>
          <div class="mb-2.5 flex items-center justify-between">
            <h3 class="font-display text-xs font-bold tracking-wider text-emerald-300 uppercase">
              Judge Walkthrough Presets
            </h3>
            <span class="font-mono text-[11px] text-stone-400">1-click scenarios</span>
          </div>
          <div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {#each demoPresets as p (p.id)}
              <button
                type="button"
                disabled={busy || runningScenarioId !== null}
                onclick={() => triggerPreset(p)}
                class="surface-card flex items-start gap-2.5 rounded-xl p-3 text-left transition-colors duration-200 hover:border-emerald-400/50 disabled:opacity-50"
              >
                <span
                  class="mt-0.5 shrink-0 rounded-md px-1.5 py-0.5 font-mono text-[10px] font-bold {p.badge === 'OPS'
                    ? 'bg-emerald-400/15 text-emerald-300'
                    : p.badge === 'CP2'
                      ? 'bg-amber-400/15 text-amber-200'
                      : 'bg-sky-400/15 text-sky-200'}"
                >
                  {p.badge}
                </span>
                <div class="min-w-0">
                  <div class="text-xs font-semibold text-stone-100">{p.label}</div>
                  <div class="mt-0.5 text-xs text-stone-400">{p.desc}</div>
                </div>
              </button>
            {/each}
          </div>
        </section>

        <!-- Fault Injection (Demo) — moved off main Command Center -->
        <section class="rounded-xl border border-amber-400/30 bg-amber-400/[0.05] p-4">
          <div class="mb-2 flex items-center justify-between gap-2">
            <h3 class="font-display text-xs font-bold tracking-wider text-amber-200 uppercase">
              Fault Injection (Demo · Live Target)
            </h3>
            <span class="font-mono text-[11px] text-stone-400">localhost:9100</span>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={chaosBusy !== null}
              onclick={() => runLiveFault('connection-pool')}
              class="inline-flex items-center gap-1.5 rounded-xl border border-red-500/45 bg-red-500/15 px-3 py-1.5 text-xs font-semibold text-red-200 hover:bg-red-500/25 disabled:opacity-50"
            >
              <Zap class="h-3.5 w-3.5" /> {chaosBusy === 'connection-pool' ? 'Injecting…' : 'Break Pool (503 UO)'}
            </button>
            <button
              type="button"
              disabled={chaosBusy !== null}
              onclick={() => runLiveFault('canary-fail')}
              class="inline-flex items-center gap-1.5 rounded-xl border border-amber-400/45 bg-amber-400/15 px-3 py-1.5 text-xs font-semibold text-amber-200 hover:bg-amber-400/25 disabled:opacity-50"
            >
              <AlertTriangle class="h-3.5 w-3.5" /> {chaosBusy === 'canary-fail' ? 'Injecting…' : 'Break Canary'}
            </button>
            <button
              type="button"
              disabled={chaosBusy !== null}
              onclick={runLiveHeal}
              class="inline-flex items-center gap-1.5 rounded-xl border border-emerald-400/50 bg-emerald-400/15 px-3 py-1.5 text-xs font-bold text-emerald-200 hover:bg-emerald-400/25 disabled:opacity-50"
            >
              <RotateCcw class="h-3.5 w-3.5" /> {chaosBusy === 'rollback' ? 'Healing…' : 'Live Rollback (Heal)'}
            </button>
          </div>
          {#if chaosNotice}
            <p class="mt-2 font-mono text-[11px] text-stone-300" role="status">{chaosNotice}</p>
          {/if}
        </section>

        <!-- Full Scenario Catalog -->
        <section>
          <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div class="flex rounded-xl border border-white/[0.08] bg-[#060908] p-0.5 text-xs">
              <button
                type="button"
                onclick={() => (activeTab = 'I')}
                class="rounded-lg px-3 py-1.5 font-medium transition-colors duration-200 {activeTab === 'I'
                  ? 'bg-emerald-400/15 text-emerald-200'
                  : 'text-stone-400 hover:text-stone-200'}"
              >
                Part I (A–H)
              </button>
              <button
                type="button"
                onclick={() => (activeTab = 'II')}
                class="rounded-lg px-3 py-1.5 font-medium transition-colors duration-200 {activeTab === 'II'
                  ? 'bg-sky-400/15 text-sky-200'
                  : 'text-stone-400 hover:text-stone-200'}"
              >
                Part II (I–R)
              </button>
              <button
                type="button"
                onclick={() => (activeTab = 'variant')}
                class="rounded-lg px-3 py-1.5 font-medium transition-colors duration-200 {activeTab === 'variant'
                  ? 'bg-amber-400/15 text-amber-200'
                  : 'text-stone-400 hover:text-stone-200'}"
              >
                Variants ({variants.length})
              </button>
            </div>

            {#if activeTab === 'I'}
              <div class="flex items-center gap-1 rounded-xl border border-white/[0.08] bg-[#060908] p-0.5 font-mono text-[11px]">
                <button
                  type="button"
                  onclick={() => (part1Dataset = 'corrected')}
                  class="rounded-lg px-2 py-1 {part1Dataset === 'corrected' ? 'bg-emerald-400/20 text-emerald-200' : 'text-stone-400'}"
                >corrected</button>
                <button
                  type="button"
                  onclick={() => (part1Dataset = 'original')}
                  class="rounded-lg px-2 py-1 {part1Dataset === 'original' ? 'bg-amber-400/20 text-amber-200' : 'text-stone-400'}"
                >original</button>
              </div>
            {/if}
          </div>

          <input
            type="search"
            bind:value={query}
            placeholder="Filter scenarios by ID, name, or mechanism..."
            aria-label="Filter scenarios"
            class="mb-3 w-full rounded-xl border border-white/10 bg-[#060908] px-3 py-2 text-xs text-stone-100 outline-none placeholder:text-stone-400 focus:border-emerald-400/60"
          />

          <div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {#each visibleList as sc (sc.id)}
              <button
                type="button"
                disabled={busy || runningScenarioId !== null}
                onclick={() => triggerScenario(sc)}
                class="surface-card group flex flex-col justify-between rounded-xl p-3.5 text-left transition-colors duration-200 hover:border-emerald-400/50 disabled:opacity-50"
              >
                <div class="flex items-center justify-between gap-2">
                  <span class="font-mono text-xs font-bold text-emerald-300 group-hover:text-emerald-200">
                    {sc.id}
                  </span>
                  {#if sc.expected_severity}
                    <span class="rounded-md border px-1.5 py-0.5 font-mono text-[10px] font-bold {severityClass(sc.expected_severity)}">
                      {sc.expected_severity}
                    </span>
                  {:else if sc.part === 'variant'}
                    <span class="rounded-md border border-amber-400/35 bg-amber-400/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-200">
                      VARIANT
                    </span>
                  {/if}
                </div>
                <div class="mt-1.5 text-xs font-semibold text-stone-100">{sc.name}</div>
                {#if sc.description}
                  <div class="mt-1 text-xs leading-relaxed text-stone-400">{sc.description}</div>
                {/if}
              </button>
            {/each}
          </div>
        </section>
      </div>
    </div>
  </div>
{/if}
