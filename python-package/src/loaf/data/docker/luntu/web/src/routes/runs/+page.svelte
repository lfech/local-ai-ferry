<script lang="ts">
	import { onMount } from 'svelte';
	import { api, ACTIVE, type Run } from '../../lib/api';
	import { fail, projectName } from '../../lib/app.svelte';
	import { when } from '../../lib/util';

	let runs = $state<Run[] | null>(null);
	const load = () => api.runs().then((r) => (runs = r)).catch(fail);
	onMount(() => {
		load();
		const t = setInterval(() => runs?.some((r) => ACTIVE.includes(r.status)) && load(), 5000);
		return () => clearInterval(t);
	});
	const title = (r: Run) =>
		r.type === 'download' ? `Download ${r.kind ?? ''} ${r.repository ?? ''}`.replace('  ', ' ') : (r.title ?? r.recipe ?? r.type ?? 'Run');
</script>

<div class="page">
	<h1>Runs</h1>
	{#if runs === null}
		<div class="muted">Loading...</div>
	{:else if !runs.length}
		<p class="muted">No runs yet. Start a training step in a project.</p>
	{:else}
		<div class="card" style="padding:0;overflow-x:auto">
			<table>
				<thead><tr><th>Run</th><th>Project</th><th>Status</th><th>Started</th></tr></thead>
				<tbody>
					{#each runs as r (r.id)}
						<tr>
							<td><a href="#/runs/{r.id}">{title(r)}</a>{#if r.model}<div class="muted small">{r.model.split('/').pop()}</div>{/if}</td>
							<td>{projectName(r.project)}</td>
							<td><span class="pill {r.status}">{r.status}</span></td>
							<td class="muted">{when(r.created)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
</div>
