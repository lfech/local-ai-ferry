<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { Run } from './api';
	import { projectName } from './app.svelte';
	import { datasetNames } from './collections';
	import { runTitle, when } from './util';
	import Icon from './Icon.svelte';
	import Owner from './Owner.svelte';

	// One training step in a list of steps: what it was, a summary, its buttons, and below them what it holds when unfolded.
	let { run, number, summary, open, ontoggle, actions, always, children }: {
		run: Run; number?: number; summary: string; open: boolean; ontoggle: () => void; actions?: Snippet; always?: Snippet; children?: Snippet;
	} = $props();
	const model = $derived(run.model?.split('/').pop() || '—');
	const data = $derived(datasetNames(run.datasets) || '—');
	const everyData = $derived((run.datasets ?? []).map((d) => d.name).join('\n'));
	const training = $derived(run.project != null ? projectName(run.project) : '');
</script>

<section class="card run-block" data-testid="run-block" data-run-id={run.id}>
	<div class="head">
		<button class="toggle" type="button" aria-expanded={open} disabled={!children} data-testid="run-block-toggle" onclick={ontoggle}>
			<span class="chev" class:open class:none={!children}><Icon name="chevron" /></span>
			<span class="what">
				<strong>{number ? `Step ${number}: ` : ''}{runTitle(run)}{#if run.title && run.title !== runTitle(run)}{' '}<span class="muted">· {run.title}</span>{/if}</strong>
				<span class="small muted">{summary}</span>
			</span>
		</button>
		{@render actions?.()}
	</div>
	<div class="small muted meta">{#if run.owner}<Owner item={run} />{' '}{/if}{#if training}<a href="#/trainings/{run.project}">{training}</a>{' · '}{/if}<a href="#/jobs/{run.id}">Job <span class="mono">{run.id}</span></a> · {when(run.created)} · Model <span class="mono">{model}</span> · Data <span title={everyData}>{data}</span></div>
	{@render always?.()}
	{#if open && children}{@render children()}{/if}
</section>

<style>
	.run-block { display: grid; gap: 6px; grid-template-columns: minmax(0, 1fr); padding: 8px 14px 10px; }
	.head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
	.toggle { flex: 1 1 260px; min-width: 0; display: flex; align-items: center; gap: 8px; border: 0; border-radius: 8px; background: none; padding: 4px 0; font: inherit; color: inherit; text-align: left; cursor: pointer; }
	.toggle:disabled { cursor: default; }
	.toggle:hover:not(:disabled) strong { color: var(--accent); }
	.what { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 10px; }
	.chev { display: flex; color: var(--muted); transition: transform 0.15s; }
	.none { visibility: hidden; }
	.chev.open { transform: rotate(90deg); }
	.meta { padding-left: 24px; overflow-wrap: anywhere; }
	@media (prefers-reduced-motion: reduce) { .chev { transition: none; } }
</style>
