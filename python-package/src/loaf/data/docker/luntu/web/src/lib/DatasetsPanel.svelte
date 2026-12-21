<script lang="ts">
	import { onMount } from 'svelte';
	import {
		ACTIVE, api, type Dataset, type DatasetDetail, type Id, type Run, type Source, type Upload
	} from './api';
	import { app, can, fail, projectName } from './app.svelte';
	import { bytes } from './util';
	import DownloadBox from './DownloadBox.svelte';
	import DatasetUpload from './DatasetUpload.svelte';
	import DatasetGeneration from './DatasetGeneration.svelte';
	import PrepareSummary from './PrepareSummary.svelte';
	import Icon from './Icon.svelte';
	import Offer from './Offer.svelte';

	let { projectId, runs, onchanged }: {
		projectId?: Id;
		runs?: Run[];
		onchanged?: () => Promise<unknown>;
	} = $props();

	let datasets = $state<Dataset[] | null>(null);
	let sources = $state<Source[] | null>(null);
	let target = $state<Record<string, string>>({});
	let preview = $state<DatasetDetail | null>(null);
	let editing = $state<string | null>(null);
	let renameValue = $state('');
	let busy = $state(false);
	let acting = $state('');
	let actionError = $state('');
	let actionResult = $state<{ name: string; upload: Upload } | null>(null);
	let queued = $state<{ name: string; run: Id } | null>(null);

	const load = () => api.datasets().then((d) => (datasets = d)).catch(fail);
	const loadSources = () => api.sources().then((s) => (sources = s)).catch(() => (sources = []));
	const notify = async () => { if (onchanged) await onchanged(); };
	const reloadAll = async () => { await Promise.all([load(), loadSources()]); await notify(); };
	onMount(() => {
		void load();
		void loadSources();
		let seen = new Set<string>();
		const timer = setInterval(async () => {
			try {
				const next = await api.sources();
				sources = next;
				const done = new Set(next.filter((s) => s.prepared?.status === 'succeeded')
					.map((s) => `${s.name}:${s.prepared!.run}`));
				if (seen.size && [...done].some((k) => !seen.has(k))) { await load(); await notify(); }
				seen = done;
			} catch {
				/* the next tick retries */
			}
		}, 4000);
		return () => clearInterval(timer);
	});

	const project = (key: string) => projectId ?? (target[key] || undefined);
	const location = (d: Dataset) => (d.importable || d.source === 'sources' ? 'Host folder' : 'Docker volume');
	const types = (s: Source) => Object.entries(s.types).map(([k, v]) => `${k} ${v}`).join(', ');
	const running = (s: Source) => !!s.prepared && ACTIVE.includes(s.prepared.status);
	const removable = (s: Source) => s.storage === 'Docker volume' && can('r.run');

	function removeSource(s: Source) {
		if (!confirm(`Delete the uploaded source "${s.name}"? Datasets imported or prepared from it stay.`)) return;
		void act(s.name, async () => {
			await api.deleteSource(s.name);
			await loadSources();
		});
	}

	async function act(key: string, work: () => Promise<void>) {
		acting = key;
		actionError = '';
		actionResult = queued = null;
		try {
			await work();
		} catch (e) {
			actionError = e instanceof Error ? e.message : String(e);
		} finally {
			acting = '';
		}
	}
	const importFile = (d: Dataset) =>
		act(String(d.id), async () => {
			actionResult = { name: d.name, upload: await api.importDataset(d.id, project(String(d.id))) };
			await load(); await notify();
		});
	const importSource = (s: Source) =>
		act(s.name, async () => {
			actionResult = { name: s.name, upload: await api.importSource(s.name, project(s.name)) };
			await Promise.all([load(), loadSources()]); await notify();
		});
	const prepare = (s: Source) =>
		act(s.name, async () => {
			queued = { name: s.name, run: (await api.prepareSource(s.name, project(s.name))).id };
			await loadSources(); await notify();
		});
	const cancelPrepare = (s: Source) => {
		if (!s.prepared) return;
		void act(s.name, async () => {
			await api.cancel(s.prepared!.run);
			queued = null;
			await loadSources(); await notify();
		});
	};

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
			await load(); await notify();
		} catch (e) { fail(e); } finally { busy = false; }
	}
	async function removeDataset(d: Dataset) {
		if (!confirm(`Delete dataset "${d.name}"?`)) return;
		busy = true;
		try {
			await api.deleteDataset(d.id);
			if (preview && String(preview.id) === String(d.id)) preview = null;
			await load(); await notify();
		} catch (e) { fail(e); } finally { busy = false; }
	}
	const showPreview = (d: Dataset) => api.dataset(d.id).then((x) => (preview = x)).catch(fail);
