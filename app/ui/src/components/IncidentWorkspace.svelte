<script lang="ts">
  import type {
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
    onApproval: (decision: 'approve' | 'reject' | 'escalate', reason: string, planId?: string, actionId?: string) => Promise<void>;
    onRequestExecuteAction: (action: RecoveryAction, idempotencyKey: string) => void;
    onExecuteAction: (action: RecoveryAction, idempotencyKey: string, isReplay?: boolean) => Promise<Record<string, unknown> | null>;
    onVerify: (causeRemoved: boolean, symptomResolved: boolean, notes: string) => Promise<void>;
    onCloseIncident: (summary: string) => Promise<void>;
    onRefreshHistory: () => Promise<void>;
  }

  let {
    incident,
    sloConfig,
    timeseries,
    timeseriesLoading = false,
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
    onCloseIncident,
    onRefreshHistory,
  }: Props = $props();

  let showSeverityEdit = $state(false);
  let newSeverity = $state<Severity>('SEV-1');
  let severityReason = $state('Operator severity reassessment');

  $effect(() => {
    newSeverity = incident.severity;
  });

  const lifecycleStages = [
    'DETECTED',
    'ATTRIBUTED',
    'PLANNING',
    'AWAITING_APPROVAL',
    'EXECUTING',
    'VERIFYING',
    'RESOLVED',
  ];

  const currentStageIndex = $derived(lifecycleStages.indexOf(incident.status));

  const tabs: Array<{ id: TabId; label: string; badge?: string }> = $derived([
    { id: 'observe', label: 'Observe & Mesh' },
    {
      id: 'attribution',
      label: 'Attribution & Evidence',
      badge: incident.prompt_injection_flagged ? '⚠ INJ' : undefined,
    },
    { id: 'remediate', label: 'Plan, Safety & Remediate' },
    {
      id: 'trajectory',
      label: 'Agent Trajectory & Guardrails',
      badge: incident.trajectory?.length ? String(incident.trajectory.length) : undefined,
    },
    {
      id: 'audit',
      label: 'Audit Trail & Alerts',
      badge: alerts.some((a) => a.status.toLowerCase() === 'firing') ? 'ALERT' : undefined,
    },
  ]);

  async function saveSeverity(e: SubmitEvent) {
    e.preventDefault();
    await onPatchIncident({ severity: newSeverity, reason: severityReason });
    showSeverityEdit = false;
  }
</script>

