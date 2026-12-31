<script lang="ts">
	import type { Recipe } from './api';
	import { app } from './app.svelte';
	import { formatText } from './drafts';
	import Icon from './Icon.svelte';
	import Info from './Info.svelte';

	// The kinds of training steps: the phases in their usual order, a row per method, and a button per way to train with
	// the GPU memory that it needs. The buttons get heavier from left to right.
	let { recipes, change, drops = () => [], moves = () => '', onchoose, onclose }: {
		recipes: Recipe[];
		change: boolean; // an existing step gets another kind
		drops?: (r: Recipe) => string[]; // the Lotse modules of the changed step that this kind would take out
		moves?: (r: Recipe) => string; // 'back to MS-SWIFT' when the step's training backend cannot run this kind
		onchoose: (id: string) => void;
		onclose: () => void;
	} = $props();

	const PHASES = [
		{ command: 'pt', name: 'Continued pre-training', when: 'Optional, first', text: 'Reads your documents, to learn a subject and its language.' },
		{ command: 'sft', name: 'Fine-tuning (SFT)', when: 'The core step', text: 'Learns from examples how to answer. A chat model can start here.' },
		{ command: 'rlhf', name: 'Preference tuning', when: 'Optional, last', text: 'Learns which answers are better. Each example holds two texts and takes about twice the memory and work, so the default max length is half as long.' }
	];
	const METHODS: Record<string, string> = {
		dpo: 'Compares a better with a worse answer and stays close to the start model.',
		orpo: 'Like DPO without a reference model; it also learns the better answers.',
		simpo: 'Without a reference model; asks for a clear margin between the two answers.',
		cpo: 'SimPO without the margin; it also learns the better answers.',
		kto: 'Needs no pairs: single answers marked good or bad.'
	};
	const NAMES: Record<string, string> = { dpo: 'DPO', orpo: 'ORPO', simpo: 'SimPO', cpo: 'CPO', kto: 'KTO' };
	const WAYS = [
		{ method: 'qlora', name: 'QLoRA', text: 'adapter, 4-bit base' },
		{ method: 'lora', name: 'LoRA', text: 'adapter' },
		{ method: 'full', name: 'Full', text: 'every weight' }
	];

	const kindOf = (r: Recipe) => (r.command === 'rlhf' ? String(r.defaults.rlhf_type ?? 'dpo') : r.command);
	const phases = $derived(PHASES.map((p) => {
		const own = recipes.filter((r) => r.command === p.command);
		return { ...p, rows: [...new Set(own.map(kindOf))].map((kind) => ({ kind, recipes: own.filter((r) => kindOf(r) === kind) })) };
	}).filter((p) => p.rows.length));
	const reasons = $derived([...new Set(recipes.filter((r) => r.available === false).map((r) => r.reason ?? 'the worker image cannot run it'))]);

	const sizes = $derived((recipes.find((r) => r.memory?.length)?.memory ?? []).map(([size]) => size));
	let entry = $state('1.7');
	const size = $derived.by(() => {
		const value = Number(entry.trim().replace(',', '.').replace(/\s*b$/i, '') || NaN);
		return value > 0 && Number.isFinite(value) ? value : null;
	});
	const card = $derived(Math.max(0, ...(app.gpus?.gpus ?? []).map((g) => g.total_mib))); // the largest GPU, 0 without one

	/** The memory for any model size, on the line through the two nearest sizes that the server calculated; 0 when unknown. */
	function need(r: Recipe): number {
		const known = r.memory ?? [];
		if (size === null || known.length < 2) return 0;
		const at = known.findIndex(([s]) => s >= size);
		const i = Math.max(1, at < 0 ? known.length - 1 : at);
		const [[s1, m1], [s2, m2]] = [known[i - 1], known[i]];
		return Math.max(1, m1 + ((m2 - m1) * (size - s1)) / (s2 - s1));
	}
	/** Two significant digits, three from 100 GiB on, rounded up: 8.6, 11, 119, 1200. */
	function gb(mib: number): string {
		const value = mib / 1024;
		const digits = value < 100 ? 2 : 3;
		const unit = 10 ** (Math.floor(Math.log10(value)) + 1 - digits);
		return `${Number((Math.ceil(value / unit - 1e-9) * unit).toPrecision(digits))} GiB`;
	}
</script>

