<script lang="ts">
  import { Clock } from 'lucide-svelte';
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
  let logScale = $state(true);
  let hoverIdx = $state<number | null>(null);

  const points = $derived<TimeSeriesPoint[]>(timeseries?.points ?? []);
  const hasLatency = $derived(points.some((p) => p.latency_p99_ms != null && p.latency_p99_ms > 0));
  const isFixtureTime = $derived((timeseries?.provenance ?? 'simulated') !== 'measured');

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
  const PAD_L = 54;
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
    return Math.max(m * 1.2, mode === 'burn_rate' ? 20 : 0.5);
  });

  const useLog = $derived(mode === 'burn_rate' && logScale);

  function xAt(idx: number): number {
    if (points.length <= 1) return PAD_L;
    return PAD_L + (idx / (points.length - 1)) * plotW;
  }

  function yAt(val: number): number {
    const clamped = Math.max(0, Math.min(maxY, val));
    if (useLog) {
      const ratio = Math.log10(1 + clamped) / Math.log10(1 + maxY);
      return PAD_T + plotH - ratio * plotH;
    }
    return PAD_T + plotH - (clamped / maxY) * plotH;
  }

  const yTicks = $derived.by(() => {
    if (useLog) {
      const candidates = [0, 1, 3, 6, 14.4, 50, 150, 500].filter((v) => v <= maxY * 1.02);
      if (!candidates.includes(Math.round(maxY))) {
        candidates.push(Math.round(maxY));
      }
      return candidates;
    }
    return [0, 0.25, 0.5, 0.75, 1].map((f) => maxY * f);
  });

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
    mode === 'burn_rate' ? '#f87171' : mode === 'error_rate' ? '#fbbf24' : '#38bdf8'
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

