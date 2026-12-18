// Typed client for Luntu's JSON API (docs/proposals/llm-research/luntu.md, "Implementation contract for M0", 8.4).
// Only same-origin relative requests: "api/..." resolves against the page, which the hash router keeps at its root.

export type Id = string | number;
export type Stage = 'data' | 'train' | 'evaluate' | 'release';
export type RunStatus = 'queued' | 'running' | 'retrying' | 'succeeded' | 'failed' | 'cancelled';
export const STAGES: Stage[] = ['data', 'train', 'evaluate', 'release'];
export const ACTIVE: RunStatus[] = ['queued', 'running', 'retrying'];

export interface Autobatch {
	nproc: number;
	per_device_batch: number;
	grad_accum: number;
	global_batch?: number;
	reason?: string;
	estimate_mib?: number;
}
export interface Metric {
	step: number;
	epoch?: number;
	loss?: number;
	lr?: number;
	eval?: Record<string, number>;
}
export interface Checkpoint {
	path: string;
	run_id?: Id;
	step?: number;
	train_loss?: number;
	eval?: Record<string, number> | null;
}
export interface Run {
	id: Id;
	project?: Id;
	type?: string; // 'pt' | 'sft' | 'download'
	recipe?: string;
	title?: string;
	model?: string;
	dataset?: string;
	status: RunStatus;
	progress?: number; // 0..1
	last_loss?: number;
	attempts?: number;
	autobatch?: Autobatch;
	checkpoints?: Checkpoint[];
	created?: string;
	repository?: string; // download runs
	kind?: string;
}
export interface Dataset {
	id: Id;
	name: string;
	project?: Id | null;
	rows?: number;
	format?: string;
	readonly?: boolean;
	source?: string;
}
export interface DatasetDetail extends Dataset {
	sample?: unknown[];
	errors?: string[];
}
export interface Upload {
	id: Id;
	rows: number;
	format: string;
	errors: string[];
	sample: unknown[];
}
export interface Project {
	id: Id;
	name: string;
	description?: string;
	stage: Stage;
	next?: string;
	datasets: Dataset[];
	runs: Run[];
}
export interface ModelInfo {
	name: string;
	path: string;
	model_type?: string;
	size_bytes?: number;
	readable: boolean;
	error?: string | null;
}
export interface Models {
	models: ModelInfo[];
	checkpoints: Checkpoint[];
}
export interface Recipe {
	id: string;
	command: 'pt' | 'sft';
	title: string;
	description?: string;
	essentials: (string | { name: string; label?: string })[];
	defaults: Record<string, unknown>;
}
export interface SchemaField {
	name: string;
	type?: string;
	default?: unknown;
	choices?: unknown[] | null;
	help?: string;
}
export interface Schema {
	swift_version?: string;
	groups: { name: string; fields: SchemaField[] }[];
	refused: string[];
}
export interface PlanBody {
	project: Id;
	recipe: string;
	model: string;
	dataset: Id;
	overrides: Record<string, unknown>;
}
export interface Plan {
	arguments: Record<string, unknown>;
	yaml: string;
	autobatch?: Autobatch;
	errors: string[];
}
export interface Gpus {
	mode: 'gpu' | 'cpu';
	gpus: { index: number; name: string; total_mib: number; free_mib: number }[];
	running: number;
	queued: number;
}

export class ApiError extends Error {
	status: number;
	constructor(message: string, status: number) {
		super(message);
		this.status = status;
	}
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
	const init: RequestInit = { method, headers: { Accept: 'application/json' } };
	if (body instanceof FormData) init.body = body;
	else if (body !== undefined) {
		init.body = JSON.stringify(body);
		(init.headers as Record<string, string>)['Content-Type'] = 'application/json';
	}
	let res: Response;
	try {
		res = await fetch('api/' + path, init);
	} catch {
		throw new ApiError('Luntu is not reachable.', 0);
	}
	let data: any = null;
	try {
		data = await res.json();
	} catch {
		/* empty or non-JSON body */
	}
	if (!res.ok) throw new ApiError(data?.error ?? `Request failed (${res.status})`, res.status);
	return data as T;
}

const get = <T>(p: string) => call<T>('GET', p);
const post = <T>(p: string, b?: unknown) => call<T>('POST', p, b);
const q = (id: Id) => encodeURIComponent(String(id));

export const api = {
	me: () => get<{ account: string }>('me'),
	settings: () => get<{ online: boolean }>('settings'),
	gpus: () => get<Gpus>('gpus'),
	projects: () => get<Project[]>('projects'),
	project: (id: Id) => get<Project>(`projects/${q(id)}`),
	createProject: (name: string, description: string) =>
		post<Project>('projects', { name, description }),
	deleteProject: (id: Id) => call<unknown>('DELETE', `projects/${q(id)}`),
	models: () => get<Models>('models'),
	datasets: () => get<Dataset[]>('datasets'),
	dataset: (id: Id) => get<DatasetDetail>(`datasets/${q(id)}`),
	upload: (name: string, project: Id, file: File) => {
		const f = new FormData();
		f.append('name', name);
		f.append('project', String(project));
		f.append('file', file);
		return post<Upload>('datasets', f);
	},
	recipes: () => get<Recipe[]>('recipes'),
	schema: (command: string) => get<Schema>(`schema/${q(command)}`),
	plan: (b: PlanBody) => post<Plan>('runs/plan', b),
	start: (b: PlanBody) => post<Run>('runs', b),
	runs: (project?: Id) => get<Run[]>('runs' + (project === undefined ? '' : `?project=${q(project)}`)),
	run: (id: Id) => get<Run>(`runs/${q(id)}`),
	cancel: (id: Id) => post<unknown>(`runs/${q(id)}/cancel`),
	exportCommand: (id: Id) => get<{ command: string }>(`runs/${q(id)}/export`),
	download: (kind: 'model' | 'dataset', repository: string, revision?: string) =>
		post<{ id?: Id }>('downloads', { kind, repository, ...(revision ? { revision } : {}) }),
	eventsUrl: (id: Id) => `api/runs/${q(id)}/events`
};
