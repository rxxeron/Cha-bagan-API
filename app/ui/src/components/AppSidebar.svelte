<script lang="ts">
  import {
    LayoutDashboard,
    Siren,
    Server,
    GitPullRequest,
    ScrollText,
    ShieldCheck,
    Settings,
    Bot,
    MessageSquare,
    Users,
    Gauge,
  } from 'lucide-svelte';

  export type AppPage = 'command' | 'incident-list' | 'team' | 'budget' | 'ai' | 'chat' | 'services' | 'changes' | 'logs' | 'audit' | 'settings';

  interface Props {
    active: AppPage | 'incidents';
    activeIncidents: number;
    onNavigate: (page: AppPage) => void;
  }

  let { active, activeIncidents, onNavigate }: Props = $props();

  const items: { id: AppPage; label: string; icon: typeof LayoutDashboard; hint: string }[] = [
    { id: 'command', label: 'Overview', icon: LayoutDashboard, hint: 'Live health, burn and alerts' },
    { id: 'incident-list', label: 'Incidents', icon: Siren, hint: 'All incidents by level and type' },
    { id: 'team', label: 'My team', icon: Users, hint: 'Service owner: your services and incidents naming them' },
    { id: 'budget', label: 'Error budget', icon: Gauge, hint: 'Manager: budget left and which incidents spent it' },
    { id: 'ai', label: 'AI activity', icon: Bot, hint: 'What the agent is doing, live' },
    { id: 'chat', label: 'Ask CHA-BAGAN', icon: MessageSquare, hint: 'Ask questions about incidents and services' },
    { id: 'services', label: 'Services', icon: Server, hint: 'Per-service SLI, errors, latency' },
    { id: 'changes', label: 'Changes', icon: GitPullRequest, hint: 'Git commits, PRs, GitOps syncs' },
    { id: 'logs', label: 'Logs', icon: ScrollText, hint: 'Search service logs' },
    { id: 'audit', label: 'Audit log', icon: ShieldCheck, hint: 'Every human and agent action' },
    { id: 'settings', label: 'Settings', icon: Settings, hint: 'Adapters, autonomy, kill switch' },
  ];

  function isActive(id: AppPage): boolean {
    return active === id || (id === 'incident-list' && active === 'incidents');
  }
</script>

<nav
  aria-label="Main"
  class="flex shrink-0 gap-1 overflow-x-auto border-b border-white/[0.06] bg-[#080C0A] px-3 py-2 lg:w-52 lg:flex-col lg:overflow-visible lg:border-r lg:border-b-0 lg:px-3 lg:py-4"
>
  {#each items as item (item.id)}
    {@const Icon = item.icon}
    <button
      type="button"
      onclick={() => onNavigate(item.id)}
      title={item.hint}
      aria-current={isActive(item.id) ? 'page' : undefined}
      class="flex shrink-0 items-center gap-2.5 rounded-lg px-3 py-2 text-left text-[13px] font-medium transition-colors duration-150 focus-visible:outline focus-visible:outline-2 focus-visible:outline-emerald-400 {isActive(item.id)
        ? 'bg-emerald-400/12 text-emerald-200'
        : 'text-stone-400 hover:bg-white/[0.04] hover:text-stone-100'}"
    >
      <Icon class="h-4 w-4 shrink-0" />
      <span class="whitespace-nowrap">{item.label}</span>
      {#if item.id === 'incident-list' && activeIncidents > 0}
        <span class="ml-auto rounded-md bg-red-500/20 px-1.5 py-0.5 font-mono text-[11px] text-red-200">{activeIncidents}</span>
      {/if}
    </button>
  {/each}
</nav>
