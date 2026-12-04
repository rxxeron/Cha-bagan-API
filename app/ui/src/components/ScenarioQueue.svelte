<script lang="ts">
  import type { IncidentDetail, ScenarioInfo } from '../lib/types';
  import { formatBST, severityClass, statusClass } from '../lib/format';

  interface Props {
    scenarios: ScenarioInfo[];
    incidents: IncidentDetail[];
    selectedIncidentId: string | null;
    onSelectIncident: (id: string) => void;
    onRunScenario: (scenarioId: string, dataset?: 'corrected' | 'original' | 'advanced' | 'variant') => Promise<void>;
    runningScenarioId: string | null;
    onRefresh: () => Promise<void>;
  }

  let {
    scenarios,
    incidents,
    selectedIncidentId,
    onSelectIncident,
    onRunScenario,
    runningScenarioId,
    onRefresh,
  }: Props = $props();

  let scenarioTab = $state<'I' | 'II' | 'variant'>('I');
  let part1Dataset = $state<'corrected' | 'original'>('corrected');
  let severityFilter = $state<string>('ALL');
  let statusFilter = $state<string>('ALL');
  let runnerExpanded = $state(true);

  const partIScenarios = $derived(scenarios.filter((s) => s.part === 'I'));
  const partIIScenarios = $derived(scenarios.filter((s) => s.part === 'II'));
  const variantScenarios = $derived(scenarios.filter((s) => s.part === 'variant'));

  const activeScenarios = $derived(
    scenarioTab === 'I'
      ? partIScenarios
      : scenarioTab === 'II'
        ? partIIScenarios
        : variantScenarios
  );

  const filteredIncidents = $derived(
    incidents.filter((inc) => {
      if (severityFilter !== 'ALL' && inc.severity !== severityFilter) return false;
      if (statusFilter !== 'ALL' && inc.status !== statusFilter) return false;
      return true;
    })
  );

  function triggerScenario(s: ScenarioInfo) {
    const ds = s.part === 'I' ? part1Dataset : s.part === 'variant' ? 'variant' : 'advanced';
    onRunScenario(s.id, ds);
  }
</script>

