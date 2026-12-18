<script lang="ts">
	import { page } from '$app/state';
	import { app, setTheme, type Theme } from './app.svelte';
	import Icon from './Icon.svelte';

	let { onnew, onnavigate }: { onnew: () => void; onnavigate: () => void } = $props();
	let menu = $state(false);

	const nav = [
		{ href: '#/datasets', path: '/datasets', icon: 'data', text: 'Datasets' },
		{ href: '#/models', path: '/models', icon: 'model', text: 'Models' },
		{ href: '#/runs', path: '/runs', icon: 'run', text: 'Runs' },
		{ href: '#/evaluation', path: '/evaluation', icon: 'check', text: 'Evaluation' }
	];
	const themes: { id: Theme; text: string }[] = [
		{ id: 'system', text: 'System' },
		{ id: 'light', text: 'Light' },
		{ id: 'dark', text: 'Dark' }
	];
	// The route id (for example /runs/[id]) is stable under the hash router; url.pathname is not.
	const here = (p: string) => (page.route.id ?? '') === p || (page.route.id ?? '').startsWith(p + '/');

	// GPU summary for the footer: highest memory use, or CPU mode.
	const gpuText = $derived.by(() => {
		const g = app.gpus;
		if (!g) return 'Status unavailable';
		if (g.mode === 'cpu' || g.gpus.length === 0) return 'CPU mode';
		const worst = g.gpus.reduce((a, b) => (b.free_mib / b.total_mib < a.free_mib / a.total_mib ? b : a));
		const used = Math.round((1 - worst.free_mib / worst.total_mib) * 100);
		return g.gpus.length === 1 ? `GPU ${worst.index}  ${used} %` : `${g.gpus.length} GPUs  up to ${used} %`;
	});
	const queueText = $derived(
		app.gpus ? `${app.gpus.running} running, ${app.gpus.queued} queued` : ''
	);
	const gpuTitle = $derived(
		app.gpus?.gpus
			.map((g) => `GPU ${g.index} ${g.name}: ${Math.round((g.total_mib - g.free_mib) / 1024 * 10) / 10} of ${Math.round(g.total_mib / 1024 * 10) / 10} GiB used`)
			.join('\n') || ''
	);
</script>

<nav class="side" aria-label="Main">
	<div class="brand">Luntu</div>
	<button class="btn newp" data-testid="new-project" onclick={() => { onnew(); onnavigate(); }}><Icon name="plus" /> New project</button>

	<div class="scroll">
		<div class="head">Projects</div>
		{#each app.projects as p (p.id)}
			<a class="item" data-testid="project-link" class:on={here('/projects') && page.params.id === String(p.id)} href="#/projects/{p.id}" onclick={onnavigate}>
				<Icon name="folder" /> <span class="ellipsis">{p.name}</span>
			</a>
		{:else}
			<div class="muted small pad">No projects yet.</div>
		{/each}

		<div class="head">Workspace</div>
		{#each nav as n}
			<a class="item" class:on={here(n.path)} href={n.href} onclick={onnavigate}><Icon name={n.icon} /> {n.text}</a>
		{/each}
	</div>

	<div class="foot">
		<div class="gpu" title={gpuTitle}>
			<Icon name="chip" />
			<div>
				<div>{gpuText}</div>
				<div class="muted small">{queueText}</div>
			</div>
		</div>
		<div class="acct">
			<button class="item who" aria-haspopup="menu" aria-expanded={menu} onclick={() => (menu = !menu)}>
				<Icon name="user" /> <span class="ellipsis">{app.account || 'account'}</span> <span class="spacer"></span><Icon name="gear" />
			</button>
			{#if menu}
				<div class="menu card" role="menu">
					<div class="small muted">Theme</div>
					<div class="seg" role="radiogroup" aria-label="Theme">
						{#each themes as t}
							<button role="radio" aria-checked={app.theme === t.id} class:on={app.theme === t.id} onclick={() => setTheme(t.id)}>{t.text}</button>
						{/each}
					</div>
					<a class="btn" href="/loaf/logout" data-sveltekit-reload>Sign out</a>
				</div>
			{/if}
		</div>
	</div>
</nav>

<style>
	.side { width: 248px; background: var(--bg-side); border-right: 1px solid var(--line); display: flex; flex-direction: column; padding: 12px 10px; gap: 10px; height: 100%; }
	.brand { font-weight: 700; font-size: 16px; padding: 2px 8px; letter-spacing: 0.2px; }
	.newp { justify-content: flex-start; background: var(--bg-card); }
	.scroll { flex: 1; overflow-y: auto; display: grid; align-content: start; gap: 2px; }
	.head { font-size: 11px; text-transform: uppercase; letter-spacing: 0.6px; color: var(--muted); padding: 14px 8px 4px; }
	.item { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 8px; color: var(--text); background: none; border: 0; text-align: left; cursor: pointer; width: 100%; }
	.item:hover { background: var(--bg-hover); text-decoration: none; }
	.item.on { background: var(--bg-hover); font-weight: 600; }
	.ellipsis { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
	.pad { padding: 4px 8px; }
	.foot { border-top: 1px solid var(--line); padding-top: 8px; display: grid; gap: 4px; position: relative; }
	.gpu { display: flex; gap: 8px; align-items: center; padding: 4px 8px; line-height: 1.25; }
	.who { padding: 8px; }
	.menu { position: absolute; bottom: 52px; left: 0; right: 0; display: grid; gap: 8px; box-shadow: var(--shadow); z-index: 20; }
	.seg { display: grid; grid-template-columns: repeat(3, 1fr); border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
	.seg button { background: none; border: 0; padding: 5px 0; cursor: pointer; }
	.seg button.on { background: var(--accent); color: var(--accent-ink); }
	.menu .btn { justify-content: center; }
</style>
