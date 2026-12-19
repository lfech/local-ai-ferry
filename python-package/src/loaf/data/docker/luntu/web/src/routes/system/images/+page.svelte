<script lang="ts">
	import { can, fail, reloadOnCommand } from '../../../lib/app.svelte';
	import { errorText, runCommand } from '../../../lib/command.svelte';
	import SortHead from '../../../lib/SortHead.svelte';
	import { Sort } from '../../../lib/sort.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import { dateText, sizeText, system, type ImageRow, type Images } from '../../../lib/system';

	type Key = 'name' | 'size' | 'time';
	let data = $state<Images | null>(null);
	const sort = new Sort<Key>('name', { size: -1, time: -1 });
	reloadOnCommand(() => system.images().then((d) => (data = d)).catch(fail), 5000);

	const rows = $derived(sort.rows(data?.images ?? [], (r, k) => (k === 'name' ? r.name : k === 'size' ? r.size : r.time), (r) => r.name));
	const may = $derived(can('s.images'));
	const online = $derived(data?.online ?? false);
	const tone = (r: ImageRow) => (r.state === 'ready' ? 'ok' : 'warn');
	const stateText = (r: ImageRow) => (r.state === 'ready' ? 'Ready' : r.state === 'building' ? 'Building' : 'Not built');
	const short = (r: ImageRow) => (r.digest ? `${r.reference}@${r.digest.slice(0, 19)}...` : r.reference);

	// Pinning another version of the base: look up its digest first, then pin and rebuild.
	let pin = $state<ImageRow | null>(null);
	let reference = $state('');
	let resolved = $state('');
	let looking = $state(false);
	let error = $state('');
	function openPin(r: ImageRow) {
		pin = r;
		reference = r.reference.split('@')[0];
		resolved = '';
		error = '';
	}
	async function lookup() {
		looking = true;
		error = '';
		try {
			resolved = (await system.digest(reference.trim())).reference;
		} catch (e) {
			error = errorText(e);
		} finally {
			looking = false;
		}
	}
	async function pinIt() {
		if (!pin) return;
		if (await runCommand({ type: 'image.pin', image: pin.id, reference: resolved })) pin = null;
	}
	async function unpin() {
		if (pin && (await runCommand({ type: 'image.unpin', image: pin.id }))) pin = null;
	}
	const cleaning = (type: string) => runCommand({ type });
</script>

<SystemPage id="images" title="Images"
	note={online ? 'Build, upgrade, pin and delete every image of this deployment. Stop a service before you delete its image.' : 'loaf is offline: building, upgrading and looking up versions need the internet.'}>
	{#snippet actions()}
		<button class="btn" data-testid="upgrade-all" disabled={!may || !online} onclick={() => runCommand({ type: 'images.upgrade' })}>Upgrade all</button>
		<button class="btn primary" data-testid="build-missing" disabled={!may || !online} onclick={() => runCommand({ type: 'images.build' })}>Build missing</button>
	{/snippet}

	{#if data}
		<div class="card flush">
			<table class="mid" data-testid="images-table">
				<thead>
					<tr>
						<SortHead {sort} key="name" label="Image" testid="images-sort-name" /><th>Pinned base</th>
						<SortHead {sort} key="size" label="Size" testid="images-sort-size" />
						<SortHead {sort} key="time" label="Last build" testid="images-sort-time" /><th>State</th><th></th>
					</tr>
				</thead>
				<tbody>
					{#each rows as r (r.id)}
						<tr data-testid="image-row" data-image={r.id}>
							<th scope="row">{r.name}</th>
							<td class="mono ref">{short(r)}{#if r.changed}<div class="small muted">Shipped: {r.shipped}</div>{/if}</td>
							<td class="nowrap">{sizeText(r.size)}</td>
							<td class="muted small nowrap">{dateText(r.time)}</td>
							<td class="nowrap tone-{tone(r)}">{stateText(r)}</td>
							<td><div class="btns">
								<button class="btn" data-testid="image-build" disabled={!may || !online || r.state === 'building'}
									onclick={() => runCommand({ type: r.state === 'missing' ? 'image.build' : 'image.rebuild', image: r.id })}>{r.state === 'missing' ? 'Build' : 'Rebuild'}</button>
								<button class="btn" data-testid="image-pin" disabled={!may || !r.pinnable} onclick={() => openPin(r)}>Version</button>
								<button class="btn danger" data-testid="image-delete" title={r.reason ?? ''} disabled={!may || !r.delete}
									onclick={() => runCommand({ type: 'image.delete', image: r.id })}>Delete</button>
							</div></td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		{#if pin}
			<div class="card pin" data-testid="pin-box">
				<h2>Pin another version of {pin.name}</h2>
				<div class="row wrap end">
					<label class="field grow"><span>Base image and tag</span><input class="mono" bind:value={reference} oninput={() => (resolved = '')} autocomplete="off" spellcheck="false" /></label>
					<button class="btn" data-testid="pin-lookup" disabled={!online || !reference.trim() || looking} onclick={lookup}>{looking ? 'Looking up...' : 'Look up digest'}</button>
				</div>
				<p class="mono small muted break" data-testid="pin-digest">{resolved || 'loaf pins the digest too, so the same tag always gives the same image.'}</p>
				{#if error}<div class="error small" role="alert">{error}</div>{/if}
				<div class="row wrap">
					<button class="btn primary" data-testid="pin-save" disabled={!resolved} onclick={pinIt}>Pin and rebuild</button>
					<button class="btn" disabled={!pin.changed} onclick={unpin}>Use the version loaf ships</button>
					<button class="btn" onclick={() => (pin = null)}>Cancel</button>
				</div>
			</div>
		{/if}
		<div class="card row wrap left">
			<div class="grow"><strong>Leftovers</strong>
				<div class="muted small">{data.untagged.count} untagged images ({sizeText(data.untagged.size) || '0 B'}) and {sizeText(data.cache.size)} of build cache, of which {sizeText(data.cache.reclaimable)} can go.</div></div>
			<button class="btn danger" data-testid="clean-images" disabled={!may || !data.untagged.count} onclick={() => cleaning('images.clean')}>Remove untagged</button>
			<button class="btn danger" data-testid="clean-cache" disabled={!may || !data.cache.reclaimable} onclick={() => cleaning('cache.clean')}>Clean build cache</button>
		</div>
	{:else}<div class="muted">Loading...</div>{/if}
</SystemPage>

<style>
	table { min-width: 900px; }
	.ref { overflow-wrap: anywhere; }
	.pin { display: grid; gap: 10px; border-color: var(--accent); }
	.pin p { margin: 0; }
	.grow { flex: 1 1 320px; min-width: 0; }
	.end { align-items: flex-end; }
	.break { overflow-wrap: anywhere; }
	.left { align-items: center; }
</style>
