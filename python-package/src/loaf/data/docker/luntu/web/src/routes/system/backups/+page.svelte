<script lang="ts">
	import { can, Loader, reloadOnCommand } from '../../../lib/app.svelte';
	import { errorText, runCommand } from '../../../lib/command.svelte';
	import BackupSelector from '../../../lib/BackupSelector.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import Modal from '../../../lib/Modal.svelte';
	import { List } from '../../../lib/list.svelte';
	import ListSearch from '../../../lib/ListSearch.svelte';
	import Loading from '../../../lib/Loading.svelte';
	import Pager from '../../../lib/Pager.svelte';
	import { Sort } from '../../../lib/sort.svelte';
	import SortHead from '../../../lib/SortHead.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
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
	const loader = new Loader(() => system.backups().then((d) => (data = d)), () => data !== null);
	reloadOnCommand(loader.run, 5000);

	const leaves = (n: BackupNode): BackupNode[] => (n.children?.length ? n.children.flatMap(leaves) : [n]);
	const defaults = (nodes: BackupNode[]) => nodes.flatMap(leaves).filter((l) => l.available !== false && l.default !== false).map((l) => l.id);
	const contents = (b: Backup) => b.parts.map((g) => g.label).join(', ');
	const partLabels = (b: Backup) => b.parts.flatMap(leaves).map((l) => l.label).join(', ');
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
	const createFacts = $derived<{ label: string; value: string; mono?: boolean }[]>(data ? [
		{ label: 'Folder', value: data.dir + (data.writable ? '' : ' · not writable'), mono: true },
		{ label: 'Launcher', value: data.launcher ? 'included in the folder' : 'no launcher — import with an installed loaf' },
		{ label: 'Start', value: 'nothing is selected; Recommended parts selects what most exports need' },
	] : []);
	const restoreFacts = $derived.by(() => {
		const b = restoreOf;
		if (!b) return [];
		const facts: { label: string; value: string; mono?: boolean }[] = [
			{ label: 'Created', value: when(b.created ?? undefined) },
			{ label: 'Deployment', value: b.namespace || '—' },
		];
		if (b.details) {
			facts.push(
				{ label: 'Created by', value: `${origin(b.details)} · loaf ${b.details.loaf ?? 'unknown'} · archive format ${b.details.version ?? '?'}` },
				{ label: 'Data size', value: `${sizeText(b.details.bytes)} in ${b.details.files} files` },
				{ label: 'Folder size', value: `${sizeText(b.size)}${b.details.archive ? ` · ${b.details.archive}` : ''}`, mono: !!b.details.archive },
				{ label: 'Launcher', value: b.launcher ? 'included' : 'not included — import with an installed loaf' },
			);
		} else {
			facts.push({ label: 'Launcher', value: b.launcher ? 'included' : 'not included — import with an installed loaf' });
		}
		return facts;
	});
	const runningShare = $derived(progressPercent(data?.running?.progress));

	function clearInspect() {
		inspectSeq++;
		inspected = null;
		inspecting = false;
		inspectError = '';
	}
	function closeInfo() {
		info = null;
		clearInspect();
	}
	function openInfo(b: Backup) {
		clearInspect();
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
		createTree = data?.parts ?? [];
		createParts = [];
		restoring = null;
		closeInfo();
		creating = true;
		const ticket = ++createLoad;
		system.backupParts().then((parts) => {
			if (creating && ticket === createLoad) createTree = parts;
		}).catch(() => {});
	}
	function openRestore(b: Backup) {
		restoreParts = defaults(b.parts);
		creating = false;
		closeInfo();
		restoring = b.name;
	}
	async function create() {
		if (await runCommand({ type: 'backup.create', parts: createParts })) creating = false;
	}
	async function restore() {
		if (restoreOf && (await runCommand({ type: 'backup.restore', name: restoreOf.name, parts: restoreParts }))) restoring = null;
	}
	const remove = (b: Backup) => runCommand({ type: 'backup.delete', name: b.name });
</script>

