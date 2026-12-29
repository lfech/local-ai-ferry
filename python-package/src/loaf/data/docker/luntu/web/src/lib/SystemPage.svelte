<script lang="ts">
	import type { Snippet } from 'svelte';
	import { app, mayOpen } from './app.svelte';
	import { isTopic } from './help';
	import Info from './Info.svelte';
	import Skeleton from './Skeleton.svelte';

	// The frame of every System page: title, short text, buttons, the permission check and the guard note.
	let { id, title, note = '', actions, children }:
		{ id: string; title: string; note?: string; actions?: Snippet; children: Snippet } = $props();
	const topic = $derived(`page.${id}`); // explains the page (lib/help.ts)
</script>

<div class="page wide">
	{#if !app.loaded}
		<h1>{title}</h1>
		<Skeleton rows={3} label="" />
	{:else if !mayOpen(id)}
		<h1>{title}</h1>
		<p class="muted" data-testid="no-access">This account may not open this page.</p>
	{:else}
		<div class="row wrap head">
			<div class="grow"><div class="row"><h1>{title}</h1>{#if isTopic(topic)}<Info {topic} />{/if}</div>{#if note}<p class="muted">{note}</p>{/if}</div>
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
