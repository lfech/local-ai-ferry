<script lang="ts">
	// The parts of a page that is worked from top to bottom, with a way to each of them.
	let { label, parts }: { label: string; parts: { id: string; text: string; count?: number }[] } = $props();
	const go = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
</script>

<nav class="rail" aria-label={label} data-testid="rail">
	{#each parts as p, i (p.id)}
		{#if i}<span class="to" aria-hidden="true">→</span>{/if}
		<button type="button" onclick={() => go(p.id)}><span class="no" aria-hidden="true">{i + 1}</span>{p.text}{#if p.count !== undefined}<span class="muted small">{p.count}</span>{/if}</button>
	{/each}
</nav>

<style>
	.rail { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 6px; }
	button { display: inline-flex; align-items: center; gap: 7px; border: 1px solid var(--line); border-radius: 99px; background: var(--bg-card); padding: 4px 12px 4px 5px; font: inherit; color: inherit; cursor: pointer; }
	button:hover { background: var(--bg-hover); }
	.no { width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; font-size: 11px; font-weight: 700; background: var(--bg-sunk); color: var(--accent); }
	.to { color: var(--muted); }
</style>
