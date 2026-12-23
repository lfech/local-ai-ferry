// Small helpers: formatting and a minimal YAML subset for MS-SWIFT's flat argument files.
import type { Metric, Run, Foreign } from './api';

const METHODS: Record<string, string> = { lora: 'LoRA', qlora: 'QLoRA', full: 'full parameters' };
const trainingTitle = (kind: string, run: Pick<Run, 'recipe'>) => {
	const method = METHODS[run.recipe?.split('-').pop() ?? ''];
	return method ? `${kind} (${method})` : kind;
};
/** Training steps have a loss, checkpoints and settings; every other run is a job of its own kind. */
export const isTraining = (run: Pick<Run, 'type'>) =>
	!['download', 'prepare', 'generate', 'export', 'evaluate', 'promote'].includes(run.type ?? '');

// Run title by type, a training with its method; model and dataset names stay below the clickable name.
export function runTitle(run: Pick<Run, 'type' | 'title' | 'recipe' | 'kind'>): string {
	switch (run.type) {
		case 'export':
			return 'Export model to ollama';
		case 'prepare':
			return 'Prepare dataset';
		case 'generate':
			return 'Generate messages';
		case 'download':
			return run.kind === 'dataset' ? 'Download dataset' : 'Download model';
		case 'pt':
			return trainingTitle('Continued pre-training', run);
		case 'sft':
			return trainingTitle('Fine-tuning', run);
		case 'evaluate':
			return 'Evaluate checkpoint';
		case 'promote':
			return 'Create research model';
		default:
			return run.title ?? run.recipe ?? run.type ?? 'Run';
	}
}

// The model and dataset names shown below the clickable run title.
export function runDetail(run: Run): string {
	if (run.type === 'export') return run.name ?? run.checkpoint ?? '';
	if (run.type === 'prepare') return run.repository ?? run.datasets?.[0]?.name ?? '';
	if (run.type === 'generate') return [run.repository ?? run.datasets?.[0]?.name, run.model?.split('/').pop()].filter(Boolean).join(' → ');
	if (run.type === 'download') return run.repository ?? '';
	if (run.type === 'evaluate') return (run.model?.split('/').pop() ?? '') + (run.datasets?.length ? ` · ${run.datasets.map((d) => d.name).join(', ')}` : '');
	if (run.type === 'promote') return run.name ?? '';
	const model = run.model === '@result' ? 'result of the step before' : run.model?.split('/').pop() ?? '';
	const datasets = (run.datasets ?? []).map((d) => d.name).filter(Boolean).join(', ');
	return [model, datasets].filter(Boolean).join(' · ');
}

/** Whether an item can be used in the research of the account that `of` belongs to: its own ones and the shared ones. */
export const usableFor = (item: Foreign & { readonly?: boolean; importable?: boolean }, of?: Foreign | null) =>
	!!item.readonly || !!item.importable || (item.owner?.id ?? '') === (of?.owner?.id ?? '');

/** The sentence of a confirmation that changes the research of another account. */
export const onBehalf = (item: Foreign) => (item.owner ? ` You do this for ${item.owner.name}, whose research it is.` : '');

/** The name of a training in a selection, with its owner when it is not the own one. */
export const withOwner = (item: Foreign & { name: string }) => (item.owner ? `${item.name} (${item.owner.name})` : item.name);

/** What a waiting step waits for. `step` is the number of the earlier step where the steps are numbered; a text about a
 *  temporary problem stays as the server wrote it. */
export function waitingText(run: Run, step?: number): string {
	if (!run.waiting) return 'Starts when the step before it succeeds.';
	return step && run.after && run.waiting === `Starts when step ${run.after.run} succeeds.` ? `Starts when step ${step} succeeds.` : run.waiting;
}

/** A checkpoint by its folder name; the full path belongs into the tooltip. */
export const checkpointName = (path: string) => path.split('/').filter(Boolean).pop() ?? path;

