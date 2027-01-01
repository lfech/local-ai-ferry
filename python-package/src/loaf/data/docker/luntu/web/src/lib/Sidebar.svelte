<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { deleteTraining } from './actions';
	import { api } from './api';
	import type { Project } from './api';
	import { app, can, fail, mayOpen, openedTraining, refreshProjects, systemPages } from './app.svelte';
	import type { TopicId } from './help';
	import type { Entry } from './system';
	import Icon from './Icon.svelte';
	import Owner from './Owner.svelte';
	import ResourcePopup from './ResourcePopup.svelte';
	import { matches, runTitle } from './util';

	let { onnew, onnavigate, width: sideWidth = $bindable(248) }:
		{ onnew: () => void; onnavigate: () => void; width?: number } = $props();
	// Research and System fold; the choice is kept per browser. About starts folded at every start, unless one of its
	// pages is open.
	let fold = $state({ research: true, system: true, about: false });
	let trainingMenu = $state<string | null>(null);
	let editing = $state<string | null>(null);
	let editName = $state('');
	let busy = $state(false);
	let resizing = $state(false);
	let gpuOpen = $state(false);

	onMount(() => {
		try {
			const saved = Number(localStorage.getItem('luntu-sidebar-width'));
			if (saved > 0) sideWidth = Math.min(560, Math.max(180, saved));
			for (const k of ['research', 'system'] as const) fold[k] = localStorage.getItem(`luntu-fold-${k}`) !== '0';
		} catch { /* private mode */ }
	});
	function toggle(k: 'research' | 'system' | 'about') {
		fold[k] = !fold[k];
		if (k === 'about') return;
		try { localStorage.setItem(`luntu-fold-${k}`, fold[k] ? '1' : '0'); } catch { /* private mode */ }
	}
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
		if (!(await deleteTraining(id, name, app.projects.find((p) => String(p.id) === id)))) return;
		await refreshProjects();
		if (page.params.id === id) await goto('#/');
	}

	const resources: { href: string; path: string; icon: string; text: string; help: TopicId }[] = [
		{ href: '#/datasets', path: '/datasets', icon: 'data', text: 'Datasets', help: 'page.datasets' },
		{ href: '#/system/models', path: '/system/models', icon: 'model', text: 'Models', help: 'page.models' },
		{ href: '#/checkpoints', path: '/checkpoints', icon: 'check', text: 'Checkpoints', help: 'page.checkpoints' },
		{ href: '#/presets', path: '/presets', icon: 'gear', text: 'Presets', help: 'page.presets' },
		{ href: '#/jobs', path: '/jobs', icon: 'run', text: 'Jobs', help: 'page.jobs' }
	];

	// Up to FEW trainings are listed all. Of more, the sidebar keeps those that matter now, always in the same order: the open
	// one, those with a job at work, those opened lately, and the newest. The others are a search or one click away.
	const FEW = 8;
	let find = $state('');
	const many = $derived(app.projects.length > FEW);
	const jobOf = $derived(new Map(app.working.filter((r) => r.project != null).map((r) => [String(r.project), r])));
	const listed = $derived.by((): Project[] => {
		if (!many) return app.projects;
		if (find.trim()) return app.projects.filter((p) => matches(find, `${p.name} ${p.owner?.name ?? ''}`));
		const newest = app.projects.filter((p) => !p.owner).sort((a, b) => (b.created ?? '').localeCompare(a.created ?? '')).map((p) => String(p.id));
		const keep = new Set([...jobOf.keys(), ...app.recent, ...newest].filter((id) => app.projects.some((p) => String(p.id) === id)).slice(0, FEW - 1));
		if (page.params.id && here('/trainings')) keep.add(page.params.id);
		return app.projects.filter((p) => keep.has(String(p.id)));
	});
	const LIMIT = 15; // matches of a search shown at once
	$effect(() => {
		const id = page.route.id === '/trainings/[id]' ? page.params.id : undefined;
		if (id && app.projects.some((p) => String(p.id) === id)) openedTraining(id);
	});

	function closeMenu(event: MouseEvent | KeyboardEvent) {
		if (event instanceof KeyboardEvent) {
			if (event.key === 'Escape') trainingMenu = null;
			return;
		}
		if (trainingMenu) trainingMenu = null;
	}
	// The entry of the open page can lie below the fold: bring it into view, without moving a list that shows it already.
	let nav: HTMLElement;
	$effect(() => {
		page.route.id; page.params.id; app.loaded; app.projects.length; sub.length; research.available;
		const t = setTimeout(() => nav?.querySelector('.item.on')?.scrollIntoView({ block: 'nearest' }), 260); // after the folding
		return () => clearTimeout(t);
	});
	// The route id (for example /runs/[id]) is stable under the hash router; url.pathname is not.
	const here = (p: string) => (page.route.id ?? '') === p || (page.route.id ?? '').startsWith(p + '/');

	const research = $derived<Entry>(app.summary?.research ?? { available: true, reason: null });
	// Models alone is no System section: a Researcher reaches that page through Resources (RUI-20).
	const sub = $derived.by(() => {
		const pages = systemPages.filter((p) => p.id !== 'overview' && p.see());
		return pages.length === 1 && pages[0].id === 'models' && !can('m.edit') ? [] : pages;
	});
	// The commands at work: the running one and those that wait. While none runs, `waiting` counts the shown one too.
	const commands = $derived.by(() => {
		const command = app.summary?.command;
		return command ? Math.max(1, (command.waiting ?? 0) + (command.status === 'running' ? 1 : 0)) : 0;
	});
	function shortStatus(entry: Entry): string {
		if (entry.status) return entry.status;
		const reason = entry.reason ?? '';
		if (/is stopped/i.test(reason)) return 'Stopped';
		if (/is off/i.test(reason)) return 'Off';
		if (/not built/i.test(reason)) return 'Not built';
		if (/offline|paused/i.test(reason)) return 'Offline';
		return 'Unavailable';
	}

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

