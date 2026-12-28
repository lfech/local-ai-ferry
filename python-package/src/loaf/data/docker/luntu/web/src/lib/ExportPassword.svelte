<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { app, loadMe } from './app.svelte';
	import { dialogError } from './command.svelte';
	import Icon from './Icon.svelte';
	import Modal from './Modal.svelte';
	import { system } from './system';
	import { copyLater } from './util';

	// Shows the saved export password once, right after an export that it encrypts. It comes over the route of the Secrets
	// page, with the same permission, password and entry in Activity, and leaves the page with this dialog.
	let { onclose }: { onclose: () => void } = $props();
	let value = $state('');
	let password = $state('');
	let busy = $state(false);
	let error = $state('');
	let copied = $state(false);
	let asks = $state(!!app.secrets?.sealed);

	async function show(entered?: string) {
		busy = true;
		error = '';
		try {
			value = (await system.showSecret('export-password', entered)).value;
		} catch (e) {
			// Another administrator may have encrypted the secrets since this page was loaded.
			if (!asks) await loadMe();
			if (!asks && app.secrets?.sealed) asks = true;
			else error = dialogError(e);
		} finally {
			password = '';
			busy = false;
		}
	}
	async function copy() {
		copied = await copyLater(Promise.resolve(value));
		if (!copied) error = 'This browser does not allow copying here. Select the password instead.';
	}
	onMount(() => { if (!asks) void show(); });
	onDestroy(() => (value = password = ''));
</script>

<Modal label="Write down the export password" size={480} {onclose}>
	<form class="box" data-testid="export-password" onsubmit={(e) => { e.preventDefault(); if (!busy && password) void show(password); }}>
		<div class="row"><h2 class="grow">Write down the export password</h2><button class="btn ghost icon-btn" type="button" title="Close" aria-label="Close" onclick={onclose}><Icon name="close" /></button></div>
		{#if value}
			<div class="value"><span class="mono grow" data-testid="export-password-value">{value}</span>
				<button class="btn icon-btn" type="button" title={copied ? 'Copied' : 'Copy'} aria-label={copied ? 'Copied' : 'Copy'} data-testid="export-password-copy" onclick={copy}><Icon name={copied ? 'check' : 'copy'} size={18} /></button></div>
			<p><strong>Write it down now: this export shows it only once.</strong> Without it, nobody can open the export.</p>
			<p class="small muted">On another host, enter it when the restore asks which password opens the export.{#if value.startsWith('luntu:')}{' '}It comes from a Luntu password and still opens this export when that password changes.{/if}</p>
		{:else if asks}
			<p>The export is running. Its password is shown once, so that you can write it down.</p>
			<input class="sr" type="text" autocomplete="username" value={app.secrets?.account ?? ''} readonly tabindex="-1" aria-hidden="true" />
			<label class="field"><span>Luntu password of {app.secrets?.account ?? 'the administrator'}</span>
				<input type="password" autocomplete="current-password" data-focus data-testid="export-password-unlock" bind:value={password} disabled={busy} aria-invalid={!!error} /></label>
		{:else if busy}<p class="muted" role="status">Opening the export password...</p>{/if}
		{#if error}<div class="error small" role="alert" data-testid="export-password-error">{error}</div>{/if}
		<div class="row end">
			{#if value}<button class="btn primary" type="button" data-testid="export-password-done" onclick={onclose}>I wrote it down</button>
			{:else}
				<button class="btn" type="button" data-testid="export-password-skip" onclick={onclose}>Not now</button>
				{#if asks}<button class="btn primary" data-testid="export-password-show" disabled={busy || !password}>{busy ? 'Opening...' : 'Show it once'}</button>{/if}
			{/if}
		</div>
	</form>
</Modal>

<style>
	.box { position: relative; display: grid; gap: 12px; padding: 20px; }
	p { margin: 0; }
	.value { display: flex; gap: 10px; align-items: center; background: var(--bg-sunk); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }
	.value .mono { overflow-wrap: anywhere; user-select: all; }
	.end { justify-content: flex-end; }
</style>
