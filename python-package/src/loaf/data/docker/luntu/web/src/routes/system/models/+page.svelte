<script lang="ts">
	import { onDestroy } from 'svelte';
	import { api, type HubAuxiliary, type HubModel, type HubVariant } from '../../../lib/api';
	import { can, Loader, reloadOnCommand } from '../../../lib/app.svelte';
	import { confirmAction, runCommand } from '../../../lib/command.svelte';
	import Icon from '../../../lib/Icon.svelte';
	import SortHead from '../../../lib/SortHead.svelte';
	import { Sort } from '../../../lib/sort.svelte';
	import Info from '../../../lib/Info.svelte';
	import { List } from '../../../lib/list.svelte';
	import ListSearch from '../../../lib/ListSearch.svelte';
	import Loading from '../../../lib/Loading.svelte';
	import Pager from '../../../lib/Pager.svelte';
	import Section from '../../../lib/Section.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import Offer from '../../../lib/Offer.svelte';
	import { dateText, sizeText, system, type ModelRow, type SystemModels } from '../../../lib/system';

	type Key = 'name' | 'size' | 'time';
	type Kind = 'chat' | 'research';
	const REPOSITORY = /^[\w.-]+\/[\w.-]+$/;
	let data = $state<SystemModels | null>(null);
	let kind = $state<Kind>('chat');
	let repo = $state('');
	let quantization = $state('');
	let suggestions = $state<HubModel[]>([]);
	let showSuggestions = $state(false);
	let suggestActive = $state(-1);
	let suggestBusy = $state(false);
	let suggestError = $state('');
	let variants = $state<HubVariant[]>([]);
	let auxiliary = $state<HubAuxiliary[]>([]);
	let filesBusy = $state(false);
	let filesError = $state('');
	let suggestTimer: ReturnType<typeof setTimeout> | undefined;
	let filesTimer: ReturnType<typeof setTimeout> | undefined;
	let suggestSeq = 0, filesSeq = 0, lastRepository = '';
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
	const listOf = (k: Kind) => new List(() => rows(k), (m) => `${m.name} ${m.source ?? ''}`);
	const lists = { chat: listOf('chat'), research: listOf('research') };
	const groups: { kind: Kind; title: string; empty: string }[] = [
		{ kind: 'chat', title: 'Chat models', empty: 'No chat model is left. Open WebUI has nothing to chat with until you download one.' },
		{ kind: 'research', title: 'Research models', empty: 'No research model is left. Training needs one as its base.' }
	];
	const cleanSource = (value: string) => value.trim()
		.replace(/^https?:\/\/(?:www\.)?huggingface\.co\//i, '')
		.replace(/^hf\.co\//i, '')
		.replace(/\/+$/, '');
	function parseSource(value: string) {
		const text = cleanSource(value);
		const cut = text.indexOf(':');
		return cut < 0 ? { repository: text.trim(), quant: '' }
			: { repository: text.slice(0, cut).trim(), quant: text.slice(cut + 1).trim() };
	}
	const parsedSource = $derived(parseSource(repo));
	const repositoryReady = $derived(REPOSITORY.test(parsedSource.repository));
	const chosenQuant = $derived(quantization || parsedSource.quant);
	const valid = $derived(kind === 'chat'
		? repositoryReady && !!chosenQuant
			&& (variants.length ? variants.some((v) => v.quantization === chosenQuant && !v.split) : /^[\w.-]+$/.test(chosenQuant))
		: repositoryReady);
	const canonical = $derived(kind === 'chat' && chosenQuant ? `${parsedSource.repository}:${chosenQuant}` : parsedSource.repository);
	const compact = (n: number) => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : String(n);
	const canLocal = $derived(!!data && can('m.download'));
	const importReady = $derived(canLocal && !!importPath.trim() && !!importName.trim());
	const exportReady = $derived(canLocal && !!exportName && !!exportPath.trim());
	const modelChoices = $derived([...new Set([
		...(data?.chat ?? []).map((m) => m.name),
		...(data?.research ?? []).map((m) => m.name)
	])]);

	function clearLookup() {
		clearTimeout(filesTimer);
		filesSeq++;
		filesBusy = false;
		filesError = '';
		variants = [];
		auxiliary = [];
	}

	function scheduleFiles(repository: string) {
		clearLookup();
		if (kind !== 'chat' || !REPOSITORY.test(repository) || !online) return;
		const seq = filesSeq;
		filesBusy = true;
		filesTimer = setTimeout(async () => {
			try {
				const answer = await api.hubFiles(kind, repository);
				if (seq !== filesSeq) return;
				variants = answer.variants;
				auxiliary = answer.auxiliary;
				filesError = '';
				if (!quantization && !parseSource(repo).quant && variants.length === 1) quantization = variants[0].quantization;
			} catch (x) {
				if (seq !== filesSeq) return;
				variants = [];
				auxiliary = [];
				filesError = x instanceof Error ? x.message : String(x);
			} finally {
				if (seq === filesSeq) filesBusy = false;
			}
		}, 300);
	}

	function scheduleSearch(query: string) {
		clearTimeout(suggestTimer);
		const seq = ++suggestSeq;
		if (!online || query.length < 2) {
			suggestions = []; showSuggestions = false; suggestBusy = false; suggestError = '';
			return;
		}
		suggestBusy = true;
		suggestTimer = setTimeout(async () => {
			try {
				const answer = await api.hubModels(kind, query);
				if (seq !== suggestSeq) return;
				suggestions = answer.models;
				suggestActive = -1;
				showSuggestions = suggestions.length > 0;
				suggestError = '';
			} catch (x) {
				if (seq !== suggestSeq) return;
				suggestions = [];
				showSuggestions = false;
				suggestError = x instanceof Error ? x.message : String(x);
			} finally {
				if (seq === suggestSeq) suggestBusy = false;
			}
		}, 250);
	}

	function onRepoInput(event: Event) {
		const value = (event.currentTarget as HTMLInputElement).value;
		repo = value;
		const next = parseSource(value).repository;
		if (next !== lastRepository) {
			lastRepository = next;
			quantization = '';
			scheduleFiles(next);
		}
		suggestError = '';
		scheduleSearch(next);
	}

	function selectSuggestion(model: HubModel) {
		clearTimeout(suggestTimer);
		suggestSeq++;
		repo = model.id;
		quantization = '';
		lastRepository = model.id;
		suggestions = []; showSuggestions = false; suggestActive = -1; suggestBusy = false; suggestError = '';
		scheduleFiles(model.id);
	}

	function onRepoKey(event: KeyboardEvent) {
		if (event.key === 'ArrowDown' && suggestions.length) {
			event.preventDefault();
			showSuggestions = true;
			suggestActive = Math.min(suggestions.length - 1, suggestActive + 1);
		} else if (event.key === 'ArrowUp' && suggestions.length) {
			event.preventDefault();
			showSuggestions = true;
			suggestActive = Math.max(0, suggestActive - 1);
		} else if (event.key === 'Enter' && showSuggestions && suggestActive >= 0) {
			event.preventDefault();
			selectSuggestion(suggestions[suggestActive]);
		} else if (event.key === 'Escape') {
			showSuggestions = false;
		}
	}

	function setKind(next: Kind) {
		if (kind === next) return;
		kind = next;
		quantization = '';
		suggestions = []; showSuggestions = false; suggestActive = -1; suggestError = '';
		scheduleFiles(parsedSource.repository);
		scheduleSearch(parsedSource.repository);
	}

	function resetDownload() {
		clearTimeout(suggestTimer);
		clearLookup();
		suggestSeq++;
		repo = ''; quantization = ''; suggestions = []; showSuggestions = false; suggestActive = -1;
		suggestBusy = false; suggestError = ''; lastRepository = '';
	}

	onDestroy(() => {
		clearTimeout(suggestTimer);
		clearTimeout(filesTimer);
	});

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
		if (!valid) return;
		const name = kind === 'chat' ? `${parsedSource.repository}:${chosenQuant}` : parsedSource.repository;
		const ok = kind === 'chat'
			? await runCommand({ type: 'model.download', model: name })
			: await confirmAction({
				title: `Download ${name}?`, verb: 'Download', danger: false,
				text: 'The download runs in the background, and Jobs shows its progress. Every file is checked when it arrives.',
				run: () => api.download('model', name)
			});
		if (ok) resetDownload();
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
	<div class="card dl" data-help="models.download">
		<div class="row"><h2>Download from Hugging Face</h2><Info topic="models.download" /></div>
		<div class="row wrap end">
			<div class="seg" role="group" aria-label="Use the model for">
				{#each ['chat', 'research'] as k}<button data-testid="model-kind" aria-pressed={kind === k} class:on={kind === k} onclick={() => setKind(k as Kind)}>{k === 'chat' ? 'Chat' : 'Research'}</button>{/each}
			</div>
			<label class="field grow"><span>{kind === 'chat' ? 'GGUF repository and quantization' : 'Safetensors repository'}</span>
				<div class="repo-box">
					<input data-testid="model-repo" bind:value={repo} placeholder={kind === 'chat' ? 'owner/name or hf.co/owner/name:Q4_K_M' : 'owner/name or hf.co/owner/name'}
						autocomplete="off" spellcheck="false" role="combobox" aria-autocomplete="list"
						aria-expanded={showSuggestions} aria-controls="model-repo-suggestions"
						oninput={onRepoInput} onkeydown={onRepoKey} onblur={() => (showSuggestions = false)}
						onfocus={() => suggestions.length && (showSuggestions = true)} />
					{#if showSuggestions && suggestions.length}
						<ul class="suggestions" id="model-repo-suggestions" role="listbox" data-testid="model-suggestions">
							{#each suggestions as model, index (model.id)}
								<li role="option" aria-selected={index === suggestActive}>
									<button type="button" class="suggestion" class:on={index === suggestActive}
										onmousedown={(event) => event.preventDefault()} onclick={() => selectSuggestion(model)}>
										<span class="mono">{model.id}</span>
										{#if model.downloads != null}<span class="small muted">{compact(model.downloads ?? 0)} downloads</span>{/if}
									</button>
								</li>
							{/each}
						</ul>
					{/if}
				</div>
			</label>
			{#if kind === 'chat'}
				<label class="field quant"><span>Quantization</span>
					<select data-testid="model-variant" value={chosenQuant} disabled={!repositoryReady || filesBusy || !variants.length}
						onchange={(event) => (quantization = event.currentTarget.value)}>
						<option value="" disabled>{filesBusy ? 'Loading variants…' : variants.length ? 'Choose a quantization' : 'No quantization found'}</option>
						{#each variants as variant (variant.quantization)}
							<option value={variant.quantization} disabled={variant.split}>
								{variant.quantization}{#if variant.split}{' · split, not supported'}{:else if variant.size != null}{' · '}{sizeText(variant.size)}{/if}
							</option>
						{/each}
					</select>
				</label>
			{/if}
			<button class="btn primary" data-testid="model-download" disabled={!data || !online || !can('m.download') || !valid} onclick={download}>Download</button>
		</div>
		{#if suggestBusy}<div class="small muted" data-testid="model-search-status">Searching Hugging Face…</div>{/if}
		{#if suggestError}<div class="small error" role="alert">Hugging Face search: {suggestError}</div>{/if}
		{#if filesBusy}<div class="small muted" data-testid="model-files-status">Looking up model files…</div>{/if}
		{#if filesError}<div class="small error" role="alert">Model files: {filesError}</div>{/if}
		{#if kind === 'chat' && auxiliary.length}
			<div class="small muted aux" data-testid="model-auxiliary">
				<span>Also in this repository (not downloaded):</span>
				{#each auxiliary as item (item.file)}
					<span class="pill" title={item.file}>{item.role === 'draft' ? 'draft' : 'projector'} · {item.file.split('/').pop()}{#if item.size != null}{' · '}{sizeText(item.size)}{/if}</span>
				{/each}
			</div>
		{/if}
		{#if repositoryReady && (kind === 'research' || chosenQuant)}
			<p class="muted small" data-testid="model-canonical">Source: <span class="mono">hf.co/{canonical}</span></p>
		{/if}
		<p class="muted small">{!data ? 'Loading deployment mode...' : online ? 'Luntu pins the current commit and checks every file against its SHA-256.' : 'loaf is offline: downloads need the internet.'}</p>
		{#if !online}<Offer text="loaf is offline: downloads need the internet." onchanged={loader.run} />{/if}
	</div>
	<Section title="Local model file or folder" topic="models.local" fold="models-local" folded testid="local-model">
	<div class="card dl" data-testid="local-model-card">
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
				<input data-testid="local-export-path" bind:value={exportPath} placeholder="exported-model" title="A new or empty folder inside the folder for model exports."
					autocomplete="off" spellcheck="false"
					onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void exportModel(); } }} />
			</label>
			<button class="btn" data-testid="local-export-start" disabled={!exportReady} onclick={exportModel}>Export</button>
		</div>
		{#if data?.local_root}
			<p class="muted small" data-testid="local-model-note">Import from the project folder <span class="mono">{data.local_root}</span>, export to <span class="mono">{data.export_root}</span>; relative paths start there.</p>
		{/if}
	</div>
	</Section>
	{#each groups as g (g.kind)}
		{@const list = lists[g.kind]}
		<Section title={g.title} count={data ? list.total : ''} topic="models.list" testid="models-group-{g.kind}">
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
			{:else if list.total}
				<ListSearch {list} noun="models" testid="models-{g.kind}-search" />
				<div class="card flush">
					<table class="mid" data-testid="models-{g.kind}">
						<thead><tr>
							<SortHead sort={sorts[g.kind]} key="name" label="Name" testid="models-{g.kind}-sort-name" /><th>Origin</th>
							<SortHead sort={sorts[g.kind]} key="size" label="Size" testid="models-{g.kind}-sort-size" />
							<SortHead sort={sorts[g.kind]} key="time" label="Downloaded" testid="models-{g.kind}-sort-time" /><th></th>
						</tr></thead>
						<tbody>
							{#each list.shown as m (m.name)}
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
				<Pager {list} noun="models" testid="models-{g.kind}-pages" />
			{:else}<p class="muted">{g.empty}</p>{/if}
		</Section>
	{/each}
</SystemPage>

<style>
	table { min-width: 760px; }
	.dl { display: grid; gap: 10px; }
	.dl p { margin: 0; }
	.end { align-items: flex-end; }
	.grow { flex: 1 1 320px; }
	.quant { flex: 0 1 220px; }
	.repo-box { position: relative; }
	.suggestions {
		position: absolute; z-index: 20; left: 0; right: 0; top: calc(100% + 4px); margin: 0; padding: 4px;
		list-style: none; background: var(--bg-card); border: 1px solid var(--line); border-radius: 8px;
		box-shadow: var(--shadow); max-height: 260px; overflow-y: auto; display: grid; gap: 2px;
	}
	.suggestion {
		display: flex; justify-content: space-between; align-items: center; gap: 10px; width: 100%;
		border: 0; background: none; padding: 6px 8px; border-radius: 6px; text-align: left; cursor: pointer;
	}
	.suggestion:hover, .suggestion.on { background: var(--bg-hover); }
	.aux { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
	td, th { width: auto; }
	.skeleton { display: inline-block; height: 14px; border-radius: 7px; background: linear-gradient(90deg, var(--bg-sunk) 25%, var(--bg-hover) 50%, var(--bg-sunk) 75%); background-size: 200% 100%; animation: shimmer 1.2s linear infinite; }
	@keyframes shimmer { from { background-position: 200% 0; } to { background-position: -200% 0; } }
</style>
