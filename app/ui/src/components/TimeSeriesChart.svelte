<script lang="ts">
  import type { BurnRateWindow, IncidentTimeSeries, TimeSeriesPoint } from '../lib/types';
  import { formatBST, formatBurn, formatPct } from '../lib/format';
  import ProvenanceBadge from './ProvenanceBadge.svelte';

  interface Props {
    timeseries: IncidentTimeSeries | null;
    fallbackBurnWindows?: BurnRateWindow[];
    loading?: boolean;
  }

  let { timeseries, fallbackBurnWindows = [], loading = false }: Props = $props();

  type SeriesMode = 'burn_rate' | 'error_rate' | 'latency_p99_ms';
  let mode = $state<SeriesMode>('burn_rate');
  let hoverIdx = $state<number | null>(null);

  const points = $derived<TimeSeriesPoint[]>(timeseries?.points ?? []);
  const hasLatency = $derived(points.some((p) => p.latency_p99_ms != null && p.latency_p99_ms > 0));

  const thresholds = $derived(
    timeseries?.thresholds?.length
      ? timeseries.thresholds
      : fallbackBurnWindows.map((w) => ({
          label: `${w.threshold}× (${w.long_window}/${w.short_window})`,
          value: w.threshold,
          severity: w.severity,
        }))
  );

  // SVG viewport geometry
  const W = 820;
  const H = 260;
  const PAD_L = 50;
  const PAD_R = 18;
  const PAD_T = 18;
  const PAD_B = 28;
  const plotW = W - PAD_L - PAD_R;
  const plotH = H - PAD_T - PAD_B;

  const values = $derived(
    points.map((p) => {
      if (p.scrape_gap) return null;
      if (mode === 'burn_rate') return p.burn_rate;
      if (mode === 'error_rate') return p.error_rate;
      return p.latency_p99_ms ?? 0;
    })
  );

  const maxY = $derived.by(() => {
    const valid = values.filter((v): v is number => v !== null && !Number.isNaN(v));
    let m = valid.length ? Math.max(...valid) : 1;
    if (mode === 'burn_rate' && thresholds.length) {
      m = Math.max(m, ...thresholds.map((t) => t.value));
    }
    return Math.max(m * 1.15, mode === 'burn_rate' ? 2 : 0.5);
  });

  function xAt(idx: number): number {
    if (points.length <= 1) return PAD_L;
    return PAD_L + (idx / (points.length - 1)) * plotW;
  }

  function yAt(val: number): number {
    const clamped = Math.max(0, Math.min(maxY, val));
    return PAD_T + plotH - (clamped / maxY) * plotH;
  }

  // Split polyline into contiguous segments around scrape gaps
  const segments = $derived.by(() => {
    const segs: Array<Array<{ x: number; y: number }>> = [];
    let current: Array<{ x: number; y: number }> = [];
    values.forEach((v, i) => {
      if (v === null) {
        if (current.length) {
          segs.push(current);
          current = [];
        }
      } else {
        current.push({ x: xAt(i), y: yAt(v) });
      }
    });
    if (current.length) segs.push(current);
    return segs;
  });

  const strokeColor = $derived(
    mode === 'burn_rate' ? '#f43f5e' : mode === 'error_rate' ? '#f59e0b' : '#38bdf8'
  );

  const activePoint = $derived(
    hoverIdx !== null && points[hoverIdx] ? points[hoverIdx] : points[points.length - 1] ?? null
  );

  function handlePointerMove(e: PointerEvent) {
    if (points.length === 0) return;
    const svg = e.currentTarget as SVGSVGElement;
    const rect = svg.getBoundingClientRect();
    const relX = ((e.clientX - rect.left) / rect.width) * W;
    const norm = Math.max(0, Math.min(1, (relX - PAD_L) / plotW));
    hoverIdx = Math.round(norm * (points.length - 1));
  }
</script>