/** Whether every word of the query occurs in the text. */
export const matches = (query: string, text: string) => {
	const low = text.toLowerCase();
	return query.trim().toLowerCase().split(/\s+/).every((word) => low.includes(word));
};

/** The query of a page behind the hash router: #/evaluation?run=ID. */
export const hashQuery = () => new URLSearchParams(location.hash.split('?')[1] ?? '');

/** Copies text; false when the browser offers no clipboard (plain HTTP on another host). */
export async function copyText(text: string): Promise<boolean> {
	try {
		await navigator.clipboard.writeText(text);
		return true;
	} catch {
		return false;
	}
}

/** Copies text that is still on its way. Call it directly in the handler of the click or submit: Firefox and Safari allow
 *  writing to the clipboard only then. False when the browser refuses; a failure of `text` itself is thrown. */
export async function copyLater(text: Promise<string>): Promise<boolean> {
	try {
		const blob = text.then((t) => new Blob([t], { type: 'text/plain' }));
		blob.catch(() => {}); // reported by the await below
		await navigator.clipboard.write([new ClipboardItem({ 'text/plain': blob })]);
		return true;
	} catch {
		return copyText(await text);
	}
}

export function progressPercent(text: string | null | undefined): number | null {
	if (!text) return null;
	const direct = /^\s*(\d+)\s*%/.exec(text);
	if (direct) return Math.min(100, Number(direct[1]));
	const steps = /(\d+)\D+(\d+)/.exec(text);
	if (!steps || !+steps[2]) return null;
	return Math.min(100, Math.round((+steps[1] / +steps[2]) * 100));
}

