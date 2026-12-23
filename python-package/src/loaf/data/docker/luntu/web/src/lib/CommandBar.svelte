<script lang="ts">
	import { onMount } from 'svelte';
	import { app, can } from './app.svelte';
	import Icon from './Icon.svelte';
	import Offer from './Offer.svelte';
	import { progressPercent } from './util';

	// The running command and the last failure, on every page.
	const cmd = $derived(app.summary?.command ?? null);
	let now = $state(Date.now());
	onMount(() => {
		const t = setInterval(() => (now = Date.now()), 1000);
		return () => clearInterval(t);
	});
	const elapsed = $derived.by(() => {
		const s = cmd?.started ? Math.max(0, Math.round((now - Date.parse(cmd.started)) / 1000)) : 0;
		return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s`;
	});
	const share = $derived(progressPercent(cmd?.progress));
	// The notes lie over the lower right corner: pages and their fixed bars keep that much room below (app.css, --notes).
	let height = $state(0);
	const any = $derived(!!(cmd || app.failure || app.success || app.ended.length));
	$effect(() => {
		document.documentElement.style.setProperty('--notes', any && height ? `${height + 12}px` : '0px');
	});
	const drop = (id: string) => (app.ended = app.ended.filter((x) => x.id !== id));
</script>

<div class="live" aria-live="polite">
{#if any}
	<div class="stack" bind:clientHeight={height}>
		{#each app.ended as job (job.id)}
			<div class="card note" class:failed={job.status !== 'succeeded'} data-testid="job-ended" data-status={job.status}>
				<div class="row">
					<strong class="grow">{job.title} {job.status === 'succeeded' ? 'is done' : job.status}</strong>
					<button class="btn ghost icon-btn" aria-label="Dismiss" onclick={() => drop(job.id)}><Icon name="close" /></button>
				</div>
				<div class="small muted cut">{job.detail}</div>
				<a class="small" href="#/jobs/{job.id}" onclick={() => drop(job.id)}>Open the job</a>
			</div>
		{/each}
		{#if app.success && !cmd}
			<div class="card note done" data-testid="command-done">
				<div class="row">
					<Icon name="check" />
					<span class="grow"><strong>{app.success.title}</strong>: done</span>
					{#if can('s.view')}<a class="small" href="#/system/activity?c={app.success.id}">Activity</a>{/if}
					<button class="btn ghost icon-btn" aria-label="Dismiss" onclick={() => (app.success = null)}><Icon name="close" /></button>
				</div>
			</div>
		{/if}
		{#if app.failure}
			<div class="card note failed" role="alert" data-testid="command-failed">
				<div class="row">
					<strong class="grow">{app.failure.title} failed</strong>
					<button class="btn ghost" aria-label="Dismiss" onclick={() => (app.failure = null)}><Icon name="close" /></button>
				</div>
				<div class="small">{app.failure.text}</div>
				<Offer text={app.failure.text} onchanged={() => (app.failure = null)} />
			</div>
		{/if}
		{#if cmd}
			<div class="card note" data-testid="command-bar">
				<div class="row">
					<strong class="grow">{cmd.title}</strong>
					<span class="small muted">{elapsed}</span>
					{#if can('s.view')}<a class="small" href="#/system/activity?c={cmd.id}">Activity</a>{/if}
				</div>
				<div class="bar" role="progressbar" aria-label={cmd.title} aria-valuemin="0" aria-valuemax="100" aria-valuenow={share ?? undefined}>
					<i class:wait={share === null} style:width={share === null ? undefined : `${share}%`}></i>
				</div>
				<div class="small muted">{cmd.status === 'queued' ? `Waiting${cmd.waiting ? `, ${cmd.waiting} before it` : ''}` : (cmd.progress ?? 'Running')}</div>
			</div>
		{/if}
	</div>
{/if}
</div>

<style>
	.stack { position: fixed; right: 16px; bottom: 16px; z-index: 20; display: grid; gap: 8px; width: min(360px, calc(100vw - 32px)); }
	.note { padding: 10px 12px; display: grid; gap: 6px; box-shadow: var(--shadow); }
	.note.done { border-color: var(--ok); }
	.note.done :global(svg) { color: var(--ok); flex: none; }
	.note.done .btn :global(svg) { color: inherit; }
	.cut { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.note.failed { border-color: var(--bad); }
	.note.failed strong { color: var(--bad); }
	.grow { flex: 1; min-width: 0; }
	.bar { height: 4px; border-radius: 2px; background: var(--bg-sunk); overflow: hidden; }
	.bar i { display: block; height: 100%; background: var(--accent); transition: width 0.3s; }
	.bar i.wait { width: 35%; animation: slide 1.4s ease-in-out infinite alternate; }
	@keyframes slide { from { margin-left: 0; } to { margin-left: 65%; } }
	@media (prefers-reduced-motion: reduce) { .bar i.wait { animation: none; width: 100%; opacity: 0.5; } .bar i { transition: none; } }
</style>
