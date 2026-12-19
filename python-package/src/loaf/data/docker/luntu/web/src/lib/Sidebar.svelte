<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { api } from './api';
	import { app, fail, refreshProjects, setTheme, type Theme } from './app.svelte';
	import Icon from './Icon.svelte';
	import LuntuLogo from './LuntuLogo.svelte';

	let { onnew, onnavigate }: { onnew: () => void; onnavigate: () => void } = $props();
	let menu = $state(false);
	let accountBox = $state<HTMLElement | null>(null);
	let trainingMenu = $state<string | null>(null);
	let editing = $state<string | null>(null);
	let editName = $state('');
	let busy = $state(false);
	let sideWidth = $state(248);
	let resizing = $state(false);

	onMount(() => {
		try {
			const saved = Number(localStorage.getItem('luntu-sidebar-width'));
			if (Number.isFinite(saved)) sideWidth = Math.min(560, Math.max(180, saved));
		} catch { /* private mode */ }
	});
	function startResize(event: PointerEvent) {
		event.preventDefault();
		resizing = true;
		const move = (e: PointerEvent) => { sideWidth = Math.min(560, Math.max(180, Math.round(e.clientX))); };
		const stop = () => {
			resizing = false;
			window.removeEventListener('pointermove', move);
			window.removeEventListener('pointerup', stop);
			try { localStorage.setItem('luntu-sidebar-width', String(sideWidth)); } catch { /* private mode */ }
		};
		window.addEventListener('pointermove', move);
		window.addEventListener('pointerup', stop);
	}

	function toggleTrainingMenu(event: MouseEvent, id: string) {
		event.preventDefault();
		event.stopPropagation();
		trainingMenu = trainingMenu === id ? null : id;
	}
	function startEdit(event: MouseEvent, id: string, name: string) {
		event.preventDefault();
		event.stopPropagation();
		trainingMenu = null;
		editing = id;
		editName = name;
	}
	async function saveRename(id: string, current: string) {
		const name = editName.trim();
		if (busy || !name || name === current) {
			editing = null;
			return;
		}
		busy = true;
		try {
			await api.renameProject(id, name);
			editing = null;
			await refreshProjects();
		} catch (e) {
			fail(e);
		} finally {
			busy = false;
		}
	}
	async function removeTraining(event: MouseEvent, id: string, name: string) {
		event.preventDefault();
		event.stopPropagation();
		trainingMenu = null;
		if (!confirm(`Delete training "${name}"? Generated runs, checkpoints, datasets and exports stay.`)) return;
		busy = true;
		try {
			await api.deleteProject(id);
			await refreshProjects();
			if (page.params.id === id) await goto('#/');
		} catch (e) {
			fail(e);
		} finally {
			busy = false;
		}
	}

	const resources = [
		{ href: '#/datasets', path: '/datasets', icon: 'data', text: 'Datasets' },
		{ href: '#/models', path: '/models', icon: 'model', text: 'Models' },
		{ href: '#/checkpoints', path: '/checkpoints', icon: 'check', text: 'Checkpoints' },
		{ href: '#/jobs', path: '/jobs', icon: 'run', text: 'Jobs' }
	];

	function closeMenu(event: MouseEvent | KeyboardEvent) {
		if (event instanceof KeyboardEvent) {
			if (event.key === 'Escape') {
				menu = false;
				trainingMenu = null;
			}
			return;
		}
		if (trainingMenu) trainingMenu = null;
		if (!menu) return;
		if (accountBox && !accountBox.contains(event.target as Node)) menu = false;
	}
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
		const percentages = g.gpus.map((gpu) => gpu.utilization).filter((value): value is number => typeof value === 'number');
		if (percentages.length) {
			const used = Math.max(...percentages);
			return g.gpus.length === 1 ? `GPU ${used} %` : `${g.gpus.length} GPUs  up to ${used} %`;
		}
		const worst = g.gpus.reduce((a, b) => (b.free_mib / b.total_mib < a.free_mib / a.total_mib ? b : a));
		const used = Math.round((1 - worst.free_mib / worst.total_mib) * 100);
		return g.gpus.length === 1 ? `GPU memory ${used} %` : `${g.gpus.length} GPUs  up to ${used} % memory`;
	});
	const queueText = $derived(
		app.gpus
			? `${typeof app.gpus.cpu === 'number' ? `CPU ${Math.round(app.gpus.cpu)} %, ` : ''}${app.gpus.running} running, ${app.gpus.queued} queued`
			: ''
	);
	const gpuTitle = $derived(
		app.gpus?.gpus
			.map((g) => `GPU ${g.index} ${g.name}: ${g.utilization != null ? `${g.utilization}% utilization, ` : ''}${Math.round((g.total_mib - g.free_mib) / 1024 * 10) / 10} of ${Math.round(g.total_mib / 1024 * 10) / 10} GiB used`)
			.join('\n') || ''
	);
</script>

