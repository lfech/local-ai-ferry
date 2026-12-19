<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { api, ACTIVE, type Checkpoint, type Dataset, type EvaluationRun, type Models, type Run } from '../../lib/api';
	import { fail } from '../../lib/app.svelte';
	import { evalLabel, num, runTitle, when } from '../../lib/util';
	import Icon from '../../lib/Icon.svelte';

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
	let evalError = $state('');
	let evalBusy = $state(false);
	let repeating = $state<string | null>(null);
	let deleting = $state<string | null>(null);
	let deletingCheckpoint = $state<string | null>(null);
	async function removeCheckpoint(c: Checkpoint) {
		if (!confirm(`Delete checkpoint ${c.path}?`)) return;
		deletingCheckpoint = c.path;
		try {
			await api.deleteCheckpoint(c.path);
			await load();
		} catch (e) { fail(e); } finally { deletingCheckpoint = null; }
	}
	async function removeEvaluation(ev: EvaluationRun) {
		if (!confirm(`Delete evaluation job ${ev.id}?`)) return;
		deleting = String(ev.id);
		try {
			await api.deleteRun(ev.id);
			await load();
		} catch (e) { fail(e); } finally { deleting = null; }
	}
	let timer: ReturnType<typeof setInterval> | undefined;

	const keys = $derived([...new Set((m?.checkpoints ?? []).flatMap((c) => Object.keys(c.eval ?? {})))]);
	const evaluableDatasets = $derived(datasets.filter((d) => !d.importable && d.status === 'ok' && !d.missing));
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
	async function repeat(c: Checkpoint) {
		if (c.run_id === undefined) return;
		repeating = c.path;
		try {
			const next = await api.repeat(c.run_id);
			await goto(`#/jobs/${next.id}`);
		} catch (e) {
			fail(e);
		} finally {
			repeating = null;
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
	<h1>Checkpoints</h1>
	<p class="muted">Each training run with its model, datasets, checkpoints and evaluation results. Evaluate a checkpoint and its base model on a dataset or your own prompts.</p>
	{#if m === null}
		<div class="muted">Loading...</div>
	{:else if !groups.length}
		<p class="muted">No checkpoint yet.</p>
	{:else}
		{#each groups as group (group!.run.id)}
			{@const g = group!}
			{@const meta = runMeta(g.run)}
			<section class="card run-block">
				<div class="row wrap headrow">
					<div>
						<strong>{runTitle(g.run)}{#if g.run.title && g.run.title !== runTitle(g.run)} <span class="muted">· {g.run.title}</span>{/if}</strong>
						<div class="small muted">Job <span class="mono">{g.run.id}</span> · {meta.date} · Model <span class="mono">{meta.model}</span> · Data {meta.data}</div>
					</div>
					<span class="spacer"></span>
					<a class="btn ghost" href="#/jobs/{g.run.id}">Job</a>
					<button class="btn" data-testid="evaluation-open" onclick={() => openForm(g.run, g.checkpoints)}>{openEval === String(g.run.id) ? 'Close evaluation' : 'Evaluate checkpoint'}</button>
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
							{#if evalError}<span class="error" role="alert">{evalError}</span>{/if}
						</div>
					</form>
				{/if}

				<div class="card" style="padding:0;overflow-x:auto">
					<table>
						<thead><tr><th>Checkpoint</th><th>Step</th><th>Epoch</th><th>Train loss</th><th>Train token acc</th><th>Learning rate</th><th>Grad norm</th>{#each keys as k}<th>{evalLabel(k)}</th>{/each}<th>Eval step</th><th>Eval time</th><th>Eval samples/s</th><th>Evaluation data</th><th></th></tr></thead>
						<tbody>
							{#each g.checkpoints as c (c.path)}
								<tr>
									<td class="mono checkpoint-path">{c.path}</td><td>{c.step ?? ''}</td><td>{num(c.epoch ?? undefined)}</td>
									<td>{num(c.train_loss ?? undefined)}</td><td>{num(c.token_acc ?? undefined)}</td>
									<td>{num(c.lr ?? undefined)}</td><td>{num(c.grad_norm ?? undefined)}</td>
									{#each keys as k}<td>{c.eval?.[k] !== undefined ? num(c.eval[k]) : ''}</td>{/each}
									<td>{c.eval_step ?? ''}</td><td>{c.eval_runtime != null ? num(c.eval_runtime) + ' s' : ''}</td>
									<td>{num(c.eval_samples_per_second ?? undefined)}</td><td>{c.evaluation_source ?? ''}</td>
									<td class="actions">{#if c.run_id !== undefined}<a href="#/jobs/{c.run_id}">Job</a> <button class="btn ghost" disabled={repeating === c.path} data-testid="evaluation-repeat" onclick={() => repeat(c)}>{repeating === c.path ? 'Repeating...' : 'Repeat'}</button>{/if}
										<button class="btn ghost icon-btn danger" title="Delete checkpoint" aria-label="Delete checkpoint {c.path}" data-testid="checkpoint-delete" disabled={deletingCheckpoint === c.path} onclick={() => removeCheckpoint(c)}><Icon name="trash" /></button></td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>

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
									{#if ['succeeded', 'failed', 'cancelled'].includes(ev.status)}
										<button class="btn ghost icon-btn danger" title="Delete evaluation" aria-label="Delete evaluation {ev.id}" data-testid="evaluation-delete" disabled={deleting === String(ev.id)} onclick={() => removeEvaluation(ev)}><Icon name="trash" /></button>
									{/if}
								</div>
								{#if ev.result}
									<div class="row wrap">
										{#each Object.entries(ev.result.models) as [kind, res] (kind)}
											<div class="card model-score">
												<strong>{kind === 'checkpoint' ? 'Checkpoint' : 'Base model'}</strong>
												{#if res.ok}
													<div>score {num(res.score)} · {res.samples ?? 0} samples</div>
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
</div>

<style>
	.run-block { display: grid; gap: 12px; }
	.headrow { align-items: center; }
	.eval-form { display: grid; gap: 10px; padding: 12px; }
	.field { flex: 1 1 180px; }
	.check { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; }
	.checkpoint-path { white-space: nowrap; }
	.icon-btn { padding: 4px 5px; }
	.actions { white-space: nowrap; }
	.stack { display: grid; gap: 8px; }
	.stack h3 { font-size: 13px; color: var(--muted); margin: 0; }
	.eval-result { display: grid; gap: 8px; }
	.model-score { display: grid; gap: 4px; padding: 10px; }
</style>
