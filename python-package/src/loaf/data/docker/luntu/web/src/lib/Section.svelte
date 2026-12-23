<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { TopicId } from './help';
	import Icon from './Icon.svelte';
	import Info from './Info.svelte';
	import { remember, remembered } from './list.svelte';

	// A part of a page: its title, how much it holds, its explanation and its buttons. With `fold` it can be folded; the
	// choice is kept per browser. `step` numbers the parts of a workflow from top to bottom.
	let { title, step, count, note = '', topic, fold, folded = false, testid, id, actions, children }: {
		title: string; step?: number; count?: number | string; note?: string; topic?: TopicId; fold?: string; folded?: boolean;
		testid?: string; id?: string; actions?: Snippet; children: Snippet;
	} = $props();
	// svelte-ignore state_referenced_locally
	let open = $state(!fold || remembered(`open-${fold}`, !folded));
	function toggle() {
		open = !open;
		if (fold) remember(`open-${fold}`, open);
	}
	/** Unfolds the section without changing what the browser keeps. */
	export function show() { open = true; }
</script>

<section class="part" data-help={topic} data-testid={testid} {id}>
	<div class="part-head">
		{#if step}<span class="step-no" aria-hidden="true">{step}</span>{/if}
		{#if fold}
			<h2><button class="fold-btn" type="button" aria-expanded={open} data-testid={testid ? `${testid}-fold` : undefined} onclick={toggle}>
				<span class="chev" class:open><Icon name="chevron" /></span>{title}</button></h2>
		{:else}<h2>{title}</h2>{/if}
		{#if count !== undefined && count !== ''}<span class="pill">{count}</span>{/if}
		{#if topic}<Info {topic} />{/if}
		<span class="spacer"></span>
		{@render actions?.()}
	</div>
	{#if note && open}<p class="muted small">{note}</p>{/if}
	<div class="part-body" hidden={!open}>{@render children()}</div>
</section>

<style>
	.part { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; scroll-margin-top: 16px; }
	.part-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; min-height: 30px; }
	.part-body { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; }
	.step-no { width: 22px; height: 22px; border-radius: 50%; display: grid; place-items: center; font-size: 12px; font-weight: 700; color: var(--accent-ink); background: var(--accent); flex: none; }
	.fold-btn { display: inline-flex; align-items: center; gap: 6px; border: 0; background: none; padding: 2px 4px 2px 0; border-radius: 6px; font: inherit; color: inherit; cursor: pointer; text-align: left; }
	.chev { display: flex; color: var(--muted); transition: transform 0.18s ease; }
	.chev.open { transform: rotate(90deg); }
	p { margin: 0; }
	@media (prefers-reduced-motion: reduce) { .chev { transition: none; } }
</style>