<div class="surface-card rounded-xl p-5">
  <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
    <div class="flex flex-wrap items-center gap-2">
      <h3 class="font-display text-sm font-bold text-stone-100">
        Telemetry Time-Series ({timeseries?.window_label || `${points.length} pts`})
      </h3>
      <ProvenanceBadge label={timeseries?.provenance || 'measured'} />
      {#if isFixtureTime}
        <span
          class="inline-flex items-center gap-1 rounded-md border border-white/10 bg-white/[0.05] px-2 py-0.5 font-mono text-[11px] text-stone-300"
          title="Timestamps reflect the original fixture recording window"
        >
          <Clock class="h-3 w-3 text-stone-400" /> Fixture time
        </span>
      {/if}
      {#if (timeseries?.scrape_gap_indices?.length ?? 0) > 0}
        <span class="rounded-md border border-amber-400/40 bg-amber-400/15 px-2 py-0.5 font-mono text-[11px] text-amber-200">
          {timeseries?.scrape_gap_indices.length} scrape gap(s)
        </span>
      {/if}
    </div>

    <div class="flex flex-wrap items-center gap-2">
      {#if mode === 'burn_rate'}
        <button
          type="button"
          onclick={() => (logScale = !logScale)}
          class="rounded-lg border px-2.5 py-1 font-mono text-[11px] transition-colors duration-200 {logScale
            ? 'border-emerald-400/50 bg-emerald-400/15 text-emerald-200'
            : 'border-white/10 bg-[#060908] text-stone-400 hover:text-stone-200'}"
          title="Toggle logarithmic Y-axis so burn-rate thresholds stay legible"
        >
          {logScale ? 'Log Y' : 'Linear Y'}
        </button>
      {/if}
      <div class="flex items-center gap-1 rounded-xl border border-white/[0.08] bg-[#060908] p-0.5 font-mono text-[11px]">
        <button
          type="button"
          onclick={() => (mode = 'burn_rate')}
          class="rounded-lg px-2.5 py-1 transition-colors duration-200 {mode === 'burn_rate'
            ? 'bg-red-500/20 text-red-200'
            : 'text-stone-400 hover:text-stone-200'}"
        >
          Burn Rate (×)
        </button>
        <button
          type="button"
          onclick={() => (mode = 'error_rate')}
          class="rounded-lg px-2.5 py-1 transition-colors duration-200 {mode === 'error_rate'
            ? 'bg-amber-400/20 text-amber-200'
            : 'text-stone-400 hover:text-stone-200'}"
        >
          Error Rate (%)
        </button>
        <button
          type="button"
          onclick={() => (mode = 'latency_p99_ms')}
          class="rounded-lg px-2.5 py-1 transition-colors duration-200 {mode === 'latency_p99_ms'
            ? 'bg-sky-400/20 text-sky-200'
            : 'text-stone-400 hover:text-stone-200'}"
          disabled={!hasLatency && points.length > 0}
        >
          p99 Latency (ms)
        </button>
      </div>
    </div>
  </div>

  {#if loading}
    <div class="flex h-48 items-center justify-center font-mono text-xs text-stone-400">
      Loading time-series telemetry...
    </div>
  {:else if points.length === 0}
    <div class="surface-inset flex h-44 items-center justify-center rounded-xl border-dashed font-mono text-xs text-stone-400">
      No time-series points returned for this incident window.
    </div>
  {:else}
    {#if activePoint}
      <div class="surface-inset mb-2.5 flex flex-wrap items-center justify-between gap-2 rounded-xl px-3.5 py-1.5 font-mono text-xs">
        <span class="text-stone-300">
          {hoverIdx !== null ? 'Cursor:' : 'Latest:'}
          <strong class="text-emerald-300">{formatBST(activePoint.timestamp)}</strong>
        </span>
        <div class="flex flex-wrap items-center gap-3">
          <span>Burn <strong class="text-red-300">{formatBurn(activePoint.burn_rate)}</strong></span>
          <span>Err <strong class="text-amber-300">{formatPct(activePoint.error_rate, 2)}</strong></span>
          {#if activePoint.latency_p99_ms != null}
            <span>p99 <strong class="text-sky-300">{activePoint.latency_p99_ms.toFixed(0)}ms</strong></span>
          {/if}
          {#if activePoint.scrape_gap}
            <span class="rounded bg-amber-500/20 px-1.5 py-0.5 text-[11px] font-bold text-amber-200">SCRAPE GAP</span>
          {/if}
        </div>
      </div>
    {/if}

    <svg
      viewBox="0 0 {W} {H}"
      class="h-[260px] w-full select-none"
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
      {#each yTicks as val, ti (ti)}
        {@const y = yAt(val)}
        <line x1={PAD_L} y1={y} x2={W - PAD_R} y2={y} stroke="rgba(255,255,255,0.06)" stroke-width="1" />
        <text
          x={PAD_L - 6}
          y={y + 3}
          text-anchor="end"
          fill="#a8a29e"
          font-size="10"
          font-family="JetBrains Mono, monospace"
        >
          {mode === 'burn_rate' ? `${val >= 10 ? Math.round(val) : val.toFixed(1)}×` : mode === 'error_rate' ? `${val.toFixed(1)}%` : `${Math.round(val)}`}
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
            fill="#fbbf24"
            opacity="0.2"
          />
        {/if}
      {/each}

      <!-- 4-Tier Burn-Rate Threshold Dashed Lines -->
      {#if mode === 'burn_rate'}
        {#each thresholds as t (t.label)}
          {@const ty = yAt(t.value)}
          {#if ty >= PAD_T && ty <= PAD_T + plotH}
            <line
              x1={PAD_L}
              y1={ty}
              x2={W - PAD_R}
              y2={ty}
              stroke={t.value >= 14 ? '#f87171' : t.value >= 6 ? '#fbbf24' : '#38bdf8'}
              stroke-width="1"
              stroke-dasharray="4 3"
              opacity="0.7"
            />
            <text
              x={W - PAD_R - 2}
              y={ty - 3}
              text-anchor="end"
              fill={t.value >= 14 ? '#fca5a5' : t.value >= 6 ? '#fde68a' : '#bae6fd'}
              font-size="9.5"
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
        <line x1={hx} y1={PAD_T} x2={hx} y2={PAD_T + plotH} stroke="#a8a29e" stroke-width="1" stroke-dasharray="2 2" />
        {#if hv !== null}
          <circle cx={hx} cy={yAt(hv)} r="4" fill={strokeColor} stroke="#060908" stroke-width="1.5" />
        {/if}
      {/if}

      <!-- X-axis start/mid/end timestamps in BST -->
      {#each [0, Math.floor((points.length - 1) / 2), points.length - 1] as xi, k (k)}
        {#if points[xi]}
          <text
            x={xAt(xi)}
            y={H - 6}
            text-anchor={k === 0 ? 'start' : k === 2 ? 'end' : 'middle'}
            fill="#a8a29e"
            font-size="10"
            font-family="JetBrains Mono, monospace"
          >
            {formatBST(points[xi].timestamp, true)}
          </text>
        {/if}
      {/each}
    </svg>
  {/if}
</div>
