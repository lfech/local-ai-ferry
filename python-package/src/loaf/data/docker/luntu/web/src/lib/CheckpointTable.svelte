<script lang="ts">
	import type { Checkpoint } from './api';
	import { can } from './app.svelte';
	import { deleteCheckpoint } from './actions';
	import { checkpointName, copyText, evalLabel, num } from './util';
	import Icon from './Icon.svelte';

	// The checkpoints of a training or of one step with their measured values. Columns without a value are left out.
	let { checkpoints, job = true, ondeleted }: { checkpoints: Checkpoint[]; job?: boolean; ondeleted: () => unknown } = $props();
	let copied = $state('');

	const keys = $derived([...new Set(checkpoints.flatMap((c) => Object.keys(c.eval ?? {})))]);
	const columns = $derived([
		{ label: 'Step', value: (c: Checkpoint) => String(c.step ?? '') },
		{ label: 'Epoch', value: (c: Checkpoint) => num(c.epoch) },
		{ label: 'Train loss', value: (c: Checkpoint) => num(c.train_loss) },
		{ label: 'Train token acc', value: (c: Checkpoint) => num(c.token_acc) },
		...keys.map((k) => ({ label: evalLabel(k), value: (c: Checkpoint) => num(c.eval?.[k]) })),
		{ label: 'Learning rate', value: (c: Checkpoint) => num(c.lr) },
		{ label: 'Grad norm', value: (c: Checkpoint) => num(c.grad_norm) },
		{ label: 'Eval step', value: (c: Checkpoint) => String(c.eval_step ?? '') },
		{ label: 'Eval time', value: (c: Checkpoint) => (c.eval_runtime != null ? `${num(c.eval_runtime)} s` : '') },
		{ label: 'Eval samples/s', value: (c: Checkpoint) => num(c.eval_samples_per_second) },
		{ label: 'Evaluation data', value: (c: Checkpoint) => c.evaluation_source ?? '' }
	].filter((column) => checkpoints.some((c) => column.value(c) !== '')));

	async function copy(path: string) {
		if (!(await copyText(path))) return;
		copied = path;
		setTimeout(() => copied === path && (copied = ''), 2000);
	}
	async function remove(c: Checkpoint) {
		if (await deleteCheckpoint(c.path, c)) await ondeleted();
	}
</script>

<div class="card flush">
	<table class="mid" data-testid="checkpoint-table">
		<thead><tr><th>Checkpoint</th>{#each columns as column (column.label)}<th>{column.label}</th>{/each}<th class="keep"><span class="sr">Actions</span></th></tr></thead>
		<tbody>
			{#each checkpoints as c (c.path)}
				<tr data-testid="checkpoint-row">
					<td class="nowrap">
						<span class="mono" title={c.path}>{checkpointName(c.path)}</span>
						{#if c.best}<span class="pill succeeded" title="The best evaluation of its step" data-testid="checkpoint-best">best</span>{/if}
						<button class="btn ghost icon-btn" title="Copy the path {c.path}" aria-label="Copy the path of {checkpointName(c.path)}" onclick={() => copy(c.path)}><Icon name={copied === c.path ? 'check' : 'copy'} size={14} /></button>
					</td>
					{#each columns as column (column.label)}<td>{column.value(c)}</td>{/each}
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
