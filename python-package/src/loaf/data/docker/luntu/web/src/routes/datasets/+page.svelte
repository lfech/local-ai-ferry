<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Dataset, type DatasetDetail } from '../../lib/api';
	import { fail, projectName } from '../../lib/app.svelte';
	import DownloadBox from '../../lib/DownloadBox.svelte';

	let datasets = $state<Dataset[] | null>(null);
	let preview = $state<DatasetDetail | null>(null);
	onMount(() => {
		api.datasets().then((d) => (datasets = d)).catch(fail);
	});
</script>

<div class="page">
	<h1>Datasets</h1>
	<p class="muted">Your uploads and the read-only datasets of the host. Upload a file in the Data step of a project.</p>
	{#if datasets === null}
		<div class="muted">Loading...</div>
	{:else if !datasets.length}
		<p class="muted">No datasets yet.</p>
	{:else}
		<div class="card" style="padding:0;overflow-x:auto">
			<table>
				<thead><tr><th>Name</th><th>Project</th><th>Rows</th><th>Format</th><th></th></tr></thead>
				<tbody>
					{#each datasets as d (d.id)}
						<tr>
							<td>{d.name}{#if d.readonly} <span class="pill">read-only{d.source ? `: ${d.source}` : ''}</span>{/if}</td>
							<td>{d.project ? projectName(d.project) : ''}</td><td>{d.rows ?? ''}</td><td>{d.format ?? ''}</td>
							<td><button class="btn ghost" onclick={() => api.dataset(d.id).then((x) => (preview = x)).catch(fail)}>Preview</button></td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
	{#if preview}
		<div class="card"><strong>{preview.name}</strong><pre class="mono" style="white-space:pre-wrap;word-break:break-word;max-height:300px;overflow:auto">{(preview.sample ?? []).slice(0, 20).map((s) => JSON.stringify(s)).join('\n')}</pre></div>
	{/if}
	<DownloadBox kind="dataset" />
</div>
