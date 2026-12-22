<script lang="ts">
	import { onMount } from 'svelte';
	import { ACTIVE, api, type Dataset, type Id, type ModelInfo, type OllamaModel, type Run, type RunStatus } from './api';
	import { can } from './app.svelte';
	import Icon from './Icon.svelte';
	import Offer from './Offer.svelte';

	let {
		datasets,
		projects,
		projectId,
		runs,
		onchanged
	}: {
		datasets: Dataset[];
		projects?: { id: Id; name: string }[];
		projectId?: Id;
		runs?: Run[];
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
	let cancelling = $state(false);
	let error = $state('');
	let queued = $state<{
		run: Id; dataset: Id; status: RunStatus; error?: string | null; done?: boolean;
		progress?: number | null; phase?: string | null; failed?: number | null;
		failed_percent?: number | null; failed_total_percent?: number | null;
	} | null>(null);
	let timer: ReturnType<typeof setInterval> | undefined;

	const sources = $derived(datasets.filter((d) => d.format === 'text' && d.status === 'ok' && !d.importable && !d.missing));
	const options = $derived(engine === 'ollama' ? chat.map((m) => m.name) : research.map((m) => m.path));
	const latestProjectRun = $derived((runs ?? []).filter((r) => r.type === 'generate').at(-1) ?? null);
	const shown = $derived(latestProjectRun ? {
		run: latestProjectRun.id, status: latestProjectRun.status, error: latestProjectRun.error,
		progress: latestProjectRun.progress ?? null, phase: latestProjectRun.phase ?? null,
		failed: latestProjectRun.failed ?? null, failed_percent: latestProjectRun.failed_percent ?? null,
		failed_total_percent: latestProjectRun.failed_total_percent ?? null,
	} : queued);
	const shownPct = $derived(shown?.progress != null ? Math.round(shown.progress * 100) : null);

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
			queued = { ...queued, status: run.status, error: run.error, progress: run.progress ?? null,
				phase: run.phase ?? null, failed: run.failed ?? null,
				failed_percent: run.failed_percent ?? null, failed_total_percent: run.failed_total_percent ?? null };
			if (!ACTIVE.includes(run.status)) {
				queued.done = true;
				onchanged();
			}
		} catch {
			/* the next tick retries */
		}
	}

	async function cancelGeneration() {
		const target = shown;
		if (!target || cancelling) return;
		cancelling = true;
		error = '';
		try {
			await api.cancel(target.run);
			queued = null;
			onchanged();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			cancelling = false;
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
			onchanged();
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
	{#if engine === 'ollama' && chatError && sources.length}<div class="error small">{chatError}</div><Offer text={chatError} />{/if}
	{#if error}<div class="error" role="alert">{error}</div><Offer text={error} onchanged={() => (error = '')} />{/if}
	{#if shown}
		<div class="small" role="status" data-testid="generate-status">
			Generation <span class="pill {shown.status}">{shown.status}</span>
			{#if shown.status === 'running' && shownPct !== null}{' '}{shownPct} %{/if}
			{#if shown.phase} · {shown.phase}{/if}
			{#if shown.status === 'running' && shown.failed} · {shown.failed} failed ({shown.failed_percent ?? 0} % now, {shown.failed_total_percent ?? 0} % total){/if}
			· <a href="#/jobs/{shown.run}">Job</a>
			{#if ACTIVE.includes(shown.status) && can('r.run')}
				<button class="btn ghost icon-btn" title="Cancel generation" aria-label="Cancel generation"
					data-testid="generate-cancel" disabled={cancelling} onclick={cancelGeneration}><Icon name="stop" /></button>
			{/if}
			{#if shown.error} · <span class="error">{shown.error}</span>{/if}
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
