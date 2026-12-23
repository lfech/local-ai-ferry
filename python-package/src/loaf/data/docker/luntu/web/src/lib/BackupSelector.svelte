<script lang="ts">
	// The shared selector popup of System → Backups: a new backup and a restore show the same facts, part tree and footer.
	import Icon from './Icon.svelte';
	import Modal from './Modal.svelte';
	import PartTree from './PartTree.svelte';
	import { sizeText, type BackupNode } from './system';

	type Fact = { label: string; value: string; mono?: boolean };

	let { title, testid, partstestid, facts = [], intro = '', nodes, selected = $bindable([]), confirmLabel,
		danger = false, disabled = false, notes = true, folded = false, recommended, oncancel, onconfirm }:
		{ title: string; testid: string; partstestid: string; facts?: Fact[]; intro?: string; nodes: BackupNode[];
		  selected?: string[]; confirmLabel: string; danger?: boolean; disabled?: boolean; notes?: boolean; folded?: boolean; recommended?: string[];
		  oncancel: () => void; onconfirm: () => void | Promise<void> } = $props();

	const leaves = (n: BackupNode): BackupNode[] => (n.children?.length ? n.children.flatMap(leaves) : [n]);
	const chosen = $derived.by(() => {
		const list = nodes.flatMap(leaves).filter((l) => selected.includes(l.id));
		const sizes = list.map((l) => l.size).filter((s): s is number => typeof s === 'number');
		return { count: list.length, size: sizes.length ? sizes.reduce((a, b) => a + b, 0) : null };
	});
</script>

<Modal label={title} size={1100} onclose={oncancel}>
	<div class="selector" data-testid={testid}>
		<div class="row">
			<h2 class="grow">{title}</h2>
			<button class="btn ghost icon-btn" title="Close" aria-label="Close" data-testid="{testid}-close" onclick={oncancel}><Icon name="close" /></button>
		</div>
		{#if facts.length}
			<dl class="facts">
				{#each facts as fact (fact.label)}
					<div><dt>{fact.label}</dt><dd class:mono={fact.mono}>{fact.value}</dd></div>
				{/each}
			</dl>
		{/if}
		{#if intro}<p class="small muted">{intro}</p>{/if}
		{#if recommended}
			<div class="row wrap">
				<button class="btn" data-testid="{testid}-recommended" disabled={!recommended.length} onclick={() => (selected = [...recommended])}><Icon name="check" /> Recommended parts</button>
				<button class="btn ghost" data-testid="{testid}-none" disabled={!selected.length} onclick={() => (selected = [])}>Select nothing</button>
			</div>
		{/if}
		<PartTree {nodes} bind:selected={selected} testid={partstestid} notes={notes} {folded} />
		<div class="row end">
			<span class="small muted grow">Selected {chosen.count} {chosen.count === 1 ? 'part' : 'parts'}{#if chosen.size !== null}{' · '}{sizeText(chosen.size)}{/if}</span>
			<button class="btn" data-testid="{testid}-cancel" onclick={oncancel}>Cancel</button>
			<button class="btn primary" class:danger={danger} data-testid="{testid}-go" {disabled} onclick={onconfirm}>{confirmLabel}</button>
		</div>
	</div>
</Modal>

<style>
	.selector { display: grid; gap: 12px; padding: 18px 20px 20px; }
	.selector h2, .selector p { margin: 0; }
	.facts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 20px; margin: 0; }
	.facts > div { display: grid; grid-template-columns: 96px minmax(0, 1fr); gap: 8px; padding-bottom: 6px; border-bottom: 1px solid var(--line); }
	.facts dt { color: var(--muted); font-size: 12px; }
	.facts dd { margin: 0; overflow-wrap: anywhere; }
</style>
