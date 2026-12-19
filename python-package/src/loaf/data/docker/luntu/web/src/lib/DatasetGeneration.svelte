<script lang="ts">
	import { onMount } from 'svelte';
	import { ACTIVE, api, type Dataset, type Id, type ModelInfo, type OllamaModel } from './api';

	let {
		datasets,
		projects,
		projectId,
		onchanged
	}: {
		datasets: Dataset[];
		projects?: { id: Id; name: string }[];
		projectId?: Id;
		onchanged: () => void;
	} = $props();

	let source = $state('');
	let engine = $state<'ollama' | 'swift'>('ollama');
	let model = $state('');
	let target = $state('');
	let name = $state('');
	let research = $state<ModelInfo[]>([]);
	let chat = $state<OllamaModel[]>([]);
	let chatError = $state('');
	let busy = $state(false);
	let error = $state('');
	let queued = $state<{ run: Id; dataset: Id; status: string; error?: string | null; done?: boolean } | null>(null);
	let timer: ReturnType<typeof setInterval> | undefined;

	const sources = $derived(datasets.filter((d) => d.format === 'text' && d.status === 'ok' && !d.importable && !d.missing));
	const options = $derived(engine === 'ollama' ? chat.map((m) => m.name) : research.map((m) => m.path));

	onMount(() => {
		Promise.all([
			api.models().catch(() => null),
			api.ollamaModels().catch((e) => ({ models: [] as OllamaModel[], error: e instanceof Error ? e.message : String(e) }))
		]).then(([models, ollama]) => {
			research = (models?.models ?? []).filter((m) => m.readable !== false);
			chat = ollama.models ?? [];
			chatError = ollama.error ?? '';
			if (!chat.length && research.length) engine = 'swift';
		}).catch(() => {});
		timer = setInterval(() => { void poll(); }, 2500);
		return () => clearInterval(timer);
	});

	$effect(() => {
		if (!source || !sources.some((d) => String(d.id) === source)) source = String(sources[0]?.id ?? '');
	});
	$effect(() => {
		const list = engine === 'ollama' ? chat.map((m) => m.name) : research.map((m) => m.path);
		if (!list.includes(model)) model = list[0] ?? '';
	});
	$effect(() => {
		if (projectId !== undefined) target = String(projectId);
	});

	async function poll() {
		const current = queued;
		if (!current || current.done) return;
		try {
			const run = await api.run(current.run);
			if (!queued || queued.run !== current.run) return;
			queued = { ...queued, status: run.status, error: run.error };
			if (!ACTIVE.includes(run.status)) {
				queued.done = true;
				if (run.status === 'succeeded') onchanged();
			}
		} catch {
			/* the next tick retries */
		}
	}

	async function generate() {
		if (!source || !model) {
			error = 'Choose a text dataset and a teacher model.';
			return;
		}
		busy = true;
		error = '';
		try {
			const project = projectId ?? (target || undefined);
			const answer = await api.generateDataset(source, {
				engine, model, ...(project === undefined ? {} : { project }), ...(name.trim() ? { name: name.trim() } : {})
			});
			queued = { run: answer.id, dataset: answer.dataset, status: 'queued' };
			name = '';
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}
</script>

<div class="card generate" data-testid="dataset-generate">
	<div class="generate-row">
		<strong class="generate-title" title="Create an SFT dataset (messages rows) from a PT text dataset with a teacher model.">Generate messages JSONL</strong>
		{#if !sources.length}
			<span class="muted small">Prepare or upload a PT text dataset (rows with <span class="mono">text</span>) first.</span>
		{:else}
			<label class="field"><span>Text dataset</span>
				<select bind:value={source} data-testid="generate-source">{#each sources as d (d.id)}<option value={String(d.id)}>{d.name}{#if d.readonly} (read-only){/if}</option>{/each}</select>
			</label>
			<label class="field"><span>Teacher</span>
				<select bind:value={engine} data-testid="generate-engine"><option value="ollama">Ollama chat model</option><option value="swift">Research model</option></select>
			</label>
			<label class="field"><span>Model</span>
				<select bind:value={model} data-testid="generate-model">{#each options as item}<option value={item}>{item}</option>{/each}</select>
			</label>
			<label class="field"><span>Name (optional)</span><input bind:value={name} placeholder="generated-qa" data-testid="generate-name" /></label>
			{#if projects && projectId === undefined}
				<label class="field"><span>Training</span>
					<select bind:value={target} data-testid="generate-project"><option value="">No training</option>{#each projects as p (p.id)}<option value={String(p.id)}>{p.name}</option>{/each}</select>
				</label>
			{/if}
			<button class="btn primary" disabled={busy || !model} onclick={generate} data-testid="generate-start">{busy ? 'Starting...' : 'Generate'}</button>
		{/if}
	</div>
	{#if engine === 'ollama' && chatError && sources.length}<div class="error small">{chatError}</div>{/if}
	{#if error}<div class="error" role="alert">{error}</div>{/if}
	{#if queued}
		<div class="small" role="status" data-testid="generate-status">
			Generation <span class="pill {queued.status}">{queued.status}</span> · <a href="#/jobs/{queued.run}">Job</a>
			{#if queued.error} · <span class="error">{queued.error}</span>{/if}
		</div>
	{/if}
</div>
<style>
	.generate { display: grid; gap: 6px; padding: 10px 12px; }
	.generate-row { display: flex; flex-wrap: nowrap; align-items: flex-end; gap: 8px; width: 100%; }
	.generate-title { white-space: nowrap; align-self: center; }
	.generate-row .field { flex: 1 1 0; min-width: 0; }
	.generate-row select, .generate-row input { width: 100%; min-width: 0; max-width: none; box-sizing: border-box; }
	.generate-row .btn { white-space: nowrap; flex: none; }
</style>
