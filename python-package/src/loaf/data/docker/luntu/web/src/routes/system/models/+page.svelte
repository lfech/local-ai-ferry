<script lang="ts">
	import { api } from '../../../lib/api';
	import { can, Loader, reloadOnCommand } from '../../../lib/app.svelte';
	import { confirmAction, runCommand } from '../../../lib/command.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import SortHead from '../../../lib/SortHead.svelte';
	import { Sort } from '../../../lib/sort.svelte';
	import Loading from '../../../lib/Loading.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import Offer from '../../../lib/Offer.svelte';
	import { dateText, sizeText, system, type ModelRow, type SystemModels } from '../../../lib/system';

	type Key = 'name' | 'size' | 'time';
	type Kind = 'chat' | 'research';
	let data = $state<SystemModels | null>(null);
	let kind = $state<Kind>('chat');
	let repo = $state('');
	let importPath = $state('');
	let importName = $state('');
	let exportName = $state('');
	let exportPath = $state('');
	let renaming = $state<{ kind: Kind; name: string; to: string } | null>(null);
	const sorts = { chat: new Sort<Key>('name', { size: -1, time: -1 }), research: new Sort<Key>('name', { size: -1, time: -1 }) };
	const loader = new Loader(() => system.models().then((d) => (data = d)), () => data !== null);
	reloadOnCommand(loader.run, 5000);
	// An account that only downloads models sees no buttons for what it may not do.
	const mayEdit = $derived(can('m.edit'));
	const showEdit = $derived(mayEdit || can('s.view'));

	const online = $derived(data?.online ?? false);
	const rows = (k: Kind) => sorts[k].rows(data?.[k] ?? [], (m, key) => (key === 'name' ? m.name : key === 'size' ? m.size : m.time), (m) => m.name);
	const groups: { kind: Kind; title: string; empty: string }[] = [
		{ kind: 'chat', title: 'Chat models', empty: 'No chat model is left. Open WebUI has nothing to chat with until you download one.' },
		{ kind: 'research', title: 'Research models', empty: 'No research model is left. Training needs one as its base.' }
	];
	const valid = $derived(kind === 'chat' ? /^[\w.-]+\/[\w.-]+(:[\w.-]+)?$/.test(repo.trim()) : /^[\w.-]+\/[\w.-]+$/.test(repo.trim()));
	const modelChoices = $derived([...new Set([
		...(data?.chat ?? []).map((m) => m.name),
		...(data?.research ?? []).map((m) => m.name)
	])]);
	const canLocal = $derived(!!data && can('m.download'));
	const importReady = $derived(canLocal && !!importPath.trim() && !!importName.trim());
	const exportReady = $derived(canLocal && !!exportName && !!exportPath.trim());

	async function importModel() {
		const path = importPath.trim();
		const name = importName.trim();
		if (!importReady || !path || !name) return;
		if (await runCommand({ type: 'model.import', path, name })) {
			importPath = '';
			importName = '';
		}
	}
	async function exportModel() {
		const path = exportPath.trim();
		if (!exportReady || !exportName || !path) return;
		if (await runCommand({ type: 'model.export', name: exportName, path })) exportPath = '';
	}

	async function download() {
		const name = repo.trim();
		const ok = kind === 'chat'
			? await runCommand({ type: 'model.download', model: name })
			: await confirmAction({
				title: `Download ${name}?`, verb: 'Download', danger: false,
				text: 'The download runs in the background. Jobs shows its progress. Luntu pins the current commit and checks every file against its SHA-256.',
				run: () => api.download('model', name)
			});
		if (ok) repo = '';
	}
	async function rename() {
		const r = renaming;
		if (!r) return;
		if (r.to.trim() && r.to.trim() !== r.name && (await runCommand({ type: 'model.rename', kind: r.kind, name: r.name, new: r.to.trim() }))) renaming = null;
	}
	const remove = (k: Kind, m: ModelRow) => runCommand({ type: 'model.delete', kind: k, name: m.name });
</script>

