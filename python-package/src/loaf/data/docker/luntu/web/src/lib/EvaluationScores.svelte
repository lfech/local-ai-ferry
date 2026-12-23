<script lang="ts">
	import type { EvaluationRun } from './api';
	import { ACTIVE } from './api';
	import { num } from './util';

	// The scores of one evaluation job: each model, and the difference with the direction that is better.
	let { ev }: { ev: EvaluationRun } = $props();
	const loss = $derived(ev.result?.dataset?.type === 'text');
	const NAMES: Record<string, string> = { checkpoint: 'Checkpoint', model: 'Model', base: 'Base model' };
	const verdict = $derived.by(() => {
		const d = ev.result?.difference;
		if (d == null) return null;
		if (d === 0) return { text: 'the same as the base model', tone: 'muted' };
		const better = loss ? d < 0 : d > 0;
		return { text: `${better ? 'better' : 'worse'} than the base model`, tone: better ? 'ok' : 'warn' };
	});
</script>

{#if ev.result}
	<div class="row wrap">
		{#each Object.entries(ev.result.models) as [kind, res] (kind)}
			<div class="card model-score">
				<strong>{NAMES[kind] ?? kind}</strong>
				{#if res.ok}
					<div>{loss ? 'mean loss' : 'score'} {num(res.score)} · {res.samples ?? 0} samples</div>
					<div class="row wrap">{#each Object.entries(res.scores ?? {}) as [name, value]}<span class="pill">{name} {num(value)}</span>{/each}</div>
				{:else}<div class="error small">{res.error}</div>{/if}
			</div>
		{/each}
		{#if ev.result.difference != null && verdict}
			<div class="card model-score" data-testid="evaluation-difference">
				<strong>Difference</strong>
				<div>{ev.result.difference > 0 ? '+' : ''}{num(ev.result.difference)} <span class="tone-{verdict.tone}">{verdict.text}</span></div>
				<div class="small muted">{loss ? 'A lower loss is better' : 'A higher score is better'}</div>
			</div>
		{/if}
	</div>
{:else if ev.phase && ACTIVE.includes(ev.status)}<div class="small muted">{ev.phase}</div>{/if}

<style>
	.model-score { display: grid; gap: 4px; padding: 10px; }
</style>
