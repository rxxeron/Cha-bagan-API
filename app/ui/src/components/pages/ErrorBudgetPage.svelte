<script lang="ts">
  import { formatBST, severityClass, statusClass } from '../../lib/format';
  import { ops, isClosedStatus, type ServiceBudget } from '../../lib/ops';

  interface Props {
    onOpenIncident: (id: string) => void;
  }

  let { onOpenIncident }: Props = $props();

  let budgets = $state<ServiceBudget[]>([]);
  let error = $state<string | null>(null);
  let loaded = $state(false);

  async function load() {
    try {
      budgets = (await ops.getErrorBudget()).services;
      error = null;
    } catch (err) {
      error = err instanceof Error ? err.message : 'Could not load the error budget';
    } finally {
      loaded = true;
    }
  }

  $effect(() => {
    void load();
    const t = setInterval(load, 20000);
    return () => clearInterval(t);
  });

  function tone(remaining: number): string {
    if (remaining < 0.25) return 'bg-red-400';
    if (remaining < 0.5) return 'bg-amber-400';
    return 'bg-emerald-400';
  }
  function minutesOfBudget(b: ServiceBudget, fraction: number): string {
    // Budget expressed as minutes of full outage over the window: (1 - objective) * window.
    const total = (1 - b.objective) * b.window_days * 24 * 60;
    return `${(fraction * total).toFixed(1)} min`;
  }
</script>

<div class="mx-auto w-full max-w-6xl space-y-5 px-4 py-6 lg:px-8">
  <header>
    <h1 class="font-display text-xl font-bold text-stone-100">Error budget</h1>
    <p class="text-sm text-stone-400">
      For the engineering manager: how much of each service's error budget is left, and which incidents spent it.
      Shares are measured from the SLO evaluation of each incident.
    </p>
  </header>
  {#if error}<p class="rounded-lg border border-red-400/30 bg-red-400/10 px-3 py-2 text-xs text-red-200">{error}</p>{/if}
  {#if loaded && budgets.length === 0}
    <p class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] px-4 py-10 text-center text-sm text-stone-400">No service has an SLO configured.</p>
  {/if}

  {#each budgets as b (b.service)}
    <section class="space-y-3 rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-4" aria-labelledby="bud-{b.service}">
      <div class="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="bud-{b.service}" class="text-base font-semibold text-stone-100">
          <span class="font-mono">{b.service}</span>
          <span class="ml-2 text-xs font-normal text-stone-400">{b.owner} · objective {(b.objective * 100).toFixed(2)}% over {b.window_days} days · {b.budgeting_method}</span>
        </h2>
        <span class="text-xs text-stone-400">{b.open_incidents} open incident{b.open_incidents === 1 ? '' : 's'}</span>
      </div>

      <div>
        <div class="flex flex-wrap justify-between gap-2 text-sm">
          <span class="font-semibold tabular-nums {b.remaining_fraction < 0.25 ? 'text-red-300' : b.remaining_fraction < 0.5 ? 'text-amber-200' : 'text-emerald-300'}">
            {(b.remaining_fraction * 100).toFixed(2)}% remaining
          </span>
          <span class="tabular-nums text-stone-400">
            {(b.consumed_fraction * 100).toFixed(2)}% used ≈ {minutesOfBudget(b, b.consumed_fraction)} of {minutesOfBudget(b, 1)} allowed
          </span>
        </div>
        <div class="mt-1.5 h-3 rounded bg-white/[0.06]" role="img" aria-label="{(b.remaining_fraction * 100).toFixed(1)} percent of the error budget remaining">
          <div class="h-3 rounded {tone(b.remaining_fraction)}" style="width:{Math.max(0, Math.min(100, b.remaining_fraction * 100)).toFixed(2)}%"></div>
        </div>
      </div>

      <div class="overflow-x-auto">
        <table class="w-full min-w-[640px] text-left text-xs">
          <thead class="text-[11px] tracking-wide text-stone-400 uppercase">
            <tr><th class="py-1.5 pr-3 font-medium">Incident</th><th class="py-1.5 pr-3 font-medium">Level</th><th class="py-1.5 pr-3 font-medium">Status</th><th class="py-1.5 pr-3 text-right font-medium">Peak burn</th><th class="py-1.5 pr-3 text-right font-medium">Budget it used</th><th class="py-1.5 pr-3 font-medium">Share of spend</th></tr>
          </thead>
          <tbody>
            {#each b.consumers as c (c.id)}
              <tr class="border-t border-white/[0.05]">
                <td class="py-2 pr-3">
                  <button type="button" onclick={() => onOpenIncident(c.id)} class="text-left text-sky-300 hover:underline">{c.title}</button>
                  <div class="font-mono text-[11px] text-stone-500">{c.id} · {c.scenario === 'live-mesh' ? 'live mesh' : `scenario ${c.scenario}`} · {formatBST(c.created_at, true)}</div>
                </td>
                <td class="py-2 pr-3"><span class="rounded-md border px-1.5 py-0.5 font-mono text-[11px] whitespace-nowrap {severityClass(c.severity)}">{c.severity}</span></td>
                <td class="py-2 pr-3"><span class="rounded-md border px-1.5 py-0.5 font-mono text-[11px] whitespace-nowrap {statusClass(c.status)}">{isClosedStatus(c.status) ? c.status : `${c.status} (open)`}</span></td>
                <td class="py-2 pr-3 text-right font-mono tabular-nums">{c.burn_rate.toFixed(1)}×</td>
                <td class="py-2 pr-3 text-right font-mono tabular-nums">{(c.budget_consumed_fraction * 100).toFixed(3)}%</td>
                <td class="py-2 pr-3">
                  <div class="flex items-center gap-2">
                    <div class="h-2 w-24 rounded bg-white/[0.06]"><div class="h-2 rounded bg-red-400" style="width:{Math.min(100, c.share_of_budget_used * 100).toFixed(1)}%"></div></div>
                    <span class="font-mono tabular-nums text-stone-300">{(c.share_of_budget_used * 100).toFixed(1)}%</span>
                  </div>
                </td>
              </tr>
            {:else}
              <tr><td colspan="6" class="py-6 text-center text-stone-500">No incidents have used this budget.</td></tr>
            {/each}
          </tbody>
        </table>
      </div>
    </section>
  {/each}
</div>
