<script lang="ts">
  import type { IncidentDetail } from '../lib/types';

  interface Props {
    incident?: IncidentDetail | null;
    fleetStatuses?: Record<string, 'fault' | 'affected' | 'healthy' | 'muted'>;
    selectedService?: string | null;
    onSelectNode?: (serviceId: string) => void;
  }

  let { incident = null, fleetStatuses, selectedService = null, onSelectNode }: Props = $props();

  const targetName = $derived(
    (incident?.attribution?.object_name || incident?.service || '').toLowerCase()
  );
  const targetKind = $derived((incident?.attribution?.object_kind || '').toLowerCase());
  const affectedSet = $derived(
    new Set((incident?.blast_radius?.affected_services ?? []).map((s) => s.toLowerCase()))
  );
  const flags = $derived((incident?.attribution?.response_flags || '').toUpperCase());
  const isUnattributed = $derived(
    Boolean(
      incident &&
        (incident.status === 'NEEDS_REVIEW' ||
          incident.severity === 'UNATTRIBUTED' ||
          !incident.attribution?.object_name)
    )
  );

  function nodeTone(name: string): 'fault' | 'affected' | 'healthy' | 'muted' {
    if (!incident) {
      if (fleetStatuses && fleetStatuses[name]) return fleetStatuses[name];
      if (name === 'fx-rates-cache' || name === 'settlement-service' || name === 'ledger-canary') return 'healthy';
      return 'healthy';
    }
    if (isUnattributed && name !== 'gateway-edge') return 'muted';
    if (targetName.includes(name) || (name === 'ledger-canary' && targetName.includes('canary'))) {
      return 'fault';
    }
    if (affectedSet.has(name)) return 'affected';
    if (name === 'fx-rates-cache' || name === 'settlement-service') return 'muted';
    return 'healthy';
  }

  function strokeFor(tone: 'fault' | 'affected' | 'healthy' | 'muted'): string {
    if (tone === 'fault') return '#f87171';
    if (tone === 'affected') return '#fbbf24';
    if (tone === 'healthy') return '#34d399';
    return '#57534e';
  }

  function fillFor(tone: 'fault' | 'affected' | 'healthy' | 'muted'): string {
    if (tone === 'fault') return 'rgba(248, 113, 113, 0.14)';
    if (tone === 'affected') return 'rgba(251, 191, 36, 0.10)';
    if (tone === 'healthy') return 'rgba(52, 211, 153, 0.08)';
    return 'rgba(255, 255, 255, 0.02)';
  }

  const edgeNodes = $derived([
    { id: 'gateway-edge', label: 'gateway-edge', sub: 'Edge SLI', x: 32, y: 88, w: 128, h: 48 },
    { id: 'payments-api', label: 'payments-api', sub: 'TEAM-PAYMENTS', x: 220, y: 88, w: 138, h: 48 },
    { id: 'ledger-service', label: 'ledger-service', sub: targetName.includes('ledger') && targetKind ? targetKind : 'DestinationRule', x: 438, y: 24, w: 150, h: 44 },
    { id: 'kyc-service', label: 'kyc-service', sub: 'TEAM-RISK', x: 438, y: 88, w: 150, h: 44 },
    { id: 'fx-rates-service', label: 'fx-rates-service', sub: 'TEAM-PAYMENTS', x: 438, y: 152, w: 150, h: 44 },
  ]);

  const offPathNodes = $derived([
    { id: 'ledger-canary', label: 'ledger-canary', sub: 'Excluded Canary', x: 642, y: 24, w: 138, h: 44 },
    { id: 'fx-rates-cache', label: 'fx-rates-cache', sub: 'Off-Edge Trap', x: 642, y: 88, w: 138, h: 44 },
    { id: 'settlement-service', label: 'settlement-svc', sub: 'Async Off-Edge', x: 642, y: 152, w: 138, h: 44 },
  ]);

  const ledgerTone = $derived(nodeTone('ledger-service'));
  const kycTone = $derived(nodeTone('kyc-service'));
  const fxTone = $derived(nodeTone('fx-rates-service'));
  const paymentsTone = $derived(nodeTone('payments-api'));
  const gwTone = $derived(nodeTone('gateway-edge'));
  const canaryTone = $derived(nodeTone('ledger-canary'));
</script>

