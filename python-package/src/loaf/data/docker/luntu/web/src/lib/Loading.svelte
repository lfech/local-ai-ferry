<script lang="ts">
	import type { Loader } from './app.svelte';
	import Offer from './Offer.svelte';
	import Skeleton, { type SkeletonShape } from './Skeleton.svelte';

	// What a page shows until its data is there: placeholders in the shape of the data (`skeleton`) or a short text, or the
	// error at that place with a button to try again.
	let { loader, missing = '', back, skeleton }: {
		loader: Loader; missing?: string; back?: { href: string; text: string }; skeleton?: SkeletonShape;
	} = $props();
	const gone = $derived(!!missing && loader.status === 404);
</script>

{#if loader.error}
	<div class="card load-error" role="alert" data-testid="load-error">
		<div class="error">{gone ? missing : loader.error}</div>
		{#if !gone}<Offer text={loader.error} onchanged={loader.run} />{/if}
		<div class="row wrap">
			{#if !gone}<button class="btn" data-testid="load-retry" disabled={loader.busy} onclick={loader.run}>{loader.busy ? 'Loading...' : 'Try again'}</button>{/if}
			{#if back}<a href={back.href}>{back.text}</a>{/if}
		</div>
	</div>
{:else if skeleton}
	<Skeleton {...skeleton} testid="load-skeleton" />
{:else}
	<div class="muted" role="status">Loading...</div>
{/if}

<style>
	.load-error { display: grid; gap: 10px; }
</style>
