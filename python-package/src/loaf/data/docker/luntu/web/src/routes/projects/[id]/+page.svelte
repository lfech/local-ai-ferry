<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api, ACTIVE, STAGES, type Dataset, type DatasetDetail, type Models, type Project, type Recipe, type Run, type Stage, type Upload } from '../../../lib/api';
	import { fail, refreshProjects } from '../../../lib/app.svelte';
	import { evalLabel, num } from '../../../lib/util';
	import Stepper from '../../../lib/Stepper.svelte';
	import TrainStep from '../../../lib/TrainStep.svelte';
	import RunCard from '../../../lib/RunCard.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import HostDatasets from '../../../lib/HostDatasets.svelte';

	const id = $derived(page.params.id as string);

	let project = $state<Project | null>(null);
	let recipes = $state<Recipe[]>([]);
	let models = $state<Models>({ models: [], checkpoints: [] });
	let allDatasets = $state<Dataset[]>([]);
	let view = $state<Stage>('data');
	let drafts = $state<{ key: number; recipe: string }[]>([]);
	let picking = $state(false);
	let key = 0;
	let loadedFor = '';
	let ready = $state(false); // recipes, models and datasets are loaded and the first draft step is decided

	async function load() {
		try {
			const p = await api.project(id);
			if (id !== page.params.id) return;
			const first = loadedFor !== id;
			project = p;
			if (first) {
				loadedFor = id;
				view = p.stage;
				drafts = [];
				picking = false;
				upload = preview = null;
				const [r, m, d] = await Promise.all([api.recipes(), api.models(), api.datasets()]);
				recipes = r;
				models = m;
				allDatasets = d;
				if (!trainRuns.length && r.length) drafts = [{ key: ++key, recipe: (r.find((x) => x.id === 'sft-lora') ?? r[0]).id }];
				ready = true;
			} else if (!p.runs.some((x) => ACTIVE.includes(x.status))) {
				api.models().then((m) => (models = m)).catch(() => {});
			}
		} catch (e) {
			fail(e);
		}
	}

	// Load when the project changes; poll while something is queued or running.
	$effect(() => {
		id;
		project = null;
		ready = false;
		load();
	});
	onMount(() => {
		const t = setInterval(() => {
			if (project?.runs.some((r) => ACTIVE.includes(r.status))) load();
		}, 4000);
		return () => clearInterval(t);
	});

	const trainRuns = $derived((project?.runs ?? []).filter((r) => r.type !== 'download'));
	const recipeOf = (rid: string) => recipes.find((r) => r.id === rid)!;
	const recipeTitle = (r: Run) => recipes.find((x) => x.id === r.recipe)?.title;
	const datasets = $derived.by(() => {
		const mine = project?.datasets ?? [];
		const ids = new Set(mine.map((d) => String(d.id)));
		// Raw host files are imported first (Data step), so only datasets that a worker can read are offered.
		return { mine, other: allDatasets.filter((d) => !ids.has(String(d.id)) && !d.importable) };
	});
	const hostFiles = $derived(allDatasets.filter((d) => d.importable));
	const refreshDatasets = () => Promise.all([load(), api.datasets().then((d) => (allDatasets = d))]).catch(fail);

	// The project's runs come without checkpoints; the model list holds them, oldest first.
	const checkpointsOf = (r: Run) => models.checkpoints.filter((c) => String(c.run_id) === String(r.id));

	// A new step continues from the newest checkpoint of the step before it.
	const lastRun = $derived(trainRuns[trainRuns.length - 1]);
	const defaultModel = $derived(lastRun?.status === 'succeeded' ? (checkpointsOf(lastRun).at(-1)?.path ?? '') : (models.models.find((m) => m.readable)?.path ?? ''));
	const defaultDataset = $derived(lastRun?.dataset ?? String(project?.datasets[0]?.id ?? ''));

	// ---- data ----
	let upload = $state<Upload | null>(null);
	let preview = $state<DatasetDetail | null>(null);
	let upName = $state('');
	let upFile = $state<File | null>(null);
	let uploading = $state(false);
	let upError = $state('');

	async function doUpload(e: SubmitEvent) {
		e.preventDefault();
		if (!upFile) return;
		uploading = true;
		upError = '';
		upload = null;
		try {
			upload = await api.upload(upName.trim() || upFile.name.replace(/\.jsonl?$/, ''), id, upFile);
			upName = '';
			upFile = null;
			await load();
			allDatasets = await api.datasets();
		} catch (x) {
			upError = x instanceof Error ? x.message : String(x);
		} finally {
			uploading = false;
		}
	}
	const show = (d: Dataset) => api.dataset(d.id).then((x) => (preview = x)).catch(fail);

	// ---- evaluate / release ----
	const runIds = $derived(new Set((project?.runs ?? []).map((r) => String(r.id))));
	const checkpoints = $derived(models.checkpoints.filter((c) => runIds.has(String(c.run_id))));
	const releasable = $derived(trainRuns.filter((r) => r.status === 'succeeded' && checkpointsOf(r).length));
	let releaseId = $state('');
	let command = $state('');
	let copied = $state(false);
	$effect(() => {
		if (view !== 'release') return;
		if (!releasable.some((r) => String(r.id) === releaseId)) releaseId = String(releasable.at(-1)?.id ?? '');
	});
	$effect(() => {
		command = '';
		if (view === 'release' && releaseId) api.exportCommand(releaseId).then((c) => (command = c.command)).catch(fail);
	});
	async function copy() {
		await navigator.clipboard?.writeText(command);
		copied = true;
		setTimeout(() => (copied = false), 1500);
	}

	async function remove() {
		if (!project || !confirm(`Delete project "${project.name}"? Its runs and checkpoints stay on disk.`)) return;
		try {
			await api.deleteProject(id);
			await refreshProjects();
			goto('#/', { replaceState: true });
		} catch (e) {
			fail(e);
		}
	}
