<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { api, type Checkpoint, type Models, type Run } from '../../lib/api';
	import { can, fail, Loader } from '../../lib/app.svelte';
	import { repeatRun } from '../../lib/actions';
	import { num, runDetail, runTitle } from '../../lib/util';
	import { projectName } from '../../lib/app.svelte';
	import { bestCheckpoint } from '../../lib/drafts';
	import { List } from '../../lib/list.svelte';
	import Info from '../../lib/Info.svelte';
	import ListSearch from '../../lib/ListSearch.svelte';
	import Pager from '../../lib/Pager.svelte';
	import RunBlock from '../../lib/RunBlock.svelte';
	import CheckpointTable from '../../lib/CheckpointTable.svelte';
	import Loading from '../../lib/Loading.svelte';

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
	// A few steps are all unfolded. Of many only the newest one is, and the others say what matters in their row.
	const list = new List(() => groups, (g) => `${runTitle(g.run)} ${g.run.title ?? ''} ${runDetail(g.run)} ${g.run.id} ${g.run.project != null ? projectName(g.run.project) : ''} ${g.run.owner?.name ?? ''}`, 8);
	let turned = $state<string[]>([]);
	const isOpen = (id: string) => (groups.length <= 4 || String(groups[0].run.id) === id) !== turned.includes(id);
	const turn = (id: string) => (turned = turned.includes(id) ? turned.filter((x) => x !== id) : [...turned, id]);
	function summary(checkpoints: Checkpoint[]) {
		const best = bestCheckpoint(checkpoints);
		const loss = best?.eval?.loss;
		return `${checkpoints.length} checkpoint${checkpoints.length === 1 ? '' : 's'}${best ? `, ${best.best ? 'best' : 'last'} at step ${best.step ?? '?'}${loss != null ? ` with eval loss ${num(loss)}` : ''}` : ''}`;
	}
	async function repeat(run: Run) {
		const next = await repeatRun(run).catch(fail);
		if (next) await goto(`#/jobs/${next.id}`);
	}

	onMount(() => void loader.run());
</script>

<div class="page">
	<div>
		<div class="row"><h1>Checkpoints</h1><Info topic="page.checkpoints" /></div>
		<p class="muted">Every training step with its checkpoints and their measured values. Evaluate scores a checkpoint without training again.</p>
	</div>
	{#if m === null}
		<Loading {loader} skeleton={{ kind: 'cards', rows: 3, lines: 1 }} />
	{:else if !groups.length}
		<p class="muted">No checkpoint yet. A training step saves them while it runs.{#if !can('r.run')} This account cannot start one.{/if}</p>
	{:else}
		<ListSearch {list} noun="steps" testid="checkpoints-search" />
		{#each list.shown as g (g.run.id)}
			<RunBlock run={g.run} summary={summary(g.checkpoints)} open={isOpen(String(g.run.id))} ontoggle={() => turn(String(g.run.id))}>
				{#snippet actions()}
					{#if can('r.run') && !g.run.read_only}<button class="btn" data-testid="evaluation-repeat" onclick={() => repeat(g.run)}>Train again</button>{/if}
				{/snippet}
				<CheckpointTable checkpoints={g.checkpoints} job={false} ondeleted={loader.run} />
			</RunBlock>
		{/each}
		<Pager {list} noun="steps" testid="checkpoints-pages" />
	{/if}
</div>

<style>
	p { margin: 0; }
</style>
