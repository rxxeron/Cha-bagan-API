<script lang="ts">
  import { onMount } from 'svelte';
  import { api, ApiError } from '../lib/api';
  import type { AuthAccount, AuthSession } from '../lib/types';

  interface Props {
    onAuthenticated: (session: AuthSession) => void;
  }

  let { onAuthenticated }: Props = $props();

  const FALLBACK_ACCOUNTS: AuthAccount[] = [
    {
      username: 'sre-oncall',
      display_name: 'SRE On Call',
      role: 'sre-oncall',
      team: 'TEAM-PAYMENTS',
      permissions: { can_approve: true, can_execute: true, can_close: true, can_kill_switch: true, can_swap_adapters: false },
      demo_hint: 'chabagan-2026',
    },
    {
      username: 'platform-engineer',
      display_name: 'Platform Engineer',
      role: 'platform-engineer',
      team: 'TEAM-PLATFORM',
      permissions: { can_approve: true, can_execute: true, can_close: true, can_kill_switch: true, can_swap_adapters: true },
      demo_hint: 'chabagan-2026',
    },
    {
      username: 'service-owner',
      display_name: 'Service Owner',
      role: 'service-owner',
      team: 'TEAM-LEDGER',
      permissions: { can_approve: true, can_execute: false, can_close: true, can_kill_switch: false, can_swap_adapters: false },
      demo_hint: 'chabagan-2026',
    },
    {
      username: 'engineering-manager',
      display_name: 'Engineering Manager',
      role: 'engineering-manager',
      team: 'TEAM-ENGINEERING',
      permissions: { can_approve: true, can_execute: false, can_close: true, can_kill_switch: true, can_swap_adapters: false },
      demo_hint: 'chabagan-2026',
    },
  ];

  let accounts = $state<AuthAccount[]>(FALLBACK_ACCOUNTS);
  let selectedUsername = $state('sre-oncall');
  let username = $state('sre-oncall');
  let password = $state('chabagan-2026');
  let submitting = $state(false);
  let errorMsg = $state<string | null>(null);

  onMount(async () => {
    try {
      const list = await api.getAuthAccounts();
      if (list.length > 0) {
        accounts = list;
        selectAccount(list[0]);
      }
    } catch {
      // Keep fallback seeded accounts if /auth/accounts is unreachable
    }
  });

  function selectAccount(acc: AuthAccount) {
    selectedUsername = acc.username;
    username = acc.username;
    password = 'chabagan-2026';
    errorMsg = null;
  }

  function permissionPills(perms: AuthAccount['permissions']): Array<{ label: string; enabled: boolean }> {
    if (Array.isArray(perms)) {
      const set = new Set(perms.map((p) => p.toLowerCase()));
      return [
        { label: 'Approve', enabled: set.has('approve') || set.has('can_approve') },
        { label: 'Execute', enabled: set.has('execute') || set.has('can_execute') },
        { label: 'Kill Switch', enabled: set.has('kill_switch') || set.has('can_kill_switch') },
        { label: 'Close', enabled: set.has('close') || set.has('can_close') },
      ];
    }
    return [
      { label: 'Approve', enabled: Boolean(perms.can_approve) },
      { label: 'Execute', enabled: Boolean(perms.can_execute) },
      { label: 'Kill Switch', enabled: Boolean(perms.can_kill_switch) },
      { label: 'Close', enabled: Boolean(perms.can_close) },
    ];
  }

  async function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    submitting = true;
    errorMsg = null;
    try {
      const session = await api.login(username.trim(), password);
      onAuthenticated(session);
    } catch (err) {
      if (err instanceof ApiError) {
        const extra = err.detail && err.detail !== err.message ? ` — ${err.detail}` : '';
        errorMsg = `${err.code}: ${err.message}${extra}`;
      } else if (err instanceof Error) {
        errorMsg = err.message;
      } else {
        errorMsg = 'Authentication failed. Check backend connection and credentials.';
      }
    } finally {
      submitting = false;
    }
  }
