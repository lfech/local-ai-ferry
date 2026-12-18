<script lang="ts">
	import { api, type Dataset, type Id, type Models, type Plan, type Recipe, type Run } from './api';
	import { app } from './app.svelte';
	import { label } from './util';
	import AdvancedDrawer from './AdvancedDrawer.svelte';
	import Icon from './Icon.svelte';

	// A not-yet-started training step: at most five settings (model, dataset, batch and two essentials).
	let {
		index,
		projectId,
		recipe,
		models,
		datasets,
		model: initialModel = '',
		dataset: initialDataset = '',
		onstarted,
		onremove
	}: {
		index: number;
		projectId: Id;
		recipe: Recipe;
		models: Models;
		datasets: { mine: Dataset[]; other: Dataset[] };
		model?: string;
		dataset?: string;
		onstarted: (r: Run) => void;
		onremove: () => void;
	} = $props();

	// Names that MS-SWIFT and the runner use for the automatic batch values.
	const PER_DEVICE = 'per_device_train_batch_size';
	const ACCUM = 'gradient_accumulation_steps';
	const NPROC = 'NPROC_PER_NODE';

	// The props only seed the form; later edits belong to the user.
	// svelte-ignore state_referenced_locally
	let model = $state(initialModel);
	// svelte-ignore state_referenced_locally
	let dataset = $state(String(initialDataset));
	let overrides = $state<Record<string, unknown>>({});
	let plan = $state<Plan | null>(null);
	let planError = $state('');
	let busy = $state(false);
	let startError = $state('');
	let batchOpen = $state(false);
	let drawer = $state(false);

	const essentials = $derived(
		recipe.essentials
			.map((e) => (typeof e === 'string' ? { name: e, label: label(e) } : { name: e.name, label: e.label ?? label(e.name) }))
			.filter((e) => ![PER_DEVICE, ACCUM, NPROC].includes(e.name))
			.slice(0, 2)
	);
	const value = (name: string) => (name in overrides ? overrides[name] : plan?.arguments?.[name] ?? recipe.defaults[name]);
	function setEssential(name: string, raw: string) {
		if (raw === '') {
			const { [name]: _, ...rest } = overrides;
			overrides = rest;
		} else overrides = { ...overrides, [name]: typeof recipe.defaults[name] === 'number' ? Number(raw) : raw };
	}

	// Ask the backend for the resolved arguments and the automatic batch whenever an input changes.
	let seq = 0;
	$effect(() => {
		const body = { project: projectId, recipe: recipe.id, model, dataset, overrides: $state.snapshot(overrides) };
		if (!model || !dataset) {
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
	const ready = $derived(!!model && !!dataset && !!plan && !(plan.errors?.length) && !busy);

	function setBatch(key: string, raw: string) {
		const { [key]: _, ...rest } = overrides;
		overrides = raw === '' ? rest : { ...rest, [key]: Number(raw) };
	}

	async function start() {
		busy = true;
		startError = '';
		try {
			onstarted(await api.start({ project: projectId, recipe: recipe.id, model, dataset, overrides: $state.snapshot(overrides) }));
		} catch (e) {
			startError = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}

	const runnable = (m: { readable: boolean }) => m.readable;
</script>

<div class="card step" data-testid="train-step">
	<div class="row title">
		<span class="num">{index}</span>
		<div>
			<strong>{recipe.title}</strong>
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
		<label class="field"><span>Dataset</span>
			<select data-testid="step-dataset" bind:value={dataset}>
				<option value="" disabled>Choose a dataset</option>
				{#if datasets.mine.length}<optgroup label="This project">{#each datasets.mine as d}<option value={String(d.id)}>{d.name}</option>{/each}</optgroup>{/if}
				{#if datasets.other.length}<optgroup label="Other sources">{#each datasets.other as d}<option value={String(d.id)}>{d.name}</option>{/each}</optgroup>{/if}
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

	{#if problems.length}<ul class="error small" role="alert">{#each problems as p}<li>{p}</li>{/each}</ul>{/if}
	{#if startError}<div class="error small" role="alert">{startError}</div>{/if}

	<div class="row actions">
		<button class="btn" data-testid="step-advanced" onclick={() => (drawer = true)}><Icon name="gear" /> Advanced{Object.keys(overrides).length ? ` (${Object.keys(overrides).length})` : ''}</button>
		<span class="spacer"></span>
		<button class="btn primary" data-testid="step-start" disabled={!ready} onclick={start}>Start</button>
	</div>
</div>

{#if drawer}
	<AdvancedDrawer command={recipe.command} title={recipe.title} {plan} bind:overrides onclose={() => (drawer = false)} />
{/if}

<style>
	.step { display: grid; gap: 12px; border-style: dashed; }
	.title { align-items: flex-start; }
	.num { width: 24px; height: 24px; border-radius: 50%; background: var(--bg-sunk); display: grid; place-items: center; font-size: 12px; font-weight: 600; flex: none; }
	.fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px 14px; }
	.chip { text-align: left; padding: 6px 9px; border-radius: 8px; border: 1px dashed var(--accent); background: var(--bg-sunk); color: var(--text); cursor: pointer; font-size: 14px; }
	.chip:disabled { border-color: var(--line); color: var(--muted); cursor: default; }
	.batch { background: var(--bg-sunk); border-radius: 10px; padding: 10px 12px; }
	.batch p { margin: 0 0 4px; }
	.ovr { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 10px; align-items: end; margin-top: 8px; }
	ul { margin: 0; padding-left: 18px; }
</style>
