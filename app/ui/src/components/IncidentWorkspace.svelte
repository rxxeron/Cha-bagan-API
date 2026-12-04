<script lang="ts">
  import { AlertTriangle, FileText, GitBranch, SlidersHorizontal } from 'lucide-svelte';
  import type {
    AdapterConfig,
    AuditEvent,
    CalibrationMetrics,
    IncidentDetail,
    IncidentTimeSeries,
    PlatformAlert,
    RecoveryAction,
    RevisionRecord,
    Severity,
    SloConfig,
  } from '../lib/types';
  import { formatBST, severityClass, statusClass } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';
  import NextActionCard from './NextActionCard.svelte';
  import ObserveSloTab from './ObserveSloTab.svelte';
  import AttributionTab from './AttributionTab.svelte';
  import RemediationTab from './RemediationTab.svelte';
  import TrajectoryTab from './TrajectoryTab.svelte';
  import AuditAlertsTab from './AuditAlertsTab.svelte';

  export type TabId = 'observe' | 'attribution' | 'remediate' | 'trajectory' | 'audit';

  interface Props {
    incident: IncidentDetail;
    sloConfig: SloConfig | null;
    timeseries: IncidentTimeSeries | null;
    timeseriesLoading?: boolean;
    adapters?: AdapterConfig;
    newAuditCount?: number;
    activeTab: TabId;
    onTabChange: (tab: TabId) => void;
    history: AuditEvent[];
    alerts: PlatformAlert[];
    revisions: RevisionRecord[];
    calibration: CalibrationMetrics | null;
    busy: boolean;
    onOpenPir: () => Promise<void>;
    onPatchIncident: (body: { severity?: string; status?: string; reason: string }) => Promise<void>;
    onUpdateSlo: (payload: Partial<SloConfig> & { service: string }) => Promise<void>;
    onConfirmAttribution: (body: Record<string, unknown>) => Promise<void>;
    onDeclineAttribution: (reason: string) => Promise<void>;
    onCreatePlan: (action?: string) => Promise<void>;
    onApproval: (
      decision: 'approve' | 'reject' | 'escalate',
      reason: string,
      planId?: string,
      actionId?: string
    ) => Promise<void>;
    onRequestExecuteAction: (action: RecoveryAction, idempotencyKey: string) => void;
    onExecuteAction: (
      action: RecoveryAction,
      idempotencyKey: string,
      isReplay?: boolean
    ) => Promise<Record<string, unknown> | null>;
    onVerify: (causeRemoved: boolean, symptomResolved: boolean, notes: string) => Promise<void>;
    onMeasureVerify?: () => Promise<void>;
    onCloseIncident: (summary: string) => Promise<void>;
    onRefreshHistory: () => Promise<void>;
  }

  let {
    incident,
    sloConfig,
    timeseries,
    timeseriesLoading = false,
    adapters,
    newAuditCount = 0,
    activeTab,
    onTabChange,
    history,
    alerts,
    revisions,
    calibration,
    busy,
    onOpenPir,
    onPatchIncident,
    onUpdateSlo,
    onConfirmAttribution,
    onDeclineAttribution,
    onCreatePlan,
    onApproval,
    onRequestExecuteAction,
    onExecuteAction,
    onVerify,
    onMeasureVerify,
    onCloseIncident,
    onRefreshHistory,
  }: Props = $props();

  let showSeverityEdit = $state(false);
  let newSeverity = $state<Severity>('SEV-1');
  let severityReason = $state('');

  $effect(() => {
    newSeverity = incident.severity;
  });

  const lifecycleStages: Array<{ id: string; tab: TabId }> = [
    { id: 'DETECTED', tab: 'observe' },
    { id: 'ATTRIBUTED', tab: 'attribution' },
    { id: 'PLANNING', tab: 'remediate' },
    { id: 'AWAITING_APPROVAL', tab: 'remediate' },
    { id: 'EXECUTING', tab: 'remediate' },
    { id: 'VERIFYING', tab: 'remediate' },
    { id: 'RESOLVED', tab: 'remediate' },
  ];

  const isBranchStatus = $derived(
    incident.status === 'ESCALATED' || incident.status === 'NEEDS_REVIEW'
  );

  // When ESCALATED or NEEDS_REVIEW, infer last reached normal stage so prior stages stay highlighted
  const reachedStageIndex = $derived.by(() => {
    const direct = lifecycleStages.findIndex((s) => s.id === incident.status);
    if (direct >= 0) return direct;
    if (incident.verification) return 5;
    if (incident.plan) return 2; // PLANNING
    if (incident.attribution?.object_name) return 1; // ATTRIBUTED
    return 0; // DETECTED
  });

  const tabs: Array<{ id: TabId; label: string; badge?: string; alertBadge?: boolean }> = $derived([
    { id: 'observe', label: 'Observe & Mesh' },
    {
      id: 'attribution',
      label: 'Attribution & Evidence',
      badge: incident.prompt_injection_flagged ? 'INJ' : undefined,
      alertBadge: Boolean(incident.prompt_injection_flagged),
    },
    { id: 'remediate', label: 'Remediate' },
    {
      id: 'trajectory',
      label: 'Trajectory & Guardrails',
      badge: incident.trajectory?.length ? String(incident.trajectory.length) : undefined,
    },
    {
      id: 'audit',
      label: 'Audit & Alerts',
      badge:
        newAuditCount > 0
          ? `${newAuditCount} new`
          : alerts.some((a) => a.status.toLowerCase() === 'firing')
            ? 'ALERT'
            : undefined,
      alertBadge: alerts.some((a) => a.status.toLowerCase() === 'firing') && newAuditCount === 0,
    },
  ]);

  async function saveSeverity(e: SubmitEvent) {
    e.preventDefault();
    await onPatchIncident({
      severity: newSeverity,
      reason: severityReason.trim() || 'Operator severity reassessment',
    });
    showSeverityEdit = false;
    severityReason = '';
  }
