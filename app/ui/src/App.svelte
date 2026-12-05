<script lang="ts">
  import { onMount } from 'svelte';
  import { api, ApiError, DEFAULT_SCENARIOS, getStoredToken, type RequestContext } from './lib/api';
  import type {
    AdapterConfig,
    AgentStatus,
    AuditEvent,
    AuthSession,
    AuthUser,
    AutonomyLevel,
    CalibrationMetrics,
    HealthStatus,
    IncidentDetail,
    IncidentTimeSeries,
    PirDocument,
    PipelineHealth,
    PlatformAlert,
    RecoveryAction,
    RevisionRecord,
    ScenarioInfo,
    ServiceInfo,
    SloConfig,
  } from './lib/types';
  import LoginView from './components/LoginView.svelte';
  import TopBar from './components/TopBar.svelte';
  import JudgeDemoBar from './components/JudgeDemoBar.svelte';
  import CommandCenterView, { type PanelKey } from './components/CommandCenterView.svelte';
  import AppSidebar, { type AppPage } from './components/AppSidebar.svelte';
  import IncidentsPage from './components/pages/IncidentsPage.svelte';
  import ServicesPage from './components/pages/ServicesPage.svelte';
  import ChangesPage from './components/pages/ChangesPage.svelte';
  import LogsPage from './components/pages/LogsPage.svelte';
  import AuditLogPage from './components/pages/AuditLogPage.svelte';
  import SettingsPage from './components/pages/SettingsPage.svelte';
  import AgentActivityPage from './components/pages/AgentActivityPage.svelte';
  import ChatPage from './components/pages/ChatPage.svelte';
  import MyTeamPage from './components/pages/MyTeamPage.svelte';
  import ErrorBudgetPage from './components/pages/ErrorBudgetPage.svelte';
  import { isClosedStatus } from './lib/ops';
  import IncidentWorkspace, { type TabId } from './components/IncidentWorkspace.svelte';
  import ScenarioDrawer from './components/ScenarioDrawer.svelte';
  import SafetyConfirmModal, { type SafetyConfirmPayload } from './components/SafetyConfirmModal.svelte';
  import PirModal from './components/PirModal.svelte';
  import PipelineHealthModal from './components/PipelineHealthModal.svelte';

  interface ToastNotice {
    kind: 'info' | 'success' | 'error';
    status?: number;
    code?: string;
    message: string;
    detail?: string;
  }

  let authChecking = $state(true);
  let user = $state<AuthUser | null>(null);

  let health = $state<HealthStatus>({ healthy: false, ready: false, status: 'connecting' });
  let sseConnected = $state(false);
  let adapters = $state<AdapterConfig>({ telemetry: 'fixture', reasoning: 'rules', remediation: 'simulated' });
  let agentStatus = $state<AgentStatus>({ autonomy: 'L1', kill_switch: false });

  let scenarios = $state<ScenarioInfo[]>(DEFAULT_SCENARIOS);
  let services = $state<ServiceInfo[]>([]);
  type ViewId = 'command' | 'incidents' | 'incident-list' | 'team' | 'budget' | 'ai' | 'chat' | 'services' | 'changes' | 'logs' | 'audit' | 'settings';
  let activeView = $state<ViewId>('command');
  let servicesPageSlug = $state<string | null>(null);
  let activePanel = $state<PanelKey>('services');
  let selectedServiceSlug = $state<string | null>(null);
  let incidents = $state<IncidentDetail[]>([]);

  const VALID_TABS: TabId[] = ['observe', 'attribution', 'remediate', 'trajectory', 'audit', 'chat'];

  function parseSlugPath(pathname: string): {
    view: ViewId;
    panel: PanelKey;
    serviceSlug: string | null;
    incidentId: string | null;
    tab: TabId | null;
    canonical: string;
  } {
    const clean = pathname.replace(/\/+$/, '') || '/';
    const stripped = clean.startsWith('/ui/') ? clean.slice(3) : clean === '/ui' ? '/' : clean;
    const parts = stripped.split('/').filter(Boolean);

    if (parts[0] === 'incidents' && !parts[1]) {
      return { view: 'incident-list', panel: 'services', serviceSlug: null, incidentId: null, tab: null, canonical: '/ui/incidents' };
    }
    if (parts[0] === 'services') {
      const svc = parts[1] ? decodeURIComponent(parts[1]) : null;
      return { view: 'services', panel: 'services', serviceSlug: svc, incidentId: null, tab: null, canonical: svc ? `/ui/services/${encodeURIComponent(svc)}` : '/ui/services' };
    }
    if (parts[0] === 'changes' || parts[0] === 'logs' || parts[0] === 'audit' || parts[0] === 'settings' || parts[0] === 'ai' || parts[0] === 'chat' || parts[0] === 'team' || parts[0] === 'budget') {
      return { view: parts[0], panel: 'services', serviceSlug: null, incidentId: null, tab: null, canonical: `/ui/${parts[0]}` };
    }

    if (parts[0] === 'incidents') {
      const incidentId = parts[1] ? decodeURIComponent(parts[1]) : null;
      const rawTab = parts[2] as TabId | undefined;
      const tab: TabId | null = rawTab && VALID_TABS.includes(rawTab) ? rawTab : null;
      const canonical = incidentId
        ? `/ui/incidents/${encodeURIComponent(incidentId)}/${tab ?? 'observe'}`
        : '/ui/incidents';
      return { view: 'incidents', panel: 'services', serviceSlug: null, incidentId, tab, canonical };
    }

    // Support both `/ui/services[/<svc>]` and legacy `/ui/command/services`
    const first = parts[0] === 'command' ? parts[1] : parts[0];
    const second = parts[0] === 'command' ? parts[2] : parts[1];
    const panel: PanelKey = first === 'errors' || first === 'ai' || first === 'alerts' ? first : 'services';
    const serviceSlug = panel === 'services' && second ? decodeURIComponent(second) : null;
    const canonical = serviceSlug
      ? `/ui/command/services/${encodeURIComponent(serviceSlug)}`
      : `/ui/command/${panel}`;
    return { view: 'command', panel, serviceSlug, incidentId: null, tab: null, canonical };
  }

  function navigateToSlug(path: string, replace = false) {
    if (typeof window === 'undefined') return;
    if (window.location.pathname !== path) {
      if (replace) window.history.replaceState({}, '', path);
      else window.history.pushState({}, '', path);
    }
  }

  function goToCommand(panel: PanelKey = activePanel, serviceSlug: string | null = null) {
    activeView = 'command';
    activePanel = panel;
    selectedServiceSlug = panel === 'services' ? serviceSlug : null;
    const slug =
      panel === 'services' && serviceSlug
        ? `/ui/command/services/${encodeURIComponent(serviceSlug)}`
        : `/ui/command/${panel}`;
    navigateToSlug(slug);
  }

  function goToPage(page: AppPage) {
    if (page === 'command') {
      goToCommand(activePanel);
      return;
    }
    activeView = page;
    navigateToSlug(page === 'incident-list' ? '/ui/incidents' : page === 'services' && servicesPageSlug ? `/ui/services/${encodeURIComponent(servicesPageSlug)}` : `/ui/${page}`);
    if (page === 'incident-list') void api.getIncidents().then((list) => (incidents = list)).catch(() => {});
  }

  function selectServicesPageSlug(svc: string | null) {
    servicesPageSlug = svc;
    navigateToSlug(svc ? `/ui/services/${encodeURIComponent(svc)}` : '/ui/services');
  }

  function goToIncidents(id?: string | null, tab?: TabId) {
    activeView = 'incidents';
    const targetId = id ?? selectedIncidentId ?? incidents[0]?.id ?? null;
    const targetTab = tab ?? activeTab ?? 'observe';
    activeTab = targetTab;
    if (targetId) {
      navigateToSlug(`/ui/incidents/${encodeURIComponent(targetId)}/${targetTab}`);
      if (targetId !== selectedIncidentId || !selectedIncident) {
        void selectIncident(targetId, targetTab);
      }
    } else {
      navigateToSlug('/ui/incidents');
    }
  }

  function handleTabChange(tab: TabId) {
    activeTab = tab;
    if (tab === 'audit') {
      newAuditCount = 0;
    }
    if (activeView === 'incidents' && selectedIncidentId) {
      navigateToSlug(`/ui/incidents/${encodeURIComponent(selectedIncidentId)}/${tab}`);
    }
  }
  let selectedIncidentId = $state<string | null>(null);
  let selectedIncident = $state<IncidentDetail | null>(null);
  let activeTab = $state<TabId>('observe');
  let timeseries = $state<IncidentTimeSeries | null>(null);
  let timeseriesLoading = $state(false);
  let slos = $state<SloConfig[]>([]);
  let history = $state<AuditEvent[]>([]);
  let alerts = $state<PlatformAlert[]>([]);
  let revisions = $state<RevisionRecord[]>([]);
  let calibration = $state<CalibrationMetrics | null>(null);

  let scenarioDrawerOpen = $state(false);
  let pirOpen = $state(false);
  let pirDoc = $state<PirDocument | null>(null);
  let pirLoading = $state(false);
  let pipelineHealth = $state<PipelineHealth | null>(null);
  let pipelineModalOpen = $state(false);
  let pipelineLoading = $state(false);

  // 2-Step Safety Confirmation Modal state
  let confirmOpen = $state(false);
  let confirmPayload = $state<SafetyConfirmPayload | null>(null);
  let pendingConfirmHandler = $state<((reason: string) => Promise<void>) | null>(null);

  let busy = $state(false);
  let runningScenarioId = $state<string | null>(null);
  let flashedIds = $state<string[]>([]);
  let newAuditCount = $state(0);
  let toast = $state<ToastNotice | null>(null);
  let toastTimer: ReturnType<typeof setTimeout> | null = null;

  const ctx = $derived<RequestContext>({
    actor: user?.actor_id || 'sre-oncall',
    role: user?.role || 'sre-oncall',
  });
  const activeSloConfig = $derived(
    slos.find((s) => s.service === selectedIncident?.service) ?? slos[0] ?? null
  );

  function pushToast(notice: ToastNotice, autoDismissMs = 5500) {
    toast = notice;
    if (toastTimer) clearTimeout(toastTimer);
    if (notice.kind !== 'error' && autoDismissMs > 0) {
      toastTimer = setTimeout(() => {
        toast = null;
      }, autoDismissMs);
    }
  }

  function showError(err: unknown, fallback = 'Operation failed') {
    if (err instanceof ApiError) {
      pushToast({ kind: 'error', status: err.status, code: err.code, message: err.message, detail: err.detail }, 0);
    } else if (err instanceof Error) {
      pushToast({ kind: 'error', message: err.message || fallback }, 0);
    } else {
      pushToast({ kind: 'error', message: fallback }, 0);
    }
  }

  function showSuccess(message: string, detail?: string) {
    pushToast({ kind: 'success', message, detail });
  }

  async function refreshAll() {
    const [hRes, adRes, agRes, scRes, svcRes, incRes, sloRes, alRes, revRes, phRes, calRes] = await Promise.allSettled([
      api.getHealth(),
      api.getAdapters(),
      api.getAgentStatus(),
      api.getScenarios(),
      api.getServices(),
      api.getIncidents(),
      api.getSlo(),
      api.getAlerts(),
      api.getRevisions(),
      api.getPipelineHealth(),
      api.getCalibration(),
    ]);

    if (hRes.status === 'fulfilled') health = hRes.value;
    if (adRes.status === 'fulfilled') adapters = adRes.value;
    if (agRes.status === 'fulfilled') agentStatus = agRes.value;
    if (scRes.status === 'fulfilled' && scRes.value.length > 0) scenarios = scRes.value;
    if (svcRes.status === 'fulfilled') services = svcRes.value;
    if (incRes.status === 'fulfilled') {
      incidents = incRes.value;
      if (!selectedIncidentId && incidents.length > 0) {
        await selectIncident(incidents[0].id);
      } else if (selectedIncidentId) {
        await refreshSelectedIncident(selectedIncidentId);
      }
    }
    if (sloRes.status === 'fulfilled') slos = sloRes.value;
    if (alRes.status === 'fulfilled') alerts = alRes.value;
    if (revRes.status === 'fulfilled') revisions = revRes.value;
    if (phRes.status === 'fulfilled') pipelineHealth = phRes.value;
    if (calRes.status === 'fulfilled') calibration = calRes.value;
  }

  async function refreshPipelineHealth() {
    pipelineLoading = true;
    try {
      pipelineHealth = await api.getPipelineHealth();
    } catch {
      // keep previous state
    } finally {
      pipelineLoading = false;
    }
  }

  async function refreshSelectedIncident(id: string) {
    timeseriesLoading = true;
    try {
      const [detail, hist, ts] = await Promise.all([
        api.getIncident(id),
        api.getHistory(id).catch(() => []),
        api.getIncidentTimeSeries(id).catch(() => null),
      ]);
      const prevHistLen = selectedIncident?.id === detail.id ? history.length : hist.length;
      selectedIncident = detail;
      history = hist;
      if (activeTab !== 'audit' && hist.length > prevHistLen) {
        newAuditCount += hist.length - prevHistLen;
      }
      timeseries = ts;
      incidents = incidents.map((i) => (i.id === detail.id ? detail : i));
    } catch (err) {
      showError(err, `Failed to load incident ${id}`);
    } finally {
      timeseriesLoading = false;
    }
  }

  async function selectIncident(id: string, tab?: TabId) {
    selectedIncidentId = id;
    if (tab) activeTab = tab;
    if (activeView === 'incidents') {
      navigateToSlug(`/ui/incidents/${encodeURIComponent(id)}/${activeTab}`);
    }
    await refreshSelectedIncident(id);
  }

  // Each role lands on the page answering its question (brief section 2, "Who this is for").
  function goToRoleHome(role: string, force = false) {
    const path = typeof window !== 'undefined' ? window.location.pathname.replace(/\/+$/, '') : '';
    const atDefault = path === '' || path === '/ui' || path === '/ui/command' || path === '/ui/command/services';
    if (!force && !atDefault) return;
    if (role === 'service-owner') goToPage('team');
    else if (role === 'engineering-manager') goToPage('budget');
  }

  function handleAuthenticated(session: AuthSession) {
    user = session.user;
    goToRoleHome(session.user.role, true);
    showSuccess(`Signed in as ${session.user.display_name}`, `Role: ${session.user.role}`);
    refreshAll();
  }

  async function handleLogout() {
    await api.logout();
    user = null;
    selectedIncidentId = null;
    selectedIncident = null;
    toast = null;
  }

  async function handleRunScenario(
    scenarioId: string,
    dataset?: 'corrected' | 'original' | 'advanced' | 'variant'
  ) {
    runningScenarioId = scenarioId;
    try {
      const res =
        scenarioId === 'live-mesh'
          ? await api.detectLiveIncident(ctx)
          : await api.runScenario(scenarioId, dataset, ctx);
      const list = await api.getIncidents();
      incidents = list;
      const targetId = res.incident?.id ?? list[0]?.id;
      if (targetId) {
        selectedIncidentId = targetId;
        await refreshSelectedIncident(targetId);
      }
      const [al, ag, cal] = await Promise.allSettled([
        api.getAlerts(),
        api.getAgentStatus(),
        api.getCalibration(),
      ]);
      if (al.status === 'fulfilled') alerts = al.value;
      if (ag.status === 'fulfilled') agentStatus = ag.value;
      if (cal.status === 'fulfilled') calibration = cal.value;
      showSuccess(
        scenarioId === 'live-mesh' ? 'Live mesh analysed' : `Scenario ${scenarioId} executed`,
        targetId ? `Opened ${targetId}` : undefined
      );
    } catch (err) {
      showError(err, `Failed to run scenario ${scenarioId}`);
    } finally {
      runningScenarioId = null;
    }
  }

  async function handleRunPreset(preset: {
    id: string;
    scenarioId?: string;
    dataset?: 'corrected' | 'original' | 'advanced' | 'variant';
    useFaultAdapter?: boolean;
    openTab?: TabId;
    openPipelineHealth?: boolean;
  }) {
    if (preset.openPipelineHealth) {
      pipelineModalOpen = true;
      await refreshPipelineHealth();
      return;
    }
    if (preset.useFaultAdapter && adapters.reasoning !== 'fault') {
      await handleAdapterChange({ reasoning: 'fault' });
    }
    if (preset.scenarioId) {
      await handleRunScenario(preset.scenarioId, preset.dataset);
      goToIncidents(selectedIncidentId, preset.openTab ?? 'observe');
    }
  }

  async function handleAutonomyChange(level: AutonomyLevel) {
    busy = true;
    try {
      agentStatus = await api.setAutonomy(level, ctx);
      showSuccess(`Autonomy updated to ${agentStatus.autonomy}`);
    } catch (err) {
      showError(err, 'Failed to change autonomy level');
    } finally {
      busy = false;
    }
  }

  function requestKillSwitch() {
    confirmPayload = {
      kind: 'kill_switch',
      title: 'Confirm Global Agent Kill Switch',
      subtitle: 'Immediately drops autonomy globally to L0 and halts all automated remediation.',
      target: 'POST /agent/kill-switch',
      scope: 'Global · All Agents → L0',
      actorName: user?.display_name || ctx.actor,
      actorRole: ctx.role,
      requireReason: true,
      defaultReason: `Emergency kill switch invoked by ${user?.display_name || ctx.actor}`,
      confirmLabel: 'ACTIVATE KILL SWITCH (L0)',
    };
    pendingConfirmHandler = async (reason: string) => {
      busy = true;
      try {
        agentStatus = await api.triggerKillSwitch(reason, ctx);
        confirmOpen = false;
        showSuccess('KILL SWITCH ACTIVATED — Autonomy dropped to L0', reason);
        if (selectedIncidentId) await refreshSelectedIncident(selectedIncidentId);
        alerts = await api.getAlerts().catch(() => alerts);
      } catch (err) {
        confirmOpen = false;
        showError(err, 'Failed to activate kill switch');
      } finally {
        busy = false;
      }
    };
    confirmOpen = true;
  }

  function requestExecuteAction(action: RecoveryAction, idempotencyKey: string) {
    confirmPayload = {
      kind: 'execute_action',
      title: 'Confirm Remediation Action Execution',
      subtitle: 'Verify target, idempotency class, and operator role before applying control-plane action.',
      target: `${action.action} → ${action.target}`,
      scope: selectedIncident?.service || 'service-mesh',
      idempotencyClass: action.idempotency_class,
      idempotencyKey,
      reversible: action.reversible,
      actorName: user?.display_name || ctx.actor,
      actorRole: ctx.role,
      requireReason: false,
      confirmLabel: 'Confirm & Execute Action',
    };
    pendingConfirmHandler = async () => {
      confirmOpen = false;
      await handleExecuteAction(action, idempotencyKey, false);
    };
    confirmOpen = true;
  }

  function requestResetDemo() {
    confirmPayload = {
      kind: 'reset_demo',
      title: 'Confirm Demo State Reset & Re-Seed',
      subtitle: 'Wipes all stored incidents, audit events, outbox items, and idempotency keys, then seeds clean baseline scenarios.',
      target: 'POST /admin/reset?seed=true',
      scope: 'Database Store · Clean Checkpoint Reset',
      actorName: user?.display_name || ctx.actor,
      actorRole: ctx.role,
      requireReason: false,
      confirmLabel: 'Reset & Seed Clean Demo State',
    };
    pendingConfirmHandler = async () => {
      busy = true;
      try {
        await api.resetDemoState(true, ctx);
        confirmOpen = false;
        selectedIncidentId = null;
        selectedIncident = null;
        await refreshAll();
        showSuccess('Demo state reset & seeded cleanly', 'Ready for judge checkpoint walkthrough');
      } catch (err) {
        confirmOpen = false;
        showError(err, 'Failed to reset demo state');
      } finally {
        busy = false;
      }
    };
    confirmOpen = true;
  }

  async function handleAdapterChange(next: Partial<AdapterConfig>) {
    busy = true;
    try {
      adapters = await api.updateAdapters(next, ctx);
      showSuccess(
        'Adapters swapped live',
        `tel:${adapters.telemetry} · ai:${adapters.reasoning}${adapters.reasoning === 'llm' && adapters.llm_model ? `(${adapters.llm_model})` : ''} · rem:${adapters.remediation}`
      );
    } catch (err) {
      showError(err, 'Failed to swap adapters');
    } finally {
      busy = false;
    }
  }

  async function handleUpdateSlo(payload: Partial<SloConfig> & { service: string }) {
    busy = true;
    try {
      await api.updateSlo(payload, ctx);
      slos = await api.getSlo().catch(() => slos);
      if (selectedIncidentId) await refreshSelectedIncident(selectedIncidentId);
      showSuccess(`SLO recomputed for ${payload.service}`, `Objective=${payload.objective}%`);
    } catch (err) {
      showError(err, 'Failed to update SLO config');
    } finally {
      busy = false;
    }
  }

  async function handlePatchIncident(body: { severity?: string; status?: string; reason: string }) {
    if (!selectedIncidentId) return;
    busy = true;
    try {
      await api.patchIncident(selectedIncidentId, body, ctx);
      await refreshSelectedIncident(selectedIncidentId);
      showSuccess(`Updated ${selectedIncidentId}`, body.reason);
    } catch (err) {
      showError(err, 'Failed to update incident');
    } finally {
      busy = false;
    }
  }

  async function handleConfirmAttribution(body: Record<string, unknown>) {
    if (!selectedIncidentId) return;
    busy = true;
    try {
      await api.submitAttribution(selectedIncidentId, { ...body, confirm: true }, ctx);
      await refreshSelectedIncident(selectedIncidentId);
      showSuccess('Attribution confirmed', 'cause_attributed recorded');
    } catch (err) {
      showError(err, 'Failed to confirm attribution');
    } finally {
      busy = false;
    }
  }

  async function handleDeclineAttribution(reason: string) {
    if (!selectedIncidentId) return;
    busy = true;
    try {
      await api.submitAttribution(selectedIncidentId, { confirm: false, reason }, ctx);
      await refreshSelectedIncident(selectedIncidentId);
      showSuccess('Attribution declined → NEEDS_REVIEW', reason);
    } catch (err) {
      showError(err, 'Failed to decline attribution');
    } finally {
      busy = false;
    }
  }

  async function handleCreatePlan(action?: string) {
    if (!selectedIncidentId) return;
    busy = true;
    try {
      const target =
        selectedIncident?.attribution?.object_kind && selectedIncident?.attribution?.object_name
          ? `${selectedIncident.attribution.object_kind}/${selectedIncident.attribution.object_name}`
          : selectedIncident?.service || 'payments-api';
      const ladder = action || 'roll_back';
      const attr = selectedIncident?.attribution;
      // A config roll back goes through Git (revert PR), never a direct cluster change:
      // the self-heal gate refuses out-of-band edits that the GitOps controller would undo.
      const gitopsRevert =
        ladder === 'roll_back' && attr?.field && attr?.previous_value && attr?.object_name && attr?.change_event;
      // A fix the AI listed as an option is created exactly as the AI wrote it (same key, all fields).
      const opt = selectedIncident?.plan_options?.options?.find((o) => o.ladder_level === ladder && o.idempotency_key);
      const actionBody = opt
        ? {
            ladder_level: opt.ladder_level,
            action: opt.action,
            target: opt.target,
            idempotency_key: opt.idempotency_key,
            parameters: opt.parameters ?? {},
            compensation_action: opt.compensation_action ?? undefined,
          }
        : gitopsRevert
        ? {
            ladder_level: 'roll_back',
            action: 'open_revert_pr',
            target,
            idempotency_key: `revert-${attr!.object_name}-${attr!.change_event}`,
            parameters: {
              field: attr!.field,
              from_value: attr!.current_value ?? '',
              to_value: attr!.previous_value,
              commit_sha: attr!.change_event,
            },
            compensation_action: 'close_revert_pr',
          }
        : { ladder_level: ladder, action: ladder, target };
      await api.createPlan(
        selectedIncidentId,
        {
          actions: [actionBody],
          rationale: gitopsRevert
            ? `Operator-initiated GitOps revert of ${attr!.change_event}`
            : `Operator-initiated ${ladder} plan`,
        },
        ctx
      );
      await refreshSelectedIncident(selectedIncidentId);
      showSuccess('Remediation plan created');
    } catch (err) {
      showError(err, 'Failed to create plan');
    } finally {
      busy = false;
    }
  }

  async function handleApproval(
    decision: 'approve' | 'reject' | 'escalate',
    reason: string,
    planId?: string,
    actionId?: string
  ) {
    if (!selectedIncidentId) return;
    busy = true;
    try {
      await api.submitApproval(
        selectedIncidentId,
        { plan_id: planId, action_id: actionId, decision, reason },
        ctx
      );
      await refreshSelectedIncident(selectedIncidentId);
      showSuccess(`Plan ${decision}d`, reason);
    } catch (err) {
      showError(err, `Failed to ${decision} plan`);
    } finally {
      busy = false;
    }
  }

  async function handleExecuteAction(
    action: RecoveryAction,
    idempotencyKey: string,
    isReplay = false
  ): Promise<Record<string, unknown> | null> {
    if (!selectedIncidentId || !selectedIncident?.plan) return null;
    busy = true;
    try {
      const res = await api.executeAction(
        selectedIncidentId,
        {
          plan_id: selectedIncident.plan.plan_id,
          action_id: action.action_id,
          action: action.action,
          target: action.target,
          idempotency_key: idempotencyKey,
        },
        ctx
      );
      await refreshSelectedIncident(selectedIncidentId);
      alerts = await api.getAlerts().catch(() => alerts);
      showSuccess(
        isReplay || res.replayed || res.action_replayed
          ? `Idempotent replay verified (200 OK · ${idempotencyKey})`
          : `Action ${action.action} executed (200 OK)`
      );
      return res;
    } catch (err) {
      showError(err, 'Action execution blocked');
      await refreshSelectedIncident(selectedIncidentId);
      return null;
    } finally {
      busy = false;
    }
  }

  async function handleVerify(causeRemoved: boolean, symptomResolved: boolean, notes: string) {
    if (!selectedIncidentId) return;
    busy = true;
    try {
      const verified = causeRemoved && symptomResolved;
      await api.submitVerification(
        selectedIncidentId,
        { verified, cause_removed: causeRemoved, symptom_resolved: symptomResolved, notes },
        ctx
      );
      await refreshSelectedIncident(selectedIncidentId);
      showSuccess(verified ? 'Recovery verified' : 'Returned to planning');
    } catch (err) {
      showError(err, 'Verification failed');
    } finally {
      busy = false;
    }
  }

  async function handleMeasureVerify() {
    if (!selectedIncidentId) return;
    busy = true;
    try {
      const res = await api.measureVerification(selectedIncidentId, ctx);
      await refreshSelectedIncident(selectedIncidentId);
      if (res.verified) showSuccess('Measured: cause removed and symptom resolved');
      else if (res.cause_removed) showSuccess('Measured: cause removed, symptom persists - held load-shedding step proposed');
      else showSuccess('Measured: cause still present - returned to planning');
    } catch (err) {
      showError(err, 'Measured verification unavailable');
    } finally {
      busy = false;
    }
  }

  async function handleDismissIncident(reason: string) {
    if (!selectedIncidentId) return;
    busy = true;
    try {
      await api.dismissIncident(selectedIncidentId, reason, ctx);
      await refreshSelectedIncident(selectedIncidentId);
      incidents = await api.getIncidents();
      showSuccess(`Incident ${selectedIncidentId} dismissed`);
    } catch (err) {
      showError(err, 'Failed to dismiss incident');
    } finally {
      busy = false;
    }
  }

  async function handleCloseIncident(summary: string) {
    if (!selectedIncidentId) return;
    busy = true;
    try {
      await api.closeIncident(
        selectedIncidentId,
        { recovery_summary: summary, budget_consumed_pct: selectedIncident?.slo?.error_budget_consumed_pct ?? 0 },
        ctx
      );
      await refreshSelectedIncident(selectedIncidentId);
      showSuccess(`Incident ${selectedIncidentId} closed`);
    } catch (err) {
      showError(err, 'Incident closure refused');
    } finally {
      busy = false;
    }
  }

  async function handleOpenPir() {
    if (!selectedIncidentId) return;
    pirOpen = true;
    pirLoading = true;
    try {
      pirDoc = await api.getIncidentPir(selectedIncidentId);
    } catch (err) {
      showError(err, 'Failed to load PIR');
    } finally {
      pirLoading = false;
    }
  }

  async function handleDownloadPir() {
    if (!selectedIncidentId) return;
    try {
      const md = await api.fetchIncidentPirMarkdown(selectedIncidentId);
      const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `pir-${selectedIncidentId}.md`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showSuccess(`Downloaded pir-${selectedIncidentId}.md`);
    } catch (err) {
      showError(err, 'Failed to export PIR');
    }
  }

  onMount(() => {
    const syncFromUrl = (canonicalize = false) => {
      const parsed = parseSlugPath(window.location.pathname);
      activeView = parsed.view;
      activePanel = parsed.panel;
      if (parsed.view === 'services') servicesPageSlug = parsed.serviceSlug;
      else selectedServiceSlug = parsed.serviceSlug;
      if (parsed.tab) activeTab = parsed.tab;
      if (parsed.incidentId) {
        selectedIncidentId = parsed.incidentId;
        if (user) void refreshSelectedIncident(parsed.incidentId);
      }
      if (canonicalize) {
        navigateToSlug(parsed.canonical, true);
      }
    };
    syncFromUrl(true);
    const onPopState = () => syncFromUrl(false);
    window.addEventListener('popstate', onPopState);

    // Keyboard shortcut: Ctrl+K / Cmd+K opens Scenario Drawer, ESC closes modals
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (user) scenarioDrawerOpen = !scenarioDrawerOpen;
      } else if (e.key === 'Escape') {
        scenarioDrawerOpen = false;
        pirOpen = false;
        pipelineModalOpen = false;
        confirmOpen = false;
      }
    };
    window.addEventListener('keydown', onKeyDown);

    // Check existing session token
    (async () => {
      const token = getStoredToken();
      if (token) {
        try {
          user = await api.getMe();
          authChecking = false;
          goToRoleHome(user.role);
          void refreshAll();
          return;
        } catch {
          user = null;
        }
      }
      authChecking = false;
    })();

    // Live SSE stream subscription
    let es: EventSource | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    function connectSse() {
      try {
        es = new EventSource('/events');
        es.onopen = () => (sseConnected = true);
        es.onmessage = () => {
          if (!user) return;
          const prevMap = new Map(incidents.map((i) => [i.id, `${i.status}:${i.updated_at}`]));
          api
            .getIncidents()
            .then((list) => {
              const changed = list
                .filter((i) => prevMap.get(i.id) !== `${i.status}:${i.updated_at}`)
                .map((i) => i.id);
              incidents = list;
              if (changed.length > 0) {
                flashedIds = changed;
                setTimeout(() => {
                  flashedIds = [];
                }, 1600);
              }
            })
            .catch(() => {});
          api.getAlerts().then((al) => (alerts = al)).catch(() => {});
          api.getAgentStatus().then((ag) => (agentStatus = ag)).catch(() => {});
          if (selectedIncidentId) refreshSelectedIncident(selectedIncidentId);
        };
        es.onerror = () => {
          sseConnected = false;
          es?.close();
          reconnectTimer = setTimeout(connectSse, 4000);
        };
      } catch {
        sseConnected = false;
      }
    }
    connectSse();

    const healthInterval = setInterval(() => {
      if (!user) return;
      api.getHealth().then((h) => (health = h)).catch(() => {});
      api.getPipelineHealth().then((p) => (pipelineHealth = p)).catch(() => {});
    }, 15000);

    return () => {
      window.removeEventListener('popstate', onPopState);
      window.removeEventListener('keydown', onKeyDown);
      es?.close();
      if (reconnectTimer) clearTimeout(reconnectTimer);
      clearInterval(healthInterval);
    };
  });
