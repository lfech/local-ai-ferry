<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { api, type Checkpoint, type Models, type Run } from '../../lib/api';
	import { can, fail, Loader } from '../../lib/app.svelte';
	import { repeatRun } from '../../lib/actions';
	import { runTitle, when } from '../../lib/util';
	import CheckpointTable from '../../lib/CheckpointTable.svelte';
	import Loading from '../../lib/Loading.svelte';
	import Owner from '../../lib/Owner.svelte';

	let m = $state<Models | null>(null);
	let runs = $state<Run[]>([]);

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
		}).filter((g) => g !== null).sort((a, b) => String(b.run.created ?? '').localeCompare(String(a.run.created ?? '')));
	});

	const loader = new Loader(async () => {
		const [models, allRuns] = await Promise.all([api.models(), api.runs()]);
		runs = allRuns;
		m = models;
	}, () => m !== null);
	function runMeta(run: Run) {
		const model = run.model?.split('/').pop() || '—';
		const data = (run.datasets ?? []).map((d) => d.name).filter(Boolean).join(', ') || '—';
		return { date: when(run.created), model, data };
	}
	async function repeat(run: Run) {
		const next = await repeatRun(run).catch(fail);
		if (next) await goto(`#/jobs/${next.id}`);
	}

	onMount(() => void loader.run());
</script>

<div class="page">
	<h1>Checkpoints</h1>
	<p class="muted">Every training step with its checkpoints and their measured values. Evaluate scores a checkpoint without training again.</p>
	{#if m === null}
		<Loading {loader} />
	{:else if !groups.length}
		<p class="muted">No checkpoint yet. A training step saves them while it runs.{#if !can('r.run')} This account cannot start one.{/if}</p>
	{:else}
		{#each groups as g (g.run.id)}
			{@const meta = runMeta(g.run)}
			<section class="card run-block">
				<div class="row wrap">
					<div class="grow">
						<strong>{runTitle(g.run)}{#if g.run.title && g.run.title !== runTitle(g.run)}{' '}<span class="muted">· {g.run.title}</span>{/if}</strong>
						<div class="small muted">{#if g.run.owner}<Owner item={g.run} />{' '}{/if}Job <span class="mono">{g.run.id}</span> · {meta.date} · Model <span class="mono">{meta.model}</span> · Data {meta.data}</div>
					</div>
					<a class="btn ghost" href="#/jobs/{g.run.id}">Job</a>
					{#if can('r.run') && !g.run.read_only}<button class="btn" data-testid="evaluation-repeat" onclick={() => repeat(g.run)}>Train again</button>{/if}
				</div>
				<CheckpointTable checkpoints={g.checkpoints} job={false} ondeleted={loader.run} />
			</section>
		{/each}
	{/if}
</div>

<style>
	.run-block { display: grid; gap: 12px; grid-template-columns: minmax(0, 1fr); }
</style>
