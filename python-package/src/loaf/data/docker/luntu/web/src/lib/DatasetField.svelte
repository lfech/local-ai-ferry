<script lang="ts">
	import type { Dataset } from './api';
	import { entriesOf, isCollection } from './collections';
	import DatasetPicker from './DatasetPicker.svelte';
	import Icon from './Icon.svelte';

	// The chosen datasets of a form as a few chips, and the button that opens the picker. A collection is one chip.
	let { title, groups, chosen, reason, onchange, testid, empty = 'Choose datasets' }: {
		title: string; groups: { name: string; items: Dataset[] }[]; chosen: string[]; reason: (d: Dataset) => string;
		onchange: (ids: string[]) => void; testid: string; empty?: string;
	} = $props();
	const FEW = 5;
	let open = $state(false);
	const all = $derived(groups.flatMap((g) => g.items));
	const chips = $derived(entriesOf(chosen.map((id) => all.find((d) => String(d.id) === id) ?? { id, name: id }), all));
	const text = (e: (typeof chips)[number]) => (isCollection(e) ? `${e.name} (${e.items.length === e.whole ? e.whole : `${e.items.length} of ${e.whole}`})` : e.name);
	const remove = (e: (typeof chips)[number]) => onchange(chosen.filter((id) => !e.items.some((d) => String(d.id) === id)));
</script>

<div class="field-ds">
	{#each chips.slice(0, FEW) as e (e.key)}
		<span class="tag" data-testid="dataset-chip">{text(e)}<button type="button" aria-label="Remove dataset {e.name}" onclick={() => remove(e)}><Icon name="close" size={12} /></button></span>
	{/each}
	{#if chips.length > FEW}<button class="link small" type="button" onclick={() => (open = true)}>and {chips.length - FEW} more</button>{/if}
	<button class="btn choose" type="button" data-testid={testid} aria-haspopup="dialog" onclick={() => (open = true)}>{chosen.length ? 'Change' : empty}</button>
</div>
{#if open}<DatasetPicker {title} {groups} {chosen} {reason} {onchange} onclose={() => (open = false)} />{/if}

<style>
	.field-ds { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }
	.tag { display: inline-flex; align-items: center; gap: 4px; min-width: 0; padding: 2px 4px 2px 9px; border-radius: 999px; background: var(--bg-sunk); border: 1px solid var(--line); font-size: 13px; color: var(--text); overflow-wrap: anywhere; }
	.tag button { display: flex; border: 0; background: none; color: var(--muted); cursor: pointer; padding: 3px 5px; border-radius: 50%; }
	.tag button:hover, .tag button:focus-visible { color: var(--text); }
	.choose { font-size: 13px; }
</style>
