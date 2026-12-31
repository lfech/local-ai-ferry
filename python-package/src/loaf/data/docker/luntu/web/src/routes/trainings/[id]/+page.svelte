<script lang="ts">
	import { onDestroy, onMount, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api, ACTIVE, STAGES, type Dataset, type ExportCheck, type ExportInfo, type ExportOptions, type Models, type PlanBody, type Project, type Recipe, type Run, type Stage } from '../../../lib/api';
	import { app, can, fail, Loader, refreshProjects } from '../../../lib/app.svelte';
	import { deleteTraining } from '../../../lib/actions';
	import { bestCheckpoint, newDraft, readDrafts, usable, writeDrafts, type Draft } from '../../../lib/drafts';
	import { checkpointName, isTraining, usableFor } from '../../../lib/util';
	import CheckpointTable from '../../../lib/CheckpointTable.svelte';
	import Loading from '../../../lib/Loading.svelte';
	import { Reorder } from '../../../lib/reorder.svelte';
	import Stepper from '../../../lib/Stepper.svelte';
	import TrainStep from '../../../lib/TrainStep.svelte';
	import { backendTitle, defaultBackend, fitChoice, lotseState, methodOf, needsLotse, type LotseChoice } from '../../../lib/lotse.svelte';
	import RecipePicker from '../../../lib/RecipePicker.svelte';
	import RunCard from '../../../lib/RunCard.svelte';
	import Owner from '../../../lib/Owner.svelte';
	import RunDetail from '../../../lib/RunDetail.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import Info from '../../../lib/Info.svelte';
	import DatasetsPanel from '../../../lib/DatasetsPanel.svelte';
	import Offer from '../../../lib/Offer.svelte';

	const id = $derived(page.params.id as string);

	let project = $state<Project | null>(null);
	let recipes = $state<Recipe[]>([]);
	let allModels = $state<Models>({ models: [], checkpoints: [], ollama: [] });
	let everyDataset = $state<Dataset[]>([]);
	// A training uses the datasets and checkpoints of the account it belongs to, and the shared ones.
	const allDatasets = $derived(everyDataset.filter((d) => usableFor(d, project)));
	const models = $derived({ ...allModels, checkpoints: allModels.checkpoints.filter((c) => usableFor(c, project)) });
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
	let drafts = $state<Draft[]>([]);
	let picking = $state(false);
	let editingKey = $state<number | null>(null);
	const order = new Reorder((from, to) => {
		const next = [...drafts];
		next.splice(to, 0, ...next.splice(from, 1));
		drafts = next;
	});
	onDestroy(() => order.destroy());
	let key = 0;
	let ready = $state(false); // recipes, models and datasets are loaded
	let titleValue = $state('');
	let titleInput = $state<HTMLInputElement>();
	let savingTitle = $state(false);

	$effect(() => {
		if (!project) return;
		titleValue = project.name;
		app.title = project.name;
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

	const loader = new Loader(async () => {
			const wanted = id;
			const p = await api.project(wanted);
			if (wanted !== page.params.id) return;
			const first = !ready;
			if (first) {
				let saved: string | null = null;
				try { saved = localStorage.getItem(`luntu-stage-${id}`); } catch { /* private mode */ }
				selectedRun = null;
				editingKey = null;
				const [r, m, d, o] = await Promise.all([api.recipes(), api.models(), api.datasets(), api.exportOptions().catch(() => null)]);
				if (wanted !== page.params.id) return;
				project = p;
				recipes = r;
				allModels = m;
				everyDataset = d;
				if (o) {
					exportOptions = o;
					if (!o.quantizations.includes(exportQuantization)) exportQuantization = o.default;
				}
				const usable = p.datasets.some((x) => x.status === 'ok') || d.some((x) => !x.importable && x.status === 'ok');
				view = saved && (STAGES as string[]).includes(saved)
					? saved as Stage
					: (p.stage === 'data' && usable ? 'train' : p.stage);
				drafts = readDrafts(wanted, r);
				key = Math.max(0, ...drafts.map((d) => d.key));
				picking = !trainRuns.length && !drafts.length && r.length > 0;
				ready = true;
			} else {
				// A step that has just ended left checkpoints behind.
				const ended = project?.runs.some((x) => ACTIVE.includes(x.status) && !p.runs.some((y) => y.id === x.id && y.status === x.status));
				project = p;
				if (ended || !p.runs.some((x) => ACTIVE.includes(x.status))) api.models().then((m) => (allModels = m)).catch(() => {});
			}
	}, () => ready);
	const load = loader.run;
	// The planned steps survive leaving the page: they are kept per training in this browser.
	$effect(() => {
		const list = $state.snapshot(drafts) as Draft[];
		if (untrack(() => ready)) writeDrafts(id, list);
	});

	// Load when the project changes; poll while something is queued or running.
	$effect(() => {
		id;
		untrack(() => {
			project = null;
			ready = false;
			loader.error = '';
			startErrors = {};
			void load();
		});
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
	const trainRuns = $derived((project?.runs ?? []).filter((r) => isTraining(r) && !hidden.train.has(String(r.id))));
	// Of many steps the page shows the last ones and those at work; the earlier ones are one click away, in their place.
	const LAST = 3;
	let allSteps = $state(false);
	const earlier = $derived(allSteps || trainRuns.length <= LAST + 2 ? new Set<string>() : new Set(
		trainRuns.slice(0, -LAST).filter((r) => !ACTIVE.includes(r.status) && selectedRun !== String(r.id)).map((r) => String(r.id))));
	const earlierFailed = $derived(trainRuns.filter((r) => earlier.has(String(r.id)) && r.status === 'failed').length);
	let allExports = $state(false);
	function closePicker() {
		picking = false;
		editingKey = null;
	}
	function chooseRecipe(id: string) {
		if (editingKey === null) drafts = [...drafts, newDraft(++key, id)];
		// Another kind of step keeps its model and the datasets that still fit; its settings start from the new recipe.
		else drafts = drafts.map((d) => d.key !== editingKey || d.recipe === id ? d : {
			...d, recipe: id, overrides: {}, preset: '', val: '',
			datasets: d.datasets?.filter((x) => every.some((y) => String(y.id) === x && usable(recipeOf(id), y))) ?? null
		});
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
	const refreshDatasets = () => Promise.all([load(), api.datasets().then((d) => (everyDataset = d))]).catch(fail);
	const stageIndex = $derived(STAGES.indexOf(view));
	function moveStage(delta: number) {
		const next = STAGES[stageIndex + delta];
		if (next) selectStage(next);
	}

	// The project's runs come without checkpoints; the model list holds them, oldest first.
	const checkpointsOf = (r: Run) => models.checkpoints.filter(
		(c) => String(c.run_id) === String(r.id) && !hidden.evaluate.has(String(c.run_id)));

	// A step starts from the result of the step before it, and trains on the same data when that fits its kind.
	const every = $derived([...datasets.mine, ...datasets.other]);
	const lastRun = $derived(trainRuns[trainRuns.length - 1]);
	const firstBase = $derived.by(() => {
		if (lastRun && ACTIVE.includes(lastRun.status)) return `@run:${lastRun.id}`;
		if (lastRun?.status === 'succeeded') return bestCheckpoint(checkpointsOf(lastRun))?.path ?? '';
		return models.models.find((m) => m.readable)?.path ?? '';
	});
	/** The base of the step at `i`. A choice that no longer exists, or that now comes after the step, follows the order again. */
	function baseOf(i: number): string {
		const chosen = drafts[i].base;
		if (chosen?.startsWith('@draft:') && drafts.slice(0, i).some((d) => `@draft:${d.key}` === chosen)) return chosen;
		if (chosen?.startsWith('@run:')) {
			const run = trainRuns.find((r) => `@run:${r.id}` === chosen);
			if (run && ACTIVE.includes(run.status)) return chosen;
			if (run?.status === 'succeeded') return bestCheckpoint(checkpointsOf(run))?.path ?? firstBase;
		}
		if (chosen && !chosen.startsWith('@') && (models.models.some((m) => m.path === chosen) || models.checkpoints.some((c) => c.path === chosen))) return chosen;
		return i > 0 ? `@draft:${drafts[i - 1].key}` : firstBase;
	}
	function datasetsOf(d: Draft): string[] {
		const recipe = recipeOf(d.recipe);
		const known = (id: string) => every.find((x) => String(x.id) === id);
		if (d.datasets) return d.datasets.filter(known);
		const last = (lastRun?.datasets ?? []).map((x) => String(x.id));
		if (last.length && last.every((x) => known(x) && usable(recipe, known(x)!))) return last;
		const own = datasets.mine.find((x) => usable(recipe, x));
		return own ? [String(own.id)] : [];
	}
	/** The request of a step. A planned step before it has no run yet: until then the plan uses the model that one starts from. */
	function bodyOf(i: number, started: Record<string, string> = {}): PlanBody | null {
		const d = drafts[i];
		const chosen = datasetsOf(d);
		if (!recipeOf(d.recipe) || !chosen.length) return null;
		let base = baseOf(i);
		let template: unknown; // a chosen chat template goes on to the steps that build on it
		while (base.startsWith('@draft:')) {
			const before = base.slice('@draft:'.length);
			if (started[before]) base = `@run:${started[before]}`;
			else {
				const n = drafts.findIndex((x) => String(x.key) === before);
				template ??= drafts[n].overrides.template;
				base = baseOf(n);
			}
		}
		if (!base) return null;
		const from = base.startsWith('@run:') ? { model: '@result', after: base.slice('@run:'.length) } : { model: base };
		return { project: project!.id, recipe: d.recipe, ...from, datasets: chosen, overrides: { ...(template ? { template } : {}), ...$state.snapshot(d.overrides) } as Record<string, unknown>, ...(d.val ? { val_dataset: d.val } : {}),
			...(needsLotse(d.lotse, lotseState.manifest) ? { lotse: $state.snapshot(d.lotse) } : {}) }; // modules or another backend than MS-SWIFT
	}
	/** The Lotse reference text of the nearest earlier step of this training, planned or run: the only suggestion. */
	function referenceBefore(i: number): string | null {
		for (let n = i - 1; n >= 0; n--) if (drafts[n].lotse?.reference) return drafts[n].lotse.reference;
		for (let n = trainRuns.length - 1; n >= 0; n--) if (trainRuns[n].lotse?.reference) return trainRuns[n].lotse!.reference;
		return null;
	}
	// The recipe picker names the modules that another type of an edited step would drop (W5), and the move back to
	// MS-SWIFT when the step's backend cannot run that type (B2).
	const editedDraft = $derived(editingKey === null ? null : drafts.find((d) => d.key === editingKey) ?? null);
	function fitOf(r: Recipe) {
		const m = lotseState.manifest;
		if (!m || !editedDraft || !needsLotse(editedDraft.lotse, m) || r.id === editedDraft.recipe) return null;
		return fitChoice($state.snapshot(editedDraft.lotse) as LotseChoice, m, r.command, methodOf(r, {}));
	}
	const dropsOf = (r: Recipe): string[] => fitOf(r)?.removed.map((x) => x.title) ?? [];
	const movesOf = (r: Recipe): string => (fitOf(r)?.moved ? `back to ${backendTitle(defaultBackend(lotseState.manifest), lotseState.manifest)}` : '');
	const numberOfRun = (id?: Run['id']) => trainRuns.findIndex((r) => String(r.id) === String(id)) + 1 || undefined;
	const numberOf = (i: number) => trainRuns.length + order.place(i) + 1;
	const stepsBefore = (i: number) => [
		...trainRuns.flatMap((r, n) => (ACTIVE.includes(r.status) ? [{ value: `@run:${r.id}`, label: `Result of step ${n + 1} (${r.title ?? recipeTitle(r) ?? r.id}, ${r.status})` }] : [])),
		...drafts.slice(0, i).map((d, n) => ({ value: `@draft:${d.key}`, label: `Result of step ${numberOf(n)} (${recipeOf(d.recipe)?.title}, planned)` }))
	];
	const pendingOn = (i: number) => {
		const base = baseOf(i);
		const n = drafts.findIndex((d) => `@draft:${d.key}` === base);
		return n < 0 ? '' : `step ${numberOf(n)}`;
	};
	let readyKeys = $state<Record<number, boolean>>({});
	let startErrors = $state<Record<number, string>>({});
	let starting = $state<number | null>(null);
	const canStartAll = $derived(starting === null && drafts.every((d) => readyKeys[d.key]));

	/** Starts one planned step, or all of them in their order: a step that needs an earlier one waits in the queue for it. */
	async function start(only?: number) {
		if (starting !== null) return;
		const started: Record<string, string> = {};
		const list = drafts.map((d, i) => ({ key: d.key, i })).filter((x) => only === undefined || x.key === only);
		startErrors = {};
		// The page reloads while steps start: what follows the step before it is fixed now.
		if (only === undefined) drafts = drafts.map((d, i) => ({ ...d, base: baseOf(i), datasets: datasetsOf(d) }));
		for (const { key: k, i } of list) {
			starting = k;
			try {
				started[k] = String((await api.start(bodyOf(i, started)!)).id);
			} catch (e) {
				startErrors[k] = errorText(e);
				break;
			}
		}
		// Steps that stay and build on a started one now name its job.
		const rest = drafts.map((d, i) => ({ ...d, base: started[baseOf(i).replace('@draft:', '')] ? `@run:${started[baseOf(i).replace('@draft:', '')]}` : d.base }))
			.filter((d) => !started[d.key]);
		if (Object.keys(started).length) {
			await load();
			drafts = rest;
		}
		starting = null;
	}

	// ---- evaluate / release ----
	const runIds = $derived(new Set(trainRuns.map((r) => String(r.id))));
	const checkpoints = $derived(models.checkpoints.filter(
		(c) => runIds.has(String(c.run_id)) && !hidden.evaluate.has(String(c.run_id))));
	const releasable = $derived(trainRuns.filter(
		(r) => r.status === 'succeeded' && !hidden.release.has(String(r.id)) && checkpointsOf(r).length));
	const exportRuns = $derived((project?.runs ?? []).filter(
		(r) => r.type === 'export' && !hidden.release.has(String(r.id))));
	const newestExports = $derived([...exportRuns].sort((a, b) => (b.created ?? '').localeCompare(a.created ?? '')));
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
	// A chosen training run offers its checkpoints; the best one, or else the newest, is selected until the user picks another.
	$effect(() => {
		if (view !== 'release') return;
		const paths = releaseCheckpoints.map((c) => c.path);
		if (!paths.includes(releaseCheckpoint)) releaseCheckpoint = bestCheckpoint(releaseCheckpoints)?.path ?? '';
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

	async function checkpointGone() {
		allModels = await api.models().catch(() => allModels);
		await load();
	}

	async function remove() {
		if (!project || !(await deleteTraining(id, project.name, project))) return;
		writeDrafts(id, []);
		await refreshProjects();
		goto(app.projects.length ? '#/trainings' : '#/', { replaceState: true });
	}
	// Trainings of other accounts can be read only; starting jobs and publishing need their own permissions.
	const ro = $derived(!!project?.read_only);
	const mayEdit = $derived(!ro && can('r.view'));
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
	const comparable = $derived(trainRuns.filter((r) => !['waiting', 'queued', 'missing'].includes(r.status)));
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
		: r.status === 'queued' || r.status === 'waiting' ? 0 : Math.min(1, Math.max(0, r.progress ?? 0));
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
							'Add the next step now: it can wait in the queue for the result of this one.',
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
							'Open its job error, fix the model, dataset or settings, then resume it, train again or add a new step.',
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
						'Evaluate a checkpoint again on other data, or delete one that you do not need, below.',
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
							'Use Evaluate on a checkpoint to score it; a training step with an evaluation records its scores by itself.',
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
					'Exported models are served in Chat (Open WebUI) and can be inspected under System → Models.',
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
								: (ro ? 'This training belongs to another account, and this account may only read it.' : 'This account may not publish models to chat.'),
							details: canPublish
								? [
									`${releasable.length} finished training step(s) have checkpoints that can be released.`,
									'Choose a checkpoint, enter an Ollama model name and export it; the check warns about replacements.',
									'Exported models appear in Chat (Open WebUI).',
								]
								: [
									ro ? 'This training belongs to another account, and this account may only read it.' : 'This account may not publish models to chat.',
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
		<Loading {loader} missing="This training does not exist any more, or it belongs to another account." back={{ href: '#/', text: 'Go to the start page' }}
			skeleton={{ kind: 'cards', rows: 3, lines: 2 }} />
	{:else}
		<div class="row">
			<div class="title-block">
				<a class="small" href="#/trainings" data-testid="training-up" data-help="page.trainings">All trainings</a>
				<div class="title-row">
					<input class="title-input" aria-label="Training name" data-testid="training-title-input"
						bind:this={titleInput} bind:value={titleValue} disabled={savingTitle || !mayEdit}
						size={Math.max(12, titleValue.length + 1)}
						onblur={saveTitle}
						onkeydown={(e) => {
							if (e.key === 'Enter') { e.preventDefault(); e.currentTarget.blur(); }
							if (e.key === 'Escape') { titleValue = project?.name ?? ''; e.currentTarget.blur(); }
						}} />
					{#if mayEdit}<button class="btn ghost icon-btn" title="Rename training" aria-label="Rename training"
						data-testid="training-title-edit" onclick={() => { titleInput?.focus(); titleInput?.select(); }}><Icon name="pencil" /></button>{/if}
					<Info topic="page.training" />
				</div>
				{#if project.owner}<div class="muted small" data-testid="training-owner">Training of <strong>{project.owner.name}</strong>{ro ? ', read only' : `. What you start or change here belongs to ${project.owner.name}, and Activity records that you did it.`}</div>{/if}
				{#if project.description}<div class="muted">{project.description}</div>{/if}
			</div>
			<span class="spacer"></span>
			{#if project.runs.length}<a class="btn ghost" href="#/jobs?training={encodeURIComponent(String(project.id))}" data-help="page.jobs" title="Every job of this training" data-testid="training-jobs">Jobs</a>{/if}
			{#if mayEdit}<button class="btn ghost icon-btn danger" title="Delete training" aria-label="Delete training" data-testid="training-page-delete" onclick={remove}><Icon name="trash" /></button>{/if}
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

		{#if !infoStage}<p class="now small tone-{stageInfo[view].tone === 'idle' ? 'muted' : stageInfo[view].tone === 'running' ? 'accent' : stageInfo[view].tone}" data-testid="stage-now">{stageInfo[view].minimal}</p>{/if}

		{#if view === 'data'}
			<section class="stack" data-testid="training-data" data-help="training.data">
				<div class="row"><h2>Data</h2><Info topic="training.data" /></div>
				<DatasetsPanel projectId={project.id} training={project} runs={project.runs} onchanged={refreshDatasets} />
			</section>
		{:else if view === 'train'}
			<section class="stack" data-help="training.train">
				<div class="row"><h2>Train</h2><Info topic="training.train" /><span class="spacer"></span>
					{#if allSteps && trainRuns.length > LAST + 2}<button class="link small" type="button" onclick={() => (allSteps = false)}>Fold earlier steps</button>{/if}</div>
				{#if earlier.size}
					<button class="btn fold" type="button" data-testid="earlier-steps" onclick={() => (allSteps = true)}><Icon name="chevron" /> Show {earlier.size} earlier step{earlier.size === 1 ? '' : 's'}{#if earlierFailed}{' '}({earlierFailed} failed){/if}</button>
				{/if}
				{#each trainRuns as r, i (r.id)}
					{#if !earlier.has(String(r.id))}
					<div class="run-entry" data-help="run.card">
						{#if selectedRun === String(r.id)}
							<div class="card selected-run" data-testid="selected-run">
								<RunDetail runId={String(r.id)} waitsFor={numberOfRun(r.after?.run)} embedded onchanged={load} onclose={() => (selectedRun = null)} />
							</div>
						{:else}
							<RunCard run={r} index={i + 1} waitsFor={numberOfRun(r.after?.run)} onselect={toggleRun} onchanged={load} />
						{/if}
					</div>
					{/if}
				{/each}
				{#if drafts.length}
					<div class="stack" class:sorting={order.key !== null} data-reorder>
						{#each drafts as d, i (d.key)}
							<div class="slot" class:lifted={order.key === d.key} class:settling={order.settling} style:transform={order.transform(i)}>
								{#if recipeOf(d.recipe)}
									<TrainStep index={numberOf(i)} draft={d} recipe={recipeOf(d.recipe)} {models} {datasets}
										base={baseOf(i)} chosen={datasetsOf(d)} steps={stepsBefore(i)} body={bodyOf(i)} pending={pendingOn(i)}
										startError={startErrors[d.key] ?? ''} busy={starting !== null} suggestedReference={referenceBefore(i)}
										onupdate={(change) => Object.assign(d, change)} onready={(ok) => (readyKeys[d.key] = ok)}
										onstart={() => start(d.key)} onwantdata={() => selectStage('data')}
										ongrab={(e) => order.grab(e, d.key)} onnudge={(e) => order.nudge(e, i, drafts.length)}
										onretype={() => { editingKey = d.key; picking = true; }}
										onremove={() => (drafts = drafts.filter((x) => x.key !== d.key))} />
								{/if}
							</div>
						{/each}
					</div>
				{/if}
				{#if picking}
					<RecipePicker {recipes} change={editingKey !== null} drops={dropsOf} moves={movesOf} onchoose={chooseRecipe} onclose={closePicker} />
				{:else if canRun}
					<div class="row wrap">
						<button class="btn add" data-testid="add-step" onclick={() => { editingKey = null; picking = true; }}><Icon name="plus" /> Add training step</button>
						{#if drafts.length > 1}
							<button class="btn primary" data-testid="start-all" disabled={!canStartAll} onclick={() => start()}>{starting !== null ? 'Starting...' : `Start all ${drafts.length} steps`}</button>
							<span class="muted small">{canStartAll || starting !== null ? 'They run one after the other; a step that uses the result of another waits for it.' : 'Every step needs a complete plan first; see the marked steps.'}</span>
						{/if}
						<span class="spacer"></span>
						{#if comparable.length > 1}<a class="btn ghost" data-testid="compare-steps" href="#/compare?a={comparable.at(-2)!.id}&b={comparable.at(-1)!.id}"><Icon name="chart" /> Compare steps</a>{/if}
					</div>
				{/if}
			</section>
		{:else if view === 'evaluate'}
			<section class="stack" data-help="training.evaluate">
				<div class="row"><h2>Evaluate</h2><Info topic="training.evaluate" /></div>
				{#if checkpoints.length}
					<CheckpointTable {checkpoints} from={trainRuns.length > 1 ? (c) => `step ${numberOfRun(c.run_id)}` : undefined} ondeleted={checkpointGone} />
				{:else}
					<p class="muted">No checkpoint yet. Finish a training step first; evaluation scores that MS-SWIFT logs appear here.</p>
				{/if}
			</section>
		{:else}
			<section class="stack" data-help="training.release">
				<div class="row"><h2>Release</h2><Info topic="training.release" /></div>
				{#if !canPublish}
					<p class="muted">{ro ? 'This training belongs to another account, and this account may only read it.' : 'This account may not publish models to chat.'}</p>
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
								<select bind:value={releaseCheckpoint} data-testid="export-checkpoint">{#each releaseCheckpoints as c (c.path)}<option value={c.path} title={c.path}>{checkpointName(c.path)}{c.lotse?.modules?.length ? ' (changed by Lotse)' : c.best ? ' (best)' : ''}</option>{/each}</select>
							</label>
							{@const changed = releaseCheckpoints.find((c) => c.path === releaseCheckpoint)?.lotse}
							{#if changed?.modules?.length}<p class="small muted" data-testid="export-lotse-note">{changed.text ?? 'Lotse changed this checkpoint after training; it is the result of the step. Its evaluation values are from before the change: evaluate it again to compare.'}</p>{/if}
						{/if}
					</div>
					<form class="card export" onsubmit={(e) => { e.preventDefault(); void startExport(); }}>
						<div class="row wrap">
							<div class="fld grow" data-help="export.name"><label class="field"><span>Model name</span>
								<input bind:value={exportName} data-testid="export-name" placeholder="model-name" autocomplete="off" spellcheck="false" aria-describedby="export-check" />
							</label><Info corner topic="export.name" /></div>
							<div class="fld quant" data-help="export.quantization"><label class="field"><span>Quantization</span>
								<select bind:value={exportQuantization} data-testid="export-quantization">
									{#each quantizations as quantization}<option value={quantization}>{quantization}</option>{/each}
								</select>
							</label><Info corner topic="export.quantization" /></div>
							<div class="fld template" data-help="export.template"><label class="field"><span>Template (optional)</span>
								<input bind:value={exportTemplate} data-testid="export-template" placeholder="MS-SWIFT template (default from checkpoint)" autocomplete="off" spellcheck="false" />
							</label><Info corner topic="export.template" /></div>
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
						{#each allExports ? newestExports : newestExports.slice(0, LAST) as r (r.id)}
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
						{#if newestExports.length > LAST}<div><button class="link small" type="button" aria-expanded={allExports} onclick={() => (allExports = !allExports)}>{allExports ? 'Show the latest only' : `Show all ${newestExports.length} exports`}</button></div>{/if}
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

<svelte:window onkeydown={(e) => { if (e.key === 'Escape' && !document.querySelector('dialog[open]')) { if (picking) closePicker(); if (infoStage) infoStage = null; if (selectedRun) selectedRun = null; } }} />

<style>
	.stack { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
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
	.title-row { display: flex; gap: 4px; align-items: center; }
	.title-input { width: auto; min-width: 0; flex: 0 1 auto; }
	.grow { flex: 1; min-width: 160px; }
	.quant { flex: 0 1 130px; min-width: 120px; }
	.now { margin: -8px 0 0; }
	.fold { justify-self: start; color: var(--muted); }
	.template { flex: 0 1 190px; min-width: 150px; }
	.add { justify-self: start; border-style: dashed; }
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
