<script lang="ts">
	import '../app.css';
	import { onMount } from 'svelte';
	import { fade } from 'svelte/transition';
	import { afterNavigate, beforeNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import { app, mayOpen, startApp, systemPages } from '../lib/app.svelte';
	import Sidebar from '../lib/Sidebar.svelte';
	import LuntuLogo from '../lib/LuntuLogo.svelte';
	import NewProject from '../lib/NewProject.svelte';
	import Icon from '../lib/Icon.svelte';
	import CommandBar from '../lib/CommandBar.svelte';
	import Confirm from '../lib/Confirm.svelte';
	import HelpLayer from '../lib/HelpLayer.svelte';
	import AccountPanel from '../lib/AccountPanel.svelte';
	import Offer from '../lib/Offer.svelte';
	import SealDialog from '../lib/SealDialog.svelte';
	import PinDialog from '../lib/PinDialog.svelte';
	import { progressPercent } from '../lib/util';

	let { children } = $props();
	let np: NewProject;
	let open = $state(false); // the sidebar lies over the page on narrow screens
	let hidden = $state(false); // hidden with its button on wide screens
	let narrow = $state(false); // the window is too narrow to show both
	let width = $state(248);
	const shown = $derived(narrow ? open : !hidden);

	function show(value: boolean) {
		if (narrow) return void (open = value);
		hidden = !value;
		try { localStorage.setItem('luntu-sidebar-hidden', hidden ? '1' : ''); } catch { /* private mode */ }
	}

	onMount(startApp);
	$effect(() => {
		if (!app.creating) return;
		app.creating = false;
		np.open();
	});
	// Research pages say why Research is not available, and link to the System page that fixes it.
	const research = $derived(app.summary?.research);
	const onResearch = $derived(/^\/(trainings|datasets|models|checkpoints|jobs|evaluation|compare)/.test(page.route.id ?? ''));
	const fix = $derived.by(() => {
		const id = /Images/.test(research?.reason ?? '') ? 'images' : /Configuration/.test(research?.reason ?? '') ? 'config' : 'overview';
		return mayOpen(id) ? systemPages.find((p) => p.id === id) : undefined;
	});
	onMount(() => {
		try { hidden = localStorage.getItem('luntu-sidebar-hidden') === '1'; } catch { /* private mode */ }
		const query = matchMedia('(max-width: 800px)');
		const follow = () => { narrow = query.matches; open = false; };
		follow();
		query.addEventListener('change', follow);
		return () => query.removeEventListener('change', follow);
	});
	// The tab title names the page, and what the page adds: the training, or a running job with its progress.
	const TITLES: Record<string, string> = {
		'/datasets': 'Datasets', '/checkpoints': 'Checkpoints', '/presets': 'Presets', '/jobs': 'Jobs', '/jobs/[id]': 'Job', '/evaluation': 'Evaluation',
		'/models': 'Publish to Chat', '/trainings': 'Trainings', '/trainings/[id]': 'Training', '/compare': 'Compare',
		'/about/guide': 'Guide', '/about/architecture': 'Architecture', '/about/licenses': 'Licenses', '/about/dataset-file-support': 'Dataset file support'
	};
	const title = $derived.by(() => {
		const id = page.route.id ?? '';
		const name = app.title || TITLES[id] || systemPages.find((p) => id === `/system/${p.id}`)?.text;
		const share = progressPercent(app.summary?.command?.progress);
		return `${!app.title && share !== null ? `${share} % ` : ''}${name ? `${name} · ` : ''}Luntu`;
	});
	// An error belongs to the page where it happened: leaving the page, or arriving on another, clears it.
	beforeNavigate(() => {
		app.error = '';
		app.title = '';
	});
	afterNavigate(() => (app.error = ''));
</script>

<svelte:head><title>{title}</title></svelte:head>

<div class="shell" style:--side="{width}px">
	<div class="brand-bar" class:compact={!shown} title="Luntu: Loaf Unified Training UI" data-testid="luntu-brand">
		<div class="brand-inner"><span class="logo"><LuntuLogo size={30} /></span><span class="brand-name">Luntu</span></div>
		{#if shown}<button class="btn ghost hide" aria-label="Hide sidebar" title="Hide sidebar" data-testid="sidebar-hide" onclick={() => show(false)}><Icon name="sidebar" size={18} /></button>{/if}
	</div>
	<div class="sidewrap" class:shown class:over={narrow} inert={!shown}>
		<Sidebar bind:width onnew={() => np.open()} onnavigate={() => (open = false)} />
	</div>
	{#if narrow && open}<button class="scrim" aria-label="Close menu" transition:fade={{ duration: 200 }} onclick={() => (open = false)}></button>{/if}
	<button class="btn burger" class:shown={!shown} aria-label="Menu" inert={shown} data-testid="sidebar-show" onclick={() => show(true)}><Icon name="menu" size={20} /></button>
	<main class:bare={!shown || narrow}>
		{#if app.reconnecting}
			<div class="banner wait" role="status" data-testid="reconnecting">Reconnecting to Luntu. This takes a few seconds.</div>
		{/if}
		{#if app.error}
			<div class="banner" role="alert">
				<span>{app.error}</span>
				<Offer text={app.error} onchanged={() => (app.error = '')} />
				<button class="btn ghost" aria-label="Dismiss" onclick={() => (app.error = '')}><Icon name="close" /></button>
			</div>
		{/if}
		{#if app.signedOut}
			<div class="page restoring" role="status" data-testid="signed-out">
				<h1>You are signed out</h1>
				<p>Your session has ended. Planned training steps stay in this browser; other unsaved edits are lost.</p>
				<div><a class="btn primary" href="/luntu/login" data-sveltekit-reload>Sign in again</a></div>
			</div>
		{:else if app.stopped}
			<div class="page restoring" role="status" data-testid="luntu-stopped">
				<h1>Luntu is stopped</h1>
				<p>This page and the sign-in are unavailable until Luntu runs again. Start it on the host with:</p>
				<pre class="mono" data-testid="luntu-restart">{app.stopped}</pre>
				<p class="small muted">Then reload this page.</p>
			</div>
		{:else if app.restoring}
			<div class="page restoring" role="status" aria-live="polite" data-testid="restoring">
				<h1>Restoring a backup</h1>
				<p>{app.restoring.title ?? 'An export is restored.'}</p>
				<div class="bar indeterminate" role="progressbar" aria-label="Restore"><i></i></div>
				<p class="muted" data-testid="restoring-progress">{app.restoring.progress ?? 'Working...'}</p>
				<p class="small muted">Luntu neither reads nor writes its own volume until the restore ends, then it loads again by itself.</p>
			</div>
		{:else if research && !research.available && onResearch}
			<div class="page" data-testid="research-locked">
				<h1>Research is not available</h1>
				<p class="muted">{research.reason}</p>
				<Offer text={research.reason} />
				{#if fix}<p><a href="#/system/{fix.id}">Open {fix.text}</a></p>{/if}
			</div>
		{:else}
			{@render children()}
		{/if}
	</main>
	<HelpLayer />
</div>
<NewProject bind:this={np} />
{#if app.panel}<AccountPanel />{/if}
{#if !app.signedOut}
	{#if app.sealing}<SealDialog />{:else if app.pinning}<PinDialog />{/if}
	<Confirm />
{/if}
<CommandBar />

<style>
	.restoring { max-width: 560px; margin: 12vh auto 0; display: flex; flex-direction: column; gap: 10px; }
	.restoring p { margin: 0; }
	.restoring pre { margin: 0; background: var(--bg-sunk); border-radius: 8px; padding: 8px 10px; white-space: pre-wrap; overflow-wrap: anywhere; user-select: all; }
	.restoring .bar { height: 4px; border-radius: 2px; background: var(--bg-sunk); overflow: hidden; }
	.restoring .bar i { display: block; height: 100%; width: 35%; background: var(--accent); animation: restore-slide 1.4s ease-in-out infinite alternate; }
	@keyframes restore-slide { from { margin-left: 0; } to { margin-left: 65%; } }
	@media (prefers-reduced-motion: reduce) { .restoring .bar i { animation: none; width: 100%; } }
	.shell { display: flex; height: 100vh; position: relative; }
	/* The brand stays in front while the sidebar retracts, then settles next to the menu button. */
	.brand-bar { position: fixed; top: 0; left: 0; width: var(--side); height: 48px; padding: 8px 10px; display: flex; align-items: center; justify-content: center; z-index: 40; pointer-events: none; }
	.brand-inner { display: flex; align-items: center; justify-content: center; gap: 9px; pointer-events: auto; transition: transform 0.28s cubic-bezier(0.2, 0.8, 0.2, 1); }
	.brand-bar.compact .brand-inner { transform: translateX(calc(97px - var(--side) / 2)); }
	.brand-name { font-weight: 700; font-size: 19px; letter-spacing: 0.2px; }
	.logo { flex: none; display: grid; place-items: center; border-radius: 8px; box-shadow: 0 1px 2px rgb(0 0 0 / 0.18); }
	.hide { position: absolute; right: 8px; top: 8px; padding: 6px; pointer-events: auto; }
	main { flex: 1; overflow-y: auto; position: relative; min-width: 0; }
	.banner { position: sticky; top: 0; z-index: 10; display: flex; align-items: center; gap: 8px; padding: 8px 16px; background: var(--bg-sunk); border-bottom: 1px solid var(--bad); color: var(--bad); }
	.banner span { flex: 1; }
	.banner.wait { color: var(--text); border-bottom-color: var(--warn); }
	/* Hidden, the sidebar stays in the row behind a negative margin, so the page widens while it slides out, whether its
	   button or a narrow window hides it. On a narrow window it slides back over the page instead of pushing it. */
	.sidewrap { flex: none; position: relative; z-index: 30; width: var(--side); margin-left: calc(-1 * var(--side)); visibility: hidden; transition: margin-left 0.25s ease, transform 0.25s ease, visibility 0s 0.25s; }
	.sidewrap.shown { visibility: visible; transition-delay: 0s; }
	.sidewrap.shown:not(.over) { margin-left: 0; }
	.sidewrap.shown.over { transform: translateX(100%); }
	.scrim { position: fixed; inset: 0; z-index: 25; background: rgb(0 0 0 / 0.4); border: 0; }
	/* Outside the scrolling page, so it stays in reach. */
	.burger { position: absolute; top: 8px; left: 8px; z-index: 5; padding: 6px; opacity: 0; visibility: hidden; transition: opacity 0.2s, visibility 0s 0.2s; }
	.burger.shown { opacity: 1; visibility: visible; transition-delay: 0s; }
	main :global(.page) { transition: padding-top 0.25s ease; }
	main.bare :global(.page) { padding-top: 48px; }
	@media (prefers-reduced-motion: reduce) { .sidewrap, .burger, .brand-inner, main :global(.page) { transition: none; } }
</style>
