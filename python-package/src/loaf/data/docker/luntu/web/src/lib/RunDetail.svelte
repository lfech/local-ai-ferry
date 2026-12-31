<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { api, ACTIVE, type Metric, type Run, type RunStatus } from './api';
	import { app, can, fail, Loader, projectName } from './app.svelte';
	import { datasetNames } from './collections';
	import { cancelRun, deleteRun, mayCancel, repeatRun, resumeRun } from './actions';
	import { addMetric, checkpointName, copyText, etaText, evalLabel, isTraining, num, payload, runDetail, runTitle, toYaml, waitingText } from './util';
	import CheckpointTable from './CheckpointTable.svelte';
	import Loading from './Loading.svelte';
	import RunNotes from './RunNotes.svelte';
	import Owner from './Owner.svelte';
	import Chart from './Chart.svelte';
	import Icon from './Icon.svelte';
	import Info from './Info.svelte';
	import Offer from './Offer.svelte';
	import { loadLotse, lotseState, metricLabel, runLotse, supportIds } from './lotse.svelte';

	let { runId, waitsFor, embedded = false, onchanged, onclose }: {
		runId: string; waitsFor?: number; embedded?: boolean; onchanged?: () => void; onclose?: () => void;
	} = $props();
	const id = $derived(runId);
	const MAX_LINES = 2000; // kept in memory
	const SHOWN = 400; // rendered

	let run = $state<Run | null>(null);
	let status = $state<RunStatus>('queued');
	let progress = $state<number | undefined>();
	let eta = $state<number | undefined>();
	let failed = $state<number | undefined>();
	let failedPercent = $state<number | undefined>();
	let failedTotalPercent = $state<number | undefined>();
	let phase = $state('');
	let metrics = $state<Metric[]>([]);
	let lines = $state<string[]>([]);
	let live = $state(false);
	let repeating = $state(false);
	let copied = $state('');
	let logEl = $state<HTMLElement>();
	let pinned = true;
	let restarts = $state(0); // a waiting step has started: connect to its stream

	const may = $derived(!run?.read_only && can('r.run')); // jobs of other accounts can be read only
	const active = $derived(may && ACTIVE.includes(status));
	const repeatable = $derived(may && ['succeeded', 'failed', 'cancelled'].includes(status));
	const deletable = $derived(repeatable);
	const resumable = $derived(may && !!run && isTraining(run) && ['failed', 'cancelled'].includes(status) && !!run.checkpoints?.some((c) => c.resumable));
	const last = $derived(metrics.at(-1));
	const lastEval = $derived([...metrics].reverse().find((m) => m.eval && Object.keys(m.eval).length)?.eval);
	const isExport = $derived(run?.type === 'export');
	// Download, prepare, export and promotion jobs have a log but no loss chart and no checkpoints.
	const isDownload = $derived(run?.type === 'download' || run?.type === 'prepare' || isExport || run?.type === 'promote');
	// MS-SWIFT logs the memory PyTorch reserved. More than the card holds means that the driver spills into system
	// memory (the WSL "CUDA - Sysmem Fallback Policy"): the step runs several times slower instead of failing.
	const cardMib = $derived.by(() => {
		const all = app.gpus?.gpus ?? [];
		const used = all.filter((g) => run?.autobatch?.gpus?.includes(g.index));
		const totals = (used.length ? used : all).map((g) => g.total_mib);
		return totals.length ? Math.min(...totals) : undefined;
	});
	const spilled = $derived(cardMib === undefined ? undefined : metrics.find((m) => m.memory_gib !== undefined && m.memory_gib * 1024 > cardMib));
	// The plots that MS-SWIFT draws from its training log; one without data is left out.
	const series = (pick: (m: Metric) => number | undefined) =>
		metrics.flatMap((m) => {
			const v = pick(m);
			return typeof v === 'number' && isFinite(v) ? [{ step: m.step, value: v }] : [];
		});
	// Lotse (LTS-8): forgetting second, after the loss; every other lotse_* value of the log after the built-in charts.
	$effect(() => void loadLotse());
	const lotse = $derived(run ? runLotse(run, lotseState.manifest) : null);
	const lotseKeys = $derived([...new Set(metrics.flatMap((m) => Object.keys(m).filter((k) => k.startsWith('lotse_') && k !== 'lotse_kl' && k !== 'lotse_predicted_kl')))]);
	const lotseValue = (k: string) => (m: Metric) => (m as unknown as Record<string, number | undefined>)[k];
	const charts = $derived(
		[
			{ title: 'Loss', points: series((m) => m.loss), marks: series((m) => m.eval?.loss), markLabel: 'eval loss' },
			{ title: 'Forgetting: KL to the start model on the reference text', points: series((m) => m.lotse_kl), marks: series((m) => m.lotse_predicted_kl), markLabel: 'predicted', zero: true },
			{ title: 'Token accuracy', points: series((m) => m.token_acc), marks: series((m) => m.eval?.token_acc), markLabel: 'eval accuracy', format: (v: number) => `${num(v * 100)} %`, zero: true },
			{ title: 'Learning rate', points: series((m) => m.lr), format: (v: number) => (v === 0 ? '0' : v.toExponential(1)) },
			{ title: 'Gradient norm', points: series((m) => m.grad_norm) },
			{ title: 'GPU memory (GiB)', points: series((m) => m.memory_gib), zero: true },
			{ title: 'Speed (iterations/s)', points: series((m) => m.speed), zero: true },
			...lotseKeys.map((k) => ({ title: `Lotse: ${metricLabel(k, lotseState.manifest)}${lotseState.manifest?.metrics?.[k]?.unit ? ` (${lotseState.manifest.metrics[k].unit})` : ''}`, points: series(lotseValue(k)) }))
		].filter((c) => c.points.length || c.marks?.length)
	);
	const pct = $derived(progress === undefined ? null : Math.round(progress * 100));
	const metricEta = $derived.by(() => {
		const m = [...metrics].reverse().find((x) => typeof x.speed === 'number' && x.speed > 0
			&& typeof x.max_steps === 'number' && x.step < x.max_steps);
		return m ? (m.max_steps! - m.step) / m.speed! : undefined;
	});
	const etaValue = $derived(active && pct !== null && pct < 100 ? (eta ?? metricEta) : undefined);

	const loader = new Loader(async () => {
		const current = runId;
		const r = await api.run(current);
		if (current === runId) run = r;
	}, () => run !== null);
	const loadedId = $derived(run ? String(run.id) : '');
	$effect(() => {
		runId;
		untrack(() => {
			run = null;
			void loader.run();
		});
	});
	// On its own page the tab shows how far the job is, so that it can be followed from another tab.
	$effect(() => {
		if (embedded || !run) return;
		app.title = `${status === 'running' && pct !== null ? `${pct} % ` : status === 'running' ? '' : `${status}: `}${runTitle(run)}`;
	});
	// Connect to the event stream for the loaded run; EventSource only (the gate refuses WebSockets).
	$effect(() => {
		const current = loadedId;
		if (!current) return;
		const r = untrack(() => run)!;
		metrics = [];
		lines = [];
		progress = undefined;
		eta = undefined;
		failed = undefined;
		failedPercent = undefined;
		failedTotalPercent = undefined;
		phase = '';
		let es: EventSource | undefined;
		let closed = false;
		let stopWaiting = () => {};
		restarts;

		untrack(() => {
			status = r.status;
			progress = r.progress ?? undefined;
			eta = r.eta ?? undefined;
			failed = r.failed ?? undefined;
			failedPercent = r.failed_percent ?? undefined;
			failedTotalPercent = r.failed_total_percent ?? undefined;
			phase = r.phase ?? '';
			if (r.status === 'waiting') return watchWaiting(); // no log yet: ask until the step before it has ended
			es = new EventSource(api.eventsUrl(current));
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
				if (p && typeof p === 'object' && typeof p.eta === 'number') eta = p.eta;
				if (p && typeof p === 'object' && !p.eta) eta = undefined;
				if (p && typeof p === 'object' && typeof p.failed === 'number') {
					failed = p.failed;
					failedPercent = typeof p.failed_percent === 'number' ? p.failed_percent : undefined;
					failedTotalPercent = typeof p.failed_total_percent === 'number' ? p.failed_total_percent : undefined;
				} else if (p && typeof p === 'object') {
					failed = failedPercent = failedTotalPercent = undefined;
				}
				if (p && typeof p === 'object') phase = typeof p.phase === 'string' ? p.phase : '';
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
				addMetric(metrics, m);
			});
			es.onerror = () => {
				live = false;
				if (!ACTIVE.includes(status)) finish(); // the server closed a finished stream: do not reconnect
			};
		});

		function watchWaiting() {
			const t = setInterval(async () => {
				const now = await api.run(current).catch(() => null);
				if (closed) return clearInterval(t);
				if (!now) return;
				run = now;
				status = now.status;
				if (now.status === 'waiting') return;
				clearInterval(t);
				restarts++;
				if (onchanged) onchanged();
			}, 3000);
			stopWaiting = () => clearInterval(t);
		}
		function finish() {
			es?.close();
			live = false;
			api.run(current).then((r) => !closed && ((run = r), (phase = r.phase ?? phase))).catch(() => {});
		}
		return () => {
			closed = true;
			stopWaiting();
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
		if (!run || !(await cancelRun({ ...run, status, progress }))) return;
		const now = await api.run(id).catch(() => null);
		if (now) (run = now), (status = now.status);
		if (onchanged) onchanged();
	}
	async function remove() {
		if (!run || !(await deleteRun(run))) return;
		if (onchanged) onchanged();
		if (onclose) onclose();
		else await goto('#/jobs');
	}
	async function again(start: Promise<Run | null>) {
		repeating = true;
		try {
			const next = await start;
			if (!next) return;
			if (onchanged) onchanged();
			else await goto(`#/jobs/${next.id}`);
		} catch (e) {
			fail(e);
		} finally {
			repeating = false;
		}
	}
	// The settings in the form that the YAML editor of a step takes. The step chooses its model and data itself, so they are
	// comments; the global batch stands for the batch per GPU, which is planned again.
	const NOT_COPIED = ['adapters', 'val_dataset', 'per_device_train_batch_size', 'gradient_accumulation_steps'];
	function settings() {
		const about = { recipe: run!.recipe ?? run!.type, model: run!.model, datasets: (run!.datasets ?? []).map((d) => d.name) };
		const batch = run!.autobatch?.global_batch;
		const values = Object.entries(run!.arguments ?? {}).filter(([k]) => !NOT_COPIED.includes(k));
		return toYaml(about).replace(/^(?=.)/gm, '# ') + toYaml({ ...Object.fromEntries(values), ...(batch ? { global_batch_size: batch } : {}) });
	}
	async function copy(what: 'log' | 'settings') {
		if (!(await copyText(what === 'log' ? lines.join('\n') : settings()))) return void (copied = 'failed');
		copied = what;
		setTimeout(() => copied === what && (copied = ''), 2000);
	}

	const ab = $derived(run?.autobatch);
	const unit = $derived(app.gpus?.mode === 'cpu' ? 'CPU' : ab?.nproc === 1 ? '1 GPU' : `${ab?.nproc} GPUs`);
