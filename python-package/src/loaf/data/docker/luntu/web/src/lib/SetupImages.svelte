<script lang="ts">
	import { can } from './app.svelte';
	import { runCommand } from './command.svelte';
	import Icon from './Icon.svelte';
	import Info from './Info.svelte';
	import type { CommandBody } from './system';

	// The way from missing images to running services: go online, build, start. One button is the next step.
	let { missing, building, online, idle = false }:
		{ missing: string[]; building: string[]; online: boolean; idle?: boolean } = $props();
	const busy = $derived(building.length > 0);
	const step = $derived(busy ? 2 : missing.length ? (online ? 2 : 1) : 3);
	const steps = $derived<{ label: string; body: CommandBody; may: boolean; need: string }[]>([
		{ label: 'Go online', body: { type: 'mode.set', online: true }, may: can('s.mode'), need: 'Switch online and offline' },
		{ label: missing.length > 1 ? `Build ${missing.length} images` : 'Build the image', body: { type: 'images.build' }, may: can('s.images'), need: 'Manage images' },
		{ label: 'Start all services', body: { type: 'services.start' }, may: can('s.services'), need: 'Control services' }
	]);
</script>

{#if busy || missing.length || idle}
	<section class="card setup" class:offline={!online && missing.length > 0 && !busy} data-testid="setup-images" data-step={step} data-help="images.setup">
		<div class="row"><h2>{busy ? 'Building images' : missing.length ? 'Some services have no image yet' : 'Ready to start'}</h2><Info topic="images.setup" /></div>
		{#if !online && missing.length && !busy}
			<p role="status" data-testid="setup-offline"><strong>loaf is offline, so no image can be built.</strong> Go online first. You can go back offline when the images are built.</p>
		{/if}
		{#if busy}
			<p role="status">{building.join(', ')}. This can take several minutes. <a href="#/system/activity">Show the progress</a></p>
		{:else if missing.length}
			<p>Not built: {missing.join(', ')}. A service can start when its image is built.</p>
		{:else}
			<p>Every image is built, and no chat service runs.</p>
		{/if}
		<ol>
			{#each steps as s, i}
				{@const number = i + 1}
				{@const done = number < step || (number === 1 && online)}
				<li class:done aria-current={number === step ? 'step' : undefined}>
					<span class="mark">{#if done}<Icon name="check" />{:else}{number}{/if}</span>
					{#if number === step && !busy}
						<button class="btn primary" data-testid="setup-next" disabled={!s.may} title={s.may ? undefined : `Needs the permission "${s.need}"`} onclick={() => runCommand(s.body)}>{s.label}</button>
					{:else}
						<span class:muted={!done && number !== step}>{number === step ? 'Building...' : number === 1 && done ? 'Online' : number === 2 && done ? 'Images built' : s.label}</span>
					{/if}
				</li>
			{/each}
		</ol>
	</section>
{/if}

<style>
	.setup { display: grid; gap: 8px; border-color: var(--accent); }
	.setup.offline { border-color: var(--warn); }
	h2, p { margin: 0; }
	ol { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 22px; margin: 4px 0 0; padding: 0; list-style: none; }
	li { display: flex; align-items: center; gap: 8px; }
	.mark { display: inline-grid; place-items: center; width: 24px; height: 24px; border: 1px solid var(--line); border-radius: 50%; font-size: 13px; }
	li[aria-current] .mark { border-color: var(--accent); color: var(--accent); font-weight: 600; }
	li.done .mark { color: var(--ok); }
</style>
