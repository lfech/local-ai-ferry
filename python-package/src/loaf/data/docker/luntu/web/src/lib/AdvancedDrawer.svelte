<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Plan, type Schema, type SchemaField } from './api';
	import { parseYaml, same, toYaml } from './util';
	import { confirmAction, errorText } from './command.svelte';
	import { helping } from './help.svelte';
	import Icon from './Icon.svelte';
	import { deletePreset, loadPresets, presetState, savePreset } from './presets.svelte';
	import baked from './baked-schema.json';

	let {
		command,
		title,
		plan,
		loading = false,
		overrides = $bindable(),
		selectedPreset = '',
		onpreset,
		onclose
	}: {
		command: string;
		title: string;
		plan: Plan | null;
		loading?: boolean; // the first plan of the step is on its way
		overrides: Record<string, unknown>;
		selectedPreset?: string;
		onpreset?: (name: string | null) => void;
		onclose: () => void;
	} = $props();

	let dlg: HTMLDialogElement;
	let tab = $state<'form' | 'yaml'>('form');
	const BAKED = baked as unknown as Record<string, Schema>;
	// svelte-ignore state_referenced_locally
	let schema = $state<Schema | null>(BAKED[command] ?? null);
	let loadError = $state('');
	let search = $state('');
	let presetName = $state('');
	let presetMessage = $state('');
	let presetError = $state('');
	let presetBusy = $state(false);
	const storedPresets = $derived(presetState.byCommand[command] ?? []);
	const namedPreset = $derived(storedPresets.find((p) => p.name === presetName.trim()));
	const existingPreset = $derived(!!namedPreset && !namedPreset.builtin);
	const builtinName = $derived(!!namedPreset?.builtin);

	onMount(() => {
		dlg.showModal();
		// A built-in preset cannot be changed, so its name is not offered for saving.
		presetName = storedPresets.find((p) => p.name === selectedPreset)?.builtin ? '' : selectedPreset;
		api.schema(command).then((s) => { schema = s; loadError = ''; }).catch((e) => {
			loadError = schema ? 'Using the baked schema; live refresh failed: ' + (e instanceof Error ? e.message : String(e)) : (e instanceof Error ? e.message : String(e));
		});
		loadPresets(command).catch(() => {});
	});

	async function saveCurrentPreset() {
		const name = presetName.trim();
		if (!name) {
			presetError = 'A preset needs a name.';
			return;
		}
		presetBusy = true;
		presetError = '';
		presetMessage = '';
		try {
			await savePreset(command, name, $state.snapshot(overrides));
			onpreset?.(name);
			dlg.close();
		} catch (e) {
			presetError = errorText(e);
		} finally {
			presetBusy = false;
		}
	}
	async function removeCurrentPreset() {
		const name = presetName.trim();
		if (!name || !existingPreset || presetBusy) return;
		presetError = '';
		presetMessage = '';
		const deleted = await confirmAction({
			title: `Delete the preset "${name}"?`, text: 'Steps that use it keep their settings.', verb: 'Delete', danger: true,
			run: () => deletePreset(command, name)
		});
		if (!deleted) return;
		presetMessage = `Deleted preset "${name}".`;
		presetName = '';
		onpreset?.(null);
	}

	// ---- form ----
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
	const count = $derived(Object.keys(overrides).length);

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
	const current = (f: SchemaField) => (f.name in overrides ? overrides[f.name] : plan?.arguments?.[f.name] ?? f.default);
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

	// ---- YAML ----
	let yamlText = $state('');
	let dirty = $state(false);
	let yamlErrors = $state<string[]>([]);
	// The plan can be older than the last edit, and it does not name the settings that only Luntu knows (the global batch).
	const shownYaml = $derived(toYaml({ ...Object.fromEntries(Object.entries(plan?.arguments ?? {}).filter(([, v]) => v != null)), ...overrides }));
	$effect(() => {
		if (!dirty) yamlText = shownYaml;
	});
	// What the text said, and which settings were chosen, when its editing began.
	let before: { text: Record<string, unknown>; overrides: Record<string, unknown> } = { text: {}, overrides: {} };
	function edited() {
		if (!dirty) before = { text: parseYaml(shownYaml).value, overrides: $state.snapshot(overrides) as Record<string, unknown> };
		dirty = true;
	}

	/** Takes over the lines that were changed, added or removed; every other setting stays as it is now. */
	function applyYaml() {
		const { value, errors } = parseYaml(yamlText);
		const changed = [...new Set([...Object.keys(value), ...Object.keys(before.text)])]
			.filter((k) => !(k in value && k in before.text && same(value[k], before.text[k])));
		const bad = changed.filter((k) => k in value && refused.has(k)).map((k) => `"${k}" is refused and cannot be set.`);
		const clash = changed.filter((k) => k in overrides !== k in before.overrides || !same(overrides[k], before.overrides[k]))
			.map((k) => `"${k}" was also changed outside this text. Revert to read the current settings, then edit it again.`);
		yamlErrors = [...errors, ...bad, ...clash];
		if (yamlErrors.length) return;
		const next = { ...overrides };
		for (const k of changed) {
			if (k in value) next[k] = value[k];
			else delete next[k];
		}
		overrides = next;
		dirty = false;
	}
	function download() {
		const url = URL.createObjectURL(new Blob([yamlText], { type: 'text/yaml' }));
		const a = document.createElement('a');
		a.href = url;
		a.download = `luntu-${command}.yaml`;
		a.click();
		URL.revokeObjectURL(url);
	}
	const copy = () => navigator.clipboard?.writeText(yamlText);
