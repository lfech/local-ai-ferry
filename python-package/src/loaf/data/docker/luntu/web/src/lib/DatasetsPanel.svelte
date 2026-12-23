<script lang="ts">
	import { onMount } from 'svelte';
	import {
		ACTIVE, api, type Dataset, type DatasetDetail, type Foreign, type Id, type Run, type Source, type Upload
	} from './api';
	import { app, can, Loader, projectName } from './app.svelte';
	import { cancelRun } from './actions';
	import { confirmAction, errorText } from './command.svelte';
	import { bytes, onBehalf, usableFor } from './util';
	import Loading from './Loading.svelte';
	import Modal from './Modal.svelte';
	import DownloadBox from './DownloadBox.svelte';
	import DatasetUpload from './DatasetUpload.svelte';
	import DatasetGeneration from './DatasetGeneration.svelte';
	import PrepareSummary from './PrepareSummary.svelte';
	import Icon from './Icon.svelte';
	import Owner from './Owner.svelte';
	import Offer from './Offer.svelte';

	let { projectId, training, runs, onchanged }: {
		projectId?: Id;
		training?: Foreign; // whose training it is
		runs?: Run[];
		onchanged?: () => Promise<unknown>;
	} = $props();

	let datasets = $state<Dataset[] | null>(null);
	let sources = $state<Source[] | null>(null);
	let target = $state<Record<string, string>>({});
	let preview = $state<{ id: Id; name: string } | null>(null);
	let detail = $state<DatasetDetail | null>(null);
	let previewError = $state('');
	let editing = $state<string | null>(null);
	let renameValue = $state('');
	let busy = $state(false);
	let acting = $state('');
	// What the last action of a row did, shown in that row.
	let note = $state<{ key: string; error?: string; upload?: Upload; run?: Id } | null>(null);

	const loader = new Loader(() => api.datasets().then((d) => (datasets = d)), () => datasets !== null);
	const load = loader.run;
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

	// In a training its own datasets come first; every other valid dataset can be used in it too.
	const list = $derived((datasets ?? []).filter((d) => projectId === undefined || usableFor(d, training)));
	// Files are uploaded, imported and prepared by an account for itself only.
	const others = $derived(!!training?.owner);
	const ownProjects = $derived(app.projects.filter((p) => !p.owner));
	const groups = $derived.by(() => {
		if (projectId === undefined) return [{ title: '', rows: list }];
		const own = list.filter((d) => String(d.project ?? '') === String(projectId));
		return [
			{ title: 'This training', rows: own },
			{ title: 'Other datasets, which this training can use too', rows: list.filter((d) => !own.includes(d)) }
		].filter((g) => g.rows.length);
	});
	const project = (key: string) => projectId ?? (target[key] || undefined);
	const location = (d: Dataset) => (d.importable || d.source === 'sources' ? 'Host folder' : 'Docker volume');
	const types = (s: Source) => Object.entries(s.types).map(([k, v]) => `${k} ${v}`).join(', ');
	const running = (s: Source) => !!s.prepared && ACTIVE.includes(s.prepared.status);
	const removable = (s: Source) => s.storage === 'Docker volume' && can('r.run');

	async function removeSource(s: Source) {
		const ok = await confirmAction({
			title: `Delete the source ${s.name}?`, text: 'The uploaded files are deleted. Datasets imported or prepared from them stay.',
			verb: 'Delete', danger: true, run: () => api.deleteSource(s.name)
		});
		if (ok) await loadSources();
	}

	/** Runs the action of a row; its result or its error shows in that row. */
	async function act(key: string, work: () => Promise<{ upload?: Upload; run?: Id } | void>) {
		acting = key;
		note = null;
		try {
			const done = await work();
			if (done) note = { key, ...done };
		} catch (e) {
			note = { key, error: errorText(e) };
		} finally {
			acting = '';
		}
	}
	const importFile = (d: Dataset) =>
		act(String(d.id), async () => {
			const upload = await api.importDataset(d.id, project(String(d.id)));
			await load(); await notify();
			return { upload };
		});
	const importSource = (s: Source) =>
		act(s.name, async () => {
			const upload = await api.importSource(s.name, project(s.name));
			await Promise.all([load(), loadSources()]); await notify();
			return { upload };
		});
	const prepare = (s: Source) =>
		act(s.name, async () => {
			const run = (await api.prepareSource(s.name, project(s.name))).id;
			await loadSources(); await notify();
			return { run };
		});
	const cancelPrepare = async (s: Source) => {
		if (!s.prepared) return;
		const { run, status, progress } = s.prepared;
		if (!(await cancelRun({ id: run, type: 'prepare', status, progress, repository: s.name }))) return;
		note = null;
		await loadSources(); await notify();
	};

	function startRename(d: Dataset) {
		editing = String(d.id);
		renameValue = d.name;
	}
	async function saveRename(d: Dataset) {
		const name = renameValue.trim();
		if (busy || !name || name === d.name) { editing = null; return; }
		busy = true;
		note = null;
		try {
			await api.renameDataset(d.id, name);
			editing = null;
			await load(); await notify();
		} catch (e) { note = { key: String(d.id), error: errorText(e) }; } finally { busy = false; }
	}
	async function removeDataset(d: Dataset) {
		const ok = await confirmAction({
			title: `Delete dataset ${d.name}?`,
			text: `Its ${d.rows ?? ''} rows are deleted from Luntu. Jobs and checkpoints that used it stay, but a step cannot be repeated without it.${onBehalf(d)}`.replace('  ', ' '),
			verb: 'Delete', danger: true, run: () => api.deleteDataset(d.id)
		});
		if (!ok) return;
		await load(); await notify();
	}
	async function showPreview(d: { id: Id; name: string }) {
		preview = { id: d.id, name: d.name };
		detail = null;
		previewError = '';
		try {
			const answer = await api.dataset(d.id);
			if (preview?.id === d.id) detail = answer;
		} catch (e) {
			if (preview?.id === d.id) previewError = errorText(e);
		}
	}
