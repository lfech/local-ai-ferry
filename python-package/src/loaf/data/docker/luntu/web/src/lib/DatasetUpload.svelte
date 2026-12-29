<script lang="ts">
	import { api, type Id, type Source, type Upload } from './api';
	import { can } from './app.svelte';

	// Uploads a JSONL dataset, or a tar archive as an unprepared dataset source (RUI-5). Without projectId the dataset
	// belongs to no training.
	let { projectId, onuploaded }: { projectId?: Id; onuploaded: () => Promise<unknown> } = $props();

	const ARCHIVE = /\.(tar\.gz|tgz|tar)$/i;
	let name = $state('');
	let hostPath = $state('');
	let files = $state<FileList | undefined>();
	let busy = $state(false);
	let error = $state('');
	let upload = $state<Upload | null>(null);
	let source = $state<Source | null>(null);
	const file = $derived(files?.[0]);
	const many = $derived((files?.length ?? 0) > 1 && !hostPath.trim());
	let sent = $state<{ done: number; bad: string[]; collection: string } | null>(null); // what an upload of several files made
	const host = $derived(hostPath.trim());
	const archive = $derived(!!file && ARCHIVE.test(file.name));
	const hostArchive = $derived(!!host && ARCHIVE.test(host));
	const hostStem = (path: string) => path.split(/[\\/]/).pop()!.replace(ARCHIVE, '').replace(/\.jsonl?$/i, '');

	/** Each JSONL file becomes a dataset, and together they are a collection when it gets a name. */
	async function sendAll(all: File[], collection: string) {
		const archive = all.find((f) => ARCHIVE.test(f.name));
		if (archive) throw new Error(`Upload ${archive.name} by itself: an archive becomes a source of its own.`);
		const made: Id[] = [];
		sent = { done: 0, bad: [], collection };
		try {
			for (const f of all) {
				const answer = await api.upload(f.name.replace(/\.jsonl?$/i, ''), f, projectId);
				if (answer.id !== undefined) made.push(answer.id);
				sent = { ...sent, done: sent.done + 1, bad: answer.errors.length ? [...sent.bad, f.name] : sent.bad };
			}
		} finally {
			if (made.length && collection) await api.collectDatasets(made, collection);
			await onuploaded();
		}
	}

	async function send(e: SubmitEvent) {
		e.preventDefault();
		if (!file && !host) return;
		const form = e.currentTarget as HTMLFormElement;
		busy = true;
		error = '';
		upload = source = null;
		sent = null;
		try {
			if (many) await sendAll([...files!], name.trim());
			else if (host) {
				if (hostArchive) source = await api.uploadSourceHost(name.trim() || hostStem(host), host);
				else upload = await api.uploadHost(name.trim() || hostStem(host), host, projectId);
			} else if (file) {
				if (archive) source = await api.uploadSource(name.trim() || file.name.replace(ARCHIVE, ''), file);
				else upload = await api.upload(name.trim() || file.name.replace(/\.jsonl?$/i, ''), file, projectId);
			}
			name = '';
			hostPath = '';
			form.reset();
			files = undefined;
			if (!sent) await onuploaded();
		} catch (x) {
			error = x instanceof Error ? x.message : String(x);
		} finally {
			busy = false;
		}
	}
</script>

{#if can('r.run')}
	<form class="card up" onsubmit={send} data-testid="dataset-upload">
		<strong>Upload a JSONL dataset or an unprepared dataset archive</strong>
		<div class="row wrap end">
			<label class="field grow"><span>{many ? 'Collection (optional)' : 'Name (optional)'}</span><input bind:value={name} data-testid="dataset-name" placeholder={many ? 'Keeps them together' : 'pcb-qa v2'} maxlength="80" /></label>
			<label class="field grow"><span>Host path (optional)</span><input bind:value={hostPath} data-testid="dataset-host-path" placeholder="/path/to/data.jsonl or source.tar.gz" autocomplete="off" spellcheck="false" /></label>
			<label class="field grow"><span>{many ? `${files!.length} files` : 'File'}</span><input type="file" multiple accept=".jsonl,.json,.tar,.gz,.tgz,application/json,application/gzip,application/x-tar" bind:files /></label>
			<button class="btn primary" disabled={(!file && !host) || busy}>{busy ? (sent ? `Uploading ${sent.done + 1}...` : 'Uploading...') : 'Upload'}</button>
		</div>
		<p class="muted small">A host path on this machine, inside the dataset sources folder, is read through the command guard; leave the file empty to use it. A .tar, .tar.gz or .tgz archive becomes a dataset source with any supported files, ready for Prepare. <a href="#/about/dataset-file-support">Dataset file support</a></p>
		{#if error}<div class="error" role="alert">{error}</div>{/if}
		{#if sent && !busy}<div role="status" class="small" data-testid="uploaded-many"><span class="pill {sent.bad.length ? 'failed' : 'succeeded'}">{sent.bad.length ? 'Needs fixes' : 'Valid'}</span> {sent.done} datasets{sent.collection ? ` in ${sent.collection}` : ''}{#if sent.bad.length}. With errors: {sent.bad.join(', ')}{/if}</div>{/if}
		{#if source}<div role="status" class="small" data-testid="source-uploaded"><span class="pill succeeded">Uploaded</span> <strong>{source.name}</strong>: {source.files} files. Use {source.mode === 'import' ? 'Import' : 'Prepare'} in its row below to turn it into a dataset.</div>{/if}
		{#if upload}
			<div role="status">
				<span class="pill {upload.errors.length ? 'failed' : 'succeeded'}">{upload.errors.length ? 'Needs fixes' : 'Valid'}</span>
				{upload.rows} rows, format {upload.format}
			</div>
			{#if upload.errors.length}<ul class="error small">{#each upload.errors.slice(0, 20) as er}<li>{er}</li>{/each}</ul>{/if}
			{#if upload.sample.length}<pre class="sample">{upload.sample.slice(0, 3).map((s) => JSON.stringify(s, null, 1)).join('\n')}</pre>{/if}
		{/if}
	</form>
{/if}

<style>
	.up { display: grid; gap: 10px; }
	.up p { margin: 0; }
	.end { align-items: flex-end; }
	.grow { flex: 1; min-width: 160px; }
	.sample { background: var(--bg-sunk); border-radius: 8px; padding: 10px; overflow-x: auto; max-height: 260px; margin: 0; white-space: pre-wrap; word-break: break-word; }
	ul { margin: 0; padding-left: 18px; }
</style>