</script>

<div class="page" class:embedded>
	{#if !run}
		<Loading {loader} missing="This job does not exist any more, or it belongs to another account." back={embedded ? undefined : { href: '#/jobs', text: 'All jobs' }}
			skeleton={{ kind: 'cards', rows: 2, lines: 3 }} />
	{:else}
		<!-- A click on the free space of the header folds the details too; the keyboard uses the Close button. -->
		<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
		<div class="row wrap head" title={embedded && onclose ? 'Click to fold details' : undefined}
			onclick={(e) => {
				if (embedded && onclose && !(e.target as Element | null)?.closest('button, a, input, select, textarea')) onclose();
			}}>
			<div>
				<div class="small muted">
					{#if run.project !== undefined}<a href="#/trainings/{run.project}">{projectName(run.project) || 'Training'}</a> /{/if} Run {run.id}{#if run.owner}{' '}<Owner item={run} />{/if}
				</div>
				<div class="row title"><h1>{runTitle(run)}</h1><Info topic="page.job" /></div>
			</div>
			<span class="pill {status}" data-testid="run-status">{status}{#if status === 'running' && pct !== null}{' '}{pct} %{/if}</span>
			{#if live}<span class="small muted">live</span>{/if}
			<span class="spacer"></span>
			{#if run && mayCancel({ ...run, status })}<button class="btn danger" data-testid="run-cancel" onclick={cancel}>Cancel run</button>{/if}
			{#if resumable}<button class="btn" data-testid="run-resume" disabled={repeating} onclick={() => again(resumeRun(run!))}>Resume</button>{/if}
			{#if repeatable}<button class="btn" data-testid="run-repeat" disabled={repeating} onclick={() => again(repeatRun(run!))}>{isTraining(run) ? 'Train again' : 'Repeat'}</button>{/if}
			{#if deletable}<button class="btn ghost icon-btn danger" title="Delete job" aria-label="Delete job" data-testid="run-delete" onclick={remove}><Icon name="trash" /></button>{/if}
			{#if embedded && onclose}<button class="btn ghost icon-btn" title="Close" aria-label="Close details" onclick={onclose}><Icon name="close" /></button>{/if}
		</div>

		{#if run.error}<div class="card error" role="alert" data-testid="run-error">{run.error}</div><Offer text={run.error} />{/if}
		{#if status === 'waiting'}<div class="card" role="status" data-testid="run-waiting">{waitingText(run, waitsFor)}{#if run.after} <a href="#/jobs/{run.after.run}">Open that step</a>{/if}</div>{/if}
		{#if pct !== null && active && status !== 'waiting'}<div class="bar" role="progressbar" aria-valuenow={pct} aria-valuemin="0" aria-valuemax="100" aria-label={phase || 'Progress'}><i style="width:{pct}%"></i></div>{#if phase || etaText(etaValue) || failed}<div class="small muted" data-testid="run-phase">{#if phase}{phase}, {/if}{pct} %{#if failed}{' '}· <span data-testid="prepare-failed">{failed} failed ({failedPercent ?? 0} % now, {failedTotalPercent ?? 0} % total)</span>{/if}{#if etaText(etaValue)}{' '}· <span data-testid="run-eta">ETA {etaText(etaValue)}</span>{/if}</div>{/if}{/if}

		<div class="facts muted small">
			{#if run.model && !isExport}<span>Model <span class="mono">{run.model === '@result' ? 'result of the step before' : run.model}</span></span>{/if}
			{#if run.type === 'prepare' && run.repository}<span>Dataset <span class="mono">{run.repository}</span></span>{/if}
			{#if run.type === 'download' && run.repository}<span>Model <span class="mono">{run.repository}</span></span>{/if}
			{#if isExport && run.name}<span>Model <span class="mono" data-testid="run-export-name">{run.name}</span></span>{/if}
			{#if isExport && run.checkpoint}<span>Checkpoint <span class="mono" data-testid="run-export-checkpoint">{run.checkpoint}</span></span>{/if}
			{#if run.datasets?.length && !isDownload}<span title={run.datasets.map((d) => d.name).join('\n')}>{run.datasets.length > 1 ? 'Datasets' : 'Dataset'} {datasetNames(run.datasets)}</span>{/if}
			{#if (run.attempts ?? 1) > 1}<span class="warn">Attempt {run.attempts}: batch halved after out-of-memory or GPU memory limit</span>{/if}
			{#if run.result}<span data-testid="run-result">Continues from <span class="mono" title={run.result.checkpoint}>{checkpointName(run.result.checkpoint)}</span> of <a href="#/jobs/{run.result.run}">{run.result.run}</a>, its {run.result.rule === 'best' ? `best evaluation${run.result.value != null ? ` (${run.result.metric_label ? `${run.result.metric_label} ` : ''}${num(run.result.value)})` : ''}` : 'last checkpoint'}</span>{/if}
			{#if run.origin?.kind === 'resume'}<span data-testid="run-origin">Resumed <a href="#/jobs/{run.origin.run}">{run.origin.run}</a>{#if run.origin.step} at step {run.origin.step}{/if}</span>{/if}
			{#if run.best?.step != null}<span data-testid="run-best">Best checkpoint: step {run.best.step}{#if run.best.value != null}{' '}({run.best.metric_label ?? (run.best.metric === 'eval_loss' ? 'eval loss' : run.best.metric)} {num(run.best.value)}){/if}</span>{/if}
			{#if ab}<span title={ab.reason ?? ''}>batch {ab.per_device_batch} × {ab.grad_accum} on {unit}</span>{/if}
			{#if lotse}<span data-testid="run-lotse-fact" title={lotse.hint}>{lotse.backend === 'swift' ? `Lotse ${lotse.count} module${lotse.count === 1 ? '' : 's'}` : lotse.pill}</span>{/if}
		</div>

		{#if may}<Owner item={run} acting="notes and jobs from this page belong to that account." />{/if}
		{#if isTraining(run)}<RunNotes {run} editable={may} onsaved={(notes) => { run!.notes = notes; if (onchanged) onchanged(); }} />{/if}

		{#if spilled && cardMib !== undefined}
			<div class="card warn" role="alert" data-testid="run-memory-spill">From step {spilled.step} the reserved memory ({spilled.memory_gib!.toFixed(1)} GiB) exceeds the GPU's {(cardMib / 1024).toFixed(1)} GiB: the driver spills into system memory and training slows down. Lower the batch size; on Windows with WSL set the NVIDIA setting "CUDA - Sysmem Fallback Policy" to "Prefer No Sysmem Fallback".</div>
		{/if}

		{#if !isDownload}
			<div class="card">
				<div class="row wrap"><h2>Training</h2><span class="spacer"></span>
					{#if last}<span class="muted small">step {last.step}{#if last.epoch !== undefined}, epoch {num(last.epoch, 3)}{/if}{#if last.loss !== undefined}, loss {num(last.loss)}{/if}{#if last.lr !== undefined}, lr {last.lr.toExponential(1)}{/if}</span>{/if}
				</div>
				{#if charts.length}
					<div class="charts" data-testid="run-charts">
						{#each charts as c (c.title)}<Chart {...c} />{/each}
					</div>
				{:else}
					<div class="empty muted small">Charts appear here once training logs its first steps.</div>
				{/if}
				{#if lastEval}<div class="row wrap small" style="margin-top:8px">Evaluation {#each Object.entries(lastEval) as [k, v]}<span class="pill">{evalLabel(k)} {num(v)}</span>{/each}</div>{/if}
			</div>
		{/if}

		{#if lotse && run.lotse}
			{@const m = lotseState.manifest}
			{@const byId = new Map((m?.modules ?? []).map((x) => [x.id, x]))}
			{@const auto = m ? supportIds(m) : new Set<string>()}
			{@const changed = (run.checkpoints ?? []).filter((c) => c.lotse?.modules?.length)}
			{@const lastKl = [...metrics].reverse().find((x) => x.lotse_kl !== undefined)}
			<div class="card lotse-card" data-testid="run-lotse">
				<div class="row wrap"><h2 class="grow">Lotse {lotse.version ?? ''}</h2>
					{#if lotse.versionNote}<span class="small warn">{lotse.versionNote}</span>{/if}</div>
				<dl class="small">
					<dt>Trained by</dt>
					<dd data-testid="run-lotse-backend">{lotse.trainedBy}</dd>
					{#if run.lotse.reference}
						<dt>Reference text</dt>
						<dd>{run.lotse.reference_name ?? run.lotse.reference}{#if run.lotse.reference_sha256}{' '}<span class="mono muted">sha256 {run.lotse.reference_sha256.slice(0, 12)}…</span>{/if}{#if run.lotse.statistics}<span class="muted">, statistics {run.lotse.statistics === 'cache' ? 'from the cache' : 'measured for this run'}</span>{/if}</dd>
					{/if}
					{#each Object.entries(run.lotse.modules).filter(([id]) => byId.get(id)?.slot) as [id, values] (id)}
						{@const mod = byId.get(id)!}
						{@const slot = m?.slots.find((s) => s.id === mod.slot)}
						{@const applied = changed.filter((c) => c.lotse!.modules.includes(id))}
						<dt>{slot?.title ?? mod.slot}</dt>
						<dd>{mod.number} {mod.title}{#if Object.keys(values).length}<span class="muted"> · {Object.entries(values).map(([k, v]) => `${mod.params.find((p) => p.name === k)?.label.toLowerCase() ?? k} ${v}`).join(', ')}</span>{/if}{#if applied.length}<span class="muted">, applied to {applied.map((c) => checkpointName(c.path)).join(', ')}</span>{/if}</dd>
					{/each}
					{#if Object.keys(run.lotse.modules).some((id) => !byId.get(id)?.slot)}
						<dt>Instruments</dt>
						<dd>{Object.keys(run.lotse.modules).filter((id) => !byId.get(id)?.slot).map((id) => `${byId.get(id)?.number ?? ''} ${byId.get(id)?.title ?? id}${auto.has(id) ? ' (auto)' : ''}${id === 'monitor' && lastKl ? ` (last KL ${num(lastKl.lotse_kl!)}${lastKl.lotse_predicted_kl !== undefined ? `, predicted ${num(lastKl.lotse_predicted_kl)}` : ''})` : ''}`).join(' · ')}</dd>
					{/if}
				</dl>
			</div>
		{/if}

		<div class="card">
			<div class="row wrap"><h2 class="grow">Log</h2>
				{#if copied === 'failed'}<span class="small muted" role="status">This browser does not allow copying here.</span>{/if}
				<button class="btn" data-testid="copy-settings" title="Copy the settings as YAML, for the YAML editor under Advanced of a step" onclick={() => copy('settings')}><Icon name={copied === 'settings' ? 'check' : 'copy'} /> {copied === 'settings' ? 'Copied' : 'Copy settings'}</button>
				<button class="btn" data-testid="copy-log" title="Copy the log lines that this page holds" disabled={!lines.length} onclick={() => copy('log')}><Icon name={copied === 'log' ? 'check' : 'copy'} /> {copied === 'log' ? 'Copied' : 'Copy log'}</button>
			</div>
			<pre class="log mono" bind:this={logEl} {onscroll} aria-live="off" data-testid="run-log">{lines.length ? lines.slice(-SHOWN).join('\n') : status === 'waiting' ? 'The log starts with the step.' : active ? 'Waiting for output...' : status ? 'Log is not available.' : 'Loading...'}</pre>
		</div>

		{#if !isExport && run.checkpoints?.length}
			<div data-testid="run-checkpoints">
				<CheckpointTable checkpoints={run.checkpoints.map((c) => ({ owner: run!.owner, read_only: run!.read_only, run_id: run!.id, ...c }))} job={false} chart={false}
					ondeleted={async () => { run = await api.run(id); if (onchanged) onchanged(); }} />
			</div>
		{/if}
	{/if}
</div>

<style>
	.bar { height: 4px; border-radius: 2px; background: var(--bg-sunk); overflow: hidden; }
	.bar i { display: block; height: 100%; background: var(--accent); transition: width 0.3s; }
	.facts { display: flex; gap: 6px 18px; flex-wrap: wrap; }
	.warn { color: var(--warn); }
	.lotse-card dl { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 4px 14px; margin: 8px 0 0; }
	.lotse-card dt { color: var(--muted); }
	.lotse-card dd { margin: 0; overflow-wrap: anywhere; }
	@media (max-width: 560px) { .lotse-card dl { grid-template-columns: minmax(0, 1fr); } .lotse-card dd { margin-bottom: 4px; } }
	.charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 18px 24px; margin-top: 10px; }
	.empty { margin-top: 10px; padding: 36px 0; text-align: center; background: var(--bg-sunk); border-radius: 8px; }
	h1, .facts > span, .card.error { overflow-wrap: anywhere; }
	.page.embedded { width: 100%; padding: 0; max-width: none; }
	.page.embedded .head { cursor: pointer; }
	.log { background: var(--bg-sunk); border-radius: 8px; padding: 10px; margin: 8px 0 0; height: 280px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
