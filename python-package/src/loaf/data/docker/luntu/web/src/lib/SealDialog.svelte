<script lang="ts">
	import { app } from './app.svelte';
	import Icon from './Icon.svelte';
	import Modal from './Modal.svelte';
	import SealForm from './SealForm.svelte';

	// Asked after a sign-in until the secrets are encrypted (and from the Secrets page).
	const close = () => (app.sealing = false);
</script>

<Modal label="Keep your Luntu password" onclose={close}>
	<div class="box" data-testid="seal-dialog">
		{#if app.secrets?.sealed}
			<div class="row"><h2 class="grow">The secrets are encrypted</h2></div>
			<p>Showing or copying a secret now asks for the Luntu password of {app.secrets.account ?? app.account}. Keep it in a safe place.</p>
			<div class="row end"><button class="btn primary" data-testid="seal-done" data-focus onclick={close}>Done</button></div>
		{:else}
			<div class="row"><h2 class="grow">Keep your Luntu password</h2><button class="btn ghost icon-btn" title="Later" aria-label="Close" onclick={close}><Icon name="close" /></button></div>
			<ol>
				<li>Write the Luntu password of <strong>{app.account}</strong> down and keep it in a safe place.</li>
				<li>Enter it once more. It encrypts the other secrets of this deployment.</li>
			</ol>
			<p class="small muted">Afterwards, showing a secret needs this password. If it is lost, it can be replaced on the host only, with <span class="mono">loaf research ui-account {app.account}</span>; no secret is lost, and Luntu asks again.</p>
			<SealForm focus onlater={close} />
		{/if}
	</div>
</Modal>

<style>
	.box { padding: 20px; display: grid; gap: 12px; }
	p { margin: 0; }
	ol { margin: 0; padding-left: 20px; display: grid; gap: 6px; }
</style>