<div class="card pick" data-testid="recipe-picker" data-help="step.kind">
	<div class="row wrap">
		<span class="muted small">{change ? 'Change the kind of step' : 'Choose the kind of step'}</span><Info topic="step.kind" /><span class="spacer"></span>
		{#if sizes.length}
			<span class="row small muted">GPU memory for a model of
				<span class="combo">
					<input data-testid="picker-size" inputmode="decimal" aria-label="Model size in billions of parameters" aria-invalid={size === null} bind:value={entry} />
					<select data-testid="picker-sizes" aria-label="Usual model sizes" value="" onchange={(e) => { entry = e.currentTarget.value; e.currentTarget.value = ''; }}>
						<option value="" hidden></option>
						{#each sizes as s (s)}<option value={String(s)}>{s} B</option>{/each}
					</select>
				</span>
				billion parameters
			</span>
		{/if}
		<button class="btn ghost" data-testid="picker-close" aria-label="Close" onclick={onclose}><Icon name="close" /></button>
	</div>
	<div class="line head" aria-hidden="true">
		<span class="what"></span>
		{#each WAYS as w (w.method)}<span class="way"><strong>{w.name}</strong><span class="small muted">{w.text}</span></span>{/each}
	</div>
	{#each phases as p, i (p.command)}
		<section class="phase" data-testid="recipe-phase" data-command={p.command} aria-label={p.name}>
			{#if p.rows.length > 1}
				<div class="title"><span class="no" aria-hidden="true">{i + 1}</span><span class="text"><span><strong>{p.name}</strong> <span class="pill">{p.when}</span></span><span class="small muted">{p.text}</span></span></div>
			{/if}
			{#each p.rows as row (row.kind)}
				<div class="line">
					{#if p.rows.length > 1}
						<span class="what text sub"><strong>{NAMES[row.kind] ?? row.kind.toUpperCase()}</strong><span class="small muted">{METHODS[row.kind] ?? row.recipes[0].description ?? ''}</span><span class="small muted">Data: {formatText(row.recipes[0])}</span></span>
					{:else}
						<span class="what title"><span class="no" aria-hidden="true">{i + 1}</span><span class="text"><span><strong>{p.name}</strong> <span class="pill">{p.when}</span></span><span class="small muted">{p.text}</span><span class="small muted">Data: {formatText(row.recipes[0])}</span></span></span>
					{/if}
					{#each WAYS as w (w.method)}
						<span class="cell">
						{#each row.recipes.filter((x) => (x.method ?? 'lora') === w.method) as r (r.id)}
							{@const over = card > 0 && need(r) > card}
							{@const lost = change ? drops(r) : []}
							{@const move = change ? moves(r) : ''}
							<button class="opt" data-testid="recipe-{r.id}" title={r.description} disabled={r.available === false} onclick={() => onchoose(r.id)}
								aria-label="{r.title}{r.available === false ? ', not available' : need(r) ? `, from ${gb(need(r))} of GPU memory${over ? ', over your GPU' : ''}` : ''}{move ? `, ${move}` : ''}{lost.length ? `, drops ${lost.join(', ')}` : ''}">
								<span class="short">{w.name}</span>
								{#if r.available === false}<span class="small">not available</span>
								{:else if need(r)}<span>from {gb(need(r))}</span>{#if over}<span class="small warn">over your GPU</span>{/if}
								{:else}<span>Choose</span>{/if}
								{#if move}<span class="small warn" data-testid="recipe-moves">{move}</span>{/if}
								{#if lost.length}<span class="small warn" data-testid="recipe-drops">drops {lost.join(', ')}</span>{/if}
							</button>
						{:else}<span class="none muted" aria-hidden="true">–</span>{/each}
						</span>
					{/each}
				</div>
			{/each}
		</section>
	{/each}
	{#each reasons as reason (reason)}<p class="small warn" data-testid="recipe-reason">Not available: {reason}</p>{/each}
	{#if sizes.length}
		{#if size === null}<p class="small warn" role="status" data-testid="picker-size-error">Enter the model size as a number above 0, such as 1.7.</p>{/if}
		<p class="small muted">Estimated free memory per GPU with batch 1 and the default max length{card ? `; your largest GPU has ${gb(card)}` : ''}. The plan of the step calculates with your model and data.</p>
	{/if}
</div>

<style>
	.pick { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; }
	.pick p { margin: 0; }
	.combo { position: relative; display: inline-flex; }
	.combo input { width: 84px; padding-right: 26px; }
	.combo input[aria-invalid='true'] { border-color: var(--warn); }
	/* Only the arrow of the list shows, inside the field. */
	.combo select { position: absolute; inset: 1px 1px 1px auto; width: 24px; padding: 0; border: 0; background-color: transparent; cursor: pointer; }
	.line { display: grid; grid-template-columns: minmax(0, 1fr) repeat(3, 116px); gap: 8px; align-items: center; }
	.way { display: grid; justify-items: center; text-align: center; }
	.phase { display: grid; gap: 10px; border-top: 1px solid var(--line); padding-top: 10px; }
	.title { display: flex; gap: 10px; align-items: flex-start; }
	.no { flex: none; display: grid; place-items: center; width: 24px; height: 24px; border-radius: 50%; background: var(--accent); color: var(--accent-ink); font-size: 12px; font-weight: 700; }
	.text { display: grid; gap: 2px; min-width: 0; }
	.sub { padding-left: 34px; }
	.opt { display: grid; justify-items: center; align-content: center; min-height: 44px; background: none; color: var(--text); border: 1px solid var(--line); border-radius: 8px; padding: 6px 4px; cursor: pointer; }
	.opt:hover:not(:disabled) { background: var(--bg-hover); border-color: var(--accent); }
	.opt:disabled { cursor: not-allowed; background: var(--bg-sunk); color: var(--muted); }
	.warn { color: var(--warn); }
	.cell { display: grid; gap: 4px; align-self: center; }
	.none { text-align: center; }
	.short { display: none; font-weight: 600; }
	/* Narrow: the buttons go below their method and name their way themselves. */
	@media (max-width: 760px) {
		.head, .none { display: none; }
		.line { grid-template-columns: repeat(3, minmax(0, 1fr)); }
		.what { grid-column: 1 / -1; }
		.short { display: inline; }
	}
</style>
