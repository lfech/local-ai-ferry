<script lang="ts">
	import { api, ApiError, type Id } from './api';
	import { app } from './app.svelte';
	import Icon from './Icon.svelte';

	// Hugging Face download. Shown only when `[research.ui] online` is on; otherwise a muted hint.
	let { kind }: { kind: 'model' | 'dataset' } = $props();
	let repository = $state('');
	let revision = $state('');
	let busy = $state(false);
	let err = $state('');
	let queued = $state<{ id?: Id } | null>(null);

	const valid = $derived(/^[\w.-]+\/[\w.-]+$/.test(repository.trim()));

	async function go(e: SubmitEvent) {
		e.preventDefault();
		busy = true;
		err = '';
		queued = null;
		try {
			queued = await api.download(kind, repository.trim(), revision.trim() || undefined);
			repository = revision = '';
		} catch (x) {
			err = x instanceof ApiError && x.status === 403 ? 'Downloads are off: the administrator can enable [research.ui] online.' : x instanceof Error ? x.message : String(x);
		} finally {
			busy = false;
		}
	}
</script>

{#if app.online}
	<form class="card dl" onsubmit={go}>
		<div class="row wrap">
			<label class="field grow"><span>Download a {kind} from Hugging Face</span>
				<input bind:value={repository} placeholder="owner/name" autocomplete="off" spellcheck="false" />
			</label>
			<button class="btn primary" disabled={!valid || busy}><Icon name="download" /> Download</button>
		</div>
		<details>
			<summary class="small muted">Advanced</summary>
			<label class="field"><span>Revision (branch, tag or commit; the commit is pinned)</span><input bind:value={revision} placeholder="main" autocomplete="off" spellcheck="false" /></label>
		</details>
		{#if err}<div class="error small" role="alert">{err}</div>{/if}
		{#if queued}<div class="small" role="status">Download queued. Follow it in <a href={queued.id !== undefined ? `#/runs/${queued.id}` : '#/runs'}>Runs</a>.</div>{/if}
	</form>
{:else}
	<p class="muted small">Downloads are off: the administrator can enable <span class="mono">[research.ui] online</span>.</p>
{/if}

<style>
	.dl { display: grid; gap: 8px; }
	.grow { flex: 1; min-width: 200px; }
</style>