<div class="surface-card rounded-2xl p-4">
  <div class="mb-2.5 flex flex-wrap items-center justify-between gap-2">
    <div class="flex items-center gap-2">
      <span class="h-2 w-2 rounded-full bg-emerald-400 shadow-[0_0_8px_#34d399]"></span>
      <h3 class="font-display text-xs font-bold tracking-wider text-stone-200 uppercase">
        Kolapata Pay Service Mesh Topology
      </h3>
      {#if flags}
        <span class="rounded-md border border-amber-400/35 bg-amber-400/10 px-1.5 py-0.5 font-mono text-[10px] font-bold text-amber-200">
          Envoy {flags}
        </span>
      {/if}
    </div>
    <div class="flex flex-wrap items-center gap-3 font-mono text-[10px] text-stone-400">
      <span class="inline-flex items-center gap-1"><span class="h-2 w-2 rounded-full bg-red-400"></span> Root Cause</span>
      <span class="inline-flex items-center gap-1"><span class="h-2 w-2 rounded-full bg-amber-400"></span> Blast Radius</span>
      <span class="inline-flex items-center gap-1"><span class="h-2 w-2 rounded-full bg-emerald-400"></span> Healthy Edge</span>
      <span class="inline-flex items-center gap-1"><span class="h-2 w-2 rounded-full bg-stone-500"></span> Off-Path / Excluded</span>
    </div>
  </div>

  <div class="surface-inset overflow-hidden rounded-xl px-2 py-1">
    <svg viewBox="0 0 806 218" class="h-auto w-full min-w-[600px]" role="img" aria-label="Kolapata Pay service mesh topology">
      <defs>
        <pattern id="meshGrid" width="24" height="24" patternUnits="userSpaceOnUse">
          <path d="M 24 0 L 0 0 0 24" fill="none" stroke="rgba(255,255,255,0.03)" stroke-width="1" />
        </pattern>
      </defs>
      <rect width="806" height="218" fill="url(#meshGrid)" />

      <!-- Edge Paths -->
      <line
        x1="160"
        y1="112"
        x2="220"
        y2="112"
        stroke={strokeFor(paymentsTone === 'healthy' && gwTone === 'healthy' ? 'healthy' : paymentsTone)}
        stroke-width="2.2"
        class="animate-mesh-flow"
      />
      <path
        d="M 358 104 C 398 104, 398 46, 438 46"
        fill="none"
        stroke={strokeFor(ledgerTone)}
        stroke-width={ledgerTone === 'fault' ? '2.6' : '1.8'}
        class="animate-mesh-flow"
      />
      <line
        x1="358"
        y1="110"
        x2="438"
        y2="110"
        stroke={strokeFor(kycTone)}
        stroke-width="1.8"
        class="animate-mesh-flow"
      />
      <path
        d="M 358 118 C 398 118, 398 174, 438 174"
        fill="none"
        stroke={strokeFor(fxTone)}
        stroke-width="1.8"
        class="animate-mesh-flow"
      />
      <!-- Canary dashed link -->
      <line
        x1="588"
        y1="46"
        x2="642"
        y2="46"
        stroke={strokeFor(canaryTone)}
        stroke-width="1.4"
        stroke-dasharray="3 3"
      />

      <!-- Edge Path Nodes -->
      {#each edgeNodes as n (n.id)}
        {@const tone = nodeTone(n.id)}
        {@const stroke = strokeFor(tone)}
        {@const fill = fillFor(tone)}
        {@const isSel = selectedService === n.id}
        <g
          class={onSelectNode ? 'cursor-pointer' : ''}
          role="button"
          tabindex="0"
          aria-label="Inspect service {n.label}"
          onclick={() => onSelectNode?.(n.id)}
          onkeydown={(e) => {
            if (onSelectNode && (e.key === 'Enter' || e.key === ' ')) {
              e.preventDefault();
              onSelectNode(n.id);
            }
          }}
        >
          {#if isSel}
            <rect
              x={n.x - 4}
              y={n.y - 4}
              width={n.w + 8}
              height={n.h + 8}
              rx="13"
              fill="none"
              stroke="#38bdf8"
              stroke-width="2"
              stroke-dasharray="4 2"
            />
          {/if}
          <rect
            x={n.x}
            y={n.y}
            width={n.w}
            height={n.h}
            rx="10"
            fill={fill}
            stroke={stroke}
            stroke-width={tone === 'fault' || isSel ? '2' : '1.25'}
          />
          <circle cx={n.x + 14} cy={n.y + 17} r="3.5" fill={stroke} />
          <text
            x={n.x + 24}
            y={n.y + 20}
            fill="#f5f5f4"
            font-size="11"
            font-weight="600"
            font-family="JetBrains Mono, monospace"
          >
            {n.label}
          </text>
          <text
            x={n.x + 14}
            y={n.y + 36}
            fill={tone === 'fault' ? '#fca5a5' : '#a8a29e'}
            font-size="9.5"
            font-family="JetBrains Mono, monospace"
          >
            {n.sub}
          </text>
        </g>
      {/each}

      <!-- Off-Path / Trap Nodes -->
      {#each offPathNodes as n (n.id)}
        {@const tone = nodeTone(n.id)}
        {@const stroke = strokeFor(tone)}
        {@const fill = fillFor(tone)}
        {@const isSel = selectedService === n.id}
        <g
          class={onSelectNode ? 'cursor-pointer' : ''}
          role="button"
          tabindex="0"
          aria-label="Inspect service {n.label}"
          onclick={() => onSelectNode?.(n.id)}
          onkeydown={(e) => {
            if (onSelectNode && (e.key === 'Enter' || e.key === ' ')) {
              e.preventDefault();
              onSelectNode(n.id);
            }
          }}
        >
          {#if isSel}
            <rect
              x={n.x - 4}
              y={n.y - 4}
              width={n.w + 8}
              height={n.h + 8}
              rx="13"
              fill="none"
              stroke="#38bdf8"
              stroke-width="2"
              stroke-dasharray="4 2"
            />
          {/if}
          <rect
            x={n.x}
            y={n.y}
            width={n.w}
            height={n.h}
            rx="10"
            fill={fill}
            stroke={stroke}
            stroke-dasharray={tone === 'muted' ? '4 3' : undefined}
            stroke-width={tone === 'fault' || isSel ? '2' : '1.25'}
          />
          <circle cx={n.x + 14} cy={n.y + 17} r="3.2" fill={stroke} />
          <text
            x={n.x + 24}
            y={n.y + 20}
            fill={tone === 'muted' ? '#a8a29e' : '#f5f5f4'}
            font-size="10.5"
            font-weight="600"
            font-family="JetBrains Mono, monospace"
          >
            {n.label}
          </text>
          <text
            x={n.x + 14}
            y={n.y + 35}
            fill="#78716c"
            font-size="9"
            font-family="JetBrains Mono, monospace"
          >
            {n.sub}
          </text>
        </g>
      {/each}
    </svg>
  </div>
</div>
