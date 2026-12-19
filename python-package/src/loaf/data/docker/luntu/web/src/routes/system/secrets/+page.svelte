<script lang="ts">
	import { onDestroy } from 'svelte';
	import { can, fail, reloadOnCommand } from '../../../lib/app.svelte';
	import { runCommand } from '../../../lib/command.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import { system, type SecretRow } from '../../../lib/system';

	let rows = $state<SecretRow[] | null>(null);
	// Shown values leave the page again after 30 seconds and when the page is left.
	let shown = $state<Record<string, string>>({});
	const timers = new Map<string, ReturnType<typeof setTimeout>>();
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
	const copy = (v: string) => navigator.clipboard?.writeText(v).catch(() => {});
	onDestroy(() => { for (const id of Object.keys(shown)) hide(id); });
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
									{#if r.stored}
										<button class="btn" data-testid="secret-eye" aria-label="{r.id in shown ? 'Hide' : 'Show'} {r.name}" title="{r.id in shown ? 'Hide' : 'Show'} {r.name}"
											disabled={!may} onclick={() => eye(r)}><Icon name={r.id in shown ? 'eye-off' : 'eye'} size={18} /></button>
									{/if}
								</div>
							</td>
							<td>
								{#if r.stored}
									<div class="btns">
										<button class="btn" disabled={!(r.id in shown)} onclick={() => copy(shown[r.id])}>Copy</button>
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
