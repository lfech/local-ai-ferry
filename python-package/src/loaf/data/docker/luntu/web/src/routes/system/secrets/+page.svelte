<script lang="ts">
	import { onDestroy } from 'svelte';
	import { can, fail, reloadOnCommand } from '../../../lib/app.svelte';
	import { runCommand } from '../../../lib/command.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import { system, type SecretRow } from '../../../lib/system';

	let rows = $state<SecretRow[] | null>(null);
	let copied = $state<Record<string, boolean>>({});
	// Shown values leave the page again after 30 seconds and when the page is left.
	let shown = $state<Record<string, string>>({});
	const timers = new Map<string, ReturnType<typeof setTimeout>>();
	const copyTimers = new Map<string, ReturnType<typeof setTimeout>>();
	const may = $derived(can('x.secrets'));

	reloadOnCommand(() => system.secrets().then((r) => (rows = r)).catch(fail));
	function hide(id: string) {
		clearTimeout(timers.get(id));
		timers.delete(id);
		delete shown[id];
	}
	async function eye(r: SecretRow) {
		if (r.id in shown) return hide(r.id);
		try {
			shown[r.id] = (await system.showSecret(r.id)).value;
			timers.set(r.id, setTimeout(() => hide(r.id), 30000));
		} catch (e) { fail(e); }
	}
	async function copy(r: SecretRow) {
		try {
			// Copying a hidden value fetches it without putting it on the page.
			const value = r.id in shown ? shown[r.id] : (await system.showSecret(r.id)).value;
			await navigator.clipboard?.writeText(value);
			copied = { ...copied, [r.id]: true };
			clearTimeout(copyTimers.get(r.id));
			copyTimers.set(r.id, setTimeout(() => {
				const next = { ...copied };
				delete next[r.id];
				copied = next;
				copyTimers.delete(r.id);
			}, 2000));
		} catch (e) { fail(e); }
	}
	onDestroy(() => {
		for (const id of Object.keys(shown)) hide(id);
		for (const timer of copyTimers.values()) clearTimeout(timer);
	});
</script>

<SystemPage id="secrets" title="Secrets"
	note={may ? 'A value leaves the server when you click its eye, and Activity records who looked.' : 'You see which secrets exist. Showing one needs the permission Show and renew secrets.'}>
	{#if rows}
		<div class="card flush">
			<table class="mid" data-testid="secrets-table">
				<thead><tr><th scope="col">Secret</th><th scope="col">Value</th><th scope="col"></th></tr></thead>
				<tbody>
					{#each rows as r (r.id)}
						<tr data-testid="secret-row" data-secret={r.id}>
							<th scope="row">{r.name}<div class="muted small help">{r.help}</div></th>
							<td>
								<div class="value">
									<span class="mono grow" data-testid="secret-value">{!r.stored ? 'Not stored by loaf' : r.id in shown ? shown[r.id] : '••••••••••••••••'}</span>
								</div>
							</td>
							<td>
								{#if r.stored}
									<div class="btns">
										<button class="btn icon-btn" data-testid="secret-eye" aria-label="{r.id in shown ? 'Hide' : 'Show'} {r.name}" title="{r.id in shown ? 'Hide' : 'Show'} {r.name}"
											disabled={!may} onclick={() => eye(r)}><Icon name={r.id in shown ? 'eye-off' : 'eye'} size={18} /></button>
										<button class="btn icon-btn" data-testid="secret-copy" aria-label="{copied[r.id] ? 'Copied' : 'Copy'} {r.name}" title="{copied[r.id] ? 'Copied' : 'Copy'} {r.name}"
											disabled={!may} onclick={() => copy(r)}><Icon name={copied[r.id] ? 'check' : 'copy'} size={18} /></button>
										<button class="btn" data-testid="secret-renew" disabled={!may || !r.renew} onclick={() => runCommand({ type: 'secret.renew', secret: r.id })}>Renew</button>
									</div>
								{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{:else}<div class="muted">Loading...</div>{/if}
</SystemPage>

<style>
	table { min-width: 640px; }
	th { width: 27%; } td:nth-child(2) { width: 45%; }
	.help { font-weight: 400; }
	.value { display: flex; align-items: center; gap: 8px; }
	.grow { flex: 1; overflow-wrap: anywhere; }
</style>
