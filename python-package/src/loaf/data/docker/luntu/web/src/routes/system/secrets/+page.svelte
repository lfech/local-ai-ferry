<script lang="ts">
	import { onDestroy, untrack } from 'svelte';
	import { app, can, Loader, loadMe, reloadOnCommand } from '../../../lib/app.svelte';
	import { dialogError, errorText, runCommand } from '../../../lib/command.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import Loading from '../../../lib/Loading.svelte';
	import Modal from '../../../lib/Modal.svelte';
	import PasswordDialog from '../../../lib/PasswordDialog.svelte';
	import { copyLater } from '../../../lib/util';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import { system, type SecretRow } from '../../../lib/system';

	let rows = $state<SecretRow[] | null>(null);
	let copied = $state<Record<string, boolean>>({});
	// Shown values leave the page again after 30 seconds and when the page is left.
	let shown = $state<Record<string, string>>({});
	const timers = new Map<string, ReturnType<typeof setTimeout>>();
	const copyTimers = new Map<string, ReturnType<typeof setTimeout>>();
	const may = $derived(can('x.secrets'));

	const loader = new Loader(() => system.secrets().then((r) => (rows = r)), () => rows !== null);
	reloadOnCommand(loader.run);
	function hide(id: string) {
		clearTimeout(timers.get(id));
		timers.delete(id);
		delete shown[id];
		if (rowError?.id === id) rowError = null;
	}
	// Encrypted values are opened with a password that is asked each time and kept nowhere.
	const sealed = $derived(!!app.secrets?.sealed);
	// The rows tell too whether they are encrypted: read them again when that changes.
	let known = !!app.secrets?.sealed;
	$effect(() => {
		if (sealed === known) return;
		known = sealed;
		untrack(() => void loader.run());
	});
	const owner = $derived(app.secrets?.account ?? 'the administrator');
	let asking = $state<{ row: SecretRow; what: 'show' | 'copy' } | null>(null);
	let password = $state('');
	let busy = $state(false);
	let error = $state('');
	let rowError = $state<{ id: string; text: string } | null>(null);
	let field = $state<HTMLInputElement>();

	async function open(r: SecretRow, what: 'show' | 'copy', secret?: string) {
		// Copying a hidden value fetches it without putting it on the page.
		const value = what === 'copy' && r.id in shown ? Promise.resolve(shown[r.id]) : system.showSecret(r.id, secret).then((s) => s.value);
		// Nothing may be awaited before this: the browser allows copying only as the direct answer to the click.
		if (what === 'show' || !(await copyLater(value))) {
			const text = await value;
			clearTimeout(timers.get(r.id));
			shown[r.id] = text;
			timers.set(r.id, setTimeout(() => hide(r.id), 30000));
			if (what === 'copy') rowError = { id: r.id, text: 'This browser does not allow copying here. Select the value instead; it is hidden again after 30 seconds.' };
			return;
		}
		copied = { ...copied, [r.id]: true };
		clearTimeout(copyTimers.get(r.id));
		copyTimers.set(r.id, setTimeout(() => {
			const next = { ...copied };
			delete next[r.id];
			copied = next;
			copyTimers.delete(r.id);
		}, 2000));
	}
	function ask(r: SecretRow, what: 'show' | 'copy') {
		password = error = '';
		asking = { row: r, what };
	}
	async function act(r: SecretRow, what: 'show' | 'copy') {
		rowError = null;
		if (r.id in shown && what === 'show') return hide(r.id);
		if ((sealed || r.sealed) && !(what === 'copy' && r.id in shown)) return ask(r, what);
		try {
			await open(r, what);
		} catch (e) {
			// Another administrator may have encrypted the secrets since this page was loaded.
			await loadMe();
			if (app.secrets?.sealed && !(r.id in shown)) return ask(r, what);
			rowError = { id: r.id, text: errorText(e) };
		}
	}
	async function unlock(e: SubmitEvent) {
		e.preventDefault();
		if (!asking || busy || !password) return;
		busy = true;
		error = '';
		rowError = null;
		const entered = password;
		try {
			await open(asking.row, asking.what, entered);
			asking = null;
		} catch (x) {
			error = dialogError(x);
			setTimeout(() => field?.focus());
		} finally {
			password = '';
			busy = false;
		}
	}
	// The export password can come from the Luntu password of an administrator, who enters it once more.
	const administrator = $derived(may && can('x.users'));
	let deriving = $state(false);
	async function derive(entered: string) {
		await system.deriveExportPassword(entered);
		hide('export-password');
		void loader.run();
	}
	const closeAsk = () => { asking = null; password = error = ''; };
	onDestroy(() => {
		for (const id of Object.keys(shown)) hide(id);
		for (const timer of copyTimers.values()) clearTimeout(timer);
	});
</script>

