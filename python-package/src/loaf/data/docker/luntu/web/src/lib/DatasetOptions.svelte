<script lang="ts">
	import type { Dataset } from './api';
	import { entriesOf, isCollection, shortNames } from './collections';

	// The options of a selection of one dataset: the datasets of a collection stand together, with short names.
	let { datasets, prefix = '', text = (_, name) => name }: { datasets: Dataset[]; prefix?: string; text?: (d: Dataset, name: string) => string } = $props();
	const entries = $derived(entriesOf(datasets));
</script>

{#each entries.filter((e) => !isCollection(e)) as e (e.key)}<option value="{prefix}{e.items[0].id}">{text(e.items[0], e.name)}</option>{/each}
{#each entries.filter(isCollection) as e (e.key)}
	{@const names = shortNames(e.items.map((d) => d.name))}
	<optgroup label={e.name}>{#each e.items as d (d.id)}<option value="{prefix}{d.id}">{text(d, names.get(d.name) ?? d.name)}</option>{/each}</optgroup>
{/each}
