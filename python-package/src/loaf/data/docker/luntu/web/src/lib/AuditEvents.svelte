<script lang="ts">
	// The audit trail of Luntu: sign-ins and changes of accounts, passwords and secrets, newest first.
	import { Loader } from './app.svelte';
	import Loading from './Loading.svelte';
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
		'secrets.seal': 'Encrypted the secrets', 'secrets.open': 'Ended the encryption of the secrets',
		'secret.show': 'Showed a secret'
	};
	const FAILED: Record<string, string> = {
		'sign-in': 'Sign-in failed', 'password.change': 'Changing the own password failed', 'secrets.seal': 'Encrypting the secrets failed',
		'secrets.open': 'Ending the encryption of the secrets failed', 'secret.show': 'Showing a secret failed'
	};
	// A kind that this page does not know yet stays readable: "token.create" becomes "Token create".
	const readable = (kind: string) => (kind.charAt(0).toUpperCase() + kind.slice(1)).replace(/[._-]+/g, ' ');
	const failed = (e: AuditEvent) => typeof e.detail.result === 'string' && e.detail.result !== 'ok';
	function what(e: AuditEvent): string {
		if (e.kind === 'sign-in' && e.detail.result === 'blocked') return 'Sign-in refused: the account is blocked';
		if (failed(e)) return FAILED[e.kind] ?? `${readable(e.kind)} failed`;
		const title = TITLES[e.kind] ?? readable(e.kind);
		return /^account\./.test(e.kind) ? `${title} ${target(e)}` : title;
	}
	const show = (v: unknown) => (Array.isArray(v) ? v.join(', ') : v === null ? 'none' : typeof v === 'object' ? JSON.stringify(v) : String(v));
	const details = (e: AuditEvent) => Object.entries(e.detail)
		.filter(([k, v]) => k !== 'id' && !(k === 'name' && (e.kind === 'sign-in' || (e.kind.startsWith('account.') && v === target(e)))) && !(k === 'result' && (v === 'ok' || e.kind === 'sign-in')))
		.map(([k, v]) => `${k.replace(/_/g, ' ')}: ${show(v)}`).join('; ');
	const who = (e: AuditEvent) => e.account_name ?? (e.kind === 'sign-in' && typeof e.detail.name === 'string' ? e.detail.name : e.account ? nameOf(e.account) : 'unknown account');
</script>

{#if rows}
	{#if loader.error}<Loading {loader} />{/if}
	{#if rows.length}
		<div class="card flush">
			<table data-testid="audit-table">
				<thead><tr><th>Time</th><th>Account</th><th>What</th><th>Details</th></tr></thead>
				<tbody>
					{#each rows as e (e.id)}
						<tr data-testid="audit-row" data-kind={e.kind}>
							<td class="nowrap small">{dateText(e.time)}</td><td>{who(e)}</td>
							<td class:tone-bad={failed(e)}>{what(e)}</td>
							<td class="small muted details">{details(e)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		{#if rows.length >= limit && limit < MOST}<div><button class="btn" onclick={() => (limit = MOST)}>Older</button></div>
		{:else if rows.length >= MOST}<p class="small muted">The newest {MOST} events are shown.</p>{/if}
	{:else}<p class="muted">No sign-in or account change yet.</p>{/if}
{:else}<Loading {loader} />{/if}

<style>
	table { min-width: 620px; }
	.details { overflow-wrap: anywhere; }
</style>
