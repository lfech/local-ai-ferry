<script lang="ts">
	import { page } from '$app/state';
	import { fail, reloadOnCommand } from '../../../lib/app.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import { clock, system, type CommandEntry } from '../../../lib/system';

	let rows = $state<CommandEntry[] | null>(null);
	let more = $state(true);
	let open = $state<CommandEntry | null>(null);
	// The hash router keeps the query inside the hash: #/system/activity?c=ID.
	const wanted = $derived((page.url, new URLSearchParams(location.hash.split('?')[1] ?? '').get('c')));

	const load = () => system.commands().then((r) => {
		rows = r;
		more = r.length >= 100;
	}).catch(fail);
	reloadOnCommand(load, 5000);
	async function older() {
		const last = rows?.at(-1)?.id;
		if (!last) return;
		try {
			const r = await system.commands(last);
			rows = [...(rows ?? []), ...r];
			more = r.length >= 100;
		} catch (e) { fail(e); }
	}
	// The log of the command that the bar or a click picked; a running one is refreshed.
	$effect(() => {
		const id = wanted;
		if (!id) return;
		const read = () => system.commandDetail(id).then((c) => (open = c)).catch(() => {});
		void read();
		const t = setInterval(read, 2000);
		return () => clearInterval(t);
	});
	const tone = (s: string) => (s === 'done' ? 'ok' : s === 'failed' || s === 'refused' || s === 'interrupted' ? 'bad' : s === 'running' ? 'accent' : 'muted');
</script>

<SystemPage id="activity" title="Activity" note="Every typed command with the account, the Docker command it became and its result. Refused ones are listed too.">
	{#if open && open.id === wanted}
		<div class="card detail" data-testid="command-detail">
			<div class="row"><strong class="grow">{open.title}</strong><span class="tone-{tone(open.status)}">{open.status}</span><a class="btn" href="#/system/activity">Close</a></div>
			<div class="small muted">{open.account}, {open.command}{open.progress ? `, ${open.progress}` : ''}</div>
			<pre class="mono">{open.log || 'No output yet.'}</pre>
		</div>
	{/if}
	{#if rows}
		{#if rows.length}
			<div class="card flush">
				<table data-testid="activity-table">
					<thead><tr><th>Time</th><th>Account</th><th>Request</th><th>Docker command</th><th>Result</th></tr></thead>
					<tbody>
						{#each rows as r (r.id)}
							<tr data-testid="activity-row" data-command={r.id}>
								<td class="nowrap">{clock(r.time)}</td><td>{r.account}</td>
								<td class="mono"><a href="#/system/activity?c={r.id}">{r.command}</a></td>
								<td class="mono muted">{r.docker.length ? r.docker.join('; ') : 'none'}</td>
								<td class="tone-{tone(r.status)}">{r.status === 'done' ? (r.result ?? 'done') : `${r.status}${r.result ? `: ${r.result}` : ''}`}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
			{#if more}<div><button class="btn" onclick={older}>Older</button></div>{/if}
		{:else}<p class="muted">No command yet.</p>{/if}
	{:else}<div class="muted">Loading...</div>{/if}
</SystemPage>

<style>
	table { min-width: 760px; }
	td.mono { overflow-wrap: anywhere; }
	.detail { display: grid; gap: 8px; }
	.grow { flex: 1; }
	pre { margin: 0; background: var(--bg-sunk); border-radius: 8px; padding: 8px 10px; max-height: 260px; overflow: auto; white-space: pre-wrap; }
</style>