<main class="flex min-w-0 flex-1 flex-col bg-[#060908]">
  <!-- Incident Header -->
  <div class="border-b border-white/[0.075] bg-[#0A0F0D] px-6 py-4">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="min-w-0">
        <div class="flex flex-wrap items-center gap-2">
          <span class="font-mono text-sm font-bold text-emerald-300">{incident.id}</span>
          {#if incident.scenario_id}
            <span class="rounded-md border border-white/10 bg-white/[0.04] px-2 py-0.5 font-mono text-[10px] font-semibold text-stone-200">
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
          <button
            type="button"
            onclick={() => (showSeverityEdit = !showSeverityEdit)}
            class="rounded-lg border border-white/10 bg-[#060908] px-2.5 py-0.5 text-[10px] font-medium text-stone-300 transition hover:border-white/25 hover:text-white"
          >
            Edit Severity / Review
          </button>
          <button
            type="button"
            onclick={onOpenPir}
            class="rounded-lg border border-emerald-400/40 bg-emerald-400/12 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-200 transition hover:bg-emerald-400/22"
            title="Preview and download Post-Incident Review Markdown"
          >
            📄 PIR / Export MD
          </button>
        </div>

        <h1 class="mt-2 font-display text-lg font-bold tracking-tight text-white">{incident.title}</h1>

        <div class="mt-1 flex flex-wrap items-center gap-3 font-mono text-[11px] text-stone-400">
          <span>Service: <strong class="text-stone-200">{incident.service}</strong></span>
          <span class="text-stone-700">·</span>
          <span>Detected: <strong class="text-stone-200">{formatBST(incident.created_at)}</strong></span>
          {#if incident.blast_radius?.affected_services?.length}
            <span class="text-stone-700">·</span>
            <span>Blast Radius: <strong class="text-amber-300">{incident.blast_radius.affected_services.join(', ')}</strong></span>
          {/if}
        </div>
      </div>
    </div>

    <!-- Inline Severity / Review Editor -->
    {#if showSeverityEdit}
      <form onsubmit={saveSeverity} class="surface-inset mt-3 flex flex-wrap items-center gap-2 rounded-xl p-2.5 text-xs">
        <select
          bind:value={newSeverity}
          class="rounded-lg border border-white/10 bg-[#060908] px-2.5 py-1 font-mono text-xs text-stone-100"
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
          class="min-w-[240px] flex-1 rounded-lg border border-white/10 bg-[#060908] px-3 py-1 text-xs text-stone-100 outline-none focus:border-emerald-400"
        />
        <button
          type="submit"
          disabled={busy}
          class="rounded-lg bg-emerald-400 px-3 py-1 font-semibold text-stone-950 hover:bg-emerald-300 disabled:opacity-50"
        >
          Update Severity
        </button>
        <button
          type="button"
          disabled={busy}
          onclick={() => {
            onPatchIncident({ status: 'NEEDS_REVIEW', reason: severityReason });
            showSeverityEdit = false;
          }}
          class="rounded-lg border border-amber-400/50 bg-amber-400/12 px-3 py-1 font-semibold text-amber-200 hover:bg-amber-400/20"
        >
          Move to NEEDS_REVIEW
        </button>
      </form>
    {/if}

    <!-- Lifecycle Progression Metro Track -->
    <div class="mt-3.5 flex items-center gap-1.5 overflow-x-auto pb-0.5">
      {#each lifecycleStages as stage, idx (stage)}
        {@const done = currentStageIndex >= 0 && idx < currentStageIndex}
        {@const active = incident.status === stage}
        <div class="flex shrink-0 items-center gap-1.5">
          <span
            class="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-semibold transition {active
              ? 'border-emerald-400/60 bg-emerald-400/18 text-emerald-200 shadow-[0_0_16px_-4px_rgba(52,211,153,0.55)]'
              : done
                ? 'border-emerald-500/25 bg-emerald-500/10 text-emerald-300/80'
                : 'border-white/[0.06] bg-white/[0.02] text-stone-500'}"
          >
            <span class="h-1.5 w-1.5 rounded-full {active ? 'bg-emerald-300' : done ? 'bg-emerald-400/70' : 'bg-stone-600'}"></span>
            {stage}
          </span>
          {#if idx < lifecycleStages.length - 1}
            <span class="h-px w-3 {done ? 'bg-emerald-500/50' : 'bg-white/10'}"></span>
          {/if}
        </div>
      {/each}
    </div>
  </div>

  <!-- Workspace Tabs -->
  <div class="flex items-center gap-1 overflow-x-auto border-b border-white/[0.075] bg-[#080C0A] px-5 pt-2">
    {#each tabs as tab (tab.id)}
      {@const isActive = activeTab === tab.id}
      <button
        type="button"
        onclick={() => onTabChange(tab.id)}
        class="flex shrink-0 items-center gap-1.5 border-b-2 px-4 py-2.5 text-xs font-semibold transition {isActive
          ? 'border-emerald-400 text-emerald-300'
          : 'border-transparent text-stone-400 hover:border-white/15 hover:text-stone-200'}"
      >
        <span>{tab.label}</span>
        {#if tab.badge}
          <span
            class="rounded-md px-1.5 py-0.5 font-mono text-[9px] font-bold {tab.badge.includes('INJ') || tab.badge === 'ALERT'
              ? 'bg-red-500/25 text-red-300'
              : 'bg-white/[0.08] text-stone-300'}"
          >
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
        {onCloseIncident}
        {busy}
      />
    {:else if activeTab === 'trajectory'}
      <TrajectoryTab {incident} />
    {:else if activeTab === 'audit'}
      <AuditAlertsTab {incident} {history} {alerts} {revisions} {calibration} {onRefreshHistory} />
    {/if}
  </div>
</main>
