<script lang="ts">
	import { can, fail, Loader, reloadOnCommand } from '../../../lib/app.svelte';
	import { errorText, runCommand } from '../../../lib/command.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import SortHead from '../../../lib/SortHead.svelte';
	import { Sort } from '../../../lib/sort.svelte';
	import Modal from '../../../lib/Modal.svelte';
	import Info from '../../../lib/Info.svelte';
	import Loading from '../../../lib/Loading.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import Offer from '../../../lib/Offer.svelte';
	import SetupImages from '../../../lib/SetupImages.svelte';
	import PinBanner from '../../../lib/PinBanner.svelte';
	import { dateText, pinShort, pinText, sizeText, system, type ImageRow, type Images, type Leftovers } from '../../../lib/system';

	type Key = 'name' | 'size' | 'time';
	let data = $state<Images | null>(null);
	const sort = new Sort<Key>('name', { size: -1, time: -1 });
	const loader = new Loader(() => system.images().then((d) => (data = d)), () => data !== null);
	reloadOnCommand(loader.run, 5000);

	const rows = $derived(sort.rows(data?.images ?? [], (r, k) => (k === 'name' ? r.name : k === 'size' ? r.size : r.time), (r) => r.name));
	const may = $derived(can('s.images'));
	const online = $derived(data?.online ?? false);
	const names = (state: ImageRow['state']) => (data?.images ?? []).filter((r) => r.needed && r.state === state).map((r) => r.name);
	const missing = $derived(names('missing'));
	const building = $derived(names('building'));
	const offlineTitle = $derived(online ? undefined : 'loaf is offline: no image can be built');
	let noCache = $state(false);
	let aptRepos = $state(false);
	const isTerminal = (r: ImageRow) => r.id === 'terminal' || r.id === 'term';
	const terminalPresent = $derived((data?.images ?? []).some((r) => isTerminal(r)));
	const flags = (withApt: boolean) => ({
		...(noCache ? { no_cache: true } : {}),
		...(withApt && aptRepos ? { with_apt_repos: true } : {})
	});
	const build = (r: ImageRow) => runCommand({
		type: r.state === 'missing' ? 'image.build' : 'image.rebuild',
		image: r.id,
		...flags(isTerminal(r))
	});
	const tone = (r: ImageRow) => (r.state === 'ready' ? 'ok' : r.state === 'missing' && !r.needed ? 'muted' : 'warn');
	const stateText = (r: ImageRow) => (r.state === 'ready' ? 'Ready' : r.state === 'building' ? 'Building' : r.needed ? 'Not built' : 'Not needed');
	const short = (r: ImageRow) => (r.digest ? `${r.reference}@${r.digest.slice(0, 19)}...` : r.reference);
	// The pins of a row that differ from those that loaf ships, by their state (see pins.py).
	const pinsOf = (r: ImageRow, state: string) => (r.pins ?? []).filter((p) => p.state === state);
	const offered = (r: ImageRow) => pinsOf(r, 'offered');

	// Pinning another version of the base: look up its digest first, then pin and rebuild.
	let pin = $state<ImageRow | null>(null);
	let reference = $state('');
	let resolved = $state('');
	let looking = $state(false);
	let error = $state('');
	function openPin(r: ImageRow) {
		pin = r;
		reference = r.reference.split('@')[0];
		releases = Object.fromEntries((r.versions ?? []).map((v) => [v.key, v.value]));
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
	const RELEASE = /^\d+(\.\d+)*$/;
	async function pinIt() {
		if (!pin) return;
		const chosen = pin.versioned ? reference.trim() : resolved;
		if (await runCommand({ type: 'image.pin', image: pin.id, reference: chosen })) pin = null;
	}
	// The releases that an image builds from besides its base (dataprep: Docling, Data-Juicer, gitleaks).
	let releases = $state<Record<string, string>>({});
	const lockRelease = (key: string) => pin && runCommand({ type: 'image.pin', image: pin.id, version: key, reference: releases[key].trim() }).then((ok) => ok && (pin = null));
	const resetRelease = (key: string) => pin && runCommand({ type: 'image.unpin', image: pin.id, version: key }).then((ok) => ok && (pin = null));
	async function unpin() {
		if (pin && (await runCommand({ type: 'image.unpin', image: pin.id }))) pin = null;
	}
	const cleaning = (type: string) => runCommand({ type });
	let leftovers = $state<Leftovers | null>(null);
	const showLeftovers = () => system.leftovers().then((l) => (leftovers = l)).catch(fail);
</script>

<SystemPage id="images" title="Images"
	note={online ? 'Build, upgrade, pin and delete every image of this deployment. Stop a service before you delete its image.' : 'loaf is offline: no image can be built or upgraded, and no version can be looked up.'}>
	{#snippet actions()}
		<button class="btn" data-testid="upgrade-all" title={offlineTitle} disabled={!may || !online} onclick={() => runCommand({ type: 'images.upgrade', ...flags(true) })}>Upgrade all</button>
		<button class="btn" data-testid="build-missing" title={offlineTitle} disabled={!may || !online || !missing.length} onclick={() => runCommand({ type: 'images.build', ...flags(true) })}>Build missing</button>
	{/snippet}

	{#if data}
		<PinBanner />
		<SetupImages {missing} {building} {online} />
		{#if !online && !missing.length && !building.length}
			<div class="card row wrap left" role="status" data-testid="images-offline">
				<span class="grow"><strong>loaf is offline, so no image can be built.</strong> Every image that your services need is there.</span>
				<Offer text="loaf is offline: no image can be built." onchanged={loader.run} />
			</div>
		{/if}
		<div class="row wrap image-options" data-help="images.options">
			<label class="check small"><input type="checkbox" data-testid="image-no-cache" bind:checked={noCache} disabled={!may} /> No cache</label>
			<label class="check small" title="Applies only to the Open Terminal image and needs the terminal server switched on.">
				<input type="checkbox" data-testid="image-apt-repos" bind:checked={aptRepos} disabled={!may || !terminalPresent} /> Use configured APT sources (Open Terminal)
			</label>
			<span class="small muted" data-testid="image-apt-hint">Only for the Open Terminal image; requires the terminal server in Configuration.</span>
		</div>
		<div class="card row wrap left" data-help="images.leftovers">
			<div class="grow"><span class="row"><strong>Leftovers</strong><Info topic="images.leftovers" /></span>
				<div class="muted small">{data.untagged.count} untagged images free {sizeText(data.untagged.size) || '0 B'} on disk, and {sizeText(data.cache.reclaimable) || '0 B'} of the {sizeText(data.cache.size) || '0 B'} build cache can go. Layers that other images share stay.</div></div>
			<button class="btn" data-testid="leftovers-info" onclick={showLeftovers}>More info</button>
			<button class="btn danger" data-testid="clean-images" disabled={!may || !data.untagged.count} onclick={() => cleaning('images.clean')}>Remove untagged</button>
			<button class="btn danger" data-testid="clean-cache" disabled={!may || !data.cache.reclaimable} onclick={() => cleaning('cache.clean')}>Clean build cache</button>
		</div>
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
							<td class="mono ref">{short(r)}
								{#if offered(r).length}
									{@const text = `New pin${offered(r).length > 1 ? 's' : ''}: ${offered(r).map((p) => pinShort(p)).join(', ')}`}
									{@const title = offered(r).map((p) => `${pinText(p, p.current)} → ${pinText(p, p.shipped)}`).join('\n')}
									<div class="small">{#if may}<button class="link new-pin" data-testid="image-new-pin" {title} onclick={() => openPin(r)}>{text}</button>{:else}<span class="new-pin" data-testid="image-new-pin" {title}>{text}</span>{/if}</div>
								{/if}
								{#if pinsOf(r, 'own').length}<div class="small muted" data-testid="image-own-pin">Shipped: {pinsOf(r, 'own').map((p) => pinText(p, p.shipped)).join(', ')}</div>{/if}
								{#if pinsOf(r, 'kept').length}<div class="small muted" data-testid="image-kept-pin">Kept · loaf ships {pinsOf(r, 'kept').map((p) => pinShort(p)).join(', ')}</div>{/if}
							</td>
							<td class="nowrap">{sizeText(r.size)}</td>
							<td class="muted small nowrap">{dateText(r.time)}</td>
							<td class="nowrap tone-{tone(r)}">{stateText(r)}</td>
							<td><div class="btns">
								<button class="btn" data-testid="image-build" title={offlineTitle} disabled={!may || !online || r.state === 'building'}
									onclick={() => build(r)}>{r.state === 'missing' ? 'Build' : 'Rebuild'}</button>
								<button class="btn" data-testid="image-upgrade" title={offlineTitle} disabled={!may || !online || r.state === 'building'}
									onclick={() => runCommand({ type: 'image.upgrade', image: r.id, ...flags(isTerminal(r)) })}>Upgrade</button>
								<button class="btn" data-testid="image-pin" disabled={!may || !r.pinnable} onclick={() => openPin(r)}>Version</button>
								<button class="btn ghost icon-btn danger" data-testid="image-delete" aria-label="Delete {r.name}" title={r.reason || 'Delete image'} disabled={!may || !r.delete}
									onclick={() => runCommand({ type: 'image.delete', image: r.id })}><Icon name="trash" /></button>
							</div></td>
						</tr>
						{#if r.variants}
							<tr class="variant" data-testid="variant-switch" data-help="images.variants">
								<th scope="row" class="sub">Variant in use</th>
								<td colspan="5"><div class="row wrap">
									<div class="seg" role="group" aria-label="Variant of {r.name}">
										{#each r.variants as v (v.id)}
											<button aria-pressed={v.active} class:on={v.active} data-variant={v.id}
												disabled={!may || r.state === 'building' || (!online && !v.ready && !v.active)}
												title={!online && !v.ready && !v.active ? offlineTitle : v.note}
												onclick={() => !v.active && runCommand({ type: 'image.variant', image: r.id, variant: v.id })}>{v.id}</button>
										{/each}
									</div>
									<Info topic="images.variants" />
								</div></td>
							</tr>
							{#each r.variants as v (v.id)}
								<tr class="variant" data-testid="variant-row" data-variant={v.id}>
									<th scope="row" class="sub mono">{v.id}</th>
									<td class="small muted">{v.note}</td>
									<td class="nowrap">{sizeText(v.size)}</td>
									<td class="muted small nowrap">{dateText(v.time)}</td>
									<td class="nowrap tone-{v.state === 'building' ? 'warn' : v.state === 'ready' ? 'ok' : 'muted'}">{v.state === 'building' ? 'Building' : v.active ? 'In use' : v.state === 'ready' ? 'Ready' : 'Not built'}</td>
									<td><div class="btns">
										<button class="btn ghost icon-btn danger" data-testid="variant-delete" aria-label="Delete the {v.id} variant" title={v.reason || (v.delete ? 'Delete this variant' : 'Not built')} disabled={!may || !v.delete}
											onclick={() => runCommand({ type: 'image.delete', image: r.id, variant: v.id })}><Icon name="trash" /></button>
									</div></td>
								</tr>
							{/each}
						{/if}
					{/each}
				</tbody>
			</table>
		</div>
		{#if pin}
			<Modal label="Version of {pin.name}" size={680} onclose={() => (pin = null)}>
			<div class="pin" data-testid="pin-box">
				<div class="row"><h2 class="grow">Pin another version of {pin.name}</h2><button class="btn ghost icon-btn" title="Close" aria-label="Close" data-testid="pin-close" onclick={() => (pin = null)}><Icon name="close" /></button></div>
				{#if pin.versioned}
					<label class="field"><span>Release (loaf ships {pin.shipped})</span><input class="mono" data-testid="pin-version" bind:value={reference} placeholder="0.0.21" autocomplete="off" spellcheck="false" /></label>
					<p class="small muted" data-testid="pin-digest">Another release is resolved online with the hashes of every dependency and kept as <span class="mono">mcpo.lock</span> in the settings folder, so offline builds and exports reuse it.</p>
				{:else}
					<div class="row wrap end">
						<label class="field grow"><span>Base image and tag</span><input class="mono" bind:value={reference} oninput={() => (resolved = '')} autocomplete="off" spellcheck="false" /></label>
						<button class="btn" data-testid="pin-lookup" disabled={!online || !reference.trim() || looking} onclick={lookup}>{looking ? 'Looking up...' : 'Look up digest'}</button>
					</div>
					<p class="mono small muted break" data-testid="pin-digest">{resolved || 'loaf pins the digest too, so the same tag always gives the same image.'}</p>
				{/if}
				{#if !pin.versioned && pin.versions?.length}
					<div class="releases" data-testid="pin-releases">
						<strong>Releases it builds from</strong>
						<p class="small muted">Another release is resolved online with hashes and kept as a lock in the settings folder, so offline builds and exports reuse it.</p>
						{#each pin.versions as v (v.key)}
							<div class="row wrap end" data-testid="release-{v.key}">
								<label class="field grow"><span>{v.label} (loaf ships {v.shipped})</span><input class="mono" bind:value={releases[v.key]} autocomplete="off" spellcheck="false" /></label>
								<button class="btn" data-testid="release-lock" disabled={!may || !RELEASE.test((releases[v.key] ?? '').trim()) || releases[v.key].trim() === v.value || !online} onclick={() => lockRelease(v.key)}>Lock and rebuild</button>
								<button class="btn" data-testid="release-reset" disabled={!may || !online || !v.changed} onclick={() => resetRelease(v.key)}>Shipped</button>
							</div>
						{/each}
					</div>
				{/if}
				{#if error}<div class="error small" role="alert">{error}</div>{/if}
				<div class="row wrap">
					<button class="btn primary" data-testid="pin-save" disabled={!online || (pin.versioned ? !RELEASE.test(reference.trim()) || reference.trim() === pin.reference : !resolved)} onclick={pinIt}>{pin.versioned ? 'Lock and rebuild' : 'Pin and rebuild'}</button>
					<button class="btn" data-testid="pin-unpin" disabled={!online || !pin.changed} onclick={unpin}>{offered(pin).length ? 'Use the new pin' : 'Use the version loaf ships'}</button>
				</div>
			</div>
			</Modal>
		{/if}
	{:else}<Loading {loader} skeleton={{ kind: 'table', head: ['Image', 'Pinned base', 'Size', 'Last build', 'State', ''], cols: [200, 120, 56, 90, 60, 60], rows: 6 }} />{/if}
	{#if leftovers}
		<Modal label="Leftovers" size={820} onclose={() => (leftovers = null)}>
			<div class="leftovers" data-testid="leftovers">
				<div class="row"><h2 class="grow">What cleaning removes</h2><button class="btn ghost icon-btn" title="Close" aria-label="Close" data-testid="leftovers-close" onclick={() => (leftovers = null)}><Icon name="close" /></button></div>
				<p class="small muted">Sizes are disk space: a layer that an image still in use shares is not counted, because it stays.</p>
				<h3>Untagged images <span class="muted small" data-testid="leftovers-images-freed">frees {sizeText(leftovers.images_freed) || '0 B'}</span></h3>
				{#if leftovers.images.length}
					<div class="scroll"><table class="mid small">
						<thead><tr><th>Image</th><th>Was</th><th>Created</th><th>Size</th><th>Frees</th></tr></thead>
						<tbody>
							{#each leftovers.images as i (i.id)}
								<tr data-testid="leftover-image"><td class="mono">{i.id.replace('sha256:', '').slice(0, 12)}</td><td>{i.origin}</td><td class="nowrap muted">{dateText(i.created)}</td>
									<td class="nowrap muted">{sizeText(i.size)}</td><td class="nowrap">{sizeText(i.unique) || '0 B'}{#if i.shared}<span class="muted"> ({sizeText(i.shared)} shared)</span>{/if}</td></tr>
							{/each}
						</tbody>
					</table></div>
				{:else}<p class="muted small">None.</p>{/if}
				<h3>Build cache <span class="muted small" data-testid="leftovers-cache-freed">frees {sizeText(leftovers.cache_freed) || '0 B'}</span></h3>
				{#if leftovers.cache.length}
					<div class="scroll"><table class="mid small">
						<thead><tr><th>Entry</th><th>Type</th><th>Last used</th><th>Size</th></tr></thead>
						<tbody>
							{#each leftovers.cache as c (c.id)}
								<tr data-testid="leftover-cache" class:keep={!c.reclaimable}><td><span class="cut" title={c.description}>{c.description || c.id}</span>{#if c.in_use}<span class="pill muted">in use</span>{/if}{#if c.shared}<span class="pill muted">shared</span>{/if}</td>
									<td class="muted">{c.type}</td><td class="nowrap muted">{dateText(c.last_used)}</td><td class="nowrap">{sizeText(c.size)}</td></tr>
							{/each}
						</tbody>
					</table></div>
				{:else}<p class="muted small">None.</p>{/if}
			</div>
		</Modal>
	{/if}
</SystemPage>

<style>
	table { min-width: 900px; }
	.image-options { gap: 14px; }
	.check { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; }
	.check input:disabled { cursor: not-allowed; }
	.ref { overflow-wrap: anywhere; }
	.variant .sub { padding-left: 28px; font-weight: 400; }
	.leftovers { display: grid; gap: 8px; padding: 18px 20px 20px; }
	.leftovers h2, .leftovers h3, .leftovers p { margin: 0; }
	.leftovers .scroll { max-height: 34vh; overflow: auto; border: 1px solid var(--line); border-radius: 8px; }
	.leftovers .cut { display: inline-block; max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; vertical-align: bottom; }
	.leftovers tr.keep { opacity: 0.6; }
	.pin { display: grid; gap: 10px; padding: 18px 20px 20px; }
	.pin p { margin: 0; }
	.releases { display: grid; gap: 8px; border-top: 1px solid var(--line); padding-top: 10px; }
	.grow { flex: 1 1 320px; min-width: 0; }
	.end { align-items: flex-end; }
	.break { overflow-wrap: anywhere; }
	.left { align-items: center; }
	.new-pin { color: var(--accent); font: inherit; }
	button.new-pin:hover, button.new-pin:focus-visible { text-decoration: underline; }
</style>
