<script lang="ts">
  export interface SafetyConfirmPayload {
    kind: 'kill_switch' | 'execute_action' | 'reset_demo';
    title: string;
    subtitle: string;
    target: string;
    scope: string;
    idempotencyClass?: string;
    idempotencyKey?: string;
    reversible?: boolean;
    actorName: string;
    actorRole: string;
    requireReason?: boolean;
    defaultReason?: string;
    confirmLabel: string;
  }

  interface Props {
    open: boolean;
    payload: SafetyConfirmPayload | null;
    busy: boolean;
    onCancel: () => void;
    onConfirm: (reason: string) => Promise<void>;
  }

  let { open, payload, busy, onCancel, onConfirm }: Props = $props();
  let reason = $state('');

  $effect(() => {
    if (open && payload) {
      reason = payload.defaultReason || '';
    }
  });

  const isKill = $derived(payload?.kind === 'kill_switch');
</script>

{#if open && payload}
  <div
    class="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
    role="dialog"
    aria-modal="true"
    aria-label={payload.title}
  >
    <div class="surface-card w-full max-w-lg overflow-hidden rounded-2xl border {isKill ? 'border-red-500/50' : 'border-emerald-400/35'} shadow-[0_24px_80px_rgba(0,0,0,0.85)]">
      <div class="flex items-start justify-between gap-3 border-b border-white/[0.07] px-6 py-4 {isKill ? 'bg-red-950/35' : 'bg-emerald-950/25'}">
        <div class="flex items-center gap-3">
          <div class="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border {isKill ? 'border-red-500/50 bg-red-500/20 text-red-300' : 'border-emerald-400/40 bg-emerald-400/15 text-emerald-300'}">
            {#if isKill}
              <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
                <path d="M18.36 6.64a9 9 0 1 1-12.73 0" />
                <line x1="12" y1="2" x2="12" y2="12" />
              </svg>
            {:else}
              <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
              </svg>
            {/if}
          </div>
          <div>
            <h2 class="font-display text-sm font-bold text-white">{payload.title}</h2>
            <p class="mt-0.5 text-xs text-stone-300">{payload.subtitle}</p>
          </div>
        </div>
        <button
          type="button"
          onclick={onCancel}
          class="rounded-md p-1 font-mono text-xs text-stone-400 hover:bg-white/5 hover:text-white"
        >✕</button>
      </div>

      <div class="space-y-4 px-6 py-5 text-xs">
        <div class="surface-inset grid grid-cols-2 gap-3 rounded-xl p-4 font-mono">
          <div>
            <div class="text-[10px] tracking-wider text-stone-500 uppercase">Target / Action</div>
            <div class="mt-1 font-semibold break-all text-stone-100">{payload.target}</div>
          </div>
          <div>
            <div class="text-[10px] tracking-wider text-stone-500 uppercase">Scope</div>
            <div class="mt-1 font-semibold {isKill ? 'text-red-300' : 'text-emerald-300'}">{payload.scope}</div>
          </div>
          {#if payload.idempotencyClass}
            <div>
              <div class="text-[10px] tracking-wider text-stone-500 uppercase">Idempotency Class</div>
              <div class="mt-1 font-semibold text-emerald-300">{payload.idempotencyClass}</div>
            </div>
          {/if}
          {#if payload.reversible !== undefined}
            <div>
              <div class="text-[10px] tracking-wider text-stone-500 uppercase">Reversibility</div>
              <div class="mt-1 font-semibold {payload.reversible ? 'text-emerald-300' : 'text-amber-300'}">
                {payload.reversible ? 'Reversible (Saga undo)' : 'Non-reversible'}
              </div>
            </div>
          {/if}
          {#if payload.idempotencyKey}
            <div class="col-span-2">
              <div class="text-[10px] tracking-wider text-stone-500 uppercase">Idempotency Key</div>
              <div class="mt-1 break-all text-emerald-200">{payload.idempotencyKey}</div>
            </div>
          {/if}
          <div class="col-span-2 flex items-center justify-between border-t border-white/[0.06] pt-2.5">
            <span class="text-[10px] tracking-wider text-stone-500 uppercase">Authenticated Operator</span>
            <span class="font-semibold text-stone-200">
              {payload.actorName} <span class="text-emerald-300">({payload.actorRole})</span>
            </span>
          </div>
        </div>

        {#if payload.requireReason}
          <label class="block">
            <span class="text-[11px] font-medium text-stone-300">Audit Reason (recorded in immutable log)</span>
            <input
              type="text"
              bind:value={reason}
              required
              placeholder="Explain why this safety action is being invoked..."
              class="mt-1.5 w-full rounded-xl border border-white/10 bg-[#060908] px-3 py-2 text-xs text-stone-100 outline-none focus:border-red-500/70"
            />
          </label>
        {/if}
      </div>

      <div class="flex items-center justify-end gap-2.5 border-t border-white/[0.07] bg-[#080C0A] px-6 py-3.5">
        <button
          type="button"
          disabled={busy}
          onclick={onCancel}
          class="rounded-xl border border-white/10 bg-white/[0.03] px-4 py-2 text-xs font-medium text-stone-300 transition hover:bg-white/[0.07] hover:text-white"
        >
          Cancel
        </button>
        <button
          type="button"
          disabled={busy || (payload.requireReason && !reason.trim())}
          onclick={() => onConfirm(reason.trim())}
          class="rounded-xl px-4 py-2 font-display text-xs font-bold shadow-lg transition disabled:opacity-40 {isKill
            ? 'bg-red-600 text-white shadow-red-900/40 hover:bg-red-500'
            : 'bg-emerald-400 text-stone-950 shadow-emerald-950/40 hover:bg-emerald-300'}"
        >
          {busy ? 'Executing...' : payload.confirmLabel}
        </button>
      </div>
    </div>
  </div>
{/if}
