<script lang="ts">
	import type { Snippet } from 'svelte';
	import { app, mayOpen } from './app.svelte';

	// The frame of every System page: title, short text, buttons, the permission check and the guard note.
	let { id, title, note = '', actions, children }:
		{ id: string; title: string; note?: string; actions?: Snippet; children: Snippet } = $props();
</script>

<div class="page wide">
	{#if !app.loaded}
		<h1>{title}</h1>
	{:else if !mayOpen(id)}
		<h1>{title}</h1>
		<p class="muted" data-testid="no-access">This account may not open this page.</p>
	{:else}
		<div class="row wrap head">
			<div class="grow"><h1>{title}</h1>{#if note}<p class="muted">{note}</p>{/if}</div>
			{@render actions?.()}
		</div>
		{#if app.summary && !app.summary.guard}
			<div class="card small" role="status" data-testid="guard-down">The command guard does not answer. The pages show the last data, and nothing can be changed until it is back.</div>
		{/if}
		{@render children()}
	{/if}
</div>

<style>
	.head { align-items: flex-start; }
	.grow { flex: 1 1 320px; min-width: 0; }
	p { margin: 4px 0 0; }
</style>
