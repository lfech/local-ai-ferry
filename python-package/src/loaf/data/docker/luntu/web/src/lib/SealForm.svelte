<script lang="ts">
	import { afterNavigate } from '$app/navigation';
	import { app } from './app.svelte';
	import { dialogError } from './command.svelte';
	import { system } from './system';

	// The Luntu password, entered once more: it encrypts the other secrets of the deployment. The field is emptied after
	// every request, and the password is kept nowhere.
	let { onlater, laterText = 'Later', focus = false, compact = false }:
		{ onlater?: () => void; laterText?: string; focus?: boolean; compact?: boolean } = $props();
	let password = $state('');
	let busy = $state(false);
	let error = $state('');
	let field = $state<HTMLInputElement>();

	// The start page moves on to the first page while the dialog opens, and that navigation takes the focus away.
	afterNavigate(() => { if (focus) field?.focus(); });

	async function send(e: SubmitEvent) {
		e.preventDefault();
		if (busy || !password) return;
		busy = true;
		error = '';
		const entered = password;
		try {
			app.secrets = (await system.sealSecrets(entered)).secrets;
		} catch (x) {
			error = dialogError(x);
		} finally {
			password = '';
			busy = false;
		}
		if (error) setTimeout(() => field?.focus());
	}
</script>

<form class="seal" class:compact onsubmit={send} data-testid="seal-form">
	<!-- Password managers match the entry by the account name. -->
	<input class="sr" type="text" name="username" autocomplete="username" value={app.account} readonly tabindex="-1" aria-hidden="true" />
	<label class="field"><span>Luntu password of {app.account}</span>
		<input type="password" name="password" autocomplete="current-password" data-focus={focus || undefined} data-testid="seal-password" bind:this={field}
			bind:value={password} disabled={busy} aria-invalid={!!error} aria-describedby={error ? 'seal-error' : undefined} />
	</label>
	<div class="buttons">
		{#if onlater}<button class="btn" type="button" data-testid="seal-later" disabled={busy} onclick={onlater}>{laterText}</button>{/if}
		<button class="btn primary" data-testid="seal-go" disabled={busy || !password}>{busy ? 'Encrypting...' : 'Encrypt secrets'}</button>
	</div>
	{#if error}<div class="error small" id="seal-error" role="alert" data-testid="seal-error">{error}</div>{/if}
</form>

<style>
	.seal { display: grid; gap: 10px; position: relative; }
	.buttons { display: flex; flex-wrap: wrap; gap: 10px; justify-content: flex-end; }
	.compact { grid-template-columns: minmax(180px, 340px) auto 1fr; align-items: end; }
	.compact .buttons { justify-content: flex-start; }
	.compact .error { grid-column: 1 / -1; }
	@media (max-width: 560px) { .compact { grid-template-columns: 1fr; } }
</style>
