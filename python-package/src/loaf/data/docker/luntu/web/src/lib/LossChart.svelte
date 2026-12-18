<script lang="ts">
	import type { Metric } from './api';
	import { num } from './util';

	let { metrics, height = 150 }: { metrics: Metric[]; height?: number } = $props();

	const W = 760;
	const padL = 42, padR = 10, padT = 10, padB = 22;
	const pts = $derived(metrics.filter((m) => typeof m.loss === 'number' && isFinite(m.loss)));
	const evals = $derived(
		metrics.filter((m) => m.eval && typeof m.eval.eval_loss === 'number').map((m) => ({ step: m.step, loss: m.eval!.eval_loss }))
	);
	const all = $derived([...pts.map((p) => ({ step: p.step, loss: p.loss as number })), ...evals]);
	const x0 = $derived(Math.min(...all.map((p) => p.step)));
	const x1 = $derived(Math.max(...all.map((p) => p.step)));
	const lo = $derived(Math.min(...all.map((p) => p.loss)));
	const hi = $derived(Math.max(...all.map((p) => p.loss)));
	const sx = (s: number) => padL + (x1 === x0 ? 0.5 : (s - x0) / (x1 - x0)) * (W - padL - padR);
	const sy = (l: number) => padT + (hi === lo ? 0.5 : 1 - (l - lo) / (hi - lo)) * (height - padT - padB);
	const line = $derived(pts.map((p) => `${sx(p.step).toFixed(1)},${sy(p.loss as number).toFixed(1)}`).join(' '));
	let hover = $state<number | null>(null);

	function move(e: PointerEvent) {
		const r = (e.currentTarget as SVGElement).getBoundingClientRect();
		const x = ((e.clientX - r.left) / r.width) * W;
		let best = 0, d = Infinity;
		pts.forEach((p, i) => {
			const dx = Math.abs(sx(p.step) - x);
			if (dx < d) { d = dx; best = i; }
		});
		hover = best;
	}
</script>

{#if all.length === 0}
	<div class="empty muted small" style="height:{height}px">Loss appears here once training logs its first steps.</div>
{:else}
	<svg viewBox="0 0 {W} {height}" role="img" aria-label="Training loss over steps" onpointermove={move} onpointerleave={() => (hover = null)}>
		<line class="grid" x1={padL} x2={W - padR} y1={sy(hi)} y2={sy(hi)} />
		<line class="grid" x1={padL} x2={W - padR} y1={sy(lo)} y2={sy(lo)} />
		<text class="ax" x={padL - 6} y={sy(hi) + 4} text-anchor="end">{num(hi)}</text>
		<text class="ax" x={padL - 6} y={sy(lo) + 4} text-anchor="end">{num(lo)}</text>
		<text class="ax" x={padL} y={height - 5}>step {x0}</text>
		<text class="ax" x={W - padR} y={height - 5} text-anchor="end">{x1}</text>
		<polyline class="loss" points={line} />
		{#each evals as e}<circle class="ev" cx={sx(e.step)} cy={sy(e.loss)} r="3.5"><title>eval loss {num(e.loss)} at step {e.step}</title></circle>{/each}
		{#if hover !== null && pts[hover]}
			{@const p = pts[hover]}
			<line class="cursor" x1={sx(p.step)} x2={sx(p.step)} y1={padT} y2={height - padB} />
			<circle class="pt" cx={sx(p.step)} cy={sy(p.loss as number)} r="3.5" />
			<text class="tip" x={Math.min(sx(p.step) + 6, W - 110)} y={padT + 10}>step {p.step}  loss {num(p.loss)}</text>
		{/if}
	</svg>
{/if}

<style>
	svg { width: 100%; height: auto; display: block; touch-action: none; }
	.empty { display: grid; place-items: center; background: var(--bg-sunk); border-radius: 8px; }
	.grid { stroke: var(--line); stroke-dasharray: 3 3; }
	.ax { fill: var(--muted); font-size: 9px; font-family: var(--mono); }
	.loss { fill: none; stroke: var(--accent); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
	.ev { fill: var(--bg-card); stroke: var(--warn); stroke-width: 2; }
	.cursor { stroke: var(--muted); }
	.pt { fill: var(--accent); }
	.tip { fill: var(--text); font-size: 10px; font-family: var(--mono); }
</style>
