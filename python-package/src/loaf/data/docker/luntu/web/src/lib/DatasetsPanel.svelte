<script lang="ts">
	import { onMount } from 'svelte';
	import {
		ACTIVE, api, type Dataset, type DatasetDetail, type Foreign, type Id, type Run, type Source, type Upload
	} from './api';
	import { app, can, commandStarted, Loader, projectName, reloadOnCommand } from './app.svelte';
	import { cancelRun } from './actions';
	import { confirmAction, errorText } from './command.svelte';
	import { entriesOf, formatsOfItems, found, isCollection, rowsOf, shortNames, type Entry } from './collections';
	import { bytes, isTraining, onBehalf, runTitle, sourceLabel, usableFor } from './util';
	import Loading from './Loading.svelte';
	import Skeleton from './Skeleton.svelte';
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
	let collectionValue = $state('');
	let open = $state<string[]>([]); // unfolded collections
	let whole = $state<string[]>([]); // collections that show all their datasets
	const flip = (list: string[], key: string) => (list.includes(key) ? list.filter((x) => x !== key) : [...list, key]);
	const FEW = 20;
	let busy = $state(false);
	let acting = $state('');
	// What the last action of a row did, shown in that row.
	let note = $state<{ key: string; error?: string; upload?: Upload; run?: Id } | null>(null);

	const loader = new Loader(() => api.datasets().then((d) => (datasets = d)), () => datasets !== null);
	const load = loader.run;
	const loadSources = () => api.sources().then((s) => (sources = s)).catch(() => (sources = []));
	const notify = async () => { if (onchanged) await onchanged(); };
	const reloadAll = async () => { await Promise.all([load(), loadSources()]); await notify(); };
	// Also after a command of the guard ends, such as the delete of a download.
	reloadOnCommand(load);
	onMount(() => {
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
	const projectsOf = (items: Dataset[]) => [...new Set(items.filter((d) => d.project).map((d) => projectName(d.project!)))];
	const cell = (e: Entry, key: Key) => (key === 'project' ? projectsOf(e.items)[0] ?? null : key === 'source' ? `${location(e.items[0])} ${sourceLabel(e.items[0].source)}`
		: key === 'rows' ? rowsOf(e.items) : key === 'format' ? formatsOfItems(e.items) || null : key ? e.name : null);
	const collections = $derived([...new Set((datasets ?? []).filter((d) => d.source !== 'downloads' && d.collection).map((d) => d.collection!))].sort());
	const text = (d: Dataset) => `${d.name} ${d.format ?? ''} ${location(d)} ${sourceLabel(d.source)} ${d.project ? projectName(d.project) : ''} ${d.owner?.name ?? ''} ${d.status ?? ''}`;
	const elsewhere = $derived(ready.filter((d) => !mine.includes(d)));
	// A collection of many datasets is one line; the search looks at each of them.
	const listOf = (items: () => Dataset[]) => new List(() => sort.rows(entriesOf(items()), cell, (e) => e.name), (e) => `${e.name} ${e.items.map(text).join(' ')}`);
	const mineList = listOf(() => mine);
	const otherList = listOf(() => elsewhere);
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
		collectionValue = d.collection ?? '';
	}
	async function saveRename(d: Dataset) {
		const name = renameValue.trim();
		const collection = collectionValue.trim();
		const moved = collection !== (d.collection ?? '');
		if (busy || !name || (name === d.name && !moved)) { editing = null; return; }
		busy = true;
		note = null;
		try {
			if (name !== d.name) await api.renameDataset(d.id, name);
			if (moved) await api.collectDatasets([d.id], collection || null);
			editing = null;
			await load(); await notify();
		} catch (e) { note = { key: String(d.id), error: errorText(e) }; } finally { busy = false; }
	}
	/** The own collection of a line, whose datasets this account may change. */
	const changeable = (e: Entry) => e.items.every((d) => !d.readonly && !d.read_only) && can('r.view');
	async function saveCollection(e: Entry) {
		const name = renameValue.trim();
		if (busy || name === e.name) { editing = null; return; }
		busy = true;
		note = null;
		try {
			// Its datasets of other trainings are renamed with it: it stays one collection.
			const all = (datasets ?? []).filter((d) => !d.readonly && d.collection === e.name && (d.owner?.id ?? '') === (e.items[0].owner?.id ?? ''));
			await api.collectDatasets(all.map((d) => d.id), name || null);
			editing = null;
			await load(); await notify();
		} catch (x) { note = { key: e.key, error: errorText(x) }; } finally { busy = false; }
	}
	async function removeCollection(e: Entry) {
		if (e.items[0].source === 'downloads') return removeDownload(e.items[0]);
		const ok = await confirmAction({
			title: `Delete the ${e.items.length} datasets of ${e.name}?`,
			text: 'Their rows are deleted. Jobs and checkpoints that used them stay, but a step cannot be repeated without them.',
			points: [...(e.items[0].owner ? [onBehalf(e.items[0]).trim()] : []), ...e.items.slice(0, 8).map((d) => d.name), ...(e.items.length > 8 ? [`and ${e.items.length - 8} more`] : [])],
			verb: 'Delete', danger: true, run: async () => { for (const d of e.items) await api.deleteDataset(d.id); }
		});
		// Also after an error: some of them may be gone.
		await load(); await notify();
		if (ok) open = open.filter((x) => x !== e.key);
	}
	// The raw files of the host folder are the owner's own files, which Luntu mounts read-only (RUI-5).
	const HOST_READ_ONLY = 'Read-only: a file of the host folder for dataset sources, which Luntu mounts read-only. Change or delete it on the host; Import copies it into a dataset of your own.';
	// A Hugging Face download is deleted as a whole, for every account: whoever may delete models may delete it (CTL-10).
	const deletable = (d: Dataset) => (d.source === 'downloads' && !!d.folder ? can('m.edit') : !d.readonly && !d.read_only && can('r.view'));
	async function removeDownload(d: Dataset) {
		const parts = (datasets ?? []).filter((x) => x.source === 'downloads' && x.folder === d.folder);
		const ok = await confirmAction({
			title: `Delete the download ${d.folder}?`,
			text: `The whole download is deleted from the research datasets volume, for every account${parts.length > 1 ? `, with its ${parts.length} dataset files` : ''}. Jobs and checkpoints that used it stay; download it again to repeat them. Activity lists the delete.`,
			points: parts.length > 1 ? parts.slice(0, 8).map((x) => x.name) : [],
			verb: 'Delete', danger: true, run: async () => commandStarted(await api.deleteDownload(d.id))
		});
		if (ok) await notify();
	}
	async function removeDataset(d: Dataset) {
		if (d.source === 'downloads' && d.folder) return removeDownload(d);
		const ok = await confirmAction({
			title: `Delete dataset ${d.name}?`,
			text: `${d.rows ? `Its ${d.rows} rows are deleted.` : 'Its rows are deleted.'} Jobs and checkpoints that used it stay, but a step cannot be repeated without it.`,
			points: d.owner ? [onBehalf(d).trim()] : [],
			verb: 'Delete', danger: true, run: () => api.deleteDataset(d.id)
		});
		if (!ok) return;
		await load(); await notify();
	}
	// Where a dataset is used, read when its preview opens.
	let uses = $state<{ steps: Run[]; evaluations: number; reference: Run[] } | null>(null);
	async function loadUses(id: Id) {
		uses = null;
		const [all, evals] = await Promise.all([api.runs(), api.evaluations()]).catch(() => [[], []] as [Run[], []]);
		if (preview?.id !== id) return;
		const has = (ids: unknown) => Array.isArray(ids) && ids.map(String).includes(String(id));
		uses = { steps: all.filter((r) => isTraining(r) && has(r.datasets?.map((x) => x.id))).sort((a, b) => (b.created ?? '').localeCompare(a.created ?? '')),
			evaluations: evals.filter((r) => String(r.arguments?.dataset_id ?? '') === String(id) || has(r.arguments?.dataset_ids)).length,
			// Steps that measured forgetting on it, as their Lotse reference text.
			reference: all.filter((r) => isTraining(r) && String(r.lotse?.reference ?? '') === String(id)).sort((a, b) => (b.created ?? '').localeCompare(a.created ?? '')) };
	}
	async function showPreview(d: { id: Id; name: string }) {
		preview = { id: d.id, name: d.name };
		detail = null;
		void loadUses(d.id);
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

{#snippet row(d: Dataset, name: string, testid: string, inside = false)}
	<tr data-testid="dataset-row" class:inside>
		<td>
			{#if editing === String(d.id)}
				<div class="edit">
					<input bind:value={renameValue} aria-label="Dataset name" data-testid="dataset-rename-input" disabled={busy}
						onkeydown={(e) => { if (e.key === 'Enter') saveRename(d); if (e.key === 'Escape') editing = null; }} />
					<input bind:value={collectionValue} aria-label="Collection" placeholder="Collection (optional)" list="collections" maxlength="80" data-testid="dataset-collection-input" disabled={busy}
						onkeydown={(e) => { if (e.key === 'Enter') saveRename(d); if (e.key === 'Escape') editing = null; }} />
				</div>
			{:else}
				<span title={d.name}>{name}</span>{#if d.owner && !inside}{' '}<Owner item={d} />{/if} {#if d.readonly && d.source !== 'downloads'}<span class="pill" title={d.source === 'sources' ? HOST_READ_ONLY : 'Read-only: shared with every account.'}>read-only</span>{/if}
				{#if d.status && d.status !== 'ok'}<span class="pill {d.status}" title={d.errors?.[0] ?? ''}>{d.status}</span>{/if}
			{/if}
			{@render rowNote(String(d.id))}
		</td>
		{#if testid !== 'datasets-table' || projectId === undefined}<td>
			{d.project ? projectName(d.project) : ''}
		</td>{/if}
		<td>{d.rows ?? ''}</td><td>{d.format ?? ''}</td>
		<td class="nowrap">{#if !inside}<span class="pill">{location(d)}</span>{#if d.source !== 'sources'}{' '}<span class="muted small">{sourceLabel(d.source)}</span>{/if}{/if}</td>
		<td class="keep"><div class="btns">
			{#if editing === String(d.id)}
				<button class="btn ghost icon-btn" aria-label="Save name" data-testid="dataset-rename-save" disabled={busy} onclick={() => saveRename(d)}><Icon name="check" /></button>
				<button class="btn ghost icon-btn" aria-label="Cancel" data-testid="dataset-rename-cancel" onclick={() => (editing = null)}><Icon name="close" /></button>
			{:else}
				<button class="btn ghost" onclick={() => showPreview(d)}>Preview</button>
				{#if !d.readonly && !d.read_only && can('r.view')}
					<button class="btn ghost icon-btn" title="Rename or put into a collection" aria-label="Rename {d.name}" data-testid="dataset-rename" disabled={busy} onclick={() => startRename(d)}><Icon name="pencil" /></button>
				{/if}
				{#if deletable(d) && !(inside && d.source === 'downloads')}
					<button class="btn ghost icon-btn danger" title={d.source === 'downloads' ? `Delete the download ${d.folder} for every account` : 'Delete dataset'}
						aria-label="Delete {d.name}" data-testid="dataset-delete" disabled={busy} onclick={() => removeDataset(d)}><Icon name="trash" /></button>
				{/if}
			{/if}
		</div></td>
	</tr>
{/snippet}

{#snippet table(list: List<Entry>, testid: string)}
	<div class="card flush" data-testid={testid}>
		<table class="mid">
			<thead><tr><SortHead {sort} key="name" label="Name" />{#if testid !== 'datasets-table' || projectId === undefined}<SortHead {sort} key="project" label="Training" />{/if}
				<SortHead {sort} key="rows" label="Rows" /><SortHead {sort} key="format" label="Format" /><SortHead {sort} key="source" label="Source" /><th></th></tr></thead>
			<tbody>
				{#each list.shown as e (e.key)}
					{#if !isCollection(e)}{@render row(e.items[0], e.items[0].name, testid)}
					{:else}
						{@const d = e.items[0]}
						{@const items = found(e, list.query, text)}
						{@const shown = open.includes(e.key) !== (!!list.query && items.length < e.items.length)}
						{@const names = shortNames(e.items.map((x) => x.name))}
						{@const bad = e.items.filter((x) => x.status && x.status !== 'ok').length}
						{@const all = whole.includes(e.key)}
						{@const trainings = projectsOf(e.items)}
						<tr data-testid="dataset-collection">
							<td>
								{#if editing === e.key}
									<input bind:value={renameValue} aria-label="Collection name" data-testid="collection-rename-input" maxlength="80" disabled={busy}
										onkeydown={(k) => { if (k.key === 'Enter') saveCollection(e); if (k.key === 'Escape') editing = null; }} />
								{:else}
									<button class="fold" type="button" aria-expanded={shown} data-testid="collection-toggle" onclick={() => (open = flip(open, e.key))}>
										<span class="chev" class:open={shown}><Icon name="chevron" size={14} /></span><span>{e.name}</span></button>
									<span class="small muted nowrap">{e.items.length} datasets</span>{#if d.owner}{' '}<Owner item={d} />{/if}
									{#if bad}<span class="pill invalid">{bad} not usable</span>{/if}
								{/if}
								{@render rowNote(e.key)}
							</td>
							{#if testid !== 'datasets-table' || projectId === undefined}<td>{trainings.length > 1 ? `${trainings.length} trainings` : trainings[0] ?? ''}</td>{/if}
							<td>{rowsOf(e.items) ?? ''}</td><td>{formatsOfItems(e.items)}</td>
							<td class="nowrap"><span class="pill">{location(d)}</span>{' '}<span class="muted small">{sourceLabel(d.source)}</span></td>
							<td class="keep"><div class="btns">
								{#if editing === e.key}
									<button class="btn ghost icon-btn" aria-label="Save name" data-testid="collection-rename-save" disabled={busy} onclick={() => saveCollection(e)}><Icon name="check" /></button>
									<button class="btn ghost icon-btn" aria-label="Cancel" onclick={() => (editing = null)}><Icon name="close" /></button>
								{:else}
									{#if changeable(e)}<button class="btn ghost icon-btn" title="Rename the collection; without a name it is dissolved" aria-label="Rename {e.name}" data-testid="collection-rename" disabled={busy} onclick={() => { editing = e.key; renameValue = e.name; }}><Icon name="pencil" /></button>{/if}
									{#if e.items.every(deletable)}<button class="btn ghost icon-btn danger" title={d.source === 'downloads' ? `Delete the download ${d.folder} for every account` : 'Delete all datasets of the collection'}
										aria-label="Delete {e.name}" data-testid="collection-delete" disabled={busy} onclick={() => removeCollection(e)}><Icon name="trash" /></button>{/if}
								{/if}
							</div></td>
						</tr>
						{#if shown}
							{#each all ? items : items.slice(0, FEW) as x (String(x.id))}{@render row(x, names.get(x.name) ?? x.name, testid, true)}{/each}
							{#if items.length > FEW}<tr class="inside"><td colspan="6"><button class="link small" type="button" aria-expanded={all} onclick={() => (whole = flip(whole, e.key))}>{all ? `Show the first ${FEW} only` : `Show all ${items.length}`}</button></td></tr>{/if}
						{/if}
					{/if}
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
		<Loading {loader} skeleton={{ kind: 'table', head: ['Name', 'Rows', 'Format', 'Source', ''], cols: [200, 40, 70, 120, 90], rows: 4 }} />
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
								<td class="nowrap"><span class="pill" title={HOST_READ_ONLY} data-testid="host-read-only">Host folder</span></td>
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
								<td class="nowrap"><span class="pill" title={(s.storage ?? 'Host folder') === 'Host folder' ? 'Read-only: a folder of the host folder for dataset sources, which Luntu mounts read-only. Change or delete it on the host.' : undefined}>{s.storage ?? 'Host folder'}</span></td>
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
					<ListSearch list={mineList} noun="datasets and collections" testid="datasets-search" />
					{@render table(mineList, 'datasets-table')}
					<Pager list={mineList} noun="entries" testid="datasets-pages" />
				{:else}
					<p class="muted">{projectId === undefined || !ready.length ? 'No datasets yet.' : 'None of its own yet.'} {#if ways.length}Upload a JSONL file above{#if ways.some((w) => w.id === 'download') && app.online}, or download one from Hugging Face{/if}{#if ready.length}. A training step can also use every dataset below{/if}.{/if}</p>
				{/if}
			</Section>
		{/if}
		{#if otherList.total}
			<Section title="Other datasets, which this training can use too" count={elsewhere.length} topic="datasets.list" fold="datasets-other" folded={otherList.total > 10 && mine.length > 0} testid="dataset-group">
				<ListSearch list={otherList} noun="datasets and collections" />
				{@render table(otherList, 'datasets-other')}
				<Pager list={otherList} noun="entries" />
			</Section>
		{/if}
		</div>
	{/if}
	<datalist id="collections">{#each collections as c}<option value={c}></option>{/each}</datalist>
	{#if preview}
		<Modal label="Preview of {preview.name}" size={860} onclose={() => (preview = null)}>
			<div class="preview" data-testid="dataset-preview">
				<div class="row"><h2 class="grow">{preview.name}</h2><button class="btn ghost icon-btn" title="Close" aria-label="Close preview" data-testid="preview-close" onclick={() => (preview = null)}><Icon name="close" /></button></div>
				{#if previewError}
					<div class="error" role="alert">{previewError}</div>
					<div><button class="btn" onclick={() => preview && showPreview(preview)}>Try again</button></div>
				{:else if !detail}<Skeleton kind="lines" rows={6} testid="preview-skeleton" />
				{:else}
					{#if uses}<div class="small" data-testid="dataset-uses">{#if !uses.steps.length && !uses.evaluations}<span class="muted">Not used by a training step or an evaluation yet.</span>{:else}Used by {uses.steps.length} training step{uses.steps.length === 1 ? '' : 's'} and {uses.evaluations} evaluation{uses.evaluations === 1 ? '' : 's'}{#each uses.steps.slice(0, 3) as r, i (r.id)}{i ? ', ' : ': '}<a href="#/jobs/{r.id}">{r.project != null ? `${projectName(r.project)} · ` : ''}{runTitle(r)}</a>{/each}{uses.steps.length > 3 ? ' and others' : ''}.{/if}{#if uses.reference.length}<span data-testid="dataset-uses-reference"> Reference text of {uses.reference.length} step{uses.reference.length === 1 ? '' : 's'} with Lotse{#each uses.reference.slice(0, 3) as r, i (r.id)}{i ? ', ' : ': '}<a href="#/jobs/{r.id}">{r.project != null ? `${projectName(r.project)} · ` : ''}{runTitle(r)}</a>{/each}{uses.reference.length > 3 ? ' and others' : ''}.</span>{/if}</div>{/if}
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
	.edit { display: grid; gap: 4px; }
	.inside > td:first-child { padding-left: 34px; }
	.fold { display: inline-flex; align-items: center; gap: 6px; border: 0; background: none; padding: 0; font: inherit; color: inherit; text-align: left; cursor: pointer; overflow-wrap: anywhere; }
	.fold:hover { color: var(--accent); }
	.chev { display: flex; flex: none; color: var(--muted); transition: transform 0.15s; }
	.chev.open { transform: rotate(90deg); }
	@media (prefers-reduced-motion: reduce) { .chev { transition: none; } }
	.tabs { justify-self: start; max-width: 100%; }
	.tabs button { white-space: nowrap; }
	p { margin: 0; }
	.preview { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; padding: 18px 20px 20px; }
	.preview pre { margin: 0; background: var(--bg-sunk); border-radius: 8px; padding: 10px; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 50vh; overflow: auto; }
	ul { margin: 4px 0 0; padding-left: 18px; }
</style>