</script>

{#snippet rowNote(key: string)}
	{#if note?.key === key}
		{#if note.error}<div class="error small" role="alert" data-testid="row-error">{note.error}</div><Offer text={note.error} onchanged={() => (note = null)} />
		{:else if note.run !== undefined}<div class="small" role="status">Preparing. Follow it in <a href="#/jobs/{note.run}">Jobs</a>; the dataset appears here when it is done.</div>
		{:else if note.upload}
			<div class="small" role="status">
				<span class="pill {note.upload.errors.length ? 'invalid' : 'succeeded'}">{note.upload.errors.length ? 'Needs fixes' : 'Imported'}</span>
				{note.upload.rows} rows, format {note.upload.format}
				{#if note.upload.errors.length}<ul class="error">{#each note.upload.errors.slice(0, 5) as er}<li>{er}</li>{/each}</ul>{/if}
			</div>
		{/if}
	{/if}
{/snippet}

<div class="panel">
	{#if others}<p class="muted small" data-testid="data-of-owner">These are the datasets of {training!.owner!.name} and the shared ones. Only {training!.owner!.name} can upload, import or prepare files for this training.</p>
	{:else}
		{#if can('m.download')}<DownloadBox kind="dataset" />{/if}
		<DatasetUpload {projectId} onuploaded={reloadAll} />
	{/if}
	{#if can('r.run') && !training?.read_only}
		<DatasetGeneration datasets={others ? list.filter((d) => d.owner) : list.filter((d) => !d.read_only)} projects={app.projects} {projectId} {runs} onchanged={reloadAll} />
	{/if}

	{#if datasets === null || sources === null}
		<Loading {loader} />
	{:else if !datasets.length && !sources.length}
		<p class="muted">No datasets yet. Upload a JSONL file above{#if app.online}, or download one from Hugging Face{/if}.</p>
	{:else}
		<div data-testid="dataset-sources">
		<div class="card table-card" style="padding:0;overflow-x:auto" data-testid="datasets-table">
			<table class="mid">
				<thead><tr><th>Name</th><th>Training</th><th>Rows</th><th>Format</th><th>Source</th><th></th></tr></thead>
				<tbody>
					{#each groups as g (g.title)}
					{#if g.title}<tr class="group-row" data-testid="dataset-group"><th colspan="6" scope="colgroup">{g.title}</th></tr>{/if}
					{#each g.rows as d (String(d.id))}
						<tr data-testid="dataset-row">
							<td>
								{#if editing === String(d.id)}
									<input bind:value={renameValue} aria-label="Dataset name" data-testid="dataset-rename-input" disabled={busy}
										onkeydown={(e) => { if (e.key === 'Enter') saveRename(d); if (e.key === 'Escape') editing = null; }} />
								{:else}
									{d.name}{#if d.owner}{' '}<Owner item={d} />{/if} {#if d.readonly}<span class="pill">read-only</span>{/if}
									{#if d.status && d.status !== 'ok'}<span class="pill {d.status}" title={d.errors?.[0] ?? ''}>{d.status}</span>{/if}
								{/if}
								{@render rowNote(String(d.id))}
							</td>
							<td>
								{#if projectId !== undefined && d.importable}
									<span class="muted">This one, once imported</span>
								{:else if d.importable && ownProjects.length}
									<select aria-label="Training for {d.name}" bind:value={target[String(d.id)]}>
										<option value="">No training</option>
										{#each ownProjects as p (p.id)}<option value={String(p.id)}>{p.name}</option>{/each}
									</select>
								{:else}
									{d.project ? projectName(d.project) : ''}
								{/if}
							</td>
							<td>{d.rows ?? ''}</td><td>{d.format ?? ''}</td>
							<td class="nowrap"><span class="pill">{location(d)}</span></td>
							<td class="keep"><div class="btns">
								{#if editing === String(d.id)}
									<button class="btn ghost icon-btn" aria-label="Save name" data-testid="dataset-rename-save" disabled={busy} onclick={() => saveRename(d)}><Icon name="check" /></button>
									<button class="btn ghost icon-btn" aria-label="Cancel" data-testid="dataset-rename-cancel" onclick={() => (editing = null)}><Icon name="close" /></button>
								{:else}
									<button class="btn ghost" onclick={() => showPreview(d)}>Preview</button>
									{#if d.importable}
										{#if !others}<button class="btn" disabled={acting !== ''} onclick={() => importFile(d)}>{acting === String(d.id) ? 'Importing...' : 'Import'}</button>{/if}
									{:else if !d.readonly && !d.read_only && can('r.view')}
										<button class="btn ghost icon-btn" title="Rename dataset" aria-label="Rename {d.name}" data-testid="dataset-rename" disabled={busy} onclick={() => startRename(d)}><Icon name="pencil" /></button>
										<button class="btn ghost icon-btn danger" title="Delete dataset" aria-label="Delete {d.name}" data-testid="dataset-delete" disabled={busy} onclick={() => removeDataset(d)}><Icon name="trash" /></button>
									{/if}
								{/if}
							</div></td>
						</tr>
					{/each}
					{/each}
					{#if projectId !== undefined && !others && sources.length}<tr class="group-row"><th colspan="6" scope="colgroup">Files to import or prepare for this training</th></tr>{/if}
					{#each others ? [] : sources as s (s.name)}
						<tr data-testid="source-row">
							<td class="mono">{s.name}<div class="muted small">{s.files}{s.truncated ? '+' : ''} files, {bytes(s.size)}{#if types(s)}: {types(s)}{/if}</div>
								{#if running(s) && s.prepared?.progress !== undefined}
									<div class="prep" data-testid="prepare-progress">
										<div class="bar" role="progressbar" aria-label="Preparing {s.name}" aria-valuenow={Math.round(s.prepared.progress * 100)} aria-valuemin="0" aria-valuemax="100"><i style="width:{Math.round(s.prepared.progress * 100)}%"></i></div>
										{#if s.prepared.phase}<span class="muted small">{s.prepared.phase}{#if s.prepared.failed}{' '}· {s.prepared.failed} failed ({s.prepared.failed_percent ?? 0} % now, {s.prepared.failed_total_percent ?? 0} % total){/if}</span>{/if}
									</div>
								{/if}
								{@render rowNote(s.name)}
							</td>
							<td>
								{#if projectId !== undefined}
									<span class="muted">This one</span>
								{:else if ownProjects.length}
									<select aria-label="Training for {s.name}" bind:value={target[s.name]}>
										<option value="">No training</option>
										{#each ownProjects as p (p.id)}<option value={String(p.id)}>{p.name}</option>{/each}
									</select>
								{/if}
							</td>
							<td class="nowrap">{s.files}{s.truncated ? '+' : ''} files</td><td>{s.mode === 'import' ? 'JSONL' : 'text'}</td>
							<td class="nowrap"><span class="pill">{s.storage ?? 'Host folder'}</span></td>
							<td class="keep"><div class="btns">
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
	{#if preview}
		<Modal label="Preview of {preview.name}" size={860} onclose={() => (preview = null)}>
			<div class="preview" data-testid="dataset-preview">
				<div class="row"><h2 class="grow">{preview.name}</h2><button class="btn ghost icon-btn" title="Close" aria-label="Close preview" data-testid="preview-close" onclick={() => (preview = null)}><Icon name="close" /></button></div>
				{#if previewError}
					<div class="error" role="alert">{previewError}</div>
					<div><button class="btn" onclick={() => preview && showPreview(preview)}>Try again</button></div>
				{:else if !detail}<div class="muted" role="status">Loading...</div>
				{:else}
					<div class="small muted">{detail.rows ?? '?'} rows, format {detail.format ?? 'unknown'}. The first rows:</div>
					{#if detail.report}<PrepareSummary report={detail.report} />{/if}
					{#if detail.errors?.length}<ul class="error small">{#each detail.errors.slice(0, 5) as er}<li>{er}</li>{/each}</ul>{/if}
					<pre class="mono">{(detail.sample ?? []).slice(0, 20).map((s) => JSON.stringify(s)).join('\n')}</pre>
				{/if}
			</div>
		</Modal>
	{/if}
</div>


<style>
	.panel { display: grid; grid-template-columns: minmax(0, 1fr); gap: 18px; }
	.prep { display: grid; gap: 2px; margin-top: 4px; min-width: 120px; }
	.bar { height: 4px; border-radius: 2px; background: var(--bg-sunk); overflow: hidden; }
	.bar i { display: block; height: 100%; background: var(--accent); transition: width 0.3s; }
	table { min-width: 720px; }
	td select { min-width: 150px; }
	.group-row th { color: var(--muted); font-size: 12px; font-weight: 600; background: var(--bg-sunk); }
	.preview { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; padding: 18px 20px 20px; }
	.preview pre { margin: 0; background: var(--bg-sunk); border-radius: 8px; padding: 10px; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 50vh; overflow: auto; }
	ul { margin: 4px 0 0; padding-left: 18px; }
</style>