</script>

<dialog bind:this={dlg} data-help="step.advanced" onclose={onclose} onclick={(e) => e.target === dlg && dlg.close()}>
	<div class="drawer">
		<header class="row">
			<div>
				<h2>Advanced: {title}</h2>
				<div class="muted small">
					swift {command}{#if schema?.swift_version}{' · MS-SWIFT ' + schema.swift_version}{/if}{#if count}{' · ' + count + ' changed'}{/if}
				</div>
			</div>
			<span class="spacer"></span>
			<button class="btn ghost icon-btn" type="button" title="Press it, then click a setting to read what it does (key F1)" aria-label="Help: explain what I click next" data-help="help.tool" data-testid="drawer-help" onclick={() => (helping.armed = true)}><strong>?</strong></button>
			<button class="btn ghost" aria-label="Close" onclick={() => dlg.close()}><Icon name="close" /></button>
		</header>

		<div class="tabs" role="tablist">
			<button role="tab" aria-selected={tab === 'form'} class:on={tab === 'form'} onclick={() => (tab = 'form')}>Form</button>
			<button role="tab" data-testid="drawer-tab-yaml" aria-selected={tab === 'yaml'} class:on={tab === 'yaml'} onclick={() => (tab = 'yaml')}>YAML</button>
		</div>

		{#if plan?.errors?.length}
			<ul class="error small errs" role="alert">{#each plan.errors as e}<li>{e}</li>{/each}</ul>
		{/if}

		{#if tab === 'form'}
			<div class="search"><Icon name="search" /><input type="search" placeholder="Search {schema ? schema.groups.reduce((n, g) => n + g.fields.length, 0) : ''} settings" bind:value={search} aria-label="Search settings" /></div>
			<div class="body">
				{#if loadError}<div class="muted small" role="status">{loadError}</div>{/if}
				{#if !schema}{#if !loadError}<div class="muted">Loading the schema...</div>{/if}
				{:else if !shown.length}<div class="muted">No setting matches "{search}".</div>{/if}
				{#each shown as g (g.name)}
					<details open={!!search.trim() || g.fields.some((f) => f.name in overrides) || undefined} class="group">
						<summary>{g.name} <span class="muted small">{g.fields.length}</span></summary>
						{#each g.fields as f (f.name)}
							{@const k = kind(f)}
							{@const v = current(f)}
							<div class="f" class:changed={f.name in overrides} data-note={f.help}>
								<label for="f-{f.name}"><span class="mono">{f.name}</span>{#if f.help}<span class="muted small help">{f.help}</span>{/if}</label>
								<div class="ctl">
									{#if k === 'bool'}
										<input id="f-{f.name}" type="checkbox" checked={!!v} onchange={(e) => set(f, k, e.currentTarget.checked)} />
									{:else if k === 'select'}
										<select id="f-{f.name}" value={display(v, k)} onchange={(e) => set(f, k, e.currentTarget.value)}>
											{#each f.choices ?? [] as c}<option value={String(c)}>{String(c)}</option>{/each}
										</select>
									{:else}
										<input id="f-{f.name}" type={k === 'int' || k === 'float' ? 'number' : 'text'} step={k === 'float' ? 'any' : undefined}
											value={display(v, k)} placeholder={display(f.default, k)} onchange={(e) => set(f, k, e.currentTarget.value)} />
									{/if}
									{#if f.name in overrides}<button class="btn ghost" title="Back to the automatic or default value" onclick={() => reset(f.name)}>Reset</button>{/if}
								</div>
							</div>
						{/each}
					</details>
				{/each}
				{#if schema?.refused?.length}
					<p class="muted small">Never accepted, for safety: <span class="mono">{schema.refused.join(', ')}</span></p>
				{/if}
			</div>
		{:else if loading && !dirty}
			<div class="body yaml"><div class="muted" role="status" data-testid="drawer-yaml-loading">Loading the settings of this step...</div></div>
		{:else}
			<div class="body yaml">
				{#if !plan}<div class="muted small" role="status">Luntu has no plan for this step yet, so only the settings that you changed are listed.</div>{/if}
				<textarea data-testid="drawer-yaml" spellcheck="false" aria-label="Arguments as YAML" bind:value={yamlText} oninput={edited}></textarea>
				{#if yamlErrors.length}<ul class="error small" role="alert" data-testid="drawer-yaml-errors">{#each yamlErrors as e}<li>{e}</li>{/each}</ul>{/if}
				<div class="row wrap">
					<button class="btn primary" data-testid="drawer-apply" disabled={!dirty} onclick={applyYaml}>Apply</button>
					<button class="btn" data-testid="drawer-revert" disabled={!dirty} onclick={() => { dirty = false; yamlErrors = []; }}>Revert</button>
					<span class="spacer"></span>
					<button class="btn" onclick={copy}><Icon name="copy" /> Copy</button>
					<button class="btn" onclick={download}><Icon name="download" /> Download</button>
				</div>
				<p class="muted small">The arguments of <span class="mono">swift {command}</span>, and the settings that Luntu plans with. Lines that you do not change stay as they are; a line that you remove goes back to its automatic value.</p>
			</div>
		{/if}

		<div class="preset-box">
			<div class="row wrap">
				<label class="field grow"><span>Save advanced settings as preset</span>
					<input bind:value={presetName} placeholder="e.g. long-context" data-testid="preset-name" />
				</label>
				<button class="btn" type="button" onclick={saveCurrentPreset} data-testid="preset-save" disabled={presetBusy || builtinName || !presetName.trim()}>{existingPreset ? 'Update preset' : 'Save preset'}</button>
				{#if existingPreset}<button class="btn ghost icon-btn danger" type="button" title="Delete preset" aria-label="Delete preset" onclick={removeCurrentPreset} data-testid="preset-delete" disabled={presetBusy}><Icon name="trash" /></button>{/if}
			</div>
			{#if builtinName}<span class="small muted" role="status" data-testid="preset-builtin">Built-in presets cannot be changed. Choose another name.</span>{/if}
			{#if presetMessage}<span class="small muted" role="status">{presetMessage}</span>{/if}
			{#if presetError}<span class="error small" role="alert">{presetError}</span>{/if}
		</div>
		<footer class="row">
			<button class="btn" disabled={!count} onclick={() => { overrides = {}; onpreset?.(null); }}>Reset all</button>
			<span class="spacer"></span>
			<button class="btn primary" data-testid="drawer-done" onclick={() => dlg.close()}>Done</button>
		</footer>
	</div>
</dialog>

<style>
	dialog { margin: 0 0 0 auto; height: 100vh; max-height: 100vh; width: min(620px, 100vw); max-width: 100vw; padding: 0; border: 0; border-left: 1px solid var(--line); background: var(--bg-card); color: var(--text); box-shadow: var(--shadow); }
	dialog::backdrop { background: rgb(0 0 0 / 0.4); }
	.drawer { display: flex; flex-direction: column; height: 100%; }
	header, footer { padding: 14px 18px; }
	.preset-box { padding: 10px 18px; border-top: 1px solid var(--line); display: grid; gap: 6px; }
	footer { border-top: 1px solid var(--line); }
	.tabs { display: flex; gap: 4px; padding: 0 18px; border-bottom: 1px solid var(--line); }
	.tabs button { background: none; border: 0; border-bottom: 2px solid transparent; padding: 8px 12px; cursor: pointer; color: var(--muted); }
	.tabs button.on { color: var(--text); border-color: var(--accent); }
	.errs { margin: 0; padding: 8px 18px 8px 34px; background: var(--bg-sunk); }
	.search { display: flex; align-items: center; gap: 8px; padding: 10px 18px; color: var(--muted); }
	.body { flex: 1; overflow-y: auto; padding: 0 18px 14px; display: flex; flex-direction: column; gap: 8px; }
	.group { border: 1px solid var(--line); border-radius: 10px; padding: 0 12px; }
	summary { cursor: pointer; padding: 9px 0; font-weight: 600; }
	.f { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 4px 12px; padding: 8px 0; border-top: 1px solid var(--line); align-items: start; }
	.f.changed { border-left: 3px solid var(--accent); padding-left: 8px; margin-left: -11px; }
	.f label { display: grid; gap: 2px; word-break: break-word; }
	.help { display: -webkit-box; -webkit-line-clamp: 3; line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
	.ctl { display: flex; gap: 4px; align-items: center; }
	.yaml { padding-top: 12px; }
	.yaml textarea { flex: 1; min-height: 280px; font-family: var(--mono); font-size: 12.5px; tab-size: 2; white-space: pre; }
	@media (max-width: 560px) { .f { grid-template-columns: 1fr; } }
</style>
