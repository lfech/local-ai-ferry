<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Models } from '../../lib/api';
	import { fail } from '../../lib/app.svelte';
	import { bytes, num } from '../../lib/util';
	import DownloadBox from '../../lib/DownloadBox.svelte';

	let m = $state<Models | null>(null);
	onMount(() => {
		api.models().then((x) => (m = x)).catch(fail);
	});
</script>

<div class="page">
	<h1>Models</h1>
	{#if m === null}
		<div class="muted">Loading...</div>
	{:else}
		<h2>Research models</h2>
		{#if m.models.length}
			<div class="card" style="padding:0;overflow-x:auto">
				<table>
					<thead><tr><th>Name</th><th>Type</th><th>Size</th><th>Path</th></tr></thead>
					<tbody>
						{#each m.models as x (x.path)}
							<tr>
								<td>{x.name}{#if !x.readable} <span class="pill failed" title={x.error ?? ''}>unreadable</span>{/if}</td>
								<td>{x.model_type ?? ''}</td><td>{bytes(x.size_bytes)}</td><td class="mono">{x.path}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{:else}
			<p class="muted">No research model yet. Import one with <span class="mono">loaf model</span> on the host.</p>
		{/if}

		<DownloadBox kind="model" />

		<h2>Checkpoints</h2>
		{#if m.checkpoints.length}
			<div class="card" style="padding:0;overflow-x:auto">
				<table>
					<thead><tr><th>Path</th><th>Step</th><th>Train loss</th><th>Run</th></tr></thead>
					<tbody>
						{#each m.checkpoints as c (c.path)}
							<tr><td class="mono">{c.path}</td><td>{c.step ?? ''}</td><td>{num(c.train_loss)}</td><td>{#if c.run_id !== undefined}<a href="#/runs/{c.run_id}">Open</a>{/if}</td></tr>
						{/each}
					</tbody>
				</table>
			</div>
		{:else}
			<p class="muted">Checkpoints appear when a training run saves them.</p>
		{/if}
	{/if}
</div>
