<script lang="ts">
	import { goto } from '$app/navigation';
	import { api, ACTIVE, type Run } from './api';
	import { can, fail } from './app.svelte';
	import { etaText, num, runDetail, runTitle } from './util';
	import Icon from './Icon.svelte';

	let { run, index, title, selected = false, onselect, onrepeated, onchanged }: {
		run: Run; index?: number; title?: string; selected?: boolean;
		onselect?: (run: Run) => void; onrepeated?: () => void; onchanged?: () => void;
	} = $props();
	const pct = $derived(run.progress == null ? null : Math.round(run.progress * 100));
	const detail = $derived(runDetail(run));
	// Jobs of other accounts (read only) and accounts without r.run have no changing buttons.
	const may = $derived(!run.read_only && can('r.run'));
	const repeatable = $derived(may && ['succeeded', 'failed', 'cancelled'].includes(run.status));
	const cancelable = $derived(may && ACTIVE.includes(run.status));
	let repeating = $state(false);
	let cancelling = $state(false);
	let deleting = $state(false);

	function changed() {
		if (onchanged) onchanged();
		else if (onrepeated) onrepeated();
	}
	async function repeat(e: MouseEvent) {
		e.preventDefault();
		e.stopPropagation();
		repeating = true;
		try {
			const next = await api.repeat(run.id);
			if (onchanged || onrepeated) changed();
			else await goto(`#/jobs/${next.id}`);
		} catch (x) {
			fail(x);
		} finally {
			repeating = false;
		}
	}
	async function cancel(e: MouseEvent) {
		e.preventDefault();
		e.stopPropagation();
		cancelling = true;
		try {
			await api.cancel(run.id);
			changed();
		} catch (x) {
			fail(x);
		} finally {
			cancelling = false;
		}
	}
	async function remove(e: MouseEvent) {
		e.preventDefault();
		e.stopPropagation();
		if (!confirm(`Delete job ${run.id}?`)) return;
		deleting = true;
		try {
			await api.deleteRun(run.id);
			changed();
		} catch (x) {
			fail(x);
		} finally {
			deleting = false;
		}
	}
</script>

<div class="card runcard" class:selected data-testid="run-card" data-status={run.status}>
	<a class="link" href="#/jobs/{run.id}" onclick={(e) => { if (onselect) { e.preventDefault(); onselect(run); } }}>
		{#if index}<span class="num">{index}</span>{/if}
		<div class="main">
			<strong>{title ?? runTitle(run)}</strong>
			<span class="muted small">{detail}{#if run.phase && run.status === 'running'}: {run.phase}{/if}{#if run.owner} · {run.owner.name}{/if}</span>
		</div>
		<span class="pill {run.status}">{run.status}{#if run.status === 'running' && pct !== null}{' '}{pct} %{/if}</span>
		{#if run.status === 'running' && etaText(run.eta)}<span class="muted small" data-testid="run-eta">ETA {etaText(run.eta)}</span>{/if}
		{#if run.status === 'running' && run.failed}<span class="muted small" data-testid="prepare-failed">{run.failed} failed ({run.failed_percent ?? 0} %)</span>{/if}
		{#if run.last_loss != null}<span class="muted small">loss {num(run.last_loss)}</span>{/if}
	</a>
	{#if cancelable}<button class="btn ghost act icon-btn" title="Cancel job" aria-label="Cancel job" data-testid="run-cancel" disabled={cancelling} onclick={cancel}><Icon name="stop" /></button>{/if}
	{#if repeatable}<button class="btn ghost act icon-btn" title="Repeat job" aria-label="Repeat job" data-testid="run-repeat" disabled={repeating} onclick={repeat}><Icon name="repeat" /></button>{/if}
	{#if repeatable}<button class="btn ghost act icon-btn danger" title="Delete job" aria-label="Delete job" data-testid="run-delete" disabled={deleting} onclick={remove}><Icon name="trash" /></button>{/if}
	{#if run.status === 'running' && pct !== null}<span class="bar" aria-hidden="true"><i style="width:{pct}%"></i></span>{/if}
</div>

<style>
	.runcard { display: flex; align-items: center; gap: 4px; color: var(--text); position: relative; overflow: hidden; padding: 0; }
	.runcard.selected { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
	.link { display: flex; align-items: center; gap: 12px; color: var(--text); flex: 1; min-width: 0; padding: 12px 14px; }
	.link:hover { background: var(--bg-hover); text-decoration: none; }
	.act { margin-right: 4px; flex: none; }
	.icon-btn { padding: 4px 5px; }
	.num { width: 24px; height: 24px; border-radius: 50%; background: var(--bg-sunk); display: grid; place-items: center; font-size: 12px; font-weight: 600; flex: none; }
	.main { display: grid; flex: 1; min-width: 0; }
	.bar { position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: var(--bg-sunk); }
	.bar i { display: block; height: 100%; background: var(--accent); }
</style>
