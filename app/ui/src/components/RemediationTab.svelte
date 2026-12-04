<script lang="ts">
  import type { IncidentDetail, RecoveryAction } from '../lib/types';
  import { formatBST, RECOVERY_LADDER } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';

  interface Props {
    incident: IncidentDetail;
    onCreatePlan: (action?: string) => Promise<void>;
    onApproval: (decision: 'approve' | 'reject' | 'escalate', reason: string, planId?: string, actionId?: string) => Promise<void>;
    onRequestExecuteAction: (action: RecoveryAction, idempotencyKey: string) => void;
    onExecuteAction: (action: RecoveryAction, idempotencyKey: string, isReplay?: boolean) => Promise<Record<string, unknown> | null>;
    onVerify: (causeRemoved: boolean, symptomResolved: boolean, notes: string) => Promise<void>;
    onCloseIncident: (summary: string) => Promise<void>;
    busy: boolean;
  }

  let {
    incident,
    onCreatePlan,
    onApproval,
    onRequestExecuteAction,
    onExecuteAction,
    onVerify,
    onCloseIncident,
    busy,
  }: Props = $props();

  const plan = $derived(incident.plan);
  const primaryAction = $derived(plan?.actions?.[0] ?? null);

  let approvalReason = $state('Verified attribution & safety gates');
  let customIdempotencyKey = $state('');
  let lastExecResponse = $state<Record<string, unknown> | null>(null);
  let lastExecWasReplay = $state(false);

  let causeRemoved = $state(true);
  let symptomResolved = $state(true);
  let verifyNotes = $state('Edge SLI recovered below burn threshold; control-plane diff reverted.');
  let closureSummary = $state('Incident verified and closed by human operator.');

  $effect(() => {
    if (primaryAction) {
      customIdempotencyKey = primaryAction.idempotency_key || `${plan?.plan_id ?? 'PLAN'}-${primaryAction.action_id}`;
    }
    if (incident.verification) {
      causeRemoved = incident.verification.cause_removed;
      symptomResolved = incident.verification.symptom_resolved;
    }
  });

  async function runExecute(action: RecoveryAction, isReplay = false) {
    const key = customIdempotencyKey.trim() || action.idempotency_key || `key-${action.action_id}`;
    const res = await onExecuteAction(action, key, isReplay);
    if (res) {
      lastExecResponse = res;
      lastExecWasReplay = Boolean(isReplay || res.replayed || res.action_replayed);
    }
  }

  function idempotencyBadge(cls: string): string {
    if (cls === 'idempotent') return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40';
    if (cls === 'irreversible') return 'bg-red-500/15 text-red-300 border-red-500/40';
    return 'bg-amber-500/15 text-amber-300 border-amber-500/40';
  }
</script>

