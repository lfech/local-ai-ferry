<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { api, ACTIVE, type Run } from '../../lib/api';
	import { app, can, Loader, projectName } from '../../lib/app.svelte';
	import { cancelRun, deleteRun, mayCancel } from '../../lib/actions';
	import { hashQuery, isTraining, runDetail, runTitle, when } from '../../lib/util';
	import { List } from '../../lib/list.svelte';
	import Info from '../../lib/Info.svelte';
	import Pager from '../../lib/Pager.svelte';
	import Working from '../../lib/Working.svelte';
	import Loading from '../../lib/Loading.svelte';
	import Owner from '../../lib/Owner.svelte';
	import Icon from '../../lib/Icon.svelte';
	import SortHead from '../../lib/SortHead.svelte';
	import { Sort } from '../../lib/sort.svelte';

	type SortKey = 'type' | 'name' | 'project' | 'status' | 'created';

	let runs = $state<Run[] | null>(null);
	let typeFilter = $state('all');
	let nameFilter = $state('');
	let projectFilter = $state('all');
	let statusFilter = $state('all');
	let ownerFilter = $state('all');
	const sort = new Sort<SortKey>('created', { created: -1 });

	const loader = new Loader(() => api.runs().then((r) => (runs = r)), () => runs !== null);
	const load = loader.run;
	const then = async (asked: Promise<unknown>) => { if (await asked) await load(); };
	// Two finished or running trainings can be compared: their curves and what differs in their settings.
	let picked = $state<string[]>([]);
	const chosen = $derived(picked.filter((id) => runs?.some((r) => String(r.id) === id)));
	const comparable = (r: Run) => isTraining(r) && !['waiting', 'queued'].includes(r.status);
	const pick = (id: string) => (picked = picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id].slice(-2));
	onMount(() => {
		fromLink();
		load();
		const t = setInterval(() => runs?.some((r) => ACTIVE.includes(r.status)) && load(), 5000);
		return () => clearInterval(t);
	});

	const runType = (r: Run) => {
		const raw = r.type ?? '';
		if (raw === 'export') return { key: 'export', label: 'Export' };
		if (raw === 'prepare') return { key: 'prepare', label: 'Prepare' };
		if (raw === 'generate') return { key: 'generate', label: 'Generate' };
		if (raw === 'download') return { key: 'download', label: 'Download' };
		if (raw === 'promote') return { key: 'promote', label: 'Research model' };
		if (raw === 'pt' || raw === 'sft' || raw === 'rlhf' || raw.startsWith('train')) return { key: 'training', label: 'Training' };
		return { key: raw || 'other', label: raw ? raw[0].toUpperCase() + raw.slice(1) : 'Run' };
	};
	const runName = (r: Run) => runTitle(r);
	const runSubtitle = (r: Run) => runDetail(r);
	const projectKey = (r: Run) => (r.project == null ? 'none' : String(r.project));
	const projectLabel = (r: Run) => (r.project == null ? 'No training' : projectName(r.project) || String(r.project));
	const pct = (r: Run) => (r.progress == null ? null : Math.round(r.progress * 100));

	const typeOptions = $derived.by(() => {
		const found = new Map<string, string>();
		for (const r of runs ?? []) {
			const info = runType(r);
			found.set(info.key, info.label);
		}
		return [...found].map(([key, label]) => ({ key, label })).sort((a, b) => a.label.localeCompare(b.label));
	});
	const projectOptions = $derived.by(() => {
		const found = new Map<string, string>();
		for (const p of app.projects) found.set(String(p.id), p.name);
		for (const r of runs ?? []) {
			if (r.project != null && !found.has(String(r.project))) found.set(String(r.project), String(r.project));
		}
		if ((runs ?? []).some((r) => r.project == null)) found.set('none', 'No training');
		return [...found].map(([id, label]) => ({ id, label })).sort((a, b) => a.label.localeCompare(b.label));
	});
	// Whose jobs: offered only to accounts that see those of others.
	const owners = $derived([...new Map((runs ?? []).flatMap((r) => (r.owner ? [[r.owner.id, r.owner.name] as const] : [])))].sort((a, b) => a[1].localeCompare(b[1])));
	const statusOptions = $derived.by(() => {
		const found = new Map<string, string>();
		for (const r of runs ?? []) found.set(r.status, r.status);
		return [...found].map(([key, label]) => ({ key, label })).sort((a, b) => a.label.localeCompare(b.label));
	});

	const sortingText = (r: Run, key: SortKey) => {
		if (key === 'type') return runType(r).label;
		if (key === 'name') return `${runName(r)} ${runSubtitle(r)}`;
		if (key === 'project') return projectLabel(r);
		if (key === 'status') return r.status;
		return r.created ?? '';
	};
	const visible = $derived.by(() => {
		const needle = nameFilter.trim().toLowerCase();
		const filtered = (runs ?? []).filter((r) => {
			const name = `${runName(r)} ${runSubtitle(r)} ${r.name ?? ''}`.toLowerCase();
			return (typeFilter === 'all' || runType(r).key === typeFilter)
				&& (statusFilter === 'all' || r.status === statusFilter)
				&& (ownerFilter === 'all' || (r.owner?.id ?? 'own') === ownerFilter)
				&& (projectFilter === 'all' || projectKey(r) === projectFilter)
				&& (!needle || name.includes(needle));
		});
		return sort.rows(filtered, (r, key) => sortingText(r, key).toLowerCase(), (r) => String(r.id));
	});
	const list = new List(() => visible, (r) => String(r.id), 20);
	// Another filter starts at the first page again.
	$effect(() => {
		typeFilter; nameFilter; projectFilter; statusFilter; ownerFilter;
		untrack(() => (list.wanted = 0));
	});
	// Other pages link to a part of the jobs: #/jobs?training=ID, type=KIND and status=STATUS.
	function fromLink() {
		const query = hashQuery();
		projectFilter = query.get('training') ?? 'all';
		typeFilter = query.get('type') ?? 'all';
		statusFilter = query.get('status') ?? 'all';
	}
	const filtersActive = $derived.by(() => typeFilter !== 'all' || nameFilter.trim() !== ''
		|| projectFilter !== 'all' || statusFilter !== 'all' || ownerFilter !== 'all');
	function clearFilters() {
		typeFilter = 'all';
		nameFilter = '';
		projectFilter = 'all';
		statusFilter = 'all';
		ownerFilter = 'all';
	}