<nav class="side" class:resizing style="width: {sideWidth}px" aria-label="Main" data-help="sidebar" bind:this={nav}>
	<div class="resizer" role="separator" aria-orientation="vertical" aria-label="Resize sidebar" onpointerdown={startResize}></div>

	<div class="scroll">
		{#snippet outside(id: string, name: string, e: Entry | undefined)}
			{#if !e}
				<div class="item top locked" data-testid="side-{id}" aria-disabled="true"><span>{name}</span></div>
			{:else if e.available && e.url}
				<a class="item top" data-testid="side-{id}" href={e.url} target="_blank" rel="noopener"><span class="grow">{name}</span><Icon name="external" size={13} /></a>
			{:else}
				<div class="item top locked" data-testid="side-{id}" aria-disabled="true" title={e.reason ?? ''}>
					<span class="grow ellipsis">{name}</span><span class="small muted status">{shortStatus(e)}</span>
				</div>
			{/if}
		{/snippet}

		{#if mayOpen('overview')}
			<a class="item top" class:on={here('/system/overview')} data-testid="side-overview" data-help="page.overview" href="#/system/overview" onclick={onnavigate}>
				<span class="grow">Overview</span>
				{#if app.summary}<span class="pill mode" class:ok={app.summary.online}>{app.summary.online ? 'Online' : 'Offline'}</span>{/if}
			</a>
		{/if}
		{@render outside('chat', 'Chat (Open WebUI)', app.summary?.chat)}
		{@render outside('insight', 'Insight (OpenLIT)', app.summary?.insight)}

		{#if can('r.view') || can('r.all')}
			{#if research.available}
				<button class="item top" data-testid="side-research" aria-expanded={fold.research} aria-controls="fold-research" onclick={() => toggle('research')}>
					<span class="grow">Research</span><span class="chev" class:open={fold.research}><Icon name="chevron" /></span>
				</button>
				<div class="fold" class:open={fold.research} inert={!fold.research} id="fold-research"><div class="tree">
			<div class="group" data-help="sidebar.trainings">
			<div class="head">Training</div>
			{#if many}
				<input class="find" type="search" bind:value={find} placeholder="Find a training" aria-label="Find a training" autocomplete="off" data-testid="training-find"
					onkeydown={(e) => { if (e.key === 'Escape' && find) { e.preventDefault(); find = ''; } }} />
			{/if}
			{#each listed.slice(0, many ? LIMIT : undefined) as p (p.id)}
				{@const job = jobOf.get(String(p.id))}
				{#if editing === String(p.id)}
					<div class="train-edit">
						<input bind:value={editName} aria-label="Training name" data-testid="training-rename-input" disabled={busy}
							onkeydown={(e) => { if (e.key === 'Enter') saveRename(String(p.id), p.name); if (e.key === 'Escape') editing = null; }} />
						<button class="btn ghost icon-btn" title="Save name" aria-label="Save name" data-testid="training-rename-save" disabled={busy} onclick={() => saveRename(String(p.id), p.name)}><Icon name="check" /></button>
						<button class="btn ghost icon-btn" title="Cancel" aria-label="Cancel" onclick={() => (editing = null)}><Icon name="close" /></button>
					</div>
				{:else}
					<div class="train-row">
						<a class="item" data-testid="project-link" class:on={here('/trainings') && page.params.id === String(p.id)} href="#/trainings/{p.id}" onclick={onnavigate}>
							<Icon name="folder" /> <span class="ellipsis">{p.name}</span><Owner item={p} />
							{#if job}<span class="live" data-testid="training-working" title="{runTitle(job)}: {job.status}{job.status === 'running' && job.progress != null ? `, ${Math.round(job.progress * 100)} %` : ''}"></span>{/if}
						</a>
						{#if !p.read_only && can('r.view')}
						<button class="item more" aria-label="Training actions" aria-haspopup="menu" aria-expanded={trainingMenu === String(p.id)}
							data-testid="training-menu" onclick={(e) => toggleTrainingMenu(e, String(p.id))}>⋯</button>
						{#if trainingMenu === String(p.id)}
							<div class="tmenu card" role="menu">
								<button class="item" role="menuitem" aria-label="Rename training" title="Rename training" data-testid="training-rename" onclick={(e) => startEdit(e, String(p.id), p.name)}><Icon name="pencil" /></button>
								<button class="item danger" role="menuitem" aria-label="Delete training" title="Delete training" data-testid="training-delete" disabled={busy}
									onclick={(e) => removeTraining(e, String(p.id), p.name)}><Icon name="trash" /></button>
							</div>
						{/if}
						{/if}
					</div>
				{/if}
			{:else}
				<div class="muted small pad">{find ? 'No training has this name.' : 'No trainings yet.'}</div>
			{/each}
			{#if can('r.view')}
				<button class="item new" data-testid="new-project" onclick={() => { onnew(); onnavigate(); }}><Icon name="plus" size={12} /> New project</button>
			{/if}
			{#if app.projects.length > 1}
				<a class="item new" class:on={page.route.id === '/trainings'} data-testid="all-trainings" data-help="page.trainings" href="#/trainings" onclick={onnavigate}><Icon name="menu" size={12} /> All trainings ({app.projects.length})</a>
			{/if}
			</div>

			<div class="head">Resources</div>
			{#each resources as n}
				<a class="item" class:on={here(n.path)} href={n.href} data-help={n.help} onclick={onnavigate}><Icon name={n.icon} /> <span class="grow">{n.text}</span>
					{#if n.path === '/jobs' && app.working.length}<span class="pill at-work" data-testid="jobs-working" title="{app.working.length} running or waiting">{app.working.length}</span>{/if}</a>
			{/each}

			<div class="head">Publish</div>
			<a class="item" class:on={here('/evaluation')} href="#/evaluation" data-help="page.evaluation" onclick={onnavigate}><Icon name="chart" /> Evaluation</a>
			<a class="item" class:on={here('/models')} href="#/models" data-help="page.publish" onclick={onnavigate}><Icon name="model" /> Publish to Chat</a>

				</div></div>
			{:else}
				<div class="item top locked" data-testid="side-research" aria-disabled="true" title={research.reason ?? ''}>
					<span class="grow ellipsis">Research</span><span class="small muted status">{shortStatus(research)}</span>
				</div>
			{/if}
		{/if}

		{#if sub.length}
			<button class="item top" data-testid="side-system" aria-expanded={fold.system} aria-controls="fold-system" onclick={() => toggle('system')}>
				<span class="grow">System</span><span class="chev" class:open={fold.system}><Icon name="chevron" /></span>
			</button>
			<div class="fold" class:open={fold.system} inert={!fold.system} id="fold-system"><div class="tree">
				{#each sub as p (p.id)}
					<a class="item" class:on={here('/system/' + p.id)} href="#/system/{p.id}" data-help="page.{p.id}" onclick={onnavigate}><span class="grow">{p.text}</span>
						{#if p.id === 'activity' && commands}<span class="pill at-work" data-testid="activity-working" title="{commands} running or waiting">{commands}</span>{/if}</a>
				{/each}
			</div></div>
		{/if}

		<button class="item top" data-testid="side-about" data-help="page.about" aria-expanded={fold.about || here('/about')} aria-controls="fold-about" onclick={() => toggle('about')}>
			<span class="grow">About</span><span class="chev" class:open={fold.about || here('/about')}><Icon name="chevron" /></span>
		</button>
		<div class="fold" class:open={fold.about || here('/about')} inert={!(fold.about || here('/about'))} id="fold-about"><div class="tree">
			<a class="item" class:on={here('/about/guide')} data-testid="side-guide" href="#/about/guide" onclick={onnavigate}><Icon name="search" /> Guide</a>
			<a class="item" class:on={here('/about/architecture')} data-testid="side-architecture" href="#/about/architecture" onclick={onnavigate}><Icon name="model" /> Architecture</a>
			<a class="item" class:on={here('/about/dataset-file-support')} data-testid="side-dataset-support" href="#/about/dataset-file-support" onclick={onnavigate}><Icon name="data" /> Dataset file support</a>
			<a class="item" class:on={here('/about/licenses')} data-testid="side-licenses" href="#/about/licenses" onclick={onnavigate}><Icon name="check" /> Licenses</a>
		</div></div>
	</div>

	<div class="foot">
		<button class="gpu" title={gpuTitle} aria-haspopup="dialog" data-testid="gpu-open" data-help="sidebar.status" onclick={() => (gpuOpen = true)}>
			<Icon name="chip" />
			<div>
				<div>{gpuText}</div>
				<div class="muted small">{queueText}</div>
			</div>
		</button>
		{#if gpuOpen}<ResourcePopup onclose={() => (gpuOpen = false)} />{/if}
		<button class="item who" aria-haspopup="dialog" data-testid="account-open" data-help="sidebar.account" onclick={() => (app.panel = true)}>
			<Icon name="user" />
			<span class="grow"><span class="ellipsis name">{app.account || 'account'}</span><span class="muted small block ellipsis">{app.role}</span></span>
			<span class="muted small">Account</span>
		</button>
	</div>
</nav>

<svelte:window onclick={closeMenu} onkeydown={closeMenu} />

<style>
	.side { position: relative; width: 248px; background: var(--bg-side); border-right: 1px solid var(--line); display: flex; flex-direction: column; padding: 54px 10px 12px; gap: 10px; height: 100%; }
	.resizer { position: absolute; top: 0; right: -3px; width: 7px; height: 100%; cursor: col-resize; z-index: 5; }
	.resizer:hover, .side.resizing .resizer { background: var(--line); }
	.scroll { flex: 1; overflow-y: auto; display: grid; align-content: start; gap: 2px; }
	.head { font-size: 11px; text-transform: uppercase; letter-spacing: 0.6px; color: var(--muted); padding: 10px 8px 4px; }
	.item { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 8px; color: var(--text); background: none; border: 0; text-align: left; cursor: pointer; width: 100%; }
	.item:hover { background: var(--bg-hover); text-decoration: none; }
	.item.on { background: var(--bg-hover); font-weight: 600; }
	.item.top.on { font-weight: 600; }
	.item.new { gap: 8px; padding: 2px 8px 2px 10px; font-size: 11px; line-height: 1.3; color: var(--muted); }
	.item.new:hover { color: var(--text); }
	@media (prefers-reduced-motion: reduce) { .fold, .chev { transition: none; } .live { animation: none; } }
	.ellipsis { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
	.pad { padding: 4px 8px; }
	.group { display: grid; grid-template-columns: minmax(0, 1fr); gap: 1px; }
	.find { padding: 4px 8px; margin-bottom: 3px; font-size: 12px; }
	/* A job of the training is at work. */
	.live { flex: none; width: 8px; height: 8px; margin-left: auto; border-radius: 50%; background: var(--accent); animation: live 1.6s ease-in-out infinite; }
	@keyframes live { 50% { opacity: 0.35; } }
	.at-work { font-weight: 400; color: var(--accent); }
	.foot { border-top: 1px solid var(--line); padding-top: 8px; display: grid; gap: 4px; }
	.gpu { display: flex; gap: 8px; align-items: center; padding: 4px 8px; line-height: 1.25; width: 100%; border: 0; border-radius: 8px; background: none; color: inherit; text-align: left; cursor: pointer; font: inherit; }
	.gpu:hover { background: var(--bg-hover); }
	.who { padding: 6px 8px; }
	.name { display: block; font-weight: 600; }
	.block { display: block; }
	.grow { flex: 1; min-width: 0; }
	.top { font-weight: 600; margin-top: 4px; }
	.top.locked { display: flex; align-items: center; gap: 8px; color: var(--muted); cursor: not-allowed; }
	.top.locked:hover { background: none; }
	.top.locked span:first-child { opacity: 0.8; }
	.top.locked .status { flex: none; white-space: nowrap; text-align: right; }
	.mode { font-weight: 400; }
	.mode.ok { color: var(--ok); }
	.chev { display: flex; color: var(--muted); transition: transform 0.22s ease; }
	.chev.open { transform: rotate(90deg); }
	/* Folding: the row height animates from 0 to its content; hidden rows leave the tab order (inert). */
	.fold { display: grid; grid-template-rows: 0fr; visibility: hidden; transition: grid-template-rows 0.22s ease, visibility 0s 0.22s; }
	.fold.open { grid-template-rows: 1fr; visibility: visible; transition-delay: 0s; }
	.fold > div { min-height: 0; overflow: hidden; }
	.tree { display: grid; grid-template-columns: minmax(0, 1fr); gap: 1px; margin-left: 10px; padding-left: 8px; border-left: 1px solid var(--line); }
	.train-row { position: relative; display: flex; align-items: center; gap: 2px; }
	.train-row { border-radius: 8px; }
	.train-row .item:not(.more) { flex: 1; min-width: 0; }
	.more { flex: 0 0 auto; width: auto; padding: 4px 5px; color: var(--muted); background: transparent; border: 0; }
	.more:hover, .more:focus-visible { background: transparent; color: var(--text); text-decoration: none; }
	.tmenu { position: absolute; right: 0; top: 100%; display: flex; gap: 2px; width: max-content; z-index: 30; padding: 4px; box-shadow: var(--shadow); }
	.tmenu .item.danger { color: var(--bad); }
	.tmenu .item { width: 28px; height: 28px; padding: 5px; justify-content: center; }
	.train-edit { display: flex; align-items: center; gap: 2px; padding: 2px 0; }
	.train-edit input { flex: 1; }
</style>
