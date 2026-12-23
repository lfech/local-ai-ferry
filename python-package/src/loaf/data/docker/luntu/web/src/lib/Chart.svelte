<script lang="ts">
	// One small line chart of a training value over steps, drawn at real pixel size: the width is measured, so text and
	// strokes never scale. Optional markers show a second value (the evaluation) at its own steps.
	type Point = { step: number; value: number };

	let {
		title,
		points,
		marks = [],
		markLabel = 'eval',
		names,
		format = (v: number) => String(Number(v.toPrecision(3))),
		height = 150,
		zero = false
	}: {
		title: string;
		points: Point[];
		marks?: Point[];
		markLabel?: string;
		names?: [string, string]; // two runs: points and marks are the same value of each, and the legend names them
		format?: (v: number) => string;
		height?: number;
		zero?: boolean; // keep 0 in the range (accuracy, memory, speed)
	} = $props();

	const padT = 10, padB = 24, padR = 12;
	let width = $state(0);

	/** Rounded tick values (1, 2 or 5 times a power of ten) that cover lo..hi with about `count` steps. */
	function ticks(lo: number, hi: number, count: number): number[] {
		if (!(hi > lo)) return [lo];
		const raw = (hi - lo) / count;
		const base = 10 ** Math.floor(Math.log10(raw));
		const step = ([1, 2, 5, 10].find((m) => m * base >= raw) ?? 10) * base;
		const out: number[] = [];
		for (let t = Math.ceil(lo / step - 1e-9) * step; t <= hi + step * 1e-9; t += step) out.push(+t.toPrecision(12));
		return out;
	}

	const all = $derived([...points, ...marks]);
	const x0 = $derived(Math.min(...all.map((p) => p.step)));
	const x1 = $derived(Math.max(...all.map((p) => p.step)));
	// The y range: the data with 8 % room around it (and 0 when asked), widened to the outer ticks.
	const y = $derived.by(() => {
		let lo = Math.min(...all.map((p) => p.value)), hi = Math.max(...all.map((p) => p.value));
		if (zero) lo = Math.min(lo, 0);
		if (hi === lo) (lo -= Math.abs(lo) * 0.1 || 1), (hi += Math.abs(hi) * 0.1 || 1);
		const room = (hi - lo) * 0.08;
		if (!zero || lo !== 0) lo -= room;
		hi += room;
		const t = ticks(lo, hi, 5);
		const step = t.length > 1 ? t[1] - t[0] : 1;
		return { lo: Math.min(lo, t[0]), hi: Math.max(hi, t.at(-1)! + (t.length > 1 ? 0 : step)), ticks: t };
	});
	const yLabels = $derived(y.ticks.map(format));
	const padL = $derived(Math.max(...yLabels.map((s) => s.length)) * 6.2 + 14);
	const inner = $derived(Math.max(40, width - padL - padR));
	const xTicks = $derived(x1 > x0 ? ticks(x0, x1, Math.max(2, Math.min(7, Math.floor(inner / 60)))) : [x0]);
	const sx = (s: number) => padL + (x1 === x0 ? 0.5 : (s - x0) / (x1 - x0)) * inner;
	const sy = (v: number) => padT + (1 - (v - y.lo) / (y.hi - y.lo)) * (height - padT - padB);
	const line = $derived(points.map((p) => `${sx(p.step).toFixed(1)},${sy(p.value).toFixed(1)}`).join(' '));
	const markLine = $derived(marks.map((p) => `${sx(p.step).toFixed(1)},${sy(p.value).toFixed(1)}`).join(' '));
	// Dots of a long series would merge into a band: the line alone shows it, and the cursor marks the value.
	const dots = $derived(points.length * 9 <= inner);
	const markDots = $derived(!names || marks.length * 11 <= inner);
	const nearest = (list: Point[], step: number) => list.reduce<Point | null>((best, p) => (!best || Math.abs(p.step - step) < Math.abs(best.step - step) ? p : best), null);
	let hover = $state<number | null>(null);

	function move(e: PointerEvent) {
		const x = e.clientX - (e.currentTarget as SVGElement).getBoundingClientRect().left;
		let best = 0, d = Infinity;
		points.forEach((p, i) => {
			const dx = Math.abs(sx(p.step) - x);
			if (dx < d) ((d = dx), (best = i));
		});
		hover = best;
	}
