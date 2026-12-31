<script lang="ts">
	import { mayOpen } from './app.svelte';
	import {
		backendId, backendProblem, backendView, choiceMarks, defaultBackend, explainLotse, lotseOn, needsLotse, needsReference, OFF_TEXT,
		showsBackend, summaryText, type LotseChoice, type LotseManifest
	} from './lotse.svelte';
	import { offerFor } from './offers';

	// The quiet Lotse line of a training step and of a preset's command tab (W1, W2, B2): the training backend as a pill
	// (left out for MS-SWIFT while no other backend is ready), the chosen modules in loop order, the reference text, the
	// marks, Change… and an i. A chosen backend that is not available stays chosen: the line names why, offers the page
	// that can change it and *Train on MS-SWIFT*, which is the user's own click. It only shows; the panel edits.
	let { manifest, choice, reference, testid = 'step-lotse', onchange, onplain }: {
		manifest: LotseManifest;
		choice: LotseChoice;
		reference: string | null; // the reference text's name, null when it is not chosen or no longer here
		testid?: string;
		onchange: () => void;
		onplain?: () => void; // moves the step back to the default backend (Train on MS-SWIFT)
	} = $props();

	const summary = $derived(summaryText(choice, manifest));
	const marks = $derived(choiceMarks(choice, manifest));
	const reads = $derived(needsReference(choice, manifest));
	const on = $derived(lotseOn(manifest));
	const backend = $derived(backendView(backendId(choice, manifest), manifest));
	const fallback = $derived(backendView(defaultBackend(manifest), manifest));
	const pill = $derived(showsBackend(choice, manifest));
	const problem = $derived(backendProblem(choice, manifest));
	const offer = $derived(problem ? offerFor(problem) : null);
	const plain = $derived(!summary && backend.id === fallback.id);
</script>

<div class="wrap" data-testid={testid} data-backend={backend.id}>
	<div class="lotse" data-help="step.advanced">
		<span class="label">Lotse</span>
		{#if pill}<span class="pill backend" class:bad={!!problem} data-testid="{testid}-backend">{backend.title}{problem ? ': not available' : ''}</span>{/if}
		{#if backend.stage === 'experimental' && pill}<span class="pill exp">experimental</span>{/if}
		<span class="what" data-testid="{testid}-summary" class:plain={!summary}>
			{summary || (plain ? 'Plain MS-SWIFT' : 'No modules')}{#if summary && reads}
				{' '}{#if reference}<span class="muted">on</span> {reference}{:else}<span class="need" data-testid="{testid}-reference-missing">reference text: choose one</span>{/if}{/if}
		</span>
		{#if marks.experimental}<span class="pill exp">experimental</span>{/if}
		{#if marks.plugin}<span class="pill plugin">Admin plugin</span>{/if}
		{#if !on}<span class="pill off" data-testid="{testid}-off" title={OFF_TEXT}>off on this server</span>{/if}
		<span class="spacer"></span>
		<button class="btn" type="button" data-testid="{testid}-change" aria-haspopup="dialog" onclick={onchange}>{needsLotse(choice, manifest) ? 'Change…' : 'Choose…'}</button>
		<button class="info" type="button" aria-haspopup="dialog" aria-label="What is this? Lotse" title="What is this?" onclick={(e) => explainLotse('step.lotse', e.currentTarget)}><span aria-hidden="true">i</span></button>
	</div>
	{#if problem}
		<div class="unavailable small" data-testid="{testid}-unavailable">
			<span class="err" role="alert">✕ {problem}</span>
			{#if offer?.kind === 'images' && mayOpen('images')}<a class="btn" href="#/system/images">Open Images</a>
			{:else if offer?.kind === 'config' && mayOpen('config')}<a class="btn" href="#/system/config">Open Configuration</a>{/if}
			{#if onplain}<button class="btn" type="button" data-testid="{testid}-plain" onclick={onplain}>Train on {fallback.title}</button>{/if}
		</div>
	{/if}
</div>

<style>
	.wrap { display: grid; gap: 6px; border-top: 1px dashed var(--line); padding-top: 10px; }
	.lotse { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; font-size: 12px; }
	.label { color: var(--muted); }
	.what { font-size: 13px; min-width: 0; overflow-wrap: anywhere; }
	.what.plain { color: var(--muted); }
	.need { color: var(--warn); }
	.btn { padding: 3px 10px; }
	.pill.exp, .pill.off { color: var(--warn); }
	.pill.plugin { color: var(--accent); }
	.pill.backend { color: var(--text); font-weight: 600; }
	.pill.backend.bad { color: var(--bad); }
	.unavailable { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; }
	.unavailable .err { color: var(--bad); flex: 1 1 260px; }
	.info { flex: none; display: inline-grid; place-items: center; width: 22px; height: 22px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--muted); cursor: pointer; }
	.info span { width: 15px; height: 15px; border: 1.5px solid currentColor; border-radius: 50%; display: grid; place-items: center; font: italic 700 10px/1 Georgia, 'Times New Roman', serif; }
	.info:hover { color: var(--accent); }
</style>
