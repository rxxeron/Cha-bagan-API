<script lang="ts">
  import type { AdapterConfig, AgentStatus, AutonomyLevel } from '../../lib/types';

  interface Props {
    adapters: AdapterConfig;
    agentStatus: AgentStatus;
    busy: boolean;
    onAdapterChange: (next: Partial<AdapterConfig>) => void | Promise<void>;
    onAutonomyChange: (level: AutonomyLevel) => void | Promise<void>;
    onRequestKillSwitch: () => void;
    onRequestResetDemo: () => void;
  }

  let { adapters, agentStatus, busy, onAdapterChange, onAutonomyChange, onRequestKillSwitch, onRequestResetDemo }: Props = $props();

  const groups: {
    key: 'telemetry' | 'reasoning' | 'remediation';
    title: string;
    help: string;
    options: { value: string; label: string; note: string }[];
  }[] = [
    {
      key: 'telemetry',
      title: 'Telemetry source',
      help: 'Where metrics, logs, traces and change history come from.',
      options: [
        { value: 'fixture', label: 'Recorded scenarios', note: "The brief's fixture files (A–R). Works offline." },
        { value: 'live', label: 'Observability stack', note: 'Prometheus, Loki and Tempo, with fixture fallback.' },
        { value: 'mesh', label: 'Live Kolapata mesh', note: 'Real mesh telemetry and Git history only. No fallback.' },
      ],
    },
    {
      key: 'reasoning',
      title: 'Reasoning',
      help: 'Who proposes attributions and plans. Guardrails check every answer either way.',
      options: [
        { value: 'rules', label: 'Deterministic rules', note: 'Instant and repeatable.' },
        { value: 'llm', label: 'Local LLM', note: 'Ollama model; falls back to rules if it fails.' },
        { value: 'fault', label: 'Fault replay', note: 'Scenario R: replays bad model outputs to prove the guardrails.' },
      ],
    },
    {
      key: 'remediation',
      title: 'Remediation',
      help: 'How an approved fix is carried out.',
      options: [
        { value: 'simulated', label: 'Simulated cluster', note: 'No external changes.' },
        { value: 'git_pr', label: 'Offline PR artifact', note: 'Builds the PR and diff without contacting GitHub.' },
        { value: 'gitops', label: 'Real GitHub PR', note: 'Opens a PR on the config repo; a human merges it.' },
      ],
    },
  ];

  const levels: { id: AutonomyLevel; label: string; note: string }[] = [
    { id: 'L0', label: 'L0 Observe', note: 'Read and explain only.' },
    { id: 'L1', label: 'L1 Suggest', note: 'Proposes; a human confirms each step.' },
    { id: 'L2', label: 'L2 Act with approval', note: 'Executes after a named human approves.' },
    { id: 'L3', label: 'L3 Act within guardrails', note: 'Runs idempotent, reversible, allowlisted actions.' },
  ];
</script>

<div class="mx-auto w-full max-w-4xl space-y-5 px-4 py-6 lg:px-8">
  <header>
    <h1 class="font-display text-xl font-bold text-stone-100">Settings</h1>
    <p class="text-sm text-stone-400">Swap adapters by configuration, set the agent's autonomy, or stop it. Changes apply immediately and are audited.</p>
  </header>

  {#each groups as g (g.key)}
    <fieldset class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-4">
      <legend class="px-1 text-sm font-semibold text-stone-100">{g.title}</legend>
      <p class="mb-3 text-xs text-stone-400">{g.help}</p>
      <div class="grid grid-cols-1 gap-2 sm:grid-cols-3">
        {#each g.options as o (o.value)}
          {@const on = adapters[g.key] === o.value}
          <button type="button" disabled={busy} aria-pressed={on}
            onclick={() => onAdapterChange({ [g.key]: o.value } as Partial<AdapterConfig>)}
            class="rounded-lg border px-3 py-2 text-left transition-colors disabled:opacity-50 {on ? 'border-emerald-400/60 bg-emerald-400/10' : 'border-white/10 hover:bg-white/[0.04]'}">
            <span class="block text-xs font-semibold {on ? 'text-emerald-200' : 'text-stone-200'}">{o.label}</span>
            <span class="block text-[11px] text-stone-400">{o.note}</span>
          </button>
        {/each}
      </div>
      {#if g.key === 'reasoning' && adapters.reasoning === 'llm' && adapters.llm_model}
        <p class="mt-2 text-[11px] text-stone-400">Model: <span class="font-mono text-amber-200">{adapters.llm_model}</span></p>
      {/if}
    </fieldset>
  {/each}

  <fieldset class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-4">
    <legend class="px-1 text-sm font-semibold text-stone-100">Agent autonomy</legend>
    <div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
      {#each levels as l (l.id)}
        {@const on = agentStatus.autonomy === l.id}
        <button type="button" disabled={busy || agentStatus.kill_switch} aria-pressed={on} onclick={() => onAutonomyChange(l.id)}
          class="rounded-lg border px-3 py-2 text-left disabled:opacity-50 {on ? 'border-emerald-400/60 bg-emerald-400/10' : 'border-white/10 hover:bg-white/[0.04]'}">
          <span class="block text-xs font-semibold {on ? 'text-emerald-200' : 'text-stone-200'}">{l.label}</span>
          <span class="block text-[11px] text-stone-400">{l.note}</span>
        </button>
      {/each}
    </div>
  </fieldset>

  <section class="grid grid-cols-1 gap-3 sm:grid-cols-2">
    <div class="rounded-xl border border-red-400/30 bg-red-400/[0.05] p-4">
      <h2 class="text-sm font-semibold text-red-200">Kill switch</h2>
      <p class="mb-3 text-xs text-stone-400">
        {agentStatus.kill_switch ? 'Active: every incident is held at L0.' : 'Drops every incident to L0 (observe only) within one step.'}
      </p>
      <button type="button" onclick={onRequestKillSwitch} disabled={busy}
        class="rounded-lg border border-red-400/50 bg-red-500/20 px-3 py-1.5 text-xs font-bold text-red-100 hover:bg-red-500/30 disabled:opacity-40">
        {agentStatus.kill_switch ? 'Release kill switch…' : 'Activate kill switch…'}
      </button>
    </div>
    <div class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-4">
      <h2 class="text-sm font-semibold text-stone-100">Demo data</h2>
      <p class="mb-3 text-xs text-stone-400">Wipes stored incidents and audit history in this demo database. Asks for confirmation.</p>
      <button type="button" onclick={onRequestResetDemo} disabled={busy}
        class="rounded-lg border border-white/15 px-3 py-1.5 text-xs font-semibold text-stone-200 hover:bg-white/5 disabled:opacity-40">
        Reset demo state…
      </button>
    </div>
  </section>
</div>