<nav class="side" class:resizing style="width: {sideWidth}px" aria-label="Main">
	<div class="resizer" role="separator" aria-orientation="vertical" aria-label="Resize sidebar" onpointerdown={startResize}></div>
	<div class="brand"><span class="logo"><LuntuLogo size={30} /></span><span>Luntu</span></div>

	<div class="scroll">
		<div class="head-row">
			<div class="head">Training</div>
			<button class="btn ghost new-plus" aria-label="New training" title="New training" data-testid="new-project"
				onclick={() => { onnew(); onnavigate(); }}><Icon name="plus" /></button>
		</div>
		{#each app.projects as p (p.id)}
			{#if editing === String(p.id)}
				<div class="train-edit">
					<input bind:value={editName} aria-label="Training name" data-testid="training-rename-input" disabled={busy}
						onkeydown={(e) => { if (e.key === 'Enter') saveRename(String(p.id), p.name); if (e.key === 'Escape') editing = null; }} />
					<button class="btn ghost" data-testid="training-rename-save" disabled={busy} onclick={() => saveRename(String(p.id), p.name)}>Save</button>
					<button class="btn ghost" onclick={() => (editing = null)}>Cancel</button>
				</div>
			{:else}
				<div class="train-row">
					<a class="item" data-testid="project-link" class:on={here('/trainings') && page.params.id === String(p.id)} href="#/trainings/{p.id}" onclick={onnavigate}>
						<Icon name="folder" /> <span class="ellipsis">{p.name}</span>
					</a>
					<button class="item more" aria-label="Training actions" aria-haspopup="menu" aria-expanded={trainingMenu === String(p.id)}
						data-testid="training-menu" onclick={(e) => toggleTrainingMenu(e, String(p.id))}>⋯</button>
					{#if trainingMenu === String(p.id)}
						<div class="tmenu card" role="menu">
							<button class="item" role="menuitem" aria-label="Rename training" title="Rename training" data-testid="training-rename" onclick={(e) => startEdit(e, String(p.id), p.name)}><Icon name="pencil" /></button>
							<button class="item danger" role="menuitem" aria-label="Delete training" title="Delete training" data-testid="training-delete" disabled={busy}
								onclick={(e) => removeTraining(e, String(p.id), p.name)}><Icon name="trash" /></button>
						</div>
					{/if}
				</div>
			{/if}
		{:else}
			<div class="muted small pad">No trainings yet.</div>
		{/each}

		<div class="head">Resources</div>
		{#each resources as n}
			<a class="item" class:on={here(n.path)} href={n.href} onclick={onnavigate}><Icon name={n.icon} /> {n.text}</a>
		{/each}

		<div class="head">Evaluation</div>
		<a class="item" class:on={here('/evaluation')} href="#/evaluation" onclick={onnavigate}><Icon name="chart" /> Evaluation</a>
	</div>

	<div class="foot">
		<div class="gpu" title={gpuTitle}>
			<Icon name="chip" />
			<div>
				<div>{gpuText}</div>
				<div class="muted small">{queueText}</div>
			</div>
		</div>
		<div class="acct" bind:this={accountBox}>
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

<svelte:window onclick={closeMenu} onkeydown={closeMenu} />

<style>
	.side { position: relative; width: 248px; background: var(--bg-side); border-right: 1px solid var(--line); display: flex; flex-direction: column; padding: 12px 10px; gap: 10px; height: 100%; }
	.resizer { position: absolute; top: 0; right: -3px; width: 7px; height: 100%; cursor: col-resize; z-index: 5; }
	.resizer:hover, .side.resizing .resizer { background: var(--line); }
	.brand { font-weight: 700; font-size: 19px; padding: 2px 8px; letter-spacing: 0.2px; display: flex; align-items: center; justify-content: center; gap: 9px; }
	.logo { flex: none; display: grid; place-items: center; border-radius: 8px; box-shadow: 0 1px 2px rgb(0 0 0 / 0.18); }
	.head-row { display: flex; align-items: center; justify-content: space-between; padding: 14px 8px 4px; }
	.head-row .head { padding: 0; }
	.new-plus { padding: 4px 6px; color: var(--muted); flex: none; }
	.new-plus:hover { color: var(--text); }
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
	.train-row { position: relative; display: flex; align-items: center; gap: 2px; }
	.train-row { border-radius: 8px; }
	.train-row .item:not(.more) { flex: 1; min-width: 0; }
	.more { flex: 0 0 auto; width: auto; padding: 4px 5px; color: var(--muted); background: transparent; border: 0; }
	.more:hover, .more:focus-visible { background: transparent; color: var(--text); text-decoration: none; }
	.tmenu { position: absolute; right: 0; top: 100%; display: flex; gap: 2px; width: max-content; z-index: 30; padding: 4px; box-shadow: var(--shadow); }
	.tmenu .item { width: 28px; height: 28px; padding: 5px; justify-content: center; }
	.train-edit { display: grid; gap: 4px; padding: 4px; }
	.train-edit .btn { justify-content: flex-start; }
</style>
