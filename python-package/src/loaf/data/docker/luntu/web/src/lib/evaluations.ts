import type { Checkpoint, EvaluationResult, EvaluationRun, Run } from './api';
import { checkpointName, num } from './util';

// Evaluations as results that can be ranked. Only those on the same questions compare: the same data, kind and limit.
export interface Outcome { ev: EvaluationRun; name: string; score: number | null; base: number | null; difference: number | null; better: boolean | null }
export interface Group { key: string; name: string; version: string; loss: boolean; limit: number | null; parts: number; top: number; outcomes: Outcome[]; best: Outcome | null; newest: string }

export const argument = (ev: EvaluationRun, key: string) => (ev.arguments?.[key] as string | undefined) ?? '';
const limitOf = (ev: EvaluationRun) => ev.result?.dataset?.limit ?? (ev.arguments?.limit as number | null | undefined) ?? null;
const nameOf = (ev: EvaluationRun) => ev.result?.dataset?.name || argument(ev, 'dataset_name') || 'prompts';

function outcome(ev: EvaluationRun): Outcome {
	const own = argument(ev, 'checkpoint') ? checkpointName(argument(ev, 'checkpoint')) : argument(ev, 'model').split('/').pop() || 'Evaluation';
	const models = ev.result?.models ?? {};
	const main = models.checkpoint ?? models.model;
	const value = (r?: { ok: boolean; score?: number }) => (r?.ok && typeof r.score === 'number' ? r.score : null);
	const difference = ev.result?.difference ?? null;
	const loss = ev.result?.dataset?.type === 'text';
	return { ev, name: main || !models.base ? own : `Base model of ${own}`, score: value(main ?? models.base), base: main ? value(models.base) : null, difference,
		better: difference === null || difference === 0 ? null : loss ? difference < 0 : difference > 0 };
}

/** The evaluations by their questions, the newest group first; in each the best score first, after what still runs. */
export function grouped(evals: EvaluationRun[]): Group[] {
	const found = new Map<string, EvaluationRun[]>();
	const add = (key: string, ev: EvaluationRun) => found.set(key, [...(found.get(key) ?? []), ev]);
	const place = (ev: EvaluationRun) => `${nameOf(ev)}|${limitOf(ev) ?? ''}|`;
	for (const ev of evals) if (ev.result) add(`${place(ev)}${ev.result.dataset?.type ?? ''}|${ev.result.dataset?.sha256 ?? ''}`, ev);
	// A job without a result does not say which version of the data it used: it joins the group of that name.
	for (const ev of evals) if (!ev.result) add([...found.keys()].find((key) => key.startsWith(place(ev))) ?? place(ev), ev);
	const names = [...found.values()].map((own) => nameOf(own[0]));
	return [...found].map(([key, own]) => {
		// Several versions of the same data are told apart by their hash.
		const version = names.filter((n) => n === nameOf(own[0])).length > 1 ? own.find((ev) => ev.result)?.result?.dataset?.sha256 ?? '' : '';
		const loss = own.some((ev) => ev.result?.dataset?.type === 'text');
		const rank = (o: Outcome) => (o.score !== null ? 1 : o.ev.result || ['failed', 'cancelled'].includes(o.ev.status) ? 2 : 0);
		const outcomes = own.map(outcome).sort((a, b) => rank(a) - rank(b) || (a.score !== null && b.score !== null ? (loss ? a.score - b.score : b.score - a.score) : 0)
			|| (b.ev.created ?? '').localeCompare(a.ev.created ?? ''));
		const values = outcomes.flatMap((o) => [o.score, o.base]).filter((v): v is number => v !== null);
		const highest = Math.max(0, ...values);
		return { key, name: nameOf(own[0]), version, loss, limit: limitOf(own[0]), parts: own.find((ev) => ev.result)?.result?.dataset?.parts?.length ?? (own[0].arguments?.dataset_ids as string[] | undefined)?.length ?? 1, top: !loss && highest <= 1 ? 1 : highest || 1, outcomes,
			best: outcomes.find((o) => o.score !== null) ?? null, newest: own.map((ev) => ev.created ?? '').sort().at(-1) ?? '' };
	}).sort((a, b) => b.newest.localeCompare(a.newest));
}

export const signed = (v: number) => `${v > 0 ? '+' : ''}${num(v)}`;
export const verdict = (o: Outcome) => (o.difference === null ? '' : o.better === null ? 'same as base' : o.better ? 'better' : 'worse');

/** One training step of a training, with its number there. */
export interface Step { number: number; run: Run; checkpoints: Checkpoint[]; evals: EvaluationRun[] }
export interface Stage { step: Step; best: Outcome | null; gain: number | null; change: number | null; since: number | null }
export interface Comparison { group: Group; start: { name: string; score: number; result?: EvaluationResult } | null; stages: Stage[]; best: Stage[]; compared: number }

/** How the steps of a training stand against each other on each dataset: every step with its best checkpoint, in order,
 * against the model that the training started from and against the step before it on the same data. */
export function compareSteps(steps: Step[]): Comparison[] {
	const own = (step: Step, o: Outcome) => argument(o.ev, 'run_id') === String(step.run.id);
	return grouped(steps.flatMap((s) => s.evals)).map((group) => {
		// Outcomes are ranked, so the first one of a step is its best; one that scored only the base model does not count.
		const found = steps.map((step) => ({ step, best: group.outcomes.find((o) => own(step, o) && o.score !== null && o.ev.result?.models.checkpoint?.ok) ?? null }));
		const first = steps.flatMap((step) => group.outcomes.filter((o) => own(step, o) && o.ev.result?.models.base?.ok)).at(0);
		const score = first?.ev.result?.models.base?.score;
		const start = first && typeof score === 'number' ? { name: first.ev.result?.base_model?.split('/').pop() || 'Base model', score, result: first.ev.result?.models.base } : null;
		let before: { score: number; number: number } | null = null;
		const stages = found.map(({ step, best }): Stage => {
			const value = best?.score ?? null;
			const stage = { step, best, gain: value !== null && start ? value - start.score : null, change: value !== null && before ? value - before.score : null, since: value !== null ? before?.number ?? null : null };
			if (value !== null) before = { score: value, number: step.number };
			return stage;
		});
		const scored = stages.filter((s) => s.best);
		// Equal scores share the first place.
		const values = scored.map((s) => s.best!.score!);
		const highest = group.loss ? Math.min(...values) : Math.max(...values);
		const best = scored.filter((s) => s.best!.score === highest);
		return { group, start, stages, best, compared: scored.length };
	}).filter((c) => c.compared).sort((a, b) => b.compared - a.compared || b.group.newest.localeCompare(a.group.newest));
}

/** Whether a change of the main score is good; null when nothing changed. */
export const improves = (change: number, loss: boolean) => (change === 0 ? null : loss ? change < 0 : change > 0);

/** What the questions of a group are, beside their name: how many datasets, and how many rows of each. */
export const extent = (g: Group) => [g.parts > 1 ? `${g.parts} datasets` : '', g.limit ? `up to ${g.limit} rows${g.parts > 1 ? ' each' : ''}` : ''].filter(Boolean).map((t) => `${t} · `).join('');
/** The result of the checkpoint or model of an evaluation. */
export const resultOf = (ev?: EvaluationRun) => ev?.result?.models.checkpoint ?? ev?.result?.models.model;
