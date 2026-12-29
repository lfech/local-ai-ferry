<script lang="ts">
	import { can, Loader, reloadOnCommand } from '../../../lib/app.svelte';
	import { runCommand } from '../../../lib/command.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import SortHead from '../../../lib/SortHead.svelte';
	import { Sort } from '../../../lib/sort.svelte';
	import Loading from '../../../lib/Loading.svelte';
	import Modal from '../../../lib/Modal.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import { dateText, sizeText, system, type VolumeRow } from '../../../lib/system';

	type Key = 'name' | 'size' | 'time';
	let rows = $state<VolumeRow[] | null>(null);
	let looking = $state<string | null>(null);
	const sort = new Sort<Key>('name', { size: -1, time: -1 });
	const loader = new Loader(() => system.volumes().then((r) => (rows = r)), () => rows !== null);
	reloadOnCommand(loader.run);

	const sorted = $derived(sort.rows(rows ?? [], (v, k) => (k === 'name' ? v.volume : k === 'size' ? v.size : v.time), (v) => v.volume));
	const volume = $derived(rows?.find((v) => v.id === looking));
	const usage = (v: VolumeRow) => (v.used_by.length ? 'In use' : v.delete ? 'Unused' : 'Protected');
</script>

<SystemPage id="volumes" title="Volumes" note="The data of this deployment. A volume can be deleted only while no container uses it.">
	{#if rows}
		<div class="card flush">
			<table class="mid" data-testid="volumes-table">
				<thead>
					<tr>
						<SortHead {sort} key="name" label="Volume" testid="volumes-sort-name" /><th>Holds</th>
						<SortHead {sort} key="size" label="Size" testid="volumes-sort-size" />
						<SortHead {sort} key="time" label="Created" testid="volumes-sort-time" /><th>State</th><th></th>
					</tr>
				</thead>
				<tbody>
					{#each sorted as v (v.id)}
						<tr data-testid="volume-row" data-volume={v.id}>
							<th scope="row">{v.volume}</th>
							<td class="muted small">{v.name}</td>
							<td class="nowrap">{sizeText(v.size)}</td>
							<td class="muted small nowrap">{dateText(v.time)}</td>
							<td class="nowrap" title={v.reason ?? ''}>{usage(v)}</td>
							<td><div class="btns">
								<button class="btn" data-testid="volume-inspect" onclick={() => (looking = v.id)}>Inspect</button>
								<button class="btn ghost icon-btn danger" data-testid="volume-delete" aria-label="Delete {v.name}" title={v.reason || 'Delete volume'} disabled={!v.delete || !can('x.volumes')}
									onclick={() => runCommand({ type: 'volume.delete', volume: v.id })}><Icon name="trash" /></button>
							</div></td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		{#if volume}
			<Modal label="Volume {volume.volume}" size={640} onclose={() => (looking = null)}>
			<div class="detail" data-testid="volume-detail">
				<div class="row"><h2 class="grow">{volume.volume}</h2><button class="btn ghost icon-btn" title="Close" aria-label="Close details" onclick={() => (looking = null)}><Icon name="close" /></button></div>
				<pre class="mono">Size        {sizeText(volume.size) || 'unknown'}
Holds       {volume.name}
Driver      {volume.driver}
Mountpoint  {volume.mountpoint}
Used by     {volume.used_by.join(', ') || 'nothing'}</pre>
			</div>
			</Modal>
		{/if}
	{:else}<Loading {loader} skeleton={{ kind: 'table', head: ['Volume', 'Holds', 'Size', 'Created', 'State', ''], cols: [180, 140, 56, 90, 60, 30], rows: 5 }} />{/if}
</SystemPage>

<style>
	table { min-width: 760px; }
	.detail { display: grid; gap: 8px; padding: 18px 20px 20px; }
	.grow { flex: 1; }
	pre { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
