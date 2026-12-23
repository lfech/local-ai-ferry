<script lang="ts">
	import type { Foreign } from './api';

	// Whose research an item is, when it is not the own one. With `acting` it says what a change here means.
	let { item, acting = '' }: { item?: Foreign | null; acting?: string } = $props();
</script>

{#if item?.owner}
	{#if acting}
		{#if !item.read_only}<p class="small muted" data-testid="acting-for">For <strong>{item.owner.name}</strong>: {acting} Activity records that you did it.</p>{/if}
	{:else}<span class="pill" data-testid="owner" title={item.read_only ? `Research of ${item.owner.name}, read only` : `Research of ${item.owner.name}. What you change here you do for ${item.owner.name}.`}>{item.owner.name}</span>{/if}
{/if}

<style>
	p { margin: 0; }
</style>
