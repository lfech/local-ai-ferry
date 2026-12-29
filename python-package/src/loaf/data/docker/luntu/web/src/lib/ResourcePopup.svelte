<script lang="ts">
	import { onMount } from 'svelte';
	import Icon from './Icon.svelte';
	import Meter from './Meter.svelte';
	import Modal from './Modal.svelte';
	import Working from './Working.svelte';
	import { app, refreshGpus, RESOURCE_PAUSES, setResourcePause } from './app.svelte';

	// The figures behind the sidebar's GPU field; the app updates them as often as chosen here.
	let { onclose }: { onclose: () => void } = $props();
	onMount(() => { void refreshGpus(); });
	const gib = (mib: number) => (mib / 1024).toFixed(1);
	const used = (usedMib: number, totalMib: number) => `${gib(usedMib)} of ${gib(totalMib)} GiB`;
	const g = $derived(app.gpus);
	const memory = $derived(g?.memory_total_mib && typeof g.memory_used_percent === 'number'
		? used(g.memory_total_mib * g.memory_used_percent / 100, g.memory_total_mib) : '');
</script>

<Modal label="System resources" size={600} {onclose}>
	<div class="res" data-testid="resource-popup">
		<div class="row">
			<span class="badge"><Icon name="chip" size={18} /></span>
			<div><h2>System resources</h2><label class="muted small every" title="Kept in this browser. The GPUs are checked at most every 5 seconds.">Update every
				<select data-testid="resource-pause" value={app.resourcePause} onchange={(e) => setResourcePause(Number(e.currentTarget.value))}>
					{#each RESOURCE_PAUSES as n (n)}<option value={n}>{n} seconds</option>{/each}
				</select></label></div>
			<span class="spacer"></span>
			<button class="btn ghost icon-btn" title="Close" aria-label="Close" onclick={onclose}><Icon name="close" /></button>
		</div>
		{#if !g}
			<p class="muted">Reading system usage…</p>
		{:else}
			{#if g.error}<div class="error small" role="alert">{g.error}</div>{/if}
			<section aria-label="Host">
				<h3>Host</h3>
				<div class="card grid">
					<Meter label="CPU" percent={g.cpu} high={101} />
					<Meter label="Memory" percent={g.memory_used_percent} detail={memory} />
				</div>
			</section>
			<section aria-label="Graphics cards">
				<h3>{g.gpus.length === 1 ? 'Graphics card' : 'Graphics cards'}</h3>
				{#each g.gpus as card (card.index)}
					<div class="card gpu" data-testid="resource-gpu">
						<div class="row"><strong class="name">{card.name}</strong><span class="spacer"></span><span class="pill">GPU {card.index}</span></div>
						<div class="grid">
							<Meter label="Utilization" percent={card.utilization} high={101} />
							<Meter label="Memory" percent={card.total_mib ? 100 * (card.total_mib - card.free_mib) / card.total_mib : null}
								detail={used(card.total_mib - card.free_mib, card.total_mib)} />
						</div>
					</div>
				{:else}
					<div class="card muted small">{g.error ? 'The GPUs are not known yet.' : g.mode === 'cpu' ? 'Jobs use the CPU.' : 'No GPU is visible, so no training can start.'}</div>
				{/each}
			</section>
			<section aria-label="Jobs">
				<h3>Jobs</h3>
				<div class="card jobs">
					<div><span class="count" class:on={g.running > 0}>{g.running}</span> <span class="muted">running</span></div>
					<div><span class="count">{g.queued}</span> <span class="muted">queued</span></div>
					<span class="spacer"></span>
					<a href="#/jobs" onclick={onclose}>Open jobs</a>
				</div>
				<Working onopen={onclose} />
			</section>
		{/if}
	</div>
</Modal>

<style>
	.res { display: grid; gap: 16px; padding: 18px 20px 20px; }
	.res h2 { font-size: 16px; }
	.badge { display: grid; place-items: center; width: 34px; height: 34px; border-radius: 10px; color: var(--accent); background: color-mix(in srgb, var(--accent) 12%, transparent); }
	.every { display: inline-flex; align-items: center; gap: 6px; }
	.every select { width: auto; padding: 1px 4px; font-size: 12px; }
	section { display: grid; gap: 8px; }
	h3 { font-size: 11px; text-transform: uppercase; letter-spacing: 0.6px; color: var(--muted); }
	.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px 24px; align-items: start; }
	.gpu { display: grid; gap: 12px; }
	.name { min-width: 0; overflow-wrap: anywhere; }
	.jobs { display: flex; align-items: baseline; gap: 22px; }
	.count { font-size: 18px; font-weight: 600; font-variant-numeric: tabular-nums; }
	.count.on { color: var(--accent); }
</style>
