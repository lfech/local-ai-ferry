<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Plan, type Schema } from './api';
	import { parseYaml, same, toYaml } from './util';
	import { confirmAction, errorText } from './command.svelte';
	import { helping } from './help.svelte';
	import Icon from './Icon.svelte';
	import { deletePreset, importPresetFile, loadPresets, presetState, readPresetFile, savePreset } from './presets.svelte';
	import SchemaForm from './SchemaForm.svelte';
	import { backendTakes, backendTitle, lotseState, type LotseChoice } from './lotse.svelte';
	import Skeleton from './Skeleton.svelte';
	import baked from './baked-schema.json';

	let {
		command,
		title,
		plan,
		loading = false,
		overrides = $bindable(),
		selectedPreset = '',
		lotse,
		onpreset,
		onclose
	}: {
		command: string;
		title: string;
		plan: Plan | null;
		loading?: boolean; // the first plan of the step is on its way
		overrides: Record<string, unknown>;
		selectedPreset?: string;
		lotse?: LotseChoice; // saved with a preset when Lotse is there; its backend marks the arguments that it does not take
		onpreset?: (name: string | null) => void;
		onclose: () => void;
	} = $props();

	let dlg: HTMLDialogElement;
	let tab = $state<'form' | 'yaml'>('form');
	const BAKED = baked as unknown as Record<string, Schema>;
	// svelte-ignore state_referenced_locally
	let schema = $state<Schema | null>(BAKED[command] ?? null);
	let loadError = $state('');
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
			await savePreset(command, name, $state.snapshot(overrides), lotse ? $state.snapshot(lotse) : undefined);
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

	const refused = $derived(new Set(schema?.refused ?? []));
	const count = $derived(Object.keys(overrides).length);

	// ---- preset file ----
	let fileInput: HTMLInputElement;
	let imported = $state<{ file: unknown; name: string } | null>(null);
	async function importFile(event: Event & { currentTarget: HTMLInputElement }) {
		const chosen = event.currentTarget.files?.[0];
		event.currentTarget.value = '';
		if (!chosen) return;
		presetBusy = true;
		presetError = '';
		presetMessage = '';
		imported = null;
		try {
			const file = await readPresetFile(chosen);
			const answer = await importPresetFile(file, { command });
			overrides = { ...(answer.commands[command] ?? {}) };
			onpreset?.(null);
			imported = { file, name: answer.name };
			presetMessage = [`Applied the ${command} values of "${answer.name}" from the file.`, ...answer.warnings].join(' ');
		} catch (e) {
			presetError = errorText(e);
		} finally {
			presetBusy = false;
		}
	}
	async function saveImported() {
		if (!imported) return;
		presetBusy = true;
		presetError = '';
		try {
			const answer = await importPresetFile(imported.file, { save: true });
			await loadPresets(command, true);
			onpreset?.(answer.commands[command] ? answer.name : null);
			presetMessage = `Saved "${answer.name}" as your preset for ${Object.keys(answer.commands).join(', ')}.`;
			imported = null;
		} catch (e) {
			presetError = errorText(e);
		} finally {
			presetBusy = false;
		}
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
			<SchemaForm {schema} bind:overrides base={plan?.arguments ?? {}} note={loadError} backend={backendTakes(lotse, lotseState.manifest)} />
		{:else if loading && !dirty}
			<div class="body yaml"><Skeleton rows={8} label="Loading the settings of this step..." testid="drawer-yaml-loading" /></div>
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
			<div class="row wrap">
				<input bind:this={fileInput} type="file" accept=".json,application/json" hidden onchange={importFile} data-testid="preset-file-input" />
				<button class="btn" type="button" onclick={() => fileInput.click()} disabled={presetBusy} data-testid="preset-import" title="Apply the {command} values of a .loaf-preset.json file to this step"><Icon name="folder" /> Import preset file</button>
				{#if imported}<button class="btn" type="button" onclick={saveImported} disabled={presetBusy} data-testid="preset-import-save">Save "{imported.name}" as my preset</button>{/if}
			</div>
			{#if lotse && (Object.keys(lotse.modules).length || lotse.backend)}
				{@const count = Object.keys(lotse.modules).length}
				<span class="small muted" data-testid="preset-lotse-note">The preset also keeps {[lotse.backend ? `the step's backend ${backendTitle(lotse.backend, lotseState.manifest)}` : '', count ? `the step's ${count} Lotse module${count === 1 ? '' : 's'} with their settings and reference text` : ''].filter(Boolean).join(' and ')}.</span>
			{/if}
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
	.body { flex: 1; overflow-y: auto; padding: 0 18px 14px; display: flex; flex-direction: column; gap: 8px; }
	.yaml { padding-top: 12px; }
	.yaml textarea { flex: 1; min-height: 280px; font-family: var(--mono); font-size: 12.5px; tab-size: 2; white-space: pre; }
</style>
