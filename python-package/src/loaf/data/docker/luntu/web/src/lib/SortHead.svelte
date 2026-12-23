<script lang="ts">
	import type { Sort } from './sort.svelte';

	// A column header that sorts its table: aria-sort and the same marks everywhere.
	let { sort, key, label, testid }: { sort: Sort<any>; key: string; label: string; testid?: string } = $props();
</script>

<th aria-sort={sort.aria(key)}><button class="sort" class:idle={!sort.mark(key)} data-testid={testid} onclick={() => sort.by(key)}>{label} {sort.mark(key)}</button></th>

<style>
	.sort {
		background: none; border: 0; padding: 0; font: inherit; color: inherit; cursor: pointer;
		display: inline-flex; align-items: center; gap: 4px; text-align: left;
	}
	.idle::after { content: '↕'; opacity: 0.45; font-size: 11px; }
	.sort:hover { color: var(--text); }
</style>