</script>


<div class="panel">
	{#if can('m.download')}<DownloadBox kind="dataset" />{/if}
	<DatasetUpload {projectId} onuploaded={reloadAll} />
	{#if can('r.run')}
		<DatasetGeneration datasets={datasets ?? []} projects={app.projects} {projectId} {runs} onchanged={reloadAll} />
	{/if}

	{#if datasets === null || sources === null}
		<div class="muted">Loading...</div>
	{:else if !datasets.length && !sources.length}
		<p class="muted">No datasets yet.</p>
	{:else}
		<div data-testid="dataset-sources">
		<div class="card table-card" style="padding:0;overflow-x:auto" data-testid="datasets-table">
			<table class="mid">
				<thead><tr><th>Name</th><th>Training</th><th>Rows</th><th>Format</th><th>Source</th><th></th></tr></thead>
				<tbody>
					{#each datasets as d (String(d.id))}
						<tr data-testid="dataset-row">
							<td>
								{#if editing === String(d.id)}
									<input bind:value={renameValue} aria-label="Dataset name" data-testid="dataset-rename-input" disabled={busy}
										onkeydown={(e) => { if (e.key === 'Enter') saveRename(d); if (e.key === 'Escape') editing = null; }} />
								{:else}
									{d.name}{#if d.owner} <span class="muted small">{d.owner.name}</span>{/if} {#if d.readonly}<span class="pill">read-only</span>{/if}
									{#if d.status && d.status !== 'ok'}<span class="pill {d.status}" title={d.errors?.[0] ?? ''}>{d.status}</span>{/if}
								{/if}
							</td>
							<td>
								{#if projectId !== undefined}
									<span class="muted">{projectName(projectId)}</span>
								{:else if d.importable && app.projects?.length}
									<select aria-label="Training for {d.name}" bind:value={target[String(d.id)]}>
										<option value="">No training</option>
										{#each app.projects as p (p.id)}<option value={String(p.id)}>{p.name}</option>{/each}
									</select>
								{:else}
									{d.project ? projectName(d.project) : ''}
								{/if}
							</td>
							<td>{d.rows ?? ''}</td><td>{d.format ?? ''}</td>
							<td class="nowrap"><span class="pill">{location(d)}</span></td>
							<td><div class="btns">
								{#if editing === String(d.id)}
									<button class="btn ghost icon-btn" aria-label="Save name" data-testid="dataset-rename-save" disabled={busy} onclick={() => saveRename(d)}><Icon name="check" /></button>
									<button class="btn ghost icon-btn" aria-label="Cancel" data-testid="dataset-rename-cancel" onclick={() => (editing = null)}><Icon name="close" /></button>
								{:else}
									<button class="btn ghost" onclick={() => showPreview(d)}>Preview</button>
									{#if d.importable}
										<button class="btn" disabled={acting !== ''} onclick={() => importFile(d)}>{acting === String(d.id) ? 'Importing...' : 'Import'}</button>
									{:else if !d.readonly && !d.read_only}
										<button class="btn ghost icon-btn" title="Rename dataset" aria-label="Rename {d.name}" data-testid="dataset-rename" disabled={busy} onclick={() => startRename(d)}><Icon name="pencil" /></button>
										<button class="btn ghost icon-btn danger" title="Delete dataset" aria-label="Delete {d.name}" data-testid="dataset-delete" disabled={busy} onclick={() => removeDataset(d)}><Icon name="trash" /></button>
									{/if}
								{/if}
							</div></td>
						</tr>
					{/each}
					{#each sources as s (s.name)}
						<tr data-testid="source-row">
							<td class="mono">{s.name}<div class="muted small">{s.files}{s.truncated ? '+' : ''} files, {bytes(s.size)}{#if types(s)}: {types(s)}{/if}</div>
								{#if running(s) && s.prepared?.progress !== undefined}
									<div class="prep" data-testid="prepare-progress">
										<div class="bar" role="progressbar" aria-label="Preparing {s.name}" aria-valuenow={Math.round(s.prepared.progress * 100)} aria-valuemin="0" aria-valuemax="100"><i style="width:{Math.round(s.prepared.progress * 100)}%"></i></div>
										{#if s.prepared.phase}<span class="muted small">{s.prepared.phase}{#if s.prepared.failed} · {s.prepared.failed} failed ({s.prepared.failed_percent ?? 0} % now, {s.prepared.failed_total_percent ?? 0} % total){/if}</span>{/if}
									</div>
								{/if}
							</td>
							<td>
								{#if projectId !== undefined}
									<span class="muted">{projectName(projectId)}</span>
								{:else if app.projects?.length}
									<select aria-label="Training for {s.name}" bind:value={target[s.name]}>
										<option value="">No training</option>
										{#each app.projects as p (p.id)}<option value={String(p.id)}>{p.name}</option>{/each}
									</select>
								{/if}
							</td>
							<td>{s.files}</td><td>{s.mode === 'import' ? 'JSONL' : 'text'}</td>
							<td class="nowrap"><span class="pill">{s.storage ?? 'Host folder'}</span></td>
							<td><div class="btns">
								{#if s.prepared}
									<a href="#/jobs/{s.prepared.run}" class="pill {s.prepared.status}">{s.prepared.status}{#if running(s) && s.prepared.progress !== undefined}{' '}{Math.round(s.prepared.progress * 100)} %{/if}</a>
								{/if}
								{#if s.mode === 'import'}
									<button class="btn" disabled={acting !== ''} onclick={() => importSource(s)}>{acting === s.name ? 'Importing...' : 'Import'}</button>
								{:else if can('r.run')}
									{#if running(s)}
										<button class="btn ghost icon-btn" title="Cancel preparation" aria-label="Cancel preparation {s.name}"
											data-testid="source-cancel" disabled={acting !== ''} onclick={() => cancelPrepare(s)}><Icon name="stop" /></button>
									{/if}
									<button class="btn" disabled={acting !== '' || running(s) || !app.prepare} title={app.prepare ? '' : 'Data preparation is off: the administrator can enable it in Configuration, General.'} onclick={() => prepare(s)}>{acting === s.name ? 'Starting...' : running(s) ? 'Preparing...' : 'Prepare'}</button>
								{/if}
								{#if removable(s)}
									<button class="btn ghost icon-btn danger" title={running(s) ? 'Wait until the preparation ends' : 'Delete uploaded source'} aria-label="Delete {s.name}" data-testid="source-delete" disabled={acting !== '' || running(s)} onclick={() => removeSource(s)}><Icon name="trash" /></button>
								{/if}
							</div></td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		</div>
	{/if}
	{#if actionError}<div class="error small" role="alert">{actionError}</div><Offer text={actionError} onchanged={() => (actionError = '')} />{/if}
	{#if queued}<div class="small" role="status">Preparing {queued.name}. Follow it in <a href="#/jobs/{queued.run}">Jobs</a>; the dataset appears here when it is done.</div>{/if}
	{#if actionResult}
		<div class="small" role="status">
			<span class="pill {actionResult.upload.errors.length ? 'invalid' : 'succeeded'}">{actionResult.upload.errors.length ? 'Needs fixes' : 'Imported'}</span>
			{actionResult.name}: {actionResult.upload.rows} rows, format {actionResult.upload.format}
			{#if actionResult.upload.errors.length}<ul class="error">{#each actionResult.upload.errors.slice(0, 5) as er}<li>{er}</li>{/each}</ul>{/if}
		</div>
	{/if}
	{#if preview}
		<div class="card" data-testid="dataset-preview"><div class="row"><strong class="grow">{preview.name}</strong><button class="btn ghost icon-btn" title="Close" aria-label="Close preview" data-testid="preview-close" onclick={() => (preview = null)}><Icon name="close" /></button></div>
			{#if preview.report}<PrepareSummary report={preview.report} />{/if}
			{#if preview.errors?.length}<ul class="error small">{#each preview.errors.slice(0, 5) as er}<li>{er}</li>{/each}</ul>{/if}
			<pre class="mono" style="white-space:pre-wrap;word-break:break-word;max-height:300px;overflow:auto">{(preview.sample ?? []).slice(0, 20).map((s) => JSON.stringify(s)).join('\n')}</pre></div>
	{/if}
</div>


<style>
	.panel { display: grid; gap: 18px; }
	.prep { display: grid; gap: 2px; margin-top: 4px; min-width: 120px; }
	.bar { height: 4px; border-radius: 2px; background: var(--bg-sunk); overflow: hidden; }
	.bar i { display: block; height: 100%; background: var(--accent); transition: width 0.3s; }
	ul { margin: 4px 0 0; padding-left: 18px; }
</style>
