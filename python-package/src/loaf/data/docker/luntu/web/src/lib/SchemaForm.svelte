<script lang="ts">
	// Every argument of an MS-SWIFT command as a form generated from its schema, with a search: the Advanced drawer and the
	// expert mode of the Presets page. A changed value lands in `overrides`; Reset returns to `base` or the schema default.
	// `folded` (the Presets page): every group starts closed, even with values; a search opens the groups that match, and a
	// group that the user opened or closed stays so. Without it a group with a changed value opens (the Advanced drawer).
	import type { Schema, SchemaField } from './api';
	import Icon from './Icon.svelte';
	import Skeleton from './Skeleton.svelte';

	let {
		schema,
		overrides = $bindable(),
		base = {},
		note = '',
		errors = [],
		folded = false,
		backend = null
	}: {
		schema: Schema | null;
		overrides: Record<string, unknown>;
		base?: Record<string, unknown>; // the values that stand without a change: the plan's arguments
		note?: string; // a load message above the form
		errors?: string[]; // what Luntu refuses, shown at the field it names
		folded?: boolean; // groups start closed and open only by a search or by the user
		backend?: { title: string; takes: (name: string) => boolean } | null; // the step's backend when it does not take every argument
	} = $props();

	let search = $state('');
	const refused = $derived(new Set(schema?.refused ?? []));
	const shown = $derived.by(() => {
		const s = search.trim().toLowerCase();
		return (schema?.groups ?? [])
			.map((g) => ({
				name: g.name,
				fields: g.fields.filter(
					(f) => !refused.has(f.name) && (!s || f.name.toLowerCase().includes(s) || (f.help ?? '').toLowerCase().includes(s))
				)
			}))
			.filter((g) => g.fields.length);
	});
	// How many values each group sets, over all its fields and not only those that the search shows.
	const setCount = $derived(new Map((schema?.groups ?? []).map((g) => [g.name, g.fields.filter((f) => f.name in overrides).length])));
	// The groups that the user opened (true) or closed (false) without a search; folded mode only.
	let opened = $state<Record<string, boolean>>({});
	const isOpen = (g: { name: string; fields: SchemaField[] }) =>
		folded
			? !!search.trim() || opened[g.name] === true
			: !!search.trim() || g.fields.some((f) => f.name in overrides) || undefined;
	function toggled(name: string, open: boolean) {
		// A search opens groups by itself; only what the user does without one is remembered.
		if (folded && !search.trim()) opened[name] = open;
	}
	const fieldError = (name: string) => errors.find((e) => e === name || e.startsWith(name + ' ') || e.includes(': ' + name + ' '));

	type Kind = 'bool' | 'int' | 'float' | 'json' | 'text' | 'select';
	function kind(f: SchemaField): Kind {
		if (f.choices?.length) return 'select';
		const t = (f.type ?? '').toLowerCase();
		if (t.includes('bool')) return 'bool';
		if (/list|dict|tuple|set/.test(t)) return 'json';
		if (t.includes('int')) return 'int';
		if (t.includes('float')) return 'float';
		return 'text';
	}
	const current = (f: SchemaField) => (f.name in overrides ? overrides[f.name] : base?.[f.name] ?? f.default);
	const display = (v: unknown, k: Kind) => (v === null || v === undefined ? '' : k === 'json' ? JSON.stringify(v) : String(v));

	function set(f: SchemaField, k: Kind, raw: string | boolean) {
		if (raw === '' ) return reset(f.name);
		let v: unknown = raw;
		if (k === 'int' || k === 'float') v = Number(raw);
		else if (k === 'json') {
			try { v = JSON.parse(raw as string); } catch { return; } // keep the last valid value while typing
		} else if (k === 'select') v = f.choices!.find((c) => String(c) === raw) ?? raw;
		overrides = { ...overrides, [f.name]: v };
	}
	function reset(name: string) {
		const { [name]: _, ...rest } = overrides;
		overrides = rest;
	}
</script>

