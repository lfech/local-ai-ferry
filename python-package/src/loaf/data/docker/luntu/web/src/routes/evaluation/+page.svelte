<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Checkpoint } from '../../lib/api';
	import { fail } from '../../lib/app.svelte';
	import { evalLabel, num } from '../../lib/util';

	let cps = $state<Checkpoint[] | null>(null);
	onMount(() => {
		api.models().then((m) => (cps = m.checkpoints)).catch(fail);
	});
	const keys = $derived([...new Set((cps ?? []).flatMap((c) => Object.keys(c.eval ?? {})))]);
</script>

<div class="page">
	<h1>Evaluation</h1>
	<p class="muted">Scores per checkpoint from the evaluation dataset or split of its training step, as MS-SWIFT logged them. A checkpoint without scores had no evaluation.</p>
	{#if cps === null}
		<div class="muted">Loading...</div>
	{:else if !cps.length}
		<p class="muted">No checkpoint yet.</p>
	{:else}
		<div class="card" style="padding:0;overflow-x:auto">
			<table>
				<thead><tr><th>Checkpoint</th><th>Step</th><th>Train loss</th>{#each keys as k}<th>{evalLabel(k)}</th>{/each}<th></th></tr></thead>
				<tbody>
					{#each cps as c (c.path)}
						<tr>
							<td class="mono">{c.path}</td><td>{c.step ?? ''}</td><td>{num(c.train_loss ?? undefined)}</td>
							{#each keys as k}<td>{c.eval?.[k] !== undefined ? num(c.eval[k]) : ''}</td>{/each}
							<td>{#if c.run_id !== undefined}<a href="#/runs/{c.run_id}">Run</a>{/if}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
</div>
