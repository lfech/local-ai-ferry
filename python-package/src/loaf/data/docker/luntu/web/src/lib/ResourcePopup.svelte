<script lang="ts">
	import { onMount } from 'svelte';
	import Modal from './Modal.svelte';
	import { app, refreshGpus } from './app.svelte';

	let { onclose }: { onclose: () => void } = $props();
	onMount(() => { void refreshGpus(); });
	const pct = (v?: number | null) => (typeof v === 'number' ? `${Math.round(v)} %` : '—');
	const gib = (mib?: number) => `${((mib ?? 0) / 1024).toFixed(1)} GiB`;
</script>

<Modal label="System resources" size={560} {onclose}>
	<div class="res" data-testid="resource-popup">
		<div class="row"><h2>System resources</h2><span class="spacer"></span><button class="btn ghost" aria-label="Close" onclick={onclose}>Close</button></div>
		{#if !app.gpus}
			<p class="muted">Reading system usage…</p>
		{:else}
			<div class="card stat">
				<strong>CPU</strong>
				<div class="value">{pct(app.gpus.cpu)}</div>
				<div class="bar"><i style="width:{Math.min(100, Math.max(0, app.gpus.cpu ?? 0))}%"></i></div>
			</div>
			{#if typeof app.gpus.memory_used_percent === 'number'}
				<div class="card stat">
					<strong>Memory</strong>
					<div class="value">{pct(app.gpus.memory_used_percent)} <span class="muted small">of {gib(app.gpus.memory_total_mib ?? 0)}</span></div>
					<div class="bar"><i style="width:{Math.min(100, Math.max(0, app.gpus.memory_used_percent))}%"></i></div>
				</div>
			{/if}
			<div class="card stat">
				<strong>Jobs</strong>
				<div class="value">{app.gpus.running} running <span class="muted">·</span> {app.gpus.queued} queued</div>
			</div>
			{#if app.gpus.error}<div class="error small" role="alert">{app.gpus.error}</div>{/if}
			{#each app.gpus.gpus as g (g.index)}
				{@const used = g.total_mib - g.free_mib}
				{@const usedPercent = g.total_mib ? (100 * used / g.total_mib) : 0}
				<div class="card stat" data-testid="resource-gpu">
					<div class="row"><strong>GPU {g.index} · {g.name}</strong><span class="spacer"></span><span class="value">{g.utilization != null ? `${g.utilization} %` : '—'}</span></div>
					<div class="bar"><i style="width:{g.utilization ?? 0}%"></i></div>
					<div class="small muted">Memory {gib(used)} of {gib(g.total_mib)} used ({Math.round(usedPercent)} %)</div>
					<div class="bar"><i style="width:{usedPercent}%"></i></div>
				</div>
			{/each}
			{#if !app.gpus.gpus.length}<p class="muted">No GPU is visible; jobs use the CPU.</p>{/if}
		{/if}
	</div>
</Modal>

<style>
	.res { display: grid; gap: 12px; padding: 18px; }
	.res h2 { margin: 0; font-size: 16px; }
	.stat { display: grid; gap: 5px; padding: 12px; }
	.value { font-weight: 600; }
	.bar { height: 5px; border-radius: 3px; background: var(--bg-sunk); overflow: hidden; }
	.bar i { display: block; height: 100%; background: var(--accent); transition: width 0.25s; }
	.spacer { flex: 1; }
</style>
