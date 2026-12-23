<script lang="ts">
	import { STAGES, type Stage } from './api';

	type Tone = 'ok' | 'warn' | 'bad' | 'running' | 'idle';
	interface StageInfo {
		tone: Tone;
		progress: number;
		running: boolean;
		minimal: string;
		details: string[];
	}

	// `current` is the project's detected stage; `view` is the panel shown; `expanded` is the stage whose info field is open.
	let { current, view, onselect, info, expanded = null, oninfo }: {
		current: Stage;
		view: Stage;
		onselect: (s: Stage) => void;
		info: Record<Stage, StageInfo>;
		expanded?: Stage | null;
		oninfo: (s: Stage) => void;
	} = $props();
	const names: Record<Stage, string> = { data: 'Data', train: 'Train', evaluate: 'Evaluate', release: 'Release' };
	const at = $derived(STAGES.indexOf(current));
	function mark(stage: StageInfo) {
		if (stage.running) return '…';
		if (stage.tone === 'ok') return '✓';
		if (stage.tone === 'warn') return '!';
		if (stage.tone === 'bad') return '×';
		return '';
	}
</script>

<ol class="stepper" aria-label="Training stages" data-help="training.stages">
	{#each STAGES as s, i}
		<li class:done={i < at} class:now={i === at} class:view={s === view} class:ok={info[s].tone === 'ok'}
			class:warn={info[s].tone === 'warn'} class:bad={info[s].tone === 'bad'} class:idle={info[s].tone === 'idle'}
			class:running={info[s].running}>
			<button class="info-btn" data-testid="stage-info-{s}" aria-label="About {names[s]}"
				aria-expanded={expanded === s} onclick={() => oninfo(s)}>
				<span class="info-mark" aria-hidden="true">i</span>
			</button>
			<button class="stage" data-testid="stage-{s}" data-help="training.{s}" onclick={() => onselect(s)} aria-current={i === at ? 'step' : undefined}>
				<span class="name">{names[s]}</span>
				<span class="dot" aria-hidden="true">{mark(info[s])}</span>
			</button>
			{#if s !== 'release'}
				<span class="track" aria-hidden="true"><i style:width="{Math.round(Math.min(1, Math.max(0, info[s].progress)) * 100)}%"></i></span>
			{/if}
		</li>
	{/each}
</ol>

<style>
	.stepper { list-style: none; margin: 0; padding: 0; display: flex; align-items: center; gap: 4px; }
	li { --tone: var(--muted); position: relative; display: flex; align-items: center; flex: 1; min-width: 0; }
	li:last-child { flex: 0 0 auto; }
	li.ok { --tone: var(--ok); }
	li.warn { --tone: var(--warn); }
	li.bad { --tone: var(--bad); }
	li.idle { --tone: transparent; }
	.track { flex: 1; min-width: 18px; height: 6px; margin: 0 6px; border-radius: 3px; overflow: hidden; background: var(--line); }
	.track i { display: block; height: 100%; border-radius: 3px; background: var(--tone); transition: width 0.3s; }
	li.running .track i { background: var(--muted); }
	button.stage { display: flex; align-items: center; gap: 8px; background: none; border: 0; padding: 4px 6px; border-radius: 8px; cursor: pointer; color: var(--muted); }
	button.stage:hover { background: var(--bg-hover); }
	.info-btn { display: grid; place-items: center; width: 22px; height: 22px; margin-right: 2px; padding: 0; background: none; border: 0; border-radius: 50%; cursor: pointer; color: var(--muted); flex: none; }
	.info-btn:hover, .info-btn[aria-expanded='true'] { background: var(--bg-hover); color: var(--text); }
	.info-mark { width: 16px; height: 16px; border: 1.5px solid currentColor; border-radius: 50%; display: grid; place-items: center; font: italic 700 11px/1 Georgia, 'Times New Roman', serif; }
	.dot { width: 22px; height: 22px; border-radius: 50%; border: 2px solid var(--line); display: grid; place-items: center; font-size: 13px; font-weight: 700; line-height: 1; color: var(--muted); flex: none; }
	.ok .dot { border-color: var(--ok); color: var(--ok); background: color-mix(in srgb, var(--ok) 14%, var(--bg-card)); }
	.warn .dot { border-color: var(--warn); color: var(--warn); background: color-mix(in srgb, var(--warn) 14%, var(--bg-card)); }
	.bad .dot { border-color: var(--bad); color: var(--bad); background: color-mix(in srgb, var(--bad) 14%, var(--bg-card)); }
	.running .dot { border-color: var(--muted); color: var(--muted); background: color-mix(in srgb, var(--muted) 14%, var(--bg-card)); }
	.now button.stage, .done button.stage { color: var(--text); }
	.view .name { font-weight: 700; text-decoration: underline; text-underline-offset: 5px; text-decoration-color: var(--accent); }
	li.running .track i { background: repeating-linear-gradient(135deg, var(--muted) 0 7px, color-mix(in srgb, var(--muted) 45%, transparent) 7px 14px); background-size: 20px 20px; animation: copy-progress 0.8s linear infinite; }
	@keyframes copy-progress { from { background-position: 0 0; } to { background-position: 20px 0; } }
	@media (prefers-reduced-motion: reduce) { li.running .track i { animation: none; background: var(--muted); } }
	@media (max-width: 560px) { .name { display: none; } .view .name { display: inline; } .stepper { gap: 0; } li { flex: 1 0 auto; } .track { min-width: 8px; margin: 0 2px; } }
</style>
