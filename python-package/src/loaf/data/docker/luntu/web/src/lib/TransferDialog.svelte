<script lang="ts">
	// The dialog of System → Exports for an export and for a restore (CTL-14): what is it for, the parts in two columns, the
	// password on the same page, and what the choice means. A purpose is only a shortcut for the checkboxes.
	import type { Snippet } from 'svelte';
	import Icon from './Icon.svelte';
	import Modal from './Modal.svelte';
	import { sizeText, type BackupNode, type PurposeId } from './system';

	let { title, testid, partid, restore = false, nodes, selected = $bindable([]), verb, disabled = false, command, facts, encryption, onclose, onconfirm }: {
		title: string; testid: string; partid: string; restore?: boolean; nodes: BackupNode[]; selected?: string[]; verb: string;
		disabled?: boolean; /** The same transfer on the host, or why the host has none. */ command: (names: string[]) => string;
		facts?: Snippet; encryption?: Snippet; onclose: () => void; onconfirm: () => void | Promise<void> } = $props();

	const PURPOSES = $derived<{ id: PurposeId; name: string; text: string }[]>(restore ? [
		{ id: 'transfer', name: 'Transfer', text: 'Supply this host with software, models and datasets' },
		{ id: 'local', name: 'Local data', text: 'Bring in what was made on the deployment that exported it' },
		{ id: 'backup', name: 'Everything', text: 'Both, as far as this export holds them' }
	] : [
		{ id: 'transfer', name: 'Transfer', text: 'Supply another host with software, models and datasets, also one without internet' },
		{ id: 'local', name: 'Local data', text: 'Take along what was made on this deployment' },
		{ id: 'backup', name: 'Full backup', text: 'Both, to restore this deployment anywhere' }
	]);
	const COLUMNS = $derived([
		{ id: 'fetched', name: 'Downloaded or built', text: 'Can be fetched again while online' },
		{ id: 'local', name: 'Made here', text: restore ? 'Exists only on the deployment that exported it' : 'Exists only on this deployment' }
	]);

	const all = $derived(nodes.flatMap((g) => g.children ?? []));
	const usable = $derived(all.filter((l) => l.available !== false));
	const local = $derived(new Set(nodes.filter((g) => g.origin === 'local').flatMap((g) => (g.children ?? []).map((l) => l.id))));
	const has = (l: BackupNode) => selected.includes(l.id);
	const chosen = $derived(usable.filter(has));
	const size = (list: BackupNode[]) => {
		const known = list.filter((l) => typeof l.size === 'number');
		return known.length ? sizeText(known.reduce((sum, l) => sum + (l.size ?? 0), 0)) : '';
	};
	const count = (n: number) => `${n} ${n === 1 ? 'part' : 'parts'}`;

	// A part checks the parts that it needs, and clearing a part clears the parts that need it.
	function closure(ids: string[], on: boolean) {
		const found = new Set<string>();
		const visit = (id: string) => {
			if (found.has(id)) return;
			found.add(id);
			if (on) (all.find((l) => l.id === id)?.requires ?? []).forEach(visit);
			else all.filter((l) => l.requires?.includes(id)).forEach((l) => visit(l.id));
		};
		ids.forEach(visit);
		return found;
	}
	const keep = (ids: Set<string>) => (selected = usable.filter((l) => ids.has(l.id)).map((l) => l.id));
	function put(list: BackupNode[], on: boolean) {
		const changed = closure(list.map((l) => l.id), on);
		keep(on ? new Set([...selected, ...changed]) : new Set(selected.filter((id) => !changed.has(id))));
	}
	const only = (list: BackupNode[]) => keep(closure(list.map((l) => l.id), true));

	// The purpose that the checked parts amount to. Two can hold the same parts, and then the last chosen one counts.
	let last = $state<PurposeId>('backup');
	const partsOf = (id: PurposeId) => usable.filter((l) => l.purposes?.includes(id));
	const matches = (id: PurposeId) => partsOf(id).length > 0 && partsOf(id).length === chosen.length && partsOf(id).every(has);
	const purpose = $derived(matches(last) ? last : PURPOSES.find((p) => matches(p.id))?.id);
	const nameOf = (id?: PurposeId) => PURPOSES.find((p) => p.id === id)?.name;
	function pick(id: PurposeId) {
		last = id;
		selected = partsOf(id).map((l) => l.id);
	}

	const images = $derived(usable.filter((l) => l.id.startsWith('image:')));
	const someImages = $derived(images.some(has) && !images.every(has));
	const names = $derived(purpose ? [purpose as string] : [...(images.some(has) ? ['images'] : []), ...chosen.filter((l) => !images.includes(l)).map((l) => l.id)]);
	// What no purpose takes is asked for on its own: an export without it is still a full backup.
	const left = $derived(usable.filter((l) => local.has(l.id) && l.purposes?.length && !has(l)));
	const optional = $derived(usable.filter((l) => !l.purposes?.length && !has(l)));
	const replaced = $derived(chosen.filter((l) => l.replaces));
	const list = (parts: BackupNode[]) => (parts.length > 3 ? `${parts.slice(0, 2).map((l) => l.label).join(', ')} and ${parts.length - 2} more` : parts.map((l) => l.label).join(', '));
	const warning = $derived.by(() => {
		if (!chosen.length) return { bad: true, text: 'Choose a purpose or check a part.' };
		if (restore) return replaced.length ? { bad: true, text: `Replaces ${count(replaced.length)} of this deployment.` } : { bad: false, text: 'Replaces nothing on this deployment.' };
		if (left.length) return { bad: true, text: `Not a backup. It leaves out what exists only here: ${list(left)}${size(left) ? ` (${size(left)})` : ''}.` };
		return { bad: false, text: `Holds everything that was made here${optional.length ? `, except: ${list(optional)}` : ''}.` };
	});
	const effect = $derived.by(() => {
		if (!chosen.length) return '';
		const stops = chosen.some((l) => l.stops);
		if (restore) return `${stops ? 'Chat and research stop meanwhile and start again afterwards.' : 'No service stops.'}${replaced.length ? ' If the restore fails, loaf puts the present data of the volumes back, but not settings, images and files.' : ''} ${selected.includes('secrets') ? 'Accounts of this deployment keep their passwords; OpenLIT and the exports get those of the export.' : 'This deployment keeps its passwords.'}`;
		const publish = !left.length && usable.some((l) => l.id === 'models' && !has(l)) && usable.some((l) => l.id === 'models-training');
		return `${stops ? 'Chat stops during the export and starts again afterwards.' : 'Chat keeps running during the export.'}${publish ? ' Trained models that were published to Chat are among the chat models: publish them again after the import.' : ''}`;
	});

	const note = (l: BackupNode) => {
		if (l.available === false) return l.reason ?? 'Not available';
		const needs = l.requires?.length ? `needs ${l.requires.map((id) => all.find((x) => x.id === id)?.label.toLowerCase() ?? id).join(', ')}` : '';
		return [restore ? l.effect : '', needs].filter(Boolean).join(', ');
	};
