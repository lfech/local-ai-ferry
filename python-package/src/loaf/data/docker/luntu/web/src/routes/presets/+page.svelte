<script lang="ts">
	// Presets: a few plain questions generate one for every training type (guided); the expert mode edits every argument
	// with the same form as the Advanced drawer. Both save it as the account's preset or download it as a file.
	import { onMount, tick } from 'svelte';
	import {
		api, type Dataset, type GeneratedPreset, type Gpus, type ModelInfo, type Preset, type PresetAim, type PresetCheck,
		type PresetCommand, type PresetFile, type PresetInputs, type PresetKind, type Recipe, type Schema
	} from '../../lib/api';
	import { fail, Loader } from '../../lib/app.svelte';
	import { confirmAction, errorText } from '../../lib/command.svelte';
	import { downloadPresetFile, importPresetFile, readPresetFile } from '../../lib/presets.svelte';
	import DatasetOptions from '../../lib/DatasetOptions.svelte';
	import Icon from '../../lib/Icon.svelte';
	import Info from '../../lib/Info.svelte';
	import Loading from '../../lib/Loading.svelte';
	import LotsePanel from '../../lib/LotsePanel.svelte';
	import LotseLine from '../../lib/LotseLine.svelte';
	import { OFF_TEXT, backendView, choiceMarks, commandName, loadLotse, lotseOn, lotseState, methodOfArgs, noLotse, presetListed, summaryText, type LotseChoice } from '../../lib/lotse.svelte';
	import SchemaForm from '../../lib/SchemaForm.svelte';
	import Section from '../../lib/Section.svelte';
	import baked from '../../lib/baked-schema.json';

	const KINDS: { id: PresetKind; recipe: string; text: string }[] = [
		{ id: 'sft', recipe: 'sft-lora', text: 'Fine-tuning (SFT): answer like your examples' },
		{ id: 'pt', recipe: 'pt-lora', text: 'Continued pre-training: read your documents' },
		{ id: 'dpo', recipe: 'dpo-lora', text: 'Preference tuning (DPO): prefer the better answer' },
		{ id: 'orpo', recipe: 'orpo-lora', text: 'Preference tuning (ORPO)' },
		{ id: 'simpo', recipe: 'simpo-lora', text: 'Preference tuning (SimPO)' },
		{ id: 'cpo', recipe: 'cpo-lora', text: 'Preference tuning (CPO)' },
		{ id: 'kto', recipe: 'kto-lora', text: 'Preference tuning (KTO): answers marked good or bad' }
	];
	const AIMS: { id: PresetAim; text: string; note: string }[] = [
		{ id: 'quick', text: 'Quick check', note: '30 steps, short rows: does it run at all?' },
		{ id: 'balanced', text: 'Balanced', note: 'The usual choice.' },
		{ id: 'thorough', text: 'Thorough', note: 'More epochs, longer rows, larger adapters.' }
	];
	const COMMANDS: PresetCommand[] = ['pt', 'sft', 'rlhf'];
	const COMMAND_TEXT: Record<PresetCommand, string> = { pt: 'Pre-training (pt)', sft: 'Fine-tuning (sft)', rlhf: 'Preference (rlhf)' };
	const KIND_COMMAND: Record<PresetKind, PresetCommand> = { pt: 'pt', sft: 'sft', dpo: 'rlhf', orpo: 'rlhf', simpo: 'rlhf', cpo: 'rlhf', kto: 'rlhf' };
	const BAKED = baked as unknown as Record<string, Schema>;
	const empty = (): Record<PresetCommand, Record<string, unknown>> => ({ pt: {}, sft: {}, rlhf: {} });
	const filled = (all: Record<string, Record<string, unknown>>) => Object.fromEntries(Object.entries(all).filter(([, v]) => Object.keys(v).length));

	let models = $state<ModelInfo[] | null>(null);
	let datasetList = $state<Dataset[]>([]);
	let gpus = $state<Gpus | null>(null);
	let recipes = $state<Recipe[]>([]);
	let own = $state<Preset[]>([]);
	let builtins = $state<Preset[]>([]);
	const loader = new Loader(async () => {
		const [m, d, g, r, p] = await Promise.all([api.models(), api.datasets(), api.gpus().catch(() => null), api.recipes(), api.presets()]);
		models = m.models.filter((x) => x.readable);
		datasetList = d;
		gpus = g;
		recipes = r;
		own = p.filter((x) => !x.builtin);
		builtins = p.filter((x) => x.builtin);
		for (const c of COMMANDS) api.schema(c).then((found) => (schemas[c] = found)).catch(() => {});
		const best = g?.gpus.slice().sort((a, b) => b.free_mib - a.free_mib)[0];
		gpuChoice = g?.mode === 'cpu' ? 'cpu' : best ? `gpu:${best.index}` : 'typed';
	}, () => models !== null);
	const reloadOwn = async () => (own = (await api.presets()).filter((x) => !x.builtin));

	// The Lotse block of a preset (modules, settings, reference text), per training type (LTS-5). It is edited only in the
	// Expert tabs, with the same line and panel as a step, also while Lotse is off on this server (marked).
	$effect(() => void loadLotse());
	const lotseManifest = $derived(lotseState.status === 'ready' ? lotseState.manifest : null);
	const lotseText = (block: LotseChoice | null | undefined) => (lotseManifest && block ? summaryText(block, lotseManifest) : '') || (block?.backend ? 'No modules' : 'Plain MS-SWIFT');
	let lotseBlocks = $state<Record<PresetCommand, LotseChoice | null>>({ pt: null, sft: null, rlhf: null });
	let lotseOpen = $state(false);
	const lotseReferences = $derived(datasetList.filter((d) => !d.importable && !d.missing && (!d.status || d.status === 'ok')).map((d) => ({ id: String(d.id), name: d.name })));
	const referenceName = (block: LotseChoice | null) => lotseReferences.find((d) => d.id === block?.reference)?.name ?? null;

	// ---- the answers ----
	let mode = $state<'guided' | 'expert'>('guided');
	let kind = $state<PresetKind>('sft');
	let aim = $state<PresetAim>('balanced');
	let modelChoice = $state('');
	let size = $state(1.7);
	let datasetId = $state('');
	let gpuChoice = $state('typed');
	let gpuGiB = $state(8);
	const command = $derived(KIND_COMMAND[kind]);
	const formats = $derived(recipes.find((r) => r.id === KINDS.find((k) => k.id === kind)?.recipe)?.formats ?? []);
	const fitting = $derived(datasetList.filter((d) => d.status === 'ok' && !d.importable && d.format && formats.includes(d.format)));
	$effect(() => {
		if (datasetId && !fitting.some((d) => String(d.id) === datasetId)) datasetId = '';
	});
	const gpuMib = $derived.by((): number | null => {
		if (gpuChoice === 'cpu') return 0;
		if (gpuChoice === 'unknown') return null;
		if (gpuChoice.startsWith('gpu:')) return gpus?.gpus.find((g) => `gpu:${g.index}` === gpuChoice)?.free_mib ?? null;
		return Number.isFinite(gpuGiB) && gpuGiB > 0 ? Math.round(gpuGiB * 1024) : null;
	});
	const inputs = $derived<PresetInputs>({
		kind, aim, gpu_mib: gpuMib, ...(modelChoice ? { model: modelChoice } : { size }), ...(datasetId ? { dataset: datasetId } : {})
	});

	// ---- the generated preset ----
	let generated = $state<GeneratedPreset | null>(null);
	let generateError = $state('');
	let name = $state('');
	let description = $state('');
	let named = $state(false); // the name was typed, so a new answer keeps it
	let timer: ReturnType<typeof setTimeout> | undefined;
	$effect(() => {
		const body = $state.snapshot(inputs) as PresetInputs;
		if (models === null) return;
		clearTimeout(timer);
		timer = setTimeout(async () => {
			try {
				generated = await api.generatePreset(body);
				generateError = '';
				if (!named) { name = generated.name; description = generated.description; }
			} catch (e) {
				generateError = errorText(e);
			}
		}, 250);
	});

	// ---- the expert mode ----
	let values = $state(empty());
	let tab = $state<PresetCommand>('sft');
	const tabBlock = $derived(lotseBlocks[tab] ?? noLotse());
	const showTabLine = $derived(!!lotseManifest && (lotseOn(lotseManifest) || Object.keys(tabBlock.modules).length > 0));
	let checks = $state<Partial<Record<PresetCommand, PresetCheck>>>({});
	let checkErrors = $state<string[]>([]);
	let checkedFile = $state<PresetFile | null>(null);
	let checkTimer: ReturnType<typeof setTimeout> | undefined;
	let checkSeq = 0; // a newer check makes the answer of an older one stale
	let checkedFor = $state(''); // the values that `checkedFile` was checked for
	const valuesKey = $derived(JSON.stringify(filled(values)));
	const schemas = $state<Record<string, Schema | null>>({ pt: BAKED.pt ?? null, sft: BAKED.sft ?? null, rlhf: BAKED.rlhf ?? null });
	// What the expert form holds: a new preset, the copy of a built-in one, or the account's own preset of that name.
	let editing = $state<{ kind: 'own' | 'copy'; name: string } | null>(null);
	function startExpert(from?: Record<PresetCommand, Record<string, unknown>>) {
		values = from ? ($state.snapshot(from) as Record<PresetCommand, Record<string, unknown>>) : generated ? ($state.snapshot(generated.values) as Record<PresetCommand, Record<string, unknown>>) : empty();
		// A loaded preset opens at the training type of the answers, or else at the first one that it holds.
		tab = from && !Object.keys(values[command]).length ? (COMMANDS.find((c) => Object.keys(values[c]).length) ?? command) : command;
		if (!from) editing = null;
		lotseBlocks = { pt: null, sft: null, rlhf: null };
		mode = 'expert';
	}
	$effect(() => {
		if (mode !== 'expert') return;
		const commands = filled($state.snapshot(values) as Record<string, Record<string, unknown>>);
		const body = { inputs: $state.snapshot(inputs) as PresetInputs, commands, name: name.trim(), description };
		clearTimeout(checkTimer);
		if (!Object.keys(commands).length) {
			checkSeq++;
			checks = {}; checkErrors = ['Set at least one value.']; checkedFile = null;
			return;
		}
		const seq = ++checkSeq;
		const key = JSON.stringify(commands);
		checkTimer = setTimeout(async () => {
			try {
				const answer = await api.checkPreset(body);
				if (seq !== checkSeq) return;
				checks = answer.checks;
				checkErrors = answer.errors;
				checkedFile = answer.file;
				checkedFor = key;
			} catch (e) {
				if (seq !== checkSeq) return;
				checkErrors = [errorText(e)];
				checkedFile = null;
			}
		}, 300);
	});

	// ---- save, download, import ----
	let message = $state('');
	let actionError = $state('');
	let busy = $state(false);
	const file = $derived.by((): PresetFile | null => {
		// In the expert mode only a file checked for the values in the form now, never the one of the preset before.
		const chosen = mode === 'guided' ? generated?.file : checkErrors.length || checkedFor !== valuesKey ? null : checkedFile;
		if (!chosen) return null;
		// The file carries each command's Lotse block without the reference text (LTS-5); saving adds it back below.
		const blocks = mode === 'expert' ? Object.entries(lotseBlocks).filter(([c, b]) => b && Object.keys(values[c as PresetCommand]).length) : [];
		return { ...chosen, name: name.trim(), description, ...(blocks.length ? { lotse: Object.fromEntries(blocks.map(([c, b]) => [c, { modules: $state.snapshot(b!.modules) }])) } : {}) };
	});
	const exists = $derived(own.some((p) => p.name === name.trim()));
	async function save() {
		if (!file || !name.trim()) return;
		message = actionError = '';
		const run = async () => {
			busy = true;
			try {
				const answer = await importPresetFile($state.snapshot(file), { save: true });
				// The reference texts stay out of the file; they go to the saved preset per command.
				if (mode === 'expert') for (const [c, b] of Object.entries(lotseBlocks)) {
					if (b?.reference && answer.commands[c]) await api.savePreset({ command: c, name: answer.name, overrides: answer.commands[c], lotse: $state.snapshot(b) as LotseChoice });
				}
				message = `Saved "${answer.name}" for ${Object.keys(answer.commands).join(', ')}. Choose it with Preset beside Advanced in a training step.`;
				if (mode === 'expert') editing = { kind: 'own', name: answer.name };
				await reloadOwn();
			} catch (e) {
				actionError = errorText(e);
			} finally {
				busy = false;
			}
		};
		if (exists) await confirmAction({ title: `Replace your preset "${name.trim()}"?`, text: 'Its values of every training type are replaced; steps that use it keep their settings.', verb: 'Replace', danger: false, run });
		else await run();
	}
	let fileInput = $state<HTMLInputElement>();
	async function importFile(event: Event & { currentTarget: HTMLInputElement }) {
		const chosen = event.currentTarget.files?.[0];
		event.currentTarget.value = '';
		if (!chosen) return;
		message = actionError = '';
		try {
			const answer = await importPresetFile(await readPresetFile(chosen));
			named = true;
			name = answer.name;
			description = answer.description;
			startExpert({ ...empty(), ...answer.commands });
			editing = null;
			message = [`Read "${answer.name}" from the file: check it, then save it.`, ...answer.warnings].join(' ');
		} catch (e) {
			actionError = errorText(e);
		}
	}
	const savedNames = $derived([...new Set(own.map((p) => p.name))].sort());
	async function downloadSaved(saved: string) {
		try {
			downloadPresetFile(await api.presetFile(saved));
		} catch (e) {
			fail(e);
		}
	}
	// A built-in preset with Lotse modules is listed only while all of them are marked ready (LTS-5).
	const builtinNames = $derived([...new Set(builtins.filter((p) => presetListed(p, lotseManifest)).map((p) => p.name))]);
	const commandsOf = (rows: Preset[], saved: string) => rows.filter((p) => p.name === saved).map((p) => p.command);
	// Loads a preset into the expert form, every training type that it holds, and brings the form into view.
	async function edit(rows: Preset[], as: string, text: string, kind: 'own' | 'copy', from: string) {
		named = true;
		name = as;
		description = text;
		actionError = '';
		startExpert({ ...empty(), ...Object.fromEntries(rows.map((p) => [p.command, p.overrides])) });
		lotseBlocks = { pt: null, sft: null, rlhf: null, ...Object.fromEntries(rows.filter((p) => p.lotse).map((p) => [p.command, $state.snapshot(p.lotse) as LotseChoice])) };
		editing = { kind, name: from };
		message = kind === 'own' ? `Editing your preset "${from}". Save it to replace it.` : `Editing a copy of the built-in preset "${from}". Save it as your own preset.`;
		await tick();
		const form = document.querySelector<HTMLElement>('[data-testid=presets-editor]');
		form?.scrollIntoView({ block: 'start', behavior: 'smooth' });
		form?.querySelector<HTMLElement>('[role=tab][aria-selected=true]')?.focus({ preventScroll: true });
	}
	// A saved preset keeps no description (the store has no column for it), so its edit starts without one.
	const editSaved = (saved: string) => edit(own.filter((p) => p.name === saved), saved, '', 'own', saved);
	// A built-in preset is read only: its copy gets a free name and becomes the account's own preset when saved.
	function copyName(builtin: string) {
		const taken = (n: string) => own.some((p) => p.name.toLowerCase() === n.toLowerCase());
		let candidate = `${builtin} (copy)`;
		for (let i = 2; taken(candidate); i++) candidate = `${builtin} (copy ${i})`;
		return candidate;
	}
	function copyBuiltin(builtin: string) {
		const rows = builtins.filter((p) => p.name === builtin);
		return edit(rows, copyName(builtin), rows[0]?.description ?? '', 'copy', builtin);
	}
	async function deleteSaved(saved: string) {
		await confirmAction({
			title: `Delete the preset "${saved}"?`, text: 'Its values of every training type go; steps that use it keep their settings.', verb: 'Delete', danger: true,
			run: async () => { await api.deletePresetAll(saved); await reloadOwn(); }
		});
	}

	const gib = (mib: number | null | undefined) => (mib == null ? '?' : (mib / 1024).toFixed(1));
	const show = (v: unknown) => (typeof v === 'string' ? v : JSON.stringify(v));
	const recipeTitle = (id: string | undefined) => recipes.find((r) => r.id === id)?.title ?? id ?? '';
	function verdict(check: PresetCheck | undefined): { text: string; tone: string } {
		if (!check || check.estimate_mib === undefined) return { text: '', tone: '' };
		const need = `About ${gib(check.estimate_mib)} GiB at batch 1`;
		if (check.fits === true) return { text: `${need}: fits the ${gib(check.free_mib)} GiB free.`, tone: 'tone-ok' };
		if (check.fits === false) return { text: `${need}: does not fit the ${gib(check.free_mib)} GiB free.`, tone: 'error' };
		return { text: `${need}. ${check.free_mib === 0 ? 'On the CPU there is no GPU limit.' : 'Give the GPU memory for a verdict.'}`, tone: 'muted' };
	}
	const steps = (check: PresetCheck | undefined) =>
		check?.steps ? `About ${check.steps} optimizer steps of ${check.global_batch} samples.` : 'Choose a dataset to estimate the steps.';

	onMount(() => void loader.run());
