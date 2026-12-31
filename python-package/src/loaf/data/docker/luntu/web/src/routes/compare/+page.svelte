<script lang="ts">
	import { datasetNames } from '../../lib/collections';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { ACTIVE, api, type ComparedRun, type Comparison, type Metric, type Run } from '../../lib/api';
	import { app, Loader, projectName } from '../../lib/app.svelte';
	import { addMetric, hashQuery, isTraining, label, matches, num, payload, runDetail, runTitle, when } from '../../lib/util';
	import Chart from '../../lib/Chart.svelte';
	import FilterField from '../../lib/FilterField.svelte';
	import Info from '../../lib/Info.svelte';
	import Loading from '../../lib/Loading.svelte';
	import { backendTitle, DEFAULT_BACKEND, loadLotse, lotseState, runLotse, slotRows } from '../../lib/lotse.svelte';

	// Two training steps side by side: their curves in one chart each, the final values and the settings that differ.
	const query = $derived((page.url, hashQuery()));
	const a = $derived(query.get('a') ?? '');
	const b = $derived(query.get('b') ?? '');
	let runs = $state<Run[]>([]);
	let find = $state<Record<'a' | 'b', string>>({ a: '', b: '' });
	let data = $state<Comparison | null>(null);
	let curves = $state<Record<'a' | 'b', Metric[]>>({ a: [], b: [] });

	const choices = $derived(runs.filter((r) => isTraining(r) && !['waiting', 'queued', 'missing'].includes(r.status)));
	const ready = $derived(!!a && !!b && a !== b);
	const loader = new Loader(async () => {
		const asked = `${a} ${b}`;
		const answer = await api.compare(a, b);
		if (asked === `${a} ${b}`) data = answer;
	}, () => data !== null);
	onMount(() => void api.runs().then((r) => (runs = r)).catch(() => {}));

	$effect(() => {
		if (!ready) return;
		data = null;
		loader.error = '';
		void loader.run();
	});
	// The curves come from each step's event stream, which replays its log; a running step keeps adding to it.
	$effect(() => {
		if (!ready) return;
		const streams = (['a', 'b'] as const).map((side) => {
			curves[side] = [];
			// Collected apart and shown in steps: a replay brings hundreds of values at once.
			let seen: Metric[] = [];
			let opened = false;
			const show = () => (curves[side] = [...seen]);
			const timer = setInterval(() => seen.length !== curves[side].length && show(), 500);
			const es = new EventSource(api.eventsUrl(side === 'a' ? a : b));
			es.onopen = () => {
				if (opened) seen = [];
				opened = true;
			};
			es.addEventListener('metric', (e) => {
				const m = payload((e as MessageEvent).data) as Metric;
				if (m && typeof m === 'object') addMetric(seen, m);
			});
			const close = () => { es.close(); clearInterval(timer); show(); };
			es.addEventListener('status', (e) => {
				const p = payload((e as MessageEvent).data) as { status?: Run['status'] } | string;
				const status = typeof p === 'string' ? p : p?.status;
				if (status && !ACTIVE.includes(status as Run['status'])) close();
			});
			return () => { es.close(); clearInterval(timer); };
		});
		return () => streams.forEach((stop) => stop());
	});
	function choose(side: 'a' | 'b', id: string) {
		const next = { a, b, [side]: id };
		location.hash = `#/compare?a=${encodeURIComponent(next.a)}&b=${encodeURIComponent(next.b)}`;
	}

	const series = (side: 'a' | 'b', pick: (m: Metric) => number | undefined) =>
		curves[side].flatMap((m) => {
			const v = pick(m);
			return typeof v === 'number' && isFinite(v) ? [{ step: m.step, value: v }] : [];
		});
	const percent = (v: number) => `${num(v * 100)} %`;
	const charts = $derived([
		{ title: 'Loss', pick: (m: Metric) => m.loss },
		{ title: 'Eval loss', pick: (m: Metric) => m.eval?.loss },
		{ title: 'Token accuracy', pick: (m: Metric) => m.token_acc, format: percent },
		{ title: 'Learning rate', pick: (m: Metric) => m.lr, format: (v: number) => (v === 0 ? '0' : v.toExponential(1)) },
		{ title: 'Forgetting: KL to the start model on the reference text', pick: (m: Metric) => m.lotse_kl }
	].map((c) => ({ ...c, points: series('a', c.pick), marks: series('b', c.pick) })).filter((c) => c.points.length || c.marks.length));

	const names = $derived<[string, string]>([`A · ${a}`, `B · ${b}`]);
	// The final values; `low` says that the lower one is better.
	const finals = $derived.by(() => {
		if (!data) return [];
		const of = (pick: (r: ComparedRun) => number | null | undefined) => [pick(data!.a) ?? null, pick(data!.b) ?? null];
		return [
			{ name: 'Steps', values: of((r) => r.final?.step), low: null, text: (v: number) => String(v) },
			{ name: 'Train loss', values: of((r) => r.final?.train_loss), low: null, text: (v: number) => num(v) },
			{ name: 'Train token accuracy', values: of((r) => r.final?.token_acc), low: null, text: percent },
			{ name: 'Eval loss at the end', values: of((r) => r.final?.eval?.loss), low: true, text: (v: number) => num(v) },
			{ name: 'Best eval loss', values: of((r) => r.final?.best?.value), low: true, text: (v: number) => num(v) },
			{ name: 'Step of the best evaluation', values: of((r) => r.final?.best?.step), low: null, text: (v: number) => String(v) },
			{ name: 'KL to the start model at the end', values: (['a', 'b'] as const).map((side) => [...curves[side]].reverse().find((m) => m.lotse_kl !== undefined)?.lotse_kl ?? null), low: true, kl: true, text: (v: number) => num(v) }
		].filter((row) => row.values.some((v) => v !== null));
	});
	// Eval losses say which step did better only when both were measured on the same data.
	const wins = (row: { values: (number | null)[]; low: boolean | null }, i: number) => {
		const [x, y] = [row.values[i], row.values[1 - i]];
		// The KL says which forgot less only when both measured it on the same reference text.
		const same = 'kl' in row ? !!data?.a.lotse?.reference && data?.a.lotse?.reference === data?.b.lotse?.reference : data?.same.datasets;
		return row.low && same && x !== null && y !== null && x < y;
	};
	const shown = (v: unknown) => (v === null || v === undefined ? 'not set' : typeof v === 'object' ? JSON.stringify(v) : String(v));
	// Lotse: one row per slot and one for the reference text, where the two steps differ (LTS-8).
	$effect(() => { if (data?.a.lotse || data?.b.lotse) void loadLotse(); });
	const lotseRows = $derived.by(() => {
		const m = lotseState.manifest;
		if (!data || !m || (!data.a.lotse && !data.b.lotse)) return [];
		const [x, y] = [slotRows(data.a.lotse, m), slotRows(data.b.lotse, m)];
		const rows = Object.keys(x).filter((k) => x[k] !== y[k]).map((k) => ({ name: `Lotse · ${k}`, a: x[k], b: y[k] }));
		const ref = (r: ComparedRun) => r.lotse?.reference_name ?? r.lotse?.reference ?? 'not set';
		if (ref(data.a) !== ref(data.b)) rows.push({ name: 'Lotse · reference text', a: ref(data.a), b: ref(data.b) });
		return rows;
	});
	// The training backend (LTS-11): a row and a note when the two steps were trained by different backends.
	const trainedBy = $derived.by(() => {
		const row = data?.arguments.find((x) => x.name === 'lotse_backend');
		const by = (r: ComparedRun) => runLotse(r, lotseState.manifest)?.trainedBy ?? backendTitle(String(r.lotse?.backend || DEFAULT_BACKEND), lotseState.manifest);
		return data && row ? { a: by(data.a), b: by(data.b) } : null;
	});
	const optionText = (r: Run) => `${r.id} · ${r.title ?? runTitle(r)} · ${[r.owner?.name ?? '', r.project != null ? projectName(r.project) : '', runDetail(r)].filter(Boolean).join(' · ')}`;
	$effect(() => { app.title = ready ? `Compare ${a} and ${b}` : 'Compare'; });
