<script lang="ts">
	import { onMount } from 'svelte';
	import { app, can, loadMe, setTheme, type Theme } from './app.svelte';
	import { confirmAction, errorText } from './command.svelte';
	import Icon from './Icon.svelte';
	import Modal from './Modal.svelte';
	import { roleOf, system, withNeeds, withoutDependents, type Account, type Permissions } from './system';

	// The account panel: the own theme and password, and with permission the accounts of Luntu.
	interface Draft { id: string; name: string; permissions: string[]; custom: boolean; blocked: boolean; renew: boolean; last: boolean; encrypts?: boolean; was?: string; me?: boolean }

	let tab = $state<'mine' | 'accounts'>('mine');
	let perms = $state<Permissions | null>(null);
	let accounts = $state<Account[]>([]);
	let draft = $state<Draft | null>(null);
	let reveal = $state<{ name: string; password: string } | null>(null);
	let error = $state('');
	let busy = $state(false);
	let copied = $state(false);
	let current = $state('');
	let next = $state('');
	let again = $state('');
	let changing = $state(false);
	let changed = $state(false);
	const mismatch = $derived(again !== '' && again !== next);
	const mayList = $derived(can('x.users') || can('s.view'));
	const items = $derived(perms?.groups.flatMap((g) => g.items) ?? []);
	const themes: { id: Theme; text: string }[] = [{ id: 'system', text: 'System' }, { id: 'light', text: 'Light' }, { id: 'dark', text: 'Dark' }];
	const role = $derived(draft ? (draft.custom ? 'Custom' : roleOf(draft.permissions, perms?.roles ?? [])) : '');
	const roleNote = $derived(draft?.last ? 'This is the only administrator, so its role cannot change.' : (perms?.roles.find((r) => r.name === role)?.note ?? ''));

	async function load() {
		try {
			[perms, accounts] = await Promise.all([system.permissions(), mayList ? system.accounts() : Promise.resolve([])]);
		} catch (e) {
			error = errorText(e);
		}
	}
	onMount(load);

	const close = () => (app.panel = false);
	function edit(a?: Account) {
		error = '';
		reveal = null;
		const start = perms?.roles.find((r) => r.name === 'Researcher')?.permissions ?? [];
		draft = a
			? { id: a.id, name: a.name, permissions: a.permissions, custom: false, blocked: a.blocked, renew: false, last: !!a.last_admin, encrypts: !!a.encrypts, was: a.name, me: !!a.me }
			: { id: '', name: '', permissions: start, custom: false, blocked: false, renew: false, last: false };
	}
	function pickRole(name: string) {
		if (!draft) return;
		const r = perms?.roles.find((x) => x.name === name);
		if (r?.permissions) Object.assign(draft, { permissions: r.permissions, custom: false });
		else draft.custom = true;
	}
	function flip(id: string) {
		if (!draft) return;
		draft.permissions = draft.permissions.includes(id) ? withoutDependents(draft.permissions, id, items) : withNeeds([...draft.permissions, id], items);
		draft.custom = false;
	}
	// A role needs permissions that the signed-in account lacks: the server would refuse it, so it is not offered.
	const lacking = (ids: string[] | null) => !!ids && ids.some((id) => !can(id));

	// A password for a restored administrator ends the hold; where the kept one's password encrypts the secrets, only the host can.
	function heldHint(a: Account): string {
		const until = a.held_until?.length ? a.held_until.join(' or ') : 'a restored administrator';
		const then = a.held_removed ? 'removed' : a.held_name && a.held_name !== a.name ? `becomes ${a.held_name}` : 'gets the restored permissions';
		return `Kept after the restore until ${until} gets a password${a.held_removed && a.encrypts ? ' on the host' : ''}; then ${then}.`;
	}
	async function save() {
		if (!draft || busy) return;
		busy = true;
		error = '';
		try {
			const d = draft;
			const old = accounts.find((a) => a.id === d.id);
			if (!old) {
				const made = await system.createAccount(d.name.trim(), d.permissions);
				reveal = { name: made.name, password: made.password ?? '' };
			} else {
				const body: { name?: string; permissions?: string[]; blocked?: boolean } = {};
				if (d.name.trim() !== old.name) body.name = d.name.trim();
				if (d.permissions.length !== old.permissions.length || d.permissions.some((p) => !old.permissions.includes(p))) body.permissions = d.permissions;
				if (d.blocked !== old.blocked) body.blocked = d.blocked;
				if (Object.keys(body).length) await system.updateAccount(d.id, body);
				if (d.renew) reveal = { name: d.name.trim(), password: (await system.renewPassword(d.id)).password };
			}
			draft = null;
			await load();
			void loadMe(); // the own account, or the encryption of the secrets, may have changed
		} catch (e) {
			error = errorText(e);
		} finally {
			busy = false;
		}
	}
	async function remove() {
		const d = draft;
		if (!d?.id) return;
		const ok = await confirmAction({
			title: `Delete ${d.name}?`,
			text: 'Their trainings, datasets and checkpoints are deleted too. Models they published to chat stay. To keep their work, block the sign-in instead.',
			verb: 'Delete account', danger: true,
			run: () => system.deleteAccount(d.id)
		});
		if (ok) {
			draft = null;
			await load();
			void loadMe();
		}
	}
	async function changePassword(e: SubmitEvent) {
		e.preventDefault();
		if (changing || next !== again) return;
		changing = true;
		error = '';
		try {
			await system.changePassword(current, next);
			changed = true;
		} catch (x) {
			error = errorText(x);
		} finally {
			current = next = again = '';
			changing = false;
		}
	}
	async function copy(text: string) {
		try {
			await navigator.clipboard.writeText(text);
			copied = true;
			setTimeout(() => (copied = false), 2000);
		} catch { /* no clipboard here: the value is selectable */ }
	}
	function show(t: 'mine' | 'accounts') {
		tab = t;
		draft = null;
		error = '';
		reveal = null;
	}
