<script lang="ts">
	import { onMount } from 'svelte';
	import {
		ACTIVE, api, type Dataset, type DatasetDetail, type Foreign, type Id, type Run, type Source, type Upload
	} from './api';
	import { app, can, Loader, projectName } from './app.svelte';
	import { cancelRun } from './actions';
	import { confirmAction, errorText } from './command.svelte';
	import { bytes, onBehalf, sourceLabel, usableFor } from './util';
	import Loading from './Loading.svelte';
	import Modal from './Modal.svelte';
	import DownloadBox from './DownloadBox.svelte';
	import DatasetUpload from './DatasetUpload.svelte';
	import DatasetGeneration from './DatasetGeneration.svelte';
	import PrepareSummary from './PrepareSummary.svelte';
	import Icon from './Icon.svelte';
	import Owner from './Owner.svelte';
	import Offer from './Offer.svelte';
	import { List } from './list.svelte';
	import ListSearch from './ListSearch.svelte';
	import Pager from './Pager.svelte';
	import Section from './Section.svelte';
	import { Sort } from './sort.svelte';
	import SortHead from './SortHead.svelte';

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

	const list = $derived((datasets ?? []).filter((d) => projectId === undefined || usableFor(d, training)));
	// Files are uploaded, imported and prepared by an account for itself only.
	const others = $derived(!!training?.owner);
	const ownProjects = $derived(app.projects.filter((p) => !p.owner));
	const newestFirst = $derived([...ownProjects].sort((a, b) => (b.created ?? '').localeCompare(a.created ?? '')));

	// Ways to add data: one is shown at a time. All stay, so that a started download or generation keeps its state.
	type Way = 'upload' | 'download' | 'generate';
	const ways = $derived([
		...(others ? [] : can('r.run') ? [{ id: 'upload' as Way, text: 'Upload' }] : []),
		...(others || !can('m.download') ? [] : [{ id: 'download' as Way, text: 'Hugging Face' }]),
		...(can('r.run') && !training?.read_only ? [{ id: 'generate' as Way, text: 'Generate with a model' }] : [])
	]);
	let wanted = $state<Way>('upload');
	const way = $derived(ways.some((w) => w.id === wanted) ? wanted : ways[0]?.id);
	function arrow(e: KeyboardEvent) {
		const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
		if (!step) return;
		wanted = ways[(ways.findIndex((w) => w.id === way) + step + ways.length) % ways.length].id;
		(e.currentTarget as HTMLElement).querySelector<HTMLElement>(`[data-way=${wanted}]`)?.focus();
	}

	// Files are no datasets yet: they wait above the datasets, which come last. In a training its own datasets come first;
	// every other valid dataset can be used in it too.
	const files = $derived<({ key: string; file: Dataset; folder?: undefined } | { key: string; folder: Source; file?: undefined })[]>(others ? [] : [
		...(sources ?? []).map((folder) => ({ key: folder.name, folder })),
		...list.filter((d) => d.importable).map((file) => ({ key: String(file.id), file }))
	]);
	const fileList = new List(() => files, (f) => (f.folder ? `${f.folder.name} ${types(f.folder)}` : f.file.name), 8);
	const ready = $derived(list.filter((d) => !d.importable));
	const mine = $derived(projectId === undefined ? ready : ready.filter((d) => String(d.project ?? '') === String(projectId)));
	type Key = '' | 'name' | 'project' | 'rows' | 'format' | 'source';
	const sort = new Sort<Key>('', { rows: -1 });
	const cell = (d: Dataset, key: Key) => (key === 'project' ? (d.project ? projectName(d.project) : null) : key === 'source' ? `${location(d)} ${sourceLabel(d.source)}` : key ? d[key] : null);
	const text = (d: Dataset) => `${d.name} ${d.format ?? ''} ${location(d)} ${sourceLabel(d.source)} ${d.project ? projectName(d.project) : ''} ${d.owner?.name ?? ''} ${d.status ?? ''}`;
	const mineList = new List(() => sort.rows(mine, cell, (d) => d.name), text);
	const otherList = new List(() => sort.rows(ready.filter((d) => !mine.includes(d)), cell, (d) => d.name), text);
	const project = (key: string) => projectId ?? (target[key] || undefined);
	const types = (s: Source) => Object.entries(s.types).map(([k, v]) => `${k} ${v}`).join(', ');
	const running = (s: Source) => !!s.prepared && ACTIVE.includes(s.prepared.status);
	const location = (d: Dataset) => (d.source === 'sources' ? 'Host folder' : 'Docker volume');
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
			text: `${d.rows ? `Its ${d.rows} rows are deleted.` : 'Its rows are deleted.'} Jobs and checkpoints that used it stay, but a step cannot be repeated without it.`,
			points: d.owner ? [onBehalf(d).trim()] : [],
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

