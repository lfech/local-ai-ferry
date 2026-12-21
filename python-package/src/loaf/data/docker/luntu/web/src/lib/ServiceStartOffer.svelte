<script lang="ts">
	import { can, reloadOnCommand } from './app.svelte';
	import { runCommand } from './command.svelte';
	import { system, type ServiceRow } from './system';

	let { service, onstarted }: { service: string; onstarted?: () => void } = $props();
	let row = $state<ServiceRow | null>(null);
	let loaded = $state(false);
	let failed = $state(false);
	let busy = $state(false);
	let error = $state('');

	async function check() {
		try {
			const data = await system.overview();
			row = data.groups.flatMap((g) => g.services).find((r) => r.id === service) ?? null;
			failed = false;
		} catch {
			row = null;
			failed = true;
		}
		loaded = true;
	}

	async function start() {
		if (busy || !row?.start) return;
		busy = true;
		error = '';
		try {
			if (await runCommand({ type: 'service.start', service })) {
				await check();
				onstarted?.();
			}
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}

	reloadOnCommand(check);
</script>

{#if loaded && row}
	{#if row.state === 'running' || row.state === 'starting'}
		<div class="small muted" data-testid="service-running">{row.name} is {row.state === 'starting' ? 'starting' : 'running'} now. Try again.</div>
	{:else if row.start && can('s.services')}
		<button class="btn" data-testid="start-service" disabled={busy} onclick={start}>Start {row.name}</button>
	{:else if row.start}
		<div class="small muted">Start {row.name} under System → Overview; this account may not change services.</div>
	{:else if row.reason}
		<div class="small muted">{row.reason}</div>
	{/if}
{:else if loaded && !failed}
	<div class="small muted">The service {service} is not part of this deployment.</div>
{/if}
{#if error}<div class="small error" role="alert">{error}</div>{/if}
