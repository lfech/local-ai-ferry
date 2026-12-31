<script lang="ts">
	import type { Checkpoint } from './api';
	import { can } from './app.svelte';
	import { deleteCheckpoint } from './actions';
	import { checkpointName, copyText, evalLabel, num } from './util';
	import { bestCheckpoint } from './drafts';
	import Chart from './Chart.svelte';
	import Icon from './Icon.svelte';
	import { List } from './list.svelte';
	import ListSearch from './ListSearch.svelte';
	import Pager from './Pager.svelte';
	import { Sort } from './sort.svelte';
	import SortHead from './SortHead.svelte';
	import { loadLotse, lotseState } from './lotse.svelte';

	// The checkpoints of a training or of one step with their measured values. Columns without a value are left out.
	// The values that decide stand first; the others follow on request. `from` names the training step of a checkpoint where
	// the table holds those of several: of many, only the best one of each step is listed until all are asked for.
	let { checkpoints, job = true, chart = true, from, ondeleted }: {
		checkpoints: Checkpoint[]; job?: boolean; chart?: boolean; from?: (c: Checkpoint) => string; ondeleted: () => unknown;
	} = $props();
	let copied = $state('');
	let every = $state(false); // all columns
	const MANY = 8;
	const steps = $derived.by(() => {
		const byRun = new Map<string, Checkpoint[]>();
		for (const c of checkpoints) byRun.set(String(c.run_id ?? ''), [...(byRun.get(String(c.run_id ?? '')) ?? []), c]);
		return [...byRun].map(([id, own]) => ({ id, own, name: from?.(own[0]) ?? '', best: bestCheckpoint(own)! }));
	});
	const many = $derived(steps.length > 1 && checkpoints.length > MANY);
	let all = $state(false);
	const rows = $derived(many && !all ? steps.map((s) => s.best) : checkpoints);

	// The course of the losses over the checkpoints of one step: the newest one until another is chosen.
	const loss = (own: Checkpoint[], value: (c: Checkpoint) => number | null | undefined) =>
		own.filter((c) => c.step != null && value(c) != null).map((c) => ({ step: c.step!, value: value(c)! })).sort((a, b) => a.step - b.step);
	const courses = $derived(steps.map((s) => ({ ...s, train: loss(s.own, (c) => c.train_loss), eval: loss(s.own, (c) => c.eval?.loss) })).filter((s) => s.train.length > 1 && s.eval.length > 1));
	let picked = $state('');
	const course = $derived(courses.find((s) => s.id === picked) ?? courses.at(-1));

	const keys = $derived([...new Set(checkpoints.flatMap((c) => Object.keys(c.eval ?? {})))]);
	// Lotse (rule 11): a checkpoint that a module changed after training is marked; its training-time evaluation values
	// were measured before the change.
	$effect(() => { if (checkpoints.some((c) => c.lotse?.modules?.length)) void loadLotse(); });
	const changedBy = (c: Checkpoint) => (c.lotse?.modules ?? []).map((id) => {
		const m = lotseState.manifest?.modules.find((x) => x.id === id);
		return (m ? lotseState.manifest!.slots.find((s) => s.id === m.slot)?.title ?? m.title : id).toLowerCase();
	}).join(', ');
	const before = (c: Checkpoint, label: string) => !!c.lotse?.modules?.length && keys.some((k) => evalLabel(k) === label);
	type Column = { label: string; raw: (c: Checkpoint) => string | number | null | undefined; unit?: string; more?: boolean };
	const known = $derived(([
		...(from ? [{ label: 'From', raw: from }] : []),
		{ label: 'Step', raw: (c) => c.step, more: true },
		{ label: 'Epoch', raw: (c) => c.epoch },
		{ label: 'Train loss', raw: (c) => c.train_loss },
		{ label: 'Train token acc', raw: (c) => c.token_acc, more: true },
		{ label: 'KL', raw: (c) => c.lotse_kl },
		...keys.map((k) => ({ label: evalLabel(k), raw: (c: Checkpoint) => c.eval?.[k] })),
		{ label: 'Learning rate', raw: (c) => c.lr, more: true },
		{ label: 'Grad norm', raw: (c) => c.grad_norm, more: true },
		{ label: 'Eval step', raw: (c) => c.eval_step, more: true },
		{ label: 'Eval time', raw: (c) => c.eval_runtime, unit: ' s', more: true },
		{ label: 'Eval samples/s', raw: (c) => c.eval_samples_per_second, more: true },
		{ label: 'Evaluation data', raw: (c) => c.evaluation_source, more: true }
	] as Column[]).filter((column) => checkpoints.some((c) => (column.raw(c) ?? '') !== '')));
	const columns = $derived(known.filter((column) => every || !column.more));
	const shown = (column: Column, c: Checkpoint) => {
		const value = column.raw(c);
		return value == null ? '' : typeof value === 'number' && !/step$/i.test(column.label) ? num(value) + (column.unit ?? '') : String(value);
	};
	// Unsorted, the checkpoints keep the order of the training.
	const sort = new Sort<string>('');
	const list = new List(() => sort.rows(rows, (c, key) => known.find((x) => x.label === key)?.raw(c), (c) => c.path),
		(c) => `${checkpointName(c.path)} ${from?.(c) ?? ''} ${c.best ? 'best' : ''} ${c.run_id ?? ''}`, 12);

	async function copy(path: string) {
		if (!(await copyText(path))) return;
		copied = path;
		setTimeout(() => copied === path && (copied = ''), 2000);
	}
	async function remove(c: Checkpoint) {
		if (await deleteCheckpoint(c.path, c)) await ondeleted();
	}
