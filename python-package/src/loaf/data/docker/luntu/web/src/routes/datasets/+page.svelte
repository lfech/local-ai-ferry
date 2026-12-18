<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Dataset, type DatasetDetail } from '../../lib/api';
	import { app, fail, projectName } from '../../lib/app.svelte';
	import { sourceLabel } from '../../lib/util';
	import DownloadBox from '../../lib/DownloadBox.svelte';
	import HostDatasets from '../../lib/HostDatasets.svelte';

	let datasets = $state<Dataset[] | null>(null);
	let preview = $state<DatasetDetail | null>(null);
	const load = () => api.datasets().then((d) => (datasets = d)).catch(fail);
	onMount(() => {
		load();
	});
	const listed = $derived((datasets ?? []).filter((d) => !d.importable));
	const host = $derived((datasets ?? []).filter((d) => d.importable));
</script>

<div class="page">
	<h1>Datasets</h1>
	<p class="muted">Your datasets and the read-only datasets of the host. Upload a file in the Data step of a project, or import one from the host folder below.</p>
	{#if datasets === null}
		<div class="muted">Loading...</div>
	{:else if !listed.length}
		<p class="muted">No datasets yet.</p>
	{:else}
		<div class="card" style="padding:0;overflow-x:auto">
			<table>
				<thead><tr><th>Name</th><th>Project</th><th>Rows</th><th>Format</th><th></th></tr></thead>
				<tbody>
					{#each listed as d (d.id)}
						<tr>
							<td>{d.name} {#if d.readonly}<span class="pill">read-only</span>{/if} <span class="pill">{sourceLabel(d.source)}</span>
								{#if d.status && d.status !== 'ok'}<span class="pill {d.status}" title={d.errors?.[0] ?? ''}>{d.status}</span>{/if}</td>
							<td>{d.project ? projectName(d.project) : ''}</td><td>{d.rows ?? ''}</td><td>{d.format ?? ''}</td>
							<td><button class="btn ghost" onclick={() => api.dataset(d.id).then((x) => (preview = x)).catch(fail)}>Preview</button></td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
	{#if datasets !== null}
		<HostDatasets files={host} projects={app.projects} onimported={load} />
	{/if}
	{#if preview}
		<div class="card"><strong>{preview.name}</strong>
			{#if preview.errors?.length}<ul class="error small">{#each preview.errors.slice(0, 5) as er}<li>{er}</li>{/each}</ul>{/if}
			<pre class="mono" style="white-space:pre-wrap;word-break:break-word;max-height:300px;overflow:auto">{(preview.sample ?? []).slice(0, 20).map((s) => JSON.stringify(s)).join('\n')}</pre></div>
	{/if}
	<DownloadBox kind="dataset" />
</div>
