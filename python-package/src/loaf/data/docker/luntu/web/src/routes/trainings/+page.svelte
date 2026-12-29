<script lang="ts">
	import { onMount } from 'svelte';
	import { deleteTraining } from '../../lib/actions';
	import { STAGES, type Project } from '../../lib/api';
	import { app, can, refreshProjects } from '../../lib/app.svelte';
	import { List } from '../../lib/list.svelte';
	import { Sort } from '../../lib/sort.svelte';
	import Icon from '../../lib/Icon.svelte';
	import Info from '../../lib/Info.svelte';
	import ListSearch from '../../lib/ListSearch.svelte';
	import Owner from '../../lib/Owner.svelte';
	import Pager from '../../lib/Pager.svelte';
	import Skeleton from '../../lib/Skeleton.svelte';
	import SortHead from '../../lib/SortHead.svelte';
	import Working from '../../lib/Working.svelte';

	// Every training with its stage and its next step: the overview that the sidebar is too narrow for.
	const NAMES = { data: 'Data', train: 'Train', evaluate: 'Evaluate', release: 'Release' };
	type Key = 'name' | 'stage' | 'created';
	const sort = new Sort<Key>('created', { created: -1, stage: -1 });
	let stage = $state('');
	const rows = $derived(sort.rows(app.projects.filter((p) => !stage || p.stage === stage),
		(p, key) => (key === 'stage' ? STAGES.indexOf(p.stage) : p[key]), (p) => p.name));
	const list = new List(() => rows, (p: Project) => `${p.name} ${p.description ?? ''} ${p.owner?.name ?? ''} ${p.next ?? ''}`, 15);
	const count = (s: string) => app.projects.filter((p) => p.stage === s).length;
	const working = $derived(new Set(app.working.map((r) => String(r.project ?? ''))));
	// Until the first answer, an empty list would claim that there are no trainings.
	let fetched = $state(false);
	onMount(() => void refreshProjects().finally(() => (fetched = true)));
	async function remove(p: Project) {
		if (await deleteTraining(String(p.id), p.name, p)) await refreshProjects();
	}
</script>

<div class="page" data-testid="trainings">
	<div class="row wrap">
		<div class="grow">
			<div class="row"><h1>Trainings</h1><Info topic="page.trainings" /></div>
			<p class="muted">Each training leads from data to a chat model. Open one to go on with it.</p>
		</div>
		{#if can('r.view')}<button class="btn primary" data-testid="trainings-new" onclick={() => (app.creating = true)}><Icon name="plus" /> New project</button>{/if}
	</div>
	<Working />
	{#if app.projects.length}
		<div class="row wrap">
			<div class="seg" role="group" aria-label="Stage">
				<button class:on={!stage} aria-pressed={!stage} onclick={() => { stage = ''; list.wanted = 0; }}>All {app.projects.length}</button>
				{#each STAGES as s (s)}
					<button class:on={stage === s} aria-pressed={stage === s} disabled={!count(s)} data-testid="trainings-stage" data-stage={s} onclick={() => { stage = s; list.wanted = 0; }}>{NAMES[s]} {count(s)}</button>
				{/each}
			</div>
			<ListSearch {list} noun="trainings" testid="trainings-search" />
		</div>
		<div class="card flush">
			<table class="mid" data-testid="trainings-table">
				<thead><tr><SortHead {sort} key="name" label="Training" /><SortHead {sort} key="stage" label="Stage" /><th>Next</th><SortHead {sort} key="created" label="Created" /><th><span class="sr">Actions</span></th></tr></thead>
				<tbody>
					{#each list.shown as p (p.id)}
						<tr data-testid="training-row">
							<th scope="row"><a href="#/trainings/{p.id}">{p.name}</a> <Owner item={p} />{#if p.description}<div class="small muted plain">{p.description}</div>{/if}</th>
							<td><span class="pill" class:running={working.has(String(p.id))}>{NAMES[p.stage] ?? p.stage}{working.has(String(p.id)) ? ', at work' : ''}</span></td>
							<td class="small muted">{p.next ?? ''}</td>
							<td class="small muted nowrap">{p.created ? new Date(p.created).toLocaleDateString() : ''}</td>
							<td><div class="btns">{#if !p.read_only && can('r.view')}<button class="btn ghost icon-btn danger" title="Delete training" aria-label="Delete training" data-testid="trainings-delete" onclick={() => remove(p)}><Icon name="trash" /></button>{/if}</div></td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<Pager {list} noun="trainings" testid="trainings-pages" />
	{:else if !fetched}
		<Skeleton kind="table" head={['Training', 'Stage', 'Next', 'Created', '']} cols={[170, 60, 150, 70, 0]} rows={4} />
	{:else}
		<p class="muted">No trainings yet.</p>
	{/if}
</div>

<style>
	p { margin: 0; }
	.plain { font-weight: 400; }
	.seg { flex-wrap: wrap; max-width: 100%; }
	.seg button { white-space: nowrap; }
	th[scope='row'] { overflow-wrap: anywhere; min-width: 160px; }
</style>
