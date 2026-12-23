<script lang="ts">
	import type { Checkpoint } from './api';
	import { can } from './app.svelte';
	import { deleteCheckpoint } from './actions';
	import { checkpointName, copyText, evalLabel, num } from './util';
	import Icon from './Icon.svelte';
	import { List } from './list.svelte';
	import ListSearch from './ListSearch.svelte';
	import Pager from './Pager.svelte';
	import { Sort } from './sort.svelte';
	import SortHead from './SortHead.svelte';

	// The checkpoints of a training or of one step with their measured values. Columns without a value are left out.
	// `from` names the training step of a checkpoint where the table holds those of several.
	let { checkpoints, job = true, from, ondeleted }: { checkpoints: Checkpoint[]; job?: boolean; from?: (c: Checkpoint) => string; ondeleted: () => unknown } = $props();
	let copied = $state('');

	const keys = $derived([...new Set(checkpoints.flatMap((c) => Object.keys(c.eval ?? {})))]);
	type Column = { label: string; raw: (c: Checkpoint) => string | number | null | undefined; unit?: string };
	const columns = $derived(([
		...(from ? [{ label: 'From', raw: from }] : []),
		{ label: 'Step', raw: (c) => c.step },
		{ label: 'Epoch', raw: (c) => c.epoch },
		{ label: 'Train loss', raw: (c) => c.train_loss },
		{ label: 'Train token acc', raw: (c) => c.token_acc },
		...keys.map((k) => ({ label: evalLabel(k), raw: (c: Checkpoint) => c.eval?.[k] })),
		{ label: 'Learning rate', raw: (c) => c.lr },
		{ label: 'Grad norm', raw: (c) => c.grad_norm },
		{ label: 'Eval step', raw: (c) => c.eval_step },
		{ label: 'Eval time', raw: (c) => c.eval_runtime, unit: ' s' },
		{ label: 'Eval samples/s', raw: (c) => c.eval_samples_per_second },
		{ label: 'Evaluation data', raw: (c) => c.evaluation_source }
	] as Column[]).filter((column) => checkpoints.some((c) => (column.raw(c) ?? '') !== '')));
	const shown = (column: Column, c: Checkpoint) => {
		const value = column.raw(c);
		return value == null ? '' : typeof value === 'number' && !/step$/i.test(column.label) ? num(value) + (column.unit ?? '') : String(value);
	};
	// Unsorted, the checkpoints keep the order of the training.
	const sort = new Sort<string>('');
	const list = new List(() => sort.rows(checkpoints, (c, key) => columns.find((x) => x.label === key)?.raw(c), (c) => c.path),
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

<ListSearch {list} noun="checkpoints" />
<div class="card flush" data-help="checkpoints.table">
	<table class="mid" data-testid="checkpoint-table">
		<thead><tr><th>Checkpoint</th>{#each columns as column (column.label)}<SortHead {sort} key={column.label} label={column.label} />{/each}<th class="keep"><span class="sr">Actions</span></th></tr></thead>
		<tbody>
			{#each list.shown as c (c.path)}
				<tr data-testid="checkpoint-row">
					<td class="nowrap">
						<span class="mono" title={c.path}>{checkpointName(c.path)}</span>
						{#if c.best}<span class="pill succeeded" title="The best evaluation of its step" data-testid="checkpoint-best">best</span>{/if}
						<button class="btn ghost icon-btn" title="Copy the path {c.path}" aria-label="Copy the path of {checkpointName(c.path)}" onclick={() => copy(c.path)}><Icon name={copied === c.path ? 'check' : 'copy'} size={14} /></button>
					</td>
					{#each columns as column (column.label)}<td>{shown(column, c)}</td>{/each}
					<td class="keep"><div class="btns">
						{#if job && c.run_id !== undefined}<a href="#/jobs/{c.run_id}">Job</a>{/if}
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
