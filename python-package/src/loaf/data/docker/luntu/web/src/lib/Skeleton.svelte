<script lang="ts" module>
	/** The shape of what is loading. `table`: rows of cells under `head`, one per entry of `cols` (a width in px, 0 for
	 *  an empty cell). `cards`: `rows` cards in `columns` columns with `lines` bars each. `stats`: `rows` small value
	 *  cards side by side. `lines`: `rows` bars of text. `block`: one area of `height` px, for a chart or a log. */
	export type SkeletonShape = {
		kind?: 'table' | 'cards' | 'stats' | 'lines' | 'block';
		head?: string[];
		cols?: number[];
		rows?: number;
		columns?: number;
		lines?: number;
		height?: number;
	};
</script>

<script lang="ts">
	// Gray placeholders in the shape of data that is still on its way (RUI-13 theme colors). Screen readers and the browser
	// walk read the hidden "Loading..." text (none with an empty `label`); the placeholders fade in after a moment, so that
	// a quick answer does not flicker.
	let { kind = 'lines', head = [], cols = [160, 80, 80], rows = 3, columns = 1, lines = 2, height = 120,
		label = 'Loading...', testid, now = false }: SkeletonShape & { label?: string; testid?: string; now?: boolean } = $props();
	// Names of a list differ in length; the other cells barely.
	const width = (w: number, i: number) => (w >= 100 ? w - 18 + ((i * 29) % 54) : w);
	const BARS = [100, 88, 94, 72, 82];
</script>

<div class="skeleton-area" aria-busy="true" data-testid={testid}>
	{#if label}<span class="sr muted" role="status">{label}</span>{/if}
	<div class="skeleton-in" class:now aria-hidden="true">
		{#if kind === 'table'}
			<div class="card flush">
				<table class="mid">
					{#if head.length}<thead><tr>{#each head as h, j (j)}<th>{h}</th>{/each}</tr></thead>{/if}
					<tbody>
						{#each Array(rows) as _, i (i)}
							<tr>{#each cols as c, j (j)}<td>{#if c}<span class="skeleton" style="width:{width(c, i)}px"></span>{/if}</td>{/each}</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{:else if kind === 'cards' || kind === 'stats'}
			<div class="grid" class:stats={kind === 'stats'} style={kind === 'cards' ? `--columns:${columns}` : undefined}>
				{#each Array(rows) as _, i (i)}
					<div class="card bars">
						{#if kind === 'stats'}
							<span class="skeleton small-bar" style="width:{55 + ((i * 17) % 30)}%"></span>
							<span class="skeleton" style="width:{35 + ((i * 23) % 30)}%"></span>
						{:else}
							<span class="skeleton title" style="width:{38 + ((i * 19) % 24)}%"></span>
							{#each Array(lines) as _, k (k)}<span class="skeleton" style="width:{BARS[(i + k + 1) % BARS.length]}%"></span>{/each}
						{/if}
					</div>
				{/each}
			</div>
		{:else if kind === 'block'}
			<span class="skeleton block" style="height:{height}px"></span>
		{:else}
			<div class="bars">{#each Array(rows) as _, i (i)}<span class="skeleton" style="width:{BARS[i % BARS.length]}%"></span>{/each}</div>
		{/if}
	</div>
</div>

<style>
	.skeleton-area { min-width: 0; }
	.bars { display: grid; gap: 10px; }
	.grid { display: grid; gap: 12px; grid-template-columns: repeat(var(--columns, 1), minmax(0, 1fr)); }
	.grid.stats { grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); }
	.stats .bars { gap: 8px; }
	.small-bar { height: 10px; }
	.title { height: 16px; }
	.block { display: block; width: 100%; border-radius: 12px; }
	@media (max-width: 800px) { .grid { grid-template-columns: minmax(0, 1fr); } .grid.stats { grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); } }
</style>
