<script lang="ts">
	import Icon from './Icon.svelte';
	import { ask, dialogError } from './command.svelte';
	import Modal from './Modal.svelte';

	let busy = $state(false);
	let error = $state('');
	const q = $derived(ask.question);

	function close(ok = false) {
		if (!ask.question) return;
		const done = ask.question.done;
		ask.question = null;
		error = '';
		done(ok);
	}
	async function yes() {
		if (!q || busy) return;
		busy = true;
		try {
			await q.run();
			close(true);
		} catch (e) {
			error = dialogError(e);
		} finally {
			busy = false;
		}
	}
</script>

{#if q}
	<Modal label={q.title} onclose={() => close()}>
		<div class="box" data-testid="confirm">
			<div class="row"><h2 class="grow">{q.title}</h2><button class="btn ghost icon-btn" title="Close" aria-label="Close" data-testid="confirm-close" onclick={() => close()}><Icon name="close" /></button></div>
			{#if q.replaces?.length}
				<div class="reminder" data-testid="confirm-reminder">
					<div class="reminder-head"><strong>Final reminder</strong><span class="small muted">These parts will be restored and replace the current data:</span></div>
					<ul class="replaces" data-testid="confirm-replaces">
						{#each q.replaces as part (part.label)}
							<li><span class="grow">{part.label}</span>{#if part.size}<span class="mono size">{part.size}</span>{/if}</li>
						{/each}
					</ul>
					<p class="small muted warning" data-testid="confirm-warning">{q.text}</p>
				</div>
			{:else}
				<p>{q.text}</p>
			{/if}
			{#if q.restart}
				<div class="small muted">Start it again on the host with</div>
				<pre class="mono" data-testid="confirm-restart">{q.restart}</pre>
			{/if}
			{#if q.docker.length}
				<details>
					<summary class="small muted">Docker {q.docker.length === 1 ? 'command' : 'commands'}</summary>
					<pre class="mono">{q.docker.join('\n')}</pre>
				</details>
			{/if}
			{#if error}<div class="error" role="alert" data-testid="confirm-error">{error}</div>{/if}
			<div class="row end">
				<button class="btn" data-testid="confirm-cancel" onclick={() => close()}>{q.keep ?? 'Cancel'}</button>
				<button class="btn primary" class:danger={q.danger} data-testid="confirm-yes" disabled={busy} onclick={yes}>{q.verb}</button>
			</div>
		</div>
	</Modal>
{/if}

<style>
	.box { padding: 20px; display: grid; gap: 12px; }
	p { margin: 0; white-space: pre-line; }
	.reminder { display: grid; gap: 8px; background: var(--bg-sunk); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; }
	.reminder-head { display: flex; flex-wrap: wrap; gap: 4px 8px; align-items: baseline; }
	.replaces { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; }
	.replaces li { display: flex; gap: 10px; align-items: baseline; background: var(--bg-card); border: 1px solid var(--line); border-radius: 7px; padding: 5px 9px; }
	.replaces .size { color: var(--muted); flex: none; }
	.warning { margin: 0; }
	pre { background: var(--bg-sunk); border-radius: 8px; padding: 8px 10px; margin: 6px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }
	summary { cursor: pointer; }
	.end { justify-content: flex-end; }
	.btn.primary.danger { background: var(--bad); border-color: var(--bad); color: var(--accent-ink); }
</style>