{#snippet choice(key: string, name: string)}
	<select aria-label="Training for {name}" bind:value={target[key]}>
		<option value="">No training</option>
		{#each newestFirst as p (p.id)}<option value={String(p.id)}>{p.name}</option>{/each}
	</select>
{/snippet}

{#snippet table(rows: Dataset[], testid: string)}
	<div class="card flush" data-testid={testid}>
		<table class="mid">
			<thead><tr><SortHead {sort} key="name" label="Name" />{#if testid !== 'datasets-table' || projectId === undefined}<SortHead {sort} key="project" label="Training" />{/if}
				<SortHead {sort} key="rows" label="Rows" /><SortHead {sort} key="format" label="Format" /><SortHead {sort} key="source" label="Source" /><th></th></tr></thead>
			<tbody>
				{#each rows as d (String(d.id))}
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
						{#if testid !== 'datasets-table' || projectId === undefined}<td>
							{d.project ? projectName(d.project) : ''}
						</td>{/if}
						<td>{d.rows ?? ''}</td><td>{d.format ?? ''}</td>
						<td class="nowrap"><span class="pill">{location(d)}</span>{#if d.source !== 'sources'}{' '}<span class="muted small">{sourceLabel(d.source)}</span>{/if}</td>
						<td class="keep"><div class="btns">
							{#if editing === String(d.id)}
								<button class="btn ghost icon-btn" aria-label="Save name" data-testid="dataset-rename-save" disabled={busy} onclick={() => saveRename(d)}><Icon name="check" /></button>
								<button class="btn ghost icon-btn" aria-label="Cancel" data-testid="dataset-rename-cancel" onclick={() => (editing = null)}><Icon name="close" /></button>
							{:else}
								<button class="btn ghost" onclick={() => showPreview(d)}>Preview</button>
								{#if !d.readonly && !d.read_only && can('r.view')}
									<button class="btn ghost icon-btn" title="Rename dataset" aria-label="Rename {d.name}" data-testid="dataset-rename" disabled={busy} onclick={() => startRename(d)}><Icon name="pencil" /></button>
									<button class="btn ghost icon-btn danger" title="Delete dataset" aria-label="Delete {d.name}" data-testid="dataset-delete" disabled={busy} onclick={() => removeDataset(d)}><Icon name="trash" /></button>
								{/if}
							{/if}
						</div></td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
{/snippet}

<div class="panel">
	{#if others}<p class="muted small" data-testid="data-of-owner">These are the datasets of {training!.owner!.name} and the shared ones. Only {training!.owner!.name} can upload, import or prepare files for this training.</p>{/if}
	{#if ways.length}
		<Section title="Add data" topic="datasets.add" testid="datasets-add">
			{#if ways.length > 1}
				<div class="seg tabs" role="tablist" aria-label="Ways to add data" tabindex="-1" onkeydown={arrow}>
					{#each ways as w (w.id)}
						<button type="button" role="tab" id="way-{w.id}" class:on={way === w.id} aria-selected={way === w.id} aria-controls="add-{w.id}" tabindex={way === w.id ? 0 : -1}
							data-way={w.id} data-testid="add-{w.id}" data-help="datasets.{w.id}" onclick={() => (wanted = w.id)}>{w.text}</button>
					{/each}
				</div>
			{/if}
			{#each ways as w (w.id)}
				<div role="tabpanel" id="add-{w.id}" aria-labelledby="way-{w.id}" hidden={way !== w.id} data-help="datasets.{w.id}">
					{#if w.id === 'upload'}<DatasetUpload {projectId} onuploaded={reloadAll} />
					{:else if w.id === 'download'}<DownloadBox kind="dataset" />
					{:else}<DatasetGeneration datasets={others ? list.filter((d) => d.owner) : list.filter((d) => !d.read_only)} projects={app.projects} {projectId} {runs} onchanged={reloadAll} />{/if}
				</div>
			{/each}
		</Section>
	{/if}
	{#if datasets === null || sources === null}
		<Loading {loader} />
	{:else}
		<div class="panel" data-testid="dataset-sources">
		{#if files.length}
			<Section title="Files to import or prepare" count={files.length} topic="datasets.sources" fold="dataset-files" testid="dataset-files"
				note={projectId === undefined ? 'Not a dataset yet. Import joins JSONL files, Prepare turns documents and code into text.' : 'Not a dataset yet. What you import or prepare here belongs to this training.'}>
				<ListSearch list={fileList} noun="files" />
				<div class="card flush" data-testid="files-table">
					<table class="mid">
						<thead><tr><th>Name</th>{#if projectId === undefined}<th>Training</th>{/if}<th>Format</th><th>Source</th><th></th></tr></thead>
						<tbody>
							{#each fileList.shown as f (f.key)}
							{#if f.file}
								{@const d = f.file}
							<tr data-testid="file-row">
								<td><span class="mono">{d.name}</span><div class="muted small">{d.rows != null ? `${d.rows} rows` : '1 file'}</div>{@render rowNote(f.key)}</td>
								{#if projectId === undefined}<td>{#if ownProjects.length}{@render choice(f.key, d.name)}{/if}</td>{/if}
								<td>{d.format ?? 'JSONL'}</td>
								<td class="nowrap"><span class="pill">Host folder</span></td>
								<td class="keep"><div class="btns">
									<button class="btn ghost" onclick={() => showPreview(d)}>Preview</button>
									<button class="btn" disabled={acting !== ''} onclick={() => importFile(d)}>{acting === f.key ? 'Importing...' : 'Import'}</button>
								</div></td>
							</tr>
							{:else}
								{@const s = f.folder}
							<tr data-testid="source-row">
								<td><span class="mono">{s.name}</span><div class="muted small">{s.files}{s.truncated ? '+' : ''} files, {bytes(s.size)}{#if types(s)}: {types(s)}{/if}</div>
									{#if running(s) && s.prepared?.progress !== undefined}
										<div class="prep" data-testid="prepare-progress">
											<div class="bar" role="progressbar" aria-label="Preparing {s.name}" aria-valuenow={Math.round(s.prepared.progress * 100)} aria-valuemin="0" aria-valuemax="100"><i style="width:{Math.round(s.prepared.progress * 100)}%"></i></div>
											{#if s.prepared.phase}<span class="muted small">{s.prepared.phase}{#if s.prepared.failed}{' '}· {s.prepared.failed} failed ({s.prepared.failed_percent ?? 0} % now, {s.prepared.failed_total_percent ?? 0} % total){/if}</span>{/if}
										</div>
									{/if}
									{@render rowNote(s.name)}
								</td>
								{#if projectId === undefined}<td>{#if ownProjects.length}{@render choice(s.name, s.name)}{/if}</td>{/if}
								<td>{s.mode === 'import' ? 'JSONL' : 'text'}</td>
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
							{/if}
							{/each}
						</tbody>
					</table>
				</div>
				<Pager list={fileList} noun="files" />
			</Section>
		{/if}
		{#if mine.length || projectId !== undefined || !files.length}
			<Section title={projectId === undefined ? 'Datasets' : 'Datasets of this training'} count={mine.length} topic="datasets.list" testid="dataset-group">
				{#if mine.length}
					<ListSearch list={mineList} noun="datasets" testid="datasets-search" />
					{@render table(mineList.shown, 'datasets-table')}
					<Pager list={mineList} noun="datasets" testid="datasets-pages" />
				{:else}
					<p class="muted">{projectId === undefined || !ready.length ? 'No datasets yet.' : 'None of its own yet.'} {#if ways.length}Upload a JSONL file above{#if ways.some((w) => w.id === 'download') && app.online}, or download one from Hugging Face{/if}{#if ready.length}. A training step can also use every dataset below{/if}.{/if}</p>
				{/if}
			</Section>
		{/if}
		{#if otherList.total}
			<Section title="Other datasets, which this training can use too" count={otherList.total} topic="datasets.list" fold="datasets-other" folded={otherList.total > 10 && mine.length > 0} testid="dataset-group">
				<ListSearch list={otherList} noun="datasets" />
				{@render table(otherList.shown, 'datasets-other')}
				<Pager list={otherList} noun="datasets" />
			</Section>
		{/if}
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
	.tabs { justify-self: start; max-width: 100%; }
	.tabs button { white-space: nowrap; }
	p { margin: 0; }
	.preview { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; padding: 18px 20px 20px; }
	.preview pre { margin: 0; background: var(--bg-sunk); border-radius: 8px; padding: 10px; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 50vh; overflow: auto; }
	ul { margin: 4px 0 0; padding-left: 18px; }
</style>
