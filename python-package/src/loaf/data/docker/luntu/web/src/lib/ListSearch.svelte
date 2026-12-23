<script lang="ts" generics="T">
	import type { Snippet } from 'svelte';
	import type { List } from './list.svelte';

	// The search over a long list, with room for its filters. A short list shows neither.
	let { list, noun, testid, always = false, children }:
		{ list: List<T>; noun: string; testid?: string; always?: boolean; children?: Snippet } = $props();
</script>

{#if always || list.long}
	<div class="tools" data-testid={testid} data-help="list.search">
		<input type="search" value={list.query} oninput={(e) => list.search(e.currentTarget.value)}
			placeholder="Search {list.total} {noun}" aria-label="Search {noun}" autocomplete="off" spellcheck="false" />
		{@render children?.()}
		{#if list.query}<span class="small muted" role="status">{list.found.length} of {list.total} match</span>{/if}
	</div>
{/if}

<style>
	.tools { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 10px; }
	input { flex: 0 1 300px; }
</style>
