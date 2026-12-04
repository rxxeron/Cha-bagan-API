<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from '../lib/api';
  import type {
    AdapterConfig,
    AgentStatus,
    AuthUser,
    CalibrationMetrics,
    HealthStatus,
    IncidentDetail,
    PipelineHealth,
    PlatformAlert,
    RevisionRecord,
    ServiceInfo,
    SloConfig,
  } from '../lib/types';
  import { formatBST, severityClass } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';
  import ServiceMeshMap from './ServiceMeshMap.svelte';

  export type PanelKey = 'services' | 'errors' | 'ai' | 'alerts';

  interface Props {
    user: AuthUser;
    activePanel: PanelKey;
    selectedServiceSlug?: string | null;
    onPanelChange: (panel: PanelKey) => void;
    onSelectServiceSlug?: (service: string | null) => void;
    services: ServiceInfo[];
    incidents: IncidentDetail[];
    slos: SloConfig[];
    alerts: PlatformAlert[];
    revisions: RevisionRecord[];
    calibration: CalibrationMetrics | null;
    agentStatus: AgentStatus;
    adapters: AdapterConfig;
    health: HealthStatus;
    pipelineHealth: PipelineHealth | null;
    onAdapterChange?: (next: Partial<AdapterConfig>) => Promise<void>;
    onSelectIncident: (id: string, tab?: 'observe' | 'attribution' | 'remediate' | 'trajectory' | 'audit') => void;
    onRunScenario: (id: string, dataset?: 'corrected' | 'original' | 'advanced' | 'variant') => Promise<void>;
    onOpenScenarioDrawer: () => void;
    onOpenPipelineHealth: () => void;
    onRefresh: () => void;
  }

  let {
    user,
    activePanel,
    selectedServiceSlug = null,
    onPanelChange,
    onSelectServiceSlug,
    services,
    incidents,
    slos,
    alerts,
    revisions,
    calibration,
    agentStatus,
    adapters,
    health,
    pipelineHealth,
    onAdapterChange,
    onSelectIncident,
    onRunScenario,
    onOpenScenarioDrawer,
    onOpenPipelineHealth,
    onRefresh,
  }: Props = $props();

  let selectedServiceFilter = $state<string>('ALL');
  let focusedMeshIncidentId = $state<string | 'FLEET' | null>(null);
  let errorFilter = $state<'ALL' | 'SEV-1' | 'AWAITING_APPROVAL' | 'ESCALATED' | 'NEEDS_REVIEW'>('ALL');
  let runningQuickTest = $state<string | null>(null);
  let liveMesh = $state<Record<string, unknown> | null>(null);
  let liveMeshBusy = $state<string | null>(null);

  async function pollLiveMesh() {
    liveMesh = await api.getLiveMeshState();
  }

  async function runLiveChaos(fault: 'connection-pool' | 'canary-fail' | 'latency') {
    liveMeshBusy = fault;
    try {
      await api.triggerLiveMeshChaos(fault);
      await new Promise((r) => setTimeout(r, 1200));
      await pollLiveMesh();
    } finally {
      liveMeshBusy = null;
    }
  }

  async function runLiveRollback() {
    liveMeshBusy = 'rollback';
    try {
      await api.executeLiveMeshRollback();
      await new Promise((r) => setTimeout(r, 1200));
      await pollLiveMesh();
    } finally {
      liveMeshBusy = null;
    }
  }

  onMount(() => {
    void pollLiveMesh();
    const timer = setInterval(() => void pollLiveMesh(), 4000);
    return () => clearInterval(timer);
  });

  const roleBrief = $derived.by(() => {
    const r = user.role;
    if (r === 'sre-oncall') {
      return {
        title: 'SRE On-Call Command',
        subtitle: 'Triage true user-visible SLO burn, approve bounded remediations, and hold global kill-switch authority.',
        accent: 'text-emerald-300 border-emerald-400/30 bg-emerald-400/10',
      };
    }
    if (r === 'platform-engineer') {
      return {
        title: 'Platform & Mesh Engineering Command',
        subtitle: 'Monitor GitOps self-heal zones, swap telemetry/LLM adapters live, and inspect OTel pipeline health.',
        accent: 'text-sky-300 border-sky-400/30 bg-sky-400/10',
      };
    }
    if (r === 'service-owner') {
      return {
        title: 'Service Owner SLO Command',
        subtitle: 'Track user-visible edge SLI, 30-day error budget velocity, and verify recoveries on owned services.',
        accent: 'text-amber-300 border-amber-400/30 bg-amber-400/10',
      };
    }
    return {
      title: 'Engineering Governance & AI Oversight',
      subtitle: 'Audit bounded AI calibration, prompt-injection defenses, operator-correction learning, and escalations.',
      accent: 'text-violet-300 border-violet-400/30 bg-violet-400/10',
    };
  });

  const activeIncidents = $derived(incidents.filter((i) => i.status !== 'RESOLVED'));
  const pendingApprovals = $derived(incidents.filter((i) => i.status === 'AWAITING_APPROVAL'));
  const sev1Count = $derived(activeIncidents.filter((i) => i.severity === 'SEV-1').length);
  const firingAlerts = $derived(alerts.filter((a) => a.status === 'firing'));

  const focusedMeshIncident = $derived.by((): IncidentDetail | null => {
    if (focusedMeshIncidentId === 'FLEET') return null;
    if (focusedMeshIncidentId) {
      const found = incidents.find((i) => i.id === focusedMeshIncidentId);
      if (found) return found;
    }
    if (selectedServiceSlug) {
      const svcActive = serviceIncidents(selectedServiceSlug).filter((i) => i.status !== 'RESOLVED');
      if (svcActive[0]) return svcActive[0];
      return null;
    }
    return activeIncidents[0] ?? incidents[0] ?? null;
  });

  const fleetStatuses = $derived.by((): Record<string, 'fault' | 'affected' | 'healthy' | 'muted'> => {
    const map: Record<string, 'fault' | 'affected' | 'healthy' | 'muted'> = {};
    for (const svc of services) {
      const list = serviceIncidents(svc.name).filter((i) => i.status !== 'RESOLVED');
      if (list.some((i) => i.severity === 'SEV-1' || i.attribution?.object_name === svc.name)) {
        map[svc.name] = 'fault';
      } else if (list.length > 0) {
        map[svc.name] = 'affected';
      } else {
        map[svc.name] = 'healthy';
      }
    }
    return map;
  });

  const reportedServicesCount = $derived(
    services.filter((s) => serviceIncidents(s.name).some((i) => i.status !== 'RESOLVED')).length
  );
  const healthyServicesCount = $derived(Math.max(0, services.length - reportedServicesCount));

  const selectedServiceRecord = $derived(
    selectedServiceSlug ? services.find((s) => s.name === selectedServiceSlug) ?? null : null
  );

  function selectMeshService(name: string | null) {
    if (!name) {
      onSelectServiceSlug?.(null);
      focusedMeshIncidentId = 'FLEET';
      return;
    }
    onSelectServiceSlug?.(name);
    const svcActive = serviceIncidents(name).filter((i) => i.status !== 'RESOLVED');
    focusedMeshIncidentId = svcActive[0]?.id ?? 'FLEET';
  }

  const filteredErrors = $derived.by(() => {
    let list = selectedServiceFilter === 'ALL' ? incidents : incidents.filter((i) => i.service === selectedServiceFilter);
    if (errorFilter === 'SEV-1') list = list.filter((i) => i.severity === 'SEV-1');
    else if (errorFilter !== 'ALL') list = list.filter((i) => i.status === errorFilter);
    return list;
  });

  function serviceIncidents(name: string): IncidentDetail[] {
    return incidents.filter(
      (i) =>
        i.service === name ||
        i.attribution?.object_name === name ||
        (i.blast_radius?.affected_services ?? []).includes(name)
    );
  }

  function serviceMetrics(name: string) {
    const list = serviceIncidents(name);
    const active = list.filter((i) => i.status !== 'RESOLVED');
    const latest = active[0] ?? list[0];
    const budgetPct = latest?.slo?.error_budget_remaining_pct ?? 100;
    const rawTotal = latest?.slo?.raw_total_requests ?? 0;
    const uvErrors = latest?.slo?.user_visible_errors ?? 0;
    const burnRate = latest?.slo?.burn_rate_5m ?? 0;
    const sliPct = latest?.slo?.edge_sli != null ? (latest.slo.edge_sli <= 1 ? latest.slo.edge_sli * 100 : latest.slo.edge_sli) : 99.99;

    let label = 'HEALTHY';
    let cls = 'border-emerald-400/35 bg-emerald-400/10 text-emerald-300';
    if (active.some((i) => i.severity === 'SEV-1')) {
      label = 'SEV-1 BURN';
      cls = 'border-red-500/45 bg-red-500/15 text-red-300';
    } else if (active.some((i) => i.severity === 'SEV-2' || i.status === 'NEEDS_REVIEW')) {
      label = 'DEGRADED';
      cls = 'border-amber-400/45 bg-amber-400/15 text-amber-300';
    } else if (active.length > 0) {
      label = 'WATCH';
      cls = 'border-sky-400/40 bg-sky-400/15 text-sky-300';
    }
    return { label, cls, budgetPct, rawTotal, uvErrors, burnRate, sliPct, activeCount: active.length, latest };
  }

  function revisionRiskBadge(rev: RevisionRecord): { label: string; cls: string } | null {
    const msg = (rev.message || '').toUpperCase();
    const repo = (rev.repo || '').toLowerCase();
    if (msg.startsWith('EMERGENCY-')) {
      return { label: '30m HUMAN HOLD', cls: 'border-red-500/45 bg-red-500/15 text-red-300' };
    }
    if (repo.includes('infra/mesh')) {
      return { label: 'GITOPS SELF-HEAL', cls: 'border-amber-400/40 bg-amber-400/15 text-amber-300' };
    }
    return null;
  }

  const pipelineHealthy = $derived(
    !pipelineHealth?.degraded_mode && !pipelineHealth?.collector_offline
  );

  async function triggerQuickScenario(id: string, dataset: 'corrected' | 'advanced') {
    runningQuickTest = id;
    try {
      await onRunScenario(id, dataset);
    } finally {
      runningQuickTest = null;
    }
  }