export function etaText(seconds: number | null | undefined): string {
	if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return '';
	if (seconds < 1) return '<1s';
	const total = Math.round(seconds);
	if (total < 60) return `${total}s`;
	const minutes = Math.floor(total / 60);
	if (minutes < 60) return `${minutes}m ${String(total % 60).padStart(2, '0')}s`;
	return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, '0')}m`;
}

export function bytes(n: number | undefined): string {
	if (n === undefined) return '';
	const u = ['B', 'KB', 'MB', 'GB', 'TB'];
	let i = 0;
	while (n >= 1024 && i < u.length - 1) {
		n /= 1024;
		i++;
	}
	return `${n < 10 && i ? n.toFixed(1) : Math.round(n)} ${u[i]}`;
}

export const num = (v: number | null | undefined, digits = 3) =>
	v === undefined || v === null ? '' : Number(v.toPrecision(digits)).toString();

export function when(iso: string | undefined): string {
	if (!iso) return '';
	const d = new Date(iso);
	return isNaN(+d) ? iso : d.toLocaleString();
}

/** Adds a metric of the event stream. MS-SWIFT logs a step more than once (training, then evaluation, then the final
 *  summary): those are merged. */
export function addMetric(metrics: Metric[], m: Metric) {
	const i = metrics.findIndex((x) => x.step === m.step);
	if (i >= 0) metrics[i] = { ...metrics[i], ...m, eval: { ...metrics[i].eval, ...m.eval } };
	else metrics.push(m);
}

/** Parses JSON when possible and returns the raw text otherwise (event payloads). */
export function payload(data: string): unknown {
	try {
		return JSON.parse(data);
	} catch {
		return data;
	}
}

const LABELS: Record<string, string> = {
	num_train_epochs: 'Epochs',
	learning_rate: 'Learning rate',
	max_length: 'Max length',
	lora_rank: 'LoRA rank',
	lora_alpha: 'LoRA alpha',
	global_batch_size: 'Global batch',
	per_device_train_batch_size: 'Batch per GPU',
	gradient_accumulation_steps: 'Accumulation',
	max_steps: 'Max steps',
	seed: 'Seed'
};
export const label = (name: string) =>
	LABELS[name] ?? name.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());

// ---- YAML subset: `key: scalar`, `key: [a, b]`, block lists, comments ----

function scalarOut(v: unknown): string {
	if (v === null || v === undefined) return 'null';
	// YAML 1.1 reads 1e-5 as text: an exponent needs a dot before it.
	if (typeof v === 'number') return String(v).replace(/^(-?\d+)e/, '$1.0e');
	if (typeof v === 'boolean') return String(v);
	if (typeof v === 'object') return JSON.stringify(v); // lists too: parseYaml reads them as JSON
	const s = String(v);
	return /^[\w./+@-]+$/.test(s) && !/^(true|false|null|~|[-+]?[\d.]+(e[-+]?\d+)?)$/i.test(s)
		? s
		: JSON.stringify(s);
}

export function toYaml(args: Record<string, unknown>): string {
	return Object.entries(args)
		.map(([k, v]) => `${k}: ${scalarOut(v)}`)
		.join('\n') + '\n';
}

function scalarIn(raw: string): unknown {
	const s = raw.trim();
	if (s === '' || s === 'null' || s === '~') return null;
	if (s === 'true') return true;
	if (s === 'false') return false;
	if (/^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i.test(s)) return Number(s);
	if (s.startsWith('"')) return JSON.parse(s);
	if (s.startsWith("'") && s.endsWith("'") && s.length > 1) return s.slice(1, -1).replace(/''/g, "'");
	if (s.startsWith('[') || s.startsWith('{')) {
		try { return JSON.parse(s); } catch { return JSON.parse(s.replace(/'/g, '"')); }
	}
	return s;
}

function stripComment(line: string): string {
	let q = '';
	for (let i = 0; i < line.length; i++) {
		const c = line[i];
		if (q) {
			if (c === q) q = '';
		} else if (c === '"' || c === "'") q = c;
		else if (c === '#' && (i === 0 || /\s/.test(line[i - 1]))) return line.slice(0, i);
	}
	return line;
}

/** Returns the mapping or a list of error messages with line numbers. */
export function parseYaml(text: string): { value: Record<string, unknown>; errors: string[] } {
	const value: Record<string, unknown> = {};
	const errors: string[] = [];
	let list: unknown[] | null = null;
	text.split('\n').forEach((raw, i) => {
		const line = stripComment(raw).replace(/\s+$/, '');
		if (!line.trim()) return;
		try {
			const item = /^\s+-\s+(.*)$/.exec(line) ?? /^-\s+(.*)$/.exec(line);
			if (item && list) {
				list.push(scalarIn(item[1]));
				return;
			}
			const m = /^([A-Za-z_][\w.-]*):(?:\s+(.*))?$/.exec(line);
			if (!m) throw new Error('expected "key: value"');
			if (m[2] === undefined || m[2].trim() === '') {
				list = [];
				value[m[1]] = list;
			} else {
				list = null;
				value[m[1]] = scalarIn(m[2]);
			}
		} catch (e) {
			errors.push(`line ${i + 1}: ${e instanceof Error ? e.message : e}`);
		}
	});
	// An empty "key:" with no list items is null, as in YAML.
	for (const k of Object.keys(value))
		if (Array.isArray(value[k]) && (value[k] as unknown[]).length === 0) value[k] = null;
	return { value, errors };
}

export const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

const SOURCES: Record<string, string> = {
	upload: 'upload',
	import: 'imported',
	downloads: 'downloaded',
	prepare: 'prepared',
	generate: 'generated',
	sources: 'dataset sources'
};
export const sourceLabel = (source: string | undefined) => (source ? (SOURCES[source] ?? source) : '');

/** Name of an evaluation value: `loss` is the validation loss, `token_acc` its token accuracy; every other key is an EvalScope score. */
export const evalLabel = (key: string) =>
	key === 'loss' ? 'eval loss' : key === 'token_acc' ? 'eval token acc' : `${key} score`;
