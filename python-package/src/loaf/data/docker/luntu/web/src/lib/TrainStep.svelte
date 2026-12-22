<script lang="ts">
	import { api, type Dataset, type Id, type Models, type Plan, type Recipe, type Run } from './api';
	import { app } from './app.svelte';
	import { label } from './util';
	import AdvancedDrawer from './AdvancedDrawer.svelte';
	import Icon from './Icon.svelte';
	import Offer from './Offer.svelte';
	import { loadPresets, presetState } from './presets.svelte';

	// A not-yet-started training step: at most five settings (model, datasets, evaluation, one essential and the batch).
	let {
		index,
		projectId,
		recipe,
		models,
		datasets,
		model: initialModel = '',
		selected: initialSelected = [],
		onstarted,
		onremove,
		onretype,
		ongrab,
		onnudge
	}: {
		index: number;
		projectId: Id;
		recipe: Recipe;
		models: Models;
		datasets: { mine: Dataset[]; other: Dataset[] };
		model?: string;
		selected?: string[];
		onstarted: (r: Run) => void;
		onremove: () => void;
		onretype: () => void;
		ongrab?: (event: PointerEvent) => void;
		onnudge?: (event: KeyboardEvent) => void;
	} = $props();

	// Names that MS-SWIFT and the runner use for the automatic batch values.
	const PER_DEVICE = 'per_device_train_batch_size';
	const ACCUM = 'gradient_accumulation_steps';
	const NPROC = 'NPROC_PER_NODE';

	// The props only seed the form; later edits belong to the user.
	// svelte-ignore state_referenced_locally
	let model = $state(initialModel);
	// svelte-ignore state_referenced_locally
	let chosen = $state<string[]>(initialSelected.map(String)); // ids of the training datasets, in the order added
	let overrides = $state<Record<string, unknown>>({});
	let valDataset = $state(''); // id of the validation dataset; the backend resolves it
	let plan = $state<Plan | null>(null);
	let planError = $state('');
	let busy = $state(false);
	let startError = $state('');
	let batchOpen = $state(false);
	let drawer = $state(false);
	let selectedPreset = $state('');
	const currentPresets = $derived(presetState.byCommand[recipe.command] ?? []);

	const essentials = $derived(
		recipe.essentials
			.map((e) => (typeof e === 'string' ? { name: e, label: label(e) } : { name: e.name, label: e.label ?? label(e.name) }))
			.filter((e) => ![PER_DEVICE, ACCUM, NPROC].includes(e.name))
			.slice(0, 1)
	);
	const value = (name: string) => (name in overrides ? overrides[name] : plan?.arguments?.[name] ?? recipe.defaults[name]);
	$effect(() => {
		void loadPresets(recipe.command).catch(() => {});
	});
	$effect(() => {
		if (selectedPreset && !currentPresets.some((p) => p.name === selectedPreset)) selectedPreset = '';
	});
	function choosePreset(name: string) {
		selectedPreset = name;
		if (!name) {
			overrides = {};
			return;
		}
		const preset = currentPresets.find((p) => p.name === name);
		if (preset) overrides = structuredClone(preset.overrides);
	}
	function setEssential(name: string, raw: string) {
		if (raw === '') {
			const { [name]: _, ...rest } = overrides;
			overrides = rest;
		} else overrides = { ...overrides, [name]: typeof recipe.defaults[name] === 'number' ? Number(raw) : raw };
	}

	// Evaluation (RUI-7): a share of the dataset split off, no evaluation, or a validation dataset of its own.
	// Every other split ratio is one click away in Advanced.
	const SPLIT = 'split_dataset_ratio';
	const ratios = $derived([...new Set([Number(recipe.defaults[SPLIT] ?? 0.05), 0.05, 0.1, 0.2])].filter((r) => r > 0).sort((a, b) => a - b));
	const all = $derived([...datasets.mine, ...datasets.other]);
	const nameOf = (id: string) => all.find((d) => String(d.id) === id)?.name ?? id;
	// MS-SWIFT reads every chosen dataset with the recipe's command, so only matching formats can be added.
	const FORMATS: Record<string, string[]> = { sft: ['messages', 'query-response'], pt: ['text', 'messages'], rlhf: ['preference'] };
	const allowedFormats = $derived(recipe.formats ?? FORMATS[recipe.command] ?? []);
	const fits = (d: Dataset) => !d.format || allowedFormats.includes(d.format);
	const usable = (d: Dataset) => d.status !== 'invalid' && d.status !== 'missing' && fits(d);
	// Changing the training type keeps the form but drops overrides and datasets that no longer fit the command.
	let lastRecipe: string | undefined;
	$effect(() => {
		const id = recipe.id;
		if (lastRecipe === id) return;
		const first = lastRecipe === undefined;
		lastRecipe = id;
		if (first) return;
		overrides = {};
		selectedPreset = '';
		valDataset = '';
		chosen = chosen.filter((item) => {
			const d = all.find((x) => String(x.id) === item);
			return !!d && (!d.format || allowedFormats.includes(d.format));
		});
	});
	const validation = $derived(all.filter((d) => !d.importable && !chosen.includes(String(d.id)) && d.status !== 'invalid' && d.status !== 'missing'));
	function addDataset(ev: Event & { currentTarget: HTMLSelectElement }) {
		const id = ev.currentTarget.value;
		ev.currentTarget.value = '';
		if (!id || chosen.includes(id)) return;
		chosen = [...chosen, id];
		if (valDataset === id) setEvaluation(`split:${Number(recipe.defaults[SPLIT] ?? 0.05)}`);
	}
	const evalChoice = $derived.by(() => {
		if (valDataset) return 'val:' + valDataset;
		const r = Number(value(SPLIT) ?? 0);
		return r > 0 ? `split:${r}` : 'none';
	});
	function setEvaluation(choice: string) {
		const { [SPLIT]: _, ...rest } = overrides;
		valDataset = choice.startsWith('val:') ? choice.slice(4) : '';
		if (choice === 'none') overrides = { ...rest, [SPLIT]: 0 };
		else if (choice.startsWith('split:')) {
			const r = Number(choice.slice(6));
			overrides = r === Number(recipe.defaults[SPLIT]) ? rest : { ...rest, [SPLIT]: r };
		} else overrides = rest;
	}

	// Ask the backend for the resolved arguments and the automatic batch whenever an input changes.
	let seq = 0;
	$effect(() => {
		const body = { project: projectId, recipe: recipe.id, model, datasets: [...chosen], overrides: $state.snapshot(overrides), ...(valDataset ? { val_dataset: valDataset } : {}) };
		if (!model || !chosen.length) {
			plan = null;
			return;
		}
		const mine = ++seq;
		const t = setTimeout(async () => {
			try {
				const p = await api.plan(body);
				if (mine === seq) (plan = p), (planError = '');
			} catch (e) {
				if (mine === seq) (plan = null), (planError = e instanceof Error ? e.message : String(e));
			}
		}, 250);
		return () => clearTimeout(t);
	});

	const ab = $derived(plan?.autobatch);
	const manual = $derived([PER_DEVICE, ACCUM, NPROC].some((k) => k in overrides));
	const unit = $derived(app.gpus?.mode === 'cpu' ? 'CPU' : ab && ab.nproc === 1 ? '1 GPU' : `${ab?.nproc} GPUs`);
	const batchText = $derived(ab ? `${manual ? 'manual' : 'auto'}: ${ab.per_device_batch} × ${ab.grad_accum} on ${unit}` : 'auto');
	const problems = $derived([...(plan?.errors ?? []), ...(planError ? [planError] : [])]);
	const ready = $derived(!!model && chosen.length > 0 && !!plan && !(plan.errors?.length) && !busy);

	function setBatch(key: string, raw: string) {
		const { [key]: _, ...rest } = overrides;
		overrides = raw === '' ? rest : { ...rest, [key]: Number(raw) };
	}

	async function start() {
		busy = true;
		startError = '';
		try {
			onstarted(await api.start({ project: projectId, recipe: recipe.id, model, datasets: [...chosen], overrides: $state.snapshot(overrides), ...(valDataset ? { val_dataset: valDataset } : {}) }));
		} catch (e) {
			startError = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}

	const runnable = (m: { readable: boolean }) => m.readable;
</script>

<div class="card step" role="group" aria-label="Training step {index}" data-testid="train-step">
	<div class="row title">
		<button class="drag" type="button" aria-label="Move step" title="Drag to reorder, or use the arrow keys"
			data-testid="step-drag" onpointerdown={ongrab} onkeydown={onnudge}><Icon name="grip" /></button>
		<span class="num">{index}</span>
		<div>
			<button class="title-btn" type="button" title="Change training type" aria-label="Change training type {recipe.title}"
				data-testid="step-retype" onclick={onretype}><strong>{recipe.title}</strong></button>
			{#if recipe.description}<div class="muted small">{recipe.description}</div>{/if}
		</div>
		<span class="spacer"></span>
		<button class="btn ghost" aria-label="Remove this step" onclick={onremove}><Icon name="close" /></button>
	</div>

	<div class="fields">
		<label class="field"><span>Base model</span>
			<select data-testid="step-model" bind:value={model}>
				<option value="" disabled>Choose a model</option>
				{#if models.models.some(runnable)}
					<optgroup label="Research models">
						{#each models.models.filter(runnable) as m}<option value={m.path}>{m.name}</option>{/each}
					</optgroup>
				{/if}
				{#if models.checkpoints.length}
					<optgroup label="Checkpoints (continue training)">
						{#each models.checkpoints as c}<option value={c.path}>{c.path.split('/').slice(-2).join('/')}{c.step ? ` step ${c.step}` : ''}</option>{/each}
					</optgroup>
				{/if}
			</select>
		</label>
		<div class="ds" data-testid="step-datasets" role="group" aria-label="Datasets"><span>Datasets</span>
			{#if chosen.length}
				<div class="tags">
					{#each chosen as id (id)}
						<span class="tag" data-testid="dataset-chip">{nameOf(id)}<button type="button" aria-label="Remove dataset {nameOf(id)}" onclick={() => (chosen = chosen.filter((x) => x !== id))}><Icon name="close" size={12} /></button></span>
					{/each}
				</div>
			{/if}
			<select data-testid="step-dataset" aria-label={chosen.length ? 'Add a dataset' : 'Choose a dataset'} value="" onchange={addDataset}>
				<option value="" disabled>{chosen.length ? '+ Add dataset' : 'Choose a dataset'}</option>
				{#if datasets.mine.length}<optgroup label="This training">{#each datasets.mine.filter((d) => !chosen.includes(String(d.id))) as d}<option value={String(d.id)} disabled={!usable(d)}>{d.name}{d.status && d.status !== 'ok' ? ` (${d.status})` : !fits(d) ? ` (${d.format})` : ''}</option>{/each}</optgroup>{/if}
				{#if datasets.other.length}<optgroup label="Other datasets">{#each datasets.other.filter((d) => !chosen.includes(String(d.id))) as d}<option value={String(d.id)} disabled={!usable(d)}>{d.name}{d.status && d.status !== 'ok' ? ` (${d.status})` : !fits(d) ? ` (${d.format})` : ''}</option>{/each}</optgroup>{/if}
			</select>
		</div>
		<label class="field"><span>Evaluation</span>
			<select data-testid="step-eval" value={evalChoice} onchange={(ev) => setEvaluation(ev.currentTarget.value)}>
				{#each ratios as r}<option value="split:{r}">Hold out {Math.round(r * 100)} % of the data</option>{/each}
				<option value="none">No evaluation</option>
				{#if validation.length}<optgroup label="Validation dataset">{#each validation as d}<option value="val:{d.id}">{d.name}</option>{/each}</optgroup>{/if}
				{#if !valDataset && !ratios.some((r) => `split:${r}` === evalChoice) && evalChoice !== 'none'}<option value={evalChoice}>Custom ({evalChoice.slice(6)})</option>{/if}
			</select>
		</label>
		{#each essentials as e (e.name)}
			<label class="field"><span>{e.label}</span>
				<input value={value(e.name) ?? ''} type={typeof recipe.defaults[e.name] === 'number' ? 'number' : 'text'} step="any"
					onchange={(ev) => setEssential(e.name, ev.currentTarget.value)} />
			</label>
		{/each}
		<div class="field"><span>Batch</span>
			<button class="chip" aria-expanded={batchOpen} title={ab?.reason ?? 'Chosen from the free GPU memory once model and dataset are set'} onclick={() => (batchOpen = !batchOpen)} disabled={!ab}>
				{batchText}
			</button>
		</div>
	</div>

	{#if batchOpen && ab}
		<div class="batch">
			<p class="small">{ab.reason ?? 'No reason given.'}</p>
			<p class="muted small">
				Global batch {ab.global_batch ?? ab.nproc * ab.per_device_batch * ab.grad_accum}{#if ab.estimate_mib}, estimated {Math.round(ab.estimate_mib / 102.4) / 10} GiB per GPU{/if}.
			</p>
			<div class="ovr">
				<label class="field"><span>GPUs</span><input type="number" min="1" placeholder={String(ab.nproc)} value={overrides[NPROC] ?? ''} onchange={(e) => setBatch(NPROC, e.currentTarget.value)} /></label>
				<label class="field"><span>Batch per GPU</span><input type="number" min="1" placeholder={String(ab.per_device_batch)} value={overrides[PER_DEVICE] ?? ''} onchange={(e) => setBatch(PER_DEVICE, e.currentTarget.value)} /></label>
				<label class="field"><span>Accumulation</span><input type="number" min="1" placeholder={String(ab.grad_accum)} value={overrides[ACCUM] ?? ''} onchange={(e) => setBatch(ACCUM, e.currentTarget.value)} /></label>
				<button class="btn" disabled={!manual} onclick={() => (overrides = Object.fromEntries(Object.entries(overrides).filter(([k]) => ![PER_DEVICE, ACCUM, NPROC].includes(k))))}>Back to auto</button>
			</div>
		</div>
	{/if}

	{#if problems.length}<ul class="error small" role="alert">{#each problems as p}<li>{p}</li>{/each}</ul><Offer text={problems.join('\n')} />{/if}
	{#if startError}<div class="error small" role="alert">{startError}</div><Offer text={startError} onchanged={() => (startError = '')} />{/if}

	<div class="row actions">
		<button class="btn" data-testid="step-advanced" onclick={() => (drawer = true)}><Icon name="gear" /> Advanced{Object.keys(overrides).length ? ` (${Object.keys(overrides).length})` : ''}</button>
		<span class="muted small">or</span>
		<select class="preset-select" aria-label="Preset" data-testid="step-preset" value={selectedPreset}
			disabled={!currentPresets.length && !selectedPreset} title={currentPresets.length ? 'Apply a saved advanced preset' : 'Save an advanced preset first'}
			onchange={(e) => choosePreset(e.currentTarget.value)}>
			<option value="">Preset</option>
			{#each currentPresets as p (p.name)}<option value={p.name}>{p.name}</option>{/each}
		</select>
		<span class="spacer"></span>
		<button class="btn primary" data-testid="step-start" disabled={!ready} onclick={start}>Start</button>
	</div>
</div>

{#if drawer}
	<AdvancedDrawer command={recipe.command} title={recipe.title} {plan} bind:overrides {selectedPreset} onpreset={(name) => (selectedPreset = name ?? '')} onclose={() => (drawer = false)} />
{/if}

<style>
	.step { display: grid; gap: 12px; border-style: dashed; }
	.title { align-items: flex-start; }
	.drag { cursor: grab; touch-action: none; color: var(--muted); display: grid; place-items: center; flex: none; padding: 4px 2px; border: 0; background: none; }
	.preset-select { max-width: 180px; }
	.actions { flex-wrap: wrap; }
	.title-btn { border: 0; background: none; color: inherit; padding: 0; cursor: pointer; text-align: left; font: inherit; }
	.title-btn:hover strong, .title-btn:focus-visible strong { text-decoration: underline; }
	.num { width: 24px; height: 24px; border-radius: 50%; background: var(--bg-sunk); display: grid; place-items: center; font-size: 12px; font-weight: 600; flex: none; }
	.fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px 14px; align-items: start; }
	.fields > .field { display: grid; gap: 4px; font-size: 12px; color: var(--muted); align-content: start; }
	.fields > .field > .chip { color: var(--text); font-size: 14px; }
	.chip { text-align: left; padding: 6px 9px; border-radius: 8px; border: 1px dashed var(--accent); background: var(--bg-sunk); color: var(--text); cursor: pointer; font-size: 14px; }
	.chip:disabled { border-color: var(--line); color: var(--muted); cursor: default; }
	.ds { display: grid; gap: 4px; font-size: 12px; color: var(--muted); align-content: start; }
	.ds > select { color: var(--text); font-size: 14px; }
	.tags { display: flex; flex-wrap: wrap; gap: 6px; }
	.tag { display: inline-flex; align-items: center; gap: 4px; padding: 2px 4px 2px 9px; border-radius: 999px; background: var(--bg-sunk); border: 1px solid var(--line); font-size: 13px; }
	.tag button { border: 0; background: none; color: var(--muted); cursor: pointer; font-size: 16px; line-height: 1; padding: 0 5px; border-radius: 50%; }
	.tag button:hover, .tag button:focus-visible { color: var(--text); }
	.batch { background: var(--bg-sunk); border-radius: 10px; padding: 10px 12px; }
	.batch p { margin: 0 0 4px; }
	.ovr { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 10px; align-items: end; margin-top: 8px; }
	ul { margin: 0; padding-left: 18px; }
</style>