<div class="search"><Icon name="search" /><input type="search" placeholder="Search {schema ? schema.groups.reduce((n, g) => n + g.fields.length, 0) : ''} settings" bind:value={search} aria-label="Search settings" /></div>
<div class="body">
	{#if note}<div class="muted small" role="status">{note}</div>{/if}
	{#if !schema}{#if !note}<Skeleton rows={6} label="Loading the schema..." />{/if}
	{:else if !shown.length}<div class="muted">No setting matches "{search}".</div>{/if}
	{#each shown as g (g.name)}
		{@const n = setCount.get(g.name) ?? 0}
		<details open={isOpen(g)} class="group" data-testid="schema-group" data-group={g.name} ontoggle={(e) => toggled(g.name, e.currentTarget.open)}>
			<summary>{g.name} <span class="muted small">{g.fields.length}</span>{#if n}<span class="pill running set" data-testid="schema-group-set">{n} set</span>{/if}</summary>
			{#each g.fields as f (f.name)}
				{@const k = kind(f)}
				{@const v = current(f)}
				{@const wrong = f.name in overrides ? fieldError(f.name) : undefined}
				<div class="f" class:changed={f.name in overrides} data-note={f.help}>
					<label for="f-{f.name}"><span class="mono">{f.name}</span>{#if backend && !backend.takes(f.name)}<span class="small not-on" class:warn={f.name in overrides} data-testid="schema-not-on">not on {backend.title}{f.name in overrides ? ': reset it, or the step does not start' : ''}</span>{/if}{#if f.help}<span class="muted small help">{f.help}</span>{/if}</label>
					<div class="ctl">
						{#if k === 'bool'}
							<input id="f-{f.name}" type="checkbox" checked={!!v} onchange={(e) => set(f, k, e.currentTarget.checked)} />
						{:else if k === 'select'}
							<select id="f-{f.name}" value={display(v, k)} onchange={(e) => set(f, k, e.currentTarget.value)}>
								{#each f.choices ?? [] as c}<option value={String(c)}>{String(c)}</option>{/each}
							</select>
						{:else}
							<input id="f-{f.name}" type={k === 'int' || k === 'float' ? 'number' : 'text'} step={k === 'float' ? 'any' : undefined}
								value={display(v, k)} placeholder={display(f.default, k)} aria-invalid={wrong ? true : undefined} onchange={(e) => set(f, k, e.currentTarget.value)} />
						{/if}
						{#if f.name in overrides}<button class="btn ghost" title="Back to the automatic or default value" onclick={() => reset(f.name)}>Reset</button>{/if}
					</div>
					{#if wrong}<span class="error small wrong" role="alert">{wrong}</span>{/if}
				</div>
			{/each}
		</details>
	{/each}
	{#if schema?.refused?.length}
		<p class="muted small">Never accepted, for safety: <span class="mono">{schema.refused.join(', ')}</span></p>
	{/if}
</div>

<style>
	.search { display: flex; align-items: center; gap: 8px; padding: 10px 18px; color: var(--muted); }
	.body { flex: 1; overflow-y: auto; padding: 0 18px 14px; display: flex; flex-direction: column; gap: 8px; }
	.group { border: 1px solid var(--line); border-radius: 10px; padding: 0 12px; }
	summary { cursor: pointer; padding: 9px 0; font-weight: 600; }
	.set { margin-left: 8px; font-weight: 500; }
	.f { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 4px 12px; padding: 8px 0; border-top: 1px solid var(--line); align-items: start; }
	.f.changed { border-left: 3px solid var(--accent); padding-left: 8px; margin-left: -11px; }
	.f label { display: grid; gap: 2px; word-break: break-word; }
	.help { display: -webkit-box; -webkit-line-clamp: 3; line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
	.ctl { display: flex; gap: 4px; align-items: center; }
	.wrong { grid-column: 1 / -1; }
	.not-on:not(.warn) { color: var(--muted); }
	@media (max-width: 560px) { .f { grid-template-columns: 1fr; } }
</style>
