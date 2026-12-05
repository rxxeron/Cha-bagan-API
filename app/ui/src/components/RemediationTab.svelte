<script lang="ts">
  import {
    AlertTriangle,
    ArrowUpRight,
    CheckCircle2,
    ChevronDown,
    ChevronRight,
    Clock,
    Lock,
    Play,
    RotateCcw,
    ShieldAlert,
    ShieldCheck,
    XCircle,
  } from 'lucide-svelte';
  import type { IncidentDetail, RecoveryAction } from '../lib/types';
  import { formatBST, RECOVERY_LADDER } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';
  import GitOpsPanel from './GitOpsPanel.svelte';
  import AgentWorkFeed from './AgentWorkFeed.svelte';
  import PlanOptionsCard from './PlanOptionsCard.svelte';

  interface Props {
    incident: IncidentDetail;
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
    onDismissIncident?: (reason: string) => Promise<void>;
    busy: boolean;
  }

  let {
    incident,
    onCreatePlan,
    onApproval,
    onRequestExecuteAction,
    onExecuteAction,
    onVerify,
    onMeasureVerify,
    onCloseIncident,
    onDismissIncident,
    busy,
  }: Props = $props();

  const plan = $derived(incident.plan);
  const primaryAction = $derived(plan?.actions?.[0] ?? null);
  const gates = $derived(plan?.safety_gates ?? []);
  const blockedGates = $derived(gates.filter((g) => !g.passed && g.status !== 'pending'));
  const passedGates = $derived(gates.filter((g) => g.passed));

  let approvalReason = $state('');
  let customIdempotencyKey = $state('');
  let lastExecResponse = $state<Record<string, unknown> | null>(null);
  let lastExecWasReplay = $state(false);

  // Default verification checkboxes to UNCHECKED until explicitly verified
  let causeRemoved = $state(false);
  let symptomResolved = $state(false);
  let verifyNotes = $state('');
  let closureSummary = $state('');

  // Allow expanding completed steps
  let expandedSteps = $state<Record<string, boolean>>({});

  $effect(() => {
    const _id = incident.id;
    lastExecResponse = null;
    lastExecWasReplay = false;
    expandedSteps = {};
    if (primaryAction) {
      customIdempotencyKey =
        primaryAction.idempotency_key || `${plan?.plan_id ?? 'PLAN'}-${primaryAction.action_id}`;
    }
    causeRemoved = Boolean(incident.verification?.cause_removed);
    symptomResolved = Boolean(incident.verification?.symptom_resolved);
    verifyNotes = incident.verification?.notes ?? '';
    closureSummary = '';
  });

  // Map backend action names (e.g. open_revert_pr) to recovery ladder rung keys
  function matchesRung(rungKey: string): boolean {
    if (!plan) return false;
    const names = [plan.recommended_action, ...(plan.actions?.map((a) => a.action) ?? [])]
      .filter(Boolean)
      .map((s) => String(s).toLowerCase());
    return names.some((n) => {
      if (n === rungKey) return true;
      if (rungKey === 'roll_back' && (n.includes('revert') || n.includes('rollback'))) return true;
      if (rungKey === 'retry_backoff' && n.includes('retry')) return true;
      if (rungKey === 'refresh_resync' && (n.includes('refresh') || n.includes('resync'))) return true;
      if (rungKey === 'circuit_break' && n.includes('circuit')) return true;
      if (rungKey === 'fall_back' && n.includes('fallback')) return true;
      if (rungKey === 'quarantine' && (n.includes('quarantine') || n.includes('cordon') || n.includes('drain'))) return true;
      if (rungKey === 'escalate' && n.includes('escalat')) return true;
      return false;
    });
  }

  // Determine current active step (1..6)
  const isApproved = $derived(plan?.status === 'APPROVED' || plan?.status === 'EXECUTED' || Boolean(plan?.approved_by));
  const isExecuted = $derived(
    plan?.status === 'EXECUTED' ||
      Boolean(primaryAction?.executed_at) ||
      incident.status === 'VERIFYING' ||
      incident.status === 'RESOLVED'
  );
  const isVerified = $derived(Boolean(incident.verification?.verified) || incident.status === 'RESOLVED');
  const isClosed = $derived(incident.status === 'RESOLVED' || incident.status === 'DISMISSED');
  const hasCounterTelemetry = $derived(incident.has_counter_telemetry !== false);
  let dismissReason = $state('');

  const currentStep = $derived.by((): number => {
    if (!plan) return 1;
    if (isClosed) return 6;
    if (isVerified) return 6;
    if (isExecuted) return 5;
    if (isApproved) return 4;
    return 3; // Gates shown at step 2, Approval active at step 3
  });

  function toggleStep(key: string) {
    expandedSteps = { ...expandedSteps, [key]: !expandedSteps[key] };
  }

  async function runExecute(action: RecoveryAction, isReplay = false) {
    const key = customIdempotencyKey.trim() || action.idempotency_key || `key-${action.action_id}`;
    const res = await onExecuteAction(action, key, isReplay);
    if (res) {
      lastExecResponse = res;
      lastExecWasReplay = Boolean(isReplay || res.replayed || res.action_replayed);
    }
  }

  function idempotencyBadge(cls: string): string {
    if (cls === 'idempotent') return 'bg-emerald-400/15 text-emerald-300 border-emerald-400/40';
    if (cls === 'irreversible') return 'bg-red-500/15 text-red-300 border-red-500/40';
    return 'bg-amber-400/15 text-amber-200 border-amber-400/40';
  }
