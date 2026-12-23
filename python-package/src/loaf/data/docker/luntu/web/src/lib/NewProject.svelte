<script lang="ts">
	import Icon from './Icon.svelte';
	import { goto } from '$app/navigation';
	import { api } from './api';
	import { refreshProjects } from './app.svelte';

	let dlg: HTMLDialogElement;
	let nameField: HTMLInputElement;
	let name = $state('');
	let description = $state('');
	let err = $state('');
	let busy = $state(false);

	export function open() {
		name = description = err = '';
		dlg.showModal();
		nameField.focus(); // not the Close button, which Enter would press
	}

	async function create(e: SubmitEvent) {
		e.preventDefault();
		busy = true;
		err = '';
		try {
			const p = await api.createProject(name.trim(), description.trim());
			await refreshProjects();
			dlg.close();
			goto(`#/trainings/${p.id}`);
		} catch (x) {
			err = x instanceof Error ? x.message : String(x);
		} finally {
			busy = false;
		}
	}
</script>

<dialog bind:this={dlg} aria-label="New project" data-help="page.training" onclick={(e) => e.target === dlg && dlg.close()}>
	<form onsubmit={create}>
		<div class="row"><h2 class="grow">New project</h2><button type="button" class="btn ghost icon-btn" title="Close" aria-label="Close" onclick={() => dlg.close()}><Icon name="close" /></button></div>
		<label class="field"><span>Name</span><input data-testid="project-name" bind:this={nameField} bind:value={name} required maxlength="64" placeholder="pcb-assistant" /></label>
		<label class="field"><span>Description (optional)</span><input bind:value={description} /></label>
		{#if err}<div class="error" role="alert">{err}</div>{/if}
		<div class="row">
			<span class="spacer"></span>
			<button type="button" class="btn" onclick={() => dlg.close()}>Cancel</button>
			<button class="btn primary" data-testid="project-create" disabled={busy || !name.trim()}>Create</button>
		</div>
	</form>
</dialog>

<style>
	dialog { background: var(--bg-card); color: var(--text); border: 1px solid var(--line); border-radius: 14px; padding: 20px; width: min(420px, 92vw); box-shadow: var(--shadow); }
	dialog::backdrop { background: rgb(0 0 0 / 0.45); }
	form { display: grid; gap: 12px; }
</style>
