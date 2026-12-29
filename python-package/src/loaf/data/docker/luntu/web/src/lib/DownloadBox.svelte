<script lang="ts">
	import { onMount } from 'svelte';
	import { api, ACTIVE, ApiError, type Id, type Run } from './api';
	import { app } from './app.svelte';
	import { parseHubSource, REPOSITORY, searchText } from './hub';
	import HubSearch from './HubSearch.svelte';
	import Icon from './Icon.svelte';
	import Offer from './Offer.svelte';

	// Hugging Face download. Shown only when `[online] enabled` is on; otherwise a muted hint.
	let { kind }: { kind: 'model' | 'dataset' } = $props();
	let repository = $state('');
	let revision = $state('');
	let busy = $state(false);
	let err = $state('');
	let search = $state<HubSearch>();
	let searching = $state(false);
	let searchError = $state('');
	let queued = $state<{ id?: Id } | null>(null);
	let job = $state<Run | null>(null);
	let timer: ReturnType<typeof setInterval> | undefined;
	const pct = $derived(job?.progress == null ? null : Math.round(job.progress * 100));
	onMount(() => () => clearInterval(timer));
	async function watch(id: Id) {
		clearInterval(timer);
		const poll = async () => {
			try {
				job = await api.run(id);
				if (!ACTIVE.includes(job.status)) clearInterval(timer);
			} catch { /* keep the last state */ }
		};
		await poll();
		if (job && ACTIVE.includes(job.status)) timer = setInterval(poll, 1500);
	}

	// What was typed or pasted: owner/name or a link to the repository page, whose …/tree/REV/… names the revision.
	const source = $derived(parseHubSource(repository, kind));
	const chosenRevision = $derived(revision.trim() || source.revision);
	const valid = $derived(REPOSITORY.test(source.repository));
	const pagePath = $derived(kind === 'dataset' ? `datasets/${source.repository}` : source.repository);
	const find = (text: string) => (kind === 'dataset' ? api.hubDatasets(text).then((a) => a.datasets) : api.hubModels('research', text).then((a) => a.models));

	async function go(e: SubmitEvent) {
		e.preventDefault();
		busy = true;
		err = '';
		queued = null;
		try {
			queued = await api.download(kind, source.repository, chosenRevision || undefined);
			job = null;
			if (queued.id !== undefined) void watch(queued.id);
			repository = revision = '';
			search?.reset();
		} catch (x) {
			err = x instanceof ApiError && x.status === 403 ? 'Downloads are off: switch the deployment online in Luntu → Overview.' : x instanceof Error ? x.message : String(x);
		} finally {
			busy = false;
		}
	}
</script>

{#if app.online}
	<form class="card dl" onsubmit={go}>
		<div class="row wrap">
			<label class="field grow"><span>Download a {kind} from Hugging Face</span>
				<HubSearch bind:this={search} bind:value={repository} bind:busy={searching} bind:error={searchError} testid="{kind}-repo"
					placeholder="owner/name or a link to the {kind}" enabled={app.online}
					query={(value) => searchText(parseHubSource(value, kind), value)} search={find} />
			</label>
			<button class="btn primary" disabled={!valid || busy}><Icon name="download" /> Download</button>
		</div>
		{#if searching}<div class="small muted" role="status" data-testid="{kind}-search-status">Searching Hugging Face…</div>{/if}
		{#if searchError}<div class="small error" role="alert">Hugging Face search: {searchError}</div>{/if}
		{#if valid}
			<p class="small muted" data-testid="{kind}-canonical">Source: <span class="mono">huggingface.co/{pagePath}</span>{#if chosenRevision}{' '}at <span class="mono">{chosenRevision}</span>{/if}</p>
		{/if}
		<details>
			<summary class="small muted">Advanced</summary>
			<label class="field"><span>Revision (branch, tag or commit; the commit is pinned)</span><input bind:value={revision} placeholder={source.revision || 'main'} autocomplete="off" spellcheck="false" /></label>
		</details>
		{#if err}<div class="error small" role="alert">{err}</div><Offer text={err} onchanged={() => (err = '')} />{/if}
		{#if queued}
			<div class="small" role="status">Download queued. Follow it in <a href={queued.id !== undefined ? `#/jobs/${queued.id}` : '#/jobs'}>Jobs</a>.</div>
			{#if !job && queued.id !== undefined}
				<div class="dl-progress" aria-hidden="true" data-testid="download-progress-skeleton"><span class="skeleton" style="width:100%;height:6px"></span><span class="skeleton" style="width:30%"></span></div>
			{:else if job}
				<div class="dl-progress" data-testid="download-progress">
					<div class="bar" role="progressbar" aria-valuenow={pct ?? 0} aria-valuemin="0" aria-valuemax="100" aria-label="Download progress"><i style="width:{pct ?? 0}%"></i></div>
					<div class="small muted">{job.status}{#if pct !== null}{' '}· {pct} %{/if}{#if job.error}{' '}· {job.error}{/if}</div>
				</div>
			{/if}
		{/if}
	</form>
{:else}
	<p class="muted small">Downloads are off: switch the deployment online in Luntu → Overview.</p>
	<Offer text="loaf is offline: downloads need the internet." />
{/if}

<style>
	.dl { display: grid; gap: 8px; }
	.dl p { margin: 0; }
	.grow { flex: 1; min-width: 200px; }
	.dl-progress { display: grid; gap: 4px; }
	.bar { height: 6px; border-radius: 3px; background: var(--bg-sunk); overflow: hidden; }
	.bar i { display: block; height: 100%; background: var(--accent); transition: width .3s; }
</style>
