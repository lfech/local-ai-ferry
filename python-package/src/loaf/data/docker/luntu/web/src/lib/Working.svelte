<script lang="ts">
	import { app } from './app.svelte';
	import Info from './Info.svelte';
	import Owner from './Owner.svelte';
	import { etaText, runDetail, runTitle, waitingText } from './util';

	// What runs now, where work is looked at. Nothing at work shows nothing. The app reads it with the GPU state.
	let { max = 4, onopen }: { max?: number; onopen?: () => void } = $props();
	const order = { running: 0, retrying: 0, queued: 1, waiting: 2 } as Record<string, number>;
	const rows = $derived([...app.working].sort((a, b) => order[a.status] - order[b.status] || (a.created ?? '').localeCompare(b.created ?? '')));
</script>

{#if rows.length}
	<section class="card working" data-testid="working" data-help="working">
		<div class="row"><h2>At work now</h2><span class="pill">{rows.length}</span><Info topic="working" /><span class="spacer"></span><a class="small" href="#/jobs" onclick={onopen}>All jobs</a></div>
		{#each rows.slice(0, max) as run (run.id)}
			{@const pct = run.status === 'running' && run.progress != null ? Math.round(run.progress * 100) : null}
			<a class="job" href="#/jobs/{run.id}" onclick={onopen}>
				<span class="name"><strong>{runTitle(run)}</strong> <span class="small muted">{run.status === 'waiting' ? waitingText(run) : runDetail(run)}</span><Owner item={run} /></span>
				<span class="small muted nowrap">{pct !== null ? `${pct} %${etaText(run.eta) ? `, ${etaText(run.eta)} left` : ''}` : run.status}</span>
				<span class="bar" class:off={pct === null}><i style="width: {pct ?? 0}%"></i></span>
			</a>
		{/each}
		{#if rows.length > max}<a class="small" href="#/jobs" onclick={onopen}>{rows.length - max} more</a>{/if}
	</section>
{/if}

<style>
	.working { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; padding: 10px 16px 12px; }
	.job { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 3px 12px; color: var(--text); }
	.job:hover { text-decoration: none; }
	.job:hover strong { text-decoration: underline; }
	.name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.bar { grid-column: 1 / -1; height: 4px; border-radius: 2px; background: var(--bg-sunk); overflow: hidden; }
	.bar.off { opacity: 0.6; }
	.bar i { display: block; height: 100%; background: var(--accent); }
</style>
