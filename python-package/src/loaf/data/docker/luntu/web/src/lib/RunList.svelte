<script lang="ts">
	import type { Run } from './api';
	import { ACTIVE } from './api';
	import { List } from './list.svelte';
	import { runDetail, runTitle } from './util';
	import ListSearch from './ListSearch.svelte';
	import Pager from './Pager.svelte';
	import RunCard from './RunCard.svelte';

	// The jobs that belong to a form, newest first: those at work and the last ones, and every other on request.
	let { runs, noun = 'jobs', last = 3, testid, onchanged }:
		{ runs: Run[]; noun?: string; last?: number; testid?: string; onchanged?: () => void } = $props();
	const sorted = $derived([...runs].sort((a, b) => (b.created ?? '').localeCompare(a.created ?? '')));
	const few = $derived.by(() => {
		const working = sorted.filter((r) => ACTIVE.includes(r.status));
		return [...working, ...sorted.filter((r) => !ACTIVE.includes(r.status)).slice(0, Math.max(0, last - working.length))];
	});
	let all = $state(false);
	const list = new List(() => sorted, (r) => `${runTitle(r)} ${runDetail(r)} ${r.status} ${r.id}`);
</script>

{#if runs.length}
	<div class="jobs" data-testid={testid}>
		{#if all}
			<ListSearch {list} {noun} />
			{#each list.shown as r (r.id)}<RunCard run={r} {onchanged} />{/each}
			<Pager {list} {noun} />
		{:else}
			{#each few as r (r.id)}<RunCard run={r} {onchanged} />{/each}
		{/if}
		{#if runs.length > few.length}
			<div><button class="link small" type="button" aria-expanded={all} onclick={() => (all = !all)}>{all ? 'Show the latest only' : `Show all ${runs.length} ${noun}`}</button></div>
		{/if}
	</div>
{/if}

<style>
	.jobs { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
</style>
