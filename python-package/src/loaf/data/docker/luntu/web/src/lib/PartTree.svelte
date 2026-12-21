<script lang="ts">
	// The parts of a backup as a checkbox tree: a group checks or clears its available parts, a part checks the parts it
	// needs, and clearing a part clears the parts that need it.
	import { sizeText, type BackupNode } from './system';

	let { nodes, selected = $bindable([]), disabled = false, testid = 'parts' }:
		{ nodes: BackupNode[]; selected?: string[]; disabled?: boolean; testid?: string } = $props();

	const leaves = (n: BackupNode): BackupNode[] => (n.children?.length ? n.children.flatMap(leaves) : [n]);
	const all = $derived(nodes.flatMap(leaves));
	const usable = (n: BackupNode) => leaves(n).filter((l) => l.available !== false);
	const size = (n: BackupNode): number | null => {
		const known = leaves(n).filter((l) => typeof l.size === 'number' && (!n.children?.length || selected.includes(l.id)));
		return known.length ? known.reduce((s, l) => s + (l.size ?? 0), 0) : null;
	};

	function needs(id: string, into: Set<string>) {
		if (into.has(id)) return;
		into.add(id);
		for (const r of all.find((l) => l.id === id)?.requires ?? []) needs(r, into);
	}
	function neededBy(id: string, into: Set<string>) {
		into.add(id);
		for (const l of all) if (!into.has(l.id) && l.requires?.includes(id)) neededBy(l.id, into);
	}
	function set(ids: string[], on: boolean) {
		const next = new Set(selected);
		const changed = new Set<string>();
		for (const id of ids) (on ? needs : neededBy)(id, changed);
		for (const id of changed) on ? next.add(id) : next.delete(id);
		selected = all.filter((l) => next.has(l.id) && l.available !== false).map((l) => l.id);
	}
	const state = (n: BackupNode) => {
		const u = usable(n);
		const on = u.filter((l) => selected.includes(l.id)).length;
		return { checked: u.length > 0 && on === u.length, mixed: on > 0 && on < u.length, empty: u.length === 0 };
	};
	const requiresText = (n: BackupNode) =>
		n.requires?.length ? `needs ${n.requires.map((r) => all.find((l) => l.id === r)?.label ?? r).join(', ')}` : '';
</script>

{#snippet tree(list: BackupNode[], depth: number)}
	<ul class="tree" class:top={depth === 0} role={depth === 0 ? 'tree' : 'group'}>
		{#each list as n (n.id)}
			{@const s = state(n)}
			<li role="treeitem" aria-selected={s.checked} aria-expanded={n.children?.length ? true : undefined}>
				<label class="part" class:off={s.empty} title={s.empty ? (n.reason ?? 'Not available') : (n.note ?? '')}>
					<input type="checkbox" data-testid="{testid}-{n.id}" checked={s.checked} indeterminate={s.mixed}
						disabled={disabled || s.empty} onchange={(e) => set(usable(n).map((l) => l.id), e.currentTarget.checked)} />
					<span class:group={!!n.children?.length}>{n.label}</span>
					{#if s.empty && n.reason}<span class="small muted">{n.reason}</span>
					{:else if requiresText(n)}<span class="small muted">{requiresText(n)}</span>{/if}
					<span class="spacer"></span>
					{#if size(n) !== null}<span class="small muted nowrap">{sizeText(size(n))}</span>{/if}
				</label>
				{#if n.children?.length}{@render tree(n.children, depth + 1)}{/if}
			</li>
		{/each}
	</ul>
{/snippet}

<div data-testid={testid}>{@render tree(nodes, 0)}</div>

<style>
	.tree { list-style: none; margin: 0; padding: 0 0 0 22px; }
	.tree.top { padding-left: 0; }
	.part { display: flex; align-items: center; gap: 8px; padding: 3px 6px; border-radius: 6px; cursor: pointer; }
	.part:hover { background: var(--bg-hover); }
	.part.off { cursor: default; color: var(--muted); }
	.part .group { font-weight: 600; }
	.part input { margin: 0; }
	.spacer { flex: 1; }
</style>
