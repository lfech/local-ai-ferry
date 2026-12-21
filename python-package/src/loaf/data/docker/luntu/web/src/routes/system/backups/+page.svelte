<script lang="ts">
	import { can, fail, reloadOnCommand } from '../../../lib/app.svelte';
	import { runCommand } from '../../../lib/command.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import PartTree from '../../../lib/PartTree.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import { dateText, sizeText, system, type Backup, type BackupNode, type Backups } from '../../../lib/system';

	// Back up, restore and delete exports of this deployment (CTL-14). Every change is a typed command with its plan.
	let data = $state<Backups | null>(null);
	let creating = $state(false);
	let createParts = $state<string[]>([]);
	let restoring = $state<string | null>(null);
	let restoreParts = $state<string[]>([]);
	reloadOnCommand(() => system.backups().then((d) => (data = d)).catch(fail), 5000);

	const leaves = (n: BackupNode): BackupNode[] => (n.children?.length ? n.children.flatMap(leaves) : [n]);
	const defaults = (nodes: BackupNode[]) => nodes.flatMap(leaves).filter((l) => l.available !== false && l.default !== false).map((l) => l.id);
	const contents = (b: Backup) => b.parts.map((g) => g.label).join(', ');
	const busy = $derived(!!data?.running);
	const mayChange = $derived(can('x.backups') && !busy);
	const restoreOf = $derived(data?.backups.find((b) => b.name === restoring) ?? null);

	function openCreate() {
		createParts = defaults(data?.parts ?? []);
		restoring = null;
		creating = true;
	}
	function openRestore(b: Backup) {
		restoreParts = defaults(b.parts);
		creating = false;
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

<SystemPage id="backups" title="Backups" note="Exports of this deployment, each a folder with an archive and the launcher that imports it. Creating and restoring stop the services they need and start them again afterwards.">
	{#snippet actions()}
		<button class="btn primary" data-testid="backup-new" disabled={!mayChange || !data?.writable || creating} onclick={openCreate}><Icon name="plus" /> New backup</button>
	{/snippet}
	{#if data}
		<p class="small muted">Folder <span class="mono">{data.dir}</span>{#if !data.writable} · not writable{/if}</p>
		{#if data.running}
			<div class="card small" role="status" data-testid="backup-running"><strong>{data.running.title}</strong>{#if data.running.progress} · {data.running.progress}{/if}</div>
		{/if}

		{#if creating}
			<div class="card detail" data-testid="backup-create">
				<div class="row"><h2 class="grow">New backup</h2><button class="btn ghost icon-btn" title="Close" aria-label="Close" onclick={() => (creating = false)}><Icon name="close" /></button></div>
				<p class="small muted">Choose the parts. The checked ones are this deployment's defaults.{#if !data.launcher} This installation has no standalone launcher, so the folder carries none: import it with an installed loaf.{/if}</p>
				<PartTree nodes={data.parts} bind:selected={createParts} testid="create-part" />
				<div class="row end">
					<button class="btn primary" data-testid="backup-create-go" disabled={!mayChange || !createParts.length} onclick={create}>Create backup</button>
				</div>
			</div>
		{/if}

		{#if restoreOf}
			<div class="card detail" data-testid="backup-restore">
				<div class="row"><h2 class="grow">Restore {restoreOf.name}</h2><button class="btn ghost icon-btn" title="Close" aria-label="Close" onclick={() => (restoring = null)}><Icon name="close" /></button></div>
				<p class="small muted">The checked parts replace this deployment's: their current data is emptied once the archive has been checked, and a restore that fails after that leaves them partly restored, so create a backup of the current state first if you may need it. Restoring Luntu's own data pauses Luntu until it is done.</p>
				<PartTree nodes={restoreOf.parts} bind:selected={restoreParts} testid="restore-part" />
				<div class="row end">
					<button class="btn primary danger" data-testid="backup-restore-go" disabled={!mayChange || !restoreParts.length} onclick={restore}>Restore</button>
				</div>
			</div>
		{/if}

		{#if data.backups.length}
			<div class="card flush">
				<table class="mid" data-testid="backups-table">
					<thead><tr><th>Backup</th><th>Created</th><th>Size</th><th>Contents</th><th></th></tr></thead>
					<tbody>
						{#each data.backups as b (b.name)}
							<tr data-testid="backup-row" data-backup={b.name}>
								<th scope="row"><span class="mono">{b.name}</span>{#if b.namespace}<div class="small muted">{b.namespace}</div>{/if}</th>
								<td class="muted small nowrap">{dateText(b.created)}</td>
								<td class="nowrap">{sizeText(b.size)}</td>
								<td class="small">
									{#if b.error}<span class="error" title={b.error}>Unreadable: {b.error}</span>
									{:else}{contents(b)}{#if !b.launcher} <span class="pill muted" title="Import it with an installed loaf">no launcher</span>{/if}{/if}
								</td>
								<td><div class="btns">
									<button class="btn" data-testid="backup-restore-open" disabled={!mayChange || !!b.error} onclick={() => openRestore(b)}>Restore</button>
									<button class="btn ghost icon-btn danger" title="Delete backup" aria-label="Delete {b.name}" data-testid="backup-delete" disabled={!mayChange} onclick={() => remove(b)}><Icon name="trash" /></button>
								</div></td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{:else}
			<p class="muted" data-testid="backups-empty">No backup yet.</p>
		{/if}
	{:else}<div class="muted">Loading...</div>{/if}
</SystemPage>
