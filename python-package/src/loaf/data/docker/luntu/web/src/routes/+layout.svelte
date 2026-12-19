<script lang="ts">
	import '../app.css';
	import { onMount } from 'svelte';
	import { afterNavigate, beforeNavigate } from '$app/navigation';
	import { app, startApp } from '../lib/app.svelte';
	import Sidebar from '../lib/Sidebar.svelte';
	import NewProject from '../lib/NewProject.svelte';
	import Icon from '../lib/Icon.svelte';

	let { children } = $props();
	let np: NewProject;
	let open = $state(false); // sidebar on narrow screens

	onMount(startApp);
	// An error belongs to the page where it happened: leaving the page, or arriving on another, clears it.
	beforeNavigate(() => (app.error = ''));
	afterNavigate(() => (app.error = ''));
</script>

<div class="shell">
	<div class="sidewrap" class:open>
		<Sidebar onnew={() => np.open()} onnavigate={() => (open = false)} />
	</div>
	{#if open}<button class="scrim" aria-label="Close menu" onclick={() => (open = false)}></button>{/if}
	<main>
		<button class="btn ghost burger" aria-label="Menu" onclick={() => (open = !open)}><Icon name="menu" size={20} /></button>
		{#if app.error}
			<div class="banner" role="alert">
				<span>{app.error}</span>
				<button class="btn ghost" aria-label="Dismiss" onclick={() => (app.error = '')}><Icon name="close" /></button>
			</div>
		{/if}
		{@render children()}
	</main>
</div>
<NewProject bind:this={np} />

<style>
	.shell { display: flex; height: 100vh; }
	main { flex: 1; overflow-y: auto; position: relative; min-width: 0; }
	.banner { position: sticky; top: 0; z-index: 10; display: flex; align-items: center; gap: 8px; padding: 8px 16px; background: var(--bg-sunk); border-bottom: 1px solid var(--bad); color: var(--bad); }
	.banner span { flex: 1; }
	.burger, .scrim { display: none; }
	@media (max-width: 800px) {
		.sidewrap { position: fixed; inset: 0 auto 0 0; z-index: 30; transform: translateX(-100%); transition: transform 0.15s; }
		.sidewrap.open { transform: none; }
		.scrim { display: block; position: fixed; inset: 0; z-index: 25; background: rgb(0 0 0 / 0.4); border: 0; }
		.burger { display: inline-flex; position: absolute; top: 8px; left: 8px; z-index: 5; }
	}
</style>
