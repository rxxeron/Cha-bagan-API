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
    class="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
    role="dialog"
    aria-modal="true"
    aria-label={payload.title}
  >
    <div class="w-full max-w-lg overflow-hidden rounded-2xl border {isKill ? 'border-red-500/50' : 'border-violet-500/40'} bg-[#0F1624] shadow-[0_24px_80px_rgba(0,0,0,0.8)]">
      <!-- Header -->
      <div class="flex items-start justify-between gap-3 border-b border-white/[0.07] px-6 py-4 {isKill ? 'bg-red-950/35' : 'bg-violet-950/25'}">
        <div class="flex items-center gap-3">
          <div class="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border {isKill ? 'border-red-500/50 bg-red-500/20 text-red-300' : 'border-violet-500/40 bg-violet-500/20 text-violet-300'}">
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
            <h2 class="text-sm font-bold text-white">{payload.title}</h2>
            <p class="mt-0.5 text-xs text-slate-300">{payload.subtitle}</p>
          </div>
        </div>
        <button
          type="button"
          onclick={onCancel}
          class="rounded-md p-1 font-mono text-xs text-slate-400 hover:bg-white/5 hover:text-white"
        >✕</button>
      </div>

      <!-- Details Grid -->
      <div class="space-y-4 px-6 py-5 text-xs">
        <div class="grid grid-cols-2 gap-3 rounded-xl border border-white/[0.07] bg-[#080C14] p-4 font-mono">
          <div>
            <div class="text-[10px] uppercase tracking-wider text-slate-500">Target / Action</div>
            <div class="mt-1 font-semibold text-slate-100 break-all">{payload.target}</div>
          </div>
          <div>
            <div class="text-[10px] uppercase tracking-wider text-slate-500">Scope</div>
            <div class="mt-1 font-semibold {isKill ? 'text-red-300' : 'text-cyan-300'}">{payload.scope}</div>
          </div>
          {#if payload.idempotencyClass}
            <div>
              <div class="text-[10px] uppercase tracking-wider text-slate-500">Idempotency Class</div>
              <div class="mt-1 font-semibold text-emerald-300">{payload.idempotencyClass}</div>
            </div>
          {/if}
          {#if payload.reversible !== undefined}
            <div>
              <div class="text-[10px] uppercase tracking-wider text-slate-500">Reversibility</div>
              <div class="mt-1 font-semibold {payload.reversible ? 'text-emerald-300' : 'text-amber-300'}">
                {payload.reversible ? 'Reversible (Saga undo)' : 'Non-reversible'}
              </div>
            </div>
          {/if}
          {#if payload.idempotencyKey}
            <div class="col-span-2">
              <div class="text-[10px] uppercase tracking-wider text-slate-500">Idempotency Key</div>
              <div class="mt-1 text-cyan-200 break-all">{payload.idempotencyKey}</div>
            </div>
          {/if}
          <div class="col-span-2 border-t border-white/[0.06] pt-2.5 flex items-center justify-between">
            <span class="text-[10px] uppercase tracking-wider text-slate-500">Authenticated Operator</span>
            <span class="font-semibold text-slate-200">
              {payload.actorName} <span class="text-cyan-400">({payload.actorRole})</span>
            </span>
          </div>
        </div>

        {#if payload.requireReason}
          <label class="block">
            <span class="text-[11px] font-medium text-slate-300">Audit Reason (recorded in immutable log)</span>
            <input
              type="text"
              bind:value={reason}
              required
              placeholder="Explain why this safety action is being invoked..."
              class="mt-1.5 w-full rounded-lg border border-white/10 bg-[#080C14] px-3 py-2 text-xs text-slate-100 outline-none focus:border-red-500/70"
            />
          </label>
        {/if}
      </div>

      <!-- Footer -->
      <div class="flex items-center justify-end gap-2.5 border-t border-white/[0.07] bg-[#0B111E] px-6 py-3.5">
        <button
          type="button"
          disabled={busy}
          onclick={onCancel}
          class="rounded-lg border border-white/10 bg-white/[0.03] px-4 py-2 text-xs font-medium text-slate-300 transition hover:bg-white/[0.07] hover:text-white"
        >
          Cancel
        </button>
        <button
          type="button"
          disabled={busy || (payload.requireReason && !reason.trim())}
          onclick={() => onConfirm(reason.trim())}
          class="rounded-lg px-4 py-2 text-xs font-bold text-white shadow-lg transition disabled:opacity-40 {isKill
            ? 'bg-red-600 hover:bg-red-500 shadow-red-900/40'
            : 'bg-violet-600 hover:bg-violet-500 shadow-violet-900/40'}"
        >
          {busy ? 'Executing...' : payload.confirmLabel}
        </button>
      </div>
    </div>
  </div>
{/if}
