<script lang="ts">
  import { onMount } from 'svelte';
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
    L1: { label: 'L1', desc: 'Propose plans · Human approves all', cls: 'border-cyan-500/40 bg-cyan-500/15 text-cyan-300' },
    L2: { label: 'L2', desc: 'Bounded auto · Idempotent safe only', cls: 'border-amber-500/40 bg-amber-500/15 text-amber-300' },
    L3: { label: 'L3', desc: 'Autonomous · Code-enforced gates', cls: 'border-violet-500/40 bg-violet-500/15 text-violet-300' },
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

<!-- Invisible backdrop to close dropdowns cleanly without overlapping text -->
{#if openMenu !== 'none'}
  <button
    type="button"
    aria-label="Close menu"
    onclick={() => (openMenu = 'none')}
    class="fixed inset-0 z-40 cursor-default bg-black/25 backdrop-blur-[1px]"
  ></button>
{/if}

<header class="sticky top-0 z-50 h-14 border-b border-white/[0.08] bg-[#0B111E]/95 backdrop-blur-md">
  <div class="flex h-full items-center justify-between gap-3 px-4">
    <!-- Left: Brand + Primary Scenario Runner Button -->
    <div class="flex items-center gap-3.5">
      <div class="flex items-center gap-2.5">
        <div class="flex h-8 w-8 items-center justify-center rounded-lg border border-emerald-500/35 bg-emerald-500/10 text-emerald-400">
          <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M12 2L2 7l10 5 10-5-10-5z" />
            <path d="M2 17l10 5 10-5" />
            <path d="M2 12l10 5 10-5" />
          </svg>
        </div>
        <div class="hidden sm:block leading-tight">
          <div class="text-sm font-bold tracking-tight text-white">CHA-BAGAN OPS AI</div>
          <div class="flex items-center gap-1.5 font-mono text-[10px] text-slate-400">
            <span class="h-1.5 w-1.5 rounded-full {health.healthy ? 'bg-emerald-400' : 'bg-red-500'}"></span>
            <span>{health.healthy ? 'API' : 'OFFLINE'}</span>
            <span class="text-slate-600">·</span>
            <span class="{sseConnected ? 'text-cyan-400' : 'text-slate-500'}">{sseConnected ? 'SSE' : 'POLL'}</span>
          </div>
        </div>
      </div>

      <div class="h-5 w-px bg-white/10 hidden sm:block"></div>

      <button
        type="button"
        onclick={onOpenScenarioDrawer}
        class="flex items-center gap-2 rounded-lg bg-cyan-500 px-3 py-1.5 text-xs font-semibold text-slate-950 shadow-sm shadow-cyan-500/20 transition hover:bg-cyan-400"
      >
        <span>+ Run Scenario</span>
        <kbd class="hidden md:inline rounded bg-slate-950/20 px-1.5 py-0.5 font-mono text-[9px] font-bold">
          Ctrl K
        </kbd>
      </button>
    </div>

    <!-- Right: Compact Status Pills, Autonomy, Kill Switch, Operator Menu -->
    <div class="flex items-center gap-2">
      <!-- Adapters Pill -->
      <div class="relative">
        <button
          type="button"
          onclick={() => toggleMenu('adapters')}
          class="flex items-center gap-1.5 rounded-lg border border-white/[0.08] bg-[#0F1624] px-2.5 py-1.5 font-mono text-[11px] text-slate-300 transition hover:border-white/20 hover:text-white"
        >
          <span class="text-slate-500 hidden md:inline">Adapters</span>
          <span class="text-cyan-300">{adapters.telemetry}</span>
          <span class="text-slate-600">/</span>
          <span class="{adapters.reasoning === 'fault' ? 'text-red-400 font-bold' : adapters.reasoning === 'llm' ? 'text-violet-300 font-semibold' : 'text-sky-300'}">
            {adapters.reasoning === 'llm' && adapters.llm_model ? `llm:${adapters.llm_model}` : adapters.reasoning}
          </span>
        </button>

        {#if openMenu === 'adapters'}
          <div class="absolute right-0 mt-2 w-72 rounded-xl border border-white/15 bg-[#0F1624] p-4 shadow-[0_20px_60px_rgba(0,0,0,0.85)] z-50">
            <div class="mb-3 flex items-center justify-between">
              <span class="text-xs font-semibold text-white">Live Config Adapter Swap</span>
              <span class="font-mono text-[10px] text-slate-500">PUT /config/adapters</span>
            </div>
            <div class="space-y-3 text-xs">
              <div>
                <div class="mb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">Telemetry</div>
                <div class="grid grid-cols-2 gap-1.5">
                  {#each (['fixture', 'live'] as TelemetryAdapter[]) as opt (opt)}
                    <button
                      type="button"
                      disabled={busy}
                      onclick={() => onAdapterChange({ telemetry: opt })}
                      class="rounded-lg border px-2.5 py-1.5 font-mono text-xs transition {adapters.telemetry === opt
                        ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-300'
                        : 'border-white/10 bg-[#080C14] text-slate-400 hover:text-white'}"
                    >{opt}</button>
                  {/each}
                </div>
              </div>
              <div>
                <div class="mb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">Reasoning</div>
                <div class="grid grid-cols-3 gap-1.5">
                  {#each (['rules', 'llm', 'fault'] as ReasoningAdapter[]) as opt (opt)}
                    <button
                      type="button"
                      disabled={busy}
                      onclick={() => onAdapterChange({ reasoning: opt })}
                      class="rounded-lg border px-2 py-1.5 font-mono text-xs transition {adapters.reasoning === opt
                        ? opt === 'fault'
                          ? 'border-red-500/60 bg-red-500/20 text-red-300'
                          : opt === 'llm'
                            ? 'border-violet-500/60 bg-violet-500/20 text-violet-300'
                            : 'border-sky-500/60 bg-sky-500/20 text-sky-300'
                        : 'border-white/10 bg-[#080C14] text-slate-400 hover:text-white'}"
                    >{opt}</button>
                  {/each}
                </div>
                <div class="mt-2 rounded-lg border border-white/[0.07] bg-[#080C14] p-2">
                  <div class="mb-1.5 flex items-center justify-between">
                    <span class="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Local Ollama Model</span>
                    <span class="rounded bg-violet-500/15 px-1.5 py-0.5 font-mono text-[9px] font-bold text-violet-300">
                      {adapters.llm_model || 'gemma4:e4b'}
                    </span>
                  </div>
                  <div class="flex flex-col gap-1">
                    {#each (adapters.supported_local_models?.length ? adapters.supported_local_models : ['gemma4:e4b', 'gemma4:e2b', 'qwen2.5-coder:7b']) as mdl (mdl)}
                      <button
                        type="button"
                        disabled={busy}
                        onclick={() => onAdapterChange({ reasoning: 'llm', llm_model: mdl })}
                        class="flex items-center justify-between rounded-md border px-2 py-1 font-mono text-[11px] transition {adapters.llm_model === mdl && adapters.reasoning === 'llm'
                          ? 'border-violet-500/60 bg-violet-500/20 text-violet-200'
                          : adapters.llm_model === mdl
                            ? 'border-white/15 bg-white/[0.04] text-slate-200'
                            : 'border-transparent text-slate-400 hover:bg-white/[0.04] hover:text-white'}"
                      >
                        <span>{mdl}</span>
                        {#if adapters.llm_model === mdl}
                          <span class="text-[9px] text-violet-300">active</span>
                        {/if}
                      </button>
                    {/each}
                  </div>
                </div>
              </div>
              <div>
                <div class="mb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">Remediation</div>
                <div class="grid grid-cols-2 gap-1.5">
                  {#each (['simulated', 'git_pr'] as RemediationAdapter[]) as opt (opt)}
                    <button
                      type="button"
                      disabled={busy}
                      onclick={() => onAdapterChange({ remediation: opt })}
                      class="rounded-lg border px-2.5 py-1.5 font-mono text-xs transition {adapters.remediation === opt
                        ? 'border-amber-500/60 bg-amber-500/15 text-amber-300'
                        : 'border-white/10 bg-[#080C14] text-slate-400 hover:text-white'}"
                    >{opt}</button>
                  {/each}
                </div>
              </div>
            </div>
          </div>
        {/if}
      </div>

      <!-- Compact Pipeline Health Pill -->
      <button
        type="button"
        onclick={onOpenPipelineHealth}
        class="flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 font-mono text-[11px] transition {pipelineDegraded
          ? 'border-amber-500/40 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20'
          : 'border-white/[0.08] bg-[#0F1624] text-slate-300 hover:border-white/20 hover:text-white'}"
        title="Inspect OTel / Prometheus / Loki / Tempo pipeline health"
      >
        <span class="h-2 w-2 rounded-full {pipelineDegraded ? 'bg-amber-400 animate-pulse' : 'bg-emerald-400'}"></span>
        <span class="hidden lg:inline">{pipelineHealth?.collector_offline ? 'Collector Off' : pipelineDegraded ? 'Degraded' : 'Pipeline'}</span>
      </button>

      <!-- Autonomy Badge -->
      <div class="relative">
        <button
          type="button"
          onclick={() => toggleMenu('autonomy')}
          class="flex items-center gap-1 rounded-lg border px-2.5 py-1.5 font-mono text-[11px] font-bold transition {currentAutonomy.cls}"
          title={currentAutonomy.desc}
        >
          <span>{currentAutonomy.label}</span>
          <span class="text-[9px] opacity-75">▾</span>
        </button>

        {#if openMenu === 'autonomy'}
          <div class="absolute right-0 mt-2 w-64 rounded-xl border border-white/15 bg-[#0F1624] p-2 shadow-[0_20px_60px_rgba(0,0,0,0.85)] z-50">
            <div class="px-2.5 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              Agent Autonomy
            </div>
            {#each (['L0', 'L1', 'L2', 'L3'] as AutonomyLevel[]) as lvl (lvl)}
              <button
                type="button"
                disabled={busy}
                onclick={() => selectAutonomy(lvl)}
                class="mt-0.5 flex w-full flex-col items-start rounded-lg px-2.5 py-2 text-left transition {agentStatus.autonomy === lvl
                  ? 'bg-white/[0.08] text-white'
                  : 'text-slate-300 hover:bg-white/[0.04]'}"
              >
                <span class="font-mono text-xs font-bold">{lvl}</span>
                <span class="text-[11px] text-slate-400">{autonomyMeta[lvl].desc}</span>
              </button>
            {/each}
          </div>
        {/if}
      </div>

      <!-- Sleek Kill Switch Button (triggers 2-step SafetyConfirmModal) -->
      <button
        type="button"
        disabled={busy}
        onclick={onRequestKillSwitch}
        class="flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-bold uppercase tracking-wide transition {agentStatus.kill_switch
          ? 'border-red-400 bg-red-600 text-white shadow-lg shadow-red-600/30 animate-pulse'
          : 'border-red-500/60 bg-red-600/90 text-white hover:bg-red-500'}"
      >
        <svg class="h-3.5 w-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
          <path d="M18.36 6.64a9 9 0 1 1-12.73 0" />
          <line x1="12" y1="2" x2="12" y2="12" />
        </svg>
        <span class="hidden md:inline">{agentStatus.kill_switch ? 'HALTED (L0)' : 'Kill Switch'}</span>
      </button>

      <!-- Operator Avatar Menu (Role + BST Clock + Sign Out) -->
      <div class="relative">
        <button
          type="button"
          onclick={() => toggleMenu('user')}
          class="flex items-center gap-2 rounded-lg border border-white/[0.08] bg-[#0F1624] py-1 pl-1.5 pr-2.5 transition hover:border-white/20"
        >
          <span class="flex h-6 w-6 items-center justify-center rounded-md bg-cyan-500/20 font-mono text-[10px] font-bold text-cyan-300">
            {initials}
          </span>
          <span class="hidden xl:block text-left leading-tight">
            <span class="block text-[11px] font-semibold text-slate-100">{user.display_name}</span>
            <span class="block font-mono text-[9px] text-slate-400">{formatBST(now, true)}</span>
          </span>
        </button>

        {#if openMenu === 'user'}
          <div class="absolute right-0 mt-2 w-64 rounded-xl border border-white/15 bg-[#0F1624] p-3 shadow-[0_20px_60px_rgba(0,0,0,0.85)] z-50 text-xs">
            <div class="border-b border-white/[0.07] pb-2.5">
              <div class="font-semibold text-white">{user.display_name}</div>
              <div class="mt-0.5 font-mono text-[11px] text-cyan-300">{user.role}</div>
              {#if user.team}
                <div class="mt-0.5 font-mono text-[10px] text-slate-500">{user.team}</div>
              {/if}
            </div>
            <div class="border-b border-white/[0.07] py-2.5 font-mono text-[10px] text-slate-400">
              <div class="text-slate-500 uppercase">Bangladesh Standard Time</div>
              <div class="mt-0.5 text-slate-200 tabular-nums">{formatBST(now)}</div>
            </div>
            <div class="mt-2.5 space-y-1.5">
              <button
                type="button"
                disabled={busy}
                onclick={() => {
                  openMenu = 'none';
                  onRequestResetDemo();
                }}
                class="flex w-full items-center justify-center rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-1.5 font-semibold text-amber-300 transition hover:bg-amber-500/20 disabled:opacity-40"
              >
                ↻ Reset Demo State (Seed)
              </button>
              <button
                type="button"
                onclick={() => {
                  openMenu = 'none';
                  onLogout();
                }}
                class="flex w-full items-center justify-center rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-1.5 font-semibold text-red-300 transition hover:bg-red-500/20"
              >
                Sign Out &amp; Switch Role
              </button>
            </div>
          </div>
        {/if}
      </div>
    </div>
  </div>
</header>
