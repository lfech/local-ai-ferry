<script lang="ts">
	import Icon from '../../../lib/Icon.svelte';
	import { page } from '$app/state';
	import { fail, reloadOnCommand } from '../../../lib/app.svelte';
	import Modal from '../../../lib/Modal.svelte';
	import ResultText from '../../../lib/ResultText.svelte';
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
	const closeDetail = () => { if (location.hash.includes('?c=')) location.hash = '#/system/activity'; };
	const tone = (s: string) => (s === 'done' ? 'ok' : s === 'failed' || s === 'refused' || s === 'interrupted' ? 'bad' : s === 'running' ? 'accent' : 'muted');
	const resultText = (r: CommandEntry) => r.status === 'done' ? (r.result ?? 'done') : `${r.status}${r.result ? `: ${r.result}` : ''}`;
</script>

<SystemPage id="activity" title="Activity" note="Every typed command with the account, the Docker command it became and its result. Refused ones are listed too.">
	{#if open && open.id === wanted}
		<Modal label={open.title} size={760} onclose={closeDetail}>
			<div class="detail" data-testid="command-detail">
				<div class="row"><h2 class="grow">{open.title}</h2><span class="tone-{tone(open.status)}">{open.status}</span><button class="btn ghost icon-btn" title="Close" aria-label="Close details" onclick={closeDetail}><Icon name="close" /></button></div>
				<div class="small muted">{clock(open.time)}, {open.account}{open.progress ? `, ${open.progress}` : ''}</div>
				{#if open.result}
					<div class="small muted">Result</div>
					<pre class="mono" data-testid="command-result">{open.result}</pre>
				{/if}
				<div class="small muted">Request</div>
				<pre class="mono" data-testid="command-request">{open.command}</pre>
				<div class="small muted">Docker {open.docker.length === 1 ? 'command' : 'commands'}</div>
				<pre class="mono" data-testid="command-docker">{open.docker.length ? open.docker.join('\n') : 'none'}</pre>
				<div class="small muted">Output</div>
				<pre class="mono log">{open.log || 'No output yet.'}</pre>
			</div>
		</Modal>
	{/if}
	{#if rows}
		{#if rows.length}
			<div class="card flush">
				<table data-testid="activity-table">
					<thead><tr><th>Time</th><th>Account</th><th>What</th><th>Docker command</th><th>Result</th><th></th></tr></thead>
					<tbody>
						{#each rows as r (r.id)}
							<tr data-testid="activity-row" data-command={r.id}>
								<td class="nowrap">{clock(r.time)}</td><td>{r.account}</td>
								<td><a href="#/system/activity?c={r.id}" data-testid="activity-title">{r.title}</a><div class="small muted mono cut" title={r.command}>{r.command}</div></td>
								<td class="mono muted small"><div class="cut" title={r.docker.join('\n')}>{r.docker.length ? r.docker.join('; ') : 'none'}</div></td>
								<td class="tone-{tone(r.status)}">
									<ResultText text={resultText(r)} href="#/system/activity?c={r.id}" />
								</td>
								<td><a class="btn ghost small nowrap" href="#/system/activity?c={r.id}" data-testid="activity-open">Full command</a></td>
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
	.cut { max-width: 340px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.detail { display: grid; gap: 6px; padding: 18px 20px 20px; }
	.detail h2 { margin: 0; }
	.grow { flex: 1; }
	pre { margin: 0 0 6px; background: var(--bg-sunk); border-radius: 8px; padding: 8px 10px; max-height: 160px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; }
	pre.log { max-height: 260px; }
</style>
