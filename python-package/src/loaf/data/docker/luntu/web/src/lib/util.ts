// Small helpers: formatting and a minimal YAML subset for MS-SWIFT's flat argument files.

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
	if (typeof v === 'boolean' || typeof v === 'number') return String(v);
	if (Array.isArray(v)) return '[' + v.map(scalarOut).join(', ') + ']';
	if (typeof v === 'object') return JSON.stringify(v);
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
	if (s.startsWith('[') || s.startsWith('{')) return JSON.parse(s.replace(/'/g, '"'));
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
	samples: 'samples',
	downloads: 'downloaded',
	data: 'host folder'
};
export const sourceLabel = (source: string | undefined) => (source ? (SOURCES[source] ?? source) : '');

/** Name of an evaluation value: `loss` is the validation loss; every other key is an EvalScope score (main score, higher is better). */
export const evalLabel = (key: string) => (key === 'loss' ? 'eval loss' : `${key} score`);