</script>

<div class="relative flex min-h-screen flex-col items-center justify-center overflow-hidden bg-[#060908] px-4 py-10 text-stone-100">
  <!-- Topographic Tea-Terrace Vector Backdrop -->
  <svg
    class="pointer-events-none fixed inset-0 h-full w-full opacity-[0.16]"
    viewBox="0 0 1440 900"
    preserveAspectRatio="none"
    fill="none"
    aria-hidden="true"
  >
    <path d="M-80 760 C 260 640, 520 820, 880 690 C 1180 580, 1340 650, 1520 560" stroke="#34d399" stroke-width="1" />
    <path d="M-80 680 C 240 560, 560 730, 910 600 C 1200 490, 1360 560, 1520 470" stroke="#34d399" stroke-width="0.9" stroke-opacity="0.7" />
    <path d="M-80 600 C 280 480, 580 640, 930 510 C 1220 400, 1380 470, 1520 380" stroke="#34d399" stroke-width="0.8" stroke-opacity="0.5" />
    <path d="M-80 520 C 310 400, 610 550, 960 420 C 1240 315, 1390 375, 1520 295" stroke="#fbbf24" stroke-width="0.7" stroke-opacity="0.35" />
    <path d="M-80 440 C 340 325, 640 465, 990 335 C 1260 235, 1410 290, 1520 215" stroke="#34d399" stroke-width="0.6" stroke-opacity="0.3" />
    <path d="M-80 360 C 360 250, 660 380, 1020 255 C 1280 165, 1420 210, 1520 140" stroke="#34d399" stroke-width="0.5" stroke-opacity="0.2" />
  </svg>

  <!-- Ambient Jade & Warm Brass Glow -->
  <div class="pointer-events-none absolute -top-48 left-1/3 h-[460px] w-[760px] -translate-x-1/2 rounded-full bg-emerald-500/10 blur-[140px]"></div>
  <div class="pointer-events-none absolute -bottom-40 right-1/4 h-[340px] w-[540px] rounded-full bg-amber-500/7 blur-[130px]"></div>

  <div class="surface-card relative z-10 w-full max-w-5xl overflow-hidden rounded-3xl">
    <div class="grid grid-cols-1 lg:grid-cols-12">
      <!-- Left: Editorial Identity & Live Mesh Constellation -->
      <div class="relative flex flex-col justify-between border-b border-white/[0.07] bg-gradient-to-b from-emerald-950/25 via-transparent to-transparent p-7 sm:p-10 lg:col-span-5 lg:border-b-0 lg:border-r">
        <div>
          <div class="inline-flex items-center gap-2.5 rounded-full border border-emerald-400/25 bg-emerald-500/10 px-3 py-1">
            <span class="h-1.5 w-1.5 rounded-full bg-emerald-400 shadow-[0_0_8px_#34d399]"></span>
            <span class="font-mono text-[10px] font-semibold tracking-widest text-emerald-300 uppercase">
              Kolapata Pay · Mesh Command
            </span>
          </div>

          <h1 class="mt-6 font-display text-3xl font-bold tracking-tight text-white sm:text-4xl">
            CHA-BAGAN
            <span class="font-editorial block text-3xl font-normal italic text-emerald-300 sm:text-4xl">
              Incident Commander
            </span>
          </h1>

          <p class="mt-3 text-xs leading-relaxed text-stone-400">
            In a Sylhet tea garden, the <span class="pr-0.5 text-stone-200 italic">sardar</span> tends the daily rows while the owner holds the big decisions. Bounded AI runs the mesh under code-enforced guardrails and human authority.
          </p>

          <!-- Decorative Mini Mesh Constellation -->
          <div class="surface-inset mt-6 rounded-2xl p-4">
            <div class="mb-2 flex items-center justify-between font-mono text-[9px] tracking-wider text-stone-400 uppercase">
              <span>Edge Mesh Topology</span>
              <span class="text-emerald-400">8 Stages · R1–R17</span>
            </div>
            <svg viewBox="0 0 320 96" class="h-24 w-full" aria-hidden="true">
              <!-- Flow lines -->
              <line x1="48" y1="48" x2="146" y2="48" stroke="#34d399" stroke-opacity="0.45" stroke-width="1.5" class="animate-mesh-flow" />
              <path d="M 164 48 C 205 48, 210 20, 252 20" stroke="#34d399" stroke-opacity="0.45" stroke-width="1.5" fill="none" class="animate-mesh-flow" />
              <line x1="164" y1="48" x2="252" y2="48" stroke="#fbbf24" stroke-opacity="0.55" stroke-width="1.5" class="animate-mesh-flow" />
              <path d="M 164 48 C 205 48, 210 76, 252 76" stroke="#34d399" stroke-opacity="0.45" stroke-width="1.5" fill="none" class="animate-mesh-flow" />

              <!-- Nodes -->
              <g>
                <circle cx="40" cy="48" r="10" fill="#0b100e" stroke="#34d399" stroke-width="1.5" />
                <text x="40" y="70" text-anchor="middle" fill="#a8a29e" font-size="8" font-family="JetBrains Mono">gateway</text>
              </g>
              <g>
                <circle cx="155" cy="48" r="12" fill="#0b100e" stroke="#34d399" stroke-width="2" />
                <circle cx="155" cy="48" r="4" fill="#34d399" />
                <text x="155" y="72" text-anchor="middle" fill="#e7e5e4" font-size="8.5" font-family="JetBrains Mono">payments-api</text>
              </g>
              <g>
                <circle cx="260" cy="20" r="7" fill="#0b100e" stroke="#34d399" stroke-width="1.4" />
                <text x="274" y="23" fill="#a8a29e" font-size="8" font-family="JetBrains Mono">kyc</text>
              </g>
              <g>
                <circle cx="260" cy="48" r="8" fill="#0b100e" stroke="#fbbf24" stroke-width="1.6" />
                <text x="274" y="51" fill="#fde68a" font-size="8" font-family="JetBrains Mono">ledger</text>
              </g>
              <g>
                <circle cx="260" cy="76" r="7" fill="#0b100e" stroke="#34d399" stroke-width="1.4" />
                <text x="274" y="79" fill="#a8a29e" font-size="8" font-family="JetBrains Mono">fx-rates</text>
              </g>
            </svg>
          </div>
        </div>

        <div class="mt-6 flex items-center justify-between border-t border-white/[0.06] pt-4 font-mono text-[10px] text-stone-500">
          <span>Hexagonal Core · Pure Stdlib</span>
          <span class="text-emerald-400/80">UTC+6 BST</span>
        </div>
      </div>

      <!-- Right: Credentials & Role Cards -->
      <div class="p-7 sm:p-10 lg:col-span-7">
        <div class="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 class="font-display text-lg font-semibold text-white">Operator Authentication</h2>
            <p class="mt-0.5 text-xs text-stone-400">
              Select a seeded role card to pre-fill RBAC credentials, then enter the console.
            </p>
          </div>
          <span class="rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 font-mono text-[10px] text-stone-400">
            Bearer RBAC
          </span>
        </div>

        <!-- 4 Role Cards -->
        <div class="mt-5 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          {#each accounts as acc (acc.username)}
            {@const active = selectedUsername === acc.username}
            <button
              type="button"
              onclick={() => selectAccount(acc)}
              class="group relative flex flex-col justify-between rounded-2xl border p-3.5 text-left transition-all {active
                ? 'border-emerald-400/60 bg-emerald-500/[0.08] shadow-[0_0_24px_-8px_rgba(52,211,153,0.4)]'
                : 'border-white/[0.07] bg-[#0B100E] hover:border-white/20 hover:bg-[#111815]'}"
            >
              <div class="flex items-start justify-between gap-2">
                <div>
                  <div class="text-xs font-semibold text-stone-100 group-hover:text-white">
                    {acc.display_name}
                  </div>
                  <div class="mt-0.5 font-mono text-[10px] text-emerald-300/90">
                    {acc.username}
                    {#if acc.team}
                      <span class="text-stone-600"> · </span>
                      <span class="text-stone-400">{acc.team}</span>
                    {/if}
                  </div>
                </div>
                <span
                  class="mt-1 h-2 w-2 rounded-full transition {active
                    ? 'bg-emerald-400 shadow-[0_0_10px_#34d399]'
                    : 'bg-stone-700'}"
                ></span>
              </div>

              <div class="mt-3 flex flex-wrap gap-1">
                {#each permissionPills(acc.permissions) as pill (pill.label)}
                  <span
                    class="rounded-md border px-1.5 py-0.5 font-mono text-[9px] {pill.enabled
                      ? 'border-emerald-500/25 bg-emerald-500/10 text-emerald-300'
                      : 'border-white/[0.05] bg-white/[0.02] text-stone-600 line-through'}"
                  >
                    {pill.label}
                  </span>
                {/each}
              </div>
            </button>
          {/each}
        </div>

        <!-- Login Form -->
        <form onsubmit={handleSubmit} class="surface-inset mt-5 space-y-3.5 rounded-2xl p-4 sm:p-5">
          <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label class="block">
              <span class="text-[11px] font-medium text-stone-300">Operator Username</span>
              <input
                type="text"
                bind:value={username}
                required
                autocomplete="username"
                placeholder="sre-oncall"
                class="mt-1 w-full rounded-xl border border-white/10 bg-[#060908] px-3 py-2 font-mono text-xs text-stone-100 outline-none transition focus:border-emerald-400/70 focus:ring-2 focus:ring-emerald-400/15"
              />
            </label>

            <label class="block">
              <span class="text-[11px] font-medium text-stone-300">Passkey</span>
              <input
                type="password"
                bind:value={password}
                required
                autocomplete="current-password"
                placeholder="••••••••••••"
                class="mt-1 w-full rounded-xl border border-white/10 bg-[#060908] px-3 py-2 font-mono text-xs text-stone-100 outline-none transition focus:border-emerald-400/70 focus:ring-2 focus:ring-emerald-400/15"
              />
            </label>
          </div>

          <div class="flex flex-wrap items-center justify-between gap-2 font-mono text-[10px] text-stone-500">
            <span>Demo passkey: <span class="text-stone-300">chabagan-2026</span> (via AUTH_DEMO_PASSWORD)</span>
            <span>Session-scoped Bearer token</span>
          </div>

          {#if errorMsg}
            <div class="rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-200">
              {errorMsg}
            </div>
          {/if}

          <button
            type="submit"
            disabled={submitting}
            class="flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-400 px-4 py-2.5 font-display text-xs font-bold tracking-wide text-stone-950 shadow-[0_8px_28px_-6px_rgba(52,211,153,0.45)] transition hover:bg-emerald-300 disabled:opacity-50"
          >
            {#if submitting}
              <span class="h-3.5 w-3.5 animate-spin rounded-full border-2 border-stone-950 border-t-transparent"></span>
              <span>Verifying Operator Clearance...</span>
            {:else}
              <span>Enter Command Console →</span>
            {/if}
          </button>
        </form>
      </div>
    </div>

    <!-- Security Posture Footer -->
    <div class="flex flex-wrap items-center justify-center gap-x-5 gap-y-1 border-t border-white/[0.06] bg-[#060908]/80 px-6 py-2.5 font-mono text-[10px] text-stone-500">
      <span>RBAC Enforced</span>
      <span class="text-stone-700">·</span>
      <span>Code-Enforced Guardrails</span>
      <span class="text-stone-700">·</span>
      <span>Event-Sourced Audit Trail</span>
      <span class="text-stone-700">·</span>
      <span>2-Step Safety Gates</span>
    </div>
  </div>
</div>
