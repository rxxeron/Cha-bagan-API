<script lang="ts">
  import {
    AlertTriangle,
    ArrowRight,
    CheckCircle2,
    Clock,
    FileText,
    Play,
    ShieldAlert,
    ShieldCheck,
    XCircle,
  } from 'lucide-svelte';
  import type { IncidentDetail, RecoveryAction } from '../lib/types';
  import type { TabId } from './IncidentWorkspace.svelte';

  interface Props {
    incident: IncidentDetail;
    busy: boolean;
    onNavigateTab: (tab: TabId) => void;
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
    onVerify: (causeRemoved: boolean, symptomResolved: boolean, notes: string) => Promise<void>;
    onCloseIncident: (summary: string) => Promise<void>;
    onOpenPir: () => Promise<void>;
  }

  let {
    incident,
    busy,
    onNavigateTab,
    onConfirmAttribution,
    onDeclineAttribution,
    onCreatePlan,
    onApproval,
    onRequestExecuteAction,
    onVerify,
    onCloseIncident,
    onOpenPir,
  }: Props = $props();

  let declineOpen = $state(false);
  let declineReason = $state('');
  let causeRemoved = $state(false);
  let symptomResolved = $state(false);

  $effect(() => {
    // Reset local toggles when switching incidents
    const _id = incident.id;
    declineOpen = false;
    declineReason = '';
    causeRemoved = Boolean(incident.verification?.cause_removed);
    symptomResolved = Boolean(incident.verification?.symptom_resolved);
  });

  const attr = $derived(incident.attribution);
  const plan = $derived(incident.plan);
  const primaryAction = $derived(plan?.actions?.[0] ?? null);
  const gates = $derived(plan?.safety_gates ?? []);
  const blockedGates = $derived(gates.filter((g) => !g.passed && g.status !== 'pending'));
  const passedGates = $derived(gates.filter((g) => g.passed));

  const diffSummary = $derived.by(() => {
    if (!attr?.object_name) return null;
    const target = `${attr.object_kind || 'Object'}/${attr.object_name}`;
    if (attr.field && (attr.previous_value || attr.current_value)) {
      return `${target} · ${attr.field}: ${attr.previous_value ?? '?'} → ${attr.current_value ?? '?'}`;
    }
    return target;
  });

  const escalationReason = $derived.by(() => {
    if (blockedGates.length > 0) return blockedGates[0].reason;
    const lastEsc = [...(incident.history ?? [])]
      .reverse()
      .find((e) => e.event_type.includes('escalated') || e.event_type.includes('refused') || e.event_type.includes('guardrail'));
    if (lastEsc?.message) return lastEsc.message;
    if (attr?.narrative) return attr.narrative;
    return 'Human review required before continuing automated remediation.';
  });

  async function confirmAttr() {
    if (!attr) return;
    await onConfirmAttribution({
      decision: 'confirm',
      object_kind: attr.object_kind ?? 'DestinationRule',
      object_name: attr.object_name ?? incident.service,
      field: attr.field ?? '',
      previous_value: attr.previous_value ?? '',
      current_value: attr.current_value ?? '',
      change_event: attr.change_event ?? '',
      ruled_out: attr.ruled_out ?? [],
    });
  }

  async function submitDecline() {
    if (!declineReason.trim()) return;
    await onDeclineAttribution(declineReason.trim());
    declineOpen = false;
    declineReason = '';
  }
</script>

<div
  class="mx-6 mt-4 rounded-xl border p-4 transition-colors duration-200 {incident.status === 'RESOLVED'
    ? 'border-emerald-400/35 bg-emerald-500/[0.06]'
    : incident.status === 'ESCALATED' || incident.status === 'NEEDS_REVIEW' || blockedGates.length > 0
      ? 'border-amber-400/45 bg-amber-400/[0.07]'
      : 'border-emerald-400/30 bg-[#0D1511]'}"
