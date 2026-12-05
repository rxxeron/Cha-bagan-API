<script lang="ts">
  interface Props {
    patch: string;
    filename?: string;
    tone?: 'cause' | 'fix';
  }

  let { patch, filename, tone = 'fix' }: Props = $props();

  const lines = $derived((patch ?? '').split('\n'));

  function lineClass(line: string): string {
    if (line.startsWith('+++') || line.startsWith('---')) return 'text-stone-400';
    if (line.startsWith('@@')) return 'text-sky-300/80';
    if (line.startsWith('+')) return 'bg-emerald-400/10 text-emerald-200';
    if (line.startsWith('-')) return 'bg-red-400/10 text-red-200';
    return 'text-stone-400';
  }
</script>

<div class="overflow-hidden rounded-lg border {tone === 'cause' ? 'border-red-400/25' : 'border-emerald-400/25'}">
  {#if filename}
    <div class="border-b border-white/10 bg-white/[0.03] px-3 py-1.5 font-mono text-[11px] text-stone-300">{filename}</div>
  {/if}
  <pre class="max-h-72 overflow-auto bg-[#040605] py-1.5 font-mono text-[11px] leading-relaxed"><code>{#each lines as line, i (i)}<span class="block px-3 whitespace-pre {lineClass(line)}">{line || ' '}</span>{/each}</code></pre>
</div>
