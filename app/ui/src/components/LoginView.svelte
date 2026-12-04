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
        errorMsg = `${err.code}: ${err.message}${err.detail ? ` — ${err.detail}` : ''}`;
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

<div class="relative flex min-h-screen flex-col items-center justify-center overflow-hidden bg-[#080C14] px-4 py-10 text-slate-100">
  <!-- Subtle ambient radial glow -->
  <div class="pointer-events-none absolute -top-40 left-1/2 h-[420px] w-[720px] -translate-x-1/2 rounded-full bg-cyan-500/8 blur-[120px]"></div>

  <div class="relative z-10 w-full max-w-4xl overflow-hidden rounded-2xl border border-white/[0.08] bg-[#0F1624] shadow-[0_24px_80px_rgba(0,0,0,0.65)]">
    <div class="grid grid-cols-1 lg:grid-cols-12">
      <!-- Left: Brand + Credentials Form -->
      <div class="flex flex-col justify-between border-b border-white/[0.06] p-7 sm:p-9 lg:col-span-5 lg:border-b-0 lg:border-r">
        <div>
          <div class="flex items-center gap-3">
            <div class="flex h-10 w-10 items-center justify-center rounded-xl border border-emerald-500/35 bg-emerald-500/10 text-emerald-400">
              <svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <path d="M12 2L2 7l10 5 10-5-10-5z" />
                <path d="M2 17l10 5 10-5" />
                <path d="M2 12l10 5 10-5" />
              </svg>
            </div>
            <div>
              <div class="text-base font-bold tracking-tight text-white">CHA-BAGAN OPS AI</div>
              <div class="font-mono text-[11px] text-cyan-400/90">Kolapata Pay · Mesh Command</div>
            </div>
          </div>

          <h1 class="mt-7 text-xl font-semibold tracking-tight text-slate-100">
            Operator Sign In
          </h1>
          <p class="mt-1.5 text-xs leading-relaxed text-slate-400">
            Authenticate with an operator role to access SLO burn-rate telemetry, bounded remediation, and the global kill switch.
          </p>

          <form onsubmit={handleSubmit} class="mt-6 space-y-4">
            <label class="block">
              <span class="text-[11px] font-medium text-slate-300">Operator Username</span>
              <input
                type="text"
                bind:value={username}
                required
                autocomplete="username"
                placeholder="sre-oncall"
                class="mt-1.5 w-full rounded-lg border border-white/10 bg-[#080C14] px-3.5 py-2.5 font-mono text-xs text-slate-100 outline-none transition focus:border-cyan-500/70 focus:ring-2 focus:ring-cyan-500/20"
              />
            </label>

            <label class="block">
              <span class="text-[11px] font-medium text-slate-300">Password</span>
              <input
                type="password"
                bind:value={password}
                required
                autocomplete="current-password"
                placeholder="••••••••••••"
                class="mt-1.5 w-full rounded-lg border border-white/10 bg-[#080C14] px-3.5 py-2.5 font-mono text-xs text-slate-100 outline-none transition focus:border-cyan-500/70 focus:ring-2 focus:ring-cyan-500/20"
              />
              <span class="mt-1 block font-mono text-[10px] text-slate-500">
                Demo password: chabagan-2026 (via AUTH_DEMO_PASSWORD)
              </span>
            </label>

            {#if errorMsg}
              <div class="rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-200">
                {errorMsg}
              </div>
            {/if}

            <button
              type="submit"
              disabled={submitting}
              class="flex w-full items-center justify-center gap-2 rounded-lg bg-cyan-500 px-4 py-2.5 text-xs font-semibold text-slate-950 shadow-lg shadow-cyan-500/20 transition hover:bg-cyan-400 disabled:opacity-50"
            >
              {#if submitting}
                <span class="h-3.5 w-3.5 animate-spin rounded-full border-2 border-slate-950 border-t-transparent"></span>
                <span>Authenticating...</span>
              {:else}
                <span>Sign In to Command Console →</span>
              {/if}
            </button>
          </form>
        </div>

        <div class="mt-7 pt-4 border-t border-white/[0.06] font-mono text-[10px] text-slate-500">
          Session token stored in sessionStorage · Bearer RBAC
        </div>
      </div>

      <!-- Right: Seeded Operator Role Cards -->
      <div class="bg-[#0B111E]/70 p-7 sm:p-9 lg:col-span-7">
        <div class="flex items-center justify-between">
          <div>
            <h2 class="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Seeded Demo Operator Accounts
            </h2>
            <p class="mt-1 text-xs text-slate-400">
              Select a role card to pre-fill credentials and inspect RBAC permissions.
            </p>
          </div>
          <span class="rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 font-mono text-[10px] text-slate-400">
            4 roles
          </span>
        </div>

        <div class="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2">
          {#each accounts as acc (acc.username)}
            {@const active = selectedUsername === acc.username}
            <button
              type="button"
              onclick={() => selectAccount(acc)}
              class="group flex flex-col justify-between rounded-xl border p-4 text-left transition {active
                ? 'border-cyan-500/60 bg-cyan-500/[0.08] ring-1 ring-cyan-500/30'
                : 'border-white/[0.07] bg-[#0F1624] hover:border-white/15 hover:bg-[#141E30]'}"
            >
              <div>
                <div class="flex items-center justify-between gap-2">
                  <span class="text-sm font-semibold text-slate-100 group-hover:text-white">
                    {acc.display_name}
                  </span>
                  <span
                    class="h-2 w-2 rounded-full {active ? 'bg-cyan-400 shadow-[0_0_8px_#22d3ee]' : 'bg-slate-600'}"
                  ></span>
                </div>
                <div class="mt-1 flex items-center gap-2 font-mono text-[11px] text-slate-400">
                  <span class="text-cyan-300/90">{acc.username}</span>
                  {#if acc.team}
                    <span class="text-slate-600">·</span>
                    <span>{acc.team}</span>
                  {/if}
                </div>
              </div>

              <div class="mt-3.5 flex flex-wrap gap-1.5">
                {#each permissionPills(acc.permissions) as pill (pill.label)}
                  <span
                    class="rounded-md border px-1.5 py-0.5 font-mono text-[10px] {pill.enabled
                      ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                      : 'border-white/[0.06] bg-white/[0.02] text-slate-500 line-through'}"
                  >
                    {pill.label}
                  </span>
                {/each}
              </div>
            </button>
          {/each}
        </div>
      </div>
    </div>

    <!-- Security Posture Footer -->
    <div class="flex flex-wrap items-center justify-center gap-x-4 gap-y-1 border-t border-white/[0.06] bg-[#080C14]/80 px-6 py-3 font-mono text-[10px] text-slate-400">
      <span>RBAC Enforced</span>
      <span class="text-slate-600">·</span>
      <span>Code-Level Guardrails</span>
      <span class="text-slate-600">·</span>
      <span>Immutable Audit Trail</span>
      <span class="text-slate-600">·</span>
      <span>UTC+6 BST</span>
    </div>
  </div>
</div>
