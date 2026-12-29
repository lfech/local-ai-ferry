<script lang="ts">
	import { can, Loader, reloadOnCommand } from '../../../lib/app.svelte';
	import { dialogError, errorText, runCommand } from '../../../lib/command.svelte';
	import ExportPassword from '../../../lib/ExportPassword.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import Modal from '../../../lib/Modal.svelte';
	import { List } from '../../../lib/list.svelte';
	import ListSearch from '../../../lib/ListSearch.svelte';
	import Loading from '../../../lib/Loading.svelte';
	import Pager from '../../../lib/Pager.svelte';
	import { Sort } from '../../../lib/sort.svelte';
	import SortHead from '../../../lib/SortHead.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import TransferDialog from '../../../lib/TransferDialog.svelte';
	import { dateText, sizeText, system, type Backup, type BackupInspection, type BackupNode, type Backups } from '../../../lib/system';
	import { progressPercent, when } from '../../../lib/util';

	// Back up, restore and delete exports of this deployment (CTL-14). Every change is a typed command with its plan.
	let data = $state<Backups | null>(null);
	let creating = $state(false);
	let createTree = $state<BackupNode[]>([]);
	let createParts = $state<string[]>([]);
	let restoring = $state<string | null>(null);
	let restoreParts = $state<string[]>([]);
	let info = $state<string | null>(null);
	let inspected = $state<BackupInspection | null>(null);
	let inspecting = $state(false);
	let inspectError = $state('');
	let inspectSeq = 0;
	let createLoad = 0;
	const loader = new Loader(() => system.backups().then((d) => {
		data = d;
		void loadLocks();
	}), () => data !== null);
	reloadOnCommand(loader.run, 5000);

	// The saved export password that opens each encrypted export; null when none does, and missing while loaf still tries them.
	let locks = $state<Record<string, string | null>>({});
	let locking = false;
	const anyEncrypted = $derived(!!data?.backups.some((b) => b.details?.encrypted));
	async function loadLocks() {
		if (locking || !anyEncrypted) return;
		locking = true;
		try {
			locks = (await system.backupLocks()).locks;
		} catch {
			// The padlocks are a hint. The next load of the list tries again.
		} finally {
			locking = false;
		}
	}
	const FORMER = /^export-password-(\d{4})(\d\d)(\d\d)/;
	function lockText(by: string | null | undefined) {
		if (by === undefined) return 'Encrypted. Checking whether a saved export password opens it...';
		if (by === null) return 'Encrypted. No saved export password opens it, so Restore and Verify ask for its password';
		const day = FORMER.exec(by);
		return day ? `Encrypted. The former export password of ${day.slice(1, 4).join('-')} opens it` : 'Encrypted. The saved export password opens it';
	}

	const defaults = (nodes: BackupNode[]) => nodes.flatMap((g) => g.children ?? []).filter((l) => l.available !== false && l.default !== false).map((l) => l.id);
	// The parts that an export holds, whether they can be restored here or not.
	const held = (b: Backup) => new Set(b.details?.items.map((i) => i.type));
	const contents = (b: Backup) => b.parts.filter((g) => g.children?.some((l) => held(b).has(l.id))).map((g) => g.label).join(', ');
	const partLabels = (b: Backup) => b.parts.flatMap((g) => g.children ?? []).filter((l) => held(b).has(l.id)).map((l) => l.label).join(', ');
	const skipped = (d: NonNullable<Backup['details']>) =>
		[d.skip_terminal_server && 'terminal server', d.skip_mcpo && 'MCP tools', d.skip_web_search && 'web search']
			.filter(Boolean).join(', ');
	const origin = (d: NonNullable<Backup['details']>) =>
		d.client === 'luntu' ? 'Luntu' : d.client === 'cli' ? 'CLI' : 'Unknown';
	const sort = new Sort<'name' | 'created' | 'size'>('created', { created: -1, size: -1 });
	const list = new List(() => sort.rows(data?.backups ?? [], (b, key) => b[key], (b) => b.name), (b) => `${b.name} ${b.namespace ?? ''} ${contents(b)} ${partLabels(b)}`);
	const busy = $derived(!!data?.running);
	const mayChange = $derived(can('x.backups') && !busy);
	const restoreOf = $derived(data?.backups.find((b) => b.name === restoring) ?? null);
	const infoOf = $derived(data?.backups.find((b) => b.name === info) ?? null);
	const infoShown = $derived(infoOf && inspected?.name === infoOf.name ? { ...infoOf, ...inspected } : infoOf);
	const infoDetails = $derived(infoShown?.details ?? infoOf?.details ?? null);
	const runningShare = $derived(progressPercent(data?.running?.progress));

	function clearInspect() {
		inspectSeq++;
		inspected = null;
		inspecting = false;
		inspectError = '';
	}
	function closeInfo() {
		info = null;
		opening = null;
		forget();
		clearInspect();
	}
	function openInfo(b: Backup) {
		closeInfo();
		info = b.name;
		if (!data?.dir) return;
		const seq = inspectSeq;
		inspecting = true;
		system.inspectBackup(data.dir + '/' + b.name).then((result) => {
			if (seq === inspectSeq && info === b.name) inspected = result;
		}).catch((e) => {
			if (seq === inspectSeq && info === b.name) inspectError = errorText(e);
		}).finally(() => {
			if (seq === inspectSeq) inspecting = false;
		});
	}
	function openCreate() {
		createTree = allowed(data?.parts ?? []);
		createParts = defaults(createTree);
		encrypt = data?.encrypt ?? false;
		own = false;
		forget();
		restoring = null;
		closeInfo();
		creating = true;
		const ticket = ++createLoad;
		system.backupParts().then((parts) => {
			if (creating && ticket === createLoad) createTree = allowed(parts);
		}).catch(() => {});
	}
	// The password of an export: the saved one, or one that is entered in the dialog, goes to the guard and is kept nowhere here.
	let encrypt = $state(false);
	let own = $state(false);
	let password = $state('');
	let repeated = $state('');
	let passwordError = $state('');
	let sending = $state(false);
	// The saved password is shown once after the export starts, to be written down.
	let noting = $state(false);
	const forget = () => (password = repeated = passwordError = '');
	// The rule of a Luntu password (accounts.check_password).
	const strong = $derived([...password].length >= 12 && [...password].length <= 256
		&& [/\p{Ll}/u, /\p{Lu}/u, /\p{Nd}/u, /[^\p{L}\p{N}]/u].filter((kind) => kind.test(password)).length >= 3);
	// Passwords leave only encrypted, and only by an account that manages accounts.
	const secret = $derived(createParts.includes('secrets'));
	const encrypting = $derived(encrypt || secret);
	// A restore of the accounts can give accounts permissions back, and projects bring the accounts.
	const allowed = (nodes: BackupNode[], restore = false) => (can('x.users') ? nodes : nodes.map((g) => ({ ...g, children: g.children?.map((l) => ((l.id === 'secrets' || (restore && ['accounts', 'projects'].includes(l.id))) && l.available !== false
		? { ...l, available: false, default: false, reason: 'Needs the permission to manage users' } : l)) })));
	const passwordReady = $derived(!encrypting || !own || (strong && password === repeated));
	async function create() {
		const body: Record<string, unknown> = { parts: createParts, encryption: encrypting ? (own ? 'entered-password' : 'saved-password') : 'plain' };
		if (encrypting && own) {
			sending = true;
			passwordError = '';
			try {
				body._entered = (await system.enterExportPassword(password)).entered;
			} catch (e) {
				passwordError = dialogError(e);
				return;
			} finally {
				sending = false;
			}
		}
		if (await runCommand({ type: 'backup.create', ...body })) {
			closeCreate();
			noting = body.encryption === 'saved-password' && can('x.secrets');
		}
	}
	function closeCreate() {
		creating = false;
		forget();
	}
	// An encrypted export opens with an export password of this deployment, or with the one that is entered in the dialog.
	type Lock = 'open' | 'checking' | 'locked';
	let lock = $state<Lock>('open');
	// The export whose password the restore dialog or the info popup asks for.
	let opening = $state<string | null>(null);
	const openingOf = $derived(data?.backups.find((b) => b.name === opening) ?? null);
	function openRestore(b: Backup) {
		restoreParts = defaults(allowed(b.parts, true));
		creating = false;
		closeInfo();
		restoring = b.name;
		void trySaved(b);
	}
	/** Tries the saved export passwords; the page asks for another one if none opens the export. */
	async function trySaved(b: Backup) {
		forget();
		opening = b.name;
		lock = b.details?.encrypted ? 'checking' : 'open';
		if (lock === 'open') return;
		let found: Lock = 'locked';
		let problem = '';
		try {
			if ((await system.unlockBackup(b.name)).unlocked) found = 'open';
		} catch (e) {
			problem = dialogError(e);
		}
		if (opening === b.name && lock === 'checking') [lock, passwordError] = [found, problem];
	}
	/** Tries the entered password on the export, without changing anything. */
	async function checkPassword(): Promise<boolean> {
		const name = opening;
		if (!name || sending || !password) return false;
		sending = true;
		passwordError = '';
		try {
			await system.unlockBackup(name, password);
			if (opening === name) lock = 'open';
			return opening === name;
		} catch (e) {
			if (opening === name) passwordError = dialogError(e);
			return false;
		} finally {
			password = '';
			sending = false;
		}
	}
	async function restore() {
		const name = restoring;
		if (!name || (lock === 'locked' && !(await checkPassword()))) return;
		if (await runCommand({ type: 'backup.restore', name, parts: restoreParts })) restoring = null;
	}
	/** Verifies an export; one with another password shows the field for it first. */
	async function verify(b: Backup) {
		if (opening !== b.name) await trySaved(b);
		else if (lock === 'locked' && password) await checkPassword();
		if (info === b.name && opening === b.name && lock === 'open') await runCommand({ type: 'backup.verify', name: b.name });
	}
	const exportCommand = (names: string[]) => `loaf export ${names.join(' ')}${encrypting ? (own ? ' --password-stdin' : ' --encrypt') : data?.encrypt ? ' --no-encrypt' : ''}`;
	const importCommand = (names: string[]) => `loaf import ${names[0] === 'backup' ? '' : `${names.join(' ')} `}--archive ${data?.dir}/${restoring} --replace`;
	const remove = (b: Backup) => runCommand({ type: 'backup.delete', name: b.name });