</script>

{#snippet onlyButton(id: string, label: string, parts: BackupNode[])}
	<button class="only" type="button" data-testid="{partid}-only-{id}" aria-label="Only {label}" title="Check only this" disabled={!parts.length} onclick={() => only(parts)}>Only</button>
{/snippet}

{#snippet part(l: BackupNode, strong: boolean)}
	<div class="line" class:off={l.available === false}>
		<label title={l.note ?? ''}>
			<input type="checkbox" data-testid="{partid}-{l.id}" checked={has(l)} disabled={l.available === false} onchange={(e) => put([l], e.currentTarget.checked)} />
			<span class="name"><span class:strong>{l.label}</span>{#if note(l)}<span class="small muted">{' · '}{note(l)}</span>{/if}</span>
		</label>
		<span class="small muted nowrap">{size([l])}</span>
		{@render onlyButton(l.id, l.label, l.available === false ? [] : [l])}
	</div>
{/snippet}

<Modal label={title} size={1100} {onclose}>
	<form class="transfer" data-testid={testid} onsubmit={(e) => { e.preventDefault(); if (!disabled && chosen.length) onconfirm(); }}>
		<div>
			<div class="row"><h2 class="grow">{title}</h2><button class="btn ghost icon-btn" type="button" title="Close" aria-label="Close" data-testid="{testid}-close" onclick={onclose}><Icon name="close" /></button></div>
			{#if facts}<div class="small muted facts">{@render facts()}</div>{/if}
		</div>

		<fieldset>
			<legend>{restore ? 'What do you want from it?' : 'What is it for?'}</legend>
			<div class="purposes">
				{#each PURPOSES as p (p.id)}
					{@const parts = partsOf(p.id)}
					<label class="purpose" class:on={purpose === p.id} class:off={!parts.length}>
						<input type="radio" name="{testid}-purpose" data-testid="{testid}-purpose-{p.id}" value={p.id} checked={purpose === p.id} disabled={!parts.length} onchange={() => pick(p.id)} />
						<span class="grow"><span class="row"><strong class="grow">{p.name}</strong><span class="small muted nowrap">{size(parts)}</span></span><span class="small muted">{p.text}</span></span>
					</label>
				{/each}
			</div>
		</fieldset>

		<div class="columns">
			{#each COLUMNS as c (c.id)}
				{@const groups = nodes.filter((g) => g.origin === c.id)}
				{@const parts = groups.flatMap((g) => g.children ?? []).filter((l) => l.available !== false)}
				<section aria-label={c.name} data-testid="{testid}-column-{c.id}">
					<div class="head"><div class="grow"><h3>{c.name}</h3><div class="small muted">{c.text}</div></div>
						<div class="sum small nowrap"><strong>{size(parts.filter(has)) || (parts.some(has) ? '' : '0 B')}</strong><div class="muted">{size(parts) ? `of ${size(parts)}` : ''}</div></div></div>
					{#each groups as g (g.id)}
						{@const children = g.children ?? []}
						{@const open = children.filter((l) => l.available !== false)}
						{@const on = open.filter(has).length}
						<div class="group">
							{#if children.length === 1}
								{@render part(children[0], true)}
							{:else}
								<div class="line" class:off={!open.length}>
									<label>
										<input type="checkbox" data-testid="{partid}-{g.id}" checked={on > 0 && on === open.length} indeterminate={on > 0 && on < open.length} disabled={!open.length} onchange={() => put(open, on < open.length)} />
										<span class="name strong">{g.label}</span>
									</label>
									<span class="small muted nowrap">{size(open)}</span>
									{@render onlyButton(g.id, g.label, open)}
								</div>
								<div class="children">{#each children as l (l.id)}{@render part(l, false)}{/each}</div>
							{/if}
						</div>
					{/each}
				</section>
			{/each}
		</div>

		{#if encryption}<div class="box" data-testid="{testid}-encryption">{@render encryption()}</div>{/if}

		<div class="foot">
			<div class="grow" aria-live="polite" data-testid="{testid}-summary">
				<div><strong>{nameOf(purpose) ?? (chosen.length ? 'Own selection' : 'Nothing selected')}</strong>{' · '}{count(chosen.length)}{#if size(chosen)}{' · '}{size(chosen)}{/if}
					{#if !purpose && partsOf(last).length}<button class="back" type="button" data-testid="{testid}-back" onclick={() => pick(last)}>Back to {nameOf(last)}</button>{/if}</div>
				<div class="small" class:warn={warning.bad} class:fine={!warning.bad}>{warning.text}</div>
				{#if effect}<div class="small muted">{effect}</div>{/if}
				{#if chosen.length}<div class="small muted" data-testid="{testid}-command">{#if someImages}On the host, an export takes all images or none.{:else}<code>{command(names)}</code>{/if}</div>{/if}
			</div>
			<div class="row">
				<button class="btn" type="button" data-testid="{testid}-cancel" onclick={onclose}>Cancel</button>
				<button class="btn primary" data-testid="{testid}-go" disabled={disabled || !chosen.length}>{verb}</button>
			</div>
		</div>
	</form>
</Modal>

<style>
	.transfer { display: grid; gap: 16px; padding: 18px 20px 0; }
	h2, h3 { margin: 0; overflow-wrap: anywhere; }
	h3 { font-size: 15px; }
	.facts { margin-top: 4px; overflow-wrap: anywhere; }
	fieldset { margin: 0; padding: 0; border: 0; min-width: 0; }
	legend { padding: 0; margin-bottom: 8px; font-weight: 600; }
	input { margin: 0; flex: none; }
	.purposes { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 10px; }
	.purpose { display: flex; gap: 10px; align-items: flex-start; padding: 11px 13px; border: 1px solid var(--line); border-radius: 10px; cursor: pointer; }
	.purpose input { margin-top: 3px; }
	.purpose:hover:not(.off) { background: var(--bg-hover); }
	.purpose.on { border-color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent); }
	.purpose.off, .line.off, .line.off label { color: var(--muted); cursor: default; }
	.columns { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr)); gap: 14px; align-items: start; }
	section, .box { border: 1px solid var(--line); border-radius: 10px; min-width: 0; }
	section { overflow: hidden; }
	.box { padding: 12px 14px; }
	.head { display: flex; gap: 12px; padding: 10px 14px; background: var(--bg-sunk); }
	.sum { text-align: right; }
	.group { padding: 6px 6px 6px 14px; border-top: 1px solid var(--line); }
	.children { padding-left: 23px; }
	.line { display: flex; align-items: center; gap: 8px; }
	.line label { display: flex; align-items: center; gap: 9px; flex: 1; min-width: 0; padding: 4px 0; cursor: pointer; }
	.name { min-width: 0; overflow-wrap: anywhere; }
	.strong { font-weight: 600; }
	.only { border: 0; background: none; color: var(--muted); font: inherit; font-size: 12px; padding: 4px 8px; border-radius: 6px; cursor: pointer; }
	.only:hover { background: var(--bg-hover); color: var(--accent); }
	.only:disabled { visibility: hidden; }
	.foot { display: flex; flex-wrap: wrap; gap: 12px 20px; align-items: center; border-top: 1px solid var(--line); padding: 14px 0 20px; background: var(--bg-card); }
	/* What the choice means stays in view, except where the screen is too small for it. */
	@media (min-width: 760px) and (min-height: 640px) { .foot { position: sticky; bottom: 0; } }
	.foot > .grow { flex: 1 1 400px; min-width: 0; }
	.back { border: 0; background: none; color: var(--accent); font: inherit; padding: 0 4px; cursor: pointer; text-decoration: underline; }
	.warn { color: var(--warn); }
	.fine { color: var(--ok); }
	code { font-family: var(--mono); overflow-wrap: anywhere; }
	@media (pointer: coarse) { .only { padding: 10px 12px; } .line label { padding: 9px 0; } }
</style>
