<script lang="ts">
	import type { Snippet } from 'svelte';
	import { dialogError } from './command.svelte';
	import Icon from './Icon.svelte';
	import Modal from './Modal.svelte';

	// Asks for one password. The field is emptied after every request, and the password is kept nowhere.
	let { title, label, verb, testid, onsend, onclose, username = '', autocomplete = 'off', children }: {
		title: string; label: string; verb: string; testid: string; onsend: (password: string) => Promise<unknown>; onclose: () => void;
		username?: string; autocomplete?: 'off' | 'current-password'; children?: Snippet } = $props();
	let password = $state('');
	let busy = $state(false);
	let error = $state('');
	let field = $state<HTMLInputElement>();

	async function send(e: SubmitEvent) {
		e.preventDefault();
		if (busy || !password) return;
		busy = true;
		error = '';
		const entered = password;
		try {
			await onsend(entered);
			onclose();
		} catch (x) {
			error = dialogError(x);
			setTimeout(() => field?.focus());
		} finally {
			password = '';
			busy = false;
		}
	}
</script>

<Modal label={title} size={480} {onclose}>
	<form class="ask" onsubmit={send} data-testid={testid}>
		<div class="row"><h2 class="grow">{title}</h2><button class="btn ghost icon-btn" type="button" title="Close" aria-label="Close" onclick={onclose}><Icon name="close" /></button></div>
		{@render children?.()}
		{#if username}<input class="sr" type="text" autocomplete="username" value={username} readonly tabindex="-1" aria-hidden="true" />{/if}
		<label class="field"><span>{label}</span>
			<input type="password" {autocomplete} data-focus data-testid="{testid}-password" bind:this={field} bind:value={password} disabled={busy} aria-invalid={!!error} />
		</label>
		{#if error}<div class="error small" role="alert" data-testid="{testid}-error">{error}</div>{/if}
		<div class="row end">
			<button class="btn" type="button" onclick={onclose}>Cancel</button>
			<button class="btn primary" data-testid="{testid}-go" disabled={busy || !password}>{busy ? 'Checking...' : verb}</button>
		</div>
	</form>
</Modal>

<style>
	.ask { position: relative; display: grid; gap: 12px; padding: 20px; }
	.ask :global(p) { margin: 0; }
</style>
