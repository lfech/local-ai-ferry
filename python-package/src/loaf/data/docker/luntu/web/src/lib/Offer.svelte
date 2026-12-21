<script lang="ts">
	import { can, mayOpen, refreshSettings } from './app.svelte';
	import { errorText, runCommand } from './command.svelte';
	import ServiceStartOffer from './ServiceStartOffer.svelte';
	import { offerFor } from './offers';
	import type { CommandBody } from './system';

	let { text = '', service, onchanged }: {
		text?: string | null;
		service?: string | null;
		onchanged?: () => void;
	} = $props();
	const offer = $derived(service ? { kind: 'service' as const, service } : offerFor(text));
	let busy = $state(false);
	let error = $state('');

	async function act(body: CommandBody) {
		if (busy) return;
		busy = true;
		error = '';
		try {
			if (await runCommand(body)) {
				await refreshSettings();
				onchanged?.();
			}
		} catch (e) {
			error = errorText(e);
		} finally {
			busy = false;
		}
	}
</script>

{#if offer}
	<div class="offer" data-testid="offer" data-offer={offer.kind}>
		{#if offer.kind === 'service'}
			<ServiceStartOffer service={offer.service} onstarted={onchanged} />
		{:else if offer.kind === 'online'}
			{#if can('s.mode')}
				<button class="btn" data-testid="offer-online" disabled={busy} onclick={() => act({ type: 'mode.set', online: true })}>Go online</button>
			{:else}
				<span class="small muted">Switch the deployment online under System → Overview.</span>
			{/if}
		{:else if offer.kind === 'images'}
			{#if can('s.images')}
				<button class="btn" data-testid="offer-images" disabled={busy} onclick={() => act({ type: 'images.build' })}>Build missing images</button>
			{:else if mayOpen('images')}
				<a class="btn" href="#/system/images">Open Images</a>
			{:else}
				<span class="small muted">Build the missing images under System → Images.</span>
			{/if}
		{:else if offer.kind === 'config'}
			{#if mayOpen('config')}
				<a class="btn" href="#/system/config">Open Configuration</a>
			{:else}
				<span class="small muted">Switch it on under Configuration.</span>
			{/if}
		{/if}
		{#if error}<span class="small error" role="alert">{error}</span>{/if}
	</div>
{/if}

<style>
	.offer { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
</style>
