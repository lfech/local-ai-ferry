<script lang="ts">
	import { api, type Run } from './api';
	import { dialogError } from './command.svelte';

	// A note on a training step, for its owner to write and for every reader to see.
	let { run, editable, onsaved }: { run: Run; editable: boolean; onsaved: (notes: string) => void } = $props();
	const MAX = 4000;
	let editing = $state(false);
	let text = $state('');
	let busy = $state(false);
	let error = $state('');
	let field = $state<HTMLTextAreaElement>();

	function edit() {
		text = run.notes ?? '';
		error = '';
		editing = true;
		queueMicrotask(() => field?.focus());
	}
	async function save() {
		if (busy || text.length > MAX) return;
		busy = true;
		error = '';
		try {
			const saved = await api.saveNotes(run.id, text.trim());
			onsaved(saved.notes ?? text.trim());
			editing = false;
		} catch (e) {
			error = dialogError(e);
		} finally {
			busy = false;
		}
	}
</script>

{#if editing}
	<div class="card notes" data-testid="run-notes">
		<label class="field"><span>Notes</span>
			<textarea rows="3" bind:this={field} bind:value={text} disabled={busy} data-testid="run-notes-input" placeholder="What you tried and what you saw"
				onkeydown={(e) => {
					if (e.key === 'Escape') { e.stopPropagation(); editing = false; }
					if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void save(); }
				}}></textarea>
		</label>
		{#if text.length > MAX}<div class="error small" role="alert">Notes hold up to {MAX} characters; this text has {text.length}.</div>{/if}
		{#if error}<div class="error small" role="alert" data-testid="run-notes-error">{error}</div>{/if}
		<div class="row end">
			<button class="btn" disabled={busy} onclick={() => (editing = false)}>Cancel</button>
			<button class="btn primary" data-testid="run-notes-save" disabled={busy || text.length > MAX} onclick={save}>{busy ? 'Saving...' : 'Save notes'}</button>
		</div>
	</div>
{:else if run.notes}
	<div class="card notes" data-testid="run-notes">
		<div class="row"><strong class="grow">Notes</strong>{#if editable}<button class="btn ghost" data-testid="run-notes-edit" onclick={edit}>Edit</button>{/if}</div>
		<p>{run.notes}</p>
	</div>
{:else if editable}
	<div><button class="btn ghost" data-testid="run-notes-edit" onclick={edit}>Add a note</button></div>
{/if}

<style>
	.notes { display: grid; gap: 8px; }
	p { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
