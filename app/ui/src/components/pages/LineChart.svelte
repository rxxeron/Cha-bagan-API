<script lang="ts">
  interface Props {
    title: string;
    values: (number | null)[];
    times: number[];
    unit?: string;
    format?: (v: number) => string;
    color?: string;
    threshold?: number | null;
    thresholdLabel?: string;
  }

  let {
    title,
    values,
    times,
    unit = '',
    format = (v: number) => v.toFixed(2),
    color = '#34d399',
    threshold = null,
    thresholdLabel = '',
  }: Props = $props();

  const W = 600;
  const H = 160;
  const PAD = { l: 52, r: 12, t: 12, b: 24 };

  const present = $derived(values.filter((v): v is number => v != null && Number.isFinite(v)));
  const maxV = $derived(Math.max(threshold ?? 0, ...(present.length ? present : [1])) * 1.1 || 1);
  const last = $derived(present.length ? present[present.length - 1] : null);

  function x(i: number): number {
    return PAD.l + (i / Math.max(1, values.length - 1)) * (W - PAD.l - PAD.r);
  }
  function y(v: number): number {
    return PAD.t + (1 - v / maxV) * (H - PAD.t - PAD.b);
  }

  const path = $derived.by(() => {
    let d = '';
    let pen = false;
    values.forEach((v, i) => {
      if (v == null || !Number.isFinite(v)) {
        pen = false;
        return;
      }
      d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)} `;
      pen = true;
    });
    return d.trim();
  });

  const area = $derived.by(() => {
    const idx = values.map((v, i) => (v != null && Number.isFinite(v) ? i : -1)).filter((i) => i >= 0);
    if (idx.length < 2) return '';
    const top = idx.map((i) => `${x(i).toFixed(1)},${y(values[i] as number).toFixed(1)}`).join(' L');
    return `M${x(idx[0]).toFixed(1)},${y(0)} L${top} L${x(idx[idx.length - 1]).toFixed(1)},${y(0)} Z`;
  });

  function clock(t: number): string {
    return new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }
</script>

<figure class="rounded-xl border border-white/[0.07] bg-[#0A0F0D] p-3">
  <figcaption class="mb-1 flex items-baseline justify-between gap-2">
    <span class="text-xs font-medium text-stone-300">{title}</span>
    <span class="font-mono text-sm tabular-nums text-stone-100">{last != null ? `${format(last)}${unit}` : '—'}</span>
  </figcaption>
  {#if present.length === 0}
    <p class="py-10 text-center text-xs text-stone-500">No data in this window.</p>
  {:else}
    <div class="overflow-x-auto">
      <svg viewBox="0 0 {W} {H}" class="h-40 w-full min-w-[320px]" role="img" aria-label="{title} over time">
        {#each [0, 0.5, 1] as f (f)}
          <line x1={PAD.l} x2={W - PAD.r} y1={y(maxV * f)} y2={y(maxV * f)} stroke="rgba(255,255,255,0.06)" />
          <text x={PAD.l - 6} y={y(maxV * f) + 3} text-anchor="end" font-size="10" fill="#8a948f">{format(maxV * f)}</text>
        {/each}
        {#if threshold != null}
          <line x1={PAD.l} x2={W - PAD.r} y1={y(threshold)} y2={y(threshold)} stroke="#f87171" stroke-dasharray="4 4" />
          <text x={W - PAD.r} y={y(threshold) - 4} text-anchor="end" font-size="10" fill="#f87171">{thresholdLabel}</text>
        {/if}
        {#if area}<path d={area} fill={color} fill-opacity="0.12" />{/if}
        <path d={path} fill="none" stroke={color} stroke-width="2" stroke-linejoin="round" />
        {#if times.length}
          <text x={PAD.l} y={H - 6} font-size="10" fill="#8a948f">{clock(times[0])}</text>
          <text x={W - PAD.r} y={H - 6} text-anchor="end" font-size="10" fill="#8a948f">{clock(times[times.length - 1])}</text>
        {/if}
      </svg>
    </div>
  {/if}
</figure>
