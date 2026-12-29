<script lang="ts">
	import { onMount, tick, untrack } from 'svelte';
	import { api, ACTIVE, type Checkpoint, type Dataset, type EvaluationRun, type Models, type Run } from '../../lib/api';
	import { app, can, Loader } from '../../lib/app.svelte';
	import { checkpointName, hashQuery, isTraining, num, runDetail, runTitle, usableFor, withOwner } from '../../lib/util';
	import { projectName } from '../../lib/app.svelte';
	import { argument, grouped, signed, verdict, type Comparison, type Step } from '../../lib/evaluations';
	import { List } from '../../lib/list.svelte';
	import DatasetField from '../../lib/DatasetField.svelte';
	import EvaluationList from '../../lib/EvaluationList.svelte';
	import Info from '../../lib/Info.svelte';
	import ListSearch from '../../lib/ListSearch.svelte';
	import Pager from '../../lib/Pager.svelte';
	import RunBlock from '../../lib/RunBlock.svelte';
	import Section from '../../lib/Section.svelte';
	import Loading from '../../lib/Loading.svelte';
	import StepComparison from '../../lib/StepComparison.svelte';
	import Owner from '../../lib/Owner.svelte';
	import Offer from '../../lib/Offer.svelte';

	let m = $state<Models | null>(null);
	let runs = $state<Run[]>([]);
	let evals = $state<EvaluationRun[]>([]);
	let datasets = $state<Dataset[]>([]);
	let openEval = $state<string | null>(null);
	let evalCheckpoint = $state('');
	let evalDatasets = $state<string[]>([]);
	let evalPrompts = $state('');
	let evalLimit = $state(20);
	let evalBase = $state(true);
	let evalCheckpointModel = $state(true);
	let evalBaseModel = $state('');
	let modelTarget = $state('');
	let modelBase = $state('');
	let modelDatasets = $state<string[]>([]);
	let modelPrompts = $state('');
	let modelLimit = $state(20);
	let modelError = $state('');
	let modelBusy = $state(false);
	let evalError = $state('');
	let evalBusy = $state(false);
	let timer: ReturnType<typeof setInterval> | undefined;

	const evaluableDatasets = $derived(datasets.filter((d) => !d.importable && d.status === 'ok' && !d.missing &&
		['text', 'text-label', 'messages', 'query-response'].includes(d.format ?? '')));
	// One evaluation gives one score: datasets scored by loss and those scored by answers go apart.
	const other = (chosen: string[]) => (d: Dataset) => {
		const first = evaluableDatasets.find((x) => String(x.id) === chosen[0]);
		return !first || (first.format === 'text') === (d.format === 'text') ? '' : d.format === 'text' ? 'text is scored by loss, apart' : 'answers are scored apart from text';
	};
	const dataGroups = (run?: Run | null) => {
		const all = evaluableDatasets.filter((d) => usableFor(d, run));
		const own = (d: Dataset) => run?.project != null && String(d.project ?? '') === String(run.project);
		return [{ name: 'This training', items: all.filter(own) }, { name: 'Other datasets', items: all.filter((d) => !own(d)) }];
	};
	const readableModels = $derived((m?.models ?? []).filter((x) => x.readable !== false));
	const modelEvals = $derived(evals.filter((e) => !(e.arguments as Record<string, unknown> | undefined)?.run_id));
	const groups = $derived.by(() => {
		const byRun = new Map<string, Checkpoint[]>();
		for (const cp of m?.checkpoints ?? []) {
			if (cp.run_id === undefined) continue;
			const key = String(cp.run_id);
			if (!byRun.has(key)) byRun.set(key, []);
			byRun.get(key)!.push(cp);
		}
		return [...byRun].map(([runId, checkpoints]) => {
			const run = runs.find((r) => String(r.id) === runId);
			return run ? {
				run,
				checkpoints: checkpoints.slice().sort((a, b) => (a.step ?? 0) - (b.step ?? 0)),
				evals: evals.filter((e) => String((e.arguments as { run_id?: string } | undefined)?.run_id ?? '') === runId),
			} : null;
		}).filter((g) => g !== null).sort((a, b) => String(b.run.created ?? '').localeCompare(String(a.run.created ?? '')));
	});
	// Three views: all steps, the newest first (of many, those with results or those still to be scored); the steps of one
	// training in their order, with their comparison; and all results, ranked per dataset across the steps.
	let only = $state<'all' | 'scored' | 'open'>('all');
	let view = $state<'step' | 'training' | 'dataset'>('step');
	const trainings = $derived.by(() => {
		const found = new Map<string, Step[]>();
		for (const p of app.projects) {
			const hidden = new Set((p.hidden?.train ?? []).map(String));
			// The numbers of the training's own page: its training steps, the oldest first.
			const steps = runs.filter((r) => String(r.project ?? '') === String(p.id) && isTraining(r) && !hidden.has(String(r.id)))
				.sort((a, b) => String(a.created ?? '').localeCompare(String(b.created ?? '')))
				.map((run, i) => ({ number: i + 1, run, checkpoints: [] as Checkpoint[], evals: [] as EvaluationRun[], ...groups.find((g) => g.run.id === run.id) }));
			if (steps.some((s) => s.checkpoints.length)) found.set(String(p.id), steps);
		}
		return [...found].map(([id, steps]) => ({ id, steps, project: app.projects.find((p) => String(p.id) === id)!, newest: steps.at(-1)?.run.created ?? '',
			results: steps.reduce((sum, s) => sum + s.evals.length, 0) })).sort((a, b) => b.newest.localeCompare(a.newest));
	});
	let pickedTraining = $state('');
	// Until one is chosen: the newest training with results.
	const training = $derived(trainings.find((t) => t.id === pickedTraining) ?? trainings.find((t) => t.results) ?? trainings[0]);
	const steps = new List(() => training?.steps ?? [], (s) => runTitle(s.run), 8);
	const stepEvals = $derived(groups.flatMap((g) => g.evals));
	const chosen = $derived(only === 'all' ? groups : groups.filter((g) => (g.evals.length > 0) === (only === 'scored')));
	function origin(ev: EvaluationRun) {
		const run = groups.find((g) => String(g.run.id) === argument(ev, 'run_id'))?.run;
		return run ? { text: [run.project != null ? projectName(run.project) : '', runTitle(run)].filter(Boolean).join(' · '), href: `#/jobs/${run.id}` } : null;
	}
	const list = new List(() => chosen, (g) => `${runTitle(g.run)} ${g.run.title ?? ''} ${runDetail(g.run)} ${g.run.id} ${g.run.project != null ? projectName(g.run.project) : ''} ${g.run.owner?.name ?? ''}`, 8);
	// Results are unfolded while there are few steps, and where an evaluation was just started.
	let turned = $state<string[]>([]);
	const unfolded = (id: string) => (view !== 'training' && groups.length <= 4) !== turned.includes(id);
	const turn = (id: string) => (turned = turned.includes(id) ? turned.filter((x) => x !== id) : [...turned, id]);
	function summary(g: { checkpoints: Checkpoint[]; evals: EvaluationRun[] }) {
		if (!g.checkpoints.length && !g.evals.length) return 'no checkpoint';
		const text = `${g.checkpoints.length} checkpoint${g.checkpoints.length === 1 ? '' : 's'}`;
		if (!g.evals.length) return `${text}, not evaluated yet`;
		const count = `${text}, ${g.evals.length} evaluation${g.evals.length === 1 ? '' : 's'}`;
		// The best result on the data that was used last.
		const group = grouped(g.evals).find((x) => x.best);
		if (!group?.best) return count;
		const { name, score, difference } = group.best;
		return `${count}, best ${name} with ${group.loss ? 'loss ' : ''}${num(score)} on ${group.name}${difference !== null ? ` (${signed(difference)}, ${verdict(group.best)}${group.best.better === null ? '' : ' than base'})` : ''}`;
	}

	const loader = new Loader(async () => {
		const [models, allRuns, allEvals, allDatasets] = await Promise.all([
			api.models(), api.runs(), api.evaluations(), api.datasets()
		]);
		runs = allRuns;
		evals = allEvals;
		datasets = allDatasets;
		m = models;
	}, () => m !== null);
	const load = loader.run;
	$effect(() => {
		if (readableModels.length && !readableModels.some((x) => x.path === modelTarget)) modelTarget = readableModels[0].path;
	});
	// A comparison needs two models: the base is another one than the model, when there is one.
	$effect(() => {
		if (readableModels.length && !readableModels.some((x) => x.path === modelBase))
			modelBase = readableModels.find((x) => x.path !== modelTarget)?.path ?? readableModels[0].path;
	});
	const sameModel = $derived(!!modelTarget && modelTarget === modelBase);
	function openForm(run: Run, checkpoints: Checkpoint[]) {
		const id = String(run.id);
		openEval = openEval === id ? null : id;
		evalError = '';
		evalPrompts = '';
		evalDatasets = [];
		if (openEval === id) {
			evalCheckpoint = checkpoints.at(-1)?.path ?? '';
			evalLimit = 20;
			evalBase = true;
			evalCheckpointModel = true;
			evalBaseModel = '';
		}
	}
	async function startEvaluation(run: Run) {
		const models: ('checkpoint' | 'base')[] = [];
		if (evalCheckpointModel) models.push('checkpoint');
		if (evalBase) models.push('base');
		if (!models.length || !evalCheckpoint) {
			evalError = 'Choose a checkpoint and at least one model.';
			return;
		}
		evalBusy = true;
		evalError = '';
		try {
			await api.evaluateCheckpoint({
				run_id: run.id, checkpoint: evalCheckpoint, models,
				...(evalBaseModel ? { base_model: evalBaseModel } : {}),
				...(evalDatasets.length ? { dataset_ids: evalDatasets } : { prompts: evalPrompts }),
				...(evalLimit ? { limit: Math.max(1, Number(evalLimit)) } : {}),
			});
			await load();
			if (!unfolded(String(run.id))) turn(String(run.id));
		} catch (e) {
			evalError = e instanceof Error ? e.message : String(e);
		} finally {
			evalBusy = false;
		}
	}
	async function startModelEvaluation() {
		if (!modelTarget || !modelBase) {
			modelError = 'Choose a model and a base model.';
			return;
		}
		if (sameModel) {
			modelError = 'Choose two different models: a model compared with itself has no difference.';
			return;
		}
		if (!modelDatasets.length && !modelPrompts.trim()) {
			modelError = 'Choose a dataset or provide prompts.';
			return;
		}
		modelBusy = true;
		modelError = '';
		try {
			await api.evaluateCheckpoint({
				model: modelTarget, base_model: modelBase, models: ['model', 'base'],
				...(modelDatasets.length ? { dataset_ids: modelDatasets } : { prompts: modelPrompts }),
				...(modelLimit ? { limit: Math.max(1, Number(modelLimit)) } : {}),
			});
			await load();
		} catch (e) {
			modelError = e instanceof Error ? e.message : String(e);
		} finally {
			modelBusy = false;
		}
	}
	// A checkpoint's Evaluate link opens the form of its step with that checkpoint: #/evaluation?run=ID&checkpoint=PATH.
	async function openWanted() {
		const query = hashQuery();
		const group = groups.find((g) => String(g.run.id) === query.get('run'));
		if (!group || group.run.read_only || !can('r.run')) return;
		only = 'all';
		view = 'step';
		list.reveal((g) => g === group);
		openForm(group.run, group.checkpoints);
		const path = query.get('checkpoint');
		if (path && group.checkpoints.some((c) => c.path === path)) evalCheckpoint = path;
		await showForm();
	}
	/** Opens the form of a step with the data and limit on which the other steps of its training were scored. */
	async function evaluateLike(step: Step, { group }: Comparison) {
		if (openEval !== String(step.run.id)) openForm(step.run, step.checkpoints);
		evalCheckpoint = (step.checkpoints.find((c) => c.best) ?? step.checkpoints.at(-1))?.path ?? '';
		// The very same data where it is still there; older results name only the dataset.
		const offered = evaluableDatasets.filter((d) => usableFor(d, step.run));
		const used = group.outcomes.map((o) => o.ev.arguments).map((a) => (a?.dataset_ids as string[] | undefined) ?? (a?.dataset_id ? [String(a.dataset_id)] : [])).find((ids) => ids.length);
		const ids = used ?? offered.filter((d) => d.name === group.name).slice(0, 1).map((d) => String(d.id));
		evalDatasets = ids.every((id) => offered.some((d) => String(d.id) === id)) ? ids : [];
		if (group.limit) evalLimit = group.limit;
		steps.reveal((s) => s.run.id === step.run.id);
		await showForm();
	}
	async function showForm() {
		await tick();
		const form = document.querySelector<HTMLElement>('[data-testid=evaluation-form]');
		form?.scrollIntoView({ block: 'center' });
		form?.querySelector<HTMLElement>('select')?.focus({ preventScroll: true });
	}
	// The link waits for the data and for the account's permissions: after a page reload either may come first.
	let wanted = $state(true);
	$effect(() => {
		if (!wanted || !m || !app.loaded) return;
		wanted = false;
		untrack(() => void openWanted());
	});
	onMount(() => {
		void load();
		timer = setInterval(() => {
			if (evals.some((e) => ACTIVE.includes(e.status))) void load();
		}, 3000);
		return () => clearInterval(timer);
	});
