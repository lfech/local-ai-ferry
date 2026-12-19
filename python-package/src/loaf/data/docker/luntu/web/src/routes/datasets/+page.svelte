<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Dataset, type DatasetDetail } from '../../lib/api';
	import { app, can, fail, projectName } from '../../lib/app.svelte';
	import { sourceLabel } from '../../lib/util';
	import DownloadBox from '../../lib/DownloadBox.svelte';
	import DatasetSources from '../../lib/DatasetSources.svelte';
	import DatasetGeneration from '../../lib/DatasetGeneration.svelte';
	import PrepareSummary from '../../lib/PrepareSummary.svelte';
	import Icon from '../../lib/Icon.svelte';

	let datasets = $state<Dataset[] | null>(null);
	let preview = $state<DatasetDetail | null>(null);
	let editing = $state<string | null>(null);
	let renameValue = $state('');
	let busy = $state(false);
	const load = () => api.datasets().then((d) => (datasets = d)).catch(fail);
	onMount(() => {
		load();
	});
	const listed = $derived((datasets ?? []).filter((d) => !d.importable));
	const host = $derived((datasets ?? []).filter((d) => d.importable));
	function startRename(d: Dataset) {
		editing = String(d.id);
		renameValue = d.name;
	}
	async function saveRename(d: Dataset) {
		const name = renameValue.trim();
		if (busy || !name || name === d.name) { editing = null; return; }
		busy = true;
		try {
			await api.renameDataset(d.id, name);
			editing = null;
			await load();
		} catch (e) { fail(e); } finally { busy = false; }
	}
	async function removeDataset(d: Dataset) {
		if (!confirm(`Delete dataset "${d.name}"?`)) return;
		busy = true;
		try {
			await api.deleteDataset(d.id);
			if (preview && String(preview.id) === String(d.id)) preview = null;
			await load();
		} catch (e) { fail(e); } finally { busy = false; }
	}
</script>

<div class="page">
	<h1>Datasets</h1>
	<p class="muted">Your datasets and the read-only datasets of the host. Upload a file in the Data step of a training, or import or prepare a source folder below.</p>
	{#if datasets === null}
		<div class="muted">Loading...</div>

	{:else if !listed.length}
		<p class="muted">No datasets yet.</p>
	{:else}
		<div class="card" style="padding:0;overflow-x:auto">
			<table>
				<thead><tr><th>Name</th><th>Training</th><th>Rows</th><th>Format</th><th></th></tr></thead>
				<tbody>
					{#each listed as d (d.id)}
						<tr>
							<td>
								{#if editing === String(d.id)}
									<input bind:value={renameValue} aria-label="Dataset name" data-testid="dataset-rename-input" disabled={busy}
										onkeydown={(e) => { if (e.key === 'Enter') saveRename(d); if (e.key === 'Escape') editing = null; }} />
								{:else}
									{d.name}{#if d.owner} <span class="muted small">{d.owner.name}</span>{/if} {#if d.readonly}<span class="pill">read-only</span>{/if} <span class="pill">{sourceLabel(d.source)}</span>
									{#if d.status && d.status !== 'ok'}<span class="pill {d.status}" title={d.errors?.[0] ?? ''}>{d.status}</span>{/if}
								{/if}
							</td>
							<td>{d.project ? projectName(d.project) : ''}</td><td>{d.rows ?? ''}</td><td>{d.format ?? ''}</td>
							<td class="actions">
								{#if editing === String(d.id)}
									<button class="btn ghost icon-btn" aria-label="Save name" data-testid="dataset-rename-save" disabled={busy} onclick={() => saveRename(d)}><Icon name="check" /></button>
									<button class="btn ghost icon-btn" aria-label="Cancel" data-testid="dataset-rename-cancel" onclick={() => (editing = null)}><Icon name="close" /></button>
								{:else}
									<button class="btn ghost" onclick={() => api.dataset(d.id).then((x) => (preview = x)).catch(fail)}>Preview</button>
									{#if !d.readonly && !d.read_only}
										<button class="btn ghost icon-btn" title="Rename dataset" aria-label="Rename {d.name}" data-testid="dataset-rename" disabled={busy} onclick={() => startRename(d)}><Icon name="pencil" /></button>
										<button class="btn ghost icon-btn danger" title="Delete dataset" aria-label="Delete {d.name}" data-testid="dataset-delete" disabled={busy} onclick={() => removeDataset(d)}><Icon name="trash" /></button>
									{/if}
								{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
	{#if datasets !== null && can('r.view')}
		<DatasetSources files={host} projects={app.projects} onchanged={load} />
		{#if can('r.run')}<DatasetGeneration datasets={listed} projects={app.projects} onchanged={load} />{/if}
	{/if}
	{#if preview}
		<div class="card"><strong>{preview.name}</strong>
			{#if preview.report}<PrepareSummary report={preview.report} />{/if}
			{#if preview.errors?.length}<ul class="error small">{#each preview.errors.slice(0, 5) as er}<li>{er}</li>{/each}</ul>{/if}
			<pre class="mono" style="white-space:pre-wrap;word-break:break-word;max-height:300px;overflow:auto">{(preview.sample ?? []).slice(0, 20).map((s) => JSON.stringify(s)).join('\n')}</pre></div>
	{/if}
	{#if can('m.download')}<DownloadBox kind="dataset" />{/if}
</div>

<style>
	.actions { white-space: nowrap; display: flex; gap: 4px; justify-content: flex-end; align-items: center; }
	.icon-btn { padding: 4px 6px; }
</style>