</script>

{#if chart && course}
	<div class="card course" data-testid="checkpoint-course">
		{#if courses.length > 1}<label class="row small muted">Training step
			<select data-testid="checkpoint-course-step" value={course.id} onchange={(e) => (picked = e.currentTarget.value)}>{#each courses as s (s.id)}<option value={s.id}>{s.name || s.id}</option>{/each}</select></label>{/if}
		<Chart title="Loss of the checkpoints" points={course.train} marks={course.eval} names={['train loss', 'eval loss']} height={150} />
	</div>
{/if}
<ListSearch {list} noun="checkpoints" />
<div class="row wrap tools">
	{#if many}
		<div class="seg" role="group" aria-label="Which checkpoints" data-testid="checkpoint-rows">
			<button type="button" class:on={!all} aria-pressed={!all} onclick={() => ((all = false), (list.wanted = 0))}>Best of each step</button>
			<button type="button" class:on={all} aria-pressed={all} onclick={() => ((all = true), (list.wanted = 0))}>All {checkpoints.length}</button>
		</div>
	{/if}
	<span class="spacer"></span>
	{#if known.some((column) => column.more)}<label class="small muted all"><input type="checkbox" bind:checked={every} data-testid="checkpoint-all-values" /> All values</label>{/if}
</div>
<div class="card flush" data-help="checkpoints.table">
	<table class="mid" data-testid="checkpoint-table">
		<thead><tr><th>Checkpoint</th>{#each columns as column (column.label)}<SortHead {sort} key={column.label} label={column.label} />{/each}<th class="keep"><span class="sr">Actions</span></th></tr></thead>
		<tbody>
			{#each list.shown as c (c.path)}
				<tr data-testid="checkpoint-row">
					<td class="nowrap">
						<span class="mono" title={c.path}>{checkpointName(c.path)}</span>
						{#if c.best}<span class="pill succeeded" title="The best evaluation of its step" data-testid="checkpoint-best">best</span>{/if}
						{#if c.lotse?.modules?.length}<span class="pill lotse" title={c.lotse.text ?? 'A Lotse module changed this checkpoint after training; its evaluation values are from before the change.'} data-testid="checkpoint-lotse">changed by Lotse: {changedBy(c)}</span>{/if}
						<button class="btn ghost icon-btn" title="Copy the path {c.path}" aria-label="Copy the path of {checkpointName(c.path)}" onclick={() => copy(c.path)}><Icon name={copied === c.path ? 'check' : 'copy'} size={14} /></button>
					</td>
					{#each columns as column (column.label)}<td class="n" class:stale={before(c, column.label)} title={before(c, column.label) ? 'before the change by Lotse' : undefined}>{#if column.label === 'From' && job && c.run_id !== undefined}<a class="nowrap" href="#/jobs/{c.run_id}" title="Open the job">{shown(column, c)}</a>{:else}{shown(column, c)}{/if}</td>{/each}
					<td class="keep"><div class="btns">
						{#if job && !from && c.run_id !== undefined}<a href="#/jobs/{c.run_id}">Job</a>{/if}
						{#if can('r.run') && !c.read_only}
							{#if c.run_id !== undefined}<a class="btn" data-testid="checkpoint-evaluate"
								href="#/evaluation?run={encodeURIComponent(String(c.run_id))}&checkpoint={encodeURIComponent(c.path)}">Evaluate</a>{/if}
							<button class="btn ghost icon-btn danger" title="Delete checkpoint" aria-label="Delete checkpoint {c.path}" data-testid="checkpoint-delete" onclick={() => remove(c)}><Icon name="trash" /></button>
						{/if}
					</div></td>
				</tr>
			{/each}
		</tbody>
	</table>
</div>
<Pager {list} noun="checkpoints" />

<style>
	.course { padding: 10px 14px; display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
	.course select { width: auto; }
	.tools:not(:has(.seg, .all)) { display: none; }
	.all { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; }
	.n { font-variant-numeric: tabular-nums; }
	.stale { color: var(--muted); }
	.stale::after { content: ' (before the change)'; font-size: 11px; }
	.pill.lotse { color: var(--accent); }
</style>
