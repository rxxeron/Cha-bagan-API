<script lang="ts">
  import { Check, AlertTriangle } from 'lucide-svelte';
  import type { IncidentDetail } from '../lib/types';
  import type { TabId } from './IncidentWorkspace.svelte';

  interface Props {
    incident: IncidentDetail;
    onGo: (tab: TabId) => void;
  }

  let { incident, onGo }: Props = $props();

  type StepState = 'done' | 'current' | 'todo';

  const status = $derived(incident.status);
  const closed = $derived(status === 'RESOLVED' || status === 'DISMISSED');
  const attributed = $derived(
    Boolean(incident.attribution?.object_name) &&
      String(incident.attribution?.mechanism ?? '') !== 'insufficient_evidence' &&
      status !== 'NEEDS_REVIEW'
  );
  const executed = $derived(
    (incident.plans ?? []).some((p) => p.status === 'EXECUTED' || p.actions?.some((a) => a.executed_at)) ||
      ['EXECUTING', 'VERIFYING', 'RESOLVED'].includes(status)
  );
  const approved = $derived(
    executed || (incident.plans ?? []).some((p) => p.status === 'APPROVED')
  );
  const verified = $derived(Boolean(incident.verification?.verified) || status === 'RESOLVED');

  const steps = $derived.by(() => {
    const done = [true, attributed, approved, executed, verified && closed];
    const labels: { title: string; hint: string; tab: TabId }[] = [
      { title: 'Detect', hint: 'Is the SLO really burning?', tab: 'observe' },
      { title: 'Diagnose', hint: 'Which change broke it?', tab: 'attribution' },
      { title: 'Approve', hint: 'Plan and safety gates', tab: 'remediate' },
      { title: 'Fix', hint: 'Execute, merge the PR', tab: 'remediate' },
      { title: 'Verify & close', hint: 'Measure, then close', tab: 'remediate' },
    ];
    const currentIdx = closed ? -1 : done.findIndex((d) => !d);
    return labels.map((l, i) => ({
      ...l,
      state: (closed || done[i] ? 'done' : i === currentIdx ? 'current' : 'todo') as StepState,
    }));
  });

  const currentIdx = $derived(steps.findIndex((s) => s.state === 'current'));
  const blocked = $derived(status === 'NEEDS_REVIEW' || status === 'ESCALATED');
</script>

<nav aria-label="Incident progress" class="mt-3.5">
  <p class="mb-2 text-xs text-stone-400">
    {#if status === 'DISMISSED'}
      <span class="font-semibold text-amber-200">Dismissed</span> — no remediation; history kept.
    {:else if closed}
      <span class="font-semibold text-emerald-300">All 5 steps complete</span> — verified and closed.
    {:else}
      <span class="font-semibold text-stone-100">Step {currentIdx + 1} of 5: {steps[currentIdx]?.title}</span>
      — {steps[currentIdx]?.hint}
    {/if}
  </p>
  <ol class="grid grid-cols-5 gap-1.5">
    {#each steps as step, i (step.title)}
      {@const warn = blocked && step.state === 'current'}
      <li class="min-w-0">
        <button
          type="button"
          onclick={() => onGo(step.tab)}
          aria-current={step.state === 'current' ? 'step' : undefined}
          class="flex w-full min-w-0 items-center gap-2 rounded-lg border px-2.5 py-2 text-left transition-colors duration-150 focus-visible:outline focus-visible:outline-2 focus-visible:outline-emerald-400 {warn
            ? 'border-amber-400/60 bg-amber-400/10'
            : step.state === 'current'
              ? 'border-emerald-400/60 bg-emerald-400/10'
              : step.state === 'done'
                ? 'border-emerald-500/25 bg-emerald-500/[0.05] hover:border-emerald-400/45'
                : 'border-white/[0.07] hover:border-white/20'}"
        >
          <span
            class="flex h-5 w-5 shrink-0 items-center justify-center rounded-full font-mono text-[11px] font-bold {warn
              ? 'bg-amber-400/25 text-amber-200'
              : step.state === 'done'
                ? 'bg-emerald-400/25 text-emerald-200'
                : step.state === 'current'
                  ? 'bg-emerald-400 text-stone-950'
                  : 'bg-white/[0.06] text-stone-400'}"
            aria-hidden="true"
          >
            {#if warn}<AlertTriangle class="h-3 w-3" />{:else if step.state === 'done'}<Check class="h-3 w-3" />{:else}{i + 1}{/if}
          </span>
          <span class="min-w-0">
            <span class="block truncate text-xs font-semibold {step.state === 'todo' ? 'text-stone-400' : 'text-stone-100'}">{step.title}</span>
            <span class="hidden truncate text-[11px] text-stone-500 md:block">{warn ? status.replace('_', ' ').toLowerCase() : step.hint}</span>
          </span>
        </button>
      </li>
    {/each}
  </ol>
</nav>