</script>

<main class="flex min-w-0 flex-1 flex-col bg-[#060908]">
  <!-- Incident Header -->
  <div class="border-b border-white/[0.08] bg-[#0A0F0D] px-6 py-4">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="min-w-0">
        <div class="flex flex-wrap items-center gap-2">
          <span class="font-mono text-sm font-bold text-emerald-300">{incident.id}</span>
          {#if incident.scenario_id}
            <span class="rounded-md border border-white/10 bg-white/[0.05] px-2 py-0.5 font-mono text-[11px] font-semibold text-stone-200">
              Scenario {incident.scenario_id}{incident.dataset ? ` · ${incident.dataset}` : ''}
            </span>
          {/if}
          <span class="rounded-md border px-2 py-0.5 font-mono text-[11px] font-bold {severityClass(incident.severity)}">
            {incident.severity}
          </span>
          <span class="rounded-md border px-2 py-0.5 font-mono text-[11px] font-semibold {statusClass(incident.status)}">
            {incident.status}
          </span>
          <ProvenanceBadge label={incident.provenance || 'implemented'} />
        </div>

        <h1 class="mt-2 font-display text-lg font-bold tracking-tight text-white">{incident.title}</h1>

        <div class="mt-1 flex flex-wrap items-center gap-3 font-mono text-xs text-stone-400">
          <span>Service: <strong class="text-stone-100">{incident.service}</strong></span>
          <span class="text-stone-600">·</span>
          <span>Detected: <strong class="text-stone-200">{formatBST(incident.created_at)}</strong></span>
          {#if incident.blast_radius?.affected_services?.length}
            <span class="text-stone-600">·</span>
            <span>Blast Radius: <strong class="text-amber-300">{incident.blast_radius.affected_services.join(', ')}</strong></span>
          {/if}
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onclick={() => (showSeverityEdit = !showSeverityEdit)}
          class="inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-[#060908] px-3 py-1.5 text-xs font-medium text-stone-200 transition-colors duration-200 hover:border-white/25 hover:text-white"
        >
          <SlidersHorizontal class="h-3.5 w-3.5" /> Edit Severity
        </button>
        <button
          type="button"
          onclick={onOpenPir}
          class="inline-flex items-center gap-1.5 rounded-xl border border-emerald-400/40 bg-emerald-400/12 px-3 py-1.5 text-xs font-semibold text-emerald-200 transition-colors duration-200 hover:bg-emerald-400/22"
          title="Preview and download Post-Incident Review Markdown"
        >
          <FileText class="h-3.5 w-3.5" /> PIR / Export MD
        </button>
      </div>
    </div>

    <!-- Inline Severity / Review Editor -->
    {#if showSeverityEdit}
      <form onsubmit={saveSeverity} class="surface-inset mt-3 flex flex-wrap items-center gap-2 rounded-xl p-2.5 text-xs">
        <select
          bind:value={newSeverity}
          aria-label="Incident severity"
          class="rounded-lg border border-white/10 bg-[#060908] px-2.5 py-1.5 font-mono text-xs text-stone-100"
        >
          <option value="SEV-1">SEV-1</option>
          <option value="SEV-2">SEV-2</option>
          <option value="SEV-3">SEV-3</option>
          <option value="UNATTRIBUTED">UNATTRIBUTED</option>
        </select>
        <input
          type="text"
          bind:value={severityReason}
          required
          placeholder="Mandatory reason for severity change..."
          class="min-w-[240px] flex-1 rounded-lg border border-white/10 bg-[#060908] px-3 py-1.5 text-xs text-stone-100 outline-none focus:border-emerald-400"
        />
        <button
          type="submit"
          disabled={busy}
          class="rounded-lg bg-emerald-400 px-3 py-1.5 font-semibold text-stone-950 hover:bg-emerald-300 disabled:opacity-50"
        >
          Update Severity
        </button>
        <button
          type="button"
          disabled={busy}
          onclick={() => {
            onPatchIncident({ status: 'NEEDS_REVIEW', reason: severityReason.trim() || 'Moved to manual review' });
            showSeverityEdit = false;
          }}
          class="rounded-lg border border-amber-400/50 bg-amber-400/12 px-3 py-1.5 font-semibold text-amber-200 hover:bg-amber-400/20"
        >
          Move to NEEDS_REVIEW
        </button>
      </form>
    {/if}

    <!-- Clickable Lifecycle Progression Metro Track (with ESCALATED / NEEDS_REVIEW branch pill) -->
    <div class="mt-3.5 flex items-center gap-1.5 overflow-x-auto pb-0.5">
      {#each lifecycleStages as stage, idx (stage.id)}
        {@const done = idx < reachedStageIndex || (isBranchStatus && idx <= reachedStageIndex)}
        {@const active = !isBranchStatus && incident.status === stage.id}
        <div class="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            onclick={() => onTabChange(stage.tab)}
            class="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-semibold transition-colors duration-200 {active
              ? 'border-emerald-400/65 bg-emerald-400/18 text-emerald-200 shadow-[0_0_16px_-4px_rgba(52,211,153,0.55)]'
              : done
                ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300/90 hover:border-emerald-400/50'
                : 'border-white/[0.08] bg-white/[0.03] text-stone-400 hover:border-white/20 hover:text-stone-200'}"
          >
            <span class="h-1.5 w-1.5 rounded-full {active ? 'bg-emerald-300' : done ? 'bg-emerald-400/80' : 'bg-stone-500'}"></span>
            {stage.id}
          </button>
          {#if idx < lifecycleStages.length - 1}
            <span class="h-px w-3 {done ? 'bg-emerald-500/50' : 'bg-white/10'}"></span>
          {/if}
        </div>
      {/each}

      {#if isBranchStatus}
        <div class="ml-2 flex shrink-0 items-center gap-1.5">
          <GitBranch class="h-3.5 w-3.5 text-amber-300" />
          <button
            type="button"
            onclick={() => onTabChange(incident.status === 'NEEDS_REVIEW' ? 'attribution' : 'remediate')}
            class="inline-flex items-center gap-1.5 rounded-full border border-amber-400/60 bg-amber-400/15 px-2.5 py-0.5 font-mono text-[11px] font-bold text-amber-200"
          >
            <AlertTriangle class="h-3 w-3" />
            {incident.status} at {lifecycleStages[reachedStageIndex]?.id}
          </button>
        </div>
      {/if}
    </div>
  </div>

  <!-- State-Driven Next Decision Card -->
  <NextActionCard
    {incident}
    {busy}
    onNavigateTab={onTabChange}
    {onConfirmAttribution}
    {onDeclineAttribution}
    {onCreatePlan}
    {onApproval}
    {onRequestExecuteAction}
    {onVerify}
    {onCloseIncident}
    {onOpenPir}
  />

  <!-- Workspace Tabs -->
  <div class="mt-4 flex items-center gap-1 overflow-x-auto border-b border-white/[0.08] bg-[#080C0A] px-5 pt-1">
    {#each tabs as tab (tab.id)}
      {@const isActive = activeTab === tab.id}
      <button
        type="button"
        onclick={() => onTabChange(tab.id)}
        class="flex shrink-0 items-center gap-1.5 border-b-2 px-4 py-2.5 text-xs font-semibold transition-colors duration-200 {isActive
          ? 'border-emerald-400 text-emerald-300'
          : 'border-transparent text-stone-300 hover:border-white/15 hover:text-white'}"
      >
        <span>{tab.label}</span>
        {#if tab.badge}
          <span
            class="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 font-mono text-[10px] font-bold {tab.alertBadge
              ? 'bg-red-500/25 text-red-200'
              : 'bg-emerald-400/15 text-emerald-200'}"
          >
            {#if tab.badge === 'INJ'}
              <AlertTriangle class="h-3 w-3" />
            {/if}
            {tab.badge}
          </span>
        {/if}
      </button>
    {/each}
  </div>

  <!-- Tab Body -->
  <div class="flex-1 overflow-y-auto p-5 lg:p-6">
    {#if activeTab === 'observe'}
      <ObserveSloTab {incident} {sloConfig} {timeseries} {timeseriesLoading} {onUpdateSlo} {busy} />
    {:else if activeTab === 'attribution'}
      <AttributionTab {incident} {onConfirmAttribution} {onDeclineAttribution} {busy} />
    {:else if activeTab === 'remediate'}
      <RemediationTab
        {incident}
        {onCreatePlan}
        {onApproval}
        {onRequestExecuteAction}
        {onExecuteAction}
        {onVerify}
        {onMeasureVerify}
        {onCloseIncident}
        {busy}
      />
    {:else if activeTab === 'trajectory'}
      <TrajectoryTab {incident} {adapters} />
    {:else if activeTab === 'audit'}
      <AuditAlertsTab {incident} {history} {alerts} {revisions} {calibration} {onRefreshHistory} />
    {/if}
  </div>
</main>
