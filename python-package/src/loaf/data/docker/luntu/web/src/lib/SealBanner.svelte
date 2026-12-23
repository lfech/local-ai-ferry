<script lang="ts">
	import { app, sealBanner } from './app.svelte';
	import Icon from './Icon.svelte';
	import SealForm from './SealForm.svelte';

	// The same request at the top of the Configuration page; closed, it stays closed until the next sign-in.
	let asked = $state(false);
	let hidden = $state(false);
	$effect(() => { if (app.secrets?.ask) asked = true; });
</script>

{#if app.secrets?.ask && !sealBanner.closed}
	<section class="card seal-banner" aria-label="Encrypt the secrets" data-testid="seal-banner">
		<div class="row top">
			<div class="grow">
				<strong>Write your Luntu password down, then enter it once more</strong>
				<div class="small muted">It encrypts the other secrets of this deployment. Showing a secret then needs this password; a lost one can be replaced on the host only, after which Luntu asks again.</div>
			</div>
			<button class="btn ghost icon-btn" title="Close until the next sign-in" aria-label="Close until the next sign-in" data-testid="seal-banner-close" onclick={sealBanner.close}><Icon name="close" /></button>
		</div>
		<SealForm compact />
	</section>
{:else if asked && app.secrets?.sealed && !hidden}
	<div class="card seal-banner" data-testid="seal-banner-done">
		<div class="row top">
			<div class="grow small" role="status">The secrets are encrypted. Showing one asks for the Luntu password of {app.secrets.account ?? app.account}.</div>
			<button class="btn ghost icon-btn" title="Close" aria-label="Close" data-testid="seal-done-close" onclick={() => (hidden = true)}><Icon name="close" /></button>
		</div>
	</div>
{/if}

<style>
	.seal-banner { display: grid; gap: 10px; border-color: var(--warn); }
	.top { align-items: flex-start; }
</style>
