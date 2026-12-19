<script lang="ts">
	import { STAGES, type Stage } from './api';

	// `current` is the project's detected stage; `view` is the panel shown.
	let { current, view, onselect }: { current: Stage; view: Stage; onselect: (s: Stage) => void } = $props();
	const names: Record<Stage, string> = { data: 'Data', train: 'Train', evaluate: 'Evaluate', release: 'Release' };
	const at = $derived(STAGES.indexOf(current));
</script>

<ol class="stepper" aria-label="Training stages">
	{#each STAGES as s, i}
		<li class:done={i < at} class:now={i === at} class:view={s === view}>
			<button data-testid="stage-{s}" onclick={() => onselect(s)} aria-current={i === at ? 'step' : undefined}>
				<span class="dot" aria-hidden="true">{#if i < at}&#10003;{/if}</span>
				<span class="name">{names[s]}</span>
			</button>
		</li>
	{/each}
</ol>

<style>
	.stepper { list-style: none; margin: 0; padding: 0; display: flex; align-items: center; }
	li { display: flex; align-items: center; flex: 1; }
	li:last-child { flex: 0 0 auto; }
	li:not(:last-child)::after { content: ''; flex: 1; height: 2px; margin: 0 10px; background: var(--line); }
	li.done:not(:last-child)::after { background: var(--accent); }
	button { display: flex; align-items: center; gap: 8px; background: none; border: 0; padding: 4px 6px; border-radius: 8px; cursor: pointer; color: var(--muted); }
	button:hover { background: var(--bg-hover); }
	.dot { width: 22px; height: 22px; border-radius: 50%; border: 2px solid var(--line); display: grid; place-items: center; font-size: 12px; color: var(--accent-ink); flex: none; }
	.done .dot { background: var(--accent); border-color: var(--accent); }
	.now .dot { border-color: var(--accent); background: radial-gradient(circle, var(--accent) 0 40%, transparent 45%); }
	.now button, .done button { color: var(--text); }
	.view .name { font-weight: 700; text-decoration: underline; text-underline-offset: 5px; text-decoration-color: var(--accent); }
	@media (max-width: 560px) { .name { display: none; } .view .name { display: inline; } }
</style>
