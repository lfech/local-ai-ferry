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
			{#if q.text}<p data-testid="confirm-text">{q.text}</p>{/if}
			{#each q.lists ?? [] as list (list.title)}
				<section data-testid="confirm-list" aria-label={list.title}>
					<h3>{list.title}</h3>
					{#if list.note}<div class="small muted">{list.note}</div>{/if}
					<ul class="items">
						{#each list.items as item (item.label)}
							<li><span class="label">{item.label}</span><span class="small muted note">{item.note ?? ''}</span>{#if item.size}<span class="small muted size">{item.size}</span>{/if}</li>
						{/each}
					</ul>
				</section>
			{/each}
			{#if q.facts?.length}
				<dl data-testid="confirm-facts">
					{#each q.facts as fact (fact.label)}<div><dt class="small muted">{fact.label}</dt><dd>{fact.value}</dd></div>{/each}
				</dl>
			{/if}
			{#if q.points?.length}
				<ul class="points small" data-testid="confirm-points">{#each q.points as point (point)}<li>{point}</li>{/each}</ul>
			{/if}
			{#if q.warning}<div class="warning small" data-testid="confirm-warning"><Icon name="alert" /><span>{q.warning}</span></div>{/if}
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
	section { display: grid; gap: 4px; }
	h3 { margin: 0; font-size: 13px; }
	.items { list-style: none; margin: 2px 0 0; padding: 0; border: 1px solid var(--line); border-radius: 10px; }
	.items li { display: grid; grid-template-columns: 9.5em minmax(0, 1fr) auto; gap: 2px 12px; align-items: baseline; padding: 7px 12px; }
	.items li + li { border-top: 1px solid var(--line); }
	.size { white-space: nowrap; }
	dl { margin: 0; display: grid; gap: 6px; }
	dl div { display: grid; grid-template-columns: 6.5em minmax(0, 1fr); gap: 2px 12px; align-items: baseline; }
	dd { margin: 0; overflow-wrap: anywhere; }
	.points { margin: 0; padding-left: 18px; display: grid; gap: 4px; }
	.warning { display: flex; gap: 8px; align-items: flex-start; color: var(--warn); background: var(--bg-sunk); border-radius: 10px; padding: 9px 12px; }
	@media (max-width: 520px) {
		.items li { grid-template-columns: minmax(0, 1fr) auto; }
		.items .note { grid-column: 1 / -1; grid-row: 2; }
		.items .note:empty { display: none; }
	}
	pre { background: var(--bg-sunk); border-radius: 8px; padding: 8px 10px; margin: 6px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }
	summary { cursor: pointer; }
	.end { justify-content: flex-end; }
	.btn.primary.danger { background: var(--bad); border-color: var(--bad); color: var(--accent-ink); }
</style>
