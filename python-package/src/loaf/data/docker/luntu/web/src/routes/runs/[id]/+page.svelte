<script lang="ts">
	import { tick } from 'svelte';
	import { page } from '$app/state';
	import { api, ACTIVE, type Metric, type Run, type RunStatus } from '../../../lib/api';
	import { app, fail, projectName } from '../../../lib/app.svelte';
	import { evalLabel, num, payload } from '../../../lib/util';
	import LossChart from '../../../lib/LossChart.svelte';

	const MAX_LINES = 2000; // kept in memory
	const SHOWN = 400; // rendered

	let run = $state<Run | null>(null);
	let status = $state<RunStatus>('queued');
	let progress = $state<number | undefined>();
	let metrics = $state<Metric[]>([]);
	let lines = $state<string[]>([]);
	let live = $state(false);
	let cancelling = $state(false);
	let logEl = $state<HTMLElement>();
	let pinned = true;

	const active = $derived(ACTIVE.includes(status));
	const last = $derived(metrics.at(-1));
	const lastEval = $derived([...metrics].reverse().find((m) => m.eval && Object.keys(m.eval).length)?.eval);
	const isDownload = $derived(run?.type === 'download');
	// MS-SWIFT logs the memory PyTorch reserved. More than the card holds means that the driver spills into system
	// memory (the WSL "CUDA - Sysmem Fallback Policy"): the step runs several times slower instead of failing.
	const cardMib = $derived.by(() => {
		const all = app.gpus?.gpus ?? [];
		const used = all.filter((g) => run?.autobatch?.gpus?.includes(g.index));
		const totals = (used.length ? used : all).map((g) => g.total_mib);
		return totals.length ? Math.min(...totals) : undefined;
	});
	const spilled = $derived(cardMib === undefined ? undefined : metrics.find((m) => m.memory_gib !== undefined && m.memory_gib * 1024 > cardMib));
	const pct = $derived(progress === undefined ? null : Math.round(progress * 100));

	// Connect to the event stream for the run in the URL; EventSource only (the gate refuses WebSockets).
	$effect(() => {
		const id = page.params.id as string;
		run = null;
		metrics = [];
		lines = [];
		progress = undefined;
		let es: EventSource | undefined;
		let closed = false;

		api.run(id).then(async (r) => {
			if (closed) return;
			run = r;
			status = r.status;
			progress = r.progress ?? undefined;
			es = new EventSource(api.eventsUrl(id));
			let opened = false;
			es.onopen = () => {
				live = true;
				// A reconnect replays the run from its start: begin with empty buffers again.
				if (opened) (metrics = []), (lines = []);
				opened = true;
			};
			es.addEventListener('status', (e) => {
				const p = payload((e as MessageEvent).data) as any;
				const s = typeof p === 'string' ? p : p?.status;
				if (s) status = s;
				if (p && typeof p === 'object' && typeof p.progress === 'number') progress = p.progress;
				if (s && !ACTIVE.includes(s)) finish();
			});
			es.addEventListener('log', (e) => {
				const p = payload((e as MessageEvent).data) as any;
				const add: string[] = Array.isArray(p) ? p.map(String) : typeof p === 'string' ? p.split('\n') : p?.lines ? p.lines.map(String) : p?.line !== undefined ? [String(p.line)] : [];
				const next = lines.concat(add.filter((l, i, a) => l !== '' || i < a.length - 1));
				lines = next.length > MAX_LINES ? next.slice(-MAX_LINES) : next;
				scroll();
			});
			es.addEventListener('metric', (e) => {
				const m = payload((e as MessageEvent).data) as Metric & { progress?: number };
				if (!m || typeof m !== 'object') return;
				if (typeof m.progress === 'number') progress = m.progress;
				const i = metrics.findIndex((x) => x.step === m.step);
				if (i >= 0) metrics[i] = m;
				else metrics.push(m);
			});
			es.onerror = () => {
				live = false;
				if (!ACTIVE.includes(status)) finish(); // the server closed a finished stream: do not reconnect
			};
		}).catch(fail);

		function finish() {
			es?.close();
			live = false;
			api.run(id).then((r) => !closed && (run = r)).catch(() => {});
		}
		return () => {
			closed = true;
			es?.close();
			live = false;
		};
	});

	async function scroll() {
		if (!pinned) return;
		await tick();
		if (logEl) logEl.scrollTop = logEl.scrollHeight;
	}
	const onscroll = () => logEl && (pinned = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 24);

	async function cancel() {
		cancelling = true;
		try {
			const r = await api.cancel(page.params.id as string);
			if (r?.status) status = r.status;
		} catch (e) {
			fail(e);
		} finally {
			cancelling = false;
		}
	}

	const ab = $derived(run?.autobatch);
	const unit = $derived(app.gpus?.mode === 'cpu' ? 'CPU' : ab?.nproc === 1 ? '1 GPU' : `${ab?.nproc} GPUs`);
