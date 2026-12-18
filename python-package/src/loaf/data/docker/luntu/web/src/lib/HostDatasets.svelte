<script lang="ts">
	import { api, type Dataset, type Id, type Upload } from './api';

	// Raw JSONL files of the host folder `data_dir` (/data), read-only. Importing copies one into a project's datasets with its
	// SHA-256; a training step then uses the copy.
	let {
		files,
		projects,
		projectId,
		onimported
	}: {
		files: Dataset[];
		projects?: { id: Id; name: string }[]; // choose the target project; without it everything goes to projectId
		projectId?: Id;
		onimported: () => void;
	} = $props();

	let target = $state<Record<string, string>>({});
	let busy = $state('');
	let error = $state('');
	let result = $state<{ name: string; upload: Upload } | null>(null);

	async function run(d: Dataset) {
		busy = String(d.id);
		error = '';
		result = null;
		try {
			const project = projectId ?? (target[String(d.id)] || undefined);
			result = { name: d.name, upload: await api.importDataset(d.id, project) };
			onimported();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = '';
		}
	}
</script>

<div class="card host" data-testid="host-datasets">
	<strong>Host folder <span class="mono">/data</span></strong>
	<p class="muted small">Read-only files of the owner. Import copies one with its SHA-256; training uses the copy.</p>
	{#if files.length}
		<table>
			<tbody>
				{#each files as d (d.id)}
					<tr>
						<td class="mono">{d.name}</td>
						{#if projects}
							<td>
								<select aria-label="Project for {d.name}" bind:value={target[String(d.id)]}>
									<option value="">No project</option>
									{#each projects as p (p.id)}<option value={String(p.id)}>{p.name}</option>{/each}
								</select>
							</td>
						{/if}
						<td><button class="btn" disabled={busy !== ''} onclick={() => run(d)}>{busy === String(d.id) ? 'Importing...' : 'Import'}</button></td>
					</tr>
				{/each}
			</tbody>
		</table>
	{:else}
		<p class="muted small">No .jsonl files found.</p>
	{/if}
	{#if error}<div class="error small" role="alert">{error}</div>{/if}
	{#if result}
		<div class="small" role="status">
			<span class="pill {result.upload.errors.length ? 'invalid' : 'succeeded'}">{result.upload.errors.length ? 'Needs fixes' : 'Imported'}</span>
			{result.name}: {result.upload.rows} rows, format {result.upload.format}
			{#if result.upload.errors.length}<ul class="error">{#each result.upload.errors.slice(0, 5) as er}<li>{er}</li>{/each}</ul>{/if}
		</div>
	{/if}
</div>

<style>
	.host { display: grid; gap: 8px; }
	.host p { margin: 0; }
	ul { margin: 4px 0 0; padding-left: 18px; }
</style>