</script>

<div class="page">
	{#if !project || !ready}
		<div class="muted">Loading...</div>
	{:else}
		<div class="row">
			<div>
				<h1>{project.name}</h1>
				{#if project.description}<div class="muted">{project.description}</div>{/if}
			</div>
			<span class="spacer"></span>
			<button class="btn ghost" onclick={remove}>Delete</button>
		</div>

		<Stepper current={project.stage} {view} onselect={(s) => (view = s)} />
		{#if project.next}<div class="next card"><strong>Next:</strong> {project.next}</div>{/if}

		{#if view === 'data'}
			<section class="stack">
				<h2>Data</h2>
				{#if project.datasets.length}
					<div class="card flush">
						<table>
							<thead><tr><th>Dataset</th><th>Rows</th><th>Format</th><th></th></tr></thead>
							<tbody>
								{#each project.datasets as d (d.id)}
									<tr><td>{d.name}{#if d.status && d.status !== 'ok'} <span class="pill {d.status}" title={d.errors?.[0] ?? ''}>{d.status}</span>{/if}</td><td>{d.rows ?? ''}</td><td>{d.format ?? ''}</td><td><button class="btn ghost" onclick={() => show(d)}>Preview</button></td></tr>
								{/each}
							</tbody>
						</table>
					</div>
				{:else}
					<p class="muted">No dataset yet. Upload an MS-SWIFT JSONL file, or choose a shared one when you add a training step.</p>
				{/if}

				<form class="card up" onsubmit={doUpload}>
					<strong>Upload a JSONL file</strong>
					<div class="row wrap">
						<label class="field grow"><span>Name</span><input bind:value={upName} placeholder="pcb-qa v2" /></label>
						<label class="field grow"><span>File</span><input type="file" accept=".jsonl,.json,application/json" required onchange={(e) => (upFile = e.currentTarget.files?.[0] ?? null)} /></label>
						<button class="btn primary" disabled={!upFile || uploading}>{uploading ? 'Checking...' : 'Upload'}</button>
					</div>
					{#if upError}<div class="error" role="alert">{upError}</div>{/if}
					{#if upload}
						<div role="status">
							<span class="pill {upload.errors.length ? 'failed' : 'succeeded'}">{upload.errors.length ? 'Needs fixes' : 'Valid'}</span>
							{upload.rows} rows, format {upload.format}
						</div>
						{#if upload.errors.length}<ul class="error small">{#each upload.errors.slice(0, 20) as er}<li>{er}</li>{/each}</ul>{/if}
						{#if upload.sample.length}<pre class="sample">{upload.sample.slice(0, 3).map((s) => JSON.stringify(s, null, 1)).join('\n')}</pre>{/if}
					{/if}
				</form>

				<HostDatasets files={hostFiles} projectId={project.id} onimported={refreshDatasets} />

				{#if preview}
					<div class="card">
						<div class="row"><strong>{preview.name}</strong><span class="spacer"></span><button class="btn ghost" aria-label="Close preview" onclick={() => (preview = null)}><Icon name="close" /></button></div>
						<pre class="sample">{(preview.sample ?? []).slice(0, 20).map((s) => JSON.stringify(s)).join('\n')}</pre>
					</div>
				{/if}
			</section>
		{:else if view === 'train'}
			<section class="stack">
				<h2>Train</h2>
				{#each trainRuns as r, i (r.id)}<RunCard run={r} index={i + 1} title={recipeTitle(r)} />{/each}
				{#each drafts as d, i (d.key)}
					{#if recipeOf(d.recipe)}
						<TrainStep index={trainRuns.length + i + 1} projectId={project.id} recipe={recipeOf(d.recipe)} {models} {datasets}
							model={defaultModel} dataset={defaultDataset}
							onstarted={() => { drafts = drafts.filter((x) => x.key !== d.key); load(); }}
							onremove={() => (drafts = drafts.filter((x) => x.key !== d.key))} />
					{/if}
				{/each}
				{#if picking}
					<div class="card pick">
						<div class="muted small">Choose the kind of step</div>
						{#each recipes as r (r.id)}
							<button class="opt" data-testid="recipe-{r.id}" onclick={() => { drafts = [...drafts, { key: ++key, recipe: r.id }]; picking = false; }}>
								<strong>{r.title}</strong><span class="muted small">{r.description ?? ''}</span>
							</button>
						{/each}
					</div>
				{:else}
					<button class="btn add" data-testid="add-step" onclick={() => (picking = true)}><Icon name="plus" /> Add training step</button>
				{/if}
			</section>
		{:else if view === 'evaluate'}
			<section class="stack">
				<h2>Evaluate</h2>
				{#if checkpoints.length}
					<div class="card flush">
						<table>
							<thead><tr><th>Checkpoint</th><th>Step</th><th>Train loss</th><th>Evaluation</th><th></th></tr></thead>
							<tbody>
								{#each checkpoints as c}
									<tr>
										<td class="mono">{c.path}</td><td>{c.step ?? ''}</td><td>{num(c.train_loss ?? undefined)}</td>
										<td>{#if c.eval && Object.keys(c.eval).length}{#each Object.entries(c.eval) as [k, v]}<span class="pill">{evalLabel(k)} {num(v)}</span> {/each}{:else}<span class="muted">not evaluated</span>{/if}</td>
										<td><a href="#/runs/{c.run_id}">Run</a></td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				{:else}
					<p class="muted">No checkpoint yet. Finish a training step first; evaluation scores that MS-SWIFT logs appear here.</p>
				{/if}
			</section>
		{:else}
			<section class="stack">
				<h2>Release</h2>
				{#if !releasable.length}
					<p class="muted">Nothing to release yet: a training step must finish with a checkpoint first.</p>
				{:else}
					{#if releasable.length > 1}
						<label class="field"><span>Training step</span>
							<select bind:value={releaseId}>{#each releasable as r, i}<option value={String(r.id)}>{i + 1}. {r.title ?? recipeTitle(r) ?? r.id}</option>{/each}</select>
						</label>
					{/if}
					<p class="muted">Run this command on the host to turn the newest checkpoint into a chat model:</p>
					<div class="card cmd">
						<code>{command || '...'}</code>
						<button class="btn" disabled={!command} onclick={copy}><Icon name="copy" /> {copied ? 'Copied' : 'Copy'}</button>
					</div>
				{/if}
			</section>
		{/if}
	{/if}
</div>

<style>
	.stack { display: grid; gap: 12px; }
	.next { background: var(--bg-sunk); }
	.flush { padding: 0; overflow-x: auto; }
	.up { display: grid; gap: 10px; }
	.grow { flex: 1; min-width: 160px; }
	.sample { background: var(--bg-sunk); border-radius: 8px; padding: 10px; overflow-x: auto; max-height: 260px; margin: 8px 0 0; white-space: pre-wrap; word-break: break-word; }
	.add { justify-self: start; border-style: dashed; }
	.pick { display: grid; gap: 6px; }
	.opt { display: grid; text-align: left; background: none; border: 1px solid var(--line); border-radius: 8px; padding: 8px 12px; cursor: pointer; }
	.opt:hover { background: var(--bg-hover); }
	.cmd { display: flex; gap: 12px; align-items: center; }
	.cmd code { flex: 1; overflow-x: auto; white-space: nowrap; background: var(--bg-sunk); padding: 8px 10px; border-radius: 8px; }
	ul { margin: 6px 0 0; padding-left: 18px; }
</style>