>
  {#if incident.status === 'RESOLVED'}
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="flex items-center gap-2.5">
        <CheckCircle2 class="h-5 w-5 shrink-0 text-emerald-400" />
        <div>
          <div class="text-sm font-semibold text-white">Incident verified and closed</div>
          <p class="text-xs text-stone-300">
            {incident.verification?.notes || 'Cause removed and user-visible SLI restored.'}
          </p>
        </div>
      </div>
      <button
        type="button"
        onclick={onOpenPir}
        class="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-3.5 py-2 text-xs font-bold text-stone-950 transition-colors duration-200 hover:bg-emerald-300"
      >
        <FileText class="h-3.5 w-3.5" /> Export PIR Markdown
      </button>
    </div>

  {:else if incident.status === 'ATTRIBUTED' || (incident.status === 'DETECTED' && attr?.object_name)}
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="min-w-0 space-y-1">
        <div class="flex items-center gap-2 text-xs font-semibold text-emerald-300">
          <Clock class="h-4 w-4" /> Next Decision · Confirm Root Cause
        </div>
        <div class="font-mono text-sm font-bold text-white">
          {diffSummary || `Inspect attribution on ${incident.service}`}
        </div>
        <div class="text-xs text-stone-300">
          {attr?.evidence_refs?.length ?? 0} linked evidence IDs ·
          <button
            type="button"
            onclick={() => onNavigateTab('attribution')}
            class="text-sky-300 hover:underline"
          >
            inspect evidence →
          </button>
        </div>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={busy || !attr?.object_name}
          onclick={confirmAttr}
          class="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-3.5 py-2 text-xs font-bold text-stone-950 transition-colors duration-200 hover:bg-emerald-300 disabled:opacity-40"
        >
          <CheckCircle2 class="h-3.5 w-3.5" /> Confirm Attribution
        </button>
        <button
          type="button"
          disabled={busy}
          onclick={() => (declineOpen = !declineOpen)}
          class="inline-flex items-center gap-1.5 rounded-xl border border-amber-400/50 bg-amber-400/12 px-3 py-2 text-xs font-semibold text-amber-200 transition-colors duration-200 hover:bg-amber-400/20 disabled:opacity-40"
        >
          <XCircle class="h-3.5 w-3.5" /> Decline
        </button>
      </div>
    </div>
    {#if declineOpen}
      <div class="mt-3 flex flex-wrap items-center gap-2 border-t border-white/[0.08] pt-3">
        <input
          type="text"
          bind:value={declineReason}
          placeholder="Why are you declining this attribution?"
          class="min-w-[220px] flex-1 rounded-xl border border-white/15 bg-[#060908] px-3 py-1.5 text-xs text-stone-100 outline-none focus:border-amber-400"
        />
        <button
          type="button"
          disabled={busy || !declineReason.trim()}
          onclick={submitDecline}
          class="rounded-xl bg-amber-400 px-3 py-1.5 text-xs font-bold text-stone-950 hover:bg-amber-300 disabled:opacity-40"
        >
          Send to NEEDS_REVIEW
        </button>
      </div>
    {/if}

  {:else if incident.status === 'PLANNING'}
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="space-y-0.5">
        <div class="flex items-center gap-2 text-xs font-semibold text-emerald-300">
          <Clock class="h-4 w-4" /> Next Decision · Build Remediation Plan
        </div>
        <p class="text-xs text-stone-300">
          Generate an ordered recovery plan and evaluate all 8 safety gates.
        </p>
      </div>
      <button
        type="button"
        disabled={busy}
        onclick={() => onCreatePlan()}
        class="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-3.5 py-2 text-xs font-bold text-stone-950 transition-colors duration-200 hover:bg-emerald-300 disabled:opacity-40"
      >
        Generate Plan <ArrowRight class="h-3.5 w-3.5" />
      </button>
    </div>

  {:else if incident.status === 'AWAITING_APPROVAL' && plan && primaryAction}
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="min-w-0 space-y-1">
        <div class="flex flex-wrap items-center gap-2 text-xs font-semibold {blockedGates.length > 0 ? 'text-amber-300' : 'text-emerald-300'}">
          {#if blockedGates.length > 0}
            <ShieldAlert class="h-4 w-4" /> Safety Gate Blocked · Review Required
          {:else if plan.status === 'APPROVED'}
            <ShieldCheck class="h-4 w-4" /> Approved · Ready to Execute
          {:else}
            <Clock class="h-4 w-4" /> Next Decision · Human Approval Required
          {/if}
        </div>
        <div class="font-mono text-sm font-bold text-white">
          {primaryAction.action} → {primaryAction.target}
        </div>
        <div class="flex flex-wrap items-center gap-2 text-xs text-stone-300">
          <span>
            Gates: <strong class="text-emerald-300">{passedGates.length}/{gates.length || 8} passed</strong>
            {#if blockedGates.length > 0}
              · <strong class="text-red-300">{blockedGates.length} blocked ({blockedGates[0].label})</strong>
            {/if}
          </span>
          <button
            type="button"
            onclick={() => onNavigateTab('remediate')}
            class="text-sky-300 hover:underline"
          >
            inspect all gates →
          </button>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        {#if plan.status === 'APPROVED'}
          <button
            type="button"
            disabled={busy || blockedGates.length > 0}
            onclick={() =>
              onRequestExecuteAction(
                primaryAction,
                primaryAction.idempotency_key || `${plan.plan_id}-${primaryAction.action_id}`
              )
            }
            class="inline-flex items-center gap-1.5 rounded-xl bg-amber-400 px-3.5 py-2 text-xs font-bold text-stone-950 transition-colors duration-200 hover:bg-amber-300 disabled:opacity-40"
          >
            <Play class="h-3.5 w-3.5" /> Execute Action
          </button>
        {:else}
          <button
            type="button"
            disabled={busy || blockedGates.length > 0}
            onclick={() => onApproval('approve', 'Operator approved after reviewing attribution and safety gates', plan.plan_id, primaryAction.action_id)}
            class="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-3.5 py-2 text-xs font-bold text-stone-950 transition-colors duration-200 hover:bg-emerald-300 disabled:opacity-40"
          >
            <CheckCircle2 class="h-3.5 w-3.5" /> Approve
          </button>
          <button
            type="button"
            disabled={busy}
            onclick={() => onApproval('reject', 'Operator rejected proposed remediation plan', plan.plan_id, primaryAction.action_id)}
            class="inline-flex items-center gap-1.5 rounded-xl border border-red-500/50 bg-red-500/12 px-3 py-2 text-xs font-semibold text-red-300 transition-colors duration-200 hover:bg-red-500/20 disabled:opacity-40"
          >
            <XCircle class="h-3.5 w-3.5" /> Reject
          </button>
        {/if}
      </div>
    </div>

  {:else if incident.status === 'VERIFYING'}
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="space-y-1.5">
        <div class="flex items-center gap-2 text-xs font-semibold text-emerald-300">
          <ShieldCheck class="h-4 w-4" /> Next Decision · Verify Recovery
        </div>
        <div class="flex flex-wrap items-center gap-4 text-xs text-stone-200">
          <label class="flex cursor-pointer items-center gap-2">
            <input type="checkbox" bind:checked={causeRemoved} class="h-4 w-4 accent-emerald-400" />
            <span>Cause removed</span>
          </label>
          <label class="flex cursor-pointer items-center gap-2">
            <input type="checkbox" bind:checked={symptomResolved} class="h-4 w-4 accent-emerald-400" />
            <span>Symptom resolved (SLI healthy)</span>
          </label>
        </div>
      </div>
      <div class="flex items-center gap-2">
        {#if incident.verification?.verified}
          <button
            type="button"
            disabled={busy}
            onclick={() => onCloseIncident('Verified recovery and closed by human operator.')}
            class="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-3.5 py-2 text-xs font-bold text-stone-950 hover:bg-emerald-300 disabled:opacity-40"
          >
            <CheckCircle2 class="h-3.5 w-3.5" /> Close Incident
          </button>
        {:else}
          <button
            type="button"
            disabled={busy}
            onclick={() =>
              onVerify(
                causeRemoved,
                symptomResolved,
                causeRemoved && symptomResolved
                  ? 'Cause removed and SLI recovered below burn threshold.'
                  : 'Recovery incomplete — returning to planning.'
              )
            }
            class="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-3.5 py-2 text-xs font-bold text-stone-950 hover:bg-emerald-300 disabled:opacity-40"
          >
            {causeRemoved && symptomResolved ? 'Record Verified' : 'Return to Planning'}
          </button>
        {/if}
      </div>
    </div>

  {:else if incident.status === 'ESCALATED' || incident.status === 'NEEDS_REVIEW'}
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="min-w-0 space-y-1">
        <div class="flex items-center gap-2 text-xs font-semibold text-amber-300">
          <AlertTriangle class="h-4 w-4" />
          {incident.status === 'NEEDS_REVIEW' ? 'Agent Abstained · Manual Review Needed' : 'Escalated to Human Operator'}
        </div>
        <p class="max-w-3xl text-[13px] leading-relaxed text-stone-200">{escalationReason}</p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onclick={() => onNavigateTab(incident.status === 'NEEDS_REVIEW' ? 'attribution' : 'remediate')}
          class="inline-flex items-center gap-1.5 rounded-xl border border-amber-400/50 bg-amber-400/15 px-3 py-2 text-xs font-semibold text-amber-200 hover:bg-amber-400/25"
        >
          Inspect Details <ArrowRight class="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          disabled={busy}
          onclick={() => onCreatePlan()}
          class="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-3.5 py-2 text-xs font-bold text-stone-950 hover:bg-emerald-300 disabled:opacity-40"
        >
          Resume with New Plan
        </button>
      </div>
    </div>

  {:else}
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="text-xs text-stone-300">
        Status: <strong class="font-mono text-white">{incident.status}</strong> — inspect telemetry or remediation steps below.
      </div>
      <button
        type="button"
        onclick={() => onNavigateTab('remediate')}
        class="inline-flex items-center gap-1.5 rounded-xl border border-white/15 px-3 py-1.5 text-xs text-stone-200 hover:border-white/30"
      >
        Open Remediation <ArrowRight class="h-3.5 w-3.5" />
      </button>
    </div>
  {/if}
</div>
