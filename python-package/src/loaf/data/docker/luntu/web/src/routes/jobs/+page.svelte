<script lang="ts">
	import { onMount } from 'svelte';
	import { api, ACTIVE, type Run } from '../../lib/api';
	import { app, fail, projectName } from '../../lib/app.svelte';
	import { runDetail, runTitle, when } from '../../lib/util';
	import Icon from '../../lib/Icon.svelte';

	type SortKey = 'type' | 'name' | 'project' | 'status' | 'created';

	let runs = $state<Run[] | null>(null);
	let typeFilter = $state('all');
	let nameFilter = $state('');
	let projectFilter = $state('all');
	let statusFilter = $state('all');
	let sortKey = $state<SortKey>('created');
	let sortDir = $state<'asc' | 'desc'>('desc');

	const load = () => api.runs().then((r) => (runs = r)).catch(fail);
	let deleting = $state<string | null>(null);
	async function removeRun(r: Run) {
		if (!confirm(`Delete job ${r.id}?`)) return;
		deleting = String(r.id);
		try {
			await api.deleteRun(r.id);
			await load();
		} catch (e) { fail(e); } finally { deleting = null; }
	}
	onMount(() => {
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
		if (raw === 'pt' || raw === 'sft' || raw.startsWith('train')) return { key: 'training', label: 'Training' };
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
				&& (projectFilter === 'all' || projectKey(r) === projectFilter)
				&& (!needle || name.includes(needle));
		});
		const direction = sortDir === 'asc' ? 1 : -1;
		return [...filtered].sort((a, b) => {
			const left = sortingText(a, sortKey).toLowerCase();
			const right = sortingText(b, sortKey).toLowerCase();
			return direction * left.localeCompare(right) || String(a.id).localeCompare(String(b.id));
		});
	});
	const filtersActive = $derived.by(() => typeFilter !== 'all' || nameFilter.trim() !== ''
		|| projectFilter !== 'all' || statusFilter !== 'all');
	function clearFilters() {
		typeFilter = 'all';
		nameFilter = '';
		projectFilter = 'all';
		statusFilter = 'all';
	}
	function sortBy(key: SortKey) {
		if (sortKey === key) sortDir = sortDir === 'asc' ? 'desc' : 'asc';
		else {
			sortKey = key;
			sortDir = 'asc';
		}
	}
	const ariaSort = (key: SortKey) =>
		sortKey === key ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none';
	const arrow = (key: SortKey) => (sortKey === key ? (sortDir === 'asc' ? '▲' : '▼') : '');
</script>

<div class="page">
	<h1>Jobs</h1>
	{#if runs === null}
		<div class="muted">Loading...</div>
	{:else if !runs.length}
		<p class="muted">No jobs yet. Start a training step in a training.</p>
	{:else}
		<div class="card row wrap" data-testid="runs-filters">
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
			{#if filtersActive}<button class="btn ghost" data-testid="runs-filter-clear" onclick={clearFilters}>Clear filters</button>{/if}
		</div>

		{#if !visible.length}
			<div class="card muted">No jobs match the filters.</div>
		{:else}
			<div class="card" style="padding:0;overflow-x:auto">
				<table data-testid="runs-table">
					<thead>
						<tr>
							<th aria-sort={ariaSort('name')}><button class="sort" data-testid="runs-sort-name" onclick={() => sortBy('name')}>Name {arrow('name')}</button></th>
							<th aria-sort={ariaSort('type')}><button class="sort" data-testid="runs-sort-type" onclick={() => sortBy('type')}>Type {arrow('type')}</button></th>
							<th aria-sort={ariaSort('project')}><button class="sort" data-testid="runs-sort-project" onclick={() => sortBy('project')}>Training {arrow('project')}</button></th>
							<th aria-sort={ariaSort('status')}><button class="sort" data-testid="runs-sort-status" onclick={() => sortBy('status')}>Status {arrow('status')}</button></th>
							<th aria-sort={ariaSort('created')}><button class="sort" data-testid="runs-sort-created" onclick={() => sortBy('created')}>Started {arrow('created')}</button></th>
							<th></th>
						</tr>
					</thead>
					<tbody>
						{#each visible as r (r.id)}
							<tr data-testid="run-row" data-run-id={r.id} data-run-type={runType(r).key}>
								<td><a href="#/jobs/{r.id}">{runName(r)}</a>{#if runSubtitle(r)}<div class="muted small">{runSubtitle(r)}</div>{/if}</td>
								<td><span class="pill">{runType(r).label}</span></td>
								<td>{projectLabel(r)}</td>
								<td>
									<span class="pill {r.status}">{r.status}{#if r.status === 'running' && pct(r) !== null}{' '}{pct(r)} %{/if}</span>
									{#if r.phase && r.status === 'running'}<div class="muted small">{r.phase}</div>{/if}
								</td>
								<td class="muted">{when(r.created)}</td>
								<td class="actions">
									<button class="btn ghost icon-btn danger" title={ACTIVE.includes(r.status) ? 'Cancel the job before deleting it' : 'Delete job'}
										aria-label="Delete job {r.id}" data-testid="job-delete" disabled={ACTIVE.includes(r.status) || deleting === String(r.id)}
										onclick={() => removeRun(r)}><Icon name="trash" /></button>
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{/if}
	{/if}
</div>

<style>
	.card.row { align-items: flex-end; padding: 12px 14px; }
	.field { flex: 1 1 140px; }
	.field.search { flex: 2 1 220px; }
	.sort {
		background: none; border: 0; padding: 0; font: inherit; color: inherit; cursor: pointer;
		display: inline-flex; align-items: center; gap: 4px; text-align: left;
	}
	.sort:hover { color: var(--text); }
	.actions { white-space: nowrap; text-align: right; }
	.icon-btn { padding: 4px 6px; }
</style>
