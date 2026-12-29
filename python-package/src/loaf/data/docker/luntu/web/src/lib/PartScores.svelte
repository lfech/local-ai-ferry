<script lang="ts">
	import type { EvaluationResult } from './api';
	import { shortNames } from './collections';
	import { improves, signed } from './evaluations';
	import { List } from './list.svelte';
	import { Sort } from './sort.svelte';
	import { num } from './util';
	import Pager from './Pager.svelte';
	import SortHead from './SortHead.svelte';

	// An evaluation on several datasets, one line per dataset and one column per model. The last column says what changed
	// from the first model to the last one; sorting by it shows where a training helped least.
	let { columns, loss, change = 'Difference' }: { columns: { title: string; result?: EvaluationResult | null }[]; loss: boolean; change?: string } = $props();
	const names = $derived([...new Set(columns.flatMap((c) => (c.result?.parts ?? []).map((p) => p.name)))]);
	const short = $derived(shortNames(names));
	const rows = $derived(names.map((name) => {
		const parts = columns.map((c) => c.result?.parts?.find((p) => p.name === name));
		const scores = parts.map((p) => (p?.ok && typeof p.score === 'number' ? p.score : null));
		const known = scores.filter((s) => s !== null);
		const [first, last] = [scores[0], scores.at(-1) ?? null];
		return { name, parts, scores, best: known.length > 1 ? (loss ? Math.min(...known) : Math.max(...known)) : null, change: columns.length > 1 && first !== null && last !== null ? last - first : null };
	}));
	type Row = (typeof rows)[number];
	const sort = new Sort<string>('');
	const list = new List(() => sort.rows(rows, (r: Row, key) => (key === 'name' ? short.get(r.name) : key === 'change' ? r.change : r.scores[Number(key)]), (r) => r.name), (r) => r.name, 10);
</script>

<div class="wrap" data-testid="part-scores">
	<table class="mid">
		<thead><tr><SortHead {sort} key="name" label="Dataset" />{#each columns as c, i (i)}<SortHead {sort} key={String(i)} label={c.title} />{/each}{#if columns.length > 1}<SortHead {sort} key="change" label={change} />{/if}</tr></thead>
		<tbody>
			{#each list.shown as r (r.name)}
				{@const good = r.change === null ? null : improves(r.change, loss)}
				<tr data-testid="part-row"><td title={r.name}>{short.get(r.name)}</td>
					{#each r.scores as s, i (i)}<td class="n" class:best={s !== null && s === r.best}>{#if s !== null}{num(s)}{:else if r.parts[i]?.error}<span class="error small" title={r.parts[i]?.error}>failed</span>{/if}</td>{/each}
					{#if columns.length > 1}<td class="n nowrap">{#if r.change !== null}{signed(r.change)} <span class="tone-{good === null ? 'muted' : good ? 'ok' : 'warn'}">{good === null ? 'same' : good ? 'better' : 'worse'}</span>{/if}</td>{/if}</tr>
			{/each}
		</tbody>
	</table>
	<Pager {list} noun="datasets" />
</div>

<style>
	.wrap { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; overflow-x: auto; }
	table { width: auto; min-width: min(100%, 420px); }
	table :global(th), td { padding: 4px 12px 4px 0; }
	.n { font-variant-numeric: tabular-nums; }
	.best { font-weight: 650; }
</style>
