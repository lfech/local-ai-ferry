<script lang="ts">
	import { onMount, tick, untrack } from 'svelte';
	import { api, ACTIVE, type Checkpoint, type Dataset, type EvaluationRun, type Models, type Run } from '../../lib/api';
	import { app, can, Loader } from '../../lib/app.svelte';
	import { checkpointName, hashQuery, num, runDetail, runTitle, usableFor } from '../../lib/util';
	import { projectName } from '../../lib/app.svelte';
	import { argument, grouped, signed, verdict } from '../../lib/evaluations';
	import { List } from '../../lib/list.svelte';
	import EvaluationList from '../../lib/EvaluationList.svelte';
	import Info from '../../lib/Info.svelte';
	import ListSearch from '../../lib/ListSearch.svelte';
	import Pager from '../../lib/Pager.svelte';
	import RunBlock from '../../lib/RunBlock.svelte';
	import Section from '../../lib/Section.svelte';
	import Loading from '../../lib/Loading.svelte';
	import Owner from '../../lib/Owner.svelte';
	import Offer from '../../lib/Offer.svelte';

	let m = $state<Models | null>(null);
	let runs = $state<Run[]>([]);
	let evals = $state<EvaluationRun[]>([]);
	let datasets = $state<Dataset[]>([]);
	let openEval = $state<string | null>(null);
	let evalCheckpoint = $state('');
	let evalDataset = $state('');
	let evalPrompts = $state('');
	let evalLimit = $state(20);
	let evalBase = $state(true);
	let evalCheckpointModel = $state(true);
	let evalBaseModel = $state('');
	let modelTarget = $state('');
	let modelBase = $state('');
	let modelDataset = $state('');
	let modelPrompts = $state('');
	let modelLimit = $state(20);
	let modelError = $state('');
	let modelBusy = $state(false);
	let evalError = $state('');
	let evalBusy = $state(false);
	let timer: ReturnType<typeof setInterval> | undefined;

	const evaluableDatasets = $derived(datasets.filter((d) => !d.importable && d.status === 'ok' && !d.missing &&
		['text', 'messages', 'query-response'].includes(d.format ?? '')));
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
	// Of many steps, those with results or those still to be scored; or all results, ranked per dataset across the steps.
	let only = $state<'all' | 'scored' | 'open'>('all');
	let ranked = $state(false);
	const stepEvals = $derived(groups.flatMap((g) => g.evals));
	const chosen = $derived(only === 'all' ? groups : groups.filter((g) => (g.evals.length > 0) === (only === 'scored')));
	function origin(ev: EvaluationRun) {
		const run = groups.find((g) => String(g.run.id) === argument(ev, 'run_id'))?.run;
		return run ? { text: [run.project != null ? projectName(run.project) : '', runTitle(run)].filter(Boolean).join(' · '), href: `#/jobs/${run.id}` } : null;
	}
	const list = new List(() => chosen, (g) => `${runTitle(g.run)} ${g.run.title ?? ''} ${runDetail(g.run)} ${g.run.id} ${g.run.project != null ? projectName(g.run.project) : ''} ${g.run.owner?.name ?? ''}`, 8);
	// Results are unfolded while there are few steps, and where an evaluation was just started.
	let turned = $state<string[]>([]);
	const unfolded = (id: string) => (groups.length <= 4) !== turned.includes(id);
	const turn = (id: string) => (turned = turned.includes(id) ? turned.filter((x) => x !== id) : [...turned, id]);
	function summary(g: { checkpoints: Checkpoint[]; evals: EvaluationRun[] }) {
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
		evalDataset = '';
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
				...(evalDataset ? { dataset_id: evalDataset } : { prompts: evalPrompts }),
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
		if (!modelDataset && !modelPrompts.trim()) {
			modelError = 'Choose a dataset or provide prompts.';
			return;
		}
		modelBusy = true;
		modelError = '';
		try {
			await api.evaluateCheckpoint({
				model: modelTarget, base_model: modelBase, models: ['model', 'base'],
				...(modelDataset ? { dataset_id: modelDataset } : { prompts: modelPrompts }),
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
		ranked = false;
		list.reveal((g) => g === group);
		openForm(group.run, group.checkpoints);
		const path = query.get('checkpoint');
		if (path && group.checkpoints.some((c) => c.path === path)) evalCheckpoint = path;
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

<div class="page">
	<div>
		<div class="row"><h1>Evaluation</h1><Info topic="page.evaluation" /></div>
		<p class="muted">Score finished models on a dataset or on your own prompts, without training. Scores that a training step measures itself are in its Evaluate stage.</p>
	</div>
	{#if m === null}
		<Loading {loader} />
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
				<label class="field"><span>Dataset</span>
					<select bind:value={modelDataset} data-testid="model-evaluation-dataset">
						<option value="">Use prompts below</option>
						{#each evaluableDatasets.filter((d) => usableFor(d)) as d (d.id)}<option value={String(d.id)}>{d.name}{#if d.format}{' '}({d.format}){/if}</option>{/each}
					</select>
				</label>
				<label class="field limit"><span>Limit</span><input type="number" min="1" max="10000" bind:value={modelLimit} data-testid="model-evaluation-limit" /></label>
			</div>
			{#if !modelDataset}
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
		{#if stepEvals.length}
			<div class="seg view" role="group" aria-label="View" data-testid="evaluation-view">
				<button type="button" class:on={!ranked} aria-pressed={!ranked} onclick={() => (ranked = false)}>By training step</button>
				<button type="button" class:on={ranked} aria-pressed={ranked} onclick={() => (ranked = true)}>Results by dataset ({stepEvals.length})</button>
			</div>
		{/if}
		{#if ranked && stepEvals.length}
			<div data-testid="evaluation-ranking"><EvaluationList evals={stepEvals} from={origin} ondeleted={load} /></div>
		{:else}
		<ListSearch {list} noun="steps" testid="evaluation-search" always={groups.length > 8}>
			{#if stepEvals.length}<select class="only" aria-label="Which steps" data-testid="evaluation-only" bind:value={only} onchange={() => (list.wanted = 0)}>
				<option value="all">All steps</option><option value="scored">With results</option><option value="open">Not evaluated yet</option>
			</select>{/if}
		</ListSearch>
		{#if !chosen.length}<p class="muted small">{only === 'open' ? 'Every step has a result.' : 'No step has a result yet.'}</p>{/if}
		{#each list.shown as g (g.run.id)}
			{@const id = String(g.run.id)}
			{#snippet results()}<EvaluationList evals={g.evals} ondeleted={load} />{/snippet}
			<RunBlock run={g.run} summary={summary(g)} open={unfolded(id)} ontoggle={() => turn(id)} children={g.evals.length ? results : undefined}>
				{#snippet actions()}
					{#if can('r.run') && !g.run.read_only}<button class="btn" data-testid="evaluation-open" onclick={() => openForm(g.run, g.checkpoints)}>{openEval === id ? 'Close evaluation' : 'Evaluate checkpoint'}</button>{/if}
				{/snippet}
				{#snippet always()}
				{#if openEval === id}
					<form class="card eval-form" data-testid="evaluation-form" onsubmit={(e) => { e.preventDefault(); void startEvaluation(g.run); }}>
						<Owner item={g.run} acting="the evaluation belongs to that account." />
						<div class="row wrap">
							<label class="field"><span>Checkpoint</span>
								<select bind:value={evalCheckpoint} data-testid="evaluation-checkpoint">{#each g.checkpoints as c (c.path)}<option value={c.path} title={c.path}>{checkpointName(c.path)}{c.best ? ' (best)' : ''}</option>{/each}</select>
							</label>
							<label class="field"><span>Dataset</span>
								<select bind:value={evalDataset} data-testid="evaluation-dataset">
									<option value="">Use prompts below</option>
									{#each evaluableDatasets.filter((d) => usableFor(d, g.run)) as d (d.id)}<option value={String(d.id)}>{d.name}{#if d.source && d.source !== 'upload'}{' '}({d.source}){/if}</option>{/each}
								</select>
							</label>
							<label class="field"><span>Base model</span>
								<select bind:value={evalBaseModel} data-testid="evaluation-base-model">
									<option value="">Checkpoint's base model</option>
									{#each readableModels as x (x.path)}<option value={x.path}>{x.path}</option>{/each}
								</select>
							</label>
							<label class="field limit"><span>Limit</span><input type="number" min="1" max="10000" bind:value={evalLimit} data-testid="evaluation-limit" /></label>
						</div>
						<div class="row wrap">
							<label class="check"><input type="checkbox" bind:checked={evalCheckpointModel} data-testid="evaluation-model-checkpoint" /> Checkpoint model</label>
							<label class="check"><input type="checkbox" bind:checked={evalBase} data-testid="evaluation-model-base" /> Base model</label>
						</div>
						{#if !evalDataset}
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
	.limit { flex: 0 1 100px; }
	.view { justify-self: start; max-width: 100%; flex-wrap: wrap; }
	.only { width: auto; }
	.check { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; }
	.stack { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
	.stack h3 { font-size: 13px; color: var(--muted); margin: 0; }
</style>
