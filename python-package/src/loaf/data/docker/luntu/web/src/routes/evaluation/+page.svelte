<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { api, ACTIVE, type Checkpoint, type Dataset, type EvaluationRun, type Models, type Run } from '../../lib/api';
	import { can, fail } from '../../lib/app.svelte';
	import { num, runTitle, when } from '../../lib/util';
	import Icon from '../../lib/Icon.svelte';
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
	let deleting = $state<string | null>(null);
	async function removeEvaluation(ev: EvaluationRun) {
		if (!confirm(`Delete evaluation job ${ev.id}?`)) return;
		deleting = String(ev.id);
		try {
			await api.deleteRun(ev.id);
			await load();
		} catch (e) { fail(e); } finally { deleting = null; }
	}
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
		}).filter(Boolean).sort((a, b) => String(b!.run.created ?? '').localeCompare(String(a!.run.created ?? '')));
	});

	async function load() {
		const [models, allRuns, allEvals, allDatasets] = await Promise.all([
			api.models(), api.runs(), api.evaluations(), api.datasets()
		]);
		m = models;
		runs = allRuns;
		evals = allEvals;
		datasets = allDatasets;
	}
	function runMeta(run: Run) {
		const model = run.model?.split('/').pop() || '—';
		const data = (run.datasets ?? []).map((d) => d.name).filter(Boolean).join(', ') || '—';
		return { date: when(run.created), model, data };
	}
	$effect(() => {
		if (readableModels.length && !readableModels.some((x) => x.path === modelTarget)) modelTarget = readableModels[0].path;
	});
	$effect(() => {
		if (readableModels.length && !readableModels.some((x) => x.path === modelBase)) modelBase = readableModels[0].path;
	});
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
	onMount(() => {
		load().catch(fail);
		timer = setInterval(() => {
			if (evals.some((e) => ACTIVE.includes(e.status))) load().catch(() => {});
		}, 3000);
		return () => clearInterval(timer);
	});
</script>

