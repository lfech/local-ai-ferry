<script lang="ts">
	import { api, type Dataset, type Models, type Plan, type PlanBody, type Recipe } from './api';
	import { app, projectName } from './app.svelte';
	import { formatText, usable as fitsStep, fits as fitsFormat, type Draft } from './drafts';
	import { label, matches } from './util';
	import AdvancedDrawer from './AdvancedDrawer.svelte';
	import LotseLine from './LotseLine.svelte';
	import LotsePanel from './LotsePanel.svelte';
	import {
		applyPresetBlock, backendProblem, backendTitle, commandName, defaultBackend, fitChoice, loadLotse, lotseOn, lotseState, methodName, methodOf,
		needsLotse, noLotse, presetListed, type LotseChoice
	} from './lotse.svelte';
	import DatasetField from './DatasetField.svelte';
	import DatasetOptions from './DatasetOptions.svelte';
	import FilterField from './FilterField.svelte';
	import Icon from './Icon.svelte';
	import Info from './Info.svelte';
	import Offer from './Offer.svelte';
	import Skeleton from './Skeleton.svelte';
	import { loadPresets, presetState } from './presets.svelte';

	// A not-yet-started training step: five settings (model, datasets, evaluation, epochs and the batch) and, in a second,
	// quieter row, the other essentials of its recipe. The page keeps the draft; every edit goes through onupdate.
	let {
		index, draft, recipe, models, datasets, base, chosen, steps, body, pending = '', startError = '', busy = false, suggestedReference = null,
		onupdate, onready, onstart, onwantdata, onremove, onretype, ongrab, onnudge
	}: {
		index: number;
		draft: Draft;
		recipe: Recipe;
		models: Models;
		datasets: { mine: Dataset[]; other: Dataset[] };
		base: string; // the chosen base: a model path, or the result of another step
		chosen: string[]; // ids of the training datasets, in the order added
		steps: { value: string; label: string }[]; // earlier steps whose result can be the base
		body: PlanBody | null; // what the plan is asked for; null until a model and a dataset are chosen
		pending?: string; // the planned step that has to be started first
		startError?: string;
		busy?: boolean;
		suggestedReference?: string | null; // the Lotse reference text (dataset id) of the nearest earlier step
		onupdate: (change: Partial<Draft>) => void;
		onready: (ready: boolean) => void;
		onstart: () => void;
		onwantdata: () => void;
		onremove: () => void;
		onretype: () => void;
		ongrab?: (event: PointerEvent) => void;
		onnudge?: (event: KeyboardEvent) => void;
	} = $props();

	// Names that MS-SWIFT and the runner use for the automatic batch values.
	const PER_DEVICE = 'per_device_train_batch_size';
	const ACCUM = 'gradient_accumulation_steps';
	const NPROC = 'NPROC_PER_NODE';

	const overrides = $derived(draft.overrides);
	const setOverrides = (next: Record<string, unknown>) => onupdate({ overrides: next });
	const valDataset = $derived(draft.val);
	const selectedPreset = $derived(draft.preset);
	let plan = $state<Plan | null>(null);
	let planError = $state('');
	let batchOpen = $state(false);
	let drawer = $state(false);
	// A built-in preset with Lotse modules is listed only while all of them are marked ready (LTS-5).
	const currentPresets = $derived((presetState.byCommand[recipe.command] ?? []).filter((p) => presetListed(p, lotseState.manifest)));

	const essentials = $derived(
		recipe.essentials
			.map((e) => (typeof e === 'string' ? { name: e, label: label(e) } : { name: e.name, label: e.label ?? label(e.name) }))
			.filter((e) => ![PER_DEVICE, ACCUM, NPROC].includes(e.name))
			.slice(0, 5)
	);
	const value = (name: string) => (name in overrides ? overrides[name] : plan?.arguments?.[name] ?? recipe.defaults[name]);
	$effect(() => {
		void loadPresets(recipe.command).catch(() => {});
	});
	const presetGroups = $derived([
		{ label: 'Built in', presets: currentPresets.filter((p) => p.builtin) },
		{ label: 'My presets', presets: currentPresets.filter((p) => !p.builtin) }
	].filter((g) => g.presets.length));
	const presetHelp = $derived(currentPresets.find((p) => p.name === selectedPreset)?.description ?? '');
	function choosePreset(name: string) {
		const preset = currentPresets.find((p) => p.name === name);
		const old = currentPresets.find((p) => p.name === selectedPreset);
		// A built-in preset adds one technique to the step; a preset of your own replaces every setting.
		// A preset with a Lotse block sets the step's modules (those that do not fit are then taken out with a notice);
		// one without leaves them as they are.
		const lotse = preset?.lotse && lotseState.manifest
			? { lotse: applyPresetBlock($state.snapshot(choice) as LotseChoice, $state.snapshot(preset.lotse) as LotseChoice, !!preset.builtin, lotseState.manifest) } : {};
		if (preset ? preset.builtin : old?.builtin) {
			const kept = Object.entries(overrides).filter(([k]) => !old?.builtin || !(k in old.overrides));
			return onupdate({ preset: preset ? name : '', overrides: { ...Object.fromEntries(kept), ...($state.snapshot(preset?.overrides ?? {}) as Record<string, unknown>) }, ...lotse });
		}
		onupdate({ preset: preset ? name : '', overrides: preset ? $state.snapshot(preset.overrides) as Record<string, unknown> : {}, ...lotse });
	}
	function setEssential(name: string, raw: string) {
		const { [name]: _, ...rest } = overrides;
		if (raw.trim() === '') return setOverrides(rest);
		const number = typeof recipe.defaults[name] === 'number' || (recipe.defaults[name] === undefined && !isNaN(Number(raw)));
		setOverrides({ ...rest, [name]: number ? Number(raw) : raw });
	}

	// Evaluation (RUI-7): a share of the dataset split off, no evaluation, or a validation dataset of its own.
	// Every other split ratio is one click away in Advanced.
	const SPLIT = 'split_dataset_ratio';
	const ratios = $derived([...new Set([Number(recipe.defaults[SPLIT] ?? 0.05), 0.05, 0.1, 0.2])].filter((r) => r > 0).sort((a, b) => a - b));
	const all = $derived([...datasets.mine, ...datasets.other]);
	const fits = (d: Dataset) => fitsFormat(recipe, d);
	const usable = (d: Dataset) => fitsStep(recipe, d);
	const noData = $derived(!chosen.length && !all.some(usable));
	const validation = $derived(all.filter((d) => !d.importable && !chosen.includes(String(d.id)) && d.status !== 'invalid' && d.status !== 'missing'));
	const chooseData = (ids: string[]) => onupdate({ datasets: ids, ...(ids.includes(valDataset) ? { val: '' } : {}) });
	const unfit = (d: Dataset) => (d.status && d.status !== 'ok' ? d.status : !fits(d) ? `format ${d.format}` : !usable(d) ? 'not usable' : '');
	const evalChoice = $derived.by(() => {
		if (valDataset) return 'val:' + valDataset;
		const r = Number(value(SPLIT) ?? 0);
		return r > 0 ? `split:${r}` : 'none';
	});
	function setEvaluation(choice: string) {
		const { [SPLIT]: _, ...rest } = overrides;
		const val = choice.startsWith('val:') ? choice.slice(4) : '';
		if (choice === 'none') {
			const { [STOP]: _stop, ...others } = rest; // nothing to watch without an evaluation
			return onupdate({ val, overrides: { ...others, [SPLIT]: 0 } });
		}
		const r = choice.startsWith('split:') ? Number(choice.slice(6)) : Number(recipe.defaults[SPLIT]);
		onupdate({ val, overrides: r === Number(recipe.defaults[SPLIT]) ? rest : { ...rest, [SPLIT]: r } });
	}
	const STOP = 'early_stop_interval';

	// Ask the backend for the resolved arguments and the automatic batch whenever an input changes.
	let seq = 0;
	const wanted = $derived(body ? JSON.stringify(body) : ''); // equal requests are asked once
	$effect(() => {
		const asked = wanted;
		const mine = ++seq;
		if (!asked) {
			plan = null;
			planError = '';
			return;
		}
		const t = setTimeout(async () => {
			try {
				const p = await api.plan(JSON.parse(asked));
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
	// The chat template is asked for only when nothing decides it, and stays changeable once it was chosen here.
	const TEMPLATE = 'template';
	const template = $derived(plan?.template && (plan.template.needed || TEMPLATE in overrides) ? plan.template : null);
	// The chosen backend is not available: the Lotse line names why, so the plan's same sentence is not repeated below.
	const unavailable = $derived(lotseState.status === 'ready' ? backendProblem(draft.lotse ?? noLotse(), lotseState.manifest) : '');
	const problems = $derived([...(plan?.errors ?? []).filter((e) => (!template?.needed || e !== template.reason) && (!unavailable || e !== unavailable)), ...(planError ? [planError] : [])]);
	const ready = $derived(!!body && !!plan && !plan.errors?.length && !plan.template?.needed && recipe.available !== false && !unavailable);
	$effect(() => onready(ready));
	const long = $derived(plan?.length && plan.length.over > 0 && plan.length.action !== 'split' ? plan.length : null);

	function setBatch(key: string, raw: string) {
		const { [key]: _, ...rest } = overrides;
		setOverrides(raw === '' ? rest : { ...rest, [key]: Number(raw) });
	}

	const runnable = (m: { readable: boolean }) => m.readable;

	// Lotse: the modules of the step, chosen in a panel shaped like the training loop. Only modules that fit the step's
	// command (from the recipe) and method (from its tuner settings) are kept; when the kind of step changes, the ones that
	// no longer fit are taken out and named in a notice, never dropped silently. A backend that cannot run the new kind
	// goes back to MS-SWIFT first, in the same notice; one that is only unavailable stays chosen and blocks the start.
	$effect(() => void loadLotse());
	let lotseOpen = $state(false);
	let dropped = $state<{ title: string; reason: string }[]>([]);
	let moved = $state<{ from: string; reason: string } | null>(null);
	let droppedFor = $state('');
	const manifest = $derived(lotseState.manifest);
	const method = $derived(methodOf(recipe, overrides));
	const choice = $derived<LotseChoice>(draft.lotse ?? noLotse());
	$effect(() => {
		if (!manifest) return;
		const fitted = fitChoice($state.snapshot(choice) as LotseChoice, manifest, recipe.command, method);
		if (JSON.stringify(fitted.choice) === JSON.stringify($state.snapshot(choice))) return;
		if (fitted.removed.length || fitted.moved) {
			dropped = fitted.removed.map((r) => ({ title: r.title, reason: r.reason }));
			moved = fitted.moved;
			droppedFor = `${commandName(recipe.command)} with ${methodName(method)}`;
		}
		onupdate({ lotse: fitted.choice });
	});
	// While Lotse is off on the server, only a step that already needs it (modules or another backend) shows the line.
	const showLotse = $derived(lotseState.status === 'ready' && !!manifest && (lotseOn(manifest) || needsLotse(choice, manifest)));
	const fallbackTitle = $derived(backendTitle(defaultBackend(manifest), manifest));
	function trainOnDefault() {
		const { backend: _, ...rest } = $state.snapshot(choice) as LotseChoice;
		onupdate({ lotse: rest });
	}
	// The reference text: a research dataset that the dataset picker offers, not one that this step trains or validates on.
	const references = $derived(all.filter((d) => !d.importable && !d.missing && (!d.status || d.status === 'ok')).map((d) => ({
		id: String(d.id), name: d.name, why: chosen.includes(String(d.id)) ? 'trains in this step' : valDataset === String(d.id) ? 'validates this step' : undefined
	})));
	const referenceName = $derived(references.find((d) => d.id === choice.reference && !d.why)?.name ?? null);
	function applyLotse(next: LotseChoice) {
		dropped = [];
		moved = null;
		onupdate({ lotse: next });
	}

	// What the step can start from. Checkpoints stand under their training, those of this training first; a filter narrows
	// a long selection and always keeps the chosen one.
	let findBase = $state('');
	const checkpointText = (c: { path: string; best?: boolean }) => `${c.path.split('/').slice(-2).join('/')}${c.best ? ' (best)' : ''}`;
	const bases = $derived(models.models.filter((m) => runnable(m) && (m.path === base || matches(findBase, m.name))));
	const trainings = $derived.by(() => {
		const groups = new Map<string, { name: string; own: boolean; items: typeof models.checkpoints }>();
		for (const c of models.checkpoints) {
			const name = c.project != null ? projectName(c.project) || String(c.project) : 'No training';
			if (c.path !== base && !matches(findBase, `${name} ${checkpointText(c)}`)) continue;
			const key = String(c.project ?? '');
			if (!groups.has(key)) groups.set(key, { name, own: !!body && key === String(body.project), items: [] });
			groups.get(key)!.items.push(c);
		}
		return [...groups].map(([id, g]) => ({ id, ...g })).sort((a, b) => Number(b.own) - Number(a.own) || a.name.localeCompare(b.name));
	});
</script>

{#snippet essential(name: string)}
	<input value={value(name) ?? ''} type={typeof recipe.defaults[name] === 'number' ? 'number' : 'text'} step="any" data-setting={name}
		placeholder={recipe.defaults[name] === undefined ? 'auto' : String(recipe.defaults[name])}
		onchange={(ev) => setEssential(name, ev.currentTarget.value)} />
{/snippet}

<div class="card step" role="group" aria-label="Training step {index}" data-testid="train-step" data-help="step.card">
	<div class="row title">
		<button class="drag" type="button" aria-label="Move step" title="Drag to reorder, or use the arrow keys"
			data-testid="step-drag" onpointerdown={ongrab} onkeydown={onnudge}><Icon name="grip" /></button>
		<span class="num">{index}</span>
		<div>
			<button class="title-btn" type="button" title="Change training type" aria-label="Change training type {recipe.title}"
				data-testid="step-retype" data-help="step.kind" onclick={onretype}><strong>{recipe.title}</strong></button>
			{#if recipe.description}<div class="muted small">{recipe.description}</div>{/if}
		</div>
		<span class="spacer"></span>
		<button class="btn ghost" aria-label="Remove this step" onclick={onremove}><Icon name="close" /></button>
	</div>

	<div class="fields">
		<div class="fld" data-help="step.model"><label class="field"><span>Base model</span>
			<select data-testid="step-model" value={base} onchange={(e) => onupdate({ base: e.currentTarget.value })}>
				<option value="" disabled>Choose a model</option>
				{#if steps.length}
					<optgroup label="Result of another step">
						{#each steps as s (s.value)}<option value={s.value}>{s.label}</option>{/each}
					</optgroup>
				{/if}
				{#if bases.length}
					<optgroup label="Research models">
						{#each bases as m (m.path)}<option value={m.path}>{m.name}</option>{/each}
					</optgroup>
				{/if}
				{#each trainings as t (t.id)}
					<optgroup label="Checkpoints of {t.own ? 'this training' : t.name}">
						{#each t.items as c (c.path)}<option value={c.path}>{checkpointText(c)}</option>{/each}
					</optgroup>
				{/each}
			</select>
		</label><Info corner topic="step.model" />
		<FilterField bind:value={findBase} noun="models" total={models.models.filter(runnable).length + models.checkpoints.length}
			found={bases.length + trainings.reduce((n, t) => n + t.items.length, 0)} /></div>
		<div class="ds fld" data-testid="step-datasets" role="group" aria-label="Datasets" data-help="step.datasets"><span>Datasets</span><Info corner topic="step.datasets" />
			<DatasetField title="Datasets of this step" testid="step-dataset" {chosen} reason={unfit} onchange={chooseData}
				groups={[{ name: 'This training', items: datasets.mine }, { name: 'Other datasets', items: datasets.other }]} />
			{#if noData}<div class="need" data-testid="step-needs-data">This step needs {formatText(recipe)}. No such dataset is here yet. <button class="link" type="button" onclick={onwantdata}>Add one under Data</button></div>{/if}
		</div>
		<div class="fld" data-help="step.evaluation"><label class="field"><span>Evaluation</span>
			<select data-testid="step-eval" value={evalChoice} onchange={(ev) => setEvaluation(ev.currentTarget.value)}>
				{#each ratios as r}<option value="split:{r}">Hold out {Math.round(r * 100)} % of the data</option>{/each}
				<option value="none">No evaluation</option>
				{#if validation.length}<DatasetOptions datasets={validation} prefix="val:" text={(_, name) => `Validate on ${name}`} />{/if}
				{#if !valDataset && !ratios.some((r) => `split:${r}` === evalChoice) && evalChoice !== 'none'}<option value={evalChoice}>Custom ({evalChoice.slice(6)})</option>{/if}
			</select>
		</label><Info corner topic="step.evaluation" /></div>
		{#each essentials.slice(0, 1) as e (e.name)}
			<div class="fld" data-help={e.name === 'num_train_epochs' ? 'step.epochs' : 'step.more'}><label class="field"><span>{e.label}</span>{@render essential(e.name)}</label>{#if e.name === 'num_train_epochs'}<Info corner topic="step.epochs" />{/if}</div>
		{/each}
		<div class="field fld" data-help="step.batch"><span>Batch</span><Info corner topic="step.batch" />
			<button class="chip" aria-expanded={batchOpen} title={ab?.reason ?? 'Chosen from the free GPU memory once model and dataset are set'} onclick={() => (batchOpen = !batchOpen)} disabled={!ab}>
				{batchText}
			</button>
		</div>
	</div>

	<div class="quiet" data-testid="step-more" data-help="step.more">
		{#each essentials.slice(1) as e (e.name)}
			<label class:changed={e.name in overrides}><span>{e.label}</span>{@render essential(e.name)}</label>
		{/each}
		<label class:changed={STOP in overrides} title={evalChoice === 'none' ? 'Early stopping needs an evaluation' : 'Stops when this many evaluations in a row bring no better eval loss'}><span>Stop early after</span>
			<input type="number" min="1" step="1" placeholder="off" data-testid="step-early-stop" disabled={evalChoice === 'none'} value={overrides[STOP] ?? ''}
				onchange={(ev) => setBatch(STOP, ev.currentTarget.value)} /></label>
		<Info topic="step.more" />
	</div>

	{#if showLotse && manifest}
		<LotseLine {manifest} {choice} reference={referenceName} onchange={() => (lotseOpen = true)} onplain={trainOnDefault} />
		{#if dropped.length || moved}
			<div class="notice small" role="status" data-testid="step-lotse-removed">
				<span>⚠ {#if moved}Changed for {droppedFor}: back to {fallbackTitle} ({moved.reason.replace(/\.$/, '')}){dropped.length ? '. ' : '.'}{/if}{#if dropped.length}Taken out for {droppedFor}: {#each dropped as d, i (d.title)}{i ? '; ' : ''}<strong>{d.title}</strong> ({d.reason}){/each}.{/if}</span>
				<button class="btn ghost icon-btn" type="button" aria-label="Dismiss this notice" onclick={() => ((dropped = []), (moved = null))}><Icon name="close" size={14} /></button>
			</div>
		{/if}
	{:else if lotseState.status === 'error'}
		<div class="lotse-err small" data-testid="step-lotse">
			<span class="muted">Lotse</span><span class="warn small" role="alert">The Lotse modules could not be read: {lotseState.error}</span>
			<span class="spacer"></span><button class="btn" type="button" onclick={() => loadLotse(true)}>Try again</button>
		</div>
	{/if}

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
				<button class="btn" disabled={!manual} onclick={() => setOverrides(Object.fromEntries(Object.entries(overrides).filter(([k]) => ![PER_DEVICE, ACCUM, NPROC].includes(k))))}>Back to auto</button>
			</div>
		</div>
	{/if}

	{#if template}
		<div class="template" class:needed={template.needed} data-testid="step-template-box">
			{#if template.choices.length}
				<label class="field"><span>Chat template</span>
					<select data-testid="step-template" aria-invalid={template.needed} value={String(overrides[TEMPLATE] ?? '')} onchange={(e) => setEssential(TEMPLATE, e.currentTarget.value)}>
						<option value="">{template.needed ? 'Choose a template' : 'Automatic'}</option>
						{#each template.choices as c (c)}<option value={c}>{c}</option>{/each}
					</select>
				</label>
			{/if}
			<span class="small" role="status" data-testid="step-template-reason">{template.reason}{template.needed && !template.choices.length ? ' Set it under Advanced.' : ''}</span>
		</div>
	{/if}

	{#if plan}
		<div class="facts small" data-testid="step-plan">
			{#if plan.cost?.text}<div data-testid="step-cost">{plan.cost.text}</div>{/if}
			{#if ab?.fits === false}<div class="warn" role="status">{ab.reason ?? 'This does not fit into the GPU memory.'}</div>{/if}
			{#if long}
				<div class="warn long" role="status" data-testid="step-long-rows"><span>{long.text}</span>
					{#if long.keep_all > long.max_length}<button class="btn" type="button" data-testid="step-long-fix" onclick={() => setOverrides({ ...overrides, max_length: long.keep_all })}>Set max length to {long.keep_all}</button>{/if}</div>
			{:else if plan.length?.over}<div>{plan.length.text}</div>{/if}
			{#if plan.template?.reason && !template}<div data-testid="step-template-note">{plan.template.reason}</div>{/if}
			{#if plan.lotse?.text}<div data-testid="step-lotse-plan">{plan.lotse.text}</div>{/if}
			{#if plan.reference?.text && !pending}<div data-testid="step-reference">{plan.reference.text}</div>{/if}
			{#if plan.early_stop?.text}<div>{plan.early_stop.text}</div>{/if}
			{#if plan.after}<div>Takes the {plan.after.result ?? 'result'} of {plan.after.title ?? plan.after.run}.</div>{/if}
			{#if pending}<div data-testid="step-pending">Estimated with the model that {pending} starts from. Luntu checks it again when it is queued.</div>{/if}
		</div>
	{:else if body && !planError}
		<div class="facts-wait"><Skeleton rows={2} label="Estimating this step..." testid="step-plan-loading" /></div>
	{/if}
	{#if recipe.available === false}<div class="error small" role="alert">Not available: {recipe.reason ?? 'the worker image cannot run this recipe.'}</div>{/if}
	{#if problems.length}<ul class="error small" role="alert">{#each problems as p}<li>{p}</li>{/each}</ul><Offer text={problems.join('\n')} />{/if}
	{#if startError}<div class="error small" role="alert">{startError}</div><Offer text={startError}/>{/if}

	<div class="row actions" data-help="step.advanced">
		<button class="btn" data-testid="step-advanced" onclick={() => (drawer = true)}><Icon name="gear" /> Advanced{Object.keys(overrides).length ? ` (${Object.keys(overrides).length})` : ''}</button>
		<span class="muted small">or</span>
		<select class="preset-select" aria-label="Preset" data-testid="step-preset" value={selectedPreset}
			disabled={!currentPresets.length && !selectedPreset} title={presetHelp || (currentPresets.length ? 'Apply a preset of advanced settings' : 'Save an advanced preset first')}
			onchange={(e) => choosePreset(e.currentTarget.value)}>
			<option value="">Preset</option>
			{#each presetGroups as g (g.label)}<optgroup label={g.label}>{#each g.presets as p (p.name)}<option value={p.name} title={p.description ?? ''}>{p.name}</option>{/each}</optgroup>{/each}
		</select>
		{#if presetHelp}<span class="muted small help" data-testid="step-preset-help">{presetHelp}</span>{/if}
		<span class="spacer"></span>
		{#if pending}<span class="muted small">Start {pending} first, or all steps together</span>{/if}
		<button class="btn primary" data-testid="step-start" data-help="step.start" disabled={!ready || !!pending || busy} onclick={onstart}>{busy ? 'Starting...' : base.startsWith('@run:') ? 'Queue' : 'Start'}</button>
	</div>
</div>

{#if lotseOpen && manifest}
	<LotsePanel {manifest} {choice} command={recipe.command} {method} title="step {index} · {recipe.title}" {references} suggestion={suggestedReference}
		models={models.models.filter(runnable).map((m) => m.path)} onapply={applyLotse} onclose={() => (lotseOpen = false)} />
{/if}

{#if drawer}
	<AdvancedDrawer lotse={lotseState.status === 'ready' ? choice : undefined} command={recipe.command} title={recipe.title} {plan} loading={!!body && !plan && !planError} bind:overrides={() => overrides, setOverrides} {selectedPreset} onpreset={(name) => onupdate({ preset: name ?? '' })} onclose={() => (drawer = false)} />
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
	.fields .field { display: grid; gap: 4px; font-size: 12px; color: var(--muted); align-content: start; }
	.fields .field > .chip { color: var(--text); font-size: 14px; }
	.quiet { display: flex; flex-wrap: wrap; gap: 6px 11px; font-size: 12px; color: var(--muted); }
	.quiet label { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }
	.quiet input { width: 62px; appearance: textfield; padding: 3px 6px; font-size: 12px; color: var(--text); background: transparent; }
	.quiet input::-webkit-inner-spin-button { appearance: none; margin: 0; } /* it would cover the last digit */
	.quiet input[data-setting='learning_rate'] { width: 70px; }
	.quiet input[data-testid='step-early-stop'] { width: 52px; }
	.quiet .changed span { color: var(--accent); }
	.facts { display: grid; gap: 4px; color: var(--muted); }
	.facts-wait { max-width: 420px; }
	.facts .warn { color: var(--warn); }
	.long { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; }
	.long .btn { padding: 3px 9px; color: var(--text); }
	.template { display: grid; grid-template-columns: minmax(0, 230px) minmax(0, 1fr); gap: 6px 14px; align-items: end; color: var(--muted); }
	.template.needed span { color: var(--warn); }
	@media (max-width: 560px) { .template { grid-template-columns: 1fr; } }
	.need { color: var(--warn); }
	.help { flex: 0 1 auto; max-width: 420px; }
	.chip { text-align: left; padding: 6px 9px; border-radius: 8px; border: 1px dashed var(--accent); background: var(--bg-sunk); color: var(--text); cursor: pointer; font-size: 14px; }
	.chip:disabled { border-color: var(--line); color: var(--muted); cursor: default; }
	.ds { display: grid; gap: 4px; font-size: 12px; color: var(--muted); align-content: start; }
	.batch { background: var(--bg-sunk); border-radius: 10px; padding: 10px 12px; }
	.batch p { margin: 0 0 4px; }
	.ovr { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 10px; align-items: end; margin-top: 8px; }
	ul { margin: 0; padding-left: 18px; }
	.notice { display: flex; align-items: flex-start; gap: 8px; color: var(--warn); background: var(--bg-sunk); border-radius: 8px; padding: 6px 4px 6px 10px; }
	.notice span { flex: 1; }
	.warn { color: var(--warn); }
	.lotse-err { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; border-top: 1px dashed var(--line); padding-top: 10px; }
</style>
