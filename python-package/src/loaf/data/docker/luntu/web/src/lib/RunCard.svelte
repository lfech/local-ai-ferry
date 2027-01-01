<script lang="ts">
	import { goto } from '$app/navigation';
	import type { Run } from './api';
	import { cancelRun, deleteRun, mayCancel, repeatRun } from './actions';
	import { can, fail } from './app.svelte';
	import { checkpointName, etaText, isTraining, num, runDetail, runTitle, waitingText } from './util';
	import Icon from './Icon.svelte';
	import Owner from './Owner.svelte';
	import { loadLotse, runLotse } from './lotse.svelte';

	let { run, index, waitsFor, title, selected = false, onselect, onrepeated, onchanged }: {
		run: Run; index?: number; waitsFor?: number; title?: string; selected?: boolean;
		onselect?: (run: Run) => void; onrepeated?: () => void; onchanged?: () => void;
	} = $props();
	const pct = $derived(run.progress == null ? null : Math.round(run.progress * 100));
	const detail = $derived(runDetail(run));
	const lotse = $derived(runLotse(run));
	$effect(() => { if (run.lotse) void loadLotse(); });
	// Jobs of other accounts (read only) and accounts without r.run have no changing buttons.
	const may = $derived(!run.read_only && can('r.run'));
	const repeatable = $derived(may && ['succeeded', 'failed', 'cancelled'].includes(run.status));
	const cancelable = $derived(mayCancel(run));
	const again = $derived(isTraining(run) ? 'Train again from the start' : 'Repeat job');
	let repeating = $state(false);

	function changed() {
		if (onchanged) onchanged();
		else if (onrepeated) onrepeated();
	}
	async function repeat() {
		repeating = true;
		try {
			const next = await repeatRun(run);
			if (!next) return;
			if (onchanged || onrepeated) changed();
			else await goto(`#/jobs/${next.id}`);
		} catch (x) {
			fail(x);
		} finally {
			repeating = false;
		}
	}
	const then = async (asked: Promise<unknown>) => { if (await asked) changed(); };
</script>

<div class="card runcard" class:selected data-testid="run-card" data-help="run.card" data-status={run.status}>
	<a class="link" href="#/jobs/{run.id}" onclick={(e) => { if (onselect) { e.preventDefault(); onselect(run); } }}>
		{#if index}<span class="num">{index}</span>{/if}
		<div class="main">
			<strong>{title ?? runTitle(run)}</strong>
			<span class="muted small">{detail}{#if run.phase && run.status === 'running'}: {run.phase}{/if}{#if run.owner}{' '}<Owner item={run} />{/if}</span>
			{#if run.status === 'waiting'}<span class="muted small" data-testid="run-waiting">{waitingText(run, waitsFor)}</span>
			{:else if run.result}<span class="muted small">Continues from {checkpointName(run.result.checkpoint)} of {run.result.run} ({run.result.rule === 'best' ? 'best evaluation' : 'last checkpoint'})</span>
			{:else if run.origin?.kind === 'resume'}<span class="muted small">Resumed {run.origin.run}{#if run.origin.step} at step {run.origin.step}{/if}</span>{/if}
			{#if run.notes}<span class="small cut" title={run.notes}>{run.notes}</span>{/if}
		</div>
		<span class="pill {run.status}">{run.status}{#if run.status === 'running' && pct !== null}{' '}{pct} %{/if}</span>
		{#if run.status === 'running' && etaText(run.eta)}<span class="muted small" data-testid="run-eta">ETA {etaText(run.eta)}</span>{/if}
		{#if run.status === 'running' && run.failed}<span class="muted small" data-testid="prepare-failed">{run.failed} failed ({run.failed_percent ?? 0} %)</span>{/if}
		{#if run.last_loss != null}<span class="muted small">loss {num(run.last_loss)}</span>{/if}
		{#if lotse}<span class="pill" data-testid="run-lotse-pill" data-backend={lotse.backend} title={lotse.hint}>{lotse.pill}</span>{/if}
	</a>
	{#if cancelable}<button class="btn ghost act icon-btn" title="Cancel job" aria-label="Cancel job" data-testid="run-cancel" onclick={() => then(cancelRun(run))}><Icon name="stop" /></button>{/if}
	{#if repeatable}<button class="btn ghost act icon-btn" title={again} aria-label={again} data-testid="run-repeat" disabled={repeating} onclick={repeat}><Icon name="repeat" /></button>{/if}
	{#if repeatable}<button class="btn ghost act icon-btn danger" title="Delete job" aria-label="Delete job" data-testid="run-delete" onclick={() => then(deleteRun(run))}><Icon name="trash" /></button>{/if}
	{#if run.status === 'running' && pct !== null}<span class="bar" aria-hidden="true"><i style="width:{pct}%"></i></span>{/if}
</div>

<style>
	.runcard { display: flex; align-items: center; gap: 4px; color: var(--text); position: relative; overflow: hidden; padding: 0; }
	.runcard.selected { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
	.link { display: flex; align-items: center; gap: 12px; color: var(--text); flex: 1; min-width: 0; padding: 12px 14px; }
	.link:hover { background: var(--bg-hover); text-decoration: none; }
	.act { margin-right: 4px; flex: none; }
	.num { width: 24px; height: 24px; border-radius: 50%; background: var(--bg-sunk); display: grid; place-items: center; font-size: 12px; font-weight: 600; flex: none; }
	.cut { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.main { display: grid; flex: 1; min-width: 0; }
	.bar { position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: var(--bg-sunk); }
	.bar i { display: block; height: 100%; background: var(--accent); }
</style>