</script>

<SystemPage id="backups" title="Exports" note="Exports of this deployment, each a folder with an archive and the launcher that imports it. Exporting and restoring stop the services they need and start them again afterwards.">
	{#snippet actions()}
		<button class="btn primary" data-testid="backup-new" disabled={!mayChange || !data?.writable || creating} onclick={openCreate}><Icon name="plus" /> New export</button>
	{/snippet}
	{#if noting}<ExportPassword onclose={() => (noting = false)} />{/if}
	{#if data}
		<p class="small muted">Folder <span class="mono">{data.dir}</span>{#if !data.writable}{' '}· not writable{/if}</p>
		{#if data.running}
			<div class="card small" role="status" data-testid="backup-running">
				<strong>{data.running.title}</strong>{#if data.running.progress}{' '}· {data.running.progress}{/if}
				{#if data.running.progress}
					<div class="bar" role="progressbar" aria-label={data.running.title} aria-valuemin="0" aria-valuemax="100" aria-valuenow={runningShare ?? undefined}>
						<i class:wait={runningShare === null} style:width={runningShare === null ? undefined : `${runningShare}%`}></i>
					</div>
				{/if}
			</div>
		{/if}

		{#if creating && data}
			{@const dir = data.dir}
			{@const launcher = data.launcher}
			<TransferDialog title="New export" testid="backup-create" partid="create-part" nodes={createTree} bind:selected={createParts} verb="Export"
				disabled={!mayChange || !data.writable || !passwordReady || sending} command={exportCommand} onconfirm={create} onclose={closeCreate}>
				{#snippet facts()}A new folder in <span class="mono">{dir}</span>{launcher ? ', with the launcher that imports it' : ', without a launcher: import it with an installed loaf'}{/snippet}
				{#snippet encryption()}
					<label class="choice strong"><input type="checkbox" data-testid="backup-encrypt" checked={encrypting} disabled={secret} onchange={(e) => (encrypt = e.currentTarget.checked)} /><span>Encrypt this export{#if secret}<span class="small muted">Passwords and secrets leave this deployment only encrypted.</span>{/if}</span></label>
					{#if encrypting}
						<fieldset class="sources">
							<legend class="small muted">Which password opens it?</legend>
							<label class="choice"><input type="radio" name="export-password" data-testid="backup-password-saved" checked={!own} onchange={() => { own = false; forget(); }} />
								<span>Saved export password<span class="small muted">The one on the Secrets page: generated, or made from a Luntu password. Keep a copy outside this deployment.</span></span></label>
							<label class="choice"><input type="radio" name="export-password" data-testid="backup-password-own" checked={own} onchange={() => (own = true)} />
								<span>Another password, for this export only<span class="small muted">loaf does not keep it. Without it, nobody can open this export.</span></span></label>
							{#if own}
								<div class="entries">
									<label class="field"><span>Password</span><input type="password" autocomplete="off" data-testid="backup-password" bind:value={password} disabled={sending} aria-invalid={!!passwordError} /></label>
									<label class="field"><span>Repeat the password</span><input type="password" autocomplete="off" data-testid="backup-password-repeat" bind:value={repeated} disabled={sending} aria-invalid={!!repeated && password !== repeated} /></label>
								</div>
								<div class="small entry-note" class:muted={!repeated || passwordReady} class:error={!!passwordError || (!!repeated && !passwordReady)} role="status" data-testid="backup-password-note">
									{passwordError || (!strong ? '12 to 256 characters, with at least three of: lower-case letters, upper-case letters, digits, symbols.' : password !== repeated ? 'Enter the same password twice.' : 'Keep this password outside this deployment.')}</div>
							{/if}
						</fieldset>
					{/if}
				{/snippet}
			</TransferDialog>
		{/if}

		{#if restoreOf}
			{@const b = restoreOf}
			<TransferDialog title="Restore {b.name}" testid="backup-restore" partid="restore-part" restore nodes={allowed(b.parts, true)} bind:selected={restoreParts} verb={sending ? 'Opening...' : 'Restore'}
				disabled={!mayChange || sending || lock === 'checking' || (lock === 'locked' && !password)} command={importCommand} onconfirm={restore} onclose={() => { restoring = null; forget(); }}
				encryption={b.details?.encrypted ? opens : undefined}>
				{#snippet facts()}Made {when(b.created ?? undefined)} by the deployment {b.namespace || 'unknown'}{#if b.details}{' · '}{origin(b.details)}{' · '}loaf {b.details.loaf ?? 'unknown'}{/if}{b.details?.encrypted ? ' · encrypted' : ''}{b.launcher ? '' : ' · no launcher'}{/snippet}
			</TransferDialog>
		{/if}
		{#snippet opens()}
			{#if lock === 'checking'}<div class="small muted" role="status">Checking whether a saved export password opens it...</div>
			{:else if lock === 'open'}<div class="small" role="status" data-testid="backup-opened"><span class="opened"><Icon name="check" size={16} /></span> The password opens this export.</div>
			{:else if !can('x.backups')}<div class="small error" role="alert" data-testid="backup-unlock-denied">No saved export password opens this export. Entering another one needs the permission Back up and restore.</div>
			{:else}
				<div class="unlock">
					<label class="field entry"><span>Which password opens this export?</span>
						<input type="password" autocomplete="off" data-testid="backup-unlock-password" bind:value={password} disabled={sending} aria-invalid={!!passwordError} /></label>
					<button class="btn" type="button" data-testid="backup-unlock-check" disabled={sending || !password} onclick={checkPassword}>{sending ? 'Checking...' : 'Check password'}</button>
				</div>
				<div class="small muted entry-note">No saved export password opens it. Enter the one that it was made with{openingOf?.details?.from_luntu ? ', or the Luntu password of the administrator who made it' : ''}.</div>
				{#if passwordError}<div class="small error" role="alert" data-testid="backup-unlock-error">{passwordError}</div>{/if}
			{/if}
		{/snippet}

		{#if data.backups.length}
			<ListSearch {list} noun="exports" testid="backups-search" />
			<div class="card flush">
				<table class="mid" data-testid="backups-table">
					<thead><tr><SortHead {sort} key="name" label="Export" /><SortHead {sort} key="created" label="Created" /><SortHead {sort} key="size" label="Size" /><th>Contents</th><th></th></tr></thead>
					<tbody>
						{#each list.shown as b (b.name)}
							<tr data-testid="backup-row" data-backup={b.name}>
								<th scope="row" class:indent={anyEncrypted}><div class="nowrap">{#if b.details?.encrypted}{@const by = locks[b.name]}<span class="padlock" class:opens-it={!!by} class:shut={by === null}
									role="img" title={lockText(by)} aria-label={lockText(by)} data-testid="backup-lock" data-lock={by === undefined ? 'checking' : by === null ? 'locked' : 'open'}><Icon name={by ? 'unlock' : 'lock'} size={16} /></span>{/if}<span class="mono">{b.name}</span>{#if b.verified}{' '}<span class="pill verified" title="Complete and undamaged, checked {when(b.verified)}" data-testid="backup-verified">verified</span>{/if}</div><div class="small muted">
									{#if b.details}{origin(b.details)}{' · '}loaf {b.details.loaf ?? 'unknown'}{#if b.details.version != null}{' · '}format {b.details.version}{/if}{:else if b.namespace}{b.namespace}{/if}
								</div></th>
								<td class="muted small nowrap">{dateText(b.created)}</td>
								<td class="nowrap">{sizeText(b.size)}{#if b.details}<div class="small muted">{sizeText(b.details.bytes)} data · {b.details.files} files</div>{/if}</td>
								<td class="small">
									{#if b.error}<span class="error" title={b.error}>Unreadable: {b.error}</span>
									{:else}{contents(b)}{#if b.parts.length}<div class="small muted clamp" title={partLabels(b)}>{partLabels(b)}</div>{/if}{#if b.details?.encrypted} <span class="pill" data-testid="backup-encrypted" title="Opens only with its export password">encrypted</span>{/if}{#if !b.launcher} <span class="pill muted" title="Import it with an installed loaf">no launcher</span>{/if}{/if}
								</td>
								<td><div class="btns">
									<button class="btn" data-testid="backup-info-open" onclick={() => openInfo(b)}>Info</button>
									<button class="btn" data-testid="backup-restore-open" disabled={!mayChange || !!b.error} onclick={() => openRestore(b)}>Restore</button>
									<button class="btn ghost icon-btn danger" title="Delete export" aria-label="Delete {b.name}" data-testid="backup-delete" disabled={!mayChange} onclick={() => remove(b)}><Icon name="trash" /></button>
								</div></td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
			<Pager {list} noun="exports" testid="backups-pages" />
		{:else}
			<p class="muted" data-testid="backups-empty">No export yet.</p>
		{/if}
		{#if infoShown}
			<Modal label="Export {infoShown.name}" size={920} onclose={closeInfo}>
				<div class="info" data-testid="backup-info">
					<div class="row"><h2 class="grow mono">{infoShown.name}</h2><button class="btn ghost icon-btn" title="Close" aria-label="Close" data-testid="backup-info-close" onclick={closeInfo}><Icon name="close" /></button></div>
					{#if inspecting}<div class="small muted" data-testid="backup-info-loading">Inspecting the export...</div>{/if}
					{#if inspectError}<div class="small error" role="alert" data-testid="backup-info-error">Inspection unavailable: {inspectError}. Showing the export listing.</div>{/if}
					{#if infoShown.error}
						<p class="error">{infoShown.error}</p>
					{:else if infoDetails}
						<dl class="facts">
							<div><dt>Created</dt><dd>{when(infoShown.created ?? undefined)}</dd></div>
							<div><dt>Deployment</dt><dd>{infoShown.namespace}{#if infoDetails.deployment}<span class="muted mono"> ({infoDetails.deployment})</span>{/if}</dd></div>
							<div><dt>Folder size</dt><dd>{sizeText(infoShown.size)}</dd></div>
							<div><dt>Archive</dt><dd><span class="mono">{infoDetails.archive ?? '—'}</span> · {sizeText(infoDetails.archive_size)}</dd></div>
							<div><dt>Data size</dt><dd>{sizeText(infoDetails.bytes)} in {infoDetails.files} files</dd></div>
							<div><dt>Created by</dt><dd>{origin(infoDetails)}{' · '}loaf {infoDetails.loaf ?? 'unknown'}{' · '}archive format {infoDetails.version ?? '?'}{#if infoDetails.format}{' '}({infoDetails.format}){/if}</dd></div>
							<div><dt>Launcher</dt><dd>{#if infoShown.launcher}included{#if infoDetails.launcher}{' '}· {sizeText(infoDetails.launcher.size)} · <span class="mono">{infoDetails.launcher.sha256.slice(0, 12)}…</span>{/if}{:else}not included — import with an installed loaf{/if}</dd></div>
							<div><dt>Encrypted</dt><dd data-testid="backup-info-lock">{infoDetails.encrypted ? 'yes, except this list of its contents' : 'no'}{#if infoDetails.encrypted && locks[infoShown.name] !== undefined}<div class="small muted">{lockText(locks[infoShown.name]).replace('Encrypted. ', '')}</div>{/if}</dd></div>
							<div><dt>Verified</dt><dd data-testid="backup-info-verified">{#if infoOf?.verified}<span class="pill verified">verified</span>{' '}complete and undamaged, {when(infoOf.verified)}{:else}<span class="muted">not yet</span>{/if}</dd></div>
							{#if skipped(infoDetails)}<div><dt>Left out</dt><dd>{skipped(infoDetails)}</dd></div>{/if}
						</dl>
						<h3>Contents</h3>
						<div class="info-items">
							{#each infoDetails.items as item (item.type)}
								<section class="info-item" data-testid="backup-info-item-{item.type}">
									<div class="row">
										<strong>{item.label}</strong><span class="pill mono">{item.type}</span>
										<span class="spacer"></span>
										<span class="nowrap">{sizeText(item.bytes)}</span>
										<span class="small muted nowrap">{item.type === 'images' ? `${item.images?.length ?? 0} images` : `${item.files} ${item.files === 1 ? 'file' : 'files'}`}</span>
									</div>
									{#if item.note}<div class="small muted">{item.note}</div>{/if}
									{#if item.images?.length}
										<ul class="members small">
											{#each item.images as image (image.tag)}
												<li><span class="mono">{image.tag}</span>{#if image.id}<span class="muted"> · {image.id.replace('sha256:', '').slice(0, 12)}</span>{/if}{#if image.size != null}{' '}· {sizeText(image.size)}{/if}{#if image.layers != null}{' '}· {image.layers} layers{/if}</li>
											{/each}
										</ul>
									{/if}
									<ul class="members small muted">
										{#each item.members as member (member.path)}<li><span class="mono">{member.path}</span> · {sizeText(member.size)}</li>{/each}
									</ul>
								</section>
							{/each}
						</div>
					{/if}
					{#if infoDetails?.encrypted && opening === infoShown.name}<div class="opens" data-testid="backup-info-encryption">{@render opens()}</div>{/if}
					<div class="row end">
						<button class="btn" data-testid="backup-info-done" onclick={closeInfo}>Close</button>
						{#if can('s.view') && !infoShown.error && !inspectError}<button class="btn" data-testid="backup-info-verify" disabled={sending || (opening === infoShown.name && (lock === 'checking' || (lock === 'locked' && !password)))} onclick={() => verify(infoShown)}>Verify</button>{/if}
						{#if !infoShown.error}<button class="btn primary" data-testid="backup-info-restore" disabled={!mayChange} onclick={() => openRestore(infoShown)}>Restore</button>{/if}
					</div>
				</div>
			</Modal>
		{/if}
	{:else}<Loading {loader} skeleton={{ kind: 'table', head: ['Export', 'Created', 'Size', 'Contents', ''], cols: [180, 90, 56, 160, 60], rows: 4 }} />{/if}
</SystemPage>

<style>
	.bar { height: 6px; border-radius: 99px; background: var(--bg-sunk); overflow: hidden; margin-top: 8px; }
	.bar i { display: block; height: 100%; background: var(--accent); transition: width 0.25s ease; }
	.bar i.wait { width: 35%; animation: wait 1.2s ease-in-out infinite alternate; }
	@keyframes wait { from { margin-left: 0; } to { margin-left: 65%; } }
	th[scope='row'] .mono { white-space: nowrap; }
	/* The padlocks have a column of their own before the names, so that the names stay aligned. */
	th.indent { position: relative; padding-left: 36px; }
	.padlock { position: absolute; left: 12px; display: inline-flex; margin-top: 1px; color: var(--muted); }
	.padlock.opens-it { color: var(--ok); }
	.padlock.shut { color: var(--warn); }
	.clamp { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; }
	.choice { display: flex; gap: 10px; align-items: flex-start; cursor: pointer; }
	.choice input { margin: 3px 0 0; flex: none; }
	.choice span span { display: block; }
	.strong { font-weight: 600; }
	.sources { display: grid; gap: 10px; margin: 10px 0 0; padding: 0 0 0 23px; border: 0; min-width: 0; }
	.sources legend { padding: 0; margin-bottom: 8px; }
	.entries { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr)); gap: 10px; max-width: 600px; padding-left: 23px; }
	.sources .entry-note { padding-left: 23px; }
	.entry { max-width: 320px; }
	.unlock + .entry-note { margin-top: 6px; }
	.unlock { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-end; }
	.unlock .entry { flex: 1 1 200px; }
	.info { display: grid; gap: 12px; padding: 18px 20px 20px; }
	.info h2, .info h3, .info p { margin: 0; }
	.opened { color: var(--ok); display: inline-flex; vertical-align: -3px; }
	.opens { border: 1px solid var(--line); border-radius: 8px; padding: 12px; }
	.facts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 20px; margin: 0; }
	.facts > div { display: grid; grid-template-columns: 96px minmax(0, 1fr); gap: 8px; padding-bottom: 6px; border-bottom: 1px solid var(--line); }
	.facts dt { color: var(--muted); font-size: 12px; }
	.facts dd { margin: 0; overflow-wrap: anywhere; }
	.info-items { display: grid; gap: 8px; max-height: 38vh; overflow: auto; }
	.info-item { display: grid; gap: 4px; border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; }
	.members { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
</style>
