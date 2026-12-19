<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api, ACTIVE, STAGES, type Checkpoint, type Dataset, type DatasetDetail, type ExportCheck, type ExportInfo, type Models, type Project, type Recipe, type Run, type Stage, type Upload } from '../../../lib/api';
	import { can, fail, refreshProjects } from '../../../lib/app.svelte';
	import { evalLabel, num } from '../../../lib/util';
	import { Reorder } from '../../../lib/reorder.svelte';
	import Stepper from '../../../lib/Stepper.svelte';
	import TrainStep from '../../../lib/TrainStep.svelte';
	import RunCard from '../../../lib/RunCard.svelte';
	import RunDetail from '../../../lib/RunDetail.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import DatasetSources from '../../../lib/DatasetSources.svelte';
	import DatasetGeneration from '../../../lib/DatasetGeneration.svelte';
	import PrepareSummary from '../../../lib/PrepareSummary.svelte';

	const id = $derived(page.params.id as string);

	let project = $state<Project | null>(null);
	let recipes = $state<Recipe[]>([]);
	let models = $state<Models>({ models: [], checkpoints: [], ollama: [] });
	let allDatasets = $state<Dataset[]>([]);
	let view = $state<Stage>('data');
	let selectedRun = $state<string | null>(null);
	function selectStage(stage: Stage) {
		view = stage;
		try { localStorage.setItem(`luntu-stage-${id}`, stage); } catch { /* private mode */ }
	}
	let drafts = $state<{ key: number; recipe: string }[]>([]);
	let picking = $state(false);
	let editingKey = $state<number | null>(null);
	const order = new Reorder((from, to) => {
		const next = [...drafts];
		next.splice(to, 0, ...next.splice(from, 1));
		drafts = next;
	});
	onDestroy(() => order.destroy());
	let key = 0;
	let loadedFor = '';
	let ready = $state(false); // recipes, models and datasets are loaded
	let titleValue = $state('');
	let savingTitle = $state(false);
	let deletingCheckpoint = $state<string | null>(null);

	$effect(() => {
		if (project) titleValue = project.name;
	});
	async function saveTitle() {
		if (!project) return;
		const name = titleValue.trim();
		if (!name || name === project.name) {
			titleValue = project.name;
			return;
		}
		savingTitle = true;
		try {
			project = await api.renameProject(project.id, name);
			titleValue = project.name;
			await refreshProjects();
		} catch (e) {
			titleValue = project.name;
			fail(e);
		} finally {
			savingTitle = false;
		}
	}

	async function load() {
		try {
			const p = await api.project(id);
			if (id !== page.params.id) return;
			const first = loadedFor !== id;
			project = p;
			if (first) {
				loadedFor = id;
				let saved: string | null = null;
				try { saved = localStorage.getItem(`luntu-stage-${id}`); } catch { /* private mode */ }
				view = saved && (STAGES as string[]).includes(saved) ? saved as Stage : p.stage;
				selectedRun = null;
				drafts = [];
				editingKey = null;
				upload = preview = null;
				const [r, m, d] = await Promise.all([api.recipes(), api.models(), api.datasets()]);
				recipes = r;
				models = m;
				allDatasets = d;
				picking = !trainRuns.length && r.length > 0;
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

	const hidden = $derived.by(() => {
		const h = project?.hidden;
		const set = (xs?: (string | number)[]) => new Set((xs ?? []).map(String));
		return { train: set(h?.train), evaluate: set(h?.evaluate), release: set(h?.release) };
	});
	const trainRuns = $derived((project?.runs ?? []).filter(
		(r) => r.type !== 'download' && r.type !== 'export' && r.type !== 'evaluate' && r.type !== 'promote' && !hidden.train.has(String(r.id))));
	function closePicker() {
		picking = false;
		editingKey = null;
	}
	function chooseRecipe(id: string) {
		if (editingKey !== null) drafts = drafts.map((d) => d.key === editingKey ? { ...d, recipe: id } : d);
		else drafts = [...drafts, { key: ++key, recipe: id }];
		closePicker();
	}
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
	const checkpointsOf = (r: Run) => models.checkpoints.filter(
		(c) => String(c.run_id) === String(r.id) && !hidden.evaluate.has(String(c.run_id)));

	// A new step continues from the newest checkpoint of the step before it.
	const lastRun = $derived(trainRuns[trainRuns.length - 1]);
	const defaultModel = $derived(lastRun?.status === 'succeeded' ? (checkpointsOf(lastRun).at(-1)?.path ?? '') : (models.models.find((m) => m.readable)?.path ?? ''));
	const defaultDatasets = $derived(lastRun?.datasets?.map((d) => String(d.id)) ?? (project?.datasets[0] ? [String(project.datasets[0].id)] : []));

	// ---- data ----
	let upload = $state<Upload | null>(null);
	let uploadedSource = $state<string | null>(null);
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
		uploadedSource = null;
		try {
			const archive = /\.(tar|tar\.gz|tgz)$/i.test(upFile.name);
			if (archive) {
				const source = await api.uploadSource(upName.trim() || upFile.name.replace(/\.(tar\.gz|tgz|tar)$/i, ''), upFile);
				uploadedSource = source.name;
			} else {
				upload = await api.upload(upName.trim() || upFile.name.replace(/\.jsonl?$/, ''), id, upFile);
			}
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
	const runIds = $derived(new Set(trainRuns.map((r) => String(r.id))));
	const checkpoints = $derived(models.checkpoints.filter(
		(c) => runIds.has(String(c.run_id)) && !hidden.evaluate.has(String(c.run_id))));
	const releasable = $derived(trainRuns.filter(
		(r) => r.status === 'succeeded' && !hidden.release.has(String(r.id)) && checkpointsOf(r).length));
	const exportRuns = $derived((project?.runs ?? []).filter(
		(r) => r.type === 'export' && !hidden.release.has(String(r.id))));
	let releaseId = $state('');
	let releaseCheckpoint = $state('');
	const releaseCheckpoints = $derived.by(() => {
		const run = releasable.find((r) => String(r.id) === releaseId);
		return run ? [...checkpointsOf(run)].sort((a, b) => (a.step ?? 0) - (b.step ?? 0)) : [];
	});
	let exportName = $state('');
	let exportInfo = $state<(ExportInfo & { run: string }) | null>(null);
	let exportInfoError = $state('');
	let exportCheck = $state<ExportCheck | null>(null);
	let exportCheckError = $state('');
	let exportChecking = $state(false);
	let exportError = $state('');
	let exporting = $state(false);
	let checkTimer: ReturnType<typeof setTimeout> | undefined;
	let checkSeq = 0;
	const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));
	$effect(() => {
		if (view !== 'release') return;
		if (!releasable.some((r) => String(r.id) === releaseId)) releaseId = String(releasable.at(-1)?.id ?? '');
	});
	// A chosen training run offers its checkpoints; the newest one is selected until the user picks another.
	$effect(() => {
		if (view !== 'release') return;
		const paths = releaseCheckpoints.map((c) => c.path);
		if (!paths.includes(releaseCheckpoint)) releaseCheckpoint = paths.at(-1) ?? '';
	});
	// A selected releasable run offers its newest checkpoint and a default free model name.
	$effect(() => {
		if (view !== 'release' || !releaseId) return;
		const rid = releaseId;
		let cancelled = false;
		exportInfo = null;
		exportInfoError = '';
		exportError = '';
		api.exportInfo(rid).then((info) => {
			if (cancelled || releaseId !== rid) return;
			exportInfo = { ...info, run: rid };
			exportName = info.name;
		}).catch((e) => {
			if (!cancelled && releaseId === rid) exportInfoError = errorText(e);
		});
		return () => { cancelled = true; };
	});
	// Check the name as it changes; the Export button checks once more before starting the job.
	$effect(() => {
		const rid = releaseId;
		const name = exportName.trim();
		const ready = view === 'release' && !!rid && exportInfo !== null && exportInfo.run === rid;
		if (checkTimer !== undefined) clearTimeout(checkTimer);
		checkTimer = undefined;
		++checkSeq;
		exportCheck = null;
		exportCheckError = '';
		if (!ready || !name) {
			exportChecking = false;
			return;
		}
		exportChecking = true;
		checkTimer = setTimeout(() => {
			checkTimer = undefined;
			void requestExportCheck(rid, name);
		}, 300);
		return () => {
			if (checkTimer !== undefined) clearTimeout(checkTimer);
			checkTimer = undefined;
		};
	});
	async function requestExportCheck(rid: string, name: string): Promise<ExportCheck | null> {
		const seq = ++checkSeq;
		exportChecking = true;
		exportCheck = null;
		exportCheckError = '';
		try {
			const result = await api.exportCheck(rid, name);
			if (seq !== checkSeq || releaseId !== rid || exportName.trim() !== name) return null;
			exportCheck = result;
			return result;
		} catch (e) {
			if (seq !== checkSeq || releaseId !== rid || exportName.trim() !== name) return null;
			exportCheckError = errorText(e);
			return null;
		} finally {
			if (seq === checkSeq) exportChecking = false;
		}
	}
	const exportBlocked = $derived(exportCheck?.reason === 'kept' || exportCheck?.reason === 'other');
	const exportCanSubmit = $derived(!!exportInfo && exportInfo.run === releaseId && !!exportName.trim() && !exportChecking && !exporting && !exportBlocked);
	const exportButtonText = $derived(exporting ? 'Exporting...' : exportChecking ? 'Checking...' : exportCheck?.reason === 'replace' ? 'Replace and export' : 'Export');
	async function startExport() {
		const rid = releaseId;
		const name = exportName.trim();
		if (!rid || !name || exporting) return;
		exportError = '';
		const check = await requestExportCheck(rid, name);
		if (!check || check.reason === 'kept' || check.reason === 'other') return;
		exporting = true;
		try {
			await api.startExport(rid, name, releaseCheckpoint);
			await load();
			await refreshProjects();
		} catch (e) {
			exportError = errorText(e);
		} finally {
			exporting = false;
		}
	}

	async function repeatCheckpoint(cp: { run_id?: string | number }) {
		if (cp.run_id === undefined) return;
		try {
			await api.repeat(cp.run_id);
			await load();
		} catch (e) {
			fail(e);
		}
	}

	async function removeCheckpoint(c: Checkpoint) {
		if (!confirm(`Delete checkpoint ${c.path}?`)) return;
		deletingCheckpoint = c.path;
		try {
			await api.deleteCheckpoint(c.path);
			models = await api.models();
			await load();
		} catch (e) {
			fail(e);
		} finally {
			deletingCheckpoint = null;
		}
	}

	async function remove() {
		if (!project || !confirm(`Delete training "${project.name}"? Its runs, checkpoints, datasets and exports stay on disk.`)) return;
		try {
			await api.deleteProject(id);
			await refreshProjects();
			goto('#/', { replaceState: true });
		} catch (e) {
			fail(e);
		}
	}
	// Trainings of other accounts are read only; starting jobs and publishing need their own permissions.
	const ro = $derived(!!project?.read_only);
	const canRun = $derived(!ro && can('r.run'));
	const canPublish = $derived(!ro && can('r.publish'));
</script>

<div class="page">
	{#if !project || !ready}
		<div class="muted">Loading...</div>
	{:else}
		<div class="row">
			<div>
				<input class="title-input" aria-label="Training name" data-testid="training-title-input"
					bind:value={titleValue} disabled={savingTitle || ro}
					onblur={saveTitle}
					onkeydown={(e) => {
						if (e.key === 'Enter') { e.preventDefault(); e.currentTarget.blur(); }
						if (e.key === 'Escape') { titleValue = project?.name ?? ''; e.currentTarget.blur(); }
					}} />
				{#if project.owner}<div class="muted small">Training of {project.owner.name}, read only</div>{/if}
				{#if project.description}<div class="muted">{project.description}</div>{/if}
			</div>
			<span class="spacer"></span>
			{#if !ro}<button class="btn ghost" onclick={remove}>Delete</button>{/if}
		</div>

		<Stepper current={project.stage} {view} onselect={selectStage} />
		{#if project.next}<div class="next card"><strong>Next:</strong> {project.next}</div>{/if}

		{#if selectedRun}
			<div class="card selected-run" data-testid="selected-run">
				<RunDetail runId={selectedRun} embedded onchanged={load} onclose={() => (selectedRun = null)} />
			</div>
		{/if}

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

				{#if !ro}
				<form class="card up" onsubmit={doUpload}>
					<strong>Upload a JSONL dataset or an unprepared dataset archive</strong>
					<div class="row wrap">
						<label class="field grow"><span>Name</span><input bind:value={upName} placeholder="pcb-qa v2" /></label>
						<label class="field grow"><span>File</span><input type="file" accept=".jsonl,.json,.tar,.tar.gz,.tgz,application/json,application/gzip,application/x-tar" required onchange={(e) => (upFile = e.currentTarget.files?.[0] ?? null)} /></label>
						<button class="btn primary" disabled={!upFile || uploading}>{uploading ? 'Uploading...' : 'Upload'}</button>
					</div>
					<p class="muted small">Archives (.tar, .tar.gz, .tgz) are uploaded as unprepared dataset sources; use Dataset sources below to Prepare them.</p>
					{#if upError}<div class="error" role="alert">{upError}</div>{/if}
					{#if uploadedSource}<div role="status" class="small">Uploaded source <strong>{uploadedSource}</strong>. Use Dataset sources below to Prepare it.</div>{/if}
					{#if upload}
						<div role="status">
							<span class="pill {upload.errors.length ? 'failed' : 'succeeded'}">{upload.errors.length ? 'Needs fixes' : 'Valid'}</span>
							{upload.rows} rows, format {upload.format}
						</div>
						{#if upload.errors.length}<ul class="error small">{#each upload.errors.slice(0, 20) as er}<li>{er}</li>{/each}</ul>{/if}
						{#if upload.sample.length}<pre class="sample">{upload.sample.slice(0, 3).map((s) => JSON.stringify(s, null, 1)).join('\n')}</pre>{/if}
					{/if}
				</form>

				<DatasetSources files={hostFiles} projectId={project.id} onchanged={refreshDatasets} />
				{/if}

				{#if canRun}<DatasetGeneration datasets={allDatasets} projectId={project.id} onchanged={refreshDatasets} />{/if}

				{#if preview}
					<div class="card">
						<div class="row"><strong>{preview.name}</strong><span class="spacer"></span><button class="btn ghost" aria-label="Close preview" onclick={() => (preview = null)}><Icon name="close" /></button></div>
						{#if preview.report}<PrepareSummary report={preview.report} />{/if}
						<pre class="sample">{(preview.sample ?? []).slice(0, 20).map((s) => JSON.stringify(s)).join('\n')}</pre>
					</div>
				{/if}
			</section>
		{:else if view === 'train'}
			<section class="stack">
				<h2>Train</h2>
				{#each trainRuns as r, i (r.id)}<RunCard run={r} index={i + 1} selected={selectedRun === String(r.id)}
					onselect={(x) => (selectedRun = String(x.id))} onchanged={load} />{/each}
				{#if drafts.length}
					<div class="stack" class:sorting={order.key !== null} data-reorder>
						{#each drafts as d, i (d.key)}
							<div class="slot" class:lifted={order.key === d.key} class:settling={order.settling} style:transform={order.transform(i)}>
								{#if recipeOf(d.recipe)}
									<TrainStep index={trainRuns.length + order.place(i) + 1} projectId={project.id} recipe={recipeOf(d.recipe)} {models} {datasets}
										model={defaultModel} selected={defaultDatasets}
										ongrab={(e) => order.grab(e, d.key)} onnudge={(e) => order.nudge(e, i, drafts.length)}
										onretype={() => { editingKey = d.key; picking = true; }}
										onstarted={() => { drafts = drafts.filter((x) => x.key !== d.key); load(); }}
										onremove={() => (drafts = drafts.filter((x) => x.key !== d.key))} />
								{/if}
							</div>
						{/each}
					</div>
				{/if}
				{#if picking}
					<div class="card pick" data-testid="recipe-picker">
						<div class="row"><span class="muted small">{editingKey === null ? 'Choose the kind of step' : 'Change the kind of step'}</span><span class="spacer"></span>
							<button class="btn ghost" data-testid="picker-close" aria-label="Close" onclick={closePicker}><Icon name="close" /></button></div>
						{#each recipes as r (r.id)}
							<button class="opt" data-testid="recipe-{r.id}" onclick={() => chooseRecipe(r.id)}>
								<span class="opt-text"><strong>{r.title}</strong><span class="muted small">{r.description ?? ''}</span></span>
								{#if r.stats?.length}<span class="opt-stats" aria-label="Example relative stats">{#each r.stats as stat}<span class="pill stat">{stat}</span>{/each}</span>{/if}
							</button>
						{/each}
					</div>
				{:else if canRun}
					<button class="btn add" data-testid="add-step" onclick={() => { editingKey = null; picking = true; }}><Icon name="plus" /> Add training step</button>
				{/if}
			</section>
		{:else if view === 'evaluate'}
			<section class="stack">
				<h2>Evaluate</h2>
				{#if checkpoints.length}
					<div class="card flush">
						<table>
							<thead><tr><th>Checkpoint</th><th>Step</th><th>Epoch</th><th>Train loss</th><th>Train token acc</th><th>Learning rate</th><th>Grad norm</th><th>Evaluation</th><th>Evaluation data</th><th></th></tr></thead>
							<tbody>
								{#each checkpoints as c}
									<tr>
										<td class="mono">{c.path}</td><td>{c.step ?? ''}</td><td>{num(c.epoch ?? undefined)}</td>
										<td>{num(c.train_loss ?? undefined)}</td><td>{num(c.token_acc ?? undefined)}</td>
										<td>{num(c.lr ?? undefined)}</td><td>{num(c.grad_norm ?? undefined)}</td>
										<td>{#if c.eval && Object.keys(c.eval).length}{#each Object.entries(c.eval) as [k, v]}<span class="pill">{evalLabel(k)} {num(v)}</span> {/each}{:else}<span class="muted">not evaluated</span>{/if}</td>
										<td class="small muted">{c.evaluation_source ?? ''}</td>
										<td class="actions"><a href="#/jobs/{c.run_id}">Job</a> {#if canRun}<button class="btn ghost" data-testid="evaluation-repeat" onclick={() => repeatCheckpoint(c)}>Repeat</button>
											<button class="btn ghost icon-btn danger" title="Delete checkpoint" aria-label="Delete checkpoint {c.path}" data-testid="checkpoint-delete" disabled={deletingCheckpoint === c.path} onclick={() => removeCheckpoint(c)}><Icon name="trash" /></button>{/if}</td>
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
				{#if !canPublish}
					<p class="muted">{ro ? 'This training belongs to another account.' : 'This account may not publish models to chat.'}</p>
				{:else if !releasable.length}
					<p class="muted">Nothing to release yet: a training step must finish with a checkpoint first.</p>
				{:else}
					<div class="row wrap">
						{#if releasable.length > 1}
							<label class="field"><span>Training step</span>
								<select bind:value={releaseId} data-testid="release-run">{#each releasable as r, i}<option value={String(r.id)}>{i + 1}. {r.title ?? recipeTitle(r) ?? r.id}</option>{/each}</select>
							</label>
						{/if}
						{#if releaseCheckpoints.length}
							<label class="field"><span>Checkpoint</span>
								<select bind:value={releaseCheckpoint} data-testid="export-checkpoint">{#each releaseCheckpoints as c (c.path)}<option value={c.path}>step {c.step ?? ''} · {c.path}</option>{/each}</select>
							</label>
						{/if}
					</div>
					<form class="card export" onsubmit={(e) => { e.preventDefault(); void startExport(); }}>
						<div class="row wrap">
							<label class="field grow"><span>Model name</span>
								<input bind:value={exportName} data-testid="export-name" placeholder="model-name" autocomplete="off" spellcheck="false" aria-describedby="export-check" />
							</label>
							<button class="btn primary" type="submit" data-testid="export-start" disabled={!exportCanSubmit}>{exportButtonText}</button>
						</div>
						{#if !exportInfo && !exportInfoError}
							<div class="small muted">Loading checkpoint...</div>
						{/if}
						{#if exportInfoError}<div class="error" role="alert">{exportInfoError}</div>{/if}
						<div id="export-check" class="check small" data-testid="export-check" data-reason={exportCheck?.reason ?? ''} role="status" aria-live="polite">
							{#if exportChecking}
								<span class="muted">Checking the model name...</span>
							{:else if exportCheck}
								{#if exportCheck.reason === 'new'}
									<span><strong>New model name:</strong> <span class="mono">{exportCheck.name}</span> is available in Ollama.</span>
								{:else if exportCheck.reason === 'replace'}
									<span><strong>Replace:</strong> this replaces the model created by the last export named <span class="mono">{exportCheck.name}</span>. Use <em>Replace and export</em> to continue.</span>
								{:else if exportCheck.reason === 'kept'}
									<span class="error"><strong>Kept version:</strong> <span class="mono">{exportCheck.name}</span> is a kept version and is never replaced. Choose another name.</span>
								{:else}
									<span class="error"><strong>Already in Ollama:</strong> <span class="mono">{exportCheck.name}</span> comes from another source and is not replaced. Choose another name.</span>
								{/if}
							{:else if !exportName.trim()}
								<span class="muted">Enter a model name.</span>
							{/if}
						</div>
						{#if exportCheckError}<div class="error" role="alert" data-testid="export-check-error">{exportCheckError}</div>{/if}
						{#if exportError}<div class="error" role="alert" data-testid="export-error">{exportError}</div>{/if}
					</form>
				{/if}
				{#if exportRuns.length}
					<div class="stack" data-testid="export-jobs">
						<h3>Export jobs</h3>
						{#each exportRuns as r, i (r.id)}
							<div class="job">
								<RunCard run={r} selected={selectedRun === String(r.id)}
									onselect={(x) => (selectedRun = String(x.id))} onchanged={load} />
								{#if r.error}<div class="error small job-error" role="alert">{r.error}</div>{/if}
							</div>
						{/each}
					</div>
				{/if}
			</section>
		{/if}
	{/if}
</div>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape' && picking) closePicker(); }} />

<style>
	.stack { display: grid; gap: 12px; }
	/* Reordering the steps: the lifted card follows the pointer without a delay, the others glide to their new place. */
	.sorting .slot { transition: transform 0.2s ease; }
	.sorting .slot.lifted { position: relative; z-index: 5; transition: none; }
	.sorting .slot.lifted.settling { transition: transform 0.2s ease; }
	.slot > :global(.step) { transition: scale 0.15s ease, box-shadow 0.15s ease, border-color 0.15s ease; }
	.lifted:not(.settling) > :global(.step) { scale: 1.015; box-shadow: var(--shadow); border-color: var(--accent); }
	@media (prefers-reduced-motion: reduce) { .sorting .slot, .sorting .slot.lifted.settling, .slot > :global(.step) { transition: none; } }
	.next { background: var(--bg-sunk); }
	.flush { padding: 0; overflow-x: auto; }
	.up { display: grid; gap: 10px; }
	.grow { flex: 1; min-width: 160px; }
	.sample { background: var(--bg-sunk); border-radius: 8px; padding: 10px; overflow-x: auto; max-height: 260px; margin: 8px 0 0; white-space: pre-wrap; word-break: break-word; }
	.add { justify-self: start; border-style: dashed; }
	.pick { display: grid; gap: 6px; }
	.opt { display: flex; align-items: center; gap: 12px; text-align: left; background: none; border: 1px solid var(--line); border-radius: 8px; padding: 8px 12px; cursor: pointer; }
	.opt-text { display: grid; gap: 2px; flex: 1; min-width: 0; }
	.opt-stats { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 4px; max-width: 42%; }
	.opt-stats .stat { white-space: nowrap; }
	.opt:hover { background: var(--bg-hover); }
	.export { display: grid; gap: 10px; }
	.check { min-height: 18px; }
	.job { display: grid; gap: 4px; }
	.job-error { padding: 0 4px; }
	.stack h3 { font-size: 13px; color: var(--muted); margin: 0; }
	ul { margin: 6px 0 0; padding-left: 18px; }
	.selected-run { display: grid; gap: 8px; }
	.title-input { font: inherit; font-size: 24px; font-weight: 700; color: var(--text); background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 2px 6px; margin-left: -6px; max-width: 100%; }
	.title-input:hover, .title-input:focus { border-color: var(--line); background: var(--bg-card); outline: none; }
</style>