</script>

{#if authChecking}
  <div class="flex min-h-screen items-center justify-center bg-[#060908] font-mono text-xs text-stone-400">
    Verifying operator session...
  </div>
{:else if !user}
  <LoginView onAuthenticated={handleAuthenticated} />
{:else}
  <div class="flex min-h-screen flex-col bg-[#060908] text-stone-100">
    <TopBar
      {user}
      activeView={activeView === 'command' ? 'command' : 'incidents'}
      onViewChange={(v) => (v === 'command' ? goToCommand(activePanel) : goToPage('incident-list'))}
      onLogout={handleLogout}
      {agentStatus}
      onAutonomyChange={handleAutonomyChange}
      onRequestKillSwitch={requestKillSwitch}
      {adapters}
      onAdapterChange={handleAdapterChange}
      {health}
      {pipelineHealth}
      onOpenPipelineHealth={() => {
        pipelineModalOpen = true;
        refreshPipelineHealth();
      }}
      onOpenScenarioDrawer={() => (scenarioDrawerOpen = true)}
      onRequestResetDemo={requestResetDemo}
      {sseConnected}
      {busy}
    />

    <JudgeDemoBar
      {runningScenarioId}
      {busy}
      onRequestResetDemo={requestResetDemo}
      onRequestKillSwitch={requestKillSwitch}
      onRunPreset={handleRunPreset}
    />

    <!-- Main Commander Layout: Centralized Command Center OR Two-Pane Incident Workspace -->
    <div class="flex min-h-0 flex-1 flex-col lg:flex-row">
      <AppSidebar
        active={activeView}
        activeIncidents={incidents.filter((i) => !isClosedStatus(i.status)).length}
        onNavigate={goToPage}
      />
      <div class="flex min-w-0 flex-1 flex-col">
    {#if activeView === 'command'}
      <CommandCenterView
        {user}
        {activePanel}
        {selectedServiceSlug}
        onPanelChange={(p) => goToCommand(p)}
        onSelectServiceSlug={(svc) => goToCommand('services', svc)}
        {services}
        {incidents}
        {slos}
        {alerts}
        {revisions}
        {calibration}
        {agentStatus}
        {adapters}
        {health}
        {pipelineHealth}
        onAdapterChange={handleAdapterChange}
        onSelectIncident={(id, tab) => goToIncidents(id, tab)}
        onRunScenario={async (id, ds) => {
          await handleRunScenario(id, ds);
          goToIncidents(selectedIncidentId, 'observe');
        }}
        onOpenScenarioDrawer={() => (scenarioDrawerOpen = true)}
        onOpenPipelineHealth={() => {
          pipelineModalOpen = true;
          refreshPipelineHealth();
        }}
        onRefresh={refreshAll}
      />
    {:else if activeView === 'incident-list'}
      <IncidentsPage
        {incidents}
        {busy}
        onOpen={(id) => goToIncidents(id, 'observe')}
        onDetectLive={async () => {
          await handleRunScenario('live-mesh');
          goToIncidents(selectedIncidentId, 'observe');
        }}
        onOpenScenarios={() => (scenarioDrawerOpen = true)}
      />
    {:else if activeView === 'services'}
      <ServicesPage
        {incidents}
        owners={Object.fromEntries(services.map((s) => [s.name, s.owner]))}
        selected={servicesPageSlug}
        onSelect={selectServicesPageSlug}
        onOpenIncident={(id) => goToIncidents(id, 'observe')}
      />
    {:else if activeView === 'ai'}
      <AgentActivityPage onOpenIncident={(id) => goToIncidents(id, 'trajectory')} />
    {:else if activeView === 'team' && user}
      <MyTeamPage
        {user}
        {incidents}
        onOpenIncident={(id, tab) => goToIncidents(id, tab ?? 'observe')}
        onOpenService={(svc) => {
          activeView = 'services';
          selectServicesPageSlug(svc);
        }}
      />
    {:else if activeView === 'budget'}
      <ErrorBudgetPage onOpenIncident={(id) => goToIncidents(id, 'observe')} />
    {:else if activeView === 'chat'}
      <ChatPage
        onOpenIncident={(id) => goToIncidents(id, 'observe')}
        onOpenService={(svc) => {
          activeView = 'services';
          selectServicesPageSlug(svc);
        }}
      />
    {:else if activeView === 'changes'}
      <ChangesPage />
    {:else if activeView === 'logs'}
      <LogsPage services={services.map((s) => s.name)} />
    {:else if activeView === 'audit'}
      <AuditLogPage onOpenIncident={(id) => goToIncidents(id, 'audit')} />
    {:else if activeView === 'settings'}
      <SettingsPage
        {adapters}
        {agentStatus}
        {busy}
        onAdapterChange={handleAdapterChange}
        onAutonomyChange={handleAutonomyChange}
        onRequestKillSwitch={requestKillSwitch}
        onRequestResetDemo={requestResetDemo}
      />
    {:else}
    <!-- Single incident: one column, with a way back to the full list -->
    <div class="flex min-h-0 flex-1 flex-col">
      <div class="flex items-center gap-3 border-b border-white/[0.06] px-5 py-2 text-xs">
        <button type="button" onclick={() => goToPage('incident-list')} class="text-sky-300 hover:underline">← All incidents</button>
        {#if incidents.length > 1 && selectedIncidentId}
          {@const idx = incidents.findIndex((i) => i.id === selectedIncidentId)}
          <span class="text-stone-500">{idx + 1} of {incidents.length}</span>
          <button type="button" disabled={idx <= 0} onclick={() => goToIncidents(incidents[idx - 1].id)} class="text-stone-300 hover:text-white disabled:opacity-30">Previous</button>
          <button type="button" disabled={idx < 0 || idx >= incidents.length - 1} onclick={() => goToIncidents(incidents[idx + 1].id)} class="text-stone-300 hover:text-white disabled:opacity-30">Next</button>
        {/if}
      </div>

      {#if selectedIncident}
        <IncidentWorkspace
          incident={selectedIncident}
          sloConfig={activeSloConfig}
          {timeseries}
          {timeseriesLoading}
          {adapters}
          {newAuditCount}
          {activeTab}
          onTabChange={handleTabChange}
          {history}
          {alerts}
          {revisions}
          {calibration}
          {busy}
          onOpenPir={handleOpenPir}
          onPatchIncident={handlePatchIncident}
          onUpdateSlo={handleUpdateSlo}
          onConfirmAttribution={handleConfirmAttribution}
          onDeclineAttribution={handleDeclineAttribution}
          onCreatePlan={handleCreatePlan}
          onApproval={handleApproval}
          onRequestExecuteAction={requestExecuteAction}
          onExecuteAction={handleExecuteAction}
          onVerify={handleVerify}
          onMeasureVerify={handleMeasureVerify}
          onDismissIncident={handleDismissIncident}
          onCloseIncident={handleCloseIncident}
          onRefreshHistory={() => (selectedIncidentId ? refreshSelectedIncident(selectedIncidentId) : Promise.resolve())}
        />
      {:else}
        <main class="flex flex-1 flex-col items-center justify-center p-8 text-center">
          <div class="surface-card max-w-lg rounded-3xl p-8 shadow-2xl">
            <div class="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl border border-emerald-400/35 bg-emerald-400/10 text-emerald-300">
              <svg class="h-6 w-6" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <path d="M12 3c4 4 6 7 6 10a6 6 0 1 1-12 0c0-3 2-6 6-10z" />
                <path d="M12 9v8" stroke-opacity="0.7" />
              </svg>
            </div>
            <h2 class="font-display text-lg font-bold text-white">Service Mesh Incident Commander</h2>
            <p class="mt-2 text-xs leading-relaxed text-stone-400">
              Select an active incident from the left queue or open the Scenario Runner (<span class="font-mono text-emerald-300">Ctrl+K</span>) to execute Scenarios A–R and Variants.
            </p>
            <button
              type="button"
              onclick={() => (scenarioDrawerOpen = true)}
              class="mt-5 rounded-xl bg-emerald-400 px-4 py-2 font-display text-xs font-bold text-stone-950 transition hover:bg-emerald-300"
            >
              + Open Scenario Runner &amp; Judge Demo
            </button>
          </div>
        </main>
      {/if}
    </div>
    {/if}
      </div>
    </div>

    <!-- Floating Bottom-Right Toast Notification -->
    {#if toast}
      <div
        role={toast.kind === 'error' ? 'alert' : 'status'}
        aria-live={toast.kind === 'error' ? 'assertive' : 'polite'}
        class="fixed right-4 bottom-4 z-50 max-w-md rounded-xl border p-3.5 text-xs shadow-2xl backdrop-blur-md {toast.kind === 'error'
          ? 'border-red-500/50 bg-[#1A0D12]/95 text-red-100'
          : 'border-emerald-500/40 bg-[#0D1A16]/95 text-emerald-100'}"
      >
        <div class="flex items-start justify-between gap-3">
          <div class="space-y-1">
            <div class="flex flex-wrap items-center gap-1.5">
              {#if toast.status}
                <span class="rounded bg-red-500/25 px-1.5 py-0.5 font-mono text-[10px] font-bold">HTTP {toast.status}</span>
              {/if}
              {#if toast.code}
                <span class="rounded border border-red-400/40 bg-red-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold">{toast.code}</span>
              {/if}
              <span class="font-semibold">{toast.message}</span>
            </div>
            {#if toast.detail}
              <p class="text-[11px] opacity-80">{toast.detail}</p>
            {/if}
          </div>
          <button type="button" onclick={() => (toast = null)} class="font-mono text-xs opacity-60 hover:opacity-100">✕</button>
        </div>
      </div>
    {/if}

    <!-- Modals & Drawers -->
    <ScenarioDrawer
      open={scenarioDrawerOpen}
      {scenarios}
      {runningScenarioId}
      {busy}
      onClose={() => (scenarioDrawerOpen = false)}
      onRunScenario={handleRunScenario}
      onRunPreset={handleRunPreset}
    />

    <SafetyConfirmModal
      open={confirmOpen}
      payload={confirmPayload}
      {busy}
      onCancel={() => (confirmOpen = false)}
      onConfirm={(reason) => (pendingConfirmHandler ? pendingConfirmHandler(reason) : Promise.resolve())}
    />

    <PirModal
      open={pirOpen}
      pir={pirDoc}
      loading={pirLoading}
      onClose={() => (pirOpen = false)}
      onDownload={handleDownloadPir}
    />

    <PipelineHealthModal
      open={pipelineModalOpen}
      {pipelineHealth}
      loading={pipelineLoading}
      onClose={() => (pipelineModalOpen = false)}
      onRefresh={refreshPipelineHealth}
    />
  </div>
{/if}