</script>

<div class="page" data-testid="presets-page">
	<div>
		<div class="row"><h1>Presets</h1><Info topic="page.presets" /></div>
		<p class="muted">Good settings for a training step, from a few questions or argument by argument. A preset holds values for every training type; save it, or download it as a file to import elsewhere.</p>
	</div>
	{#if models === null}
		<Loading {loader} skeleton={{ kind: 'cards', rows: 2, lines: 3 }} />
	{:else}
		<div class="seg" role="tablist" aria-label="Mode">
			<button role="tab" aria-selected={mode === 'guided'} class:on={mode === 'guided'} data-testid="presets-guided" onclick={() => (mode = 'guided')}>Guided</button>
			<button role="tab" aria-selected={mode === 'expert'} class:on={mode === 'expert'} data-testid="presets-expert" onclick={() => (mode === 'expert' ? null : startExpert())}>Expert</button>
		</div>

		<Section title="Your situation" topic="presets.questions" testid="presets-questions">
			<div class="questions">
				<label class="field"><span>What should the model learn?</span>
					<select bind:value={kind} data-testid="presets-kind">{#each KINDS as k (k.id)}<option value={k.id}>{k.text}</option>{/each}</select>
				</label>
				<label class="field"><span>Which model?</span>
					<select bind:value={modelChoice} data-testid="presets-model">
						<option value="">A size in billions of parameters</option>
						{#each models as m (m.path)}<option value={m.path}>{m.name}</option>{/each}
					</select>
				</label>
				{#if !modelChoice}
					<label class="field"><span>Size (billions)</span><input type="number" min="0.05" max="1000" step="any" bind:value={size} data-testid="presets-size" /></label>
				{/if}
				<label class="field"><span>Your data (optional)</span>
					<select bind:value={datasetId} data-testid="presets-dataset">
						<option value="">No dataset yet</option>
						<DatasetOptions datasets={fitting} text={(d, name) => `${name}${d.rows ? ` (${d.rows} rows)` : ''}`} />
					</select>
				</label>
				<label class="field"><span>GPU</span>
					<select bind:value={gpuChoice} data-testid="presets-gpu">
						{#each gpus?.gpus ?? [] as g (g.index)}<option value="gpu:{g.index}">{g.name}: {gib(g.free_mib)} GiB free now</option>{/each}
						<option value="typed">Type the free memory</option>
						<option value="cpu">The CPU, no GPU</option>
						<option value="unknown">I do not know</option>
					</select>
				</label>
				{#if gpuChoice === 'typed'}
					<label class="field"><span>Free GPU memory (GiB)</span><input type="number" min="1" max="10000" step="any" bind:value={gpuGiB} data-testid="presets-gpu-gib" /></label>
				{/if}
			</div>
			<div class="seg aims" role="radiogroup" aria-label="Aim">
				{#each AIMS as a (a.id)}
					<button role="radio" aria-checked={aim === a.id} class:on={aim === a.id} title={a.note} data-testid="presets-aim-{a.id}" onclick={() => (aim = a.id)}>{a.text}</button>
				{/each}
			</div>
			<p class="muted small">{AIMS.find((a) => a.id === aim)?.note} The other training types get values too, without the dataset.</p>
		</Section>

		{#if generateError}<p class="error small" role="alert" data-testid="presets-generate-error">{generateError}</p>{/if}

		{#if mode === 'guided'}
			{#if generated}
				{@const check = generated.checks[command]}
				{@const fit = verdict(check)}
				<Section title="Suggested values" topic="presets.result" testid="presets-result">
					<p class="small" data-testid="presets-recipe">Choose the recipe <strong>{recipeTitle(check?.recipe)}</strong> for a step with this preset.</p>
					<p class="small {fit.tone}" data-testid="presets-memory">{fit.text}</p>
					<p class="small muted" data-testid="presets-steps">{steps(check)}</p>
					{#if generated.warnings.length}<ul class="small warn" role="status" data-testid="presets-warnings">{#each generated.warnings as w}<li>{w}</li>{/each}</ul>{/if}
					<table class="values" data-testid="presets-values">
						<thead><tr><th>Setting</th><th>Value</th><th>Why</th></tr></thead>
						<tbody>
							{#each Object.entries(generated.values[command]) as [arg, v] (arg)}
								<tr><td class="mono">{arg}</td><td class="mono">{show(v)}</td><td class="small muted">{generated.reasons[command]?.[arg] ?? ''}</td></tr>
							{/each}
						</tbody>
					</table>
					<details class="others">
						<summary class="small">The other training types</summary>
						{#each COMMANDS.filter((c) => c !== command) as c (c)}
							<p class="small"><strong>{COMMAND_TEXT[c]}</strong> · {recipeTitle(generated.checks[c]?.recipe)} · {verdict(generated.checks[c]).text}</p>
							<p class="small mono other">{Object.entries(generated.values[c]).map(([k, v]) => `${k}: ${show(v)}`).join(' · ')}</p>
						{/each}
					</details>
					<button class="btn" data-testid="presets-to-expert" onclick={() => startExpert()}><Icon name="gear" /> Change it argument by argument</button>
				</Section>
			{:else if !generateError}
				<p class="muted">Working out the values...</p>
			{/if}
		{:else}
			<Section title="Every argument" topic="presets.expert" testid="presets-editor">
				{@const fit = verdict(checks[tab])}
				{#if editing}
					<p class="small editing" role="status" data-testid="presets-editing">
						<Icon name="pencil" />
						<span>{#if editing.kind === 'own' && name.trim() === editing.name}Editing your preset <strong>{editing.name}</strong>: saving it replaces it.{:else if editing.kind === 'own'}Editing your preset <strong>{editing.name}</strong> under a new name: saving makes a new preset and keeps it.{:else}Editing a copy of the built-in preset <strong>{editing.name}</strong>: it is saved as your own preset; the built-in stays as it is.{/if}</span>
					</p>
				{/if}
				<div class="tabs" role="tablist">
					{#each COMMANDS as c (c)}
						<button role="tab" aria-selected={tab === c} class:on={tab === c} data-testid="presets-tab-{c}" onclick={() => (tab = c)}>{COMMAND_TEXT[c]} <span class="muted small">{Object.keys(values[c]).length}</span></button>
					{/each}
				</div>
				{#if showTabLine && lotseManifest}
					<LotseLine manifest={lotseManifest} choice={tabBlock} reference={referenceName(tabBlock)} testid="presets-lotse" onchange={() => (lotseOpen = true)} />
				{/if}
				<p class="small {fit.tone}" data-testid="presets-expert-memory">{fit.text}{checks[tab]?.steps ? ' ' + steps(checks[tab]) : ''}</p>
				{#if checkErrors.length}<ul class="error small" role="alert" data-testid="presets-expert-errors">{#each checkErrors as e}<li>{e}</li>{/each}</ul>{/if}
				<div class="form">
					<SchemaForm schema={schemas[tab]} bind:overrides={values[tab]} errors={checks[tab]?.errors ?? []} folded />
				</div>
				<p class="muted small">Only the values that you set go into the preset; a training type without values is left out. The generated values are a start: <button class="link" type="button" onclick={() => startExpert()}>start again from them</button>.</p>
			</Section>
		{/if}

		<Section title="Save or download" topic="presets.file" testid="presets-save">
			<div class="row wrap">
				<label class="field grow"><span>Name</span><input bind:value={name} oninput={() => (named = true)} maxlength="80" data-testid="presets-name" /></label>
				<label class="field grow"><span>Description</span><input bind:value={description} maxlength="500" data-testid="presets-description" /></label>
			</div>
			<div class="row wrap">
				<button class="btn primary" disabled={busy || !file || !name.trim()} data-testid="presets-save-button" onclick={save}>{exists ? 'Replace my preset' : 'Save as my preset'}</button>
				<button class="btn" disabled={!file || !name.trim()} data-testid="presets-download" onclick={() => file && downloadPresetFile($state.snapshot(file))}><Icon name="download" /> Download file</button>
				<span class="spacer"></span>
				<input bind:this={fileInput} type="file" accept=".json,application/json" hidden onchange={importFile} data-testid="presets-file-input" />
				<button class="btn" data-testid="presets-import" onclick={() => fileInput?.click()}><Icon name="folder" /> Import file</button>
			</div>
			{#if message}<p class="small muted" role="status" data-testid="presets-message">{message}</p>{/if}
			{#if actionError}<p class="error small" role="alert" data-testid="presets-error">{actionError}</p>{/if}
		</Section>

		<Section title="My presets" count={savedNames.length} topic="presets.saved" testid="presets-saved">
			{#if !savedNames.length}<p class="muted small">None yet. Saved presets appear here and in the Preset selector of every training step.</p>{/if}
			{#each savedNames as saved (saved)}
				<div class="row saved" data-testid="presets-saved-row">
					<span class="grow">{saved} <span class="muted small">{commandsOf(own, saved).join(', ')}</span></span>
					<button class="btn" data-testid="presets-saved-edit" aria-label="Edit {saved}" onclick={() => editSaved(saved)}><Icon name="pencil" /> Edit</button>
					<button class="btn ghost icon-btn" title="Download as a preset file" aria-label="Download {saved}" onclick={() => downloadSaved(saved)}><Icon name="download" /></button>
					<button class="btn ghost icon-btn danger" title="Delete preset" aria-label="Delete {saved}" onclick={() => deleteSaved(saved)}><Icon name="trash" /></button>
				</div>
				{#if lotseManifest}{@render lotseRows(own.filter((p) => p.name === saved))}{/if}
			{/each}
		</Section>

		<Section title="Built-in presets" count={builtinNames.length} topic="presets.builtin" testid="presets-builtin">
			<p class="muted small">They come with Luntu and cannot be changed. Edit a copy to start your own preset from one.</p>
			{#each builtinNames as builtin (builtin)}
				{@const first = builtins.find((p) => p.name === builtin)}
				<div class="row saved" data-testid="presets-builtin-row">
					<span class="grow">{builtin} <span class="muted small">{commandsOf(builtins, builtin).join(', ')}</span>
						{#if first?.description}<span class="muted small desc">{first.description}</span>{/if}
						</span>
					<button class="btn" data-testid="presets-builtin-copy" aria-label="Edit a copy of {builtin}" onclick={() => copyBuiltin(builtin)}><Icon name="copy" /> Edit a copy</button>
				</div>
				{#if lotseManifest}{@render lotseRows(builtins.filter((p) => p.name === builtin))}{/if}
			{/each}
		</Section>
	{/if}
</div>

{#snippet lotseRows(rows: Preset[])}
	{#each rows.filter((p) => p.lotse) as p (p.command)}
		{@const marks = choiceMarks(p.lotse!, lotseManifest!)}
		<div class="row lotse small" data-testid="presets-lotse-row">
			<span class="muted">Lotse · {commandName(p.command)}:</span><span class="grow">{lotseText(p.lotse)}</span>
			{#if p.lotse!.backend}
				{@const b = backendView(p.lotse!.backend, lotseManifest)}
				<span class="pill" class:off={b.state !== 'ready'} data-testid="presets-lotse-backend" data-backend={b.id} title={b.reason}>{b.title}{b.state === 'ready' ? '' : ': not available'}</span>
			{/if}
			{#if marks.experimental}<span class="pill exp">experimental</span>{/if}
			{#if marks.plugin}<span class="pill plugin">Admin plugin</span>{/if}
			{#if !lotseOn(lotseManifest)}<span class="pill off" title={OFF_TEXT}>off on this server</span>{/if}
		</div>
	{/each}
{/snippet}

{#if lotseOpen && lotseManifest}
	<LotsePanel manifest={lotseManifest} choice={tabBlock} command={tab} method={methodOfArgs(values[tab])}
		title="preset {name.trim() || 'without a name'} · {commandName(tab)}" references={lotseReferences} models={(models ?? []).map((m) => m.path)}
		onapply={(next) => (lotseBlocks[tab] = next)} onclose={() => (lotseOpen = false)} />
{/if}

<style>
	p { margin: 0; }
	.lotse { padding: 0 0 6px 12px; gap: 8px; }
	.pill.off, .pill.exp { color: var(--warn); }
	.pill.plugin { color: var(--accent); }
	.questions { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px 14px; }
	.aims { margin-top: 10px; }
	.warn { margin: 0; padding-left: 18px; color: var(--warn); }
	.values { width: 100%; border-collapse: collapse; }
	.values th, .values td { text-align: left; padding: 5px 8px; border-top: 1px solid var(--line); vertical-align: top; }
	.values td:first-child, .values td:nth-child(2) { white-space: nowrap; }
	.others { margin: 4px 0; }
	.other { word-break: break-word; color: var(--muted); }
	.tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--line); flex-wrap: wrap; }
	.tabs button { background: none; border: 0; border-bottom: 2px solid transparent; padding: 8px 12px; cursor: pointer; color: var(--muted); }
	.tabs button.on { color: var(--text); border-color: var(--accent); }
	.form { display: flex; flex-direction: column; max-height: 60vh; border: 1px solid var(--line); border-radius: 10px; }
	.saved { border-top: 1px solid var(--line); padding: 6px 0; }
	.saved .grow { min-width: 0; }
	.desc { display: block; }
	.editing { display: flex; gap: 6px; align-items: center; padding-top: 8px; }
	@media (max-width: 700px) { .values td:nth-child(3) { display: none; } }
</style>
