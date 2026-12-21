<script lang="ts">
	import { onMount } from 'svelte';
	import { ACTIVE, api, type Dataset, type Id, type Source, type Upload } from './api';
	import { app, can } from './app.svelte';
	import { bytes } from './util';
	import Icon from './Icon.svelte';
	import Offer from './Offer.svelte';

	// The subfolders of the dataset sources (`[research.ui] sources_dir`, /sources, read-only). A folder with only JSONL
	// files is imported (validated, concatenated, SHA-256); any other folder is prepared into a pt corpus by a job that
	// runs without a network. A loose JSONL file directly in the sources folder is imported as it is.
	let {
		files,
		projects,
		projectId,
		onchanged
	}: {
		files: Dataset[];
		projects?: { id: Id; name: string }[]; // choose the target training; without it everything goes to projectId
		projectId?: Id;
		onchanged: () => void;
	} = $props();

	let sources = $state<Source[] | null>(null);
	let target = $state<Record<string, string>>({});
	let busy = $state('');
	let error = $state('');
	let result = $state<{ name: string; upload: Upload } | null>(null);
	let queued = $state<{ name: string; run: Id } | null>(null);

	const load = () => api.sources().then((s) => (sources = s)).catch(() => (sources = []));
	const project = (key: string) => projectId ?? (target[key] || undefined);

	onMount(() => {
		load();
		let seen = new Set<string>();
		const t = setInterval(async () => {
			await load();
			// A prepare job that finished adds a dataset: tell the page once.
			const done = new Set((sources ?? []).filter((s) => s.prepared?.status === 'succeeded').map((s) => `${s.name}:${s.prepared!.run}`));
			if ([...done].some((k) => !seen.has(k)) && seen.size) onchanged();
			seen = done;
		}, 4000);
		return () => clearInterval(t);
	});

	async function act(key: string, name: string, work: () => Promise<void>) {
		busy = key;
		error = '';
		result = queued = null;
		try {
			await work();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = '';
		}
	}
	const importFile = (d: Dataset) =>
		act(String(d.id), d.name, async () => {
			result = { name: d.name, upload: await api.importDataset(d.id, project(String(d.id))) };
			onchanged();
		});
	const importSource = (s: Source) =>
		act(s.name, s.name, async () => {
			result = { name: s.name, upload: await api.importSource(s.name, project(s.name)) };
			onchanged();
			load();
		});
	const prepare = (s: Source) =>
		act(s.name, s.name, async () => {
			queued = { name: s.name, run: (await api.prepareSource(s.name, project(s.name))).id };
			load();
		});
	const types = (s: Source) => Object.entries(s.types).map(([k, v]) => `${k} ${v}`).join(', ');
	const running = (s: Source) => !!s.prepared && ACTIVE.includes(s.prepared.status);
	function remove(s: Source) {
		if (!confirm(`Delete the uploaded source "${s.name}"? Datasets imported or prepared from it stay.`)) return;
		void act(s.name, s.name, async () => {
			await api.deleteSource(s.name);
			await load();
		});
	}
</script>

<div class="card host" data-testid="dataset-sources">
	<strong>Dataset sources <span class="mono">/sources</span></strong>
	<p class="muted small">
		Read-only folders of the owner, one dataset each. A folder of JSONL files is imported; other files (documents, code, tables) are prepared into a
		training text corpus, offline, with secrets removed.
	</p>
	{#if sources?.length || files.length}
		<table>
			<tbody>
				{#each sources ?? [] as s (s.name)}
					<tr>
						<td class="mono">{s.name}<div class="muted small">{s.files}{s.truncated ? '+' : ''} files, {bytes(s.size)}{#if types(s)}: {types(s)}{/if}</div></td>
						{#if projects}
							<td>
								<select aria-label="Training for {s.name}" bind:value={target[s.name]}>
									<option value="">No training</option>
									{#each projects as p (p.id)}<option value={String(p.id)}>{p.name}</option>{/each}
								</select>
							</td>
						{/if}
						<td>
							{#if s.prepared}
								<a href="#/jobs/{s.prepared.run}" class="pill {s.prepared.status}">{s.prepared.status}{#if running(s) && s.prepared.progress !== undefined}{' '}{Math.round(s.prepared.progress * 100)} %{/if}</a>
								{#if running(s) && s.prepared.progress !== undefined}
									<div class="prep" data-testid="prepare-progress">
										<div class="bar" role="progressbar" aria-label="Preparing {s.name}" aria-valuenow={Math.round(s.prepared.progress * 100)} aria-valuemin="0" aria-valuemax="100"><i style="width:{Math.round(s.prepared.progress * 100)}%"></i></div>
										{#if s.prepared.phase}<span class="muted small">{s.prepared.phase}{#if s.prepared.failed} · {s.prepared.failed} failed ({s.prepared.failed_percent ?? 0} % now, {s.prepared.failed_total_percent ?? 0} % total){/if}</span>{/if}
									</div>
								{/if}
							{/if}
						</td>
						<td>
							{#if s.mode === 'import'}
								<button class="btn" disabled={busy !== ''} onclick={() => importSource(s)}>{busy === s.name ? 'Importing...' : 'Import'}</button>
							{:else if can('r.run')}
								<button class="btn" disabled={busy !== '' || running(s) || !app.prepare} title={app.prepare ? '' : 'Data preparation is off: the administrator can set [research.ui] prepare = true.'} onclick={() => prepare(s)}>{busy === s.name ? 'Starting...' : running(s) ? 'Preparing...' : 'Prepare'}</button>
							{/if}
							{#if s.storage === 'Docker volume' && can('r.run')}
								<button class="btn ghost icon-btn danger" title={running(s) ? 'Wait until the preparation ends' : 'Delete uploaded source'} aria-label="Delete {s.name}" data-testid="source-delete" disabled={busy !== '' || running(s)} onclick={() => remove(s)}><Icon name="trash" /></button>
							{/if}
						</td>
					</tr>
				{/each}
				{#each files as d (d.id)}
					<tr>
						<td class="mono">{d.name}</td>
						{#if projects}
							<td>
								<select aria-label="Training for {d.name}" bind:value={target[String(d.id)]}>
									<option value="">No training</option>
									{#each projects as p (p.id)}<option value={String(p.id)}>{p.name}</option>{/each}
								</select>
							</td>
						{/if}
						<td></td>
						<td><button class="btn" disabled={busy !== ''} onclick={() => importFile(d)}>{busy === String(d.id) ? 'Importing...' : 'Import'}</button></td>
					</tr>
				{/each}
			</tbody>
		</table>
	{:else}
		<p class="muted small">{app.sources ? 'No subfolders found: put each dataset in its own folder below the sources folder.' : 'The sources folder is off ([research.ui] sources_dir is blank): upload JSONL files instead.'}</p>
	{/if}
	{#if error}<div class="error small" role="alert">{error}</div><Offer text={error} onchanged={() => (error = '')} />{/if}
	{#if queued}<div class="small" role="status">Preparing {queued.name}. Follow it in <a href="#/jobs/{queued.run}">Jobs</a>; the dataset appears here when it is done.</div>{/if}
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
	.prep { display: grid; gap: 2px; margin-top: 4px; min-width: 120px; }
	.bar { height: 4px; border-radius: 2px; background: var(--bg-sunk); overflow: hidden; }
	.bar i { display: block; height: 100%; background: var(--accent); transition: width 0.3s; }
	ul { margin: 4px 0 0; padding-left: 18px; }
</style>
