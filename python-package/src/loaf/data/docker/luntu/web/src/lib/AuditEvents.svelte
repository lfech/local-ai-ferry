<script lang="ts">
	// The audit trail of Luntu: sign-ins and changes of accounts, passwords and secrets, newest first.
	import { Loader } from './app.svelte';
	import { List } from './list.svelte';
	import ListSearch from './ListSearch.svelte';
	import Loading from './Loading.svelte';
	import Pager from './Pager.svelte';
	import { dateText, system, type AuditEvent } from './system';

	const STEP = 200, MOST = 500; // the server returns at most 500 events
	let rows = $state<AuditEvent[] | null>(null);
	let limit = $state(STEP);
	let accounts = $state<Record<string, string>>({});

	const loader = new Loader(() => system.audit(limit).then((r) => { rows = r; }), () => rows !== null);
	$effect(() => {
		void limit;
		void loader.run();
		const t = setInterval(() => void loader.run(), 5000);
		return () => clearInterval(t);
	});
	$effect(() => {
		system.accounts().then((list) => (accounts = Object.fromEntries(list.map((a) => [a.id, a.name])))).catch(() => {});
	});

	// Older events name accounts by their id only. Their names come from the account list and from the events themselves.
	const names = $derived.by(() => {
		const found: Record<string, string> = {};
		for (const e of rows ?? []) {
			const own = e.kind === 'sign-in' ? e.account : e.detail.id;
			if (typeof own === 'string' && typeof e.detail.name === 'string') found[own] ??= e.detail.name;
		}
		return { ...found, ...accounts };
	});
	const nameOf = (id: unknown) => (typeof id === 'string' && id ? names[id] ?? id : 'unknown account');
	const target = (e: AuditEvent) => e.target_name ?? (typeof e.detail.name === 'string' ? e.detail.name : nameOf(e.detail.id));
	const TITLES: Record<string, string> = {
		'sign-in': 'Signed in', 'password.change': 'Changed the own password', 'account.create': 'Created the account',
		'account.update': 'Changed the account', 'account.password': 'Set a new password for', 'account.delete': 'Deleted the account',
		'secrets.seal': 'Encrypted the secrets', 'export.password': 'Made the export password from a Luntu password', 'export.unlock': 'Opened an encrypted export', 'secrets.open': 'Ended the encryption of the secrets',
		'secret.show': 'Showed a secret', 'research.on-behalf': 'Changed the research of',
		'accounts.merged': 'An import merged accounts'
	};
	// What was done for another account: the request as words. The item is a detail of its own.
	const DONE: [RegExp, string][] = [
		[/^PATCH \/api\/runs\//, 'changed the notes'], [/^POST \/api\/runs$/, 'started a training step'], [/\/runs\/[^/]+\/cancel$/, 'cancelled a job'],
		[/\/runs\/[^/]+\/repeat$/, 'repeated a job'], [/\/runs\/[^/]+\/resume$/, 'resumed a training step'], [/\/runs\/[^/]+\/export$/, 'exported a checkpoint'],
		[/^DELETE \/api\/runs\//, 'deleted a job'], [/\/projects\/[^/]+\/rename$/, 'renamed a training'], [/^DELETE \/api\/projects\//, 'deleted a training'],
		[/\/datasets\/[^/]+\/rename$/, 'renamed a dataset'], [/\/datasets\/collection$/, 'grouped datasets'], [/\/datasets\/[^/]+\/generate$/, 'generated a dataset'], [/^DELETE \/api\/datasets\//, 'deleted a dataset'],
		[/\/checkpoints\/evaluate$/, 'evaluated a checkpoint'], [/\/checkpoints\/delete$/, 'deleted a checkpoint'], [/\/models\/promote$/, 'created a research model']
	];
	const done = (action: unknown) => DONE.find(([pattern]) => pattern.test(String(action)))?.[1] ?? String(action);
	const FAILED: Record<string, string> = {
		'sign-in': 'Sign-in failed', 'password.change': 'Changing the own password failed', 'secrets.seal': 'Encrypting the secrets failed', 'export.password': 'Making the export password from a Luntu password failed', 'export.unlock': 'Opening an encrypted export failed',
		'secrets.open': 'Ending the encryption of the secrets failed', 'secret.show': 'Showing a secret failed'
	};
	// A kind that this page does not know yet stays readable: "token.create" becomes "Token create".
	const readable = (kind: string) => (kind.charAt(0).toUpperCase() + kind.slice(1)).replace(/[._-]+/g, ' ');
	const failed = (e: AuditEvent) => typeof e.detail.result === 'string' && e.detail.result !== 'ok';
	function what(e: AuditEvent): string {
		if (e.kind === 'sign-in' && e.detail.result === 'blocked') return 'Sign-in refused: the account is blocked';
		if (failed(e)) return FAILED[e.kind] ?? `${readable(e.kind)} failed`;
		const title = TITLES[e.kind] ?? readable(e.kind);
		return /^account\./.test(e.kind) || e.kind === 'research.on-behalf' ? `${title} ${target(e)}` : title;
	}
	const show = (v: unknown) => (Array.isArray(v) ? v.join(', ') : v === null ? 'none' : typeof v === 'object' ? JSON.stringify(v) : String(v));
	const details = (e: AuditEvent) => Object.entries(e.detail)
		.filter(([k, v]) => k !== 'id' && !(Array.isArray(v) && !v.length) && !(k === 'name' && (e.kind === 'sign-in' || (e.kind.startsWith('account.') && v === target(e)))) && !(k === 'result' && (v === 'ok' || e.kind === 'sign-in')))
		.map(([k, v]) => k === 'action' ? done(v) : `${k.replace(/_/g, ' ')}: ${show(v)}`).join('; ');
	const who = (e: AuditEvent) => e.redacted ? 'unknown name (hidden)' : e.account_name ?? (e.kind === 'sign-in' && typeof e.detail.name === 'string' ? e.detail.name : e.account ? nameOf(e.account) : 'unknown account');
	const list = new List(() => rows ?? [], (e) => `${who(e)} ${what(e)} ${details(e)}`, 15);
</script>

{#if rows}
	{#if loader.error}<Loading {loader} />{/if}
	{#if rows.length}
		<ListSearch {list} noun="events" />
		<div class="card flush">
			<table data-testid="audit-table">
				<thead><tr><th>Time</th><th>Account</th><th>What</th><th>Details</th></tr></thead>
				<tbody>
					{#each list.shown as e (e.id)}
						<tr data-testid="audit-row" data-kind={e.kind}>
							<td class="nowrap small">{dateText(e.time)}</td><td>{who(e)}</td>
							<td class:tone-bad={failed(e)}>{what(e)}</td>
							<td class="small muted details">{details(e)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<Pager {list} noun="events" />
		{#if rows.length >= limit && limit < MOST}<div><button class="btn" onclick={() => (limit = MOST)}>Load older events</button></div>
		{:else if rows.length >= MOST}<p class="small muted">The newest {MOST} events are shown.</p>{/if}
	{:else}<p class="muted">No sign-in or account change yet.</p>{/if}
{:else}<Loading {loader} skeleton={{ kind: 'table', head: ['Time', 'Account', 'What', 'Details'], cols: [90, 80, 160, 200], rows: 8 }} />{/if}

<style>
	table { min-width: 620px; }
	.details { overflow-wrap: anywhere; }
</style>
