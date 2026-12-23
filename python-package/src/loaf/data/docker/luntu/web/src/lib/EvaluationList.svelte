<script lang="ts">
	import type { EvaluationRun, Run } from './api';
	import { deleteRun } from './actions';
	import { can } from './app.svelte';
	import { List } from './list.svelte';
	import { checkpointName, when } from './util';
	import EvaluationScores from './EvaluationScores.svelte';
	import Icon from './Icon.svelte';
	import ListSearch from './ListSearch.svelte';
	import Owner from './Owner.svelte';
	import Pager from './Pager.svelte';

	// Evaluation jobs with their scores, newest first. `models` names the two models of each, for comparisons of models.
	let { evals, models = false, ondeleted }: { evals: EvaluationRun[]; models?: boolean; ondeleted: () => unknown } = $props();
	const arg = (ev: EvaluationRun, key: string) => (ev.arguments?.[key] as string | undefined) ?? '';
	const list = new List(() => [...evals].sort((a, b) => (b.created ?? '').localeCompare(a.created ?? '')),
		(ev) => `${arg(ev, 'model')} ${arg(ev, 'base_model')} ${arg(ev, 'checkpoint')} ${arg(ev, 'dataset_name')} ${ev.status} ${ev.id}`, 3);
	const remove = async (ev: EvaluationRun) => {
		if (await deleteRun(ev as unknown as Run)) await ondeleted();
	};
</script>

<div class="list">
	<ListSearch {list} noun="evaluations" />
	{#each list.shown as ev (ev.id)}
		<div class="card eval-result" data-testid="evaluation-result">
			<div class="row wrap">
				{#if models}
					<strong>{arg(ev, 'model') || 'Model'}</strong>{#if ev.owner}{' '}<Owner item={ev} />{/if}
					<span class="muted">vs</span>
					<span class="mono">{arg(ev, 'base_model') || '—'}</span>
				{:else}<strong>{arg(ev, 'checkpoint') ? checkpointName(arg(ev, 'checkpoint')) : 'Evaluation'}</strong>{/if}
				<span class="pill {ev.status}">{ev.status}</span>
				{#if ev.error}<span class="error">{ev.error}</span>{/if}
				<span class="spacer"></span>
				<span class="small muted">{arg(ev, 'dataset_name')}{#if ev.result?.dataset?.type}{' '}· {ev.result.dataset.type}{/if}{#if ev.result?.dataset?.limit}{' '}· limit {ev.result.dataset.limit}{/if}{#if ev.created}{' '}· {when(ev.created)}{/if}</span>
				{#if ['succeeded', 'failed', 'cancelled'].includes(ev.status) && !ev.read_only && can('r.run')}
					<button class="btn ghost icon-btn danger" title="Delete evaluation" aria-label="Delete evaluation {ev.id}" data-testid="evaluation-delete" onclick={() => remove(ev)}><Icon name="trash" /></button>
				{/if}
			</div>
			<EvaluationScores {ev} />
		</div>
	{/each}
	<Pager {list} noun="evaluations" />
</div>

<style>
	.list { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
	.eval-result { display: grid; gap: 8px; padding: 10px 14px; }
</style>
