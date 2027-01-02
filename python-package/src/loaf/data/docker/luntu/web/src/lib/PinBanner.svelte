<script lang="ts">
	import { app, pinBanner } from './app.svelte';
	import { dialogError, runCommand } from './command.svelte';
	import Icon from './Icon.svelte';
	import Info from './Info.svelte';
	import { system } from './system';

	// The new image pins of a release, at the top of the Images and Configuration pages. Closed, it stays closed until the
	// next sign-in; it comes back on every sign-in while a pin waits. review adds the way to the Images page.
	let { review = false }: { review?: boolean } = $props();
	let busy = $state(false);
	let error = $state('');
	const names = $derived([...new Set((app.pins?.offered ?? []).map((p) => p.name))]);

	async function keep() {
		busy = true;
		error = '';
		try {
			app.pins = (await system.keepPins()).pins;
		} catch (e) {
			error = dialogError(e);
		} finally {
			busy = false;
		}
	}
</script>

{#if app.pins?.ask && !pinBanner.closed}
	<section class="card pin-banner" aria-label="New image versions" data-testid="pin-banner" data-help="images.pins">
		<div class="row top">
			<div class="grow">
				<span class="row"><strong>loaf {app.pins.release} ships new versions of {names.length} {names.length === 1 ? 'image' : 'images'}: {names.join(', ')}.</strong><Info topic="images.pins" /></span>
				<div class="small muted">They still build on the versions of an earlier release.</div>
			</div>
			<button class="btn ghost icon-btn" title="Close until the next sign-in" aria-label="Close until the next sign-in" data-testid="pin-banner-close" onclick={pinBanner.close}><Icon name="close" /></button>
		</div>
		<div class="row wrap">
			<button class="btn primary" data-testid="pin-adopt" disabled={busy || !app.online} title={app.online ? undefined : 'loaf is offline: no image can be built'}
				onclick={() => runCommand({ type: 'images.adopt' })}>Adopt and rebuild</button>
			{#if review}<a class="btn" href="#/system/images" data-testid="pin-review">Review on the Images page</a>{/if}
			<button class="btn" data-testid="pin-keep" disabled={busy} onclick={keep}>{busy ? 'Keeping...' : 'Keep current'}</button>
		</div>
		{#if error}<div class="error small" role="alert" data-testid="pin-error">{error}</div>{/if}
	</section>
{/if}

<style>
	.pin-banner { display: grid; gap: 10px; border-color: var(--warn); }
	.top { align-items: flex-start; }
</style>