</script>

<svelte:window onhashchange={() => location.hash.startsWith('#/jobs?') && fromLink()} />

<div class="page">
	<div>
		<div class="row"><h1>Jobs</h1><Info topic="page.jobs" /></div>
		<p class="muted">Trainings, downloads, imports, evaluations and exports, newest first.</p>
	</div>
	{#if runs === null}
		<Loading {loader} skeleton={{ kind: 'table', head: ['', 'Name', 'Type', 'Training', 'Status', 'Started', ''], cols: [14, 150, 64, 100, 60, 90, 0], rows: 6 }} />
	{:else if !runs.length}
		<p class="muted">No jobs yet. Trainings, downloads, imports and exports appear here with their progress.</p>
	{:else}
		<Working />
		<div class="card row wrap" data-testid="runs-filters" data-help="jobs.filters">
			<label class="field">
				<span>Type</span>
				<select bind:value={typeFilter} data-testid="runs-filter-type">
					<option value="all">All types</option>
					{#each typeOptions as t (t.key)}<option value={t.key}>{t.label}</option>{/each}
				</select>
			</label>
			<label class="field search">
				<span>Name</span>
				<input type="search" bind:value={nameFilter} placeholder="Filter by name" data-testid="runs-filter-name" />
			</label>
			<label class="field">
				<span>Training</span>
				<select bind:value={projectFilter} data-testid="runs-filter-project">
					<option value="all">All trainings</option>
					{#each projectOptions as p (p.id)}<option value={p.id}>{p.label}</option>{/each}
				</select>
			</label>
			<label class="field">
				<span>Status</span>
				<select bind:value={statusFilter} data-testid="runs-filter-status">
					<option value="all">All statuses</option>
					{#each statusOptions as s (s.key)}<option value={s.key}>{s.label}</option>{/each}
				</select>
			</label>
			{#if owners.length}<label class="field">
				<span>Account</span>
				<select bind:value={ownerFilter} data-testid="runs-filter-owner">
					<option value="all">All accounts</option>
					<option value="own">My jobs</option>
					{#each owners as [id, name] (id)}<option value={id}>{name}</option>{/each}
				</select>
			</label>{/if}
			{#if filtersActive}<button class="btn ghost" data-testid="runs-filter-clear" onclick={clearFilters}>Clear filters</button>{/if}
		</div>

		{#if chosen.length}
			<div class="card row wrap" data-testid="compare-bar">
				<span class="grow">{chosen.length === 1 ? 'One training selected. Select a second one to compare them.' : 'Two trainings selected.'}</span>
				<button class="btn" onclick={() => (picked = [])}>Clear</button>
				<a class="btn primary" class:off={chosen.length < 2} aria-disabled={chosen.length < 2} data-testid="compare-open"
					href={chosen.length < 2 ? undefined : `#/compare?a=${encodeURIComponent(chosen[0])}&b=${encodeURIComponent(chosen[1])}`}>Compare</a>
			</div>
		{/if}
		{#if !visible.length}
			<div class="card muted">No jobs match the filters.</div>
		{:else}
			<div class="card" style="padding:0;overflow-x:auto">
				<table data-testid="runs-table">
					<thead>
						<tr>
							<th class="pick"><span class="sr">Compare</span></th>
							<SortHead {sort} key="name" label="Name" testid="runs-sort-name" />
							<SortHead {sort} key="type" label="Type" testid="runs-sort-type" />
							<SortHead {sort} key="project" label="Training" testid="runs-sort-project" />
							<SortHead {sort} key="status" label="Status" testid="runs-sort-status" />
							<SortHead {sort} key="created" label="Started" testid="runs-sort-created" />
							<th></th>
						</tr>
					</thead>
					<tbody>
						{#each list.shown as r (r.id)}
							<tr data-testid="run-row" data-run-id={r.id} data-run-type={runType(r).key}>
								<td class="pick">{#if comparable(r)}<input type="checkbox" title="Compare this training" aria-label="Compare {runName(r)} {r.id}" data-testid="run-compare" checked={chosen.includes(String(r.id))} onchange={() => pick(String(r.id))} />{/if}</td>
								<td><a href="#/jobs/{r.id}">{runName(r)}</a>{#if runSubtitle(r)}<div class="muted small">{runSubtitle(r)}</div>{/if}{#if r.owner}<div><Owner item={r} /></div>{/if}</td>
								<td><span class="pill">{runType(r).label}</span></td>
								<td>{projectLabel(r)}</td>
								<td>
									<span class="pill {r.status}">{r.status}{#if r.status === 'running' && pct(r) !== null}{' '}{pct(r)} %{/if}</span>
									{#if r.phase && r.status === 'running'}<div class="muted small">{r.phase}</div>{/if}
								</td>
								<td class="muted">{when(r.created)}</td>
								<td class="actions">
									{#if mayCancel(r)}
											<button class="btn ghost icon-btn" title="Cancel job" aria-label="Cancel job {r.id}"
												data-testid="job-cancel"
												onclick={() => then(cancelRun(r))}><Icon name="stop" /></button>
									{/if}
									{#if !r.read_only && can('r.run')}
										<button class="btn ghost icon-btn danger" title={ACTIVE.includes(r.status) ? 'Cancel the job before deleting it' : 'Delete job'}
											aria-label="Delete job {r.id}" data-testid="job-delete" disabled={ACTIVE.includes(r.status)}
											onclick={() => then(deleteRun(r))}><Icon name="trash" /></button>
									{/if}
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
			<Pager {list} noun="jobs" testid="runs-pages" />
		{/if}
	{/if}
</div>

<style>
	p { margin: 0; }
	.card.row { align-items: flex-end; padding: 12px 14px; }
	.field { flex: 1 1 140px; }
	.field.search { flex: 2 1 220px; }
	.pick { width: 28px; padding-right: 0; }
	.off { opacity: 0.5; cursor: not-allowed; }
	.actions { white-space: nowrap; text-align: right; }
</style>
