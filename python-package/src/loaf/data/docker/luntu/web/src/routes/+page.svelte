<script lang="ts">
	import { goto } from '$app/navigation';
	import { app } from '../lib/app.svelte';

	// Open the first training directly; the empty state explains the first step.
	$effect(() => {
		if (app.projects.length) goto(`#/trainings/${app.projects[0].id}`, { replaceState: true });
	});
</script>

<div class="page">
	<h1>Welcome to Luntu</h1>
	<p class="muted">Create a training with <strong>+ New training</strong> in the sidebar. A training guides you from data to a chat model: Data, Train, Evaluate, Release.</p>
</div>