<div class="space-y-4">
  <!-- Ordered Recovery Ladder -->
  <div class="rounded-lg border border-slate-800 bg-[#0f1623] p-4">
    <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
      <div>
        <h3 class="text-xs font-bold uppercase tracking-wider text-slate-300">
          Ordered Recovery Ladder (Least → Most Invasive)
        </h3>
        <p class="mt-0.5 text-[11px] text-slate-400">
          Auto-execution is permitted only for idempotent, reversible actions that pass every safety gate.
        </p>
      </div>
      <button
        type="button"
        disabled={busy}
        onclick={() => onCreatePlan()}
        class="rounded-md border border-cyan-500/50 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-300 transition hover:bg-cyan-500/25 disabled:opacity-40"
      >
        + Generate / Refresh Plan
      </button>
    </div>

    <div class="grid grid-cols-2 gap-1.5 sm:grid-cols-4 lg:grid-cols-7">
      {#each RECOVERY_LADDER as rung (rung.key)}
        {@const active =
          plan?.recommended_action === rung.key ||
          plan?.actions?.some((a) => a.action === rung.key)}
        <button
          type="button"
          disabled={busy}
          onclick={() => onCreatePlan(rung.key)}
          class="flex flex-col justify-between rounded-md border p-2 text-left transition {active
            ? 'border-cyan-400 bg-cyan-500/15 text-cyan-100 shadow-[0_0_12px_rgba(6,182,212,0.2)]'
            : 'border-slate-800 bg-slate-950/60 text-slate-400 hover:border-slate-700 hover:text-slate-200'}"
        >
          <span class="font-mono text-[11px] font-bold">{rung.label}</span>
          <span class="mt-1 font-mono text-[9px] uppercase text-slate-500">{rung.invasiveness}</span>
        </button>
      {/each}
    </div>
  </div>

  {#if !plan}
    <div class="rounded-lg border border-dashed border-slate-800 bg-slate-900/40 p-6 text-center text-xs text-slate-400">
      No remediation plan generated yet. Click <span class="font-mono text-cyan-300">+ Generate / Refresh Plan</span> above.
    </div>
  {:else}
    <!-- Safety Gate Checklist + Plan Actions -->
    <div class="grid grid-cols-1 gap-4 xl:grid-cols-12">
      <!-- Chain-of-Responsibility Safety Gate Checklist -->
      <div class="rounded-lg border border-slate-800 bg-[#0f1623] p-4 xl:col-span-5">
        <div class="mb-3 flex items-center justify-between">
          <h3 class="text-xs font-bold uppercase tracking-wider text-slate-300">
            Chain-of-Responsibility Safety Gates
          </h3>
          <span class="font-mono text-[10px] text-slate-400">{plan.plan_id}</span>
        </div>

        {#if plan.safety_gates.length === 0}
          <div class="rounded border border-slate-800 bg-slate-950/50 p-3 text-xs text-slate-500">
            No safety gate evaluations reported on this plan.
          </div>
        {:else}
          <div class="space-y-1.5">
            {#each plan.safety_gates as gate (gate.gate)}
              <div
                class="flex items-start justify-between gap-2 rounded-md border p-2.5 text-xs {gate.passed
                  ? 'border-slate-800/80 bg-slate-950/50'
                  : 'border-red-500/40 bg-red-950/20'}"
              >
                <div class="min-w-0">
                  <div class="font-mono font-semibold {gate.passed ? 'text-slate-200' : 'text-red-300'}">
                    {gate.label}
                  </div>
                  <div class="mt-0.5 text-[11px] {gate.passed ? 'text-slate-400' : 'text-red-200/90'}">
                    {gate.reason}
                  </div>
                </div>
                <span
                  class="shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase {gate.passed
                    ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
                    : 'border-red-500/50 bg-red-500/20 text-red-300'}"
                >
                  {gate.passed ? 'PASS' : 'BLOCK'}
                </span>
              </div>
            {/each}
          </div>
        {/if}
      </div>

      <!-- Plan Approval & Execution + Idempotency Replay -->
      <div class="space-y-4 xl:col-span-7">
        <div class="rounded-lg border border-slate-800 bg-[#0f1623] p-4">
          <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 class="text-xs font-bold uppercase tracking-wider text-slate-300">
                Remediation Actions &amp; Approval
              </h3>
              {#if plan.summary}
                <p class="mt-0.5 text-xs text-slate-400">{plan.summary}</p>
              {/if}
            </div>
            <div class="flex items-center gap-1.5">
              <ProvenanceBadge label={plan.provenance || 'proposed'} />
              <span class="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-[10px] font-bold text-cyan-300">
                PLAN: {plan.status}
              </span>
            </div>
          </div>

          {#each plan.actions as act (act.action_id)}
            <div class="mb-3 rounded-md border border-slate-800 bg-slate-950/70 p-3">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <span class="font-mono text-xs font-bold text-slate-100">{act.action_id}</span>
                  <span class="rounded bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[11px] font-bold text-cyan-300">
                    {act.action}
                  </span>
                  <span class="font-mono text-xs text-slate-300">→ {act.target}</span>
                </div>
                <div class="flex items-center gap-1.5">
                  <span class="rounded border px-1.5 py-0.5 font-mono text-[10px] {idempotencyBadge(act.idempotency_class)}">
                    {act.idempotency_class}
                  </span>
                  <span class="rounded border border-slate-700 bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                    {act.reversible ? 'reversible' : 'non-reversible'}
                  </span>
                </div>
              </div>
              {#if act.description}
                <p class="mt-1.5 text-xs text-slate-400">{act.description}</p>
              {/if}
              {#if act.outcome}
                <div class="mt-2 rounded bg-emerald-500/10 px-2 py-1 font-mono text-[11px] text-emerald-300">
                  Outcome: {act.outcome} {act.executed_at ? `(${formatBST(act.executed_at, true)})` : ''}
                </div>
              {/if}
            </div>
          {/each}

          <!-- Approval Controls -->
          <div class="space-y-2 border-t border-slate-800 pt-3">
            <input
              type="text"
              bind:value={approvalReason}
              placeholder="Approval / rejection / escalation reason..."
              class="w-full rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500"
            />
            <div class="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onclick={() => onApproval('approve', approvalReason, plan.plan_id, primaryAction?.action_id)}
                class="rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-40"
              >
                ✓ Approve Plan
              </button>
              <button
                type="button"
                disabled={busy}
                onclick={() => onApproval('reject', approvalReason, plan.plan_id, primaryAction?.action_id)}
                class="rounded-md border border-red-500/60 bg-red-500/15 px-3 py-1.5 text-xs font-semibold text-red-300 transition hover:bg-red-500/25 disabled:opacity-40"
              >
                ✕ Reject
              </button>
              <button
                type="button"
                disabled={busy}
                onclick={() => onApproval('escalate', approvalReason, plan.plan_id, primaryAction?.action_id)}
                class="rounded-md border border-amber-500/60 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold text-amber-300 transition hover:bg-amber-500/25 disabled:opacity-40"
              >
                ↑ Escalate
              </button>
            </div>
          </div>

          <!-- Execute + Idempotency Key + Replay Test -->
          {#if primaryAction}
            <div class="mt-4 space-y-2 border-t border-slate-800 pt-3">
              <div class="flex items-center justify-between">
                <span class="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Idempotent Action Execution
                </span>
                <span class="font-mono text-[10px] text-slate-500">POST /incidents/{incident.id}/actions</span>
              </div>
              <div class="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  bind:value={customIdempotencyKey}
                  aria-label="Idempotency key"
                  placeholder="idempotency_key"
                  class="min-w-[200px] flex-1 rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-cyan-200 outline-none focus:border-cyan-500"
                />
                <button
                  type="button"
                  disabled={busy}
                  onclick={() =>
                    onRequestExecuteAction(
                      primaryAction,
                      customIdempotencyKey.trim() || primaryAction.idempotency_key || `key-${primaryAction.action_id}`
                    )
                  }
                  class="rounded-md bg-violet-600 px-3.5 py-1.5 text-xs font-semibold text-white transition hover:bg-violet-500 disabled:opacity-40"
                >
                  ▶ Execute Action
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onclick={() => runExecute(primaryAction, true)}
                  class="rounded-md border border-cyan-500/50 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-300 transition hover:bg-cyan-500/25 disabled:opacity-40"
                  title="Re-send the exact same idempotency_key to verify 200 action_replayed without duplicate side effects"
                >
                  ↻ Replay Test (Same Key)
                </button>
              </div>

              {#if lastExecResponse}
                <div
                  class="rounded-md border p-2.5 font-mono text-[11px] {lastExecWasReplay
                    ? 'border-cyan-500/50 bg-cyan-950/30 text-cyan-200'
                    : 'border-emerald-500/50 bg-emerald-950/30 text-emerald-200'}"
                >
                  <div class="font-bold">
                    {lastExecWasReplay
                      ? '200 OK — IDEMPOTENT REPLAY (action_replayed; side effect NOT applied twice)'
                      : '200 OK — ACTION EXECUTED'}
                  </div>
                  <pre class="mt-1 max-h-28 overflow-auto text-[10px] opacity-90">{JSON.stringify(lastExecResponse, null, 2)}</pre>
                </div>
              {/if}
            </div>
          {/if}
        </div>

        <!-- Verification & Human-Only Closure -->
        <div class="grid grid-cols-1 gap-4 md:grid-cols-2">
          <!-- Verify -->
          <div class="rounded-lg border border-slate-800 bg-[#0f1623] p-4">
            <h3 class="mb-2 text-xs font-bold uppercase tracking-wider text-slate-300">
              Recovery Verification
            </h3>
            <div class="space-y-2 text-xs">
              <label class="flex cursor-pointer items-center gap-2 text-slate-200">
                <input type="checkbox" bind:checked={causeRemoved} class="h-3.5 w-3.5 accent-emerald-500" />
                <span class="font-mono">cause_removed</span>
                <span class="text-[10px] text-slate-500">(control-plane fixed)</span>
              </label>
              <label class="flex cursor-pointer items-center gap-2 text-slate-200">
                <input type="checkbox" bind:checked={symptomResolved} class="h-3.5 w-3.5 accent-emerald-500" />
                <span class="font-mono">symptom_resolved</span>
                <span class="text-[10px] text-slate-500">(SLI &amp; burn healthy)</span>
              </label>
              <input
                type="text"
                bind:value={verifyNotes}
                placeholder="Verification notes..."
                class="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 outline-none focus:border-emerald-500"
              />
              <div class="flex gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onclick={() => onVerify(causeRemoved, symptomResolved, verifyNotes)}
                  class="flex-1 rounded-md bg-teal-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-teal-500 disabled:opacity-40"
                >
                  {causeRemoved && symptomResolved ? '✓ Record Verified' : '↩ Return to Planning'}
                </button>
              </div>
            </div>
          </div>

          <!-- Human-Only Closure -->
          <div class="rounded-lg border border-slate-800 bg-[#0f1623] p-4">
            <div class="mb-2 flex items-center justify-between">
              <h3 class="text-xs font-bold uppercase tracking-wider text-slate-300">
                Human-Only Closure
              </h3>
              {#if incident.verification?.verified}
                <span class="rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">VERIFIED</span>
              {:else}
                <span class="rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">UNVERIFIED</span>
              {/if}
            </div>
            <p class="mb-2 text-[11px] text-slate-400">
              Agents can never close incidents. API enforces <span class="font-mono text-amber-300">409 CLOSURE_WITHOUT_VERIFICATION</span> if unverified.
            </p>
            <input
              type="text"
              bind:value={closureSummary}
              placeholder="Closure summary..."
              class="mb-2 w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 outline-none focus:border-emerald-500"
            />
            <button
              type="button"
              disabled={busy}
              onclick={() => onCloseIncident(closureSummary)}
              class="w-full rounded-md border px-3 py-1.5 text-xs font-semibold transition disabled:opacity-40 {incident.verification?.verified
                ? 'border-emerald-500 bg-emerald-600 text-white hover:bg-emerald-500'
                : 'border-amber-500/50 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20'}"
            >
              Close Incident (Human-Only)
            </button>
          </div>
        </div>
      </div>
    </div>
  {/if}
</div>
