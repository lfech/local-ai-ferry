<script lang="ts">
	// A command result in the Activity table: two lines at most, with [...] opening the full command popup when clipped.
	let { text, href }: { text: string; href: string } = $props();
	let el = $state<HTMLDivElement | null>(null);
	let clipped = $state(false);
	$effect(() => {
		const content = text;
		if (!el || content === undefined) return;
		const measure = () => {
			if (el) clipped = el.scrollHeight > el.clientHeight + 1;
		};
		measure();
		const observer = new ResizeObserver(measure);
		observer.observe(el);
		return () => observer.disconnect();
	});
</script>

<div class="result-text" class:clamp={clipped} bind:this={el}>{text}</div>
{#if clipped}<a class="result-more" {href} data-testid="activity-result-more">[...]</a>{/if}

<style>
	.result-text {
		display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden;
		white-space: pre-line; overflow-wrap: anywhere;
	}
	.result-more { display: inline-block; margin-top: 2px; font-weight: 600; }
</style>