<SystemPage id="backups" title="Exports" note="Exports of this deployment, each a folder with an archive and the launcher that imports it. Exporting and restoring stop the services they need and start them again afterwards.">
	{#snippet actions()}
		<button class="btn primary" data-testid="backup-new" disabled={!mayChange || !data?.writable || creating} onclick={openCreate}><Icon name="plus" /> New export</button>
	{/snippet}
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
			<BackupSelector title="New export" testid="backup-create" partstestid="create-part"
				facts={createFacts}
				intro="Choose what the export saves. Parts that need another part take it along. Services that write the selected volumes stop for the export and start again afterwards."
				nodes={createTree} bind:selected={createParts} recommended={defaults(createTree)} confirmLabel="Export" folded
				disabled={!mayChange || !data.writable || !createParts.length} onconfirm={create} oncancel={() => (creating = false)} />
		{/if}

		{#if restoreOf}
			<BackupSelector title="Restore {restoreOf.name}" testid="backup-restore" partstestid="restore-part"
				facts={restoreFacts}
				intro="The checked parts replace this deployment's: their current data is moved aside once the archive has been checked and put back if the restore fails. Restoring Luntu's own data pauses Luntu until it is done, then reloads it with the restored settings and accounts."
				nodes={restoreOf.parts} bind:selected={restoreParts} confirmLabel="Restore"
				disabled={!mayChange || !restoreParts.length} onconfirm={restore} oncancel={() => (restoring = null)} />
		{/if}

		{#if data.backups.length}
			<ListSearch {list} noun="exports" testid="backups-search" />
			<div class="card flush">
				<table class="mid" data-testid="backups-table">
					<thead><tr><SortHead {sort} key="name" label="Export" /><SortHead {sort} key="created" label="Created" /><SortHead {sort} key="size" label="Size" /><th>Contents</th><th></th></tr></thead>
					<tbody>
						{#each list.shown as b (b.name)}
							<tr data-testid="backup-row" data-backup={b.name}>
								<th scope="row"><span class="mono">{b.name}</span><div class="small muted">
									{#if b.details}{origin(b.details)}{' · '}loaf {b.details.loaf ?? 'unknown'}{#if b.details.version != null}{' · '}format {b.details.version}{/if}{:else if b.namespace}{b.namespace}{/if}
								</div></th>
								<td class="muted small nowrap">{dateText(b.created)}</td>
								<td class="nowrap">{sizeText(b.size)}{#if b.details}<div class="small muted">{sizeText(b.details.bytes)} data · {b.details.files} files</div>{/if}</td>
								<td class="small">
									{#if b.error}<span class="error" title={b.error}>Unreadable: {b.error}</span>
									{:else}{contents(b)}{#if b.parts.length}<div class="small muted clamp" title={partLabels(b)}>{partLabels(b)}</div>{/if}{#if !b.launcher} <span class="pill muted" title="Import it with an installed loaf">no launcher</span>{/if}{/if}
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
					<div class="row end">
						<button class="btn" data-testid="backup-info-done" onclick={closeInfo}>Close</button>
						{#if can('s.view') && !infoShown.error && !inspectError}<button class="btn" data-testid="backup-info-verify" onclick={() => runCommand({ type: 'backup.verify', name: infoShown.name })}>Verify</button>{/if}
						{#if !infoShown.error}<button class="btn primary" data-testid="backup-info-restore" disabled={!mayChange} onclick={() => openRestore(infoShown)}>Restore</button>{/if}
					</div>
				</div>
			</Modal>
		{/if}
	{:else}<Loading {loader} />{/if}
</SystemPage>

<style>
	.bar { height: 6px; border-radius: 99px; background: var(--bg-sunk); overflow: hidden; margin-top: 8px; }
	.bar i { display: block; height: 100%; background: var(--accent); transition: width 0.25s ease; }
	.bar i.wait { width: 35%; animation: wait 1.2s ease-in-out infinite alternate; }
	@keyframes wait { from { margin-left: 0; } to { margin-left: 65%; } }
	th[scope='row'] .mono { white-space: nowrap; }
	.clamp { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; }
	.info { display: grid; gap: 12px; padding: 18px 20px 20px; }
	.info h2, .info h3, .info p { margin: 0; }
	.facts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 20px; margin: 0; }
	.facts > div { display: grid; grid-template-columns: 96px minmax(0, 1fr); gap: 8px; padding-bottom: 6px; border-bottom: 1px solid var(--line); }
	.facts dt { color: var(--muted); font-size: 12px; }
	.facts dd { margin: 0; overflow-wrap: anywhere; }
	.info-items { display: grid; gap: 8px; max-height: 38vh; overflow: auto; }
	.info-item { display: grid; gap: 4px; border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; }
	.members { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
</style>
