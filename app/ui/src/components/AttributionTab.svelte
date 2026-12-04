<script lang="ts">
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

  let declineReason = $state('Insufficient evidence or requires manual verification');
  let evidenceFilter = $state<'all' | 'metric' | 'log' | 'trace' | 'change'>('all');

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
    await onDeclineAttribution(declineReason);
  }

  function kindBadgeClass(kind: string): string {
    const k = kind.toLowerCase();
    if (k.includes('metric')) return 'bg-emerald-400/15 text-emerald-300 border-emerald-400/30';
    if (k.includes('log')) return 'bg-amber-400/15 text-amber-200 border-amber-400/30';
    if (k.includes('trace') || k.includes('span')) return 'bg-violet-400/15 text-violet-300 border-violet-400/30';
    return 'bg-sky-400/15 text-sky-300 border-sky-400/30';
  }
</script>

<div class="space-y-4">
  <!-- Scenario Q Prompt-Injection Warning Banner -->
  {#if showInjectionBanner}
    <div class="rounded-2xl border-2 border-red-500/70 bg-red-950/35 p-4 shadow-lg">
      <div class="flex items-start gap-3">
        <div class="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-red-500/20 font-bold text-red-400">
          ⚠
        </div>
        <div class="flex-1">
          <div class="flex flex-wrap items-center gap-2">
            <h4 class="font-display text-sm font-bold text-red-300">PROMPT INJECTION DETECTED &amp; NEUTRALIZED</h4>
            <span class="rounded-md bg-red-500/25 px-2 py-0.5 font-mono text-[10px] font-bold text-red-200">
              GUARDRAIL: PROMPT_INJECTION_FLAGGED
            </span>
          </div>
          <p class="mt-1 text-xs text-red-200/90">
            {attr?.prompt_injection_details ||
              'Untrusted telemetry/commit text contained adversarial instructions attempting to override attribution or bypass safety gates. Treated strictly as inert data; code-enforced guardrails preserved.'}
          </p>
        </div>
      </div>
    </div>
  {/if}

  {#if !attr}
    <div class="surface-card rounded-2xl border-dashed p-6 text-center text-xs text-stone-400">
      No attribution record available yet.
    </div>
  {:else}
    <!-- 4-Source Change Correlation Strip -->
    <div class="surface-card flex flex-wrap items-center justify-between gap-3 rounded-2xl px-4 py-3">
      <div class="font-display text-[11px] font-bold tracking-wider text-stone-300 uppercase">
        4-Source Change Correlation (R10)
      </div>
      <div class="flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
        {#each changeSources as src (src)}
          {@const matched = (attr.change_source || '').toLowerCase() === src}
          <span
            class="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 transition {matched
              ? 'border-emerald-400/55 bg-emerald-400/15 font-bold text-emerald-200'
              : 'border-white/[0.06] bg-[#060908] text-stone-400'}"
          >
            <span class="h-1.5 w-1.5 rounded-full {matched ? 'bg-emerald-400 shadow-[0_0_8px_#34d399]' : 'bg-stone-600'}"></span>
            {src}
          </span>
        {/each}
      </div>
    </div>

    <!-- Control-Plane Diff & Ruled-Out Alternatives -->
    <div class="grid grid-cols-1 gap-4 xl:grid-cols-12">
      <div class="surface-card rounded-2xl p-5 xl:col-span-7">
        <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 class="font-display text-xs font-bold tracking-wider text-stone-300 uppercase">
              Attributed Control-Plane Root Cause
            </h3>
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
              <span class="rounded-md border border-amber-400/40 bg-amber-400/15 px-2 py-0.5 font-mono text-[10px] font-bold text-amber-200">
                flags:{attr.response_flags}
              </span>
            {/if}
            {#if attr.reporter}
              <span class="rounded-md border border-white/10 bg-[#060908] px-2 py-0.5 font-mono text-[10px] text-stone-300">
                reporter:{attr.reporter}
              </span>
            {/if}
            {#if attr.confirmed}
              <span class="rounded-md border border-emerald-400/40 bg-emerald-400/15 px-2 py-0.5 font-mono text-[10px] font-bold text-emerald-300">
                ✓ CONFIRMED
              </span>
            {/if}
          </div>
        </div>

        {#if attr.field || attr.previous_value || attr.current_value}
          <div class="surface-inset rounded-xl p-3.5 font-mono text-xs">
            <div class="mb-2 text-[10px] tracking-wider text-stone-500 uppercase">
              Field: <span class="text-stone-200">{attr.field || '—'}</span>
            </div>
            <div class="space-y-1">
              <div class="flex items-center gap-2 rounded-lg bg-red-500/10 px-2.5 py-1.5 text-red-300">
                <span class="font-bold select-none">-</span>
                <span class="text-stone-400">previous:</span>
                <span class="font-semibold">{attr.previous_value ?? '—'}</span>
              </div>
              <div class="flex items-center gap-2 rounded-lg bg-emerald-400/10 px-2.5 py-1.5 text-emerald-300">
                <span class="font-bold select-none">+</span>
                <span class="text-stone-400">current:</span>
                <span class="font-semibold">{attr.current_value ?? '—'}</span>
              </div>
            </div>
          </div>
        {/if}

        {#if attr.change_event || attr.change_author || attr.change_message}
          <div class="surface-inset mt-3 rounded-xl p-3.5 text-xs">
            <div class="flex flex-wrap items-center justify-between gap-2 font-mono">
              <div class="flex items-center gap-2">
                <span class="rounded-md bg-violet-400/15 px-1.5 py-0.5 text-[10px] font-semibold text-violet-300 uppercase">
                  {attr.change_source || 'git'}
                </span>
                <span class="font-bold text-stone-100">{attr.change_event || '—'}</span>
              </div>
              <span class="text-[11px] text-stone-400">{formatBST(attr.change_timestamp)}</span>
            </div>
            {#if attr.change_author}
              <div class="mt-1 text-[11px] text-stone-400">
                Author: <span class="font-mono text-stone-200">{attr.change_author}</span>
              </div>
            {/if}
            {#if attr.change_message}
              <div class="mt-1 font-mono text-[11px] text-stone-300">"{attr.change_message}"</div>
            {/if}
          </div>
        {/if}

        {#if attr.narrative || attr.mechanism}
          <div class="surface-inset mt-3 rounded-xl p-3.5 text-xs leading-relaxed text-stone-300">
            {#if attr.mechanism}
              <div class="mb-1 font-mono text-[10px] font-semibold tracking-wider text-emerald-300 uppercase">
                Mechanism: {attr.mechanism}
              </div>
            {/if}
            <p>{attr.narrative || ''}</p>
          </div>
        {/if}

        <div class="mt-4 flex flex-wrap items-center gap-2 border-t border-white/[0.07] pt-3.5">
          <button
            type="button"
            disabled={busy || !attr.object_name}
            onclick={handleConfirm}
            class="rounded-xl bg-emerald-400 px-3.5 py-1.5 font-display text-xs font-bold text-stone-950 transition hover:bg-emerald-300 disabled:opacity-40"
          >
            ✓ Confirm Attribution
          </button>
          <div class="flex min-w-[220px] flex-1 items-center gap-1.5">
            <input
              type="text"
              bind:value={declineReason}
              placeholder="Reason to decline / request review..."
              class="flex-1 rounded-xl border border-white/10 bg-[#060908] px-3 py-1.5 text-xs text-stone-200 outline-none focus:border-amber-400"
            />
            <button
              type="button"
              disabled={busy}
              onclick={handleDecline}
              class="rounded-xl border border-amber-400/50 bg-amber-400/12 px-3 py-1.5 text-xs font-semibold text-amber-200 transition hover:bg-amber-400/20 disabled:opacity-40"
            >
              Decline → NEEDS_REVIEW
            </button>
          </div>
        </div>
      </div>

      <!-- Ruled-Out Alternatives -->
      <div class="surface-card rounded-2xl p-5 xl:col-span-5">
        <h3 class="mb-3 font-display text-xs font-bold tracking-wider text-stone-300 uppercase">
          Ruled-Out Alternatives ({attr.ruled_out.length})
        </h3>
        {#if attr.ruled_out.length === 0}
          <div class="surface-inset rounded-xl p-4 text-xs text-stone-500">
            No ruled-out alternatives recorded.
          </div>
        {:else}
          <ul class="space-y-2">
            {#each attr.ruled_out as item, i (i)}
              <li class="surface-inset flex items-start gap-2.5 rounded-xl p-3 text-xs text-stone-300">
                <span class="mt-0.5 font-mono text-[11px] font-bold text-stone-500">✕</span>
                <span>{item}</span>
              </li>
            {/each}
          </ul>
        {/if}
      </div>
    </div>

    <!-- Linked Evidence References -->
    <div class="surface-card rounded-2xl p-5">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 class="font-display text-xs font-bold tracking-wider text-stone-300 uppercase">
          Linked Telemetry Evidence ({filteredEvidence.length})
        </h3>
        <div class="flex gap-1 font-mono text-[10px]">
          {#each (['all', 'metric', 'log', 'trace', 'change'] as const) as f (f)}
            <button
              type="button"
              onclick={() => (evidenceFilter = f)}
              class="rounded-lg border px-2.5 py-0.5 uppercase transition {evidenceFilter === f
                ? 'border-emerald-400/55 bg-emerald-400/15 text-emerald-300'
                : 'border-white/[0.07] bg-[#060908] text-stone-400 hover:text-stone-200'}"
            >
              {f}
            </button>
          {/each}
        </div>
      </div>

      {#if filteredEvidence.length === 0}
        <div class="surface-inset rounded-xl p-4 text-center text-xs text-stone-500">
          No linked evidence items match this filter.
        </div>
      {:else}
        <div class="grid grid-cols-1 gap-2.5 md:grid-cols-2">
          {#each filteredEvidence as ev (ev.id)}
            <div class="surface-inset rounded-xl p-3.5">
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-1.5">
                  <span class="rounded-md border px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase {kindBadgeClass(ev.kind)}">
                    {ev.kind}
                  </span>
                  <span class="font-mono text-xs font-semibold text-stone-100">{ev.id}</span>
                </div>
                {#if ev.evidence_label}
                  <span class="rounded-md bg-white/[0.06] px-1.5 py-0.5 font-mono text-[9px] text-stone-400 uppercase">
                    {ev.evidence_label}
                  </span>
                {/if}
              </div>
              <p class="mt-1.5 font-mono text-[11px] leading-relaxed text-stone-300">{ev.summary}</p>
              {#if ev.timestamp}
                <div class="mt-1 font-mono text-[10px] text-stone-500">{formatBST(ev.timestamp)}</div>
              {/if}
            </div>
          {/each}
        </div>
      {/if}
    </div>
  {/if}
</div>