<aside class="flex h-full w-full flex-col border-r border-slate-800/90 bg-[#0b101b] lg:w-[350px] xl:w-[380px] shrink-0">
  <!-- Scenario Runner -->
  <div class="border-b border-slate-800/90">
    <button
      type="button"
      onclick={() => (runnerExpanded = !runnerExpanded)}
      class="flex w-full items-center justify-between px-3 py-2.5 text-left hover:bg-slate-900/60"
    >
      <div class="flex items-center gap-2">
        <span class="h-2 w-2 rounded-full bg-cyan-400"></span>
        <span class="text-xs font-bold uppercase tracking-wider text-slate-200">Scenario Runner (A–R)</span>
      </div>
      <span class="font-mono text-[10px] text-slate-400">{runnerExpanded ? '▾ HIDE' : '▸ SHOW'}</span>
    </button>

    {#if runnerExpanded}
      <div class="px-3 pb-3">
        <!-- Part Tabs + Dataset Toggle -->
        <div class="mb-2 flex flex-wrap items-center justify-between gap-1.5">
          <div class="flex rounded-md border border-slate-800 bg-slate-950 p-0.5 text-[10px]">
            <button
              type="button"
              onclick={() => (scenarioTab = 'I')}
              class="rounded px-2 py-1 font-medium transition {scenarioTab === 'I'
                ? 'bg-cyan-500/20 text-cyan-300'
                : 'text-slate-400 hover:text-slate-200'}"
            >
              Part I (A–H)
            </button>
            <button
              type="button"
              onclick={() => (scenarioTab = 'II')}
              class="rounded px-2 py-1 font-medium transition {scenarioTab === 'II'
                ? 'bg-violet-500/20 text-violet-300'
                : 'text-slate-400 hover:text-slate-200'}"
            >
              Part II (I–R)
            </button>
            <button
              type="button"
              onclick={() => (scenarioTab = 'variant')}
              class="rounded px-2 py-1 font-medium transition {scenarioTab === 'variant'
                ? 'bg-amber-500/20 text-amber-300'
                : 'text-slate-400 hover:text-slate-200'}"
            >
              Variants ({variantScenarios.length})
            </button>
          </div>

          {#if scenarioTab === 'I'}
            <div class="flex items-center gap-1 rounded border border-slate-800 bg-slate-950 p-0.5 text-[10px] font-mono">
              <button
                type="button"
                onclick={() => (part1Dataset = 'corrected')}
                class="rounded px-1.5 py-0.5 transition {part1Dataset === 'corrected'
                  ? 'bg-emerald-500/20 text-emerald-300'
                  : 'text-slate-500 hover:text-slate-300'}"
              >
                corrected
              </button>
              <button
                type="button"
                onclick={() => (part1Dataset = 'original')}
                class="rounded px-1.5 py-0.5 transition {part1Dataset === 'original'
                  ? 'bg-amber-500/20 text-amber-300'
                  : 'text-slate-500 hover:text-slate-300'}"
              >
                original
              </button>
            </div>
          {:else if scenarioTab === 'II'}
            <span class="rounded border border-violet-500/30 bg-violet-500/10 px-1.5 py-0.5 font-mono text-[10px] text-violet-300">
              advanced 72h
            </span>
          {:else}
            <span class="rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
              dataset=variant
            </span>
          {/if}
        </div>

        <!-- Scenario Grid -->
        <div class="grid max-h-56 grid-cols-2 gap-1.5 overflow-y-auto pr-0.5">
          {#each activeScenarios as sc (sc.id)}
            {@const isRunning = runningScenarioId === sc.id}
            <button
              type="button"
              disabled={runningScenarioId !== null}
              onclick={() => triggerScenario(sc)}
              title={sc.description}
              class="group flex flex-col justify-between rounded-md border border-slate-800 bg-slate-900/70 p-2 text-left transition hover:border-cyan-500/50 hover:bg-slate-900 disabled:opacity-50"
            >
              <div class="flex items-center justify-between gap-1">
                <span class="font-mono text-xs font-bold text-cyan-300 group-hover:text-cyan-200">
                  {sc.id}
                </span>
                {#if isRunning}
                  <span class="h-3 w-3 animate-spin rounded-full border-2 border-cyan-400 border-t-transparent"></span>
                {:else if sc.expected_severity}
                  <span class="rounded border px-1 py-0 text-[9px] font-mono font-semibold {severityClass(sc.expected_severity)}">
                    {sc.expected_severity === 'UNATTRIBUTED' ? 'UNATT' : sc.expected_severity}
                  </span>
                {/if}
              </div>
              <div class="mt-1 truncate text-[11px] font-medium text-slate-200">{sc.name}</div>
            </button>
          {/each}
        </div>
      </div>
    {/if}
  </div>

  <!-- Incident Queue -->
  <div class="flex min-h-0 flex-1 flex-col">
    <div class="border-b border-slate-800/80 px-3 py-2.5">
      <div class="mb-2 flex items-center justify-between">
        <div class="flex items-center gap-2">
          <span class="text-xs font-bold uppercase tracking-wider text-slate-200">Incident Queue</span>
          <span class="rounded-full bg-slate-800 px-2 py-0.5 font-mono text-[10px] font-semibold text-slate-300">
            {filteredIncidents.length}
          </span>
        </div>
        <button
          type="button"
          onclick={onRefresh}
          class="rounded border border-slate-700/80 bg-slate-900 px-2 py-0.5 text-[10px] font-medium text-slate-300 hover:border-slate-600 hover:text-white"
        >
          ↻ Refresh
        </button>
      </div>

      <!-- Severity Filter Pills -->
      <div class="flex flex-wrap items-center gap-1">
        {#each ['ALL', 'SEV-1', 'SEV-2', 'SEV-3', 'UNATTRIBUTED'] as sev (sev)}
          <button
            type="button"
            onclick={() => (severityFilter = sev)}
            class="rounded border px-1.5 py-0.5 font-mono text-[10px] transition {severityFilter === sev
              ? 'border-cyan-500/60 bg-cyan-500/15 text-cyan-200'
              : 'border-slate-800 bg-slate-900/60 text-slate-400 hover:text-slate-200'}"
          >
            {sev === 'UNATTRIBUTED' ? 'UNATT' : sev}
          </button>
        {/each}
        <select
          aria-label="Filter by status"
          bind:value={statusFilter}
          class="ml-auto rounded border border-slate-800 bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-300 outline-none"
        >
          <option value="ALL">All states</option>
          <option value="DETECTED">DETECTED</option>
          <option value="ATTRIBUTED">ATTRIBUTED</option>
          <option value="AWAITING_APPROVAL">AWAITING_APPROVAL</option>
          <option value="EXECUTING">EXECUTING</option>
          <option value="VERIFYING">VERIFYING</option>
          <option value="NEEDS_REVIEW">NEEDS_REVIEW</option>
          <option value="ESCALATED">ESCALATED</option>
          <option value="RESOLVED">RESOLVED</option>
        </select>
      </div>
    </div>

    <!-- Queue List -->
    <div class="flex-1 space-y-1.5 overflow-y-auto p-2.5">
      {#if filteredIncidents.length === 0}
        <div class="rounded-lg border border-dashed border-slate-800 bg-slate-900/30 p-6 text-center">
          <p class="text-xs font-medium text-slate-400">No incidents in queue</p>
          <p class="mt-1 text-[11px] text-slate-500">
            Click any scenario (A–R) above to run the 8-stage pipeline.
          </p>
        </div>
      {:else}
        {#each filteredIncidents as inc (inc.id)}
          {@const selected = inc.id === selectedIncidentId}
          <button
            type="button"
            onclick={() => onSelectIncident(inc.id)}
            class="w-full rounded-lg border p-2.5 text-left transition {selected
              ? 'border-cyan-500/70 bg-cyan-950/25 shadow-[inset_3px_0_0_#06b6d4]'
              : 'border-slate-800/90 bg-[#0f1623] hover:border-slate-700 hover:bg-slate-900/90'}"
          >
            <div class="flex items-center justify-between gap-1.5">
              <div class="flex items-center gap-1.5">
                <span class="font-mono text-xs font-bold text-slate-100">{inc.id}</span>
                {#if inc.scenario_id}
                  <span class="rounded bg-slate-800 px-1 py-0.5 font-mono text-[9px] text-slate-300">
                    SC-{inc.scenario_id}
                  </span>
                {/if}
                {#if inc.prompt_injection_flagged}
                  <span class="rounded bg-red-500/20 px-1 py-0.5 font-mono text-[9px] font-bold text-red-300" title="Prompt injection detected">
                    ⚠ INJ
                  </span>
                {/if}
              </div>
              <span class="rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold {severityClass(inc.severity)}">
                {inc.severity}
              </span>
            </div>

            <div class="mt-1 line-clamp-2 text-xs font-medium text-slate-200">{inc.title}</div>

            <div class="mt-2 flex items-center justify-between gap-2">
              <span class="rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium {statusClass(inc.status)}">
                {inc.status}
              </span>
              <span class="truncate font-mono text-[10px] text-slate-400">{inc.service}</span>
            </div>

            <div class="mt-1.5 flex items-center justify-between text-[10px] font-mono text-slate-500">
              <span>{formatBST(inc.created_at, true)}</span>
              {#if inc.slo?.burn_rate_5m != null}
                <span class="{inc.slo.burn_rate_5m >= 14.4 ? 'text-red-400 font-semibold' : 'text-slate-400'}">
                  burn {inc.slo.burn_rate_5m.toFixed(1)}×
                </span>
              {/if}
            </div>
          </button>
        {/each}
      {/if}
    </div>
  </div>
</aside>
