<script lang="ts">
  import { onMount } from 'svelte';
  import { LogOut, Power, RotateCcw } from 'lucide-svelte';
  import type {
    AdapterConfig,
    AgentStatus,
    AuthUser,
    AutonomyLevel,
    HealthStatus,
    PipelineHealth,
    ReasoningAdapter,
    RemediationAdapter,
    TelemetryAdapter,
  } from '../lib/types';
  import { formatBST } from '../lib/format';

  interface Props {
    user: AuthUser;
    activeView: 'command' | 'incidents';
    onViewChange: (view: 'command' | 'incidents') => void;
    onLogout: () => Promise<void>;
    agentStatus: AgentStatus;
    onAutonomyChange: (level: AutonomyLevel) => Promise<void>;
    onRequestKillSwitch: () => void;
    adapters: AdapterConfig;
    onAdapterChange: (next: Partial<AdapterConfig>) => Promise<void>;
    health: HealthStatus;
    pipelineHealth: PipelineHealth | null;
    onOpenPipelineHealth: () => void;
    onOpenScenarioDrawer: () => void;
    onRequestResetDemo: () => void;
    sseConnected: boolean;
    busy: boolean;
  }

  let {
    user,
    activeView,
    onViewChange,
    onLogout,
    agentStatus,
    onAutonomyChange,
    onRequestKillSwitch,
    adapters,
    onAdapterChange,
    health,
    pipelineHealth,
    onOpenPipelineHealth,
    onOpenScenarioDrawer,
    onRequestResetDemo,
    sseConnected,
    busy,
  }: Props = $props();

  let now = $state(new Date());
  let openMenu = $state<'none' | 'adapters' | 'autonomy' | 'user'>('none');

  onMount(() => {
    const id = setInterval(() => (now = new Date()), 1000);
    return () => clearInterval(id);
  });

  const autonomyMeta: Record<AutonomyLevel, { label: string; desc: string; cls: string }> = {
    L0: { label: 'L0', desc: 'Observe only · Zero auto actions', cls: 'border-red-500/40 bg-red-500/15 text-red-300' },
    L1: { label: 'L1', desc: 'Propose plans · Human approves all', cls: 'border-emerald-400/35 bg-emerald-400/10 text-emerald-300' },
    L2: { label: 'L2', desc: 'Bounded auto · Idempotent safe only', cls: 'border-amber-400/40 bg-amber-400/15 text-amber-300' },
    L3: { label: 'L3', desc: 'Autonomous · Code-enforced gates', cls: 'border-sky-400/40 bg-sky-400/15 text-sky-300' },
  };

  const currentAutonomy = $derived(autonomyMeta[agentStatus.autonomy] ?? autonomyMeta.L1);
  const initials = $derived(
    (user.display_name || user.actor_id || 'OP')
      .split(/[\s-]+/)
      .map((s) => s[0])
      .join('')
      .slice(0, 2)
      .toUpperCase()
  );

  const pipelineDegraded = $derived(
    Boolean(pipelineHealth?.degraded_mode || pipelineHealth?.collector_offline)
  );

  function toggleMenu(name: 'adapters' | 'autonomy' | 'user') {
    openMenu = openMenu === name ? 'none' : name;
  }

  async function selectAutonomy(lvl: AutonomyLevel) {
    openMenu = 'none';
    await onAutonomyChange(lvl);
  }
</script>