</script>

<div class="space-y-4">
  <!-- Step 1: Recovery Ladder & Plan -->
  <section class="surface-card rounded-xl p-5">
    <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2.5">
        <span
          class="flex h-6 w-6 items-center justify-center rounded-full font-mono text-xs font-bold {plan
            ? 'bg-emerald-400/20 text-emerald-300'
            : 'bg-white/10 text-white'}"
        >
          {#if plan}<CheckCircle2 class="h-4 w-4" />{:else}1{/if}
        </span>
        <div>
          <h3 class="font-display text-sm font-bold text-stone-100">
            1. Recovery Ladder &amp; Plan
          </h3>
          <p class="text-xs text-stone-400">
            Least → most invasive. Highlighted rung matches the active plan.
          </p>
        </div>
      </div>
      <div class="flex items-center gap-2">
        {#if plan}
          <ProvenanceBadge label={plan.provenance || 'proposed'} />
          <span class="rounded-md border border-white/10 bg-[#060908] px-2 py-0.5 font-mono text-[11px] font-bold text-stone-200">
            {plan.plan_id} · {plan.status}
          </span>
        {/if}
        <button
          type="button"
          disabled={busy || isClosed}
          onclick={() => onCreatePlan()}
          class="rounded-xl border border-emerald-400/45 bg-emerald-400/15 px-3 py-1.5 text-xs font-semibold text-emerald-200 transition-colors duration-200 hover:bg-emerald-400/25 disabled:opacity-40"
        >
          {plan ? 'Refresh Plan' : '+ Generate Plan'}
        </button>
      </div>
    </div>

    <div class="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
      {#each RECOVERY_LADDER as rung, idx (rung.key)}
        {@const active = matchesRung(rung.key)}
        <button
          type="button"
          disabled={busy || isClosed}
          onclick={() => onCreatePlan(rung.key)}
          class="flex flex-col justify-between rounded-xl border p-2.5 text-left transition-colors duration-200 {active
            ? 'border-emerald-400/75 bg-emerald-400/15 text-emerald-100 shadow-[0_0_18px_-6px_rgba(52,211,153,0.5)]'
            : 'border-white/[0.08] bg-[#060908] text-stone-300 hover:border-white/25 hover:text-white'}"
        >
          <div class="flex items-center justify-between gap-1">
            <span class="font-mono text-[11px] text-stone-400">0{idx + 1}</span>
            {#if active}
              <span class="rounded bg-emerald-400/25 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-200">SELECTED</span>
            {/if}
          </div>
          <span class="mt-1.5 font-mono text-xs font-bold">{rung.label}</span>
          <span class="mt-1 font-mono text-[10px] text-stone-400 uppercase">{rung.invasiveness}</span>
        </button>
      {/each}
    </div>

    {#if incident.plan_options && incident.plan_options.options.length > 1}
      <PlanOptionsCard options={incident.plan_options} current={incident.plan_options.options.find((o) => o.action === plan?.actions?.[0]?.action)?.ladder_level ?? null} {busy} onChoose={(lvl) => onCreatePlan(lvl)} />
    {/if}

    {#if plan && plan.actions.length > 0}
      <div class="mt-3 space-y-2">
        {#each plan.actions as act (act.action_id)}
          <div class="surface-inset flex flex-wrap items-center justify-between gap-2 rounded-xl px-3.5 py-2.5">
            <div class="flex flex-wrap items-center gap-2">
              <span class="font-mono text-xs font-bold text-stone-200">{act.action_id}</span>
              <span class="rounded-md bg-emerald-400/15 px-2 py-0.5 font-mono text-xs font-bold text-emerald-300">
                {act.action}
              </span>
              <span class="font-mono text-xs text-stone-200">→ {act.target}</span>
            </div>
            <div class="flex items-center gap-1.5">
              <span class="rounded-md border px-2 py-0.5 font-mono text-[11px] {idempotencyBadge(act.idempotency_class)}">
                {act.idempotency_class}
              </span>
              <span class="rounded-md border border-white/10 bg-[#0A0F0D] px-2 py-0.5 font-mono text-[11px] text-stone-300">
                {act.reversible ? 'reversible' : 'non-reversible'}
              </span>
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </section>

  {#if !plan}
    <div class="surface-card rounded-xl border-dashed p-6 text-center text-sm text-stone-400">
      Generate a plan above to evaluate the 8 safety gates and unlock approval.
    </div>
  {:else}
    <!-- Step 2: 8-Link Chain-of-Responsibility Safety Gates -->
    <section class="surface-card rounded-xl p-5">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2.5">
          <span
            class="flex h-6 w-6 items-center justify-center rounded-full font-mono text-xs font-bold {blockedGates.length > 0
              ? 'bg-red-500/20 text-red-300'
              : 'bg-emerald-400/20 text-emerald-300'}"
          >
            {#if blockedGates.length > 0}<ShieldAlert class="h-4 w-4" />{:else}<ShieldCheck class="h-4 w-4" />{/if}
          </span>
          <div>
            <h3 class="font-display text-sm font-bold text-stone-100">
              2. Safety Gate Evaluation ({gates.length} gates)
            </h3>
            <p class="text-xs text-stone-400">
              {passedGates.length} passed · {blockedGates.length} blocked · {gates.filter((g) => g.status === 'pending').length} pending approval
            </p>
          </div>
        </div>
      </div>

      {#if gates.length === 0}
        <div class="surface-inset rounded-xl p-3 text-xs text-stone-400">
          Safety gate evaluation will populate on plan refresh.
        </div>
      {:else}
        <div class="grid grid-cols-1 gap-2 md:grid-cols-2">
          {#each gates as gate, gIdx (gate.gate)}
            {@const isPending = !gate.passed && gate.status === 'pending'}
            <div
              class="flex items-start justify-between gap-2.5 rounded-xl border p-3 text-xs {gate.passed
                ? 'border-white/[0.07] bg-[#060908]'
                : isPending
                  ? 'border-amber-400/40 bg-amber-400/[0.06]'
                  : 'border-red-500/50 bg-red-950/25'}"
            >
              <div class="min-w-0">
                <div class="flex items-center gap-1.5 font-semibold {gate.passed ? 'text-stone-100' : isPending ? 'text-amber-200' : 'text-red-200'}">
                  <span class="font-mono text-[11px] text-stone-400">#{gIdx + 1}</span>
                  <span>{gate.label}</span>
                </div>
                <div class="mt-0.5 text-xs leading-relaxed {gate.passed ? 'text-stone-400' : isPending ? 'text-amber-200/90' : 'text-red-200/90'}">
                  {gate.reason}
                </div>
              </div>
              <span
                class="inline-flex shrink-0 items-center gap-1 rounded-md border px-2 py-0.5 font-mono text-[11px] font-bold uppercase {gate.passed
                  ? 'border-emerald-400/40 bg-emerald-400/15 text-emerald-300'
                  : isPending
                    ? 'border-amber-400/45 bg-amber-400/15 text-amber-200'
                    : 'border-red-500/50 bg-red-500/20 text-red-200'}"
              >
                {#if gate.passed}
                  <CheckCircle2 class="h-3 w-3" /> PASS
                {:else if isPending}
                  <Clock class="h-3 w-3" /> PENDING
                {:else}
                  <ShieldAlert class="h-3 w-3" /> BLOCK
                {/if}
              </span>
            </div>
          {/each}
        </div>
      {/if}
    </section>

    <!-- Step 3: Human Approval -->
    <section
      class="surface-card rounded-xl p-5 {currentStep === 3 ? 'border-emerald-400/40' : ''}"
    >
      <button
        type="button"
        onclick={() => toggleStep('approve')}
        class="flex w-full items-center justify-between gap-2 text-left"
      >
        <div class="flex items-center gap-2.5">
          <span
            class="flex h-6 w-6 items-center justify-center rounded-full font-mono text-xs font-bold {isApproved
              ? 'bg-emerald-400/20 text-emerald-300'
              : currentStep === 3
                ? 'bg-amber-400/20 text-amber-200'
                : 'bg-white/10 text-stone-400'}"
          >
            {#if isApproved}<CheckCircle2 class="h-4 w-4" />{:else}3{/if}
          </span>
          <div>
            <h3 class="font-display text-sm font-bold text-stone-100">3. Operator Approval</h3>
            <p class="text-xs text-stone-400">
              {#if isApproved}
                Approved by <span class="font-mono text-emerald-300">{plan.approved_by || 'operator'}</span>
              {:else if plan.status === 'ESCALATED'}
                Plan escalated — create a fresh plan to resume
              {:else if blockedGates.length > 0}
                Blocked by safety gate: {blockedGates[0].label}
              {:else}
                Review gates above and approve, reject, or escalate
              {/if}
            </p>
          </div>
        </div>
        {#if isApproved}
          <span class="inline-flex items-center gap-1 text-xs text-stone-400">
            {#if expandedSteps.approve}<ChevronDown class="h-4 w-4" />{:else}<ChevronRight class="h-4 w-4" />{/if}
          </span>
        {/if}
      </button>

      {#if !isApproved || expandedSteps.approve}
        <div class="mt-3.5 space-y-2.5 border-t border-white/[0.08] pt-3.5">
          {#if plan.status === 'ESCALATED'}
            <div class="flex items-center gap-2 rounded-xl border border-amber-400/35 bg-amber-400/10 px-3.5 py-2.5 text-xs text-amber-200">
              <AlertTriangle class="h-4 w-4 shrink-0" />
              <span>This plan is escalated. Refresh or select a recovery rung in Step 1 to propose a new plan.</span>
            </div>
          {:else}
            <input
              type="text"
              bind:value={approvalReason}
              placeholder="Optional note for audit trail..."
              class="w-full rounded-xl border border-white/10 bg-[#060908] px-3 py-2 text-xs text-stone-100 outline-none focus:border-emerald-400"
            />
            <div class="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy || isApproved || blockedGates.length > 0}
                onclick={() =>
                  onApproval(
                    'approve',
                    approvalReason.trim() || 'Verified attribution and safety gates',
                    plan.plan_id,
                    primaryAction?.action_id
                  )
                }
                class="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-3.5 py-2 text-xs font-bold text-stone-950 transition-colors duration-200 hover:bg-emerald-300 disabled:opacity-40"
              >
                <CheckCircle2 class="h-3.5 w-3.5" /> Approve Plan
              </button>
              <button
                type="button"
                disabled={busy || isApproved}
                onclick={() =>
                  onApproval(
                    'reject',
                    approvalReason.trim() || 'Plan rejected by operator',
                    plan.plan_id,
                    primaryAction?.action_id
                  )
                }
                class="inline-flex items-center gap-1.5 rounded-xl border border-red-500/50 bg-red-500/12 px-3 py-2 text-xs font-semibold text-red-300 transition-colors duration-200 hover:bg-red-500/20 disabled:opacity-40"
              >
                <XCircle class="h-3.5 w-3.5" /> Reject
              </button>
              <button
                type="button"
                disabled={busy || isApproved}
                onclick={() =>
                  onApproval(
                    'escalate',
                    approvalReason.trim() || 'Escalated for manual intervention',
                    plan.plan_id,
                    primaryAction?.action_id
                  )
                }
                class="inline-flex items-center gap-1.5 rounded-xl border border-amber-400/50 bg-amber-400/12 px-3 py-2 text-xs font-semibold text-amber-200 transition-colors duration-200 hover:bg-amber-400/20 disabled:opacity-40"
              >
                <ArrowUpRight class="h-3.5 w-3.5" /> Escalate
              </button>
            </div>
          {/if}
        </div>
      {/if}
    </section>

    <!-- Step 4: Idempotent Action Execution -->
    {#if primaryAction}
      <section
        class="surface-card rounded-xl p-5 {currentStep === 4 ? 'border-emerald-400/40' : ''} {!isApproved ? 'opacity-60' : ''}"
      >
        <button
          type="button"
          onclick={() => toggleStep('execute')}
          class="flex w-full items-center justify-between gap-2 text-left"
        >
          <div class="flex items-center gap-2.5">
            <span
              class="flex h-6 w-6 items-center justify-center rounded-full font-mono text-xs font-bold {isExecuted
                ? 'bg-emerald-400/20 text-emerald-300'
                : isApproved
                  ? 'bg-amber-400/20 text-amber-200'
                  : 'bg-white/10 text-stone-400'}"
            >
              {#if isExecuted}<CheckCircle2 class="h-4 w-4" />{:else if !isApproved}<Lock class="h-3.5 w-3.5" />{:else}4{/if}
            </span>
            <div>
              <h3 class="font-display text-sm font-bold text-stone-100">4. Idempotent Execution</h3>
              <p class="text-xs text-stone-400">
                {#if isExecuted}
                  Executed {primaryAction.executed_at ? formatBST(primaryAction.executed_at, true) : ''}
                {:else if !isApproved}
                  Unlocks after Step 3 approval
                {:else}
                  Ready to execute <span class="font-mono text-stone-200">{primaryAction.action}</span> with idempotency key
                {/if}
              </p>
            </div>
          </div>
          {#if isExecuted}
            <span class="text-xs text-stone-400">
              {#if expandedSteps.execute}<ChevronDown class="h-4 w-4" />{:else}<ChevronRight class="h-4 w-4" />{/if}
            </span>
          {/if}
        </button>

        {#if (isApproved && !isExecuted) || expandedSteps.execute}
          <div class="mt-3.5 space-y-2.5 border-t border-white/[0.08] pt-3.5">
            <div class="flex flex-wrap items-center gap-2">
              <input
                type="text"
                bind:value={customIdempotencyKey}
                aria-label="Idempotency key"
                placeholder="idempotency_key"
                disabled={!isApproved}
                class="min-w-[200px] flex-1 rounded-xl border border-white/10 bg-[#060908] px-3 py-2 font-mono text-xs text-emerald-200 outline-none focus:border-emerald-400 disabled:opacity-50"
              />
              <button
                type="button"
                disabled={busy || !isApproved || blockedGates.length > 0}
                onclick={() =>
                  onRequestExecuteAction(
                    primaryAction,
                    customIdempotencyKey.trim() || primaryAction.idempotency_key || `key-${primaryAction.action_id}`
                  )
                }
                class="inline-flex items-center gap-1.5 rounded-xl bg-amber-400 px-3.5 py-2 text-xs font-bold text-stone-950 transition-colors duration-200 hover:bg-amber-300 disabled:opacity-40"
              >
                <Play class="h-3.5 w-3.5" /> Execute Action
              </button>
              <button
                type="button"
                disabled={busy || !isExecuted}
                onclick={() => runExecute(primaryAction, true)}
                class="inline-flex items-center gap-1.5 rounded-xl border border-emerald-400/45 bg-emerald-400/12 px-3 py-2 text-xs font-semibold text-emerald-200 transition-colors duration-200 hover:bg-emerald-400/22 disabled:opacity-40"
                title="Re-send the same idempotency key to verify 200 action_replayed without duplicate side effects"
              >
                <RotateCcw class="h-3.5 w-3.5" /> Replay Test
              </button>
            </div>

            {#if lastExecResponse}
              <div
                class="rounded-xl border p-3 font-mono text-xs {lastExecWasReplay
                  ? 'border-sky-400/45 bg-sky-950/25 text-sky-200'
                  : 'border-emerald-400/45 bg-emerald-950/25 text-emerald-200'}"
              >
                <div class="font-bold">
                  {lastExecWasReplay
                    ? '200 OK — Idempotent replay (side effect not applied twice)'
                    : '200 OK — Action executed'}
                </div>
                <pre class="mt-1 max-h-28 overflow-auto text-[11px] opacity-90">{JSON.stringify(lastExecResponse, null, 2)}</pre>
              </div>
            {/if}
          </div>
        {/if}
      </section>
    {/if}

    <!-- GitOps PR status and human merge (role + approval code enforced by the server) -->
    <AgentWorkFeed incidentId={incident.id} {busy} />
    <GitOpsPanel incidentId={incident.id} canMerge={true} />

    <!-- Step 5 & 6: Verification & Human-Only Closure -->
    <div class="grid grid-cols-1 gap-4 md:grid-cols-2">
      <section
        class="surface-card rounded-xl p-5 {currentStep === 5 ? 'border-emerald-400/40' : ''} {!isExecuted ? 'opacity-60' : ''}"
      >
        <div class="mb-3 flex items-center gap-2.5">
          <span
            class="flex h-6 w-6 items-center justify-center rounded-full font-mono text-xs font-bold {isVerified
              ? 'bg-emerald-400/20 text-emerald-300'
              : isExecuted
                ? 'bg-amber-400/20 text-amber-200'
                : 'bg-white/10 text-stone-400'}"
          >
            {#if isVerified}<CheckCircle2 class="h-4 w-4" />{:else if !isExecuted}<Lock class="h-3.5 w-3.5" />{:else}5{/if}
          </span>
          <h3 class="font-display text-sm font-bold text-stone-100">5. Recovery Verification</h3>
        </div>
        <div class="space-y-2.5 text-xs">
          {#if onMeasureVerify && hasCounterTelemetry}
            <button
              type="button"
              disabled={busy || !isExecuted || isClosed}
              onclick={() => onMeasureVerify?.()}
              title="R12: measure cause_removed and symptom_resolved from counter telemetry over the hold window"
              class="w-full rounded-xl border border-sky-400/45 bg-sky-400/15 px-3 py-2 text-xs font-bold text-sky-200 transition-colors duration-200 hover:bg-sky-400/25 disabled:opacity-40"
            >
              Measure from telemetry
            </button>
            {#if incident.verification?.notes && incident.verification?.post_burn_rate != null}
              <p class="rounded-lg border border-white/10 bg-[#060908] px-3 py-2 font-mono text-[11px] leading-relaxed text-stone-300">
                <span class="mr-1 rounded bg-sky-400/15 px-1.5 py-0.5 text-sky-200">measured</span>
                {incident.verification.notes}
              </p>
            {/if}
            <p class="text-[11px] text-stone-400">Or record the operator's own judgement:</p>
          {:else if onMeasureVerify}
            <p class="rounded-lg border border-amber-400/25 bg-amber-400/10 px-3 py-2 text-[11px] leading-relaxed text-amber-200">
              Recorded 5-min snapshot (no post-fix counter telemetry). Tick <span class="font-mono">cause_removed</span> and <span class="font-mono">symptom_resolved</span> below to record operator-asserted verification.
            </p>
          {/if}
          <label class="flex cursor-pointer items-center gap-2 text-stone-200">
            <input type="checkbox" bind:checked={causeRemoved} disabled={!isExecuted || isClosed} class="h-4 w-4 accent-emerald-400" />
            <span class="font-mono">cause_removed</span>
            <span class="text-stone-400">(control-plane fixed)</span>
          </label>
          <label class="flex cursor-pointer items-center gap-2 text-stone-200">
            <input type="checkbox" bind:checked={symptomResolved} disabled={!isExecuted || isClosed} class="h-4 w-4 accent-emerald-400" />
            <span class="font-mono">symptom_resolved</span>
            <span class="text-stone-400">(SLI &amp; burn healthy)</span>
          </label>
          <input
            type="text"
            bind:value={verifyNotes}
            disabled={!isExecuted || isClosed}
            placeholder="Verification notes..."
            class="w-full rounded-xl border border-white/10 bg-[#060908] px-3 py-2 text-xs text-stone-100 outline-none focus:border-emerald-400 disabled:opacity-50"
          />
          <button
            type="button"
            disabled={busy || !isExecuted || isClosed}
            onclick={() =>
              onVerify(
                causeRemoved,
                symptomResolved,
                verifyNotes.trim() ||
                  (causeRemoved && symptomResolved
                    ? 'Edge SLI recovered below burn threshold; control-plane diff reverted.'
                    : 'Symptom persists; returning to planning.')
              )
            }
            class="w-full rounded-xl border border-emerald-400/45 bg-emerald-400/15 px-3 py-2 text-xs font-bold text-emerald-200 transition-colors duration-200 hover:bg-emerald-400/25 disabled:opacity-40"
          >
            {causeRemoved && symptomResolved ? 'Record Verified' : 'Return to Planning'}
          </button>
        </div>
      </section>

      <section
        class="surface-card rounded-xl p-5 {currentStep === 6 && !isClosed ? 'border-emerald-400/40' : ''} {!isVerified ? 'opacity-60' : ''}"
      >
        <div class="mb-2 flex items-center justify-between gap-2">
          <div class="flex items-center gap-2.5">
            <span
              class="flex h-6 w-6 items-center justify-center rounded-full font-mono text-xs font-bold {isClosed
                ? 'bg-emerald-400/20 text-emerald-300'
                : isVerified
                  ? 'bg-amber-400/20 text-amber-200'
                  : 'bg-white/10 text-stone-400'}"
            >
              {#if isClosed}<CheckCircle2 class="h-4 w-4" />{:else if !isVerified}<Lock class="h-3.5 w-3.5" />{:else}6{/if}
            </span>
            <h3 class="font-display text-sm font-bold text-stone-100">6. Human-Only Closure</h3>
          </div>
          <span
            class="rounded-md px-2 py-0.5 font-mono text-[11px] font-semibold {isVerified
              ? 'bg-emerald-400/15 text-emerald-300'
              : 'bg-amber-400/15 text-amber-200'}"
          >
            {isClosed ? 'CLOSED' : isVerified ? 'VERIFIED' : 'UNVERIFIED'}
          </span>
        </div>
        <p class="mb-2.5 text-xs text-stone-400">
          Agents can never close incidents. Requires verified recovery above.
        </p>
        <input
          type="text"
          bind:value={closureSummary}
          disabled={!isVerified || isClosed}
          placeholder="Closure summary..."
          class="mb-2.5 w-full rounded-xl border border-white/10 bg-[#060908] px-3 py-2 text-xs text-stone-100 outline-none focus:border-emerald-400 disabled:opacity-50"
        />
        <button
          type="button"
          disabled={busy || !isVerified || isClosed}
          onclick={() =>
            onCloseIncident(closureSummary.trim() || 'Incident verified and closed by human operator.')
          }
          class="w-full rounded-xl px-3 py-2 text-xs font-bold transition-colors duration-200 disabled:opacity-40 {isVerified && !isClosed
            ? 'bg-emerald-400 text-stone-950 hover:bg-emerald-300'
            : 'border border-white/15 bg-[#060908] text-stone-300'}"
        >
          {isClosed ? 'Incident Closed' : 'Close Incident (Human-Only)'}
        </button>
        {#if onDismissIncident && !isClosed}
          <div class="mt-4 space-y-2 border-t border-white/10 pt-3">
            <p class="text-xs text-stone-400">
              Not a real incident? Dismiss it without remediation (false alarm, duplicate, test). It leaves the active
              list; its history stays in the audit trail.
            </p>
            <label class="sr-only" for="dismiss-reason">Reason for dismissing</label>
            <input
              id="dismiss-reason"
              type="text"
              bind:value={dismissReason}
              disabled={busy}
              placeholder="Reason (required), e.g. duplicate of a test run"
              class="w-full rounded-xl border border-white/10 bg-[#060908] px-3 py-2 text-xs text-stone-100 outline-none focus:border-amber-400 disabled:opacity-50"
            />
            <button
              type="button"
              disabled={busy || dismissReason.trim().length < 3}
              onclick={() => onDismissIncident?.(dismissReason.trim())}
              class="w-full rounded-xl border border-amber-400/45 bg-amber-400/10 px-3 py-2 text-xs font-bold text-amber-200 transition-colors duration-200 hover:bg-amber-400/20 disabled:opacity-40"
            >
              Dismiss incident (Human-Only)
            </button>
          </div>
        {/if}
        {#if incident.status === 'DISMISSED'}
          <p class="mt-3 text-xs text-amber-200">This incident was dismissed by a human. Its history is kept.</p>
        {/if}
      </section>
    </div>
  {/if}
</div>