</script>

<figure>
	<figcaption>{title}{#if names}<span class="legend"><i class="a"></i>{names[0]}<i class="b"></i>{names[1]}</span>{/if}</figcaption>
	<div class="plot" bind:clientWidth={width} style="height:{height}px">
		{#if all.length === 0}
			<div class="empty muted small">Appears once training logs it.</div>
		{:else if width > 0}
			<svg {width} {height} role="img" aria-label="{title} over steps" onpointermove={move} onpointerleave={() => (hover = null)}>
				{#each y.ticks as t, i}
					<line class="grid" x1={padL} x2={padL + inner} y1={sy(t)} y2={sy(t)} />
					<text class="ax" x={padL - 6} y={sy(t) + 3.5} text-anchor="end">{yLabels[i]}</text>
				{/each}
				{#each xTicks as t}
					<text class="ax" x={sx(t)} y={height - 7} text-anchor={xTicks.length > 1 && t === xTicks[0] ? 'start' : xTicks.length > 1 && t === xTicks.at(-1) ? 'end' : 'middle'}>{t}</text>
				{/each}
				{#if points.length > 1}<polyline class="series" points={line} />{/if}
				{#if dots || points.length === 1}{#each points as p (p.step)}<circle class="dot" cx={sx(p.step)} cy={sy(p.value)} r="3" />{/each}{/if}
				{#if marks.length > 1}<polyline class="marks" class:run={!!names} points={markLine} />{/if}
				{#each markDots ? marks : [] as m (m.step)}<circle class="mark" cx={sx(m.step)} cy={sy(m.value)} r="4"><title>{markLabel} {format(m.value)} at step {m.step}</title></circle>{/each}
				{#if hover !== null && points[hover]}
					{@const p = points[hover]}
					{@const other = names ? nearest(marks, p.step) : null}
					{@const label = `step ${p.step}  ${format(p.value)}${other ? `  |  ${format(other.value)}` : ''}`}
					<line class="cursor" x1={sx(p.step)} x2={sx(p.step)} y1={padT} y2={height - padB} />
					<circle class="dot" cx={sx(p.step)} cy={sy(p.value)} r="4" />
					<text class="tip" x={Math.min(Math.max(sx(p.step) + 8, padL), width - label.length * 6.4 - 4)} y={padT + 9}>{label}</text>
				{/if}
			</svg>
		{/if}
	</div>
</figure>

<style>
	figure { margin: 0; min-width: 0; }
	figcaption { font-size: 12px; color: var(--muted); margin-bottom: 4px; }
	.plot { width: 100%; min-width: 0; overflow: hidden; }
	svg { display: block; touch-action: none; }
	.empty { height: 100%; display: grid; place-items: center; background: var(--bg-sunk); border-radius: 8px; }
	.grid { stroke: var(--line); stroke-width: 1; }
	.ax { fill: var(--muted); font-size: 10.5px; font-family: var(--mono); }
	.series { fill: none; stroke: var(--accent); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
	.dot { fill: var(--accent); }
	.marks { fill: none; stroke: var(--warn); stroke-width: 1.5; stroke-dasharray: 4 3; opacity: 0.7; }
	.marks.run { opacity: 1; stroke-width: 2; }
	.legend { float: right; display: inline-flex; align-items: center; gap: 5px; }
	.legend i { width: 16px; height: 0; border-top: 2px solid var(--accent); }
	.legend i.b { border-top: 2px dashed var(--warn); margin-left: 8px; }
	.mark { fill: var(--bg-card); stroke: var(--warn); stroke-width: 2; }
	.cursor { stroke: var(--muted); stroke-dasharray: 3 3; }
	.tip { fill: var(--text); font-size: 11px; font-family: var(--mono); paint-order: stroke; stroke: var(--bg-card); stroke-width: 3px; }
</style>
