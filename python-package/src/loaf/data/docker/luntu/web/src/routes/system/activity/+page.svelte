<script lang="ts">
	import { untrack } from 'svelte';
	import Icon from '../../../lib/Icon.svelte';
	import { page } from '$app/state';
	import { fail, Loader, reloadOnCommand } from '../../../lib/app.svelte';
	import AuditEvents from '../../../lib/AuditEvents.svelte';
	import Modal from '../../../lib/Modal.svelte';
	import ResultText from '../../../lib/ResultText.svelte';
	import { List } from '../../../lib/list.svelte';
	import ListSearch from '../../../lib/ListSearch.svelte';
	import Loading from '../../../lib/Loading.svelte';
	import Pager from '../../../lib/Pager.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import { dateText, system, type CommandEntry } from '../../../lib/system';

	let rows = $state<CommandEntry[] | null>(null);
	let more = $state(true);
	let open = $state<CommandEntry | null>(null);
	// The hash router keeps the query inside the hash: #/system/activity?c=ID.
	const wanted = $derived((page.url, new URLSearchParams(location.hash.split('?')[1] ?? '').get('c')));

	const view = $derived((page.url, new URLSearchParams(location.hash.split('?')[1] ?? '').get('view') === 'accounts' ? 'accounts' : 'commands'));
	const fromHost = (r: CommandEntry) => r.type === 'loaf';

	const loader = new Loader(() => system.commands().then((r) => {
		rows = r;
		more = r.length >= 100;
	}), () => rows !== null);
	// The commands are read only while they are shown, and at once when they are shown again.
	const poll = () => { if (view === 'commands') void loader.run(); };
	reloadOnCommand(poll, 5000);
	let seen = '';
	$effect(() => {
		if (seen && view !== seen) untrack(poll);
		seen = view;
	});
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
	const list = new List(() => rows ?? [], (r) => `${r.title} ${r.account} ${r.command} ${r.docker.join(' ')} ${resultText(r)}`, 15);
	const tone = (s: string) => (s === 'done' ? 'ok' : s === 'failed' || s === 'refused' || s === 'interrupted' ? 'bad' : s === 'running' ? 'accent' : 'muted');
	const resultText = (r: CommandEntry) => r.status === 'done' ? (r.result ?? 'done') : `${r.status}${r.result ? `: ${r.result}` : ''}`;
</script>

<SystemPage id="activity" title="Activity" note={view === 'accounts' ? 'Sign-ins, and changes of accounts, passwords and the encryption of the secrets.' : 'Every command with the account, the Docker command it became and its result, refused ones too. Changes made with loaf on the host are marked.'}>
	<div class="seg" role="group" aria-label="Show" data-testid="activity-view">
		<button data-testid="view-commands" aria-pressed={view === 'commands'} class:on={view === 'commands'} onclick={() => (location.hash = '#/system/activity')}>Commands</button>
		<button data-testid="view-accounts" aria-pressed={view === 'accounts'} class:on={view === 'accounts'} onclick={() => (location.hash = '#/system/activity?view=accounts')}>Accounts and sign-ins</button>
	</div>
	{#if open && open.id === wanted}
		<Modal label={open.title} size={760} onclose={closeDetail}>
			<div class="detail" data-testid="command-detail">
				<div class="row"><h2 class="grow">{open.title}</h2><span class="tone-{tone(open.status)}">{open.status}</span><button class="btn ghost icon-btn" title="Close" aria-label="Close details" onclick={closeDetail}><Icon name="close" /></button></div>
				<div class="small muted">{dateText(open.time)}, {open.account}{open.progress ? `, ${open.progress}` : ''}</div>
				{#if open.result}
					<div class="small muted">Result</div>
					<pre class="mono" data-testid="command-result">{open.result}</pre>
				{/if}
				<div class="small muted">{fromHost(open) ? 'Command line on the host' : 'Request'}</div>
				<pre class="mono" data-testid="command-request">{fromHost(open) ? open.title : open.command}</pre>
				<div class="small muted">Docker {open.docker.length === 1 ? 'command' : 'commands'}</div>
				<pre class="mono" data-testid="command-docker">{open.docker.length ? open.docker.join('\n') : 'none'}</pre>
				<!-- The output of the host's command line is in its terminal and is not recorded. -->
				{#if !fromHost(open)}
					<div class="small muted">Output</div>
					<pre class="mono log" data-testid="command-output">{open.log || (open.finished ? 'none' : 'No output yet.')}</pre>
				{/if}
			</div>
		</Modal>
	{/if}
	{#if view === 'accounts'}<AuditEvents />
	{:else if rows}
		{#if rows.length}
			<ListSearch {list} noun="commands" testid="activity-search" />
			<div class="card flush">
				<table data-testid="activity-table">
					<thead><tr><th>Time</th><th>Account</th><th>What</th><th>Docker command</th><th class="result">Result</th></tr></thead>
					<tbody>
						{#each list.shown as r (r.id)}
							<tr data-testid="activity-row" data-command={r.id}>
								<td class="nowrap small">{dateText(r.time)}</td><td>{r.account}{#if fromHost(r)}<div><span class="pill" data-testid="activity-host">command line</span></div>{/if}</td>
								<td><a href="#/system/activity?c={r.id}" data-testid="activity-title">{r.title}</a>{#if !fromHost(r)}<div class="small muted mono cut" title={r.command}>{r.command}</div>{/if}</td>
								<td class="mono muted small"><div class="cut" title={r.docker.join('\n')}>{r.docker.length ? r.docker.join('; ') : 'none'}</div></td>
								<td class="tone-{tone(r.status)}">
									<ResultText text={resultText(r)} href="#/system/activity?c={r.id}" />
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
			<Pager {list} noun="commands" testid="activity-pages" />
			{#if more}<div><button class="btn" onclick={older}>Load older commands</button></div>{/if}
		{:else}<p class="muted">No command yet.</p>{/if}
	{:else}<Loading {loader} skeleton={{ kind: 'table', head: ['Time', 'Account', 'What', 'Docker command', 'Result'], cols: [90, 70, 160, 220, 50], rows: 8 }} />{/if}
</SystemPage>

<style>
	table { min-width: 760px; }
	.result { width: 30%; }
	.cut { max-width: 250px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.seg { justify-self: start; }
	.seg button { white-space: nowrap; }
	.detail { display: grid; gap: 6px; padding: 18px 20px 20px; }
	.detail h2 { margin: 0; }
	.grow { flex: 1; }
	pre { margin: 0 0 6px; background: var(--bg-sunk); border-radius: 8px; padding: 8px 10px; max-height: 160px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; }
	pre.log { max-height: 260px; }
</style>