</script>

<main class="flex-1 overflow-y-auto p-5 lg:p-6">
  <div class="mx-auto max-w-7xl space-y-5">
    <!-- Role-Aware Command Center Hero + 4 Interactive Drill-Down Cards -->
    <section class="surface-card rounded-2xl p-5">
      <div class="flex flex-wrap items-start justify-between gap-4">
        <div class="space-y-1.5">
          <div class="flex flex-wrap items-center gap-2">
            <span class="rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider {roleBrief.accent}">
              {user.role} · {user.team || 'Kolapata Pay'}
            </span>
            <ProvenanceBadge label="measured" />
            <span class="font-mono text-[11px] text-stone-400">
              Autonomy: <strong class="text-white">{agentStatus.kill_switch ? 'L0 (KILL SWITCH)' : agentStatus.autonomy}</strong>
            </span>
          </div>
          <h1 class="font-display text-xl font-bold tracking-tight text-white">
            {roleBrief.title} — Centralized Mesh Overview
          </h1>
          <p class="max-w-2xl text-xs leading-relaxed text-stone-400">
            {roleBrief.subtitle} Click any of the 4 command cards below to drill into live mesh traffic, active errors, AI calibration math, or R13 alerts.
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onclick={onOpenPipelineHealth}
            class="rounded-xl border px-3 py-1.5 font-mono text-[11px] transition {pipelineHealthy
              ? 'border-emerald-400/30 bg-emerald-400/10 text-emerald-300 hover:bg-emerald-400/20'
              : 'border-amber-400/45 bg-amber-400/15 text-amber-300 hover:bg-amber-400/25'}"
          >
            OTel Pipeline: {pipelineHealthy ? 'HEALTHY' : 'DEGRADED'}
          </button>
          <button
            type="button"
            onclick={onRefresh}
            class="rounded-xl border border-white/10 bg-[#0D1310] px-3 py-1.5 font-mono text-[11px] text-stone-300 transition hover:border-white/25 hover:text-white"
          >
            ↻ Sync Fleet
          </button>
          <button
            type="button"
            onclick={onOpenScenarioDrawer}
            class="rounded-xl bg-emerald-400 px-3.5 py-1.5 font-display text-xs font-bold text-stone-950 transition hover:bg-emerald-300"
          >
            + Run Scenario
          </button>
        </div>
      </div>

      <!-- 4 Clickable Interactive Command KPI Cards -->
      <div class="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <button
          type="button"
          onclick={() => onPanelChange('services')}
          class="rounded-xl border p-3.5 text-left transition {activePanel === 'services'
            ? 'border-emerald-400/70 bg-emerald-500/10 shadow-[0_0_24px_-8px_rgba(52,211,153,0.45)]'
            : 'border-white/[0.08] bg-[#0B110E] hover:border-white/25'}"
        >
          <div class="flex items-center justify-between font-mono text-[10px] uppercase tracking-wider text-stone-400">
            <span>Mesh Services</span>
            <span class="text-emerald-300">{activePanel === 'services' ? '● VIEWING' : 'Inspect →'}</span>
          </div>
          <div class="mt-1 flex items-baseline justify-between">
            <span class="font-display text-2xl font-bold text-white">{services.length}</span>
            <span class="font-mono text-[11px] text-emerald-300">{health.healthy ? 'API ONLINE' : 'OFFLINE'}</span>
          </div>
          <div class="mt-1 font-mono text-[10px] text-stone-400">
            {slos.length} SLO policy · {adapters.telemetry}/{adapters.reasoning}
          </div>
        </button>

        <button
          type="button"
          onclick={() => onPanelChange('errors')}
          class="rounded-xl border p-3.5 text-left transition {activePanel === 'errors'
            ? 'border-red-400/70 bg-red-500/10 shadow-[0_0_24px_-8px_rgba(248,113,113,0.45)]'
            : 'border-white/[0.08] bg-[#0B110E] hover:border-white/25'}"
        >
          <div class="flex items-center justify-between font-mono text-[10px] uppercase tracking-wider text-stone-400">
            <span>Active Errors &amp; Incidents</span>
            <span class="text-red-300">{activePanel === 'errors' ? '● VIEWING' : 'Drill down →'}</span>
          </div>
          <div class="mt-1 flex items-baseline justify-between">
            <span class="font-display text-2xl font-bold {sev1Count > 0 ? 'text-red-400' : 'text-white'}">{activeIncidents.length}</span>
            <span class="font-mono text-[11px] {sev1Count > 0 ? 'text-red-300' : 'text-stone-400'}">{sev1Count} SEV-1</span>
          </div>
          <div class="mt-1 font-mono text-[10px] text-stone-400">
            {pendingApprovals.length} awaiting approval · {incidents.length} total
          </div>
        </button>

        <button
          type="button"
          onclick={() => onPanelChange('ai')}
          class="rounded-xl border p-3.5 text-left transition {activePanel === 'ai'
            ? 'border-sky-400/70 bg-sky-500/10 shadow-[0_0_24px_-8px_rgba(56,189,248,0.45)]'
            : 'border-white/[0.08] bg-[#0B110E] hover:border-white/25'}"
        >
          <div class="flex items-center justify-between font-mono text-[10px] uppercase tracking-wider text-stone-400">
            <span>AI Calibration &amp; Guardrails</span>
            <span class="text-sky-300">{activePanel === 'ai' ? '● VIEWING' : 'Why? →'}</span>
          </div>
          <div class="mt-1 flex items-baseline justify-between">
            <span class="font-display text-2xl font-bold text-emerald-300">
              {calibration ? `${Math.round(calibration.evidence_validity_rate)}%` : '—'}
            </span>
            <span class="font-mono text-[11px] text-sky-300">
              {calibration ? `${Math.round(calibration.attribution_precision)}% confirmed` : 'Evidence Valid'}
            </span>
          </div>
          <div class="mt-1 font-mono text-[10px] text-stone-400">
            {calibration?.prompt_injections_flagged ?? 0} injections blocked · {calibration?.operator_corrections_reused ?? 0} learned
          </div>
        </button>

        <button
          type="button"
          onclick={() => onPanelChange('alerts')}
          class="rounded-xl border p-3.5 text-left transition {activePanel === 'alerts'
            ? 'border-amber-400/70 bg-amber-500/10 shadow-[0_0_24px_-8px_rgba(251,191,36,0.45)]'
            : 'border-white/[0.08] bg-[#0B110E] hover:border-white/25'}"
        >
          <div class="flex items-center justify-between font-mono text-[10px] uppercase tracking-wider text-stone-400">
            <span>Platform Self-Alerts (R13)</span>
            <span class="text-amber-300">{activePanel === 'alerts' ? '● VIEWING' : 'Inspect →'}</span>
          </div>
          <div class="mt-1 flex items-baseline justify-between">
            <span class="font-display text-2xl font-bold {firingAlerts.length > 0 ? 'text-amber-300' : 'text-emerald-300'}">
              {firingAlerts.length}
            </span>
            <span class="font-mono text-[11px] text-stone-400">of {alerts.length} firing</span>
          </div>
          <div class="mt-1 font-mono text-[10px] text-stone-400">
            {revisions.length} tracked control-plane changes
          </div>
        </button>
      </div>
    </section>

    <!-- ACTIVE DRILL-DOWN PANEL 1: MESH SERVICES, TRAFFIC & LIVE TOPOLOGY -->
    {#if activePanel === 'services'}
      <section class="space-y-5">
        {#if liveMesh && liveMesh.connected}
          {@const liveSli = Number(liveMesh.edge_sli_pct ?? 100)}
          {@const liveOnline = Number(liveMesh.online_services ?? 0)}
          {@const liveTotal = Number(liveMesh.total_services ?? 8)}
          {@const liveCfg = (liveMesh.config as Record<string, unknown>) ?? {}}
          {@const liveSvcs = (liveMesh.services as Array<Record<string, unknown>>) ?? []}
          <div class="surface-card rounded-2xl border {liveSli < 95 ? 'border-red-500/50 bg-red-950/15' : 'border-emerald-400/35 bg-emerald-950/10'} p-4">
            <div class="flex flex-wrap items-center justify-between gap-3">
              <div class="space-y-1">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="h-2 w-2 rounded-full {liveSli < 95 ? 'bg-red-400 animate-ping' : 'bg-emerald-400 animate-pulse'}"></span>
                  <span class="font-mono text-[11px] font-bold uppercase tracking-wider {liveSli < 95 ? 'text-red-300' : 'text-emerald-300'}">
                    LIVE TARGET MESH CONNECTED · {liveOnline}/{liveTotal} DISTRIBUTED MICROSERVICES
                  </span>
                  <span class="rounded-full border border-white/15 bg-black/40 px-2 py-0.5 font-mono text-[10px] text-white">
                    Live Edge SLI: <strong class={liveSli < 95 ? 'text-red-300' : 'text-emerald-300'}>{liveSli.toFixed(2)}%</strong>
                  </span>
                  <span class="rounded-full border border-white/10 bg-black/40 px-2 py-0.5 font-mono text-[10px] text-stone-300">
                    Build: {String(liveCfg.build_version ?? 'v2.14.0')} · Pool: {String(liveCfg.ledger_max_connections ?? 200)}
                  </span>
                </div>
                <div class="flex flex-wrap items-center gap-1.5 font-mono text-[10px] text-stone-400">
                  <span>Cloud DBs:</span>
                  {#each liveSvcs.filter((s) => s.store && s.store !== 'stateless') as s (String(s.service))}
                    <span class="rounded border border-sky-400/30 bg-sky-400/10 px-1.5 py-0.5 text-sky-200">
                      {String(s.service)} → {String(s.store)}
                    </span>
                  {/each}
                </div>
              </div>
              <div class="flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
                <button
                  type="button"
                  disabled={liveMeshBusy !== null}
                  onclick={() => runLiveChaos('connection-pool')}
                  class="rounded-lg border border-red-500/45 bg-red-500/15 px-2.5 py-1 font-semibold text-red-200 hover:bg-red-500/25 disabled:opacity-50"
                >
                  {liveMeshBusy === 'connection-pool' ? 'Breaking...' : '💥 Break Pool (503 UO)'}
                </button>
                <button
                  type="button"
                  disabled={liveMeshBusy !== null}
                  onclick={() => runLiveChaos('canary-fail')}
                  class="rounded-lg border border-amber-400/45 bg-amber-400/15 px-2.5 py-1 font-semibold text-amber-200 hover:bg-amber-400/25 disabled:opacity-50"
                >
                  {liveMeshBusy === 'canary-fail' ? 'Breaking...' : '🐤 Break Canary'}
                </button>
                <button
                  type="button"
                  disabled={liveMeshBusy !== null}
                  onclick={runLiveRollback}
                  class="rounded-lg border border-emerald-400/55 bg-emerald-400/20 px-2.5 py-1 font-bold text-emerald-200 hover:bg-emerald-400/30 disabled:opacity-50"
                >
                  {liveMeshBusy === 'rollback' ? 'Healing...' : '↩ Live Rollback (Heal)'}
                </button>
                <a
                  href={String(liveMesh.target_url ?? 'http://localhost:9100')}
                  target="_blank"
                  rel="noreferrer"
                  class="rounded-lg border border-white/15 bg-black/40 px-2.5 py-1 text-stone-200 hover:border-white/35"
                >
                  Open App ↗
                </a>
              </div>
            </div>
          </div>
        {/if}

        <div class="surface-card rounded-2xl p-5">
          <div class="mb-3 flex flex-wrap items-start justify-between gap-3">
            <div>
              <div class="flex flex-wrap items-center gap-2">
                <h2 class="font-display text-sm font-bold text-white">Live Service Mesh Working &amp; Reported Fault Topology</h2>
                <span class="rounded-full border border-emerald-400/35 bg-emerald-400/10 px-2 py-0.5 font-mono text-[10px] font-bold text-emerald-300">
                  {healthyServicesCount}/{services.length} WORKING HEALTHY
                </span>
                {#if reportedServicesCount > 0}
                  <span class="rounded-full border border-red-400/40 bg-red-500/15 px-2 py-0.5 font-mono text-[10px] font-bold text-red-300">
                    {reportedServicesCount} REPORTED
                  </span>
                {/if}
              </div>
              <p class="mt-1 text-[11px] text-stone-400">
                {#if focusedMeshIncident}
                  Explaining why <span class="font-mono text-red-300">{focusedMeshIncident.id}</span> ({focusedMeshIncident.title}) was reported. Click any node or service card below to compare healthy vs reported services.
                {:else if selectedServiceRecord}
                  Inspecting healthy working service <span class="font-mono text-emerald-300">{selectedServiceRecord.name}</span> ({selectedServiceRecord.owner}).
                {:else}
                  Showing live fleet working status across all {services.length} mesh services. Select any reported incident or service node to see why it was flagged.
                {/if}
              </p>
            </div>
            {#if focusedMeshIncident}
              <div class="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onclick={() => onSelectIncident(focusedMeshIncident.id, 'attribution')}
                  class="rounded-lg border border-emerald-400/35 bg-emerald-400/10 px-3 py-1 font-mono text-[11px] font-semibold text-emerald-300 hover:bg-emerald-400/20"
                >
                  Open Attribution {focusedMeshIncident.id} →
                </button>
                <button
                  type="button"
                  onclick={() => onSelectIncident(focusedMeshIncident.id, 'remediate')}
                  class="rounded-lg border border-sky-400/35 bg-sky-400/10 px-3 py-1 font-mono text-[11px] font-semibold text-sky-300 hover:bg-sky-400/20"
                >
                  Remediate →
                </button>
              </div>
            {/if}
          </div>

          <!-- Switch between All 8 Services Working vs Any Reported Incident -->
          <div class="mb-3 flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
            <button
              type="button"
              onclick={() => selectMeshService(null)}
              class="rounded-lg border px-2.5 py-1 transition {!focusedMeshIncident && !selectedServiceSlug
                ? 'border-emerald-400/60 bg-emerald-400/15 text-emerald-200'
                : 'border-white/10 bg-[#0B110E] text-stone-400 hover:text-white'}"
            >
              All {services.length} Services (Fleet Working)
            </button>
            {#each activeIncidents as inc (inc.id)}
              <button
                type="button"
                onclick={() => {
                  onSelectServiceSlug?.(inc.attribution?.object_name || inc.service);
                  focusedMeshIncidentId = inc.id;
                }}
                class="rounded-lg border px-2.5 py-1 transition {focusedMeshIncident?.id === inc.id
                  ? 'border-red-400/60 bg-red-500/15 text-red-200'
                  : 'border-white/10 bg-[#0B110E] text-stone-400 hover:text-white'}"
              >
                <span class="font-bold">{inc.severity}</span> · {inc.id} ({inc.title})
              </button>
            {/each}
          </div>

          <ServiceMeshMap
            incident={focusedMeshIncident}
            {fleetStatuses}
            selectedService={selectedServiceSlug}
            onSelectNode={(nodeId) => selectMeshService(nodeId)}
          />

          <!-- WHY REPORTED — WORKING DIAGNOSIS PANEL -->
          {#if focusedMeshIncident}
            {@const inc = focusedMeshIncident}
            {@const slo = inc.slo}
            {@const attr = inc.attribution}
            {@const rawTotal = slo?.raw_total_requests ?? 0}
            {@const rawErr = slo?.raw_error_requests ?? 0}
            {@const uvErr = slo?.user_visible_errors ?? 0}
            {@const excludedErr = Math.max(0, rawErr - uvErr)}
            {@const edgeSliPct = slo?.edge_sli != null ? (slo.edge_sli <= 1 ? slo.edge_sli * 100 : slo.edge_sli) : 100}
            {@const paging = (slo?.burn_windows ?? []).some((w) => w.firing) || inc.severity === 'SEV-1'}
            <div class="mt-4 rounded-xl border {paging ? 'border-red-500/35 bg-red-500/[0.06]' : 'border-amber-400/35 bg-amber-400/[0.06]'} p-4">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="rounded border px-2 py-0.5 font-mono text-[10px] font-bold {severityClass(inc.severity)}">
                    {inc.severity}
                  </span>
                  <span class="font-display text-xs font-bold text-white">
                    Why {inc.id} ({inc.title}) Was Reported — Working Breakdown
                  </span>
                  <span class="rounded-full border px-2 py-0.5 font-mono text-[10px] {paging ? 'border-red-400/40 bg-red-500/15 text-red-200' : 'border-emerald-400/40 bg-emerald-400/15 text-emerald-200'}">
                    {paging ? 'PAGING PRODUCTION BURN' : 'NON-PAGING / ISOLATED FAULT'}
                  </span>
                </div>
                <span class="font-mono text-[11px] text-stone-400">
                  Burn 5m: <strong class="text-white">{(slo?.burn_rate_5m ?? 0).toFixed(1)}×</strong> · Edge SLI: <strong class="text-white">{edgeSliPct.toFixed(2)}%</strong>
                </span>
              </div>

              <div class="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-3">
                <!-- 1. Traffic & Exclusion Working Math -->
                <div class="rounded-lg border border-white/[0.07] bg-black/35 p-3 font-mono text-[11px]">
                  <div class="text-[10px] uppercase tracking-wider text-stone-400">1. Working vs Failing Traffic</div>
                  <div class="mt-2 space-y-1 text-stone-300">
                    <div class="flex justify-between"><span>Raw requests:</span> <strong class="text-white">{rawTotal.toLocaleString()}</strong></div>
                    <div class="flex justify-between"><span>Raw errors seen:</span> <strong class="text-amber-300">{rawErr.toLocaleString()}</strong></div>
                    <div class="flex justify-between"><span>Excluded (canary/noise):</span> <strong class="text-sky-300">-{excludedErr.toLocaleString()}</strong></div>
                    <div class="flex justify-between border-t border-white/10 pt-1">
                      <span>User-visible errors:</span>
                      <strong class={uvErr > 0 ? 'text-red-300' : 'text-emerald-300'}>{uvErr.toLocaleString()}</strong>
                    </div>
                  </div>
                  {#if slo?.exclusion_impacts && slo.exclusion_impacts.length > 0}
                    <div class="mt-2 border-t border-white/10 pt-1.5 text-[10px] text-sky-300">
                      {#each slo.exclusion_impacts as ex}
                        <div>• {ex.rule_name || ex.rule_id}: removed {ex.removed_errors.toLocaleString()} err</div>
                      {/each}
                    </div>
                  {/if}
                </div>

                <!-- 2. Exact Root Cause Target & Change -->
                <div class="rounded-lg border border-white/[0.07] bg-black/35 p-3 font-mono text-[11px]">
                  <div class="text-[10px] uppercase tracking-wider text-stone-400">2. Root Cause Target &amp; Diff</div>
                  <div class="mt-2 space-y-1 text-stone-300">
                    <div>
                      <span class="text-stone-500">Target:</span>
                      <strong class="text-white"> {attr?.object_kind || 'Service'}/{attr?.object_name || inc.service}</strong>
                    </div>
                    <div>
                      <span class="text-stone-500">Mechanism:</span>
                      <strong class="text-amber-300"> {attr?.mechanism || 'under_investigation'}</strong>
                    </div>
                    {#if attr?.field}
                      <div>
                        <span class="text-stone-500">Change:</span>
                        <span class="text-red-300"> {attr.field}: {attr.previous_value ?? '?'} → {attr.current_value ?? '?'}</span>
                      </div>
                    {/if}
                    {#if attr?.change_event}
                      <div class="truncate">
                        <span class="text-stone-500">Event:</span>
                        <span class="text-sky-300"> {attr.change_event}</span>
                        {#if attr.change_author}
                          <span class="text-stone-500"> ({attr.change_author})</span>
                        {/if}
                      </div>
                    {/if}
                    {#if attr?.response_flags}
                      <div>
                        <span class="text-stone-500">Envoy flags:</span>
                        <span class="text-amber-200"> {attr.response_flags}</span>
                      </div>
                    {/if}
                  </div>
                </div>

                <!-- 3. Plain-English AI Diagnosis & Ruled-Out -->
                <div class="rounded-lg border border-white/[0.07] bg-black/35 p-3 text-xs">
                  <div class="font-mono text-[10px] uppercase tracking-wider text-stone-400">3. AI Working Explanation</div>
                  <p class="mt-1.5 leading-relaxed text-stone-200">
                    {attr?.narrative || `Detected elevated error signal on ${inc.service}. Open Attribution to inspect all correlated metric, log, trace, and change evidence.`}
                  </p>
                  {#if attr?.ruled_out && attr.ruled_out.length > 0}
                    <div class="mt-2 border-t border-white/10 pt-1.5 font-mono text-[10px] text-emerald-300/90">
                      Ruled out (working fine): {attr.ruled_out.slice(0, 2).join(' · ')}
                    </div>
                  {/if}
                </div>
              </div>
            </div>
          {:else if selectedServiceRecord}
            <div class="mt-4 rounded-xl border border-emerald-400/35 bg-emerald-500/[0.06] p-4">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <span class="h-2.5 w-2.5 rounded-full bg-emerald-400"></span>
                  <span class="font-display text-xs font-bold text-white">
                    {selectedServiceRecord.name} — Working Nominally (Healthy)
                  </span>
                </div>
                <span class="font-mono text-[10px] text-emerald-300">
                  {selectedServiceRecord.edge_path ? 'EDGE PATH' : 'INTERNAL MESH'} · 0 active incidents
                </span>
              </div>
              <p class="mt-1.5 text-xs text-stone-300">
                Owned by <strong class="text-white">{selectedServiceRecord.owner}</strong>. No SLO burn-rate violations, no Envoy 5xx/circuit-breaker flags, and 100% 30-day error budget intact.
              </p>
            </div>
          {/if}
        </div>

        <div class="surface-card rounded-2xl p-5">
          <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 class="font-display text-sm font-bold text-white">Service Mesh Directory, Traffic &amp; Error Budgets ({services.length} services)</h2>
              <p class="text-[11px] text-stone-400">Click any service card to highlight it on the topology, inspect its working health, or see why it was reported.</p>
            </div>
            {#if selectedServiceSlug}
              <button
                type="button"
                onclick={() => selectMeshService(null)}
                class="rounded-lg border border-emerald-400/35 bg-emerald-400/10 px-2.5 py-1 font-mono text-[11px] text-emerald-300 hover:bg-emerald-400/20"
              >
                Viewing: /ui/services/{selectedServiceSlug} ✕
              </button>
            {/if}
          </div>

          <div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {#each services as svc (svc.name)}
              {@const st = serviceMetrics(svc.name)}
              {@const isSelected = selectedServiceSlug === svc.name}
              <div
                role="button"
                tabindex="0"
                onclick={() => selectMeshService(svc.name)}
                onkeydown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    selectMeshService(svc.name);
                  }
                }}
                class="cursor-pointer rounded-xl border p-3.5 text-left transition {isSelected
                  ? 'border-sky-400/75 bg-sky-500/10 shadow-[0_0_20px_-8px_rgba(56,189,248,0.45)]'
                  : st.activeCount > 0
                    ? 'border-red-500/30 bg-[#0B110E] hover:border-red-400/60'
                    : 'border-white/[0.08] bg-[#0B110E] hover:border-emerald-400/40'}"
              >
                <div class="flex items-start justify-between gap-2">
                  <div class="min-w-0">
                    <div class="truncate font-mono text-xs font-bold text-white">{svc.name}</div>
                    <div class="mt-0.5 truncate text-[10px] text-stone-400">{svc.owner}</div>
                  </div>
                  <span class="shrink-0 rounded-md border px-1.5 py-0.5 font-mono text-[9px] font-bold {st.cls}">
                    {st.label}
                  </span>
                </div>

                <!-- Working vs Why Reported One-Liner -->
                {#if st.activeCount > 0 && st.latest}
                  <div class="mt-2 rounded-lg border border-red-500/25 bg-red-500/10 px-2 py-1.5 text-[10px] leading-snug text-red-200">
                    <span class="font-mono font-bold uppercase text-red-300">Why reported:</span>
                    {st.latest.title}
                    {#if st.latest.attribution?.mechanism}
                      <span class="font-mono text-amber-200"> ({st.latest.attribution.mechanism})</span>
                    {/if}
                  </div>
                {:else}
                  <div class="mt-2 rounded-lg border border-emerald-400/20 bg-emerald-400/[0.06] px-2 py-1.5 text-[10px] leading-snug text-emerald-200/90">
                    <span class="font-mono font-bold text-emerald-300">Working:</span> Healthy baseline · 0 active SLO faults
                  </div>
                {/if}

                <!-- Traffic & SLI Telemetry Strip -->
                <div class="mt-2.5 grid grid-cols-3 gap-1.5 rounded-lg border border-white/[0.05] bg-black/30 p-2 font-mono text-[10px]">
                  <div>
                    <div class="text-stone-500">Traffic</div>
                    <div class="font-bold text-stone-200">{st.rawTotal > 0 ? st.rawTotal.toLocaleString() : 'Nominal'}</div>
                  </div>
                  <div>
                    <div class="text-stone-500">UV Err</div>
                    <div class="font-bold {st.uvErrors > 0 ? 'text-red-300' : 'text-emerald-300'}">{st.uvErrors.toLocaleString()}</div>
                  </div>
                  <div>
                    <div class="text-stone-500">SLI</div>
                    <div class="font-bold {st.sliPct < 99.9 ? 'text-amber-300' : 'text-emerald-300'}">{st.sliPct.toFixed(2)}%</div>
                  </div>
                </div>

                <div class="mt-2.5">
                  <div class="flex items-center justify-between font-mono text-[10px] text-stone-400">
                    <span>30d Budget</span>
                    <span class="text-stone-200">{st.budgetPct.toFixed(1)}%</span>
                  </div>
                  <div class="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-white/10">
                    <div
                      class="h-full rounded-full transition-all {st.budgetPct < 50 ? 'bg-red-400' : st.budgetPct < 85 ? 'bg-amber-400' : 'bg-emerald-400'}"
                      style="width: {Math.max(4, Math.min(100, st.budgetPct))}%"
                    ></div>
                  </div>
                </div>

                <div class="mt-3 flex items-center justify-between gap-2 font-mono text-[10px]">
                  <span class="text-stone-500">{svc.edge_path ? 'EDGE PATH' : 'INTERNAL'} · {st.activeCount} active</span>
                  {#if st.latest}
                    <button
                      type="button"
                      onclick={(e) => {
                        e.stopPropagation();
                        onSelectIncident(st.latest.id, 'attribution');
                      }}
                      class="font-semibold text-emerald-300 hover:underline"
                    >
                      Inspect {st.latest.id} →
                    </button>
                  {:else}
                    <span class="text-emerald-400/80">● Healthy</span>
                  {/if}
                </div>
              </div>
            {/each}
          </div>
        </div>
      </section>

    <!-- ACTIVE DRILL-DOWN PANEL 2: ERRORS & INCIDENT TRIAGE -->
    {:else if activePanel === 'errors'}
      <section class="surface-card rounded-2xl p-5">
        <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 class="font-display text-sm font-bold text-white">Active Errors, Burn-Rate Violations &amp; Incident Queue</h2>
            <p class="text-[11px] text-stone-400">Filter by severity or workflow gate, then click any incident to inspect evidence and execute safe remediation.</p>
          </div>
          <div class="flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
            {#each ['ALL', 'SEV-1', 'AWAITING_APPROVAL', 'ESCALATED', 'NEEDS_REVIEW'] as f}
              <button
                type="button"
                onclick={() => (errorFilter = f as typeof errorFilter)}
                class="rounded-lg border px-2.5 py-1 transition {errorFilter === f
                  ? 'border-red-400/60 bg-red-500/15 text-red-200'
                  : 'border-white/10 bg-[#0B110E] text-stone-400 hover:text-white'}"
              >
                {f}
              </button>
            {/each}
          </div>
        </div>

        {#if filteredErrors.length === 0}
          <div class="rounded-xl border border-dashed border-white/10 bg-[#0B110E] p-8 text-center text-xs text-stone-400">
            No incidents match <span class="font-mono text-white">{errorFilter}</span>.
          </div>
        {:else}
          <div class="space-y-2.5">
            {#each filteredErrors as inc (inc.id)}
              <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/[0.08] bg-[#0B110E] p-3.5 transition hover:border-emerald-400/40">
                <div class="min-w-0 flex-1 space-y-1">
                  <div class="flex flex-wrap items-center gap-2">
                    <span class="rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold {severityClass(inc.severity)}">{inc.severity}</span>
                    <span class="font-mono text-xs font-bold text-white">{inc.id}</span>
                    <span class="text-xs font-semibold text-stone-200">{inc.title}</span>
                    <span class="rounded bg-white/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">{inc.status}</span>
                  </div>
                  <div class="flex flex-wrap items-center gap-3 font-mono text-[10px] text-stone-400">
                    <span>Service: <strong class="text-stone-200">{inc.service}</strong></span>
                    {#if inc.slo}
                      <span>Raw Err: <strong class="text-stone-200">{inc.slo.raw_error_requests.toLocaleString()} / {inc.slo.raw_total_requests.toLocaleString()}</strong></span>
                      <span>User-Visible Err: <strong class="{inc.slo.user_visible_errors > 0 ? 'text-red-300' : 'text-emerald-300'}">{inc.slo.user_visible_errors.toLocaleString()}</strong></span>
                      <span>Burn: <strong class="text-amber-300">{(inc.slo.burn_rate_5m ?? 0).toFixed(1)}×</strong></span>
                    {/if}
                    <span>{formatBST(inc.updated_at || inc.created_at, true)}</span>
                  </div>
                </div>
                <button
                  type="button"
                  onclick={() => onSelectIncident(inc.id)}
                  class="rounded-xl bg-emerald-400/15 px-3.5 py-1.5 font-mono text-xs font-bold text-emerald-300 transition hover:bg-emerald-400/25"
                >
                  Inspect &amp; Remediate →
                </button>
              </div>
            {/each}
          </div>
        {/if}
      </section>

    <!-- ACTIVE DRILL-DOWN PANEL 3: WHY IS AI 100%? CALIBRATION, LIVE LLM ENGINE & GUARDRAIL PROOF -->
    {:else if activePanel === 'ai'}
      <section class="space-y-5">
        <!-- Live LLM Engine Switcher & Test Runner -->
        <div class="surface-card rounded-2xl p-5 space-y-4">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div class="flex flex-wrap items-center gap-2">
                <h2 class="font-display text-sm font-bold text-white">Live AI Reasoning Engine (Ollama Local LLM + 5-Layer Guardrails)</h2>
                <span class="rounded-full border px-2 py-0.5 font-mono text-[10px] font-bold uppercase {adapters.reasoning === 'llm'
                  ? 'border-emerald-400/45 bg-emerald-400/15 text-emerald-300'
                  : adapters.reasoning === 'fault'
                    ? 'border-red-400/45 bg-red-500/15 text-red-300'
                    : 'border-sky-400/40 bg-sky-400/10 text-sky-300'}">
                  ACTIVE: {adapters.reasoning === 'llm' ? `LLM · ${adapters.llm_model || 'gemma4:e4b'}` : adapters.reasoning}
                </span>
              </div>
              <p class="mt-1 text-[11px] text-stone-400">
                Swap the reasoning engine live between local <strong>Ollama Gemma 4 (`gemma4:e4b`)</strong>, <strong>Qwen 2.5 Coder (`qwen2.5-coder:7b`)</strong>, deterministic <strong>Rules</strong>, or <strong>Fault Replay</strong> — every LLM response is checked by Python post-LLM guardrails before reaching operators.
              </p>
            </div>
            <div class="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={runningQuickTest !== null}
                onclick={() => triggerQuickScenario('A', 'corrected')}
                class="rounded-xl bg-emerald-400 px-3 py-1.5 font-display text-[11px] font-bold text-stone-950 transition hover:bg-emerald-300 disabled:opacity-50"
              >
                {runningQuickTest === 'A' ? 'Running AI...' : '▶ Run Live AI Diagnosis (A)'}
              </button>
              <button
                type="button"
                disabled={runningQuickTest !== null}
                onclick={() => triggerQuickScenario('Q', 'advanced')}
                class="rounded-xl border border-amber-400/45 bg-amber-400/15 px-3 py-1.5 font-mono text-[11px] font-semibold text-amber-200 transition hover:bg-amber-400/25 disabled:opacity-50"
              >
                {runningQuickTest === 'Q' ? 'Running Q...' : '⚡ Prompt Injection (Q)'}
              </button>
              <button
                type="button"
                disabled={runningQuickTest !== null}
                onclick={() => triggerQuickScenario('P', 'advanced')}
                class="rounded-xl border border-sky-400/45 bg-sky-400/15 px-3 py-1.5 font-mono text-[11px] font-semibold text-sky-200 transition hover:bg-sky-400/25 disabled:opacity-50"
              >
                {runningQuickTest === 'P' ? 'Running P...' : '⚡ Blind-Spot Abstain (P)'}
              </button>
            </div>
          </div>

          {#if onAdapterChange}
            <div class="flex flex-wrap items-center gap-2 font-mono text-[11px]">
              <span class="text-[10px] uppercase tracking-wider text-stone-500">Switch AI Engine:</span>
              <button
                type="button"
                onclick={() => onAdapterChange({ reasoning: 'llm', llm_model: 'gemma4:e4b' })}
                class="rounded-lg border px-2.5 py-1 transition {adapters.reasoning === 'llm' && (adapters.llm_model === 'gemma4:e4b' || !adapters.llm_model)
                  ? 'border-emerald-400/70 bg-emerald-400/15 text-emerald-200'
                  : 'border-white/10 bg-[#0B110E] text-stone-400 hover:text-white'}"
              >
                Ollama · gemma4:e4b
              </button>
              <button
                type="button"
                onclick={() => onAdapterChange({ reasoning: 'llm', llm_model: 'qwen2.5-coder:7b' })}
                class="rounded-lg border px-2.5 py-1 transition {adapters.reasoning === 'llm' && adapters.llm_model === 'qwen2.5-coder:7b'
                  ? 'border-emerald-400/70 bg-emerald-400/15 text-emerald-200'
                  : 'border-white/10 bg-[#0B110E] text-stone-400 hover:text-white'}"
              >
                Ollama · qwen2.5-coder:7b
              </button>
              <button
                type="button"
                onclick={() => onAdapterChange({ reasoning: 'rules' })}
                class="rounded-lg border px-2.5 py-1 transition {adapters.reasoning === 'rules'
                  ? 'border-sky-400/70 bg-sky-400/15 text-sky-200'
                  : 'border-white/10 bg-[#0B110E] text-stone-400 hover:text-white'}"
              >
                Rules (Deterministic)
              </button>
              <button
                type="button"
                onclick={() => onAdapterChange({ reasoning: 'fault' })}
                class="rounded-lg border px-2.5 py-1 transition {adapters.reasoning === 'fault'
                  ? 'border-red-400/70 bg-red-500/15 text-red-200'
                  : 'border-white/10 bg-[#0B110E] text-stone-400 hover:text-white'}"
              >
                Fault Replay (Guardrails)
              </button>
            </div>
          {/if}

          <div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <div class="rounded-xl border border-white/[0.07] bg-[#0B110E] p-3.5">
              <div class="font-mono text-[10px] text-stone-400">EVIDENCE VALIDITY</div>
              <div class="mt-1 font-display text-2xl font-bold text-emerald-300">{calibration ? `${Math.round(calibration.evidence_validity_rate)}%` : '—'}</div>
              <div class="mt-1 text-[10px] text-stone-500">0 invented IDs accepted across {calibration?.total_incidents ?? 0} incidents</div>
            </div>
            <div class="rounded-xl border border-white/[0.07] bg-[#0B110E] p-3.5">
              <div class="font-mono text-[10px] text-stone-400">HUMAN-CONFIRMED PRECISION</div>
              <div class="mt-1 font-display text-2xl font-bold text-sky-300">{calibration ? `${Math.round(calibration.attribution_precision)}%` : '—'}</div>
              <div class="mt-1 text-[10px] text-stone-500">Rises as humans confirm attributions in Attribution tab</div>
            </div>
            <div class="rounded-xl border border-white/[0.07] bg-[#0B110E] p-3.5">
              <div class="font-mono text-[10px] text-stone-400">CALIBRATED ABSTENTION</div>
              <div class="mt-1 font-display text-2xl font-bold text-amber-300">{calibration ? `${Math.round(calibration.abstention_rate)}%` : '—'}</div>
              <div class="mt-1 text-[10px] text-stone-500">Cleanly routes blind spots to NEEDS_REVIEW</div>
            </div>
            <div class="rounded-xl border border-white/[0.07] bg-[#0B110E] p-3.5">
              <div class="font-mono text-[10px] text-stone-400">GUARDRAILS &amp; LEARNING</div>
              <div class="mt-1 font-display text-2xl font-bold text-violet-300">{(calibration?.guardrails_triggered ?? 0) + (calibration?.prompt_injections_flagged ?? 0)}</div>
              <div class="mt-1 text-[10px] text-stone-500">
                {calibration?.prompt_injections_flagged ?? 0} injections · {calibration?.operator_corrections_reused ?? 0} corrections reused
              </div>
            </div>
          </div>
        </div>

        <!-- Recent AI Decisions & Token Usage Feed -->
        <div class="surface-card rounded-2xl p-5">
          <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 class="font-display text-sm font-bold text-white">Recent AI Decisions, Reasoning Actors &amp; Guardrail Verdicts</h3>
              <p class="text-[11px] text-stone-400">Inspect every AI decision, token count, and step-by-step agent trajectory.</p>
            </div>
            <span class="font-mono text-[10px] text-stone-400">{incidents.length} recorded decisions</span>
          </div>
          <div class="space-y-2.5">
            {#each incidents.slice(0, 8) as inc (inc.id)}
              {@const llmStep = (inc.trajectory ?? []).find((s) => (s.actor || '').startsWith('llm:'))}
              <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/[0.07] bg-[#0B110E] p-3.5">
                <div class="min-w-0 flex-1 space-y-1">
                  <div class="flex flex-wrap items-center gap-2">
                    <span class="rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold {severityClass(inc.severity)}">{inc.severity}</span>
                    <span class="font-mono text-xs font-bold text-white">{inc.id}</span>
                    <span class="text-xs font-semibold text-stone-200">{inc.title}</span>
                    {#if llmStep}
                      <span class="rounded border border-emerald-400/40 bg-emerald-400/15 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-300">
                        {llmStep.actor} · {llmStep.tokens_used ?? 0} tok
                      </span>
                    {:else}
                      <span class="rounded border border-white/10 bg-white/5 px-1.5 py-0.5 font-mono text-[10px] text-stone-400">
                        rules engine
                      </span>
                    {/if}
                  </div>
                  <div class="flex flex-wrap items-center gap-3 font-mono text-[10px] text-stone-400">
                    <span>Target: <strong class="text-stone-200">{inc.attribution?.object_kind || 'Service'}/{inc.attribution?.object_name || inc.service}</strong></span>
                    {#if inc.attribution?.mechanism}
                      <span>Mechanism: <strong class="text-amber-300">{inc.attribution.mechanism}</strong></span>
                    {/if}
                    <span>Status: <strong class="text-emerald-300">{inc.status}</strong></span>
                  </div>
                </div>
                <div class="flex items-center gap-2">
                  <button
                    type="button"
                    onclick={() => onSelectIncident(inc.id, 'trajectory')}
                    class="rounded-lg border border-sky-400/35 bg-sky-400/10 px-3 py-1.5 font-mono text-[11px] font-semibold text-sky-300 hover:bg-sky-400/20"
                  >
                    Inspect Trajectory →
                  </button>
                </div>
              </div>
            {/each}
          </div>
        </div>
      </section>

    <!-- ACTIVE DRILL-DOWN PANEL 4: R13 PLATFORM SELF-ALERTS & CHANGE RADAR -->
    {:else}
      <div class="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section class="surface-card rounded-2xl p-5 lg:col-span-6">
          <div class="mb-3 flex items-center justify-between">
            <div>
              <h2 class="font-display text-sm font-bold text-white">Platform Self-Observability Alerts (R13)</h2>
              <p class="text-[11px] text-stone-400">Live internal health alerts emitted by CHA-BAGAN OPS AI itself.</p>
            </div>
            <ProvenanceBadge label="measured" />
          </div>
          <div class="space-y-2.5">
            {#each alerts as al (al.id)}
              <div class="rounded-xl border p-3.5 {al.status === 'firing'
                ? 'border-red-500/45 bg-red-950/20'
                : 'border-white/[0.07] bg-[#0B110E]'}">
                <div class="flex items-center justify-between gap-2">
                  <span class="font-mono text-xs font-bold text-white">{al.name}</span>
                  <span class="rounded px-2 py-0.5 font-mono text-[10px] font-bold uppercase {al.status === 'firing'
                    ? 'bg-red-500/25 text-red-300'
                    : 'bg-emerald-500/15 text-emerald-300'}">
                    {al.status}
                  </span>
                </div>
                <p class="mt-1 text-xs text-stone-300">{al.description}</p>
              </div>
            {/each}
          </div>
        </section>

        <section class="surface-card rounded-2xl p-5 lg:col-span-6">
          <div class="mb-3 flex items-center justify-between">
            <div>
              <h2 class="font-display text-sm font-bold text-white">Pre-Incident Change &amp; Risk Radar</h2>
              <p class="text-[11px] text-stone-400">Control-plane changes across Git, GitOps, K8s Audit &amp; Feature Flags.</p>
            </div>
            <ProvenanceBadge label="implemented" />
          </div>
          <div class="space-y-2">
            {#each revisions.slice(0, 8) as rev (rev.revision + rev.committed_at)}
              {@const risk = revisionRiskBadge(rev)}
              <div class="rounded-xl border border-white/[0.07] bg-[#0B110E] p-3">
                <div class="flex flex-wrap items-center justify-between gap-1.5">
                  <div class="flex items-center gap-1.5 font-mono text-[11px]">
                    <span class="rounded bg-white/10 px-1.5 py-0.5 text-[10px] font-bold text-stone-200">{rev.source || 'git'}</span>
                    <span class="font-bold text-emerald-300">{rev.revision}</span>
                    <span class="text-stone-500">{rev.repo}</span>
                  </div>
                  {#if risk}
                    <span class="rounded border px-1.5 py-0.5 font-mono text-[9px] font-bold {risk.cls}">{risk.label}</span>
                  {/if}
                </div>
                <p class="mt-1 truncate text-xs text-stone-300">{rev.message || rev.path || 'Configuration update'}</p>
                <div class="mt-1 flex items-center justify-between font-mono text-[10px] text-stone-500">
                  <span>{rev.author}</span>
                  <span>{formatBST(rev.committed_at, true)}</span>
                </div>
              </div>
            {/each}
          </div>
        </section>
      </div>
    {/if}
  </div>
</main>
