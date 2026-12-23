<script lang="ts" generics="T">
	import Icon from './Icon.svelte';
	import type { List } from './list.svelte';

	// Which rows of a list are shown, and the way to the others. It stands below the rows, and only when there are more.
	let { list, noun, testid }: { list: List<T>; noun: string; testid?: string } = $props();
	const from = $derived(list.page * list.size + 1);
	const sizes = $derived([...new Set([list.small, 25, 100])].sort((a, b) => a - b));
</script>

{#if list.found.length > Math.min(list.small, list.size)}
	<nav class="pager small" aria-label="Pages of {noun}" data-testid={testid} data-help="list.pages">
		<span class="muted" role="status">{from} to {Math.min(from + list.size - 1, list.found.length)} of {list.found.length} {noun}</span>
		<span class="spacer"></span>
		<label class="muted">Rows <select aria-label="Rows per page of {noun}" value={list.size} onchange={(e) => list.resize(Number(e.currentTarget.value))}>
			{#each sizes as n (n)}<option value={n}>{n}</option>{/each}
		</select></label>
		<button class="btn icon-btn back" type="button" aria-label="Previous page" title="Previous page" disabled={list.page === 0} onclick={() => (list.wanted = list.page - 1)}><Icon name="chevron" /></button>
		<span class="nowrap">{list.page + 1} / {list.pages}</span>
		<button class="btn icon-btn" type="button" aria-label="Next page" title="Next page" disabled={list.page >= list.pages - 1} onclick={() => (list.wanted = list.page + 1)}><Icon name="chevron" /></button>
	</nav>
{:else if list.query && !list.found.length}
	<p class="muted small">Nothing matches the search.</p>
{/if}

<style>
	.pager { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; }
	label { display: inline-flex; align-items: center; gap: 6px; }
	select { width: auto; padding: 2px 4px; font-size: 12px; }
	.back :global(svg) { transform: rotate(180deg); }
	p { margin: 0; }
</style>