</script>

<div class="page">
	<div class="row"><h1>Compare trainings</h1><Info topic="page.compare" /></div>
	<div class="card row wrap" data-testid="compare-pick">
		{#each ['a', 'b'] as const as side}
			{@const value = side === 'a' ? a : b}
			{@const offered = choices.filter((r) => matches(find[side], optionText(r)) || String(r.id) === value)}
			<div class="pick"><label class="field"><span>Training {side.toUpperCase()}</span>
				<select {value} data-testid="compare-{side}" onchange={(e) => choose(side, e.currentTarget.value)}>
					{#if !choices.some((r) => String(r.id) === value)}<option {value}>{value || 'Choose a training step'}</option>{/if}
					{#each offered as r (r.id)}<option value={String(r.id)}>{optionText(r)}</option>{/each}
				</select></label>
				<FilterField bind:value={find[side]} noun="steps" total={choices.length} found={choices.filter((r) => matches(find[side], optionText(r))).length} />
			</div>
		{/each}
	</div>
	{#if !ready}
		<p class="muted" role="status" data-testid="compare-hint">{a && a === b ? 'Choose two different training steps.' : 'Choose two training steps that have started.'}</p>
	{:else if !data}
		<Loading {loader} back={{ href: '#/jobs', text: 'All jobs' }} skeleton={{ kind: 'cards', rows: 2, columns: 2, lines: 3 }} />
	{:else}
		<div class="sides">
			{#each [data.a, data.b] as r, i (i)}
				{@const ran = runLotse(r, lotseState.manifest)}
				<div class="card side" data-testid="compare-side">
					<div class="row"><strong class="grow"><span class={i ? 'b' : 'a'}>{i ? 'B' : 'A'}</span> <a href="#/jobs/{r.id}">{r.title ?? r.recipe ?? r.id}</a></strong><span class="pill {r.status}">{r.status}</span></div>
					<div class="small muted">Job <span class="mono">{r.id}</span> · {when(r.created)}</div>
					<div class="small">Model <span class="mono" title={r.model}>{r.model?.split('/').slice(-2).join('/') ?? 'unknown'}</span></div>
					<div class="small" title={(r.datasets ?? []).map((d) => d.name).join('\n')}>Data {datasetNames(r.datasets) || 'unknown'}</div>
					{#if data.a.lotse || data.b.lotse}<div class="small" data-testid="compare-lotse">Lotse {ran?.text ?? 'none'}{#if ran && ran.backend !== DEFAULT_BACKEND}{' '}<span class="muted">· trained by {ran.trainedBy}</span>{/if}</div>{/if}
					{#if r.notes}<div class="small notes">{r.notes}</div>{/if}
				</div>
			{/each}
		</div>
		{#if trainedBy}<p class="small warn" role="status" data-testid="compare-backend-differs">Different backends: loss and speed are not directly comparable.</p>{/if}
		{#if !data.same.datasets}<p class="small warn" role="status" data-testid="compare-data-differs">The two steps trained on different data. Their losses are measured on different rows, so a lower one does not mean a better model. Evaluate both on the same dataset for that.</p>{/if}
		<div class="card">
			<h2>Curves</h2>
			{#if charts.length}
				<div class="charts" data-testid="compare-charts">
					{#each charts as c (c.title)}<Chart title={c.title} points={c.points} marks={c.marks} format={c.format} {names} height={190} />{/each}
				</div>
			{:else}<p class="small muted">No logged values yet.</p>{/if}
		</div>
		{#if finals.length}
			<div class="card flush">
				<table data-testid="compare-finals">
					<thead><tr><th>Result</th><th>A · {a}</th><th>B · {b}</th></tr></thead>
					<tbody>
						{#each finals as row (row.name)}
							<tr><td>{row.name}</td>{#each row.values as v, i}<td>{v === null ? 'none' : row.text(v)}{#if wins(row, i)} <span class="pill succeeded">better</span>{/if}</td>{/each}</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{/if}
		<div class="card flush">
			<table data-testid="compare-arguments">
				<thead><tr><th>Setting that differs</th><th>A · {a}</th><th>B · {b}</th></tr></thead>
				<tbody>
					{#if !data.same.recipe}<tr><td>Recipe</td><td>{shown(data.a.recipe)}</td><td>{shown(data.b.recipe)}</td></tr>{/if}
					{#if !data.same.model}<tr><td>Model</td><td class="mono cell">{shown(data.a.model)}</td><td class="mono cell">{shown(data.b.model)}</td></tr>{/if}
					{#if trainedBy}<tr data-testid="compare-backend"><td>Trained by</td><td class="cell">{trainedBy.a}</td><td class="cell">{trainedBy.b}</td></tr>{/if}
					{#each data.arguments.filter((x) => x.name !== 'lotse_backend') as row (row.name)}
						<tr><td title={row.name}>{label(row.name)}</td><td class="mono cell">{shown(row.a)}</td><td class="mono cell">{shown(row.b)}</td></tr>
					{/each}
					{#each lotseRows as row (row.name)}
						<tr data-testid="compare-lotse-row"><td>{row.name}</td><td class="cell">{row.a}</td><td class="cell">{row.b}</td></tr>
					{/each}
					{#if data.same.recipe && data.same.model && !data.arguments.some((x) => x.name !== 'lotse_backend') && !lotseRows.length && !trainedBy}<tr><td colspan="3" class="muted">Both steps used the same settings.</td></tr>{/if}
				</tbody>
			</table>
		</div>
	{/if}
</div>

<style>
	.pick { flex: 1 1 260px; min-width: 0; }
	.sides { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr)); gap: 12px; }
	.side { display: grid; gap: 4px; align-content: start; }
	.side .a { color: var(--accent); } .side .b { color: var(--warn); }
	.side, .cell { overflow-wrap: anywhere; }
	.notes { white-space: pre-wrap; background: var(--bg-sunk); border-radius: 8px; padding: 6px 8px; }
	.charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 18px 24px; margin-top: 10px; }
	.warn { color: var(--warn); }
	p { margin: 0; }
	th, td { width: 33%; }
</style>