<div class="rounded-xl border border-white/[0.08] bg-[#0F1624] p-5">
  <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
    <div class="flex items-center gap-2">
      <h3 class="text-xs font-bold uppercase tracking-wider text-slate-300">
        Interactive Time-Series ({timeseries?.window_label || `${points.length} pts`})
      </h3>
      <ProvenanceBadge label={timeseries?.provenance || 'measured'} />
      {#if (timeseries?.scrape_gap_indices?.length ?? 0) > 0}
        <span class="rounded border border-violet-500/40 bg-violet-500/15 px-1.5 py-0.5 font-mono text-[10px] text-violet-300">
          {timeseries?.scrape_gap_indices.length} scrape gap(s)
        </span>
      {/if}
    </div>

    <div class="flex items-center gap-1 rounded border border-slate-800 bg-slate-950 p-0.5 font-mono text-[10px]">
      <button
        type="button"
        onclick={() => (mode = 'burn_rate')}
        class="rounded px-2 py-1 transition {mode === 'burn_rate'
          ? 'bg-rose-500/20 text-rose-300'
          : 'text-slate-400 hover:text-slate-200'}"
      >
        Burn Rate (×)
      </button>
      <button
        type="button"
        onclick={() => (mode = 'error_rate')}
        class="rounded px-2 py-1 transition {mode === 'error_rate'
          ? 'bg-amber-500/20 text-amber-300'
          : 'text-slate-400 hover:text-slate-200'}"
      >
        Error Rate (%)
      </button>
      <button
        type="button"
        onclick={() => (mode = 'latency_p99_ms')}
        class="rounded px-2 py-1 transition {mode === 'latency_p99_ms'
          ? 'bg-sky-500/20 text-sky-300'
          : 'text-slate-400 hover:text-slate-200'}"
        disabled={!hasLatency && points.length > 0}
      >
        p99 Latency (ms)
      </button>
    </div>
  </div>

  {#if loading}
    <div class="flex h-48 items-center justify-center font-mono text-xs text-slate-500">
      Loading time-series telemetry...
    </div>
  {:else if points.length === 0}
    <div class="flex h-44 items-center justify-center rounded border border-dashed border-slate-800 bg-slate-950/40 font-mono text-xs text-slate-500">
      No time-series points returned for this incident window.
    </div>
  {:else}
    <!-- Hover Readout Strip -->
    {#if activePoint}
      <div class="mb-2 flex flex-wrap items-center justify-between gap-2 rounded border border-slate-800/80 bg-slate-950/60 px-3 py-1.5 font-mono text-[11px]">
        <span class="text-slate-400">
          {hoverIdx !== null ? 'Cursor:' : 'Latest:'}
          <strong class="text-cyan-300">{formatBST(activePoint.timestamp)}</strong>
        </span>
        <div class="flex flex-wrap items-center gap-3">
          <span>Burn: <strong class="text-rose-300">{formatBurn(activePoint.burn_rate)}</strong></span>
          <span>Err: <strong class="text-amber-300">{formatPct(activePoint.error_rate, 3)}</strong></span>
          {#if activePoint.latency_p99_ms != null}
            <span>p99: <strong class="text-sky-300">{activePoint.latency_p99_ms.toFixed(1)}ms</strong></span>
          {/if}
          {#if activePoint.scrape_gap}
            <span class="rounded bg-violet-500/20 px-1.5 py-0.5 text-[10px] font-bold text-violet-300">SCRAPE GAP</span>
          {/if}
        </div>
      </div>
    {/if}

    <!-- Responsive Inline SVG Chart -->
    <svg
      viewBox="0 0 {W} {H}"
      class="w-full h-[260px] select-none"
      onpointermove={handlePointerMove}
      onpointerleave={() => (hoverIdx = null)}
      role="img"
      aria-label="Incident time-series chart"
    >
      <defs>
        <linearGradient id="tsAreaGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color={strokeColor} stop-opacity="0.28" />
          <stop offset="100%" stop-color={strokeColor} stop-opacity="0.01" />
        </linearGradient>
      </defs>
      <!-- Horizontal gridlines -->
      {#each [0, 0.25, 0.5, 0.75, 1] as frac (frac)}
        {@const val = maxY * frac}
        {@const y = yAt(val)}
        <line x1={PAD_L} y1={y} x2={W - PAD_R} y2={y} stroke="#1e293b" stroke-width="1" />
        <text
          x={PAD_L - 6}
          y={y + 3}
          text-anchor="end"
          fill="#64748b"
          font-size="9"
          font-family="JetBrains Mono, monospace"
        >
          {mode === 'burn_rate' ? `${val.toFixed(1)}×` : mode === 'error_rate' ? `${val.toFixed(1)}%` : `${Math.round(val)}`}
        </text>
      {/each}

      <!-- Shaded Scrape-Gap Vertical Bands -->
      {#each points as p, i (i)}
        {#if p.scrape_gap}
          {@const gx = xAt(i)}
          {@const bandW = Math.max(4, plotW / Math.max(points.length, 1))}
          <rect
            x={gx - bandW / 2}
            y={PAD_T}
            width={bandW}
            height={plotH}
            fill="#8b5cf6"
            opacity="0.22"
          />
        {/if}
      {/each}

      <!-- 4-Tier Burn-Rate Threshold Dashed Lines (from config/API) -->
      {#if mode === 'burn_rate'}
        {#each thresholds as t (t.label)}
          {@const ty = yAt(t.value)}
          {#if ty >= PAD_T && ty <= PAD_T + plotH}
            <line
              x1={PAD_L}
              y1={ty}
              x2={W - PAD_R}
              y2={ty}
              stroke={t.value >= 14 ? '#ef4444' : t.value >= 6 ? '#f97316' : t.value >= 3 ? '#eab308' : '#38bdf8'}
              stroke-width="1"
              stroke-dasharray="4 3"
              opacity="0.75"
            />
            <text
              x={W - PAD_R - 2}
              y={ty - 3}
              text-anchor="end"
              fill={t.value >= 14 ? '#fca5a5' : t.value >= 6 ? '#fdba74' : '#cbd5e1'}
              font-size="8.5"
              font-family="JetBrains Mono, monospace"
            >
              {t.label}
            </text>
          {/if}
        {/each}
      {/if}

      <!-- Data Curve + Area Fill -->
      {#each segments as seg, sIdx (sIdx)}
        {#if seg.length > 1}
          {@const linePath = seg.map((pt, i) => `${i === 0 ? 'M' : 'L'} ${pt.x.toFixed(1)} ${pt.y.toFixed(1)}`).join(' ')}
          {@const areaPath = `${linePath} L ${seg[seg.length - 1].x.toFixed(1)} ${(PAD_T + plotH).toFixed(1)} L ${seg[0].x.toFixed(1)} ${(PAD_T + plotH).toFixed(1)} Z`}
          <path d={areaPath} fill="url(#tsAreaGrad)" />
          <path d={linePath} fill="none" stroke={strokeColor} stroke-width="2.2" stroke-linejoin="round" />
        {:else if seg.length === 1}
          <circle cx={seg[0].x} cy={seg[0].y} r="3" fill={strokeColor} />
        {/if}
      {/each}

      <!-- Hover Crosshair -->
      {#if hoverIdx !== null && points[hoverIdx]}
        {@const hx = xAt(hoverIdx)}
        {@const hv = values[hoverIdx]}
        <line x1={hx} y1={PAD_T} x2={hx} y2={PAD_T + plotH} stroke="#94a3b8" stroke-width="1" stroke-dasharray="2 2" />
        {#if hv !== null}
          <circle cx={hx} cy={yAt(hv)} r="4" fill={strokeColor} stroke="#080c14" stroke-width="1.5" />
        {/if}
      {/if}

      <!-- X-axis start/mid/end timestamps in BST -->
      {#each [0, Math.floor((points.length - 1) / 2), points.length - 1] as xi, k (k)}
        {#if points[xi]}
          <text
            x={xAt(xi)}
            y={H - 6}
            text-anchor={k === 0 ? 'start' : k === 2 ? 'end' : 'middle'}
            fill="#64748b"
            font-size="9"
            font-family="JetBrains Mono, monospace"
          >
            {formatBST(points[xi].timestamp, true)}
          </text>
        {/if}
      {/each}
    </svg>
  {/if}
</div>
