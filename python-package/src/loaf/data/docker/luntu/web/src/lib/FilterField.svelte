<script lang="ts">
	// Narrows a long selection: it stands at the select, and shows only where there is much to choose from.
	let { value = $bindable(''), total, found, noun }: { value?: string; total: number; found: number; noun: string } = $props();
</script>

{#if total > 20 || value}
	<div class="filter">
		<input type="search" bind:value placeholder="Filter {total} {noun}" aria-label="Filter {noun}" autocomplete="off" spellcheck="false" data-help="list.search" />
		{#if value}<span role="status">{found} match</span>{/if}
	</div>
{/if}

<style>
	.filter { display: flex; align-items: center; gap: 8px; margin-top: 4px; font-size: 12px; color: var(--muted); white-space: nowrap; }
	input { padding: 3px 8px; font-size: 12px; color: var(--text); }
</style>
