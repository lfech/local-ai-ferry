<script lang="ts">
	// The parts of a backup as a checkbox tree: a group checks or clears its available parts, a part checks the parts it
	// needs, and clearing a part clears the parts that need it.
	import Icon from './Icon.svelte';
	import { sizeText, type BackupNode } from './system';

	let { nodes, selected = $bindable([]), disabled = false, testid = 'parts', notes = false, folded = false }:
		{ nodes: BackupNode[]; selected?: string[]; disabled?: boolean; testid?: string; notes?: boolean;
		  folded?: boolean } = $props();
	let open = $state<Record<string, boolean>>({});
	const isOpen = (n: BackupNode) => !folded || !n.children?.length || !!open[n.id];
	function toggle(n: BackupNode) { open = { ...open, [n.id]: !open[n.id] }; }

	const leaves = (n: BackupNode): BackupNode[] => (n.children?.length ? n.children.flatMap(leaves) : [n]);
	const all = $derived(nodes.flatMap(leaves));
	const usable = (n: BackupNode) => leaves(n).filter((l) => l.available !== false);
	const size = (n: BackupNode): number | null => {
		const known = leaves(n).filter((l) => typeof l.size === 'number' && l.available !== false);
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
	const choice = (n: BackupNode) => {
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
			{@const s = choice(n)}
			{@const group = !!n.children?.length}
			<li role="treeitem" aria-selected={s.checked} aria-expanded={group ? isOpen(n) : undefined}>
				{#if group}
					<div class="part" class:off={s.empty} title={s.empty ? 'Not available' : ''}>
						<input type="checkbox" data-testid="{testid}-{n.id}" checked={s.checked} indeterminate={s.mixed}
							disabled={disabled || s.empty} onchange={(e) => set(usable(n).map((l) => l.id), e.currentTarget.checked)} />
						<span class="part-name-line">
							<button class="part-name group fold-name" type="button" aria-expanded={isOpen(n)}
								data-testid="{testid}-fold-{n.id}" onclick={() => toggle(n)}>
								<span class="chev" class:open={isOpen(n)}><Icon name="chevron" size={13} /></span>{n.label}
							</button>
							<span class="group-actions small">
								<button class="link-btn" type="button" disabled={disabled || s.empty}
									data-testid="{testid}-{n.id}-all" onclick={() => set(usable(n).map((l) => l.id), true)}>all</button>
								<button class="link-btn" type="button" disabled={disabled || s.empty}
									data-testid="{testid}-{n.id}-none" onclick={() => set(usable(n).map((l) => l.id), false)}>none</button>
							</span>
						</span>
						<span class="part-info small muted"></span>
						<span class="part-size group-size nowrap">{#if size(n) !== null}{sizeText(size(n))}{/if}</span>
					</div>
				{:else}
					<label class="part" class:off={s.empty} title={s.empty ? (n.reason ?? 'Not available') : (n.note ?? '')}>
						<input type="checkbox" data-testid="{testid}-{n.id}" checked={s.checked} indeterminate={s.mixed}
							disabled={disabled || s.empty} onchange={(e) => set(usable(n).map((l) => l.id), e.currentTarget.checked)} />
						<span class="part-name">{n.label}</span>
						<span class="part-info small muted">
							{#if s.empty && n.reason}{n.reason}{:else if requiresText(n)}{requiresText(n)}{/if}
							{#if notes && n.note}{#if (s.empty && n.reason) || requiresText(n)}{' '}·{' '}{/if}{n.note}{/if}
						</span>
						<span class="part-size small muted nowrap">{#if size(n) !== null}{sizeText(size(n))}{/if}</span>
					</label>
				{/if}
				{#if group && isOpen(n)}{@render tree(n.children ?? [], depth + 1)}{/if}
			</li>
		{/each}
	</ul>
{/snippet}

<div class="part-tree" data-testid={testid}>{@render tree(nodes, 0)}</div>

<style>
	.part-tree { max-height: 42vh; overflow: auto; }
	.tree { list-style: none; margin: 0; padding: 0 0 0 22px; }
	.tree.top { padding-left: 0; }
	.part { display: grid; grid-template-columns: auto minmax(120px, 0.9fr) minmax(0, 1.4fr) auto; align-items: center; gap: 8px; padding: 3px 6px; border-radius: 6px; cursor: pointer; }
	.part:hover { background: var(--bg-hover); }
	.part.off { cursor: default; color: var(--muted); }
	.part .group { font-weight: 600; }
	.part input { margin: 0; }
	.part-name-line { display: flex; align-items: center; gap: 12px; min-width: 0; }
	.fold-name { display: inline-flex; align-items: center; gap: 4px; border: 0; background: none; color: inherit; font: inherit; padding: 0; cursor: pointer; text-align: left; }
	.group-actions { display: flex; gap: 10px; align-items: center; flex: none; }
	.link-btn { border: 0; background: none; color: var(--accent); padding: 0; cursor: pointer; font: inherit; }
	.link-btn:hover:not(:disabled) { text-decoration: underline; }
	.link-btn:disabled { opacity: 0.4; cursor: default; }
	.chev { display: inline-flex; transition: transform 0.15s ease; }
	.chev.open { transform: rotate(90deg); }
	.part-info { overflow-wrap: anywhere; }
	.part-size { text-align: right; }
	.group-size { font-weight: 600; color: var(--text); }
</style>