{#if openMenu !== 'none'}
  <button
    type="button"
    aria-label="Close menu"
    onclick={() => (openMenu = 'none')}
    class="fixed inset-0 z-40 cursor-default bg-black/35 backdrop-blur-[1px]"
  ></button>
{/if}

<header class="sticky top-0 z-50 h-14 border-b border-white/[0.075] bg-[#080C0A]/90 backdrop-blur-xl">
  <div class="flex h-full items-center justify-between gap-3 px-4">
    <!-- Left: Brand + Scenario Command Button -->
    <div class="flex items-center gap-3.5">
      <div class="flex items-center gap-2.5">
        <div class="flex h-8 w-8 items-center justify-center rounded-xl border border-emerald-400/35 bg-emerald-500/10 text-emerald-300 shadow-[0_0_20px_-6px_rgba(52,211,153,0.45)]">
          <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M12 3c4 4 6 7 6 10a6 6 0 1 1-12 0c0-3 2-6 6-10z" />
            <path d="M12 9v8" stroke-opacity="0.7" />
          </svg>
        </div>
        <div class="hidden sm:block leading-tight">
          <div class="flex items-center gap-2">
            <span class="font-display text-sm font-bold tracking-tight text-white">CHA-BAGAN</span>
            <span class="font-editorial text-sm italic text-emerald-300">Ops AI</span>
          </div>
          <div class="flex items-center gap-1.5 font-mono text-[10px] text-stone-400">
            <span class="h-1.5 w-1.5 rounded-full {health.healthy ? 'bg-emerald-400' : 'bg-red-500'}"></span>
            <span>{health.healthy ? 'API' : 'OFFLINE'}</span>
            <span class="text-stone-700">·</span>
            <span class="{sseConnected ? 'text-emerald-300' : 'text-stone-500'}">{sseConnected ? 'SSE' : 'POLL'}</span>
          </div>
        </div>
      </div>

      <div class="hidden h-5 w-px bg-white/10 sm:block"></div>

      <!-- Centralized Command Center vs Incident Workspace Switcher -->
      <div class="flex shrink-0 items-center rounded-xl border border-white/[0.08] bg-[#0D1310] p-0.5 font-display text-[11px]">
        <button
          type="button"
          onclick={() => onViewChange('command')}
          class="rounded-lg px-2 py-1 font-semibold transition {activeView === 'command'
            ? 'bg-emerald-400/20 text-emerald-300'
            : 'text-stone-400 hover:text-white'}"
        >
          Command
        </button>
        <button
          type="button"
          onclick={() => onViewChange('incidents')}
          class="rounded-lg px-2 py-1 font-semibold transition {activeView === 'incidents'
            ? 'bg-emerald-400/20 text-emerald-300'
            : 'text-stone-400 hover:text-white'}"
        >
          Incidents
        </button>
      </div>

      <button
        type="button"
        onclick={onOpenScenarioDrawer}
        class="flex items-center gap-2 rounded-xl bg-emerald-400 px-3.5 py-1.5 font-display text-xs font-bold text-stone-950 shadow-[0_6px_22px_-6px_rgba(52,211,153,0.5)] transition hover:bg-emerald-300"
      >
        <span>+ Run Scenario</span>
        <kbd class="hidden rounded-md bg-stone-950/15 px-1.5 py-0.5 font-mono text-[9px] font-bold md:inline">
          Ctrl K
        </kbd>
      </button>
    </div>

    <!-- Right: Adapters, Pipeline, Autonomy, Kill Switch, Operator Menu -->
    <div class="flex items-center gap-2">
      <!-- Adapters Pill -->
      <div class="relative">
        <button
          type="button"
          onclick={() => toggleMenu('adapters')}
          class="flex items-center gap-1.5 rounded-xl border border-white/[0.08] bg-[#0D1310] px-2.5 py-1.5 font-mono text-[11px] text-stone-300 transition hover:border-white/20 hover:text-white"
        >
          <span class="hidden text-stone-500 md:inline">Adapters</span>
          <span class="text-emerald-300">{adapters.telemetry}</span>
          <span class="text-stone-700">/</span>
          <span class="{adapters.reasoning === 'fault' ? 'font-bold text-red-400' : adapters.reasoning === 'llm' ? 'font-semibold text-amber-300' : 'text-sky-300'}">
            {adapters.reasoning === 'llm' && adapters.llm_model ? `llm:${adapters.llm_model}` : adapters.reasoning}
          </span>
        </button>

        {#if openMenu === 'adapters'}
          <div class="surface-card absolute right-0 z-50 mt-2 w-76 rounded-2xl p-4 shadow-[0_24px_60px_rgba(0,0,0,0.85)]">
            <div class="mb-3 flex items-center justify-between" title="PUT /config/adapters">
              <span class="font-display text-xs font-semibold text-white">Live Config Adapter Swap</span>
              <span class="font-mono text-[11px] text-stone-400">Live swap</span>
            </div>
            <div class="space-y-3 text-xs">
              <div>
                <div class="mb-1 text-[10px] font-semibold tracking-wider text-stone-400 uppercase">Telemetry</div>
                <div class="grid grid-cols-2 gap-1.5">
                  {#each (['fixture', 'live', 'mesh'] as TelemetryAdapter[]) as opt (opt)}
                    <button
                      type="button"
                      disabled={busy}
                      onclick={() => onAdapterChange({ telemetry: opt })}
                      class="rounded-xl border px-2.5 py-1.5 font-mono text-xs transition {adapters.telemetry === opt
                        ? 'border-emerald-400/60 bg-emerald-500/15 text-emerald-300'
                        : 'border-white/10 bg-[#060908] text-stone-400 hover:text-white'}"
                    >{opt}</button>
                  {/each}
                </div>
              </div>
              <div>
                <div class="mb-1 text-[10px] font-semibold tracking-wider text-stone-400 uppercase">Reasoning</div>
                <div class="grid grid-cols-3 gap-1.5">
                  {#each (['rules', 'llm', 'fault'] as ReasoningAdapter[]) as opt (opt)}
                    <button
                      type="button"
                      disabled={busy}
                      onclick={() => onAdapterChange({ reasoning: opt })}
                      class="rounded-xl border px-2 py-1.5 font-mono text-xs transition {adapters.reasoning === opt
                        ? opt === 'fault'
                          ? 'border-red-500/60 bg-red-500/20 text-red-300'
                          : opt === 'llm'
                            ? 'border-amber-400/60 bg-amber-400/15 text-amber-200'
                            : 'border-sky-500/60 bg-sky-500/20 text-sky-300'
                        : 'border-white/10 bg-[#060908] text-stone-400 hover:text-white'}"
                    >{opt}</button>
                  {/each}
                </div>
                <div class="surface-inset mt-2 rounded-xl p-2">
                  <div class="mb-1.5 flex items-center justify-between">
                    <span class="text-[10px] font-semibold tracking-wider text-stone-400 uppercase">Local Ollama Model</span>
                    <span class="rounded bg-amber-400/15 px-1.5 py-0.5 font-mono text-[9px] font-bold text-amber-200">
                      {adapters.llm_model || 'gemma4:e4b'}
                    </span>
                  </div>
                  <div class="flex flex-col gap-1">
                    {#each Array.from(new Set(adapters.supported_local_models?.length ? adapters.supported_local_models : ['chabagan-ops:4b', 'gemma4:e4b', 'gemma4:e2b', 'qwen2.5-coder:7b'])) as mdl (mdl)}
                      <button
                        type="button"
                        disabled={busy}
                        onclick={() => onAdapterChange({ reasoning: 'llm', llm_model: mdl })}
                        class="flex items-center justify-between rounded-lg border px-2 py-1 font-mono text-[11px] transition {adapters.llm_model === mdl && adapters.reasoning === 'llm'
                          ? 'border-amber-400/55 bg-amber-400/15 text-amber-200'
                          : adapters.llm_model === mdl
                            ? 'border-white/15 bg-white/[0.04] text-stone-200'
                            : 'border-transparent text-stone-400 hover:bg-white/[0.04] hover:text-white'}"
                      >
                        <span>{mdl}</span>
                        {#if adapters.llm_model === mdl}
                          <span class="text-[9px] text-amber-300">active</span>
                        {/if}
                      </button>
                    {/each}
                  </div>
                </div>
              </div>
              <div>
                <div class="mb-1 text-[10px] font-semibold tracking-wider text-stone-400 uppercase">Remediation</div>
                <div class="grid grid-cols-2 gap-1.5">
                  {#each (['simulated', 'git_pr', 'gitops'] as RemediationAdapter[]) as opt (opt)}
                    <button
                      type="button"
                      disabled={busy}
                      onclick={() => onAdapterChange({ remediation: opt })}
                      class="rounded-xl border px-2.5 py-1.5 font-mono text-xs transition {adapters.remediation === opt
                        ? 'border-amber-400/60 bg-amber-400/15 text-amber-300'
                        : 'border-white/10 bg-[#060908] text-stone-400 hover:text-white'}"
                    >{opt}</button>
                  {/each}
                </div>
              </div>
            </div>
          </div>
        {/if}
      </div>

      <!-- Pipeline Health Pill -->
      <button
        type="button"
        onclick={onOpenPipelineHealth}
        class="flex items-center gap-1.5 rounded-xl border px-2.5 py-1.5 font-mono text-[11px] transition {pipelineDegraded
          ? 'border-amber-500/40 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20'
          : 'border-white/[0.08] bg-[#0D1310] text-stone-300 hover:border-white/20 hover:text-white'}"
        title="Inspect OTel / Prometheus / Loki / Tempo pipeline health"
      >
        <span class="h-2 w-2 rounded-full {pipelineDegraded ? 'animate-pulse bg-amber-400' : 'bg-emerald-400'}"></span>
        <span class="hidden lg:inline">{pipelineHealth?.collector_offline ? 'Collector Off' : pipelineDegraded ? 'Degraded' : 'Pipeline'}</span>
      </button>

      <!-- Autonomy Badge -->
      <div class="relative">
        <button
          type="button"
          onclick={() => toggleMenu('autonomy')}
          class="flex items-center gap-1 rounded-xl border px-2.5 py-1.5 font-mono text-[11px] font-bold transition {currentAutonomy.cls}"
          title={currentAutonomy.desc}
        >
          <span>{currentAutonomy.label}</span>
          <span class="text-[9px] opacity-75">▾</span>
        </button>

        {#if openMenu === 'autonomy'}
          <div class="surface-card absolute right-0 z-50 mt-2 w-64 rounded-2xl p-2 shadow-[0_24px_60px_rgba(0,0,0,0.85)]">
            <div class="px-2.5 py-1.5 font-mono text-[10px] font-semibold tracking-wider text-stone-400 uppercase">
              Agent Autonomy
            </div>
            {#each (['L0', 'L1', 'L2', 'L3'] as AutonomyLevel[]) as lvl (lvl)}
              <button
                type="button"
                disabled={busy}
                onclick={() => selectAutonomy(lvl)}
                class="mt-0.5 flex w-full flex-col items-start rounded-xl px-2.5 py-2 text-left transition {agentStatus.autonomy === lvl
                  ? 'bg-white/[0.08] text-white'
                  : 'text-stone-300 hover:bg-white/[0.04]'}"
              >
                <span class="font-mono text-xs font-bold">{lvl}</span>
                <span class="text-[11px] text-stone-400">{autonomyMeta[lvl].desc}</span>
              </button>
            {/each}
          </div>
        {/if}
      </div>

      <!-- Kill Switch -->
      <button
        type="button"
        disabled={busy}
        onclick={onRequestKillSwitch}
        class="flex items-center gap-1.5 rounded-xl border px-3 py-1.5 font-display text-xs font-bold tracking-wide uppercase transition {agentStatus.kill_switch
          ? 'animate-pulse border-red-400 bg-red-600 text-white shadow-lg shadow-red-600/30'
          : 'border-red-500/50 bg-red-600/90 text-white hover:bg-red-500'}"
      >
        <Power class="h-3.5 w-3.5" />
        <span class="hidden md:inline">{agentStatus.kill_switch ? 'HALTED (L0)' : 'Kill Switch'}</span>
      </button>

      <!-- Operator Avatar Menu -->
      <div class="relative">
        <button
          type="button"
          onclick={() => toggleMenu('user')}
          class="flex items-center gap-2 rounded-xl border border-white/[0.08] bg-[#0D1310] py-1 pr-2.5 pl-1.5 transition hover:border-white/20"
        >
          <span class="flex h-6 w-6 items-center justify-center rounded-lg bg-emerald-400/20 font-mono text-[10px] font-bold text-emerald-300">
            {initials}
          </span>
          <span class="hidden text-left leading-tight xl:block">
            <span class="block text-[11px] font-semibold text-stone-100">{user.display_name}</span>
            <span class="block font-mono text-[9px] text-stone-400">{formatBST(now, true)}</span>
          </span>
        </button>

        {#if openMenu === 'user'}
          <div class="surface-card absolute right-0 z-50 mt-2 w-64 rounded-2xl p-3 text-xs shadow-[0_24px_60px_rgba(0,0,0,0.85)]">
            <div class="border-b border-white/[0.07] pb-2.5">
              <div class="font-semibold text-white">{user.display_name}</div>
              <div class="mt-0.5 font-mono text-[11px] text-emerald-300">{user.role}</div>
              {#if user.team}
                <div class="mt-0.5 font-mono text-[10px] text-stone-500">{user.team}</div>
              {/if}
            </div>
            <div class="border-b border-white/[0.07] py-2.5 font-mono text-[10px] text-stone-400">
              <div class="text-stone-500 uppercase">Bangladesh Standard Time</div>
              <div class="mt-0.5 tabular-nums text-stone-200">{formatBST(now)}</div>
            </div>
            <div class="mt-2.5 space-y-1.5">
              <button
                type="button"
                disabled={busy}
                onclick={() => {
                  openMenu = 'none';
                  onRequestResetDemo();
                }}
                class="flex w-full items-center justify-center gap-1.5 rounded-xl border border-amber-400/35 bg-amber-400/10 px-3 py-1.5 font-semibold text-amber-200 transition-colors duration-200 hover:bg-amber-400/20 disabled:opacity-40"
              >
                <RotateCcw class="h-3.5 w-3.5" /> Reset Demo State
              </button>
              <button
                type="button"
                onclick={() => {
                  openMenu = 'none';
                  onLogout();
                }}
                class="flex w-full items-center justify-center gap-1.5 rounded-xl border border-red-500/35 bg-red-500/10 px-3 py-1.5 font-semibold text-red-200 transition-colors duration-200 hover:bg-red-500/20"
              >
                <LogOut class="h-3.5 w-3.5" /> Sign Out &amp; Switch Role
              </button>
            </div>
          </div>
        {/if}
      </div>
    </div>
  </div>
</header>
