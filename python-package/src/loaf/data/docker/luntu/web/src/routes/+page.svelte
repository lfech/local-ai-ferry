<script lang="ts">
	import { goto } from '$app/navigation';
	import { app, can, mayOpen } from '../lib/app.svelte';
	import Icon from '../lib/Icon.svelte';

	const mayTrain = $derived(can('r.run') && (app.summary?.research.available ?? true));
	// The Overview for accounts that see the system; otherwise the training opened last. The empty state explains the first step.
	$effect(() => {
		if (!app.loaded) return;
		if (mayOpen('overview')) void goto('#/system/overview', { replaceState: true });
		else if (app.projects.length) {
			const last = app.projects.find((p) => String(p.id) === app.recent[0]) ?? app.projects[0];
			void goto(`#/trainings/${last.id}`, { replaceState: true });
		}
	});
</script>

<div class="page">
	<h1>Welcome to Luntu</h1>
	{#if app.loaded && !can('r.view') && !can('r.all')}
		<p class="muted">This account has no page to open yet. An administrator can give it permissions.</p>
	{:else}
	<p class="muted">A training guides you from data to a chat model: Data, Train, Evaluate, Release.</p>
	{#if mayTrain}
		<div class="row wrap">
			<button class="btn primary" data-testid="welcome-new" onclick={() => (app.creating = true)}><Icon name="plus" /> New project</button>
			<a class="btn" href="#/datasets">Bring a dataset</a>
			{#if mayOpen('models')}<a class="btn" href="#/system/models">Get a model</a>{/if}
		</div>
	{/if}
	<p class="small muted">New here? Read the <a href="#/about/guide">guide</a>, or press <strong>?</strong> at the top right and click anything to read what it is for.</p>
	{/if}
</div>
