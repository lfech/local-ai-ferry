<script lang="ts">
	import { choiceMarks, explainLotse, lotseOn, needsReference, OFF_TEXT, summaryText, type LotseChoice, type LotseManifest } from './lotse.svelte';

	// The quiet Lotse line of a training step and of a preset's command tab (W1, W2): the chosen modules in loop order,
	// the reference text, the marks, Change… and an i. It only shows; the panel edits.
	let { manifest, choice, reference, testid = 'step-lotse', onchange }: {
		manifest: LotseManifest;
		choice: LotseChoice;
		reference: string | null; // the reference text's name, null when it is not chosen or no longer here
		testid?: string;
		onchange: () => void;
	} = $props();

	const summary = $derived(summaryText(choice, manifest));
	const marks = $derived(choiceMarks(choice, manifest));
	const reads = $derived(needsReference(choice, manifest));
	const on = $derived(lotseOn(manifest));
</script>

<div class="lotse" data-testid={testid} data-help="step.advanced">
	<span class="label">Lotse</span>
	<span class="what" data-testid="{testid}-summary" class:plain={!summary}>
		{summary || 'Plain MS-SWIFT'}{#if summary && reads}
			{' '}{#if reference}<span class="muted">on</span> {reference}{:else}<span class="need" data-testid="{testid}-reference-missing">reference text: choose one</span>{/if}{/if}
	</span>
	{#if marks.experimental}<span class="pill exp">experimental</span>{/if}
	{#if marks.plugin}<span class="pill plugin">Admin plugin</span>{/if}
	{#if !on}<span class="pill off" data-testid="{testid}-off" title={OFF_TEXT}>off on this server</span>{/if}
	<span class="spacer"></span>
	<button class="btn" type="button" data-testid="{testid}-change" aria-haspopup="dialog" onclick={onchange}>{summary ? 'Change…' : 'Choose…'}</button>
	<button class="info" type="button" aria-haspopup="dialog" aria-label="What is this? Lotse" title="What is this?" onclick={(e) => explainLotse('step.lotse', e.currentTarget)}><span aria-hidden="true">i</span></button>
</div>

<style>
	.lotse { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; font-size: 12px; border-top: 1px dashed var(--line); padding-top: 10px; }
	.label { color: var(--muted); }
	.what { font-size: 13px; min-width: 0; overflow-wrap: anywhere; }
	.what.plain { color: var(--muted); }
	.need { color: var(--warn); }
	.btn { padding: 3px 10px; }
	.pill.exp, .pill.off { color: var(--warn); }
	.pill.plugin { color: var(--accent); }
	.info { flex: none; display: inline-grid; place-items: center; width: 22px; height: 22px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--muted); cursor: pointer; }
	.info span { width: 15px; height: 15px; border: 1.5px solid currentColor; border-radius: 50%; display: grid; place-items: center; font: italic 700 10px/1 Georgia, 'Times New Roman', serif; }
	.info:hover { color: var(--accent); }
</style>
