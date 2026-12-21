<script lang="ts">
	// One measured share as label, value and bar. The fill turns to the warning color when the share is nearly used up,
	// and the note then says so: the color never stands alone.
	let { label, percent, detail = '', high = 90 }:
		{ label: string; percent?: number | null; detail?: string; high?: number } = $props();
	const known = $derived(typeof percent === 'number' && Number.isFinite(percent));
	const share = $derived(known ? Math.round(Math.min(100, Math.max(0, percent as number))) : 0);
	const full = $derived(known && share >= high);
</script>

<div class="meter" class:full>
	<div class="line"><span class="label">{label}</span><span class="value">{known ? `${share} %` : '—'}</span></div>
	<div class="track" role="meter" aria-label={label} aria-valuemin="0" aria-valuemax="100" aria-valuenow={share}
		aria-valuetext={known ? `${share} %${detail ? `, ${detail}` : ''}` : 'not available'}><i style="width:{share}%"></i></div>
	{#if detail || full}<div class="detail muted small">{detail}{#if full}<span class="note">{detail ? ' · ' : ''}Nearly full</span>{/if}</div>{/if}
</div>

<style>
	.meter { display: grid; gap: 5px; min-width: 0; }
	.line { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
	.label { color: var(--muted); font-size: 12px; }
	.value { font-weight: 600; font-variant-numeric: tabular-nums; }
	.track { height: 8px; border-radius: 4px; background: color-mix(in srgb, var(--accent) 16%, transparent); overflow: hidden; }
	.track i { display: block; height: 100%; border-radius: 4px; background: var(--accent); transition: width 0.3s ease; }
	.full .track { background: color-mix(in srgb, var(--warn) 18%, transparent); }
	.full .track i { background: var(--warn); }
	.note { color: var(--warn); }
	.detail { font-variant-numeric: tabular-nums; }
	@media (prefers-reduced-motion: reduce) { .track i { transition: none; } }
</style>
