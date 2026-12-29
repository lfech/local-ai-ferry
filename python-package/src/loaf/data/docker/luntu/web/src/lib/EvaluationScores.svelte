<script lang="ts">
	import type { EvaluationRun } from './api';
	import { signed } from './evaluations';
	import { num, when } from './util';
	import PartScores from './PartScores.svelte';

	// Every value of one evaluation: a row per metric, a column per model. The metrics are those that the worker reports,
	// so new ones appear by themselves; only the main score says which direction is better.
	let { ev }: { ev: EvaluationRun } = $props();
	const NAMES: Record<string, string> = { checkpoint: 'Checkpoint', model: 'Model', base: 'Base model' };
	const models = $derived(Object.entries(ev.result?.models ?? {}));
	const main = $derived(ev.result?.models.checkpoint ?? ev.result?.models.model);
	const base = $derived(ev.result?.models.base);
	const parts = $derived(models.some(([, r]) => r.parts?.length));
	const metrics = $derived([...new Set(models.flatMap(([, r]) => Object.keys(r.scores ?? {})))]);
	const text = (v: unknown) => (typeof v === 'number' ? num(v) : v == null ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v));
</script>

<div class="scores" data-testid="evaluation-scores">
	{#each models as [kind, res] (kind)}{#if !res.ok}<div class="error small">{NAMES[kind] ?? kind}: {res.error}</div>{/if}{/each}
	{#if metrics.length}
		<table class="mid">
			<thead><tr><th>Metric</th>{#each models as [kind] (kind)}<th>{NAMES[kind] ?? kind}</th>{/each}{#if main && base}<th>Difference</th>{/if}</tr></thead>
			<tbody>
				{#each metrics as name (name)}
					{@const a = main?.scores?.[name]}{@const b = base?.scores?.[name]}
					<tr><td>{name}</td>{#each models as [kind, res] (kind)}<td class="n">{text(res.scores?.[name])}</td>{/each}{#if main && base}<td class="n">{typeof a === 'number' && typeof b === 'number' ? signed(a - b) : ''}</td>{/if}</tr>
				{/each}
			</tbody>
		</table>
	{/if}
	{#if parts}<PartScores loss={ev.result?.dataset?.type === 'text'} columns={[...(base ? [{ title: NAMES.base, result: base }] : []), ...(main ? [{ title: ev.result?.models.model ? NAMES.model : NAMES.checkpoint, result: main }] : [])]} />{/if}
	<div class="small muted">{#each models as [kind, res], i (kind)}{i ? ' · ' : ''}{NAMES[kind] ?? kind}: {res.samples ?? 0} samples{/each}{#if ev.result?.base_model}{' '}· Base model <span class="mono">{ev.result.base_model}</span>{/if}{#if ev.created}{' '}· {when(ev.created)}{/if}{' '}· <a href="#/jobs/{ev.id}">Job</a></div>
</div>

<style>
	.scores { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
	table { width: auto; min-width: min(100%, 420px); }
	th, td { padding: 4px 12px 4px 0; }
	.n { font-variant-numeric: tabular-nums; }
</style>