<SystemPage id="secrets" title="Secrets"
	note={may ? 'A value leaves the server when you click its eye, and Activity records who looked.' : 'You see which secrets exist. Showing one needs the permission Show and renew secrets.'}>
	{#if app.secrets}
		<div class="card row wrap state" data-testid="secrets-state" data-sealed={sealed}>
			<Icon name={sealed ? 'lock' : 'unlock'} size={18} />
			<span class="grow">{#if sealed}<strong>Encrypted</strong> with the Luntu password of {owner}. Showing or copying a value asks for it.
				{:else}<strong>Not encrypted yet.</strong> {app.secrets.ask ? 'Your Luntu password can encrypt them, so that a copy of the settings database reveals none.' : app.secrets.account ? `${app.secrets.account} is asked to encrypt them after signing in.` : 'An administrator can encrypt them after signing in.'}{/if}</span>
			{#if app.secrets.ask}<button class="btn" data-testid="seal-open" onclick={() => (app.sealing = true)}>Encrypt secrets</button>{/if}
		</div>
	{/if}
	{#if asking}
		<Modal label="{asking.what === 'show' ? 'Show' : 'Copy'} {asking.row.name}" size={440} onclose={closeAsk}>
			<form class="unlock" onsubmit={unlock} data-testid="secret-unlock">
				<div class="row"><h2 class="grow">{asking.what === 'show' ? 'Show' : 'Copy'} {asking.row.name}</h2><button class="btn ghost icon-btn" type="button" title="Close" aria-label="Close" onclick={closeAsk}><Icon name="close" /></button></div>
				<input class="sr" type="text" autocomplete="username" value={app.secrets?.account ?? ''} readonly tabindex="-1" aria-hidden="true" />
				<label class="field"><span>Luntu password of {owner}</span>
					<input type="password" autocomplete="current-password" data-focus data-testid="secret-password" bind:this={field} bind:value={password} disabled={busy} aria-invalid={!!error} />
				</label>
				{#if error}<div class="error small" role="alert" data-testid="secret-unlock-error">{error}</div>{/if}
				<div class="row end">
					<button class="btn" type="button" onclick={closeAsk}>Cancel</button>
					<button class="btn primary" data-testid="secret-unlock-go" disabled={busy || !password}>{busy ? 'Opening...' : asking.what === 'show' ? 'Show' : 'Copy'}</button>
				</div>
			</form>
		</Modal>
	{/if}
	{#if deriving}
		<PasswordDialog title="Use your Luntu password for exports?" label="Luntu password of {app.account}" verb="Use this password" testid="export-derive"
			username={app.account ?? ''} autocomplete="current-password" onsend={derive} onclose={() => (deriving = false)}>
			<p>loaf makes the export password from it, and changes it whenever this Luntu password changes.</p>
			<p class="warn-text" data-testid="export-derive-warning"><strong>Both administrators need the same password.</strong> Another deployment opens these exports without asking only when its administrator has the same Luntu password and uses it for exports, too.</p>
			<p class="small muted">Whoever guesses this password can open the exports, so it must be a strong one. Exports that exist still need the password they were made with.</p>
		</PasswordDialog>
	{/if}
	{#if rows}
		<div class="card flush">
			<table class="mid" data-testid="secrets-table">
				<thead><tr><th scope="col">Secret</th><th scope="col">Value</th><th scope="col"></th></tr></thead>
				<tbody>
					{#each rows as r (r.id)}
						<tr data-testid="secret-row" data-secret={r.id}>
							<th scope="row">{r.name}<div class="muted small help">{r.help}{#if r.derived}. Comes from the Luntu password of {r.derived}{/if}</div></th>
							<td>
								<div class="value">
									<span class="mono grow" data-testid="secret-value">{!r.stored ? 'Not stored by loaf' : r.id in shown ? shown[r.id] : '••••••••••••••••'}</span>
								</div>
								{#if rowError?.id === r.id}<div class="error small" role="alert" data-testid="secret-error">{rowError.text}</div>{/if}
							</td>
							<td>
								{#if r.stored}
									<div class="btns">
										<button class="btn icon-btn" data-testid="secret-eye" aria-label="{r.id in shown ? 'Hide' : 'Show'} {r.name}" title="{r.id in shown ? 'Hide' : 'Show'} {r.name}"
											disabled={!may} onclick={() => act(r, 'show')}><Icon name={r.id in shown ? 'eye-off' : 'eye'} size={18} /></button>
										<button class="btn icon-btn" data-testid="secret-copy" aria-label="{copied[r.id] ? 'Copied' : 'Copy'} {r.name}" title="{copied[r.id] ? 'Copied' : 'Copy'} {r.name}"
											disabled={!may} onclick={() => act(r, 'copy')}><Icon name={copied[r.id] ? 'check' : 'copy'} size={18} /></button>
										<button class="btn" data-testid="secret-renew" disabled={!may || !r.renew} onclick={() => runCommand({ type: 'secret.renew', secret: r.id })}>Renew</button>
										{#if r.id === 'export-password' && administrator}<button class="btn" data-testid="export-derive-open" onclick={() => (deriving = true)}>Use Luntu password</button>{/if}
									</div>
								{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{:else}<Loading {loader} />{/if}
</SystemPage>

<style>
	table { min-width: 640px; }
	th { width: 27%; } td:nth-child(2) { width: 45%; }
	.btns { flex-wrap: wrap; }
	.warn-text { color: var(--warn); }
	.state :global(svg) { flex: none; color: var(--muted); }
	.unlock { position: relative; display: grid; gap: 12px; padding: 20px; }
	.help { font-weight: 400; }
	.value { display: flex; align-items: center; gap: 8px; }
	.grow { flex: 1; overflow-wrap: anywhere; }
</style>
