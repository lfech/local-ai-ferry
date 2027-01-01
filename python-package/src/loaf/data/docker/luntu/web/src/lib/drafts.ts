// Training steps that are planned but not started: they stay in this browser until they are started or removed.
import type { Checkpoint, Dataset, PlanBody, Recipe } from './api';

/** `base` is a model path, `@run:ID` (the result of a step that still runs) or `@draft:KEY` (of a planned step before it);
 *  null and `datasets: null` follow the step before it until the user chooses. */
export interface Draft {
	key: number;
	recipe: string;
	base: string | null;
	datasets: string[] | null;
	overrides: Record<string, unknown>;
	val: string; // the validation dataset
	preset: string;
	lotse: NonNullable<PlanBody['lotse']>; // the Lotse modules and backend of the step; none on MS-SWIFT is a plain MS-SWIFT run
}
export const newDraft = (key: number, recipe: string): Draft =>
	({ key, recipe, base: null, datasets: null, overrides: {}, val: '', preset: '', lotse: { modules: {}, reference: null } });

const place = (project: string) => `luntu-drafts-${project}`;
export function readDrafts(project: string, recipes: Recipe[]): Draft[] {
	try {
		const saved = JSON.parse(localStorage.getItem(place(project)) ?? '[]');
		if (!Array.isArray(saved)) return [];
		return saved.filter((d) => d && typeof d.key === 'number' && recipes.some((r) => r.id === d.recipe))
			.map((d) => ({ ...newDraft(d.key, d.recipe), ...d }));
	} catch {
		return []; // private mode, or an entry of another version
	}
}
export function writeDrafts(project: string, drafts: Draft[]) {
	try {
		if (drafts.length) localStorage.setItem(place(project), JSON.stringify(drafts));
		else localStorage.removeItem(place(project));
	} catch { /* private mode: the steps then last until the page is left */ }
}

// MS-SWIFT reads every chosen dataset with the recipe's command, so only matching formats can be added.
const FORMATS: Record<string, string[]> = { sft: ['messages', 'query-response'], pt: ['text', 'text-label', 'messages'], rlhf: ['preference'] };
const FORMAT_NAMES: Record<string, string> = {
	messages: 'conversations (messages)', 'query-response': 'questions and answers (query and response)', text: 'plain text (text)',
	preference: 'preference pairs (messages and rejected_response)', kto: 'answers marked good or bad (label)'
};
export const formatsOf = (recipe: Recipe) => recipe.formats ?? FORMATS[recipe.command] ?? [];
export const formatText = (recipe: Recipe) => formatsOf(recipe).filter((f) => f !== 'text-label').map((f) => FORMAT_NAMES[f] ?? f).join(' or ');
export const fits = (recipe: Recipe, d: Dataset) => !d.format || formatsOf(recipe).includes(d.format);
export const usable = (recipe: Recipe, d: Dataset) =>
	!d.importable && !d.missing && d.status !== 'invalid' && d.status !== 'missing' && fits(recipe, d);

/** The checkpoint to go on with: the one that Lotse changed after training (it is the step's result), else the best
 *  evaluation when there is one, else the newest. */
export function bestCheckpoint<T extends Pick<Checkpoint, 'best' | 'step'> & Partial<Pick<Checkpoint, 'lotse'>>>(checkpoints: T[]): T | undefined {
	return checkpoints.find((c) => c.lotse?.modules?.length) ?? checkpoints.find((c) => c.best) ?? [...checkpoints].sort((a, b) => (a.step ?? 0) - (b.step ?? 0)).at(-1);
}
