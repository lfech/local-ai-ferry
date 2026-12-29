<script lang="ts">
	import { app, can, Loader, reloadOnCommand } from '../../../lib/app.svelte';
	import { runCommand } from '../../../lib/command.svelte';
	import Loading from '../../../lib/Loading.svelte';
	import SetupImages from '../../../lib/SetupImages.svelte';
	import Working from '../../../lib/Working.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import { system, type Overview, type ServiceRow } from '../../../lib/system';

	let data = $state<Overview | null>(null);
	const loader = new Loader(() => system.overview().then((d) => (data = d)), () => data !== null);
	reloadOnCommand(loader.run, 5000);

	const tone = (state: string) =>
		({ running: 'ok', starting: 'warn', unhealthy: 'bad', missing: 'warn' } as Record<string, string>)[state] ?? 'muted';
	const online = $derived(app.summary?.online ?? data?.online ?? false);
	const mayServices = $derived(can('s.services'));
	const servingCpu = $derived(data?.cpu === true);
	const cpuOnly = $derived(data?.ollama_mode === 'cpu');
	const mayMode = $derived(can('s.mode'));
	// Everything is built, and chat waits for its first start.
	const idle = $derived.by(() => {
		const chat = data?.groups.find((g) => g.id === 'chat')?.services ?? [];
		return chat.some((r) => r.start) && !chat.some((r) => r.stop);
	});
	const info = (r: ServiceRow) => r.reason ?? r.info;
	const toggle = (r: ServiceRow) => runCommand({ type: r.start ? 'service.start' : 'service.stop', service: r.id });
</script>

<SystemPage id="overview" title="Overview" note="Start, stop and recreate every loaf service.">
	{#snippet actions()}
		<button class="btn" data-testid="start-all" disabled={!mayServices} onclick={() => runCommand({ type: 'services.start' })}>Start all</button>
		<button class="btn danger" data-testid="stop-all" disabled={!mayServices} onclick={() => runCommand({ type: 'services.stop' })}>Stop all</button>
		<button class="btn" data-testid="resources-clean" disabled={!mayServices} onclick={() => runCommand({ type: 'resources.clean' })}>Clean up</button>
	{/snippet}

	{#if data}
		<SetupImages missing={data.images.missing} building={data.images.building} {online} {idle} />
		{#if data.cards.length}
			<div class="cards">
				{#each data.cards as c}<div class="card"><div class="small muted">{c.label}</div><strong>{c.value}</strong></div>{/each}
			</div>
		{/if}
		<div class="card mode" data-help="overview.mode">
			<div class="seg" role="group" aria-label="Network mode">
				<button aria-pressed={online} class:on={online} disabled={!can('s.mode')} onclick={() => !online && runCommand({ type: 'mode.set', online: true })}>Online</button>
				<button aria-pressed={!online} class:on={!online} disabled={!can('s.mode')} onclick={() => online && runCommand({ type: 'mode.set', online: false })}>Offline</button>
			</div>
			<div class="text">
				<strong>{online ? 'loaf is online' : 'loaf is offline'}</strong>
				<div class="muted">{online
					? 'Every service is online: downloads, web search, cloud features, image builds and upgrades work. Chats and research data still stay on this host.'
					: 'Every service is offline. Web search stays on the local network only; downloads, image builds and upgrades are off. Only the local routes you set stay open, and loaf does not check what your network reaches.'}</div>
			</div>
		</div>
		<div class="card mode" data-testid="serving-device" data-help="overview.device">
			<div class="seg" role="group" aria-label="Serving device">
				<button aria-pressed={!servingCpu} class:on={!servingCpu} disabled={!mayMode || cpuOnly}
					onclick={() => servingCpu && runCommand({ type: 'serving.cpu', cpu: false })}>GPU</button>
				<button aria-pressed={servingCpu} class:on={servingCpu} disabled={!mayMode}
					onclick={() => !servingCpu && runCommand({ type: 'serving.cpu', cpu: true })}>CPU</button>
			</div>
			<div class="text">
				<strong>{servingCpu ? 'Serving chat on the CPU' : 'Serving chat on the GPU'}</strong>
				{#if cpuOnly}
					<div class="muted small" data-testid="serving-cpu-note">Ollama is configured to serve on the CPU. Change its mode in Configuration first.</div>
				{:else}
					<div class="muted">{servingCpu
						? 'Ollama serves on the CPU with the CPU Compose override. Running chat services are recreated when you switch.'
						: 'Ollama serves on the configured GPU. Running chat services are recreated when you switch.'}</div>
				{/if}
			</div>
		</div>
		<Working />
		{#each data.groups as g (g.title)}
			<section class="group" data-help="overview.services">
				<h2>{g.title}</h2>
				<div class="card flush">
					<table class="mid" data-testid="services-{g.id}">
						<tbody>
							{#each g.services as r (r.id)}
								<tr data-testid="service-row" data-service={r.id}>
									<th scope="row" class="name">{r.name}</th>
									<td class="state tone-{tone(r.state)}">{r.label}</td>
									<td class="muted small info">{#if r.url && !r.reason}<a href={r.url} target="_blank" rel="noopener">{info(r)}</a>{:else}{info(r)}{/if}</td>
									<td>
										<div class="btns">
											{#if r.state === 'missing'}
												<button class="btn" data-testid="service-build" disabled={!can('s.images') || !online || !r.build}
													title={!online ? 'loaf is offline: no image can be built' : undefined}
													onclick={() => runCommand({ type: 'image.build', image: r.image })}>{r.build ? 'Build image' : 'Building...'}</button>
											{:else}
											<button class="btn" data-testid="service-toggle" disabled={!mayServices || !(r.start || r.stop)} onclick={() => toggle(r)}>{r.start ? 'Start' : 'Stop'}</button>
											{/if}
											<button class="btn" data-testid="service-recreate" disabled={!mayServices || !r.recreate} onclick={() => runCommand({ type: 'service.recreate', service: r.id })}>Recreate</button>
										</div>
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			</section>
		{/each}
	{:else}<Loading {loader} skeleton={{ kind: 'stats', rows: 4 }} />{/if}
</SystemPage>

<style>
	.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }
	.cards strong { font-size: 18px; }
	.mode { display: flex; flex-wrap: wrap; gap: 14px; align-items: center; }
	.mode .seg button { padding: 8px 18px; }
	.mode .text { flex: 1 1 360px; }
	.group { display: grid; gap: 8px; }
	table { min-width: 640px; }
	.name { width: 23%; } .state { width: 14%; } .info { width: 33%; overflow-wrap: anywhere; }
</style>
