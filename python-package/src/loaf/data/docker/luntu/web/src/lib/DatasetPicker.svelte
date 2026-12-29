<script lang="ts">
	import type { Dataset } from './api';
	import { entriesOf, formatsOfItems, found, isCollection, rowsOf, shortNames, type Entry } from './collections';
	import { List } from './list.svelte';
	import Icon from './Icon.svelte';
	import ListSearch from './ListSearch.svelte';
	import Modal from './Modal.svelte';
	import Pager from './Pager.svelte';

	// Chooses datasets from however many there are: a collection is one line with one checkbox and unfolds to its parts.
	// What cannot be used here (`reason` says why) stays out of the way until it is asked for.
	let { title, groups, chosen, reason, onchange, onclose }: {
		title: string;
		groups: { name: string; items: Dataset[] }[];
		chosen: string[];
		reason: (d: Dataset) => string; // empty when the dataset can be used
		onchange: (ids: string[]) => void;
		onclose: () => void;
	} = $props();
	type Line = Entry & { group: string };
	let unfit = $state(false);
	let open = $state<string[]>([]);
	const has = (d: Dataset) => chosen.includes(String(d.id));
	const all = $derived(groups.flatMap((g) => g.items));
	const hidden = $derived(all.filter((d) => reason(d) && !has(d)).length);
	const lines = $derived(groups.flatMap((g) => entriesOf(g.items.filter((d) => unfit || !reason(d) || has(d)), all).map((e): Line => ({ ...e, group: g.name }))));
	const list = new List(() => lines, (e) => `${e.name} ${e.items.map((d) => `${d.name} ${d.format ?? ''}`).join(' ')}`, 12);
	const about = (d: Dataset) => `${d.name} ${d.format ?? ''}`;
	const usable = (items: Dataset[]) => items.filter((d) => has(d) || !reason(d));
	function toggle(items: Dataset[]) {
		const ids = usable(items).map((d) => String(d.id));
		if (!ids.length) return;
		onchange(ids.every((id) => chosen.includes(id)) ? chosen.filter((id) => !ids.includes(id)) : [...new Set([...chosen, ...ids])]);
	}
	const rows = (n: number | null | undefined) => (n == null ? '' : `${n} row${n === 1 ? '' : 's'}`);
	const picked = $derived(all.filter(has));
</script>

{#snippet line(d: Dataset, name: string)}
	{@const why = has(d) ? '' : reason(d)}
	<label class="line" class:off={!!why} data-testid="picker-dataset">
		<input type="checkbox" checked={has(d)} disabled={!!why} onchange={() => toggle([d])} />
		<span class="name" title={d.name}>{name}</span>
		<span class="small muted info">{why || [rows(d.rows), d.format].filter(Boolean).join(' · ')}</span>
	</label>
{/snippet}

<Modal label={title} size={620} {onclose}>
	<div class="pick" data-testid="dataset-picker">
		<div class="row"><h2 class="grow">{title}</h2><button class="btn ghost icon-btn" type="button" title="Close" aria-label="Close" onclick={onclose}><Icon name="close" /></button></div>
		<ListSearch {list} noun="datasets and collections" testid="picker-search" always={all.length > 8} />
		<div class="lines">
			{#each list.shown as e, i (`${e.group}|${e.key}`)}
				{#if groups.filter((g) => g.items.length).length > 1 && e.group !== list.shown[i - 1]?.group}<h3 class="small muted">{e.group}</h3>{/if}
				{#if !isCollection(e)}{@render line(e.items[0], e.name)}
				{:else}
					{@const items = found(e, list.query, about)}
					{@const ready = usable(items)}
					{@const on = ready.filter(has).length}
					{@const key = `${e.group}|${e.key}`}
					{@const names = shortNames(e.items.map((d) => d.name))}
					{@const shown = open.includes(key) !== (!!list.query && items.length < e.items.length)}
					<div class="line" class:off={!ready.length} data-testid="picker-collection">
						<input type="checkbox" aria-label="All of {e.name}" checked={!!on && on === ready.length} indeterminate={!!on && on < ready.length} disabled={!ready.length} onchange={() => toggle(items)} />
						<button class="name" type="button" aria-expanded={shown} onclick={() => (open = open.includes(key) ? open.filter((x) => x !== key) : [...open, key])}>
							<span>{e.name}</span><span class="chev" class:open={shown}><Icon name="chevron" size={14} /></span></button>
						<span class="small muted info">{on && on < items.length ? `${on} of ` : ''}{items.length} datasets · {rows(rowsOf(items))}{formatsOfItems(items) ? ` · ${formatsOfItems(items)}` : ''}</span>
					</div>
					{#if shown}<div class="parts">{#each items as d (d.id)}{@render line(d, names.get(d.name) ?? d.name)}{/each}</div>{/if}
				{/if}
			{:else}
				{#if !list.query}<p class="muted small">No dataset fits here.</p>{/if}
			{/each}
		</div>
		<Pager {list} noun="entries" />
		{#if hidden || unfit}<label class="small muted unfit"><input type="checkbox" bind:checked={unfit} data-testid="picker-unfit" /> Show {hidden || 'those'} that cannot be used here</label>{/if}
		<div class="row foot">
			<span class="small grow" role="status" data-testid="picker-sum">{picked.length ? `${picked.length} dataset${picked.length === 1 ? '' : 's'}, ${rows(rowsOf(picked)) || 'rows unknown'}` : 'None chosen'}</span>
			{#if picked.length}<button class="link small" type="button" onclick={() => onchange([])}>Clear</button>{/if}
			<button class="btn primary" type="button" data-testid="picker-done" onclick={onclose}>Done</button>
		</div>
	</div>
</Modal>

<style>
	.pick { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; padding: 16px 18px; color: var(--text); font-size: 14px; }
	.lines { display: grid; grid-template-columns: minmax(0, 1fr); max-height: 52vh; overflow: auto; }
	h3 { margin: 8px 0 2px; font-weight: 600; }
	.line { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 8px; padding: 5px 6px; border-radius: 8px; }
	.line:hover:not(.off) { background: var(--bg-sunk); }
	.line input { width: auto; margin: 0; }
	label.line:not(.off) { cursor: pointer; }
	.off { color: var(--muted); }
	.name { min-width: 0; overflow-wrap: anywhere; }
	button.name { display: inline-flex; align-items: center; gap: 6px; border: 0; background: none; padding: 0; font: inherit; color: inherit; text-align: left; cursor: pointer; }
	.chev { display: flex; flex: none; color: var(--muted); transition: transform 0.15s; }
	.chev.open { transform: rotate(90deg); }
	.info { text-align: right; }
	.parts { padding-left: 24px; }
	.unfit { display: inline-flex; align-items: center; gap: 6px; }
	.unfit input { width: auto; margin: 0; }
	.foot { border-top: 1px solid var(--line); padding-top: 10px; }
	p { margin: 0; }
	@media (max-width: 520px) { .line { grid-template-columns: auto minmax(0, 1fr); } .info { grid-column: 2; text-align: left; } }
	@media (prefers-reduced-motion: reduce) { .chev { transition: none; } }
</style>