</script>

<div class="page">
	{#if !run}
		<div class="muted">Loading...</div>
	{:else}
		<div class="row wrap">
			<div>
				<div class="small muted">
					{#if run.project !== undefined}<a href="#/projects/{run.project}">{projectName(run.project) || 'Project'}</a> /{/if} Run {run.id}
				</div>
				<h1>{isDownload ? `Download ${run.kind ?? ''} ${run.repository ?? ''}` : (run.title ?? run.recipe ?? 'Run')}</h1>
			</div>
			<span class="pill {status}" data-testid="run-status">{status}{#if status === 'running' && pct !== null}{' '}{pct} %{/if}</span>
			{#if live}<span class="small muted">live</span>{/if}
			<span class="spacer"></span>
			{#if active}<button class="btn danger" disabled={cancelling} onclick={cancel}>Cancel run</button>{/if}
		</div>

		{#if pct !== null && active}<div class="bar" role="progressbar" aria-valuenow={pct} aria-valuemin="0" aria-valuemax="100"><i style="width:{pct}%"></i></div>{/if}

		<div class="facts muted small">
			{#if run.model}<span>Model <span class="mono">{run.model}</span></span>{/if}
			{#if run.dataset !== undefined && !isDownload}<span>Dataset {run.dataset}</span>{/if}
			{#if (run.attempts ?? 1) > 1}<span class="warn">Attempt {run.attempts}: batch halved after out-of-memory</span>{/if}
			{#if ab}<span title={ab.reason ?? ''}>batch {ab.per_device_batch} × {ab.grad_accum} on {unit}</span>{/if}
		</div>

		{#if spilled && cardMib !== undefined}
			<div class="card warn" role="alert" data-testid="run-memory-spill">From step {spilled.step} the reserved memory ({num(spilled.memory_gib)} GiB) exceeds the GPU's {num(cardMib / 1024, 1)} GiB: the driver spills into system memory and training slows down. Lower the batch size; on Windows with WSL set the NVIDIA setting "CUDA - Sysmem Fallback Policy" to "Prefer No Sysmem Fallback".</div>
		{/if}

		{#if !isDownload}
			<div class="card">
				<div class="row"><h2>Loss</h2><span class="spacer"></span>
					{#if last}<span class="muted small">step {last.step}{#if last.epoch !== undefined}, epoch {num(last.epoch, 3)}{/if}{#if last.loss !== undefined}, loss {num(last.loss)}{/if}{#if last.lr !== undefined}, lr {last.lr.toExponential(1)}{/if}</span>{/if}
				</div>
				<LossChart {metrics} />
				{#if lastEval}<div class="row wrap small" style="margin-top:8px">Evaluation {#each Object.entries(lastEval) as [k, v]}<span class="pill">{evalLabel(k)} {num(v)}</span>{/each}</div>{/if}
			</div>
		{/if}

		<div class="card">
			<h2>Log</h2>
			<pre class="log mono" bind:this={logEl} {onscroll} aria-live="off" >{lines.length ? lines.slice(-SHOWN).join('\n') : 'Waiting for output...'}</pre>
		</div>

		{#if run.error}<div class="card error" role="alert">{run.error}</div>{/if}

		{#if run.checkpoints?.length}
			<div class="card" style="padding:0;overflow-x:auto" data-testid="run-checkpoints">
				<table>
					<thead><tr><th>Checkpoint</th><th>Step</th><th>Train loss</th><th>Evaluation</th></tr></thead>
					<tbody>
						{#each run.checkpoints as c (c.path)}
							<tr>
								<td class="mono">{c.path}</td><td>{c.step ?? ''}</td><td>{num(c.train_loss ?? undefined)}</td>
								<td>{#if c.eval && Object.keys(c.eval).length}{#each Object.entries(c.eval) as [k, v]}<span class="pill">{evalLabel(k)} {num(v)}</span> {/each}{:else}<span class="muted">not evaluated</span>{/if}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{/if}
	{/if}
</div>

<style>
	.bar { height: 4px; border-radius: 2px; background: var(--bg-sunk); overflow: hidden; }
	.bar i { display: block; height: 100%; background: var(--accent); transition: width 0.3s; }
	.facts { display: flex; gap: 6px 18px; flex-wrap: wrap; }
	.warn { color: var(--warn); }
	.log { background: var(--bg-sunk); border-radius: 8px; padding: 10px; margin: 8px 0 0; height: 280px; overflow: auto; white-space: pre-wrap; word-break: break-all; }
</style>
