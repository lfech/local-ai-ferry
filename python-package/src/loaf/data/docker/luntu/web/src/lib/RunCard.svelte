<script lang="ts">
	import type { Run } from './api';
	import { num } from './util';

	let { run, index, title }: { run: Run; index?: number; title?: string } = $props();
	const pct = $derived(run.progress === undefined ? null : Math.round(run.progress * 100));
</script>

<a class="card runcard" data-testid="run-card" data-status={run.status} href="#/runs/{run.id}">
	{#if index}<span class="num">{index}</span>{/if}
	<div class="main">
		<strong>{run.title ?? title ?? run.recipe ?? run.type ?? 'Run'}</strong>
		<span class="muted small">{run.model?.split('/').pop() ?? run.repository ?? ''}</span>
	</div>
	<span class="pill {run.status}">{run.status}{#if run.status === 'running' && pct !== null}{' '}{pct} %{/if}</span>
	{#if run.last_loss !== undefined}<span class="muted small">loss {num(run.last_loss)}</span>{/if}
	{#if run.status === 'running' && pct !== null}<span class="bar" aria-hidden="true"><i style="width:{pct}%"></i></span>{/if}
</a>

<style>
	.runcard { display: flex; align-items: center; gap: 12px; color: var(--text); position: relative; overflow: hidden; }
	.runcard:hover { background: var(--bg-hover); text-decoration: none; }
	.num { width: 24px; height: 24px; border-radius: 50%; background: var(--bg-sunk); display: grid; place-items: center; font-size: 12px; font-weight: 600; flex: none; }
	.main { display: grid; flex: 1; min-width: 0; }
	.bar { position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: var(--bg-sunk); }
	.bar i { display: block; height: 100%; background: var(--accent); }
</style>
