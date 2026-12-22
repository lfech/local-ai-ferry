<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api, ACTIVE, STAGES, type Checkpoint, type Dataset, type ExportCheck, type ExportInfo, type ExportOptions, type Models, type Project, type Recipe, type Run, type Stage } from '../../../lib/api';
	import { can, fail, refreshProjects } from '../../../lib/app.svelte';
	import { evalLabel, num } from '../../../lib/util';
	import { Reorder } from '../../../lib/reorder.svelte';
	import Stepper from '../../../lib/Stepper.svelte';
	import TrainStep from '../../../lib/TrainStep.svelte';
	import RunCard from '../../../lib/RunCard.svelte';
	import RunDetail from '../../../lib/RunDetail.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import DatasetsPanel from '../../../lib/DatasetsPanel.svelte';
	import Offer from '../../../lib/Offer.svelte';

	const id = $derived(page.params.id as string);

	let project = $state<Project | null>(null);
	let recipes = $state<Recipe[]>([]);
	let models = $state<Models>({ models: [], checkpoints: [], ollama: [] });
	let allDatasets = $state<Dataset[]>([]);
	let view = $state<Stage>('data');
	let infoStage = $state<Stage | null>(null);
	let selectedRun = $state<string | null>(null);
	function selectStage(stage: Stage) {
		view = stage;
		infoStage = null;
		selectedRun = null;
		try { localStorage.setItem(`luntu-stage-${id}`, stage); } catch { /* private mode */ }
	}
	function toggleInfo(stage: Stage) {
		infoStage = infoStage === stage ? null : stage;
	}
	function toggleRun(run: { id: string | number }) {
		const value = String(run.id);
		selectedRun = selectedRun === value ? null : value;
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
	let titleInput = $state<HTMLInputElement>();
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
				selectedRun = null;
				drafts = [];
				editingKey = null;
				const [r, m, d, o] = await Promise.all([api.recipes(), api.models(), api.datasets(), api.exportOptions().catch(() => null)]);
				recipes = r;
				models = m;
				allDatasets = d;
				if (o) {
					exportOptions = o;
					if (!o.quantizations.includes(exportQuantization)) exportQuantization = o.default;
				}
				const usable = p.datasets.some((x) => x.status === 'ok') || d.some((x) => !x.importable && x.status === 'ok');
				view = saved && (STAGES as string[]).includes(saved)
					? saved as Stage
					: (p.stage === 'data' && usable ? 'train' : p.stage);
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
		(r) => !['download', 'prepare', 'generate', 'export', 'evaluate', 'promote'].includes(r.type ?? '')
			&& !hidden.train.has(String(r.id))));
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
	const hasDataset = $derived(
		(project?.datasets ?? []).some((d) => d.status === 'ok')
		|| allDatasets.some((d) => !d.importable && d.status === 'ok')
	);
	const refreshDatasets = () => Promise.all([load(), api.datasets().then((d) => (allDatasets = d))]).catch(fail);
	const stageIndex = $derived(STAGES.indexOf(view));
	function moveStage(delta: number) {
		const next = STAGES[stageIndex + delta];
		if (next) selectStage(next);
	}

	// The project's runs come without checkpoints; the model list holds them, oldest first.
	const checkpointsOf = (r: Run) => models.checkpoints.filter(
		(c) => String(c.run_id) === String(r.id) && !hidden.evaluate.has(String(c.run_id)));

	// A new step continues from the newest checkpoint of the step before it.
	const lastRun = $derived(trainRuns[trainRuns.length - 1]);
	const defaultModel = $derived(lastRun?.status === 'succeeded' ? (checkpointsOf(lastRun).at(-1)?.path ?? '') : (models.models.find((m) => m.readable)?.path ?? ''));
	const defaultDatasets = $derived(lastRun?.datasets?.map((d) => String(d.id)) ?? (project?.datasets[0] ? [String(project.datasets[0].id)] : []));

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
	let exportOptions = $state<ExportOptions | null>(null);
	let exportQuantization = $state('Q8_0');
	let exportTemplate = $state('');
	const fallbackQuantizations = ['Q8_0', 'Q6_K', 'Q5_K_M', 'Q4_K_M', 'F16'];
	const quantizations = $derived(exportOptions?.quantizations?.length ? exportOptions.quantizations : fallbackQuantizations);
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
	const exportBlocked = $derived(exportCheck?.reason === 'kept' || exportCheck?.reason === 'other' || exportCheck?.reason === 'account');
	const exportCanSubmit = $derived(!!exportInfo && exportInfo.run === releaseId && !!exportName.trim() && !exportChecking && !exporting && !exportBlocked);
	const exportButtonText = $derived(exporting ? 'Exporting...' : exportChecking ? 'Checking...' : exportCheck?.reason === 'replace' ? 'Replace and export' : 'Export');
	async function startExport() {
		const rid = releaseId;
		const name = exportName.trim();
		if (!rid || !name || exporting) return;
		exportError = '';
		const check = await requestExportCheck(rid, name);
		if (!check || check.reason === 'kept' || check.reason === 'other' || check.reason === 'account') return;
		exporting = true;
		try {
			await api.startExport(rid, name, releaseCheckpoint, { quantization: exportQuantization, template: exportTemplate });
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

	type Tone = 'ok' | 'warn' | 'bad' | 'running' | 'idle';
	type StageInfo = { tone: Tone; progress: number; running: boolean; minimal: string; details: string[] };
	const stageNames: Record<Stage, string> = { data: 'Data', train: 'Train', evaluate: 'Evaluate', release: 'Release' };
	const usableOwn = $derived((project?.datasets ?? []).filter((d) => d.status === 'ok').length);
	const usableAll = $derived(allDatasets.filter((d) => !d.importable && d.status === 'ok').length);
	const brokenDatasets = $derived.by(() => {
		const seen = new Set<string>();
		const all = [...(project?.datasets ?? []), ...allDatasets.filter((d) => !d.importable)];
		let count = 0;
		for (const d of all) {
			if (d.status !== 'ok' && !seen.has(String(d.id))) {
				seen.add(String(d.id));
				count++;
			}
		}
		return count;
	});
	const activeTrain = $derived(trainRuns.filter((r) => ACTIVE.includes(r.status)));
	const succeededTrain = $derived(trainRuns.filter((r) => r.status === 'succeeded'));
	const failedTrain = $derived(trainRuns.filter((r) => r.status === 'failed' || r.status === 'cancelled'));
	const evaluated = $derived(checkpoints.filter((c) => c.eval && Object.keys(c.eval).length).length);
	const activeExport = $derived(exportRuns.filter((r) => ACTIVE.includes(r.status)));
	const succeededExport = $derived(exportRuns.filter((r) => r.status === 'succeeded'));
	const failedExport = $derived(exportRuns.filter((r) => r.status === 'failed' || r.status === 'cancelled'));
	const evalRuns = $derived((project?.runs ?? []).filter(
		(r) => r.type === 'evaluate' && !hidden.evaluate.has(String(r.id))));
	const activeEval = $derived(evalRuns.filter((r) => ACTIVE.includes(r.status)));
	const runProgress = (r: Run) => ['succeeded', 'failed', 'cancelled', 'missing'].includes(r.status)
		? 1
		: r.status === 'queued' ? 0 : Math.min(1, Math.max(0, r.progress ?? 0));
	const averageProgress = (runs: Run[]) => runs.length ? runs.reduce((sum, r) => sum + runProgress(r), 0) / runs.length : 0;
	const releaseProgress = $derived(releasable.length && checkpoints.length ? averageProgress(exportRuns) : 0);
	const stageInfo: Record<Stage, StageInfo> = $derived({
		data: hasDataset
			? {
				tone: 'ok',
				progress: 1,
				running: false,
				minimal: 'A usable dataset exists; training steps can be planned and started.',
				details: [
					`${usableOwn} valid dataset(s) belong to this training and ${usableAll} valid dataset(s) are available in Research → Datasets.`,
					'You can manage, import, download or generate datasets on the Data page below.',
					'Training and evaluation can use any valid dataset with a compatible format.',
				],
			}
			: brokenDatasets
				? {
					tone: 'bad',
					progress: 1,
					running: false,
					minimal: 'Datasets exist, but none is usable; training is blocked.',
					details: [
						`${brokenDatasets} dataset(s) are invalid or have missing files.`,
						'Fix the dataset rows below or delete them and import or upload a valid dataset.',
						'Training steps cannot be planned or started and evaluation cannot run until a valid dataset exists.',
					],
				}
				: {
					tone: 'idle',
					progress: 0,
					running: false,
					minimal: 'No dataset exists yet; no training has been started.',
					details: [
						'Upload a JSONL file or archive, import a host-folder dataset or generate a dataset below.',
						'Raw host-folder files must be imported into the Docker volume before training.',
						'Training steps cannot be planned or started and evaluation cannot run until a valid dataset exists.',
					],
				},
		train: !hasDataset
			? {
				tone: 'idle',
				progress: 0,
				running: false,
				minimal: 'No dataset exists yet, so training has not started.',
				details: [
					'Go to the Data stage and upload, import or generate a dataset first.',
					'Training progress resets here when its dataset or training steps are gone.',
				],
			}
			: succeededTrain.length
			? {
				tone: 'ok',
				progress: averageProgress(trainRuns),
				running: false,
				minimal: 'A training step finished with a checkpoint; continue or add another step.',
				details: [
					`${succeededTrain.length} training step(s) succeeded and ${trainRuns.length} step(s) are shown.`,
					'You can add another training step, continue from the newest checkpoint or move on to Evaluate.',
					'Continue with the same data resets later stages when new data is produced.',
				],
			}
			: activeTrain.length
				? {
					tone: 'running',
					progress: averageProgress(trainRuns),
					running: true,
					minimal: 'Training is running; watch loss and progress in its job.',
					details: [
						`${activeTrain.length} training step(s) are queued or running.`,
						'Open the step card or its job page to follow the log, loss and checkpoint creation.',
					],
				}
				: failedTrain.length
					? {
						tone: 'bad',
						progress: averageProgress(trainRuns),
						running: false,
						minimal: 'The last training step failed or was cancelled.',
						details: [
							`${failedTrain.length} training step(s) failed or were cancelled.`,
							'Open its job error, fix the model, dataset or settings, then repeat or add a new step.',
						],
					}
					: {
						tone: 'idle',
						progress: 0,
						running: false,
						minimal: 'No training step has been started yet.',
						details: hasDataset
							? [
								'Choose a recipe, a base model and at least one compatible dataset.',
								'Add a training step below; its plan shows the concrete MS-SWIFT arguments before it starts.',
							]
							: [
								'Go to the Data stage and upload, import or generate a dataset first.',
								'Without a dataset a training step cannot be planned or started.',
							],
					},
		evaluate: activeEval.length && checkpoints.length
			? {
				tone: 'running',
				progress: Math.max(evaluated / checkpoints.length, averageProgress(activeEval)),
				running: true,
				minimal: 'Evaluation is running; watch its job.',
				details: [
					`${activeEval.length} evaluation job(s) are queued or running and ${evaluated} of ${checkpoints.length} checkpoint(s) already have metrics.`,
					'Follow the evaluation job to see scores appear for the checkpoint.',
					'Repeated evaluations run without retraining.',
				],
			}
			: evaluated
				? {
					tone: 'ok',
					progress: checkpoints.length ? evaluated / checkpoints.length : 0,
					running: false,
					minimal: 'Evaluation scores are available; compare the checkpoints.',
					details: [
						`${evaluated} of ${checkpoints.length} checkpoint(s) have evaluation metrics.`,
						'Compare train loss, token accuracy and evaluation scores in the table.',
						'Repeat an evaluation or delete an unneeded checkpoint below.',
					],
				}
				: checkpoints.length
					? {
						tone: 'warn',
						progress: 0,
						running: false,
						minimal: 'Checkpoints exist, but none has evaluation scores yet.',
						details: [
							`${checkpoints.length} checkpoint(s) are available and none has evaluation metrics.`,
							'Use Repeat on a checkpoint to evaluate it; a validation split in a training step records scores automatically.',
							'Evaluation scores appear here and can be repeated without retraining.',
						],
					}
					: {
						tone: 'idle',
						progress: 0,
						running: false,
						minimal: 'No checkpoint exists yet; no evaluation has been run.',
						details: [
							'Evaluation scores checkpoints written by a finished training step.',
							'Without a checkpoint there is nothing to evaluate; return to Train and finish a step.',
						],
					},
		release: !releasable.length && !activeExport.length
			? {
				tone: 'idle',
				progress: 0,
				running: false,
				minimal: 'Nothing to release yet; no training has finished with a checkpoint.',
				details: [
					'Release needs a succeeded training step with at least one checkpoint.',
					'Deleting steps or checkpoints resets release progress back to this point.',
				],
			}
			: succeededExport.length
			? {
				tone: 'ok',
				progress: releaseProgress,
				running: false,
				minimal: 'A model export succeeded and is available in chat.',
				details: [
					`${succeededExport.length} export job(s) succeeded and ${exportRuns.length} are shown.`,
					'Exported models are served in Chat (OpenWebUI) and can be inspected under System → Models.',
					'You can export another checkpoint or replace a previous model by name.',
				],
			}
			: activeExport.length
				? {
					tone: 'running',
					progress: releaseProgress,
					running: true,
					minimal: 'An export is running; watch its job.',
					details: [
						`${activeExport.length} export job(s) are queued or running.`,
						'Follow the job to see conversion, registration in Ollama and the final result.',
					],
				}
				: failedExport.length
					? {
						tone: 'bad',
						progress: releaseProgress,
						running: false,
						minimal: 'The last export failed; fix the error and export again.',
						details: [
							`${failedExport.length} export job(s) failed or were cancelled.`,
							'Open the export job error, fix the model name or Ollama state, then start another export.',
						],
					}
					: releasable.length
						? {
							tone: canPublish ? 'warn' : 'bad',
							progress: releaseProgress,
							running: false,
							minimal: canPublish
								? 'Checkpoints are ready to export to chat.'
								: (ro ? 'This training belongs to another account.' : 'This account may not publish models to chat.'),
							details: canPublish
								? [
									`${releasable.length} finished training step(s) have checkpoints that can be released.`,
									'Choose a checkpoint, enter an Ollama model name and export it; the check warns about replacements.',
									'Exported models appear in Chat (OpenWebUI).',
								]
								: [
									ro ? 'This training belongs to another account.' : 'This account may not publish models to chat.',
									'Ask an administrator for publish permission to export a checkpoint.',
								],
						}
						: {
							tone: 'idle',
							progress: 0,
							running: false,
							minimal: 'Nothing to release yet; no training has finished with a checkpoint.',
							details: [
								'Release needs a succeeded training step with at least one checkpoint.',
								'Deleting steps or checkpoints resets release progress back to this point.',
							],
						},
	});
	const shownInfo = $derived(infoStage ? stageInfo[infoStage] : null);
</script>

<div class="page">
	{#if !project || !ready}
		<div class="muted">Loading...</div>
	{:else}
		<div class="row">
			<div class="title-block">
				<div class="title-row">
					<input class="title-input" aria-label="Training name" data-testid="training-title-input"
						bind:this={titleInput} bind:value={titleValue} disabled={savingTitle || ro}
						size={Math.max(12, titleValue.length + 1)}
						onblur={saveTitle}
						onkeydown={(e) => {
							if (e.key === 'Enter') { e.preventDefault(); e.currentTarget.blur(); }
							if (e.key === 'Escape') { titleValue = project?.name ?? ''; e.currentTarget.blur(); }
						}} />
					{#if !ro}<button class="btn ghost icon-btn" title="Rename training" aria-label="Rename training"
						data-testid="training-title-edit" onclick={() => { titleInput?.focus(); titleInput?.select(); }}><Icon name="pencil" /></button>{/if}
				</div>
				{#if project.owner}<div class="muted small">Training of {project.owner.name}, read only</div>{/if}
				{#if project.description}<div class="muted">{project.description}</div>{/if}
			</div>
			<span class="spacer"></span>
			{#if !ro}<button class="btn ghost icon-btn danger" title="Delete training" aria-label="Delete training" data-testid="training-page-delete" onclick={remove}><Icon name="trash" /></button>{/if}
		</div>

		<Stepper current={project.stage} {view} onselect={selectStage} info={stageInfo}
			expanded={infoStage} oninfo={toggleInfo} />
		{#if infoStage && shownInfo}
			<div class="next card" role="status" data-testid="stage-info"
				data-tone={shownInfo.tone} data-stage={infoStage}>
				<div class="row info-head">
					<span class="grow"><strong>{stageNames[infoStage]}:</strong> {shownInfo.minimal}</span>
					<button class="btn ghost icon-btn" title="Hide details" aria-label="Hide details"
						data-testid="stage-info-close" onclick={() => (infoStage = null)}><Icon name="close" /></button>
				</div>
				<ul class="stage-details" data-testid="stage-info-details">
					{#each shownInfo.details as detail}<li>{detail}</li>{/each}
				</ul>
			</div>
		{/if}

		{#if view === 'data'}
			<section class="stack" data-testid="training-data">
				<h2>Data</h2>
				<DatasetsPanel projectId={project.id} runs={project.runs} onchanged={refreshDatasets} />
			</section>
		{:else if view === 'train'}
			<section class="stack">
				<h2>Train</h2>
				{#each trainRuns as r, i (r.id)}
					<div class="run-entry">
						{#if selectedRun === String(r.id)}
							<div class="card selected-run" data-testid="selected-run">
								<RunDetail runId={String(r.id)} embedded onchanged={load} onclose={() => (selectedRun = null)} />
							</div>
						{:else}
							<RunCard run={r} index={i + 1} onselect={toggleRun} onchanged={load} />
						{/if}
					</div>
				{/each}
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
							<label class="field quant"><span>Quantization</span>
								<select bind:value={exportQuantization} data-testid="export-quantization">
									{#each quantizations as quantization}<option value={quantization}>{quantization}</option>{/each}
								</select>
							</label>
							<label class="field template"><span>Template (optional)</span>
								<input bind:value={exportTemplate} data-testid="export-template" placeholder="MS-SWIFT template (default from checkpoint)" autocomplete="off" spellcheck="false" />
							</label>
							<button class="btn primary" type="submit" data-testid="export-start" disabled={!exportCanSubmit}>{exportButtonText}</button>
						</div>
						{#if !exportInfo && !exportInfoError}
							<div class="small muted">Loading checkpoint...</div>
						{/if}
						{#if exportInfoError}<div class="error" role="alert">{exportInfoError}</div><Offer text={exportInfoError} onchanged={() => (exportInfoError = '')} />{/if}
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
								{:else if exportCheck.reason === 'account'}
									<span class="error"><strong>Another account:</strong> <span class="mono">{exportCheck.name}</span> belongs to another research account and is not replaced. Choose another name.</span>
								{:else}
									<span class="error"><strong>Already in Ollama:</strong> <span class="mono">{exportCheck.name}</span> comes from another source and is not replaced. Choose another name.</span>
								{/if}
							{:else if !exportName.trim()}
								<span class="muted">Enter a model name.</span>
							{/if}
						</div>
						{#if exportCheckError}<div class="error" role="alert" data-testid="export-check-error">{exportCheckError}</div><Offer text={exportCheckError} onchanged={() => (exportCheckError = '')} />{/if}
						{#if exportError}<div class="error" role="alert" data-testid="export-error">{exportError}</div><Offer text={exportError} onchanged={() => (exportError = '')} />{/if}
					</form>
				{/if}
				{#if exportRuns.length}
					<div class="stack" data-testid="export-jobs">
						<h3>Export jobs</h3>
						{#each exportRuns as r, i (r.id)}
							<div class="job">
								{#if selectedRun === String(r.id)}
									<div class="card selected-run" data-testid="selected-run">
										<RunDetail runId={String(r.id)} embedded onchanged={load} onclose={() => (selectedRun = null)} />
									</div>
								{:else}
									<RunCard run={r} onselect={toggleRun} onchanged={load} />
									{#if r.error}<div class="error small job-error" role="alert">{r.error}</div><Offer text={r.error} />{/if}
								{/if}
							</div>
						{/each}
					</div>
				{/if}
			</section>
		{/if}
		<div class="stage-nav">
			<button class="btn" data-testid="stage-back" disabled={stageIndex <= 0} onclick={() => moveStage(-1)}>Back</button>
			<button class="btn primary" data-testid="stage-next" disabled={stageIndex >= STAGES.length - 1} onclick={() => moveStage(1)}>Next</button>
		</div>
	{/if}
</div>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape') { if (picking) closePicker(); if (infoStage) infoStage = null; if (selectedRun) selectedRun = null; } }} />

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
	.info-head { align-items: flex-start; }
	.stage-details { margin: 2px 0 0; padding-left: 18px; display: grid; gap: 4px; font-size: 12px; color: var(--text); }
	.stage-nav { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
	.title-block { min-width: 0; }
	.title-row { gap: 4px; align-items: center; flex-wrap: wrap; }
	.title-input { width: auto; flex: 0 1 auto; }
	.flush { padding: 0; overflow-x: auto; }
	.grow { flex: 1; min-width: 160px; }
	.quant { flex: 0 1 120px; min-width: 100px; }
	.template { flex: 0 1 190px; min-width: 150px; }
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
	.run-entry { display: grid; gap: 8px; }
	.selected-run { display: grid; gap: 8px; }
	.title-input { font: inherit; font-size: 24px; font-weight: 700; color: var(--text); background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 2px 6px; margin-left: -6px; max-width: 100%; }
	.title-input:hover, .title-input:focus { border-color: var(--line); background: var(--bg-card); outline: none; }
</style>
