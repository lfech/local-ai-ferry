<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { api, type Checkpoint, type Models, type Run } from '../../lib/api';
	import { can, fail } from '../../lib/app.svelte';
	import { evalLabel, num, runTitle, when } from '../../lib/util';
	import Icon from '../../lib/Icon.svelte';

	let m = $state<Models | null>(null);
	let runs = $state<Run[]>([]);
	let repeating = $state<string | null>(null);
	let deletingCheckpoint = $state<string | null>(null);

	const keys = $derived([...new Set((m?.checkpoints ?? []).flatMap((c) => Object.keys(c.eval ?? {})))]);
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
			return run ? { run, checkpoints: checkpoints.slice().sort((a, b) => (a.step ?? 0) - (b.step ?? 0)) } : null;
		}).filter(Boolean).sort((a, b) => String(b!.run.created ?? '').localeCompare(String(a!.run.created ?? '')));
	});

	async function load() {
		const [models, allRuns] = await Promise.all([api.models(), api.runs()]);
		m = models;
		runs = allRuns;
	}
	function runMeta(run: Run) {
		const model = run.model?.split('/').pop() || '—';
		const data = (run.datasets ?? []).map((d) => d.name).filter(Boolean).join(', ') || '—';
		return { date: when(run.created), model, data };
	}
	async function removeCheckpoint(c: Checkpoint) {
		if (!confirm(`Delete checkpoint ${c.path}?`)) return;
		deletingCheckpoint = c.path;
		try {
			await api.deleteCheckpoint(c.path);
			await load();
		} catch (e) { fail(e); } finally { deletingCheckpoint = null; }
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
	});
</script>

<div class="page">
	<h1>Checkpoints</h1>
	<p class="muted">Each training run with its model, datasets, checkpoints and training/evaluation statistics. For evaluating a checkpoint or a model against a base model, use the Evaluation page.</p>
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
						<div class="small muted">{#if g.run.owner}{g.run.owner.name} · {/if}Job <span class="mono">{g.run.id}</span> · {meta.date} · Model <span class="mono">{meta.model}</span> · Data {meta.data}</div>
					</div>
					<span class="spacer"></span>
					<a class="btn ghost" href="#/jobs/{g.run.id}">Job</a>
					{#if can('r.run') && !g.run.read_only}<a class="btn ghost" href="#/evaluation">Evaluate</a>{/if}
				</div>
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
									<td class="actions">{#if c.run_id !== undefined}<a href="#/jobs/{c.run_id}">Job</a> {#if can('r.run') && !c.read_only}<button class="btn ghost" disabled={repeating === c.path} data-testid="evaluation-repeat" onclick={() => repeat(c)}>{repeating === c.path ? 'Repeating...' : 'Repeat'}</button>{/if}{/if}
										{#if !c.read_only && can('r.run')}<button class="btn ghost icon-btn danger" title="Delete checkpoint" aria-label="Delete checkpoint {c.path}" data-testid="checkpoint-delete" disabled={deletingCheckpoint === c.path} onclick={() => removeCheckpoint(c)}><Icon name="trash" /></button>{/if}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			</section>
		{/each}
	{/if}
</div>

<style>
	.run-block { display: grid; gap: 12px; }
	.headrow { align-items: center; }
	.checkpoint-path { white-space: nowrap; }
	.icon-btn { padding: 4px 5px; }
	.actions { white-space: nowrap; }
</style>
