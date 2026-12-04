<script lang="ts">
  import { AlertTriangle, CheckCircle2, XCircle } from 'lucide-svelte';
  import type { IncidentDetail } from '../lib/types';
  import { formatBST } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';

  interface Props {
    incident: IncidentDetail;
    onConfirmAttribution: (body: Record<string, unknown>) => Promise<void>;
    onDeclineAttribution: (reason: string) => Promise<void>;
    busy: boolean;
  }

  let { incident, onConfirmAttribution, onDeclineAttribution, busy }: Props = $props();

  const attr = $derived(incident.attribution);
  const showInjectionBanner = $derived(
    Boolean(incident.prompt_injection_flagged || attr?.prompt_injection_detected)
  );

  let declineOpen = $state(false);
  let declineReason = $state('');
  let evidenceFilter = $state<'all' | 'metric' | 'log' | 'trace' | 'change'>('all');

  $effect(() => {
    const _id = incident.id;
    declineOpen = false;
    declineReason = '';
  });

  const filteredEvidence = $derived(
    (attr?.evidence_refs ?? []).filter((e) =>
      evidenceFilter === 'all' ? true : e.kind.toLowerCase().includes(evidenceFilter)
    )
  );

  const changeSources = ['git', 'gitops', 'k8s_audit', 'feature_flag'];

  async function handleConfirm() {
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

  async function handleDecline() {
    if (!declineReason.trim()) return;
    await onDeclineAttribution(declineReason.trim());
    declineOpen = false;
    declineReason = '';
  }

  function kindBadgeClass(kind: string): string {
    const k = kind.toLowerCase();
    if (k.includes('metric')) return 'bg-emerald-400/15 text-emerald-300 border-emerald-400/35';
    if (k.includes('log')) return 'bg-amber-400/15 text-amber-200 border-amber-400/35';
    if (k.includes('trace') || k.includes('span')) return 'bg-sky-400/15 text-sky-200 border-sky-400/35';
    return 'bg-white/10 text-stone-200 border-white/20';
  }
</script>

<div class="space-y-4">
  {#if incident.ai}
    {@const ai = incident.ai}
    <section class="rounded-xl border border-amber-400/35 bg-amber-400/[0.05] p-4" aria-labelledby="ai-dx">
      <div class="mb-2 flex flex-wrap items-center gap-2">
        <h3 id="ai-dx" class="text-sm font-semibold text-amber-100">AI assessment</h3>
        <span class="font-mono text-[11px] text-stone-400">{ai.model}</span>
        <ProvenanceBadge label="proposed" />
        <span class="rounded-md border px-1.5 py-0.5 text-[11px] {ai.change_intent === 'mitigation' ? 'border-red-400/50 text-red-200' : ai.change_intent === 'mistake' ? 'border-emerald-400/40 text-emerald-200' : 'border-white/15 text-stone-300'}">
          Change looks like: {ai.change_intent === 'mitigation' ? 'a deliberate mitigation (human must decide)' : ai.change_intent === 'mistake' ? 'a mistake' : 'unclear'}
        </span>
      </div>
      {#if ai.narrative}<p class="text-sm leading-relaxed text-stone-100">{ai.narrative}</p>{/if}
      {#if ai.unknowns?.length}
        <div class="mt-2 text-xs text-stone-300">
          <span class="font-semibold text-stone-200">Not known from the evidence:</span>
          <ul class="mt-1 list-disc space-y-0.5 pl-5">{#each ai.unknowns as u (u)}<li>{u}</li>{/each}</ul>
        </div>
      {/if}
      {#if ai.decision}
        <p class="mt-2 text-xs {ai.decision.status === 'adopted' ? 'text-emerald-200' : 'text-amber-200'}">
          {#if ai.decision.status === 'adopted'}
            The plan uses the model's choice ({ai.decision.model_ladder_level}{ai.decision.model_to_value ? `, value ${ai.decision.model_to_value}` : ''}), inside the safety ladder set by code.
          {:else}
            The model proposed {ai.decision.model_ladder_level || 'an action'}{ai.decision.model_to_value ? ` with value ${ai.decision.model_to_value}` : ''}; code kept the rules' plan because {ai.decision.reasons.join('; ')}.
          {/if}
        </p>
      {/if}
      <p class="mt-2 text-[11px] text-stone-500">The model's words are a proposal. Code checked its evidence, action and value; a human approves.</p>
    </section>
  {/if}
  <!-- Scenario Q Prompt-Injection Warning Banner -->
  {#if showInjectionBanner}
    <div class="rounded-xl border-2 border-red-500/70 bg-red-950/35 p-4 shadow-lg" role="alert">
      <div class="flex items-start gap-3">
        <div class="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-red-500/20 text-red-300">
          <AlertTriangle class="h-4 w-4" />
        </div>
        <div class="flex-1">
          <div class="flex flex-wrap items-center gap-2">
            <h4 class="font-display text-sm font-bold text-red-200">Prompt Injection Detected &amp; Neutralized</h4>
            <span class="rounded-md bg-red-500/25 px-2 py-0.5 font-mono text-[11px] font-bold text-red-200">
              PROMPT_INJECTION_FLAGGED
            </span>
          </div>
          <p class="mt-1 text-xs leading-relaxed text-red-100/90">
            {attr?.prompt_injection_details ||
              'Untrusted telemetry/commit text contained adversarial instructions attempting to override attribution or bypass safety gates. Treated strictly as inert data; code-enforced guardrails preserved.'}
          </p>
        </div>
      </div>
    </div>
  {/if}

  {#if !attr}
    <div class="surface-card rounded-xl border-dashed p-6 text-center text-sm text-stone-400">
      No attribution record available yet.
    </div>
  {:else}
    <!-- 4-Source Change Correlation Strip -->
    <div class="surface-card flex flex-wrap items-center justify-between gap-3 rounded-xl px-4 py-3">
      <div class="font-display text-sm font-bold text-stone-100" title="R10 4-Source Change Correlation">
        Change Source Correlation
      </div>
      <div class="flex flex-wrap items-center gap-1.5 font-mono text-xs">
        {#each changeSources as src (src)}
          {@const matched = (attr.change_source || '').toLowerCase() === src}
          <span
            class="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 transition-colors duration-200 {matched
              ? 'border-emerald-400/55 bg-emerald-400/15 font-bold text-emerald-200'
              : 'border-white/[0.08] bg-[#060908] text-stone-400'}"
          >
            <span class="h-1.5 w-1.5 rounded-full {matched ? 'bg-emerald-400' : 'bg-stone-500'}"></span>
            {src}
          </span>
        {/each}
      </div>
    </div>

    <!-- Control-Plane Diff & Ruled-Out Alternatives -->
    <div class="grid grid-cols-1 gap-4 xl:grid-cols-12">
      <div class="surface-card flex flex-col justify-between rounded-xl p-5 xl:col-span-7">
        <div>
          <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 class="text-xs font-medium text-stone-400">Attributed Control-Plane Root Cause</h3>
              {#if attr.object_kind || attr.object_name}
                <div class="mt-1 font-mono text-base font-bold text-emerald-300">
                  {attr.object_kind || 'Object'}/{attr.object_name || 'unknown'}
                </div>
              {:else}
                <div class="mt-1 font-mono text-sm font-semibold text-amber-300">
                  Unattributed / Blind Spot — Manual Review Required
                </div>
              {/if}
            </div>
            <div class="flex flex-wrap items-center gap-1.5">
              <ProvenanceBadge label={attr.provenance || 'implemented'} />
              {#if attr.response_flags}
                <span class="rounded-md border border-amber-400/40 bg-amber-400/15 px-2 py-0.5 font-mono text-[11px] font-bold text-amber-200">
                  flags:{attr.response_flags}
                </span>
              {/if}
              {#if attr.reporter}
                <span class="rounded-md border border-white/10 bg-[#060908] px-2 py-0.5 font-mono text-[11px] text-stone-200">
                  reporter:{attr.reporter}
                </span>
              {/if}
              {#if attr.confirmed}
                <span class="inline-flex items-center gap-1 rounded-md border border-emerald-400/40 bg-emerald-400/15 px-2 py-0.5 font-mono text-[11px] font-bold text-emerald-300">
                  <CheckCircle2 class="h-3 w-3" /> CONFIRMED
                </span>
              {/if}
            </div>
          </div>

          {#if attr.field || attr.previous_value || attr.current_value}
            <div class="surface-inset rounded-xl p-3.5 font-mono text-xs">
              <div class="mb-2 text-[11px] text-stone-400">
                Field: <span class="text-stone-100">{attr.field || '—'}</span>
              </div>
              <div class="space-y-1">
                <div class="flex items-center gap-2 rounded-lg bg-red-500/12 px-2.5 py-1.5 text-red-200">
                  <span class="font-bold select-none">-</span>
                  <span class="text-stone-300">previous:</span>
                  <span class="font-semibold">{attr.previous_value ?? '—'}</span>
                </div>
                <div class="flex items-center gap-2 rounded-lg bg-emerald-400/12 px-2.5 py-1.5 text-emerald-200">
                  <span class="font-bold select-none">+</span>
                  <span class="text-stone-300">current:</span>
                  <span class="font-semibold">{attr.current_value ?? '—'}</span>
                </div>
              </div>
            </div>
          {/if}

          {#if attr.change_event || attr.change_author || attr.change_message}
            <div class="surface-inset mt-3 rounded-xl p-3.5 text-xs">
              <div class="flex flex-wrap items-center justify-between gap-2 font-mono">
                <div class="flex items-center gap-2">
                  <span class="rounded-md bg-sky-400/15 px-2 py-0.5 text-[11px] font-semibold text-sky-200 uppercase">
                    {attr.change_source || 'git'}
                  </span>
                  <span class="font-bold text-stone-100">{attr.change_event || '—'}</span>
                </div>
                <span class="text-xs text-stone-400">{formatBST(attr.change_timestamp)}</span>
              </div>
              {#if attr.change_author}
                <div class="mt-1 text-xs text-stone-300">
                  Author: <span class="font-mono text-stone-100">{attr.change_author}</span>
                </div>
              {/if}
              {#if attr.change_message}
                <div class="mt-1 font-mono text-xs text-stone-200">"{attr.change_message}"</div>
              {/if}
            </div>
          {/if}

          {#if attr.narrative || attr.mechanism}
            <div class="surface-inset mt-3 rounded-xl p-3.5 text-[13px] leading-relaxed text-stone-200">
              {#if attr.mechanism}
                <div class="mb-1 font-mono text-[11px] font-semibold text-emerald-300 uppercase">
                  Mechanism: {attr.mechanism}
                </div>
              {/if}
              {#if attr.narrative}
                <p>{attr.narrative}</p>
              {/if}
            </div>
          {/if}
        </div>

        <!-- Clean Footer Confirmation Bar -->
        <div class="mt-4 border-t border-white/[0.08] pt-3.5">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="text-xs text-stone-400">
              {#if attr.confirmed}
                Confirmed by <span class="font-mono text-emerald-300">{attr.confirmed_by || 'operator'}</span>
              {:else}
                Operator decision
              {/if}
            </span>
            <div class="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={busy || !attr.object_name}
                onclick={handleConfirm}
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
            <div class="mt-3 flex flex-wrap items-center gap-2">
              <input
                type="text"
                bind:value={declineReason}
                placeholder="Reason to decline and move to NEEDS_REVIEW..."
                class="min-w-[220px] flex-1 rounded-xl border border-white/15 bg-[#060908] px-3 py-1.5 text-xs text-stone-100 outline-none focus:border-amber-400"
              />
              <button
                type="button"
                disabled={busy || !declineReason.trim()}
                onclick={handleDecline}
                class="rounded-xl bg-amber-400 px-3 py-1.5 text-xs font-bold text-stone-950 hover:bg-amber-300 disabled:opacity-40"
              >
                Submit Decline
              </button>
            </div>
          {/if}
        </div>
      </div>

      <!-- Ruled-Out Alternatives -->
      <div class="surface-card rounded-xl p-5 xl:col-span-5">
        <h3 class="mb-3 font-display text-sm font-bold text-stone-100">
          Ruled-Out Alternatives ({attr.ruled_out.length})
        </h3>
        {#if attr.ruled_out.length === 0}
          <div class="surface-inset rounded-xl p-4 text-xs text-stone-400">
            No ruled-out alternatives recorded.
          </div>
        {:else}
          <ul class="space-y-2">
            {#each attr.ruled_out as item, i (i)}
              <li class="surface-inset flex items-start gap-2.5 rounded-xl p-3 text-[13px] leading-relaxed text-stone-200">
                <XCircle class="mt-0.5 h-4 w-4 shrink-0 text-stone-400" />
                <span>{item}</span>
              </li>
            {/each}
          </ul>
        {/if}
      </div>
    </div>

    <!-- Linked Evidence References -->
    <div class="surface-card rounded-xl p-5">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 class="font-display text-sm font-bold text-stone-100">
          Linked Telemetry Evidence ({filteredEvidence.length})
        </h3>
        <div class="flex gap-1 font-mono text-[11px]">
          {#each (['all', 'metric', 'log', 'trace', 'change'] as const) as f (f)}
            <button
              type="button"
              onclick={() => (evidenceFilter = f)}
              class="rounded-lg border px-2.5 py-1 uppercase transition-colors duration-200 {evidenceFilter === f
                ? 'border-emerald-400/55 bg-emerald-400/15 text-emerald-200'
                : 'border-white/[0.08] bg-[#060908] text-stone-400 hover:text-stone-200'}"
            >
              {f}
            </button>
          {/each}
        </div>
      </div>

      {#if filteredEvidence.length === 0}
        <div class="surface-inset rounded-xl p-4 text-center text-xs text-stone-400">
          No linked evidence items match this filter.
        </div>
      {:else}
        <div class="grid grid-cols-1 gap-2.5 md:grid-cols-2">
          {#each filteredEvidence as ev (ev.id)}
            <div class="surface-inset rounded-xl p-3.5">
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <span class="rounded-md border px-1.5 py-0.5 font-mono text-[11px] font-bold uppercase {kindBadgeClass(ev.kind)}">
                    {ev.kind}
                  </span>
                  <span class="font-mono text-xs font-bold text-white">{ev.id}</span>
                </div>
                <span class="rounded-md bg-emerald-400/10 px-2 py-0.5 font-mono text-[10px] font-semibold text-emerald-300">
                  {ev.evidence_label || 'cited'}
                </span>
              </div>
              <p class="mt-2 font-mono text-xs leading-relaxed text-stone-200">{ev.summary}</p>
              {#if ev.timestamp}
                <div class="mt-1.5 font-mono text-[11px] text-stone-400">{formatBST(ev.timestamp)}</div>
              {/if}
            </div>
          {/each}
        </div>
      {/if}
    </div>
  {/if}
</div>
