<script lang="ts">
	import { compareSteps, extent, improves, resultOf, signed, type Comparison, type Stage, type Step } from './evaluations';
	import { List } from './list.svelte';
	import { runTitle } from './util';
	import Icon from './Icon.svelte';
	import Pager from './Pager.svelte';
	import PartScores from './PartScores.svelte';
	import ScoreBar from './ScoreBar.svelte';

	// The end of a training's evaluation: all its steps side by side on each dataset, each with its best checkpoint, against
	// the model that the training started from. A step without a score there can be evaluated on that data (`onevaluate`).
	let { steps, onevaluate }: { steps: Step[]; onevaluate?: (step: Step, comparison: Comparison) => void } = $props();
	const comparisons = $derived(compareSteps(steps));
	const list = new List(() => comparisons, (c) => c.group.name, 4);
	const contests = $derived(comparisons.filter((c) => c.compared > 1));
	// How many datasets each step wins, among those on which at least two steps were scored.
	const wins = $derived(steps.map((step) => {
		const own = contests.filter((c) => c.best.some((s) => s.step === step));
		return { step, count: own.length, shared: own.filter((c) => c.best.length > 1).length };
	}).filter((w) => w.count).sort((a, b) => b.count - a.count));
	let split = $state<string[]>([]); // the groups that show each of their datasets
	const columns = (c: Comparison) => [
		...(c.start?.result?.parts ? [{ title: 'Start model', result: c.start.result }] : []),
		...c.stages.filter((s) => s.best).map((s) => ({ title: `Step ${s.step.number}`, result: resultOf(s.best!.ev) }))
	];
	const title = (step: Step) => `Step ${step.number}: ${runTitle(step.run)}`;
	const said = (s: Stage, c: Comparison) => `${title(s.step)}, ${c.group.loss ? 'mean loss' : 'score'} ${s.best?.score}${c.start ? `, start model ${c.start.score}` : ''}`;
</script>

{#snippet change(value: number, loss: boolean)}
	{@const good = improves(value, loss)}
	{signed(value)} <span class="tone-{good === null ? 'muted' : good ? 'ok' : 'warn'}">{good === null ? 'same' : good ? 'better' : 'worse'}</span>
{/snippet}

<div class="list" data-testid="step-comparison">
	{#if !comparisons.length}
		<p class="muted">No results yet. Evaluate a checkpoint of each step on the same dataset, and the steps are compared here.</p>
	{:else}
		<p data-testid="step-comparison-summary">
			{#if !contests.length}<span class="muted">No dataset has results of two steps yet. Evaluate the other steps on the same data to compare them.</span>
			{:else}{#each wins as w, i (w.step.run.id)}{i ? '; ' : ''}<strong>{title(w.step)}</strong> is best on {w.count} of {contests.length} dataset{contests.length === 1 ? '' : 's'}{w.shared ? ` (${w.shared} shared)` : ''}{/each}.{/if}
		</p>
		{#each list.shown as c (c.group.key)}
			<section class="card flush" data-testid="step-comparison-group" aria-label="Steps on {c.group.name}">
				<div class="head">
					<strong>{c.group.name}</strong>{#if c.group.version}<span class="small muted" title="SHA-256 {c.group.version}">data <span class="mono">{c.group.version.slice(0, 6)}</span></span>{/if}
					<span class="small muted">{extent(c.group)}{c.group.loss ? 'mean loss, lower is better' : 'score, higher is better'}</span>
				</div>
				<table class="mid">
					<colgroup><col /><col class="c-score" /><col class="c-diff" /><col class="c-diff" /></colgroup>
					<thead><tr><th class="name">Model</th><th>{c.group.loss ? 'Mean loss' : 'Score'}</th><th>Against the start</th><th>Against the step before</th></tr></thead>
					<tbody>
						{#if c.start}
							<tr><td class="name">Start model<div class="small muted">{c.start.name}</div></td>
								<td><ScoreBar value={c.start.score} top={c.group.top} label="Start model {c.start.score}" /></td><td></td><td></td></tr>
						{/if}
						{#each c.stages as s (s.step.run.id)}
							<tr data-testid="step-comparison-row">
								<td class="name">{title(s.step)}{#if c.best.includes(s) && c.compared > 1}{' '}<span class="pill succeeded" data-testid="step-comparison-best">{c.best.length > 1 ? 'shared best' : 'best'}</span>{/if}
									{#if s.best}<div class="small muted">{s.best.name}</div>{/if}</td>
								{#if s.best && s.best.score !== null}
									<td><ScoreBar value={s.best.score} mark={c.start?.score ?? null} top={c.group.top} label={said(s, c)} /></td>
									<td class="n">{#if s.gain !== null}{@render change(s.gain, c.group.loss)}{/if}</td>
									<td class="n">{#if s.change !== null}{@render change(s.change, c.group.loss)}{#if s.since !== s.step.number - 1}<div class="small muted">against step {s.since}</div>{/if}{/if}</td>
								{:else}
									<td colspan="3" class="small muted">{#if !s.step.checkpoints.length}No checkpoint{:else}Not evaluated on this data{#if onevaluate && !s.step.run.read_only}{' '}<button class="link small" type="button" data-testid="step-comparison-evaluate" onclick={() => onevaluate(s.step, c)}>Evaluate</button>{/if}{/if}</td>
								{/if}
							</tr>
						{/each}
					</tbody>
				</table>
				{#if c.group.parts > 1}
					{@const shown = split.includes(c.group.key)}
					<button class="link small split" type="button" aria-expanded={shown} data-testid="step-comparison-parts" onclick={() => (split = shown ? split.filter((x) => x !== c.group.key) : [...split, c.group.key])}>
						<span class="chev" class:open={shown}><Icon name="chevron" size={14} /></span>Each of the {c.group.parts} datasets</button>
					{#if shown}<div class="parts"><PartScores loss={c.group.loss} columns={columns(c)} change="Start to last step" /></div>{/if}
				{/if}
			</section>
		{/each}
		<Pager {list} noun="datasets" testid="step-comparison-pages" />
	{/if}
</div>

<style>
	.list { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; }
	p { margin: 0; }
	.head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 10px; padding: 8px 14px; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
	table { table-layout: fixed; }
	th, td { padding: 6px 8px; }
	.name { padding-left: 14px; overflow-wrap: anywhere; }
	.c-score { width: 200px; }
	.c-diff { width: 132px; }
	.split { display: inline-flex; align-items: center; gap: 6px; padding: 8px 14px 10px; }
	.chev { display: flex; transition: transform 0.15s; }
	.chev.open { transform: rotate(90deg); }
	.parts { padding: 0 14px 12px; }
	.n { font-variant-numeric: tabular-nums; }
	@media (max-width: 640px) { th, td { padding: 6px 4px; } .name { padding-left: 8px; } .c-score { width: 54px; } .c-diff { width: 82px; } }
</style>