</script>

{#snippet block(g: Omit<Step, 'number'>, number?: number)}
	{@const id = String(g.run.id)}
	{#snippet results()}<EvaluationList evals={g.evals} ondeleted={load} />{/snippet}
	<RunBlock run={g.run} {number} summary={summary(g)} open={unfolded(id)} ontoggle={() => turn(id)} children={g.evals.length ? results : undefined}>
		{#snippet actions()}
			{#if can('r.run') && !g.run.read_only && g.checkpoints.length}<button class="btn" data-testid="evaluation-open" onclick={() => openForm(g.run, g.checkpoints)}>{openEval === id ? 'Close evaluation' : 'Evaluate checkpoint'}</button>{/if}
		{/snippet}
		{#snippet always()}
		{#if openEval === id}
			<form class="card eval-form" data-testid="evaluation-form" onsubmit={(e) => { e.preventDefault(); void startEvaluation(g.run); }}>
				<Owner item={g.run} acting="the evaluation belongs to that account." />
				<div class="row wrap">
					<label class="field"><span>Checkpoint</span>
						<select bind:value={evalCheckpoint} data-testid="evaluation-checkpoint">{#each g.checkpoints as c (c.path)}<option value={c.path} title={c.path}>{checkpointName(c.path)}{c.best ? ' (best)' : ''}</option>{/each}</select>
					</label>
					<div class="field data" role="group" aria-label="Datasets"><span>Datasets</span>
						<DatasetField title="Datasets to evaluate on" testid="evaluation-dataset" empty="Choose, or use prompts below" groups={dataGroups(g.run)} chosen={evalDatasets} reason={other(evalDatasets)} onchange={(ids) => (evalDatasets = ids)} />
					</div>
					<label class="field"><span>Base model</span>
						<select bind:value={evalBaseModel} data-testid="evaluation-base-model">
							<option value="">Checkpoint's base model</option>
							{#each readableModels as x (x.path)}<option value={x.path}>{x.path}</option>{/each}
						</select>
					</label>
					<label class="field limit"><span>{evalDatasets.length > 1 ? 'Limit for each' : 'Limit'}</span><input type="number" min="1" max="10000" bind:value={evalLimit} data-testid="evaluation-limit" /></label>
				</div>
				<div class="row wrap">
					<label class="check"><input type="checkbox" bind:checked={evalCheckpointModel} data-testid="evaluation-model-checkpoint" /> Checkpoint model</label>
					<label class="check"><input type="checkbox" bind:checked={evalBase} data-testid="evaluation-model-base" /> Base model</label>
				</div>
				{#if !evalDatasets.length}
					<label class="field"><span>Prompts (question | reference answer per line, or JSONL)</span>
						<textarea rows="4" bind:value={evalPrompts} data-testid="evaluation-prompts" placeholder="Which language? | VHDL"></textarea>
					</label>
				{/if}
				<div class="row wrap">
					<button class="btn primary" type="submit" data-testid="evaluation-start" disabled={evalBusy}>{evalBusy ? 'Starting...' : 'Run evaluation'}</button>
					{#if evalError}<span class="error" role="alert">{evalError}</span><Offer text={evalError} onchanged={() => (evalError = '')} />{/if}
				</div>
			</form>
		{/if}
		{/snippet}
	</RunBlock>
{/snippet}

<div class="page">
	<div>
		<div class="row"><h1>Evaluation</h1><Info topic="page.evaluation" /></div>
		<p class="muted">Score finished models on a dataset or on your own prompts, without training. Scores that a training step measures itself are in its Evaluate stage.</p>
	</div>
	{#if m === null}
		<Loading {loader} skeleton={{ kind: 'cards', rows: 2, lines: 3 }} />
	{:else}
		{#if can('r.run') || modelEvals.length}
		<Section title="Compare two research models" topic="evaluation.models" fold="evaluation-models" testid="evaluation-models">
		{#if can('r.run')}
		<form class="card eval-form" onsubmit={(e) => { e.preventDefault(); void startModelEvaluation(); }} data-testid="model-evaluation">
			<div class="row wrap">
				<label class="field"><span>Model</span>
					<select bind:value={modelTarget} data-testid="model-evaluation-target">{#each readableModels as x (x.path)}<option value={x.path}>{x.path}</option>{/each}</select>
				</label>
				<label class="field"><span>Base model</span>
					<select bind:value={modelBase} data-testid="model-evaluation-base">{#each readableModels as x (x.path)}<option value={x.path}>{x.path}</option>{/each}</select>
				</label>
				<div class="field data" role="group" aria-label="Datasets"><span>Datasets</span>
					<DatasetField title="Datasets to evaluate on" testid="model-evaluation-dataset" empty="Choose, or use prompts below" groups={dataGroups()} chosen={modelDatasets} reason={other(modelDatasets)} onchange={(ids) => (modelDatasets = ids)} />
				</div>
				<label class="field limit"><span>{modelDatasets.length > 1 ? 'Limit for each' : 'Limit'}</span><input type="number" min="1" max="10000" bind:value={modelLimit} data-testid="model-evaluation-limit" /></label>
			</div>
			{#if !modelDatasets.length}
				<label class="field"><span>Prompts (question | reference answer per line, or JSONL)</span>
					<textarea rows="3" bind:value={modelPrompts} data-testid="model-evaluation-prompts" placeholder="Which language? | VHDL"></textarea>
				</label>
			{/if}
			<div class="row wrap">
				<button class="btn primary" type="submit" data-testid="model-evaluation-start" disabled={modelBusy || !readableModels.length || sameModel}>{modelBusy ? 'Starting...' : 'Run evaluation'}</button>
				{#if sameModel}<span class="small muted" role="status" data-testid="model-evaluation-same">{readableModels.length > 1 ? 'Choose two different models.' : 'A comparison needs a second research model.'}</span>{/if}
				{#if modelError}<span class="error" role="alert">{modelError}</span><Offer text={modelError} onchanged={() => (modelError = '')} />{/if}
			</div>
		</form>
		{/if}
		{#if modelEvals.length}
			<div class="stack" data-testid="model-evaluations">
				<h3>Results</h3>
				<EvaluationList evals={modelEvals} models ondeleted={load} />
			</div>
		{/if}
		</Section>
		{/if}
		<Section title="Score the checkpoints of a training step" count={groups.length || ''} topic="evaluation.runs" testid="evaluation-runs">
		{#if !groups.length}
			<p class="muted">No checkpoint yet. Checkpoints of your training steps appear here, ready to be scored.</p>
		{:else}
		{#if stepEvals.length || trainings.length}
			<div class="seg views" role="group" aria-label="View" data-testid="evaluation-view">
				<button type="button" class:on={view === 'step'} aria-pressed={view === 'step'} onclick={() => (view = 'step')}>By training step</button>
				<button type="button" class:on={view === 'training'} aria-pressed={view === 'training'} onclick={() => (view = 'training')}>By training</button>
				<button type="button" class:on={view === 'dataset'} aria-pressed={view === 'dataset'} onclick={() => (view = 'dataset')}>Results by dataset ({stepEvals.length})</button>
			</div>
		{/if}
		{#if view === 'training' && training}
			<div class="stack" data-testid="evaluation-training">
				<label class="row small muted pick">Training
					<select data-testid="evaluation-training-choice" value={training.id} onchange={(e) => { pickedTraining = e.currentTarget.value; steps.wanted = 0; openEval = null; }}>
						{#each trainings as t (t.id)}<option value={t.id}>{withOwner(t.project)} ({t.steps.length} step{t.steps.length === 1 ? '' : 's'}, {t.results} evaluation{t.results === 1 ? '' : 's'})</option>{/each}
					</select>
				</label>
				{#each steps.shown as s (s.run.id)}{@render block(s, s.number)}{/each}
				<Pager list={steps} noun="steps" testid="evaluation-training-pages" />
				<h3 class="final">Final comparison of all steps</h3>
				<StepComparison steps={training.steps} onevaluate={can('r.run') ? evaluateLike : undefined} />
			</div>
		{:else if view === 'dataset' && stepEvals.length}
			<div data-testid="evaluation-ranking"><EvaluationList evals={stepEvals} from={origin} ondeleted={load} /></div>
		{:else}
		<ListSearch {list} noun="steps" testid="evaluation-search" always={groups.length > 8}>
			{#if stepEvals.length}<select class="only" aria-label="Which steps" data-testid="evaluation-only" bind:value={only} onchange={() => (list.wanted = 0)}>
				<option value="all">All steps</option><option value="scored">With results</option><option value="open">Not evaluated yet</option>
			</select>{/if}
		</ListSearch>
		{#if !chosen.length}<p class="muted small">{only === 'open' ? 'Every step has a result.' : 'No step has a result yet.'}</p>{/if}
		{#each list.shown as g (g.run.id)}{@render block(g)}
		{/each}
		<Pager {list} noun="steps" testid="evaluation-pages" />
		{/if}
		{/if}
		</Section>
	{/if}
</div>

<style>
	p { margin: 0; }
	.eval-form { display: grid; gap: 10px; padding: 12px; }
	.field { flex: 1 1 180px; }
	.data { display: grid; gap: 4px; align-content: start; flex-basis: 260px; font-size: 12px; color: var(--muted); }
	.limit { flex: 0 1 100px; }
	.views { justify-self: start; max-width: 100%; flex-wrap: wrap; }
	.only { width: auto; }
	.pick select { width: auto; max-width: 100%; min-width: 0; }
	.stack .final { margin-top: 8px; font-size: 14px; color: var(--text); }
	.check { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; }
	.stack { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
	.stack h3 { font-size: 13px; color: var(--muted); margin: 0; }
</style>
