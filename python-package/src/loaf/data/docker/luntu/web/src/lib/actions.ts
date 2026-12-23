// Confirmed changes of research jobs and checkpoints: one text per action, wherever its button is. An error stays in the
// dialog; each function resolves true when the change was made.
import { ACTIVE, api, type Foreign, type Run } from './api';
import { can } from './app.svelte';
import { confirmAction } from './command.svelte';
import { checkpointName, isTraining, onBehalf, runDetail, runTitle } from './util';

type Item = Pick<Run, 'id' | 'type' | 'title' | 'recipe' | 'kind' | 'status' | 'progress'> & Partial<Run>;
const named = (run: Item) => [runTitle(run), runDetail(run as Run)].filter(Boolean).join(', ');

/** Cancelling needs the permission that starts this kind of job. */
export const mayCancel = (run: Pick<Run, 'type' | 'status' | 'read_only'>) =>
	!run.read_only && ACTIVE.includes(run.status) && can(run.type === 'export' ? 'r.publish' : run.type === 'download' ? 'm.download' : 'r.run');

export function cancelRun(run: Item): Promise<boolean> {
	const started = run.status === 'running' && run.progress != null;
	const lost = run.status === 'waiting' || run.status === 'queued'
		? 'It has not started yet.'
		: isTraining(run)
			? `${started ? `It is at ${Math.round(run.progress! * 100)} %. ` : ''}Checkpoints that it has saved stay; the progress after the last one is lost.`
			: `${started ? `It is at ${Math.round(run.progress! * 100)} %. ` : ''}Its unfinished result is discarded.`;
	return confirmAction({
		title: `Cancel ${runTitle(run)}?`, text: `${named(run)} (${run.id}). ${lost}${isTraining(run) ? ' Steps that wait for its result are cancelled too.' : ''}${onBehalf(run)}`,
		verb: 'Cancel job', keep: run.status === 'running' ? 'Keep running' : 'Keep it', danger: true, run: () => api.cancel(run.id)
	});
}

export const deleteRun = (run: Item) => confirmAction({
	title: `Delete ${runTitle(run)}?`,
	text: `${named(run)} (${run.id}) leaves every list.${isTraining(run) ? ' Its checkpoint files stay on disk, but Luntu no longer shows them.' : run.type === 'evaluate' ? ' Its scores are removed.' : ' What it produced stays.'}${onBehalf(run)}`,
	verb: 'Delete', danger: true, run: () => api.deleteRun(run.id)
});

export const deleteCheckpoint = (path: string, of: Foreign = {}) => confirmAction({
	title: `Delete ${checkpointName(path)}?`,
	text: `The folder ${path} is deleted and cannot be restored. Models exported from it stay.${onBehalf(of)}`,
	verb: 'Delete', danger: true, run: () => api.deleteCheckpoint(path)
});

/** A step that was withdrawn while it waited: it has no model yet, only the step whose result it was to take. */
export const neverStarted = (run: Partial<Run>) =>
	isTraining(run as Run) && ['failed', 'cancelled'].includes(run.status ?? '') && !!run.after && !run.result && run.model === '@result';

/** The step to wait for: the earlier one while it can still give a result, else the newest one that repeats or resumes it. */
async function stepToWaitFor(run: Item): Promise<Run['id']> {
	const old = run.after!.run;
	const good = (r: Run) => ACTIVE.includes(r.status) || r.status === 'succeeded';
	const runs = await api.runs();
	const made = (r: Run) => r.created ?? '';
	const earlier = runs.find((r) => String(r.id) === String(old));
	if (earlier && good(earlier)) return earlier.id;
	const newest = (list: Run[]) => list.filter((r) => good(r) && isTraining(r)).sort((a, b) => made(b).localeCompare(made(a)))[0];
	// A repetition can have been repeated or resumed itself: follow the origins from the earlier step on.
	const line = new Set([String(old)]);
	for (let size = 0; size !== line.size;) {
		size = line.size;
		for (const r of runs) if ((r.origin?.kind === 'repeat' || r.origin?.kind === 'resume') && line.has(String(r.origin.run))) line.add(String(r.id));
	}
	const next = newest(runs.filter((r) => line.has(String(r.id))))
		// Runs repeated by an earlier Luntu name no origin: take the same step of the same training.
		?? (earlier && newest(runs.filter((r) => !r.origin && String(r.project) === String(earlier.project) && r.recipe === earlier.recipe
			&& r.model === earlier.model && made(r) > made(earlier))));
	if (next) return next.id;
	throw new Error(`The step ${old} that this one waits for ${earlier ? 'did not succeed. Train that step again first' : 'is gone. Plan this step again'}; then this one can follow it.`);
}

/** Repeating a training trains again from the start, which can take hours: that is asked first. */
export async function repeatRun(run: Item): Promise<Run | null> {
	if (!isTraining(run)) return api.repeat(run.id);
	let next: Run | null = null;
	if (neverStarted(run)) {
		await confirmAction({
			title: 'Queue this step again?', text: `${named(run)} (${run.id}) never started. It waits again for the result of the step before it, or of the newest repetition of that step.${onBehalf(run)}`,
			verb: 'Queue again', danger: false, run: async () => (next = await api.repeat(run.id, await stepToWaitFor(run)))
		});
		return next;
	}
	await confirmAction({
		title: 'Train again?',
		text: `${named(run)} trains again from its start as a new job, with the same model, datasets and settings. The checkpoints of ${run.id} stay.${onBehalf(run)}`,
		verb: 'Train again', danger: false, run: async () => (next = await api.repeat(run.id))
	});
	return next;
}

export async function resumeRun(run: Item): Promise<Run | null> {
	let next: Run | null = null;
	await confirmAction({
		title: 'Resume training?',
		text: `A new job continues ${named(run)} from its newest checkpoint that holds the optimizer state, with the same settings and datasets.${onBehalf(run)}`,
		verb: 'Resume', danger: false, run: async () => (next = await api.resume(run.id))
	});
	return next;
}

export const deleteTraining = (id: string, name: string, of: Foreign = {}) => confirmAction({
	title: `Delete training ${name}?`,
	text: `Its page and steps are removed. The jobs, checkpoints, datasets and exports that it made stay.${onBehalf(of)}`,
	verb: 'Delete', danger: true, run: () => api.deleteProject(id)
});
