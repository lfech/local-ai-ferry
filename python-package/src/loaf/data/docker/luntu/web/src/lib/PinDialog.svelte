<script lang="ts">
	import { page } from '$app/state';
	import { app } from './app.svelte';
	import { dialogError, runCommand } from './command.svelte';
	import Icon from './Icon.svelte';
	import Modal from './Modal.svelte';
	import { pinText, system } from './system';

	// Asked after each sign-in while a loaf upgrade brought image pins that this deployment does not build on yet. It
	// follows the request to encrypt the secrets. Later or the x only close it until the next sign-in.
	const close = () => (app.pinning = false);
	const offered = $derived(app.pins?.offered ?? []);
	const count = $derived(new Set(offered.map((p) => p.image)).size);
	const onImages = $derived(page.route.id === '/system/images');
	let busy = $state(false);
	let error = $state('');

	function adopt() {
		close();
		void runCommand({ type: 'images.adopt' });
	}
	async function keep() {
		busy = true;
		error = '';
		try {
			app.pins = (await system.keepPins()).pins;
			close();
		} catch (e) {
			error = dialogError(e);
		} finally {
			busy = false;
		}
	}
</script>

<Modal label="New image versions" size={640} onclose={close}>
	<div class="box" data-testid="pin-dialog">
		<div class="row"><h2 class="grow">New image versions with loaf {app.pins?.release}</h2><button class="btn ghost icon-btn" title="Later" aria-label="Close" onclick={close}><Icon name="close" /></button></div>
		<p>This deployment still builds {count} {count === 1 ? 'image' : 'images'} on the versions of an earlier release. loaf {app.pins?.release} was tested with these. Upgrade to them?</p>
		<table class="small" data-testid="pin-list">
			<tbody>
				{#each offered as p (p.field)}
					<tr>
						<th scope="row">{p.name}{p.label === 'base' || p.field.endsWith('_version') ? '' : `, ${p.label}`}</th>
						<td class="mono" title={`${p.current} → ${p.shipped}`}>{pinText(p, p.current)} → {p.field.endsWith('_version') ? p.shipped : pinText(p, p.shipped)}</td>
					</tr>
				{/each}
			</tbody>
		</table>
		<p class="small muted">Adopting saves them like a setting, applies them and rebuilds these images; the services that use them restart. Keep current leaves them until a release ships another version.</p>
		{#if error}<div class="error small" role="alert" data-testid="pin-error">{error}</div>{/if}
		<div class="row wrap">
			<button class="btn primary" data-testid="pin-adopt" data-focus disabled={busy || !app.online} title={app.online ? undefined : 'loaf is offline: no image can be built'} onclick={adopt}>Adopt and rebuild</button>
			{#if !onImages}<a class="btn" href="#/system/images" data-testid="pin-review" onclick={close}>Review on the Images page</a>{/if}
			<button class="btn" data-testid="pin-keep" disabled={busy} onclick={keep}>{busy ? 'Keeping...' : 'Keep current'}</button>
			<span class="grow"></span>
			<button class="btn ghost" data-testid="pin-later" onclick={close}>Later</button>
		</div>
	</div>
</Modal>

<style>
	.box { padding: 20px; display: grid; gap: 12px; }
	p { margin: 0; }
	table { border-collapse: collapse; }
	th { text-align: left; font-weight: 500; padding: 2px 16px 2px 0; white-space: nowrap; }
	td { overflow-wrap: anywhere; padding: 2px 0; }
	.grow { flex: 1 1 auto; }
</style>
