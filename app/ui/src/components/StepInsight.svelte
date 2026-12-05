<script lang="ts">
  import type { IncidentDetail, TrajectoryStep } from '../lib/types';

  interface Props {
    incident: IncidentDetail;
    step: TrajectoryStep;
  }

  let { incident, step }: Props = $props();

  const stage = $derived((step.stage ?? '').toLowerCase());
  const slo = $derived(incident.slo);
  const attr = $derived(incident.attribution);
  const ai = $derived(incident.ai);
  const plan = $derived(incident.plan ?? incident.plans?.[incident.plans.length - 1] ?? null);
  const blast = $derived(incident.blast_radius);
  const verification = $derived(incident.verification);

  const pct = (v: number | undefined | null, digits = 2) => (v == null || Number.isNaN(v) ? '—' : `${v.toFixed(digits)}%`);
  const num = (v: number | undefined | null) => (v == null ? '—' : v.toLocaleString());

  const evidenceByKind = $derived.by(() => {
    const groups: Record<string, typeof attr extends null | undefined ? never : NonNullable<typeof attr>['evidence_refs']> = {};
    for (const e of attr?.evidence_refs ?? []) (groups[e.kind] ??= []).push(e);
    return Object.entries(groups);
  });

  function param(p: Record<string, unknown> | undefined, key: string): string {
    const v = p?.[key];
    return v == null ? '' : String(v);
  }
</script>