<SystemPage id="models" title="Models" note={showEdit ? 'Every model of this deployment, for chat and for research.' : 'Every model of this deployment. This account can download, import and export models; renaming and deleting need the permission Rename and delete models.'}>
	{#snippet actions()}
		<button class="btn" data-testid="restore-defaults" disabled={!data?.missing_defaults.length || !online || !can('m.download')} onclick={() => runCommand({ type: 'models.restore' })}>Restore default models</button>
	{/snippet}

	{#if data === null && loader.error}<Loading {loader} />{/if}
	{#if data?.error}<div class="card error small" role="alert">{data.error}<Offer text={data.error} onchanged={loader.run} /></div>{/if}
	<div class="card dl">
		<h2>Download from Hugging Face</h2>
		<div class="row wrap end">
			<div class="seg" role="group" aria-label="Use the model for">
				{#each ['chat', 'research'] as k}<button data-testid="model-kind" aria-pressed={kind === k} class:on={kind === k} onclick={() => (kind = k as Kind)}>{k === 'chat' ? 'Chat' : 'Research'}</button>{/each}
			</div>
			<label class="field grow"><span>{kind === 'chat' ? 'GGUF repository and quantization' : 'Safetensors repository'}</span>
				<input data-testid="model-repo" bind:value={repo} placeholder={kind === 'chat' ? 'OWNER/REPO:Q4_K_M' : 'OWNER/REPO'} autocomplete="off" spellcheck="false" />
			</label>
			<button class="btn primary" data-testid="model-download" disabled={!data || !online || !can('m.download') || !valid} onclick={download}>Download</button>
		</div>
		<p class="muted small">{!data ? 'Loading deployment mode...' : online ? 'Luntu pins the current commit and checks every file against its SHA-256.' : 'loaf is offline: downloads need the internet.'}</p>
		{#if !online}<Offer text="loaf is offline: downloads need the internet." onchanged={loader.run} />{/if}
	</div>
	<div class="card dl" data-testid="local-model-card">
		<h2>Local model file or folder</h2>
		<div class="row wrap end" data-testid="local-import-form">
			<label class="field grow"><span>Source path</span>
				<input data-testid="local-import-path" bind:value={importPath} placeholder="models/local-model" autocomplete="off" spellcheck="false" />
			</label>
			<label class="field grow"><span>Name</span>
				<input data-testid="local-import-name" bind:value={importName} placeholder="new-model" autocomplete="off" spellcheck="false"
					onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void importModel(); } }} />
			</label>
			<button class="btn" data-testid="local-import-start" disabled={!importReady} onclick={importModel}>Import</button>
		</div>
		<div class="row wrap end" data-testid="local-export-form">
			<label class="field grow"><span>Model</span>
				<select data-testid="local-export-model" bind:value={exportName}>
					<option value="" disabled>{modelChoices.length ? 'Choose a model' : 'No model available'}</option>
					{#each modelChoices as name}<option value={name}>{name}</option>{/each}
				</select>
			</label>
			<label class="field grow"><span>Destination path (new or empty folder)</span>
				<input data-testid="local-export-path" bind:value={exportPath} placeholder="models/exported-model" title="Choose a new or empty folder inside the project folder."
					autocomplete="off" spellcheck="false"
					onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void exportModel(); } }} />
			</label>
			<button class="btn" data-testid="local-export-start" disabled={!exportReady} onclick={exportModel}>Export</button>
		</div>
		{#if data?.local_root}
			<p class="muted small" data-testid="local-model-note">Paths are inside the project folder <span class="mono">{data.local_root}</span>; relative paths start there.</p>
		{/if}
	</div>
	{#each groups as g (g.kind)}
		{@const list = rows(g.kind)}
		<section class="group">
			<h2>{g.title}</h2>
			{#if data === null && loader.error}<!-- shown above -->
			{:else if data === null}
				<div class="card flush" data-testid="models-loading" style="padding:0;overflow-x:auto">
					<table class="mid" aria-busy="true" aria-label="Loading {g.title}">
						<thead><tr><th>Name</th><th>Origin</th><th>Size</th><th>Downloaded</th><th></th></tr></thead>
						<tbody>
							{#each Array(4) as _, i (i)}
								<tr class="placeholder-row">
									<td><span class="skeleton" style="width:{120 + i * 18}px"></span></td>
									<td><span class="skeleton" style="width:72px"></span></td>
									<td><span class="skeleton" style="width:56px"></span></td>
									<td><span class="skeleton" style="width:76px"></span></td><td></td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{:else if list.length}
				<div class="card flush">
					<table class="mid" data-testid="models-{g.kind}">
						<thead><tr>
							<SortHead sort={sorts[g.kind]} key="name" label="Name" testid="models-{g.kind}-sort-name" /><th>Origin</th>
							<SortHead sort={sorts[g.kind]} key="size" label="Size" testid="models-{g.kind}-sort-size" />
							<SortHead sort={sorts[g.kind]} key="time" label="Downloaded" testid="models-{g.kind}-sort-time" /><th></th>
						</tr></thead>
						<tbody>
							{#each list as m (m.name)}
								{@const editing = renaming?.kind === g.kind && renaming.name === m.name}
								<tr data-testid="model-row" data-model={m.name}>
									<th scope="row">
										{#if editing && renaming}<input aria-label="New name" data-testid="model-rename-input" bind:value={renaming.to}
											onkeydown={(e) => { if (e.key === 'Enter') rename(); if (e.key === 'Escape') renaming = null; }} />{:else}{m.name}{/if}
									</th>
									<td class="muted small">{m.source}</td>
									<td class="nowrap">{sizeText(m.size)}</td>
									<td class="muted small nowrap">{dateText(m.time)}</td>
									<td><div class="btns">
										{#if editing}
											<button class="btn ghost icon-btn" title="Save name" aria-label="Save name" data-testid="model-rename-save" disabled={!can('m.edit')} onclick={rename}><Icon name="check" /></button>
											<button class="btn ghost icon-btn" title="Cancel" aria-label="Cancel rename" onclick={() => (renaming = null)}><Icon name="close" /></button>
										{:else if showEdit}
											<button class="btn ghost icon-btn" title="Rename model" aria-label="Rename {m.name}" data-testid="model-rename" disabled={!can('m.edit')} onclick={() => (renaming = { kind: g.kind, name: m.name, to: m.name })}><Icon name="pencil" /></button>
											<button class="btn ghost icon-btn danger" title="Delete model" aria-label="Delete {m.name}" data-testid="model-delete" disabled={!can('m.edit')} onclick={() => remove(g.kind, m)}><Icon name="trash" /></button>
										{/if}
									</div></td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{:else}<p class="muted">{g.empty}</p>{/if}
		</section>
	{/each}
</SystemPage>

<style>
	table { min-width: 760px; }
	.dl { display: grid; gap: 10px; }
	.dl p { margin: 0; }
	.end { align-items: flex-end; }
	.grow { flex: 1 1 320px; }
	.group { display: grid; gap: 8px; }
	.group p { margin: 0; }
	td, th { width: auto; }
	.skeleton { display: inline-block; height: 14px; border-radius: 7px; background: linear-gradient(90deg, var(--bg-sunk) 25%, var(--bg-hover) 50%, var(--bg-sunk) 75%); background-size: 200% 100%; animation: shimmer 1.2s linear infinite; }
	@keyframes shimmer { from { background-position: 200% 0; } to { background-position: -200% 0; } }
</style>