<div class="page">
	<h1>Evaluation</h1>
	<p class="muted">Evaluate a checkpoint or a research/generated model against an optional selectable base model on a PT or SFT JSONL dataset or your own prompts. The simple training-time evaluation stays in each training's Evaluate stage.</p>
	{#if m === null}
		<div class="muted">Loading...</div>
	{:else}
		{#if can('r.run')}
		<form class="card eval-form" onsubmit={(e) => { e.preventDefault(); void startModelEvaluation(); }} data-testid="model-evaluation">
			<strong>Evaluate a research / generated model</strong>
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
						{#each evaluableDatasets as d (d.id)}<option value={String(d.id)}>{d.name}{#if d.format} ({d.format}){/if}</option>{/each}
					</select>
				</label>
				<label class="field"><span>Limit</span><input type="number" min="1" max="10000" bind:value={modelLimit} data-testid="model-evaluation-limit" /></label>
			</div>
			{#if !modelDataset}
				<label class="field"><span>Prompts (question | reference answer per line, or JSONL)</span>
					<textarea rows="3" bind:value={modelPrompts} data-testid="model-evaluation-prompts" placeholder="Which language? | VHDL"></textarea>
				</label>
			{/if}
			<div class="row wrap">
				<button class="btn primary" type="submit" data-testid="model-evaluation-start" disabled={modelBusy || !readableModels.length}>{modelBusy ? 'Starting...' : 'Run evaluation'}</button>
				{#if modelError}<span class="error" role="alert">{modelError}</span><Offer text={modelError} onchanged={() => (modelError = '')} />{/if}
			</div>
		</form>
		{/if}
		{#if !groups.length}
			<p class="muted">No checkpoint yet.</p>
		{:else}
		{#each groups as group (group!.run.id)}
			{@const g = group!}
			{@const meta = runMeta(g.run)}
			<section class="card run-block">
				<div class="row wrap headrow">
					<div>
						<strong>{runTitle(g.run)}{#if g.run.title && g.run.title !== runTitle(g.run)} <span class="muted">· {g.run.title}</span>{/if}</strong>
						<div class="small muted">{#if g.run.owner}{g.run.owner.name} · {/if}Job <span class="mono">{g.run.id}</span> · {meta.date} · Model <span class="mono">{meta.model}</span> · Data {meta.data}</div>
					</div>
					<span class="spacer"></span>
					<a class="btn ghost" href="#/jobs/{g.run.id}">Job</a>
					{#if can('r.run') && !g.run.read_only}<button class="btn" data-testid="evaluation-open" onclick={() => openForm(g.run, g.checkpoints)}>{openEval === String(g.run.id) ? 'Close evaluation' : 'Evaluate checkpoint'}</button>{/if}
				</div>

				{#if openEval === String(g.run.id)}
					<form class="card eval-form" onsubmit={(e) => { e.preventDefault(); void startEvaluation(g.run); }}>
						<div class="row wrap">
							<label class="field"><span>Checkpoint</span>
								<select bind:value={evalCheckpoint} data-testid="evaluation-checkpoint">{#each g.checkpoints as c (c.path)}<option value={c.path}>step {c.step ?? ''} · {c.path}</option>{/each}</select>
							</label>
							<label class="field"><span>Dataset</span>
								<select bind:value={evalDataset} data-testid="evaluation-dataset">
									<option value="">Use prompts below</option>
									{#each evaluableDatasets as d (d.id)}<option value={String(d.id)}>{d.name}{#if d.source && d.source !== 'upload'} ({d.source}){/if}</option>{/each}
								</select>
							</label>
							<label class="field"><span>Base model</span>
								<select bind:value={evalBaseModel} data-testid="evaluation-base-model">
									<option value="">Checkpoint's base model</option>
									{#each readableModels as x (x.path)}<option value={x.path}>{x.path}</option>{/each}
								</select>
							</label>
							<label class="field"><span>Limit</span><input type="number" min="1" max="10000" bind:value={evalLimit} data-testid="evaluation-limit" /></label>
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

				{#if g.evals.length}
					<div class="stack">
						<h3>Evaluation runs</h3>
						{#each g.evals as ev (ev.id)}
							<div class="card eval-result" data-testid="evaluation-result">
								<div class="row wrap">
									<strong>Evaluation</strong>
									<span class="pill {ev.status}">{ev.status}</span>
									{#if ev.error}<span class="error">{ev.error}</span>{/if}
									<span class="spacer"></span>
									<span class="small muted">{ev.arguments?.['dataset_name'] as string ?? ''}{#if ev.result?.dataset?.type} · {ev.result.dataset.type}{/if}{#if ev.result?.dataset?.limit} · limit {ev.result.dataset.limit}{/if}</span>
									{#if ['succeeded', 'failed', 'cancelled'].includes(ev.status) && !ev.read_only && can('r.run')}
										<button class="btn ghost icon-btn danger" title="Delete evaluation" aria-label="Delete evaluation {ev.id}" data-testid="evaluation-delete" disabled={deleting === String(ev.id)} onclick={() => removeEvaluation(ev)}><Icon name="trash" /></button>
									{/if}
								</div>
								{#if ev.result}
									<div class="row wrap">
										{#each Object.entries(ev.result.models) as [kind, res] (kind)}
											<div class="card model-score">
												<strong>{kind === 'checkpoint' ? 'Checkpoint' : kind === 'model' ? 'Model' : 'Base model'}</strong>
												{#if res.ok}
													<div>{ev.result?.dataset?.type === 'text' ? 'mean loss' : 'score'} {num(res.score)} · {res.samples ?? 0} samples</div>
													<div class="row wrap">{#each Object.entries(res.scores ?? {}) as [name, value]}<span class="pill">{name} {num(value)}</span>{/each}</div>
												{:else}<div class="error small">{res.error}</div>{/if}
											</div>
										{/each}
										{#if ev.result.difference != null}<div class="card model-score"><strong>Difference</strong><div>{num(ev.result.difference)}</div></div>{/if}
									</div>
								{:else if ev.phase && ACTIVE.includes(ev.status)}<div class="small muted">{ev.phase}</div>{/if}
							</div>
						{/each}
					</div>
				{/if}
			</section>
		{/each}
		{/if}
		{#if modelEvals.length}
			<section class="stack" data-testid="model-evaluations">
				<h2>Model evaluations</h2>
				{#each modelEvals as ev (ev.id)}
					<div class="card eval-result" data-testid="evaluation-result">
						<div class="row wrap">
							<strong>{(ev.arguments?.['model'] as string) ?? 'Model'}</strong>{#if ev.owner} <span class="muted small">{ev.owner.name}</span>{/if}
							<span class="muted">vs</span>
							<span class="mono">{(ev.arguments?.['base_model'] as string) ?? '—'}</span>
							<span class="pill {ev.status}">{ev.status}</span>
							{#if ev.error}<span class="error">{ev.error}</span>{/if}
							<span class="spacer"></span>
							<span class="small muted">{ev.arguments?.['dataset_name'] as string ?? ''}{#if ev.result?.dataset?.type} · {ev.result.dataset.type}{/if}{#if ev.result?.dataset?.limit} · limit {ev.result.dataset.limit}{/if}</span>
							{#if ['succeeded', 'failed', 'cancelled'].includes(ev.status) && !ev.read_only && can('r.run')}
								<button class="btn ghost icon-btn danger" title="Delete evaluation" aria-label="Delete evaluation {ev.id}" disabled={deleting === String(ev.id)} onclick={() => removeEvaluation(ev)}><Icon name="trash" /></button>
							{/if}
						</div>
						{#if ev.result}
							<div class="row wrap">
								{#each Object.entries(ev.result.models) as [kind, res] (kind)}
									<div class="card model-score">
										<strong>{kind === 'model' ? 'Model' : 'Base model'}</strong>
										{#if res.ok}
											<div>{ev.result?.dataset?.type === 'text' ? 'mean loss' : 'score'} {num(res.score)} · {res.samples ?? 0} samples</div>
											<div class="row wrap">{#each Object.entries(res.scores ?? {}) as [name, value]}<span class="pill">{name} {num(value)}</span>{/each}</div>
										{:else}<div class="error small">{res.error}</div>{/if}
									</div>
								{/each}
								{#if ev.result.difference != null}<div class="card model-score"><strong>Difference</strong><div>{num(ev.result.difference)}{ev.result.dataset?.type === 'text' ? ' (lower is better)' : ''}</div></div>{/if}
							</div>
						{:else if ev.phase && ACTIVE.includes(ev.status)}<div class="small muted">{ev.phase}</div>{/if}
					</div>
				{/each}
			</section>
		{/if}
	{/if}
</div>

<style>
	.run-block { display: grid; gap: 12px; }
	.headrow { align-items: center; }
	.eval-form { display: grid; gap: 10px; padding: 12px; }
	.field { flex: 1 1 180px; }
	.check { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; }
	.checkpoint-path { white-space: nowrap; }
	.actions { white-space: nowrap; }
	.stack { display: grid; gap: 8px; }
	.stack h3 { font-size: 13px; color: var(--muted); margin: 0; }
	.eval-result { display: grid; gap: 8px; }
	.model-score { display: grid; gap: 4px; padding: 10px; }
</style>
