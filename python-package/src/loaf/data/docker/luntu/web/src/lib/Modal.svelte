<script lang="ts">
	import { onMount, type Snippet } from 'svelte';

	// A modal dialog on the browser's own: it traps the focus, closes on Escape and gives the focus back.
	// A click on the backdrop closes it too (onclose runs for both).
	let { label, onclose, size = 520, children }: { label: string; onclose: () => void; size?: number; children: Snippet } = $props();
	let dlg: HTMLDialogElement;
	onMount(() => {
		dlg.showModal();
		// The browser puts the focus on the first button, which closes the dialog: a field marked for it comes first.
		dlg.querySelector<HTMLElement>('[data-focus]')?.focus();
		return () => dlg.close();
	});
</script>

<dialog bind:this={dlg} aria-label={label} style:--size="{size}px" onclose={onclose} onmousedown={(e) => e.target === dlg && dlg.close()}>
	{@render children()}
</dialog>

<style>
	dialog {
		background: var(--bg-card); color: var(--text); border: 1px solid var(--line); border-radius: 14px; padding: 0;
		width: min(var(--size), 94vw); max-height: 90vh; box-shadow: var(--shadow); margin: 8vh auto auto;
	}
	dialog::backdrop { background: rgb(0 0 0 / 0.4); }
</style>