{#if stage === 'observe' && slo}
  <div class="insight">
    <p class="insight-title">What it observed</p>
    <div class="grid grid-cols-2 gap-2 sm:grid-cols-4">
      <div class="metric"><span>Raw error rate</span><b>{pct(slo.raw_error_rate)}</b><i>{num(slo.raw_error_requests)} / {num(slo.raw_total_requests)} requests</i></div>
      <div class="metric"><span>User-visible error rate</span><b class="text-red-200">{pct(slo.user_visible_error_rate)}</b><i>{num(slo.user_visible_errors)} / {num(slo.user_visible_total)} after exclusions</i></div>
      <div class="metric"><span>Objective</span><b>{(slo.objective > 1 ? slo.objective : slo.objective * 100).toFixed(2)}%</b><i>over {slo.window_days} days</i></div>
      <div class="metric"><span>Error budget left</span><b>{pct(slo.error_budget_remaining_pct)}</b><i>retry amplification ×{slo.retry_amplification?.toFixed(2) ?? '—'}</i></div>
    </div>
    {#if slo.exclusion_impacts.length}
      <p class="insight-sub">Exclusions applied (why the dashboard number is not the user's number)</p>
      <ul class="space-y-0.5">
        {#each slo.exclusion_impacts as ex (ex.rule_id)}
          <li class="font-mono text-[11px] {ex.removed_requests > 0 ? 'text-amber-200' : 'text-stone-500'}">
            {ex.rule_id}: removed {num(ex.removed_requests)} requests ({num(ex.removed_errors)} errors){ex.description ? ` — ${ex.description}` : ''}
          </li>
        {/each}
      </ul>
    {/if}
    {#if slo.burn_windows.length}
      <p class="insight-sub">Multi-window burn-rate check</p>
      <div class="flex flex-wrap gap-1.5">
        {#each slo.burn_windows as w, i (i)}
          <span class="rounded-md border px-2 py-0.5 font-mono text-[11px] {w.firing ? 'border-red-400/50 bg-red-400/10 text-red-200' : 'border-white/10 text-stone-400'}">
            {w.long_window}/{w.short_window}: {w.burn_rate.toFixed(1)}× vs {w.threshold}× → {w.firing ? 'FIRING' : w.window_eligible === false ? 'window too short' : 'ok'}
          </span>
        {/each}
      </div>
    {/if}
    <p class="insight-why">
      <b>Why:</b> an incident is opened only if the burn rate on users' requests, after exclusions, crosses a threshold in both the long and short window of a tier.
    </p>
  </div>
{:else if stage === 'correlate' && attr}
  <div class="insight">
    <p class="insight-title">Evidence it gathered ({attr.evidence_refs.length})</p>
    {#each evidenceByKind as [kind, refs] (kind)}
      <p class="insight-sub">{kind} ({refs.length})</p>
      <ul class="space-y-0.5">
        {#each refs.slice(0, 6) as e (e.id)}
          <li class="font-mono text-[11px] text-stone-300"><span class="text-sky-300">{e.id}</span> {e.summary}</li>
        {/each}
        {#if refs.length > 6}<li class="text-[11px] text-stone-500">…and {refs.length - 6} more</li>{/if}
      </ul>
    {/each}
  </div>
{:else if stage === 'attribute' && attr}
  <div class="insight">
    <p class="insight-title">Diagnosis</p>
    {#if attr.object_kind}
      <p class="text-xs text-stone-200">
        Broken thing: <span class="font-mono text-amber-200">{attr.object_kind}/{attr.object_name}</span>
        field <span class="font-mono text-amber-200">{attr.field}</span>
      </p>
      {#if attr.previous_value != null || attr.current_value != null}
        <pre class="diff"><span class="text-red-200">- {attr.field?.split('.').pop()}: {attr.previous_value}</span>
<span class="text-emerald-200">+ {attr.field?.split('.').pop()}: {attr.current_value}</span>   <span class="text-stone-500"># the change that broke it</span></pre>
      {/if}
    {/if}
    {#if attr.change_event}
      <p class="text-xs text-stone-300">
        Changed by commit <span class="font-mono text-sky-300">{attr.change_event}</span>{attr.change_author ? ` by ${attr.change_author}` : ''}{attr.change_source ? ` (${attr.change_source})` : ''}{attr.change_message ? `: “${attr.change_message}”` : ''}
      </p>
    {/if}
    {#if attr.mechanism}<p class="text-xs text-stone-300">Failure mode: <span class="font-mono">{attr.mechanism}</span></p>{/if}
    {#if attr.discriminator}<p class="insight-why"><b>Why this cause:</b> {attr.discriminator}</p>{/if}
    {#if attr.ruled_out.length}
      <p class="insight-sub">Ruled out</p>
      <ul class="list-inside list-disc text-[11px] text-stone-400">{#each attr.ruled_out as r, i (i)}<li>{r}</li>{/each}</ul>
    {/if}
    {#if blast}
      <p class="text-xs text-stone-300">Blast radius: {blast.summary ?? blast.affected_services.join(', ')}</p>
    {/if}
    {#if ai}
      <div class="rounded-lg border border-amber-400/30 bg-amber-400/[0.05] p-2.5">
        <p class="text-[11px] font-semibold text-amber-200">AI reading ({ai.model}) · change looks like: {ai.change_intent}</p>
        {#if ai.narrative}<p class="mt-1 text-xs leading-relaxed text-stone-100">{ai.narrative}</p>{/if}
        {#if ai.unknowns?.length}<p class="mt-1 text-[11px] text-stone-400">Unknowns: {ai.unknowns.join('; ')}</p>{/if}
      </div>
    {/if}
  </div>
{:else if stage === 'decide' && plan}
  <div class="insight">
    <p class="insight-title">What it decided to change</p>
    {#each plan.actions as a (a.action_id)}
      <div class="text-xs text-stone-200">
        <span class="font-mono text-emerald-200">{a.action}</span> on <span class="font-mono">{a.target}</span>
        <span class="text-stone-500">· {a.idempotency_class}, {a.reversible ? 'reversible' : 'not reversible'}{a.compensation_action ? `, undo: ${a.compensation_action}` : ''}</span>
        {#if param(a.parameters, 'field')}
          <pre class="diff"><span class="text-red-200">- {param(a.parameters, 'field').split('.').pop()}: {param(a.parameters, 'from_value') || attr?.current_value}</span>
<span class="text-emerald-200">+ {param(a.parameters, 'field').split('.').pop()}: {param(a.parameters, 'to_value')}</span>   <span class="text-stone-500"># proposed fix{param(a.parameters, 'commit_sha') ? `, reverting ${param(a.parameters, 'commit_sha')}` : ''}</span></pre>
        {/if}
        {#if a.evidence_ids?.length}<p class="font-mono text-[10px] text-stone-500">based on {a.evidence_ids.join(', ')}</p>{/if}
      </div>
    {/each}
    {#if plan.rationale}<p class="insight-why"><b>Why:</b> {plan.rationale}</p>{/if}
    {#if ai?.decision}
      <p class="insight-why">
        <b>AI choice:</b>
        {ai.decision.status === 'adopted' ? 'adopted' : 'not adopted, rules plan kept'}{ai.decision.model_ladder_level ? ` (model chose ${ai.decision.model_ladder_level}${ai.decision.model_to_value ? `, value ${ai.decision.model_to_value}` : ''})` : ''}.
        {ai.decision.rationale ?? ''} {ai.decision.reasons?.length ? `Reasons: ${ai.decision.reasons.join('; ')}` : ''}
      </p>
    {/if}
    {#if plan.edited_by}<p class="text-[11px] text-amber-200">Edited by {plan.edited_by}: {plan.edit_notes?.join(' · ')}</p>{/if}
    {#if plan.safety_gates.length}
      <p class="insight-sub">Safety gates (why it may or may not act on its own)</p>
      <ul class="space-y-0.5">
        {#each plan.safety_gates as g (g.gate)}
          <li class="text-[11px] {g.passed ? 'text-emerald-300' : g.severity === 'warn' ? 'text-amber-200' : 'text-red-200'}">
            {g.passed ? '✓' : '✕'} <span class="font-semibold">{g.label}</span> — {g.reason}
          </li>
        {/each}
      </ul>
    {/if}
    <p class="text-[11px] text-stone-400">Plan status: <span class="font-mono">{plan.status}</span>{plan.approved_by ? ` · approved by ${plan.approved_by}` : ''}</p>
  </div>
{:else if stage === 'remediate' && plan}
  {@const blocking = plan.safety_gates.filter((g) => !g.passed)}
  <div class="insight">
    <p class="insight-title">What happened to the change</p>
    {#each plan.actions as a (a.action_id)}
      <p class="text-xs text-stone-200">
        <span class="font-mono text-emerald-200">{a.action}</span> → <span class="font-mono">{a.status ?? 'PENDING'}</span>{a.executed_at ? ` at ${new Date(a.executed_at).toLocaleTimeString()}` : ''}{a.outcome ? ` · ${a.outcome}` : ''}
      </p>
    {/each}
    <p class="text-xs text-stone-300">
      Plan <span class="font-mono">{plan.status}</span>{plan.approved_by ? `, approved by ${plan.approved_by}` : ''}{plan.rejected_by ? `, rejected by ${plan.rejected_by}: ${plan.rejection_reason ?? ''}` : ''}.
    </p>
    {#if blocking.length}
      <p class="insight-why"><b>Why it did not act on its own:</b></p>
      <ul class="space-y-0.5">
        {#each blocking as g (g.gate)}
          <li class="text-[11px] {g.severity === 'warn' || g.status === 'pending' ? 'text-amber-200' : 'text-red-200'}">✕ <span class="font-semibold">{g.label}</span> — {g.reason}</li>
        {/each}
      </ul>
    {:else}
      <p class="insight-why"><b>Why it could act:</b> every safety gate passed at the current autonomy level.</p>
    {/if}
  </div>
{:else if stage === 'verify' && verification}
  <div class="insight">
    <p class="insight-title">Verification</p>
    <p class="text-xs text-stone-200">
      Cause removed: <b>{verification.cause_removed ? 'yes' : 'no'}</b> · Symptom resolved: <b>{verification.symptom_resolved ? 'yes' : 'no'}</b>
      {#if verification.post_error_rate != null} · error rate after: {pct(verification.post_error_rate * (verification.post_error_rate <= 1 ? 100 : 1))}{/if}
    </p>
    {#if verification.notes}<p class="insight-why">{verification.notes}</p>{/if}
  </div>
{/if}

<style>
  .insight { margin-top: 0.625rem; display: flex; flex-direction: column; gap: 0.4rem; border-radius: 0.75rem; border: 1px solid rgb(255 255 255 / 0.08); background: rgb(255 255 255 / 0.02); padding: 0.75rem; }
  .insight-title { font-family: var(--font-mono, ui-monospace); font-size: 11px; letter-spacing: 0.04em; text-transform: uppercase; color: rgb(167 243 208); }
  .insight-sub { margin-top: 0.25rem; font-size: 11px; font-weight: 600; color: rgb(168 162 158); }
  .insight-why { font-size: 12px; line-height: 1.5; color: rgb(214 211 209); }
  .metric { display: flex; flex-direction: column; border-radius: 0.5rem; border: 1px solid rgb(255 255 255 / 0.08); padding: 0.4rem 0.6rem; }
  .metric span { font-size: 10px; color: rgb(168 162 158); }
  .metric b { font-family: ui-monospace, monospace; font-size: 15px; color: rgb(245 245 244); }
  .metric i { font-style: normal; font-size: 10px; color: rgb(120 113 108); }
  .diff { margin: 0.25rem 0; overflow-x: auto; border-radius: 0.5rem; background: #040605; padding: 0.4rem 0.6rem; font-family: ui-monospace, monospace; font-size: 11px; }
</style>
