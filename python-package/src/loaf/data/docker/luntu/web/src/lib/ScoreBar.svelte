<script lang="ts">
	import { num } from './util';

	// A score as number and bar, with an upright mark for the model that it is compared with.
	let { value, mark = null, top, label }: { value: number; mark?: number | null; top: number; label: string } = $props();
	const share = (v: number) => Math.max(0, Math.min(100, (v / top) * 100));
</script>

<div class="measure" title={label}>
	<span class="value">{num(value)}</span>
	<span class="track" role="img" aria-label={label}><i class="bar" style="width:{share(value)}%"></i>{#if mark !== null}<i class="tick" style="left:{share(mark)}%"></i>{/if}</span>
</div>

<style>
	.measure { display: flex; align-items: center; gap: 10px; }
	.value { flex: none; width: 48px; font-weight: 600; font-variant-numeric: tabular-nums; }
	.track { position: relative; flex: 1; min-width: 40px; height: 8px; border-radius: 0 4px 4px 0; background: color-mix(in srgb, var(--accent) 14%, transparent); }
	.bar { position: absolute; inset: 0 auto 0 0; border-radius: 0 4px 4px 0; background: var(--accent); }
	.tick { position: absolute; top: -4px; bottom: -4px; width: 2px; margin-left: -1px; background: var(--text); box-shadow: 0 0 0 1.5px var(--bg-card); }
	@media (max-width: 640px) { .track { display: none; } }
</style>
