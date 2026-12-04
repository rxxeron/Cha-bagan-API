<script lang="ts">
  import { onMount } from 'svelte';
  import {
    Activity,
    AlertTriangle,
    ArrowRight,
    Bell,
    CheckCircle2,
    ExternalLink,
    Flame,
    Play,
    RefreshCw,
    Server,
    ShieldCheck,
    Zap,
  } from 'lucide-svelte';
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

  async function pollLiveMesh() {
    liveMesh = await api.getLiveMeshState();
  }

  onMount(() => {
    void pollLiveMesh();
    const timer = setInterval(() => void pollLiveMesh(), 5000);
    return () => clearInterval(timer);
  });

  const roleBrief = $derived.by(() => {
    const r = user.role;
    if (r === 'sre-oncall') {
      return { title: 'SRE On-Call', accent: 'text-emerald-300 border-emerald-400/35 bg-emerald-400/10' };
    }
    if (r === 'platform-engineer') {
      return { title: 'Platform Engineering', accent: 'text-sky-300 border-sky-400/35 bg-sky-400/10' };
    }
    if (r === 'service-owner') {
      return { title: 'Service Owner', accent: 'text-amber-300 border-amber-400/35 bg-amber-400/10' };
    }
    return { title: 'Engineering Governance', accent: 'text-sky-300 border-sky-400/35 bg-sky-400/10' };
  });

  const activeIncidents = $derived(incidents.filter((i) => i.status !== 'RESOLVED' && i.status !== 'DISMISSED'));
  const pendingApprovals = $derived(incidents.filter((i) => i.status === 'AWAITING_APPROVAL'));
  const sev1Count = $derived(activeIncidents.filter((i) => i.severity === 'SEV-1').length);
  const firingAlerts = $derived(alerts.filter((a) => a.status === 'firing'));

  // Group duplicate active incidents by (title, service) so chip bar stays clean
  const groupedActiveChips = $derived.by(() => {
    const map = new Map<string, { lead: IncidentDetail; count: number }>();
    for (const inc of activeIncidents) {
      const key = `${inc.service}::${inc.title}`;
      const existing = map.get(key);
      if (existing) {
        existing.count += 1;
      } else {
        map.set(key, { lead: inc, count: 1 });
      }
    }
    return Array.from(map.values());
  });

  const focusedMeshIncident = $derived.by((): IncidentDetail | null => {
    if (focusedMeshIncidentId === 'FLEET') return null;
    if (focusedMeshIncidentId) {
      const found = incidents.find((i) => i.id === focusedMeshIncidentId);
      if (found) return found;
    }
    if (selectedServiceSlug) {
      const svcActive = serviceIncidents(selectedServiceSlug).filter((i) => i.status !== 'RESOLVED' && i.status !== 'DISMISSED');
      if (svcActive[0]) return svcActive[0];
      return null;
    }
    return activeIncidents[0] ?? incidents[0] ?? null;
  });

  const fleetStatuses = $derived.by((): Record<string, 'fault' | 'affected' | 'healthy' | 'muted'> => {
    const map: Record<string, 'fault' | 'affected' | 'healthy' | 'muted'> = {};
    for (const svc of services) {
      const list = serviceIncidents(svc.name).filter((i) => i.status !== 'RESOLVED' && i.status !== 'DISMISSED');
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
    services.filter((s) => serviceIncidents(s.name).some((i) => i.status !== 'RESOLVED' && i.status !== 'DISMISSED')).length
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
    const svcActive = serviceIncidents(name).filter((i) => i.status !== 'RESOLVED' && i.status !== 'DISMISSED');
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
    const active = list.filter((i) => i.status !== 'RESOLVED' && i.status !== 'DISMISSED');
    const primaryList = active.filter((i) => i.service === name);
    const latest = primaryList[0] ?? active[0] ?? list[0];
    const isDirectTarget = Boolean(latest && latest.service === name);
    const isBlastOnly = Boolean(active.length > 0 && !isDirectTarget);

    const budgetPct = isDirectTarget ? latest?.slo?.error_budget_remaining_pct ?? 100 : 100;
    const rawTotal = isDirectTarget ? latest?.slo?.raw_total_requests ?? 0 : 0;
    const uvErrors = isDirectTarget ? latest?.slo?.user_visible_errors ?? 0 : 0;
    const sliPct =
      isDirectTarget && latest?.slo?.edge_sli != null
        ? latest.slo.edge_sli <= 1
          ? latest.slo.edge_sli * 100
          : latest.slo.edge_sli
        : null;

    let label = 'HEALTHY';
    let cls = 'border-emerald-400/35 bg-emerald-400/10 text-emerald-300';
    if (active.some((i) => i.severity === 'SEV-1') && isDirectTarget) {
      label = 'SEV-1 BURN';
      cls = 'border-red-500/45 bg-red-500/15 text-red-200';
    } else if (isBlastOnly) {
      label = 'BLAST RADIUS';
      cls = 'border-amber-400/45 bg-amber-400/15 text-amber-200';
    } else if (active.some((i) => i.severity === 'SEV-2' || i.status === 'NEEDS_REVIEW')) {
      label = 'DEGRADED';
      cls = 'border-amber-400/45 bg-amber-400/15 text-amber-200';
    } else if (active.length > 0) {
      label = 'WATCH';
      cls = 'border-sky-400/40 bg-sky-400/15 text-sky-200';
    }
    return {
      label,
      cls,
      budgetPct,
      rawTotal,
      uvErrors,
      sliPct,
      isDirectTarget,
      isBlastOnly,
      activeCount: active.length,
      latest,
    };
  }

  function buildPlainExplanation(inc: IncidentDetail): string {
    const attr = inc.attribution;
    if (attr?.narrative && attr.narrative.trim().length > 10) return attr.narrative;
    if (attr?.object_name && attr.field && (attr.previous_value || attr.current_value)) {
      const flagNote = attr.response_flags ? ` triggering Envoy ${attr.response_flags} errors` : '';
      return `${attr.object_kind || 'Object'}/${attr.object_name} changed ${attr.field} from ${attr.previous_value ?? '?'} to ${attr.current_value ?? '?'}${flagNote} (${attr.mechanism || 'configuration fault'}).`;
    }
    if (attr?.object_name && attr.mechanism) {
      return `Correlated ${attr.mechanism.replace(/_/g, ' ')} on ${attr.object_kind || 'Service'}/${attr.object_name}.`;
    }
    return `Elevated user-visible error signal on ${inc.service}. Open Attribution to review linked telemetry.`;
  }

  function revisionRiskBadge(rev: RevisionRecord): { label: string; cls: string } | null {
    const msg = (rev.message || '').toUpperCase();
    const repo = (rev.repo || '').toLowerCase();
    if (msg.startsWith('EMERGENCY-')) {
      return { label: '30m HUMAN HOLD', cls: 'border-red-500/45 bg-red-500/15 text-red-200' };
    }
    if (repo.includes('infra/mesh')) {
      return { label: 'GITOPS SELF-HEAL', cls: 'border-amber-400/40 bg-amber-400/15 text-amber-200' };
    }
    return null;
  }

  async function triggerQuickScenario(id: string, dataset: 'corrected' | 'advanced') {
    runningQuickTest = id;
    try {
      await onRunScenario(id, dataset);
    } finally {
      runningQuickTest = null;
    }
  }

  const confirmedCount = $derived(calibration?.confirmed_attribution_count ?? 0);
  const attributedCount = $derived(calibration?.attributed_count ?? calibration?.total_incidents ?? 0);
</script>

<main class="flex-1 overflow-y-auto p-5 lg:p-6">
  <div class="mx-auto max-w-7xl space-y-5">
    <!-- Compact Hero + 4 KPI Navigation Cards -->
    <section class="surface-card rounded-xl p-5">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex flex-wrap items-center gap-2.5">
          <span class="rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-bold uppercase tracking-wider {roleBrief.accent}">
            {roleBrief.title}
          </span>
          <h1 class="font-display text-lg font-bold tracking-tight text-white">
            Command Center
          </h1>
          <ProvenanceBadge label="measured" />
        </div>

        <button
          type="button"
          onclick={onRefresh}
          class="inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-[#0B110E] px-3 py-1.5 text-xs font-medium text-stone-200 transition-colors duration-200 hover:border-white/25 hover:text-white"
        >
          <RefreshCw class="h-3.5 w-3.5" /> Sync Fleet
        </button>
      </div>

      <!-- 4 KPI Navigation Cards -->
      <div class="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <button
          type="button"
          onclick={() => onPanelChange('services')}
          class="rounded-xl border p-3.5 text-left transition-colors duration-200 {activePanel === 'services'
            ? 'border-emerald-400/70 bg-emerald-500/10'
            : 'border-white/[0.08] bg-[#0B110E] hover:border-white/25'}"
        >
          <div class="flex items-center justify-between text-xs font-medium text-stone-300">
            <span class="inline-flex items-center gap-1.5"><Server class="h-3.5 w-3.5 text-emerald-300" /> Mesh</span>
            <span class="font-mono text-[11px] text-emerald-300">{activePanel === 'services' ? 'Active' : 'View'}</span>
          </div>
          <div class="mt-1.5 flex items-baseline justify-between">
            <span class="font-display text-2xl font-bold text-white">{services.length}</span>
            <span class="font-mono text-xs text-emerald-300">{health.healthy ? 'API Online' : 'Offline'}</span>
          </div>
          <div class="mt-1 text-xs text-stone-400">
            {healthyServicesCount}/{services.length} healthy · {slos.length} SLO policy
          </div>
        </button>

        <button
          type="button"
          onclick={() => onPanelChange('errors')}
          class="rounded-xl border p-3.5 text-left transition-colors duration-200 {activePanel === 'errors'
            ? 'border-red-400/70 bg-red-500/10'
            : 'border-white/[0.08] bg-[#0B110E] hover:border-white/25'}"
        >
          <div class="flex items-center justify-between text-xs font-medium text-stone-300">
            <span class="inline-flex items-center gap-1.5"><Flame class="h-3.5 w-3.5 text-red-400" /> Incidents</span>
            <span class="font-mono text-[11px] text-red-300">{activePanel === 'errors' ? 'Active' : 'View'}</span>
          </div>
          <div class="mt-1.5 flex items-baseline justify-between">
            <span class="font-display text-2xl font-bold {sev1Count > 0 ? 'text-red-400' : 'text-white'}">{activeIncidents.length}</span>
            <span class="font-mono text-xs {sev1Count > 0 ? 'text-red-300' : 'text-stone-400'}">{sev1Count} SEV-1</span>
          </div>
          <div class="mt-1 text-xs text-stone-400">
            {pendingApprovals.length} awaiting approval · {incidents.length} total
          </div>
        </button>

        <button
          type="button"
          onclick={() => onPanelChange('ai')}
          class="rounded-xl border p-3.5 text-left transition-colors duration-200 {activePanel === 'ai'
            ? 'border-sky-400/70 bg-sky-500/10'
            : 'border-white/[0.08] bg-[#0B110E] hover:border-white/25'}"
        >
          <div class="flex items-center justify-between text-xs font-medium text-stone-300">
            <span class="inline-flex items-center gap-1.5"><ShieldCheck class="h-3.5 w-3.5 text-sky-300" /> AI Guardrails</span>
            <span class="font-mono text-[11px] text-sky-300">{activePanel === 'ai' ? 'Active' : 'View'}</span>
          </div>
          <div class="mt-1.5 flex items-baseline justify-between">
            <span class="font-display text-2xl font-bold text-emerald-300">
              {calibration ? `${Math.round(calibration.evidence_validity_rate)}%` : '—'}
            </span>
            <span class="font-mono text-xs text-sky-300">
              {confirmedCount}/{attributedCount} confirmed
            </span>
          </div>
          <div class="mt-1 text-xs text-stone-400">
            {calibration?.prompt_injections_flagged ?? 0} injections blocked · {calibration?.operator_corrections_reused ?? 0} learned
          </div>
        </button>

        <button
          type="button"
          onclick={() => onPanelChange('alerts')}
          class="rounded-xl border p-3.5 text-left transition-colors duration-200 {activePanel === 'alerts'
            ? 'border-amber-400/70 bg-amber-500/10'
            : 'border-white/[0.08] bg-[#0B110E] hover:border-white/25'}"
          title="R13 platform self-observability alerts"
        >
          <div class="flex items-center justify-between text-xs font-medium text-stone-300">
            <span class="inline-flex items-center gap-1.5"><Bell class="h-3.5 w-3.5 text-amber-300" /> Platform Alerts</span>
            <span class="font-mono text-[11px] text-amber-300">{activePanel === 'alerts' ? 'Active' : 'View'}</span>
          </div>
          <div class="mt-1.5 flex items-baseline justify-between">
            <span class="font-display text-2xl font-bold {firingAlerts.length > 0 ? 'text-amber-300' : 'text-emerald-300'}">
              {firingAlerts.length}
            </span>
            <span class="font-mono text-xs text-stone-400">of {alerts.length} firing</span>
          </div>
          <div class="mt-1 text-xs text-stone-400">
            {revisions.length} control-plane revisions
          </div>
        </button>
      </div>
    </section>

    <!-- PANEL 1: MESH TOPOLOGY & SERVICES -->
    {#if activePanel === 'services'}
      <section class="space-y-5">
        {#if liveMesh && liveMesh.connected}
          {@const liveSli = Number(liveMesh.edge_sli_pct ?? 100)}
          {@const liveOnline = Number(liveMesh.online_services ?? 0)}
          {@const liveTotal = Number(liveMesh.total_services ?? 8)}
          {@const liveCfg = (liveMesh.config as Record<string, unknown>) ?? {}}
          <div class="surface-card flex flex-wrap items-center justify-between gap-3 rounded-xl border {liveSli < 95 ? 'border-red-500/50 bg-red-950/15' : 'border-emerald-400/35 bg-emerald-950/10'} px-4 py-3">
            <div class="flex flex-wrap items-center gap-2.5">
              <span class="h-2 w-2 rounded-full {liveSli < 95 ? 'bg-red-400 animate-pulse' : 'bg-emerald-400'}"></span>
              <span class="font-mono text-xs font-bold {liveSli < 95 ? 'text-red-200' : 'text-emerald-300'}">
                Live target · {String(liveMesh.target_url ?? 'localhost:9100').replace(/^https?:\/\//, '')}
              </span>
              <span class="rounded-md border border-white/10 bg-black/40 px-2 py-0.5 font-mono text-[11px] text-stone-200">
                {liveOnline}/{liveTotal} online · Edge SLI <strong class={liveSli < 95 ? 'text-red-300' : 'text-emerald-300'}>{liveSli.toFixed(2)}%</strong>
              </span>
              <span class="font-mono text-[11px] text-stone-400">
                {String(liveCfg.build_version ?? 'v2.14.0')} · Pool {String(liveCfg.ledger_max_connections ?? 200)}
              </span>
            </div>
            <div class="flex items-center gap-2">
              <button
                type="button"
                onclick={onOpenScenarioDrawer}
                class="rounded-lg border border-white/15 bg-black/40 px-2.5 py-1 text-xs text-stone-200 hover:border-white/30"
              >
                Fault injection…
              </button>
              <a
                href={String(liveMesh.target_url ?? 'http://localhost:9100')}
                target="_blank"
                rel="noreferrer"
                class="inline-flex items-center gap-1 rounded-lg border border-white/15 bg-black/40 px-2.5 py-1 text-xs text-stone-200 hover:border-white/35"
              >
                Open App <ExternalLink class="h-3 w-3" />
              </a>
            </div>
          </div>
        {/if}

        <div class="surface-card rounded-xl p-5">
          <div class="mb-3 flex flex-wrap items-center justify-between gap-3">
            <div class="flex flex-wrap items-center gap-2">
              <h2 class="font-display text-sm font-bold text-white">Mesh Topology</h2>
              <span class="rounded-full border border-white/10 bg-white/[0.05] px-2 py-0.5 font-mono text-[11px] text-stone-300">
                {adapters.telemetry === 'mesh' ? 'Live Kolapata mesh' : adapters.telemetry === 'live' ? 'Live telemetry' : 'Fixture scenarios'}
              </span>
              <span class="rounded-full border border-emerald-400/35 bg-emerald-400/10 px-2 py-0.5 font-mono text-[11px] font-bold text-emerald-300">
                {healthyServicesCount}/{services.length} healthy
              </span>
              {#if reportedServicesCount > 0}
                <span class="rounded-full border border-red-400/40 bg-red-500/15 px-2 py-0.5 font-mono text-[11px] font-bold text-red-200">
                  {reportedServicesCount} reported
                </span>
              {/if}
            </div>
            {#if focusedMeshIncident}
              <div class="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onclick={() => onSelectIncident(focusedMeshIncident.id, 'attribution')}
                  class="inline-flex items-center gap-1 rounded-lg border border-emerald-400/35 bg-emerald-400/10 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-400/20"
                >
                  Attribution <ArrowRight class="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onclick={() => onSelectIncident(focusedMeshIncident.id, 'remediate')}
                  class="inline-flex items-center gap-1 rounded-lg border border-sky-400/35 bg-sky-400/10 px-3 py-1.5 text-xs font-semibold text-sky-200 hover:bg-sky-400/20"
                >
                  Remediate <ArrowRight class="h-3.5 w-3.5" />
                </button>
              </div>
            {/if}
          </div>

          <!-- Grouped Incident Chips (no 3-line duplicate clutter) -->
          <div class="mb-3 flex flex-wrap items-center gap-1.5 text-xs">
            <button
              type="button"
              onclick={() => selectMeshService(null)}
              class="rounded-lg border px-2.5 py-1 font-mono text-[11px] transition-colors duration-200 {!focusedMeshIncident && !selectedServiceSlug
                ? 'border-emerald-400/60 bg-emerald-400/15 text-emerald-200'
                : 'border-white/10 bg-[#0B110E] text-stone-300 hover:text-white'}"
            >
              All {services.length} services
            </button>
            {#each groupedActiveChips as grp (grp.lead.id)}
              {@const inc = grp.lead}
              <button
                type="button"
                onclick={() => {
                  onSelectServiceSlug?.(inc.attribution?.object_name || inc.service);
                  focusedMeshIncidentId = inc.id;
                }}
                class="rounded-lg border px-2.5 py-1 font-mono text-[11px] transition-colors duration-200 {focusedMeshIncident?.id === inc.id
                  ? 'border-red-400/60 bg-red-500/15 text-red-200'
                  : 'border-white/10 bg-[#0B110E] text-stone-300 hover:text-white'}"
              >
                <span class="font-bold">{inc.severity}</span> · {inc.title}{grp.count > 1 ? ` ×${grp.count}` : ''}
              </button>
            {/each}
          </div>

          <ServiceMeshMap
            incident={focusedMeshIncident}
            {fleetStatuses}
            selectedService={selectedServiceSlug}
            onSelectNode={(nodeId) => selectMeshService(nodeId)}
          />

          <!-- Why Reported Diagnosis Panel -->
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
                  <span class="rounded border px-2 py-0.5 font-mono text-[11px] font-bold {severityClass(inc.severity)}">
                    {inc.severity}
                  </span>
                  <span class="font-display text-sm font-bold text-white">
                    {inc.id} · {inc.title}
                  </span>
                  <span class="rounded-full border px-2 py-0.5 font-mono text-[11px] {paging ? 'border-red-400/40 bg-red-500/15 text-red-200' : 'border-emerald-400/40 bg-emerald-400/15 text-emerald-200'}">
                    {paging ? 'PAGING' : 'NON-PAGING'}
                  </span>
                </div>
                <span class="font-mono text-xs text-stone-300">
                  Burn 5m <strong class="text-white">{(slo?.burn_rate_5m ?? 0).toFixed(1)}×</strong> · Edge SLI <strong class="text-white">{edgeSliPct.toFixed(2)}%</strong>
                </span>
              </div>

              <div class="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-3">
                <div class="rounded-lg border border-white/[0.08] bg-black/35 p-3 font-mono text-xs">
                  <div class="text-[11px] font-medium text-stone-400">Traffic &amp; Exclusions</div>
                  <div class="mt-2 space-y-1 text-stone-200">
                    <div class="flex justify-between"><span>Raw requests</span> <strong>{rawTotal.toLocaleString()}</strong></div>
                    <div class="flex justify-between"><span>Raw errors</span> <strong class="text-amber-300">{rawErr.toLocaleString()}</strong></div>
                    <div class="flex justify-between"><span>Excluded</span> <strong class="text-sky-300">-{excludedErr.toLocaleString()}</strong></div>
                    <div class="flex justify-between border-t border-white/10 pt-1">
                      <span>User-visible errors</span>
                      <strong class={uvErr > 0 ? 'text-red-300' : 'text-emerald-300'}>{uvErr.toLocaleString()}</strong>
                    </div>
                  </div>
                </div>

                <div class="rounded-lg border border-white/[0.08] bg-black/35 p-3 font-mono text-xs">
                  <div class="text-[11px] font-medium text-stone-400">Root Cause Diff</div>
                  <div class="mt-2 space-y-1 text-stone-200">
                    <div>
                      <span class="text-stone-400">Target:</span>
                      <strong class="text-white"> {attr?.object_kind || 'Service'}/{attr?.object_name || inc.service}</strong>
                    </div>
                    <div>
                      <span class="text-stone-400">Mechanism:</span>
                      <strong class="text-amber-300"> {attr?.mechanism || 'under_investigation'}</strong>
                    </div>
                    {#if attr?.field}
                      <div>
                        <span class="text-stone-400">Diff:</span>
                        <span class="text-red-200"> {attr.field}: {attr.previous_value ?? '?'} → {attr.current_value ?? '?'}</span>
                      </div>
                    {/if}
                    {#if attr?.change_event}
                      <div class="truncate">
                        <span class="text-stone-400">Change:</span>
                        <span class="text-sky-300"> {attr.change_event}</span>
                      </div>
                    {/if}
                  </div>
                </div>

                <div class="rounded-lg border border-white/[0.08] bg-black/35 p-3 text-xs">
                  <div class="font-medium text-stone-400">AI Diagnosis</div>
                  <p class="mt-1.5 text-[13px] leading-relaxed text-stone-100">
                    {buildPlainExplanation(inc)}
                  </p>
                  {#if attr?.ruled_out && attr.ruled_out.length > 0}
                    <ul class="mt-2 space-y-1 border-t border-white/10 pt-2 text-[11px] text-emerald-300/90">
                      {#each attr.ruled_out.slice(0, 2) as ro, i (i)}
                        <li class="truncate">• {ro}</li>
                      {/each}
                    </ul>
                  {/if}
                </div>
              </div>
            </div>
          {:else if selectedServiceRecord}
            <div class="mt-4 rounded-xl border border-emerald-400/35 bg-emerald-500/[0.06] p-4">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <CheckCircle2 class="h-4 w-4 text-emerald-400" />
                  <span class="font-display text-sm font-bold text-white">
                    {selectedServiceRecord.name} — Healthy
                  </span>
                </div>
                <span class="font-mono text-xs text-emerald-300">
                  {selectedServiceRecord.edge_path ? 'EDGE PATH' : 'INTERNAL'} · 0 active incidents
                </span>
              </div>
              <p class="mt-1.5 text-xs text-stone-300">
                Owner: <strong class="text-white">{selectedServiceRecord.owner}</strong>. No SLO burn violations and 100% 30-day error budget intact.
              </p>
            </div>
          {/if}
        </div>

        <!-- Service Directory (zero nested interactive elements) -->
        <div class="surface-card rounded-xl p-5">
          <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 class="font-display text-sm font-bold text-white">Services ({services.length})</h2>
            {#if selectedServiceSlug}
              <button
                type="button"
                onclick={() => selectMeshService(null)}
                class="rounded-lg border border-emerald-400/35 bg-emerald-400/10 px-2.5 py-1 font-mono text-xs text-emerald-200 hover:bg-emerald-400/20"
              >
                Filter: {selectedServiceSlug} ×
              </button>
            {/if}
          </div>

          <div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {#each services as svc (svc.name)}
              {@const st = serviceMetrics(svc.name)}
              {@const isSelected = selectedServiceSlug === svc.name}
              <div
                class="flex flex-col justify-between rounded-xl border p-3.5 transition-colors duration-200 {isSelected
                  ? 'border-sky-400/75 bg-sky-500/10'
                  : st.activeCount > 0 && st.isDirectTarget
                    ? 'border-red-500/35 bg-[#0B110E]'
                    : st.isBlastOnly
                      ? 'border-amber-400/35 bg-[#0B110E]'
                      : 'border-white/[0.08] bg-[#0B110E]'}"
              >
                <!-- Card Body as semantic button (no nested button inside) -->
                <button
                  type="button"
                  onclick={() => selectMeshService(svc.name)}
                  class="w-full text-left"
                >
                  <div class="flex items-start justify-between gap-2">
                    <div class="min-w-0">
                      <div class="truncate font-mono text-xs font-bold text-white">{svc.name}</div>
                      <div class="mt-0.5 truncate text-[11px] text-stone-400">{svc.owner}</div>
                    </div>
                    <span class="shrink-0 rounded-md border px-1.5 py-0.5 font-mono text-[10px] font-bold {st.cls}">
                      {st.label}
                    </span>
                  </div>

                  {#if st.isDirectTarget && st.latest}
                    <div class="mt-2 rounded-lg border border-red-500/25 bg-red-500/10 px-2.5 py-1.5 text-xs leading-snug text-red-100">
                      {st.latest.title}
                    </div>
                  {:else if st.isBlastOnly && st.latest}
                    <div class="mt-2 rounded-lg border border-amber-400/25 bg-amber-400/10 px-2.5 py-1.5 text-xs leading-snug text-amber-100">
                      Affected by <span class="font-mono font-semibold">{st.latest.id}</span> ({st.latest.service})
                    </div>
                  {:else}
                    <div class="mt-2 rounded-lg border border-emerald-400/20 bg-emerald-400/[0.06] px-2.5 py-1.5 text-xs text-emerald-200">
                      Healthy baseline · 0 faults
                    </div>
                  {/if}

                  <div class="mt-2.5 grid grid-cols-3 gap-1.5 rounded-lg border border-white/[0.06] bg-black/30 p-2 font-mono text-[11px]">
                    <div>
                      <div class="text-stone-400">Traffic</div>
                      <div class="font-bold text-stone-100">{st.rawTotal > 0 ? st.rawTotal.toLocaleString() : '—'}</div>
                    </div>
                    <div>
                      <div class="text-stone-400">UV Err</div>
                      <div class="font-bold {st.uvErrors > 0 ? 'text-red-300' : 'text-emerald-300'}">{st.isDirectTarget ? st.uvErrors.toLocaleString() : '—'}</div>
                    </div>
                    <div>
                      <div class="text-stone-400">SLI</div>
                      <div class="font-bold {st.sliPct != null && st.sliPct < 99.9 ? 'text-amber-300' : 'text-emerald-300'}">
                        {st.sliPct != null ? `${st.sliPct.toFixed(2)}%` : '—'}
                      </div>
                    </div>
                  </div>

                  <div class="mt-2.5">
                    <div class="flex items-center justify-between font-mono text-[11px] text-stone-400">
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
                </button>

                <!-- Sibling Footer Action -->
                <div class="mt-3 flex items-center justify-between gap-2 border-t border-white/[0.06] pt-2 font-mono text-[11px]">
                  <span class="text-stone-400">{svc.edge_path ? 'EDGE' : 'INTERNAL'}</span>
                  {#if st.latest}
                    <button
                      type="button"
                      onclick={() => onSelectIncident(st.latest.id, 'attribution')}
                      class="inline-flex items-center gap-1 font-semibold text-emerald-300 hover:underline"
                    >
                      Inspect {st.latest.id} <ArrowRight class="h-3 w-3" />
                    </button>
                  {:else}
                    <span class="inline-flex items-center gap-1 text-emerald-300">
                      <CheckCircle2 class="h-3 w-3" /> Healthy
                    </span>
                  {/if}
                </div>
              </div>
            {/each}
          </div>
        </div>
      </section>

    <!-- PANEL 2: INCIDENTS -->
    {:else if activePanel === 'errors'}
      <section class="surface-card rounded-xl p-5">
        <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 class="font-display text-sm font-bold text-white">Incidents ({filteredErrors.length})</h2>
          <div class="flex flex-wrap items-center gap-1.5 font-mono text-xs">
            {#each ['ALL', 'SEV-1', 'AWAITING_APPROVAL', 'ESCALATED', 'NEEDS_REVIEW'] as f}
              <button
                type="button"
                onclick={() => (errorFilter = f as typeof errorFilter)}
                class="rounded-lg border px-2.5 py-1 transition-colors duration-200 {errorFilter === f
                  ? 'border-red-400/60 bg-red-500/15 text-red-200'
                  : 'border-white/10 bg-[#0B110E] text-stone-300 hover:text-white'}"
              >
                {f}
              </button>
            {/each}
          </div>
        </div>

        {#if filteredErrors.length === 0}
          <div class="rounded-xl border border-dashed border-white/10 bg-[#0B110E] p-8 text-center text-sm text-stone-400">
            No incidents match <span class="font-mono text-white">{errorFilter}</span>.
          </div>
        {:else}
          <div class="space-y-2.5">
            {#each filteredErrors as inc (inc.id)}
              <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/[0.08] bg-[#0B110E] p-3.5 transition-colors duration-200 hover:border-emerald-400/40">
                <div class="min-w-0 flex-1 space-y-1">
                  <div class="flex flex-wrap items-center gap-2">
                    <span class="rounded border px-1.5 py-0.5 font-mono text-[11px] font-bold {severityClass(inc.severity)}">{inc.severity}</span>
                    <span class="font-mono text-xs font-bold text-white">{inc.id}</span>
                    <span class="text-sm font-semibold text-stone-100">{inc.title}</span>
                    <span class="rounded bg-white/10 px-2 py-0.5 font-mono text-[11px] text-emerald-300">{inc.status}</span>
                  </div>
                  <div class="flex flex-wrap items-center gap-3 font-mono text-xs text-stone-400">
                    <span>Service <strong class="text-stone-200">{inc.service}</strong></span>
                    {#if inc.slo}
                      <span>UV Err <strong class="{inc.slo.user_visible_errors > 0 ? 'text-red-300' : 'text-emerald-300'}">{inc.slo.user_visible_errors.toLocaleString()}</strong></span>
                      <span>Burn <strong class="text-amber-300">{(inc.slo.burn_rate_5m ?? 0).toFixed(1)}×</strong></span>
                    {/if}
                    <span>{formatBST(inc.updated_at || inc.created_at, true)}</span>
                  </div>
                </div>
                <button
                  type="button"
                  onclick={() => onSelectIncident(inc.id)}
                  class="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400/15 px-3.5 py-2 text-xs font-bold text-emerald-200 transition-colors duration-200 hover:bg-emerald-400/25"
                >
                  Open <ArrowRight class="h-3.5 w-3.5" />
                </button>
              </div>
            {/each}
          </div>
        {/if}
      </section>

    <!-- PANEL 3: AI GUARDRAILS -->
    {:else if activePanel === 'ai'}
      <section class="space-y-5">
        <div class="surface-card space-y-4 rounded-xl p-5">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div class="flex flex-wrap items-center gap-2">
                <h2 class="font-display text-sm font-bold text-white">AI Guardrails &amp; Reasoning Engine</h2>
                <span class="rounded-full border px-2 py-0.5 font-mono text-[11px] font-bold uppercase {adapters.reasoning === 'llm'
                  ? 'border-emerald-400/45 bg-emerald-400/15 text-emerald-200'
                  : adapters.reasoning === 'fault'
                    ? 'border-red-400/45 bg-red-500/15 text-red-200'
                    : 'border-sky-400/40 bg-sky-400/10 text-sky-200'}">
                  {adapters.reasoning === 'llm' ? `LLM · ${adapters.llm_model || 'gemma4:e4b'}` : adapters.reasoning}
                </span>
              </div>
            </div>
            <div class="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={runningQuickTest !== null}
                onclick={() => triggerQuickScenario('A', 'corrected')}
                class="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-3 py-1.5 text-xs font-bold text-stone-950 transition-colors duration-200 hover:bg-emerald-300 disabled:opacity-50"
              >
                <Play class="h-3.5 w-3.5" /> {runningQuickTest === 'A' ? 'Running…' : 'Run Diagnosis (A)'}
              </button>
              <button
                type="button"
                disabled={runningQuickTest !== null}
                onclick={() => triggerQuickScenario('Q', 'advanced')}
                class="inline-flex items-center gap-1.5 rounded-xl border border-amber-400/45 bg-amber-400/15 px-3 py-1.5 text-xs font-semibold text-amber-200 hover:bg-amber-400/25 disabled:opacity-50"
              >
                <Zap class="h-3.5 w-3.5" /> {runningQuickTest === 'Q' ? 'Running…' : 'Prompt Injection (Q)'}
              </button>
              <button
                type="button"
                disabled={runningQuickTest !== null}
                onclick={() => triggerQuickScenario('P', 'advanced')}
                class="inline-flex items-center gap-1.5 rounded-xl border border-sky-400/45 bg-sky-400/15 px-3 py-1.5 text-xs font-semibold text-sky-200 hover:bg-sky-400/25 disabled:opacity-50"
              >
                <AlertTriangle class="h-3.5 w-3.5" /> {runningQuickTest === 'P' ? 'Running…' : 'Blind Spot (P)'}
              </button>
            </div>
          </div>

          {#if onAdapterChange}
            <div class="flex flex-wrap items-center gap-2 font-mono text-xs">
              <span class="text-stone-400">Engine:</span>
              {#each [
                { label: 'Ollama · gemma4:e4b', next: { reasoning: 'llm' as const, llm_model: 'gemma4:e4b' }, active: adapters.reasoning === 'llm' && (adapters.llm_model === 'gemma4:e4b' || !adapters.llm_model) },
                { label: 'Ollama · qwen2.5-coder:7b', next: { reasoning: 'llm' as const, llm_model: 'qwen2.5-coder:7b' }, active: adapters.reasoning === 'llm' && adapters.llm_model === 'qwen2.5-coder:7b' },
                { label: 'Rules', next: { reasoning: 'rules' as const }, active: adapters.reasoning === 'rules' },
                { label: 'Fault Replay', next: { reasoning: 'fault' as const }, active: adapters.reasoning === 'fault' },
              ] as opt (opt.label)}
                <button
                  type="button"
                  onclick={() => onAdapterChange(opt.next)}
                  class="rounded-lg border px-2.5 py-1 transition-colors duration-200 {opt.active
                    ? 'border-emerald-400/70 bg-emerald-400/15 text-emerald-200'
                    : 'border-white/10 bg-[#0B110E] text-stone-300 hover:text-white'}"
                >
                  {opt.label}
                </button>
              {/each}
            </div>
          {/if}

          <div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <div class="rounded-xl border border-white/[0.08] bg-[#0B110E] p-3.5">
              <div class="text-xs font-medium text-stone-300">Evidence Validity</div>
              <div class="mt-1 font-display text-2xl font-bold text-emerald-300">{calibration ? `${Math.round(calibration.evidence_validity_rate)}%` : '—'}</div>
              <div class="mt-1 text-xs text-stone-400">0 invented IDs accepted</div>
            </div>
            <div class="rounded-xl border border-white/[0.08] bg-[#0B110E] p-3.5">
              <div class="text-xs font-medium text-stone-300">Operator-Confirmed</div>
              <div class="mt-1 font-display text-2xl font-bold text-sky-300">{confirmedCount} / {attributedCount}</div>
              <div class="mt-1 text-xs text-stone-400">attributions verified by humans</div>
            </div>
            <div class="rounded-xl border border-white/[0.08] bg-[#0B110E] p-3.5">
              <div class="text-xs font-medium text-stone-300">Abstention Rate</div>
              <div class="mt-1 font-display text-2xl font-bold text-amber-300">{calibration ? `${Math.round(calibration.abstention_rate)}%` : '—'}</div>
              <div class="mt-1 text-xs text-stone-400">blind spots routed to review</div>
            </div>
            <div class="rounded-xl border border-white/[0.08] bg-[#0B110E] p-3.5">
              <div class="text-xs font-medium text-stone-300">Guardrails &amp; Learning</div>
              <div class="mt-1 font-display text-2xl font-bold text-white">{(calibration?.guardrails_triggered ?? 0) + (calibration?.prompt_injections_flagged ?? 0)}</div>
              <div class="mt-1 text-xs text-stone-400">
                {calibration?.prompt_injections_flagged ?? 0} injections · {calibration?.operator_corrections_reused ?? 0} reused
              </div>
            </div>
          </div>
        </div>

        <div class="surface-card rounded-xl p-5">
          <div class="mb-3 flex items-center justify-between gap-2">
            <h3 class="font-display text-sm font-bold text-white">Recent AI Decisions</h3>
            <span class="font-mono text-xs text-stone-400">{incidents.length} recorded</span>
          </div>
          <div class="space-y-2.5">
            {#each incidents.slice(0, 8) as inc (inc.id)}
              {@const llmStep = (inc.trajectory ?? []).find((s) => (s.actor || '').startsWith('llm:'))}
              <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/[0.08] bg-[#0B110E] p-3.5">
                <div class="min-w-0 flex-1 space-y-1">
                  <div class="flex flex-wrap items-center gap-2">
                    <span class="rounded border px-1.5 py-0.5 font-mono text-[11px] font-bold {severityClass(inc.severity)}">{inc.severity}</span>
                    <span class="font-mono text-xs font-bold text-white">{inc.id}</span>
                    <span class="text-xs font-semibold text-stone-100">{inc.title}</span>
                    {#if llmStep}
                      <span class="rounded border border-emerald-400/40 bg-emerald-400/15 px-2 py-0.5 font-mono text-[11px] font-bold text-emerald-200">
                        {llmStep.actor} · {llmStep.tokens_used ?? 0} tok
                      </span>
                    {:else}
                      <span class="rounded border border-white/10 bg-white/5 px-2 py-0.5 font-mono text-[11px] text-stone-300">
                        rules engine
                      </span>
                    {/if}
                  </div>
                  <div class="flex flex-wrap items-center gap-3 font-mono text-xs text-stone-400">
                    <span>Target <strong class="text-stone-200">{inc.attribution?.object_kind || 'Service'}/{inc.attribution?.object_name || inc.service}</strong></span>
                    <span>Status <strong class="text-emerald-300">{inc.status}</strong></span>
                  </div>
                </div>
                <button
                  type="button"
                  onclick={() => onSelectIncident(inc.id, 'trajectory')}
                  class="inline-flex items-center gap-1 rounded-lg border border-sky-400/35 bg-sky-400/10 px-3 py-1.5 text-xs font-semibold text-sky-200 hover:bg-sky-400/20"
                >
                  Trajectory <ArrowRight class="h-3.5 w-3.5" />
                </button>
              </div>
            {/each}
          </div>
        </div>
      </section>

    <!-- PANEL 4: PLATFORM ALERTS & REVISIONS -->
    {:else}
      <div class="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section class="surface-card rounded-xl p-5 lg:col-span-6">
          <div class="mb-3 flex items-center justify-between">
            <h2 class="font-display text-sm font-bold text-white" title="R13 platform self-observability alerts">
              Platform Alerts
            </h2>
            <ProvenanceBadge label="measured" />
          </div>
          <div class="space-y-2.5">
            {#each alerts as al (al.id)}
              {@const firing = al.status === 'firing'}
              <div class="rounded-xl border p-3.5 {firing ? 'border-red-500/45 bg-red-950/20' : 'border-white/[0.08] bg-[#0B110E]'}">
                <div class="flex items-center justify-between gap-2">
                  <span class="text-xs font-bold text-white">{al.name}</span>
                  <span class="inline-flex items-center gap-1 rounded px-2 py-0.5 font-mono text-[11px] font-bold uppercase {firing ? 'bg-red-500/25 text-red-200' : 'bg-emerald-500/15 text-emerald-300'}">
                    {#if firing}<Flame class="h-3 w-3" /> FIRING{:else}<CheckCircle2 class="h-3 w-3" /> OK{/if}
                  </span>
                </div>
                <p class="mt-1 text-xs leading-relaxed text-stone-300">{al.description}</p>
                {#if al.current_value !== undefined || al.threshold !== undefined}
                  <div class="mt-2 flex items-center justify-between font-mono text-[11px] text-stone-400">
                    <span>value: <strong class="text-stone-100">{al.current_value ?? '—'}</strong></span>
                    <span>threshold: <strong class="text-stone-200">{al.threshold ?? '—'}</strong></span>
                  </div>
                {/if}
              </div>
            {/each}
          </div>
        </section>

        <section class="surface-card rounded-xl p-5 lg:col-span-6">
          <div class="mb-3 flex items-center justify-between">
            <h2 class="font-display text-sm font-bold text-white">Control-Plane Revisions</h2>
            <ProvenanceBadge label="implemented" />
          </div>
          <div class="space-y-2">
            {#each revisions.slice(0, 8) as rev (rev.revision + rev.committed_at)}
              {@const risk = revisionRiskBadge(rev)}
              <div class="rounded-xl border border-white/[0.08] bg-[#0B110E] p-3">
                <div class="flex flex-wrap items-center justify-between gap-1.5">
                  <div class="flex items-center gap-1.5 font-mono text-xs">
                    <span class="rounded bg-white/10 px-1.5 py-0.5 text-[11px] font-bold text-stone-200">{rev.source || 'git'}</span>
                    <span class="font-bold text-emerald-300">{rev.revision}</span>
                    <span class="text-stone-400">{rev.repo}</span>
                  </div>
                  {#if risk}
                    <span class="rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold {risk.cls}">{risk.label}</span>
                  {/if}
                </div>
                <p class="mt-1 truncate text-xs text-stone-200">{rev.message || rev.path || 'Configuration update'}</p>
                <div class="mt-1 flex items-center justify-between font-mono text-[11px] text-stone-400">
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