</script>

{#snippet secret()}
	{#if reveal}
		<div class="card reveal" role="status" data-testid="new-password">
			<div>Password of <strong>{reveal.name}</strong>. It is shown only now, so copy it and hand it over.</div>
			<div class="row">
				<code class="mono grow" data-testid="new-password-value">{reveal.password}</code>
				<button class="btn" onclick={() => copy(reveal!.password)}><Icon name="copy" /> {copied ? 'Copied' : 'Copy'}</button>
				<button class="btn ghost" aria-label="Hide the password" onclick={() => (reveal = null)}><Icon name="close" /></button>
			</div>
		</div>
	{/if}
{/snippet}

<Modal label="Account" size={900} onclose={close}>
	<div class="panel" data-testid="account-panel" data-help="sidebar.account">
		<div class="tabs">
			<h2>Account</h2>
			<button class="item" class:on={tab === 'mine'} data-testid="tab-mine" onclick={() => show('mine')}>My account</button>
			{#if mayList}<button class="item" class:on={tab === 'accounts'} data-testid="tab-accounts" onclick={() => show('accounts')}>Accounts</button>{/if}
			<span class="spacer"></span>
			<a class="item" href="/luntu/logout" data-sveltekit-reload>Sign out</a>
		</div>

		<div class="content">
			{#if tab === 'mine'}
				<div class="row"><h2 class="grow">My account</h2><button class="btn ghost icon-btn" title="Close" aria-label="Close the panel" onclick={close}><Icon name="close" /></button></div>
				<p class="muted">Signed in as {app.account}, {app.role}.</p>
				<div class="block">
					<strong>Theme</strong>
					<div class="seg" role="radiogroup" aria-label="Theme">
						{#each themes as t}
							<button role="radio" aria-checked={app.theme === t.id} class:on={app.theme === t.id} onclick={() => setTheme(t.id)}>{t.text}</button>
						{/each}
					</div>
				</div>
				<form class="block" onsubmit={changePassword}>
					<strong>Change password</strong>
					{#if changed}
						<div role="status" data-testid="password-changed">Your password is changed. Every session of this account has ended, this one too.</div>
						<div><a class="btn primary" href="/luntu/login" data-sveltekit-reload>Sign in again</a></div>
					{:else}
						<input class="sr" type="text" autocomplete="username" value={app.account} readonly tabindex="-1" aria-hidden="true" />
						<label class="field"><span>Current password</span><input type="password" autocomplete="current-password" data-testid="password-current" bind:value={current} required /></label>
						<label class="field"><span>New password, 12 to 256 characters, with at least three of upper-case, lower-case, digits and symbols</span><input type="password" autocomplete="new-password" data-testid="password-new" bind:value={next} minlength="12" maxlength="256" required /></label>
						<label class="field"><span>Repeat the new password</span><input type="password" autocomplete="new-password" data-testid="password-repeat" bind:value={again} maxlength="256" required aria-invalid={mismatch} aria-describedby={mismatch ? 'password-mismatch' : undefined} /></label>
						{#if mismatch}<div class="error small" id="password-mismatch" role="alert" data-testid="password-mismatch">The two new passwords differ.</div>{/if}
						{#if app.secrets?.sealed && app.secrets.account === app.account}<p class="small muted">The secrets of this deployment are encrypted with this password. They are encrypted again with the new one.</p>{/if}
						<div><button class="btn" data-testid="password-change" disabled={changing || !current || next.length < 12 || next !== again}>{changing ? 'Changing...' : 'Change password'}</button></div>
					{/if}
				</form>
			{:else if !draft}
				<div class="row">
					<div class="grow"><h2>Accounts</h2><p class="muted small">These accounts sign in to Luntu. Open WebUI and OpenLIT keep their own.</p></div>
					<button class="btn primary" data-testid="account-new" disabled={!can('x.users')} onclick={() => edit()}>New account</button>
					<button class="btn ghost icon-btn" title="Close" aria-label="Close the panel" onclick={close}><Icon name="close" /></button>
				</div>
				{@render secret()}
				<div class="card list">
					<table>
						<thead><tr><th>Name</th><th>Role</th><th>Permissions</th><th></th></tr></thead>
						<tbody>
							{#each accounts as a (a.id)}
								<tr data-testid="account-row">
									<th scope="row">{a.name}{#if a.held}<div class="held muted small" data-testid="account-held">{heldHint(a)}</div>{/if}</th>
									<td>{a.role}{a.blocked ? ', blocked' : ''}</td>
									<td class="muted small">{a.permissions.length} of {items.length}</td>
									<td class="end"><button class="btn" aria-label="Edit {a.name}" disabled={!can('x.users')} onclick={() => edit(a)}>Edit</button></td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{:else}
				<div class="row"><h2 class="grow">{draft.id ? `Edit ${draft.name}` : 'New account'}</h2><button class="btn" onclick={() => (draft = null)}>Back to accounts</button><button class="btn ghost icon-btn" title="Close" aria-label="Close the panel" onclick={close}><Icon name="close" /></button></div>
				<label class="field"><span>Name</span>
					<input data-testid="account-name" bind:value={draft.name} maxlength="64" placeholder="lower case letters, digits, dot, hyphen" autocomplete="off" />
				</label>
				<div class="block wide">
					<span class="small muted">Role</span>
					<div class="seg five" role="group" aria-label="Role">
						{#each perms?.roles ?? [] as r (r.name)}
							<button aria-pressed={role === r.name} class:on={role === r.name} disabled={draft.last || lacking(r.permissions)} onclick={() => pickRole(r.name)}>{r.name}</button>
						{/each}
					</div>
					<span class="small muted">{roleNote}</span>
				</div>
				<div class="perms">
					{#each perms?.groups ?? [] as g (g.label)}
						<div class="block">
							<strong>{g.label}</strong>
							{#each g.items as i (i.id)}
								<label class="perm">
									<input type="checkbox" data-testid="perm-{i.id}" checked={draft.permissions.includes(i.id)} disabled={draft.last || !can(i.id)} onchange={() => flip(i.id)} />
									<span>{i.label}<span class="small muted lines">{i.help}{i.needs ? `${i.help ? (/[.!?]$/.test(i.help) ? ' ' : '. ') : ''}Needs ${items.find((x) => x.id === i.needs)?.label ?? i.needs}.` : ''}</span></span>
								</label>
							{/each}
						</div>
					{/each}
				</div>
				{#if draft.id}
					<div class="block">
						<span class="small muted">Password</span>
						{#if draft.encrypts}<p class="small" data-testid="account-encrypts">This password encrypts the secrets of the deployment. It can be replaced only on the host, with <span class="mono">loaf research ui-account {draft.was}</span>, and until then the account cannot be deleted.{#if draft.me} You can still change it under My account.{/if}</p>
						{:else}<div><button class="btn" aria-pressed={draft.renew} onclick={() => (draft!.renew = !draft!.renew)}>{draft.renew ? 'A new password is created when you save' : 'Create a new password'}</button></div>{/if}
					</div>
				{:else}<p class="small muted">Luntu creates the password when you save and shows it once.</p>{/if}
				{#if error}<div class="error" role="alert" data-testid="account-error">{error}</div>{/if}
				<div class="row foot">
					{#if draft.id}
						{#if !draft.encrypts}<button class="btn icon-btn danger" title="Delete account" aria-label="Delete account" data-testid="account-delete" disabled={draft.last} onclick={remove}><Icon name="trash" /></button>{/if}
						<button class="btn" disabled={draft.last} onclick={() => (draft!.blocked = !draft!.blocked)}>{draft.blocked ? 'Allow sign-in' : 'Block sign-in'}</button>
					{/if}
					<span class="spacer"></span>
					<button class="btn primary" data-testid="account-save" disabled={busy || !draft.name.trim()} onclick={save}>{draft.id ? 'Save' : 'Add account'}</button>
				</div>
			{/if}
			{#if error && !draft}<div class="error" role="alert">{error}</div>{/if}
		</div>
	</div>
</Modal>

<style>
	.panel { display: flex; flex-wrap: wrap; min-height: 560px; }
	.tabs { flex: 1 0 180px; background: var(--bg-side); border-right: 1px solid var(--line); padding: 16px 10px; display: flex; flex-direction: column; gap: 2px; }
	.tabs h2 { padding: 0 8px 8px; }
	.item { display: block; padding: 6px 8px; border-radius: 8px; color: var(--text); background: none; border: 0; text-align: left; cursor: pointer; }
	.item:hover { background: var(--bg-hover); text-decoration: none; }
	.item.on { background: var(--bg-hover); font-weight: 600; }
	.content { flex: 99 1 420px; min-width: 0; padding: 18px 22px 22px; display: flex; flex-direction: column; gap: 16px; }
	.content p { margin: 0; }
	.grow { flex: 1; min-width: 0; }
	.block { position: relative; display: grid; gap: 8px; max-width: 420px; }
	.perms .block { max-width: none; }
	.perms { display: grid; grid-template-columns: repeat(auto-fit, minmax(270px, 1fr)); gap: 16px 24px; }
	.seg.five { display: flex; flex-wrap: wrap; }
	.seg.five button { flex: 1 0 auto; }
	.block.wide { max-width: none; }
	.perm { display: flex; gap: 9px; align-items: flex-start; }
	.perm input { margin-top: 3px; }
	.lines { display: block; }
	.list { padding: 0; overflow-x: auto; }
	.held { font-weight: 400; }
	.end { text-align: right; }
	.foot { flex-wrap: wrap; border-top: 1px solid var(--line); padding-top: 14px; margin-top: auto; }
	.reveal { display: grid; gap: 8px; border-color: var(--accent); }
	.reveal code { overflow-wrap: anywhere; }
</style>
