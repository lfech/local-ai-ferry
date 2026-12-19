<script lang="ts">
	import { goto } from '$app/navigation';
	import { app, can, mayOpen } from '../lib/app.svelte';

	// The Overview for accounts that see the system; otherwise the first training. The empty state explains the first step.
	$effect(() => {
		if (!app.loaded) return;
		if (mayOpen('overview')) void goto('#/system/overview', { replaceState: true });
		else if (app.projects.length) void goto(`#/trainings/${app.projects[0].id}`, { replaceState: true });
	});
</script>

<div class="page">
	<h1>Welcome to Luntu</h1>
	{#if app.loaded && !can('r.view') && !can('r.all')}
		<p class="muted">This account has no page to open yet. An administrator can give it permissions.</p>
	{:else}
	<p class="muted">Create a training with the <strong>+</strong> button next to <strong>Training</strong> in the sidebar. A training guides you from data to a chat model: Data, Train, Evaluate, Release.</p>
	{/if}
</div>
