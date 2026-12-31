// Typed client for Luntu's JSON API (docs/research.md).
// Only same-origin relative requests: "api/..." resolves against the page, which the hash router keeps at its root.

export type Id = string | number;
export type Stage = 'data' | 'train' | 'evaluate' | 'release';
// 'missing': the run's folder is gone (the backend never fails on it).
export type RunStatus = 'waiting' | 'queued' | 'running' | 'retrying' | 'succeeded' | 'failed' | 'cancelled' | 'missing';
export const STAGES: Stage[] = ['data', 'train', 'evaluate', 'release'];
export const ACTIVE: RunStatus[] = ['waiting', 'queued', 'running', 'retrying'];

export interface Autobatch {
	nproc: number;
	per_device_batch: number;
	grad_accum: number;
	gpus?: number[];
	global_batch?: number;
	reason?: string;
	estimate_mib?: number;
	fits?: boolean;
	min_global?: number;
}
export interface Metric {
	step: number;
	max_steps?: number;
	progress?: number;
	epoch?: number;
	loss?: number;
	lr?: number;
	grad_norm?: number;
	token_acc?: number; // 0..1
	speed?: number; // iterations per second, averaged since the start
	memory_gib?: number; // memory that PyTorch reserved so far
	eval?: Record<string, number>;
	lotse_kl?: number; // Lotse: measured KL to the start model on the reference text
	lotse_predicted_kl?: number; // Lotse: the KL that the statistics predict
	[lotse: `lotse_${string}`]: number | undefined; // every other lotse_* value of the training log
}
export interface Checkpoint extends Foreign {
	path: string;
	run_id?: Id;
	project?: Id | null; // the training that made it
	step?: number;
	train_loss?: number | null;
	epoch?: number | null;
	lr?: number | null;
	grad_norm?: number | null;
	token_acc?: number | null; // training token accuracy at the checkpoint
	eval?: Record<string, number> | null; // the last evaluation: eval_* and EvalScope test_* values without the prefix; {} when none
	eval_step?: number | null;
	eval_runtime?: number | null; // seconds of the newest evaluation
	eval_samples_per_second?: number | null;
	eval_steps_per_second?: number | null;
	evaluation_source?: string | null; // holdout share or validation dataset used
	best?: boolean; // the best evaluation of its run
	resumable?: boolean; // holds the optimizer state
	lotse?: { modules: string[]; text?: string } | null; // a Lotse module changed or wrote it after training (its lotse.json)
	lotse_kl?: number | null; // Lotse's measured KL to the start model on the reference text, at this checkpoint
}
/** The Lotse block of a step, preset or job: modules with their non-default settings, the reference text's dataset id,
 *  the training backend (missing: MS-SWIFT) and the choices of phases other than the loop (only those not the first). */
export interface LotseBlock {
	modules: Record<string, Record<string, unknown>>;
	reference: string | null;
	backend?: string;
	phases?: Record<string, string>;
}
/** What a run recorded about its Lotse block (run manifest, LTS-4); a run records its backend always by name. */
export interface RunLotse extends LotseBlock {
	version?: string; // the Lotse release that ran it
	backend_version?: string; // the version of the backend that ran it
	reference_name?: string | null;
	reference_sha256?: string | null;
	statistics?: 'cache' | 'measured' | null;
}
/** A step that starts after an earlier one, or that continues a stopped one. */
export interface Origin { kind: 'after' | 'resume' | 'repeat'; run: Id; checkpoint?: string; step?: number }
export interface Best { checkpoint?: string; step?: number | null; metric?: string; metric_label?: string; value?: number | null }
export interface Run extends Foreign {
	id: Id;
	project?: Id;
	type?: string; // 'pt' | 'sft' | 'download' | 'prepare' | 'export'
	recipe?: string;
	title?: string;
	model?: string;
	name?: string; // export runs: the chat model name
	checkpoint?: string; // export runs: the checkpoint folder relative to ui/
	datasets?: { id: Id; name: string }[] | null;
	status: RunStatus;
	progress?: number | null; // 0..1
	eta?: number | null; // seconds left of a running training
	failed?: number | null; // prepare jobs: skipped files so far
	failed_percent?: number | null; // skipped share of processed files so far
	failed_total_percent?: number | null; // skipped share of all files of the phase
	phase?: string; // prepare runs: what the job does now
	last_loss?: number | null;
	attempts?: number;
	autobatch?: Autobatch | null;
	checkpoints?: Checkpoint[];
	error?: string | null;
	created?: string;
	finished?: string | null;
	notes?: string | null;
	origin?: Origin | null;
	arguments?: Record<string, unknown>; // one run in detail only: the resolved settings of a training, or the request of an evaluation
	after?: { run: Id; status?: RunStatus } | null;
	waiting?: string | null; // why a waiting step has not started
	result?: { run: Id; checkpoint: string; step?: number | null; rule: 'best' | 'last'; metric?: string | null; metric_label?: string | null; value?: number | null } | null; // what a queued step took from the step before it
	best?: Best | null;
	repository?: string; // download runs: the Hugging Face repository; prepare runs: the dataset source
	kind?: string;
	lotse?: RunLotse | null; // training steps with Lotse modules
}
/** `upload` and `import` are the account's own datasets; `samples` and `downloads` are read-only in the datasets volume; `data` are
 *  the raw files of the host folder (read-only, `importable`, rows and format only after a preview). */
export type DatasetSource = 'upload' | 'import' | 'prepare' | 'generate' | 'samples' | 'downloads' | 'sources';
export interface Dataset extends Foreign {
	id: Id;
	name: string;
	project?: Id | null;
	rows?: number | null;
	format?: string | null;
	readonly?: boolean;
	importable?: boolean;
	source?: DatasetSource;
	collection?: string | null; // datasets that lists show as one: a download, or a name of the user's own
	folder?: string; // downloads: the repository folder in hub/ that a delete removes with all its files
	valid?: boolean;
	errors?: string[];
	missing?: boolean;
	status?: 'ok' | 'invalid' | 'missing';
}
export interface DatasetDetail extends Dataset {
	sample?: unknown[];
	report?: PrepareReport | GenerateReport; // prepare jobs and generate jobs write different summaries
	errors?: string[];
}
/** A subfolder of the dataset sources: `import` when it holds only JSONL files, otherwise `prepare`. */
export interface Source {
	name: string;
	files: number;
	size: number;
	types: Record<string, number>;
	mode: 'import' | 'prepare';
	truncated: boolean;
	storage?: 'Host folder' | 'Docker volume';
	prepared: {
		run: Id; status: RunStatus; progress?: number; phase?: string;
		failed?: number; failed_percent?: number; failed_total_percent?: number;
	} | null; // the newest prepare run of this source
}
export interface PrepareReport {
	files: { total: number; by_route: Record<string, number>; by_reason: Record<string, number> };
	skipped?: { path: string; route: string; reason: string }[];
	secrets: { dropped_files: number };
	rows: number;
	characters: number;
}
export interface GenerateReport {
	format?: number;
	mode?: string;
	engine: string;
	model: string;
	source: string;
	rows: number;
	skipped: number;
	errors?: { line: number; reason: string }[];
}
export interface Upload {
	id: Id;
	rows: number;
	format: string;
	errors: string[];
	sample: unknown[];
}
/** Research of other accounts, only for accounts that may see it, comes with its owner. `read_only` is false for an account
 *  that may change it too: it then acts for the owner. */
export interface Foreign {
	owner?: { id: string; name: string };
	read_only?: boolean;
}
export interface Project extends Foreign {
	id: Id;
	name: string;
	description?: string;
	created?: string;
	stage: Stage;
	next?: string;
	datasets: Dataset[];
	runs: Run[];
	hidden?: { train: Id[]; evaluate: Id[]; release: Id[] }; // runs reset from each stage by a rerun
}
export interface ModelInfo extends Foreign {
	name: string;
	path: string;
	model_type?: string;
	size_bytes?: number;
	readable: boolean;
	error?: string | null;
	export_name?: string;
}
/** A search suggestion; `parameters` and `size` (bytes of the safetensors) when Hugging Face knows them. */
export interface HubModel { id: string; downloads?: number | null; likes?: number | null; parameters?: number | null; size?: number | null }
/** A dataset suggestion; `rows` is the size class of its card (`10K<n<100K`), `size` the bytes of its files. */
export interface HubDataset { id: string; downloads?: number | null; likes?: number | null; rows?: string | null; size?: number | null }
export interface HubVariant { quantization: string; file: string; size: number | null; split: boolean }
export interface HubAuxiliary { file: string; role: 'draft' | 'projector'; size: number | null }
export interface HubFiles { repository: string; commit: string; variants: HubVariant[]; auxiliary: HubAuxiliary[] }
export interface OllamaModel {
	name: string;
	digest?: string | null;
	size?: number | null;
	modified_at?: string | null;
	family?: string | null;
	parameter_size?: string | null;
	quantization_level?: string | null;
}
export interface EvaluationResult {
	ok: boolean;
	score?: number;
	scores?: Record<string, number>;
	samples?: number;
	parts?: ({ name: string } & Omit<EvaluationResult, 'parts'>)[]; // on several datasets: the result on each
	error?: string;
	ollama_digest?: string;
	gguf_sha256?: string;
}
export interface EvaluationRun extends Omit<Run, 'result'> {
	result?: {
		evaluated?: string;
		dataset?: { name?: string; sha256?: string; type?: string; limit?: number | null; parts?: { name: string; rows?: number }[] };
		models: Record<string, EvaluationResult>;
		difference?: number | null;
		checkpoint?: string | null;
		base_model?: string | null;
	} | null;
	arguments?: Record<string, unknown>;
}
export interface Models {
	models: ModelInfo[];
	checkpoints: Checkpoint[];
	ollama: OllamaModel[];
	ollama_error?: string | null;
}
export interface Preset {
	name: string;
	command: 'pt' | 'sft' | 'rlhf';
	overrides: Record<string, unknown>;
	created?: string;
	builtin?: boolean; // shipped with Luntu: neither changed nor deleted
	description?: string;
	lotse?: LotseBlock | null; // Lotse modules that the preset sets; none leaves a step's modules alone, an empty one removes them
}
export type PresetCommand = 'pt' | 'sft' | 'rlhf';
export type PresetKind = 'pt' | 'sft' | 'dpo' | 'orpo' | 'simpo' | 'cpo' | 'kto';
export type PresetAim = 'quick' | 'balanced' | 'thorough';
/** The answers of the Presets page; a size in billions stands for a model without folder, gpu_mib 0 is the CPU. */
export interface PresetInputs {
	kind: PresetKind;
	aim: PresetAim;
	model?: string | null;
	size?: number | null;
	dataset?: Id | null;
	gpu_mib?: number | null;
}
/** The memory estimate at batch 1, its verdict (null: unknown) and the optimizer steps, per command. */
export interface PresetCheck {
	estimate_mib?: number;
	free_mib?: number | null;
	fits?: boolean | null;
	steps?: number | null;
	global_batch?: number;
	method?: 'lora' | 'qlora' | 'full';
	max_length?: number;
	recipe?: string;
	errors?: string[];
}
/** A preset file, `<name>.loaf-preset.json`. */
export interface PresetFile {
	format: 'loaf-preset';
	version: 1;
	name: string;
	description: string;
	created: string;
	swift_version: string | null;
	shared: Record<string, unknown>;
	commands: Partial<Record<PresetCommand, Record<string, unknown>>>;
	inputs: Record<string, unknown>;
	lotse?: Partial<Record<PresetCommand, { modules: Record<string, Record<string, unknown>> }>>; // without the reference text
}
export interface GeneratedPreset {
	name: string;
	description: string;
	kind: PresetKind;
	command: PresetCommand;
	shared: Record<string, unknown>;
	commands: Record<PresetCommand, Record<string, unknown>>;
	values: Record<PresetCommand, Record<string, unknown>>; // shared and own values of each command
	reasons: Record<PresetCommand, Record<string, string>>;
	checks: Record<PresetCommand, PresetCheck>;
	warnings: string[];
	inputs: Record<string, unknown>;
	swift_version?: string | null;
	file: PresetFile;
}
export interface ImportedPreset {
	name: string;
	description: string;
	commands: Record<string, Record<string, unknown>>; // the checked values of each command in the file
	saved: boolean;
	presets: Preset[];
	warnings: string[];
}
export interface Recipe {
	id: string;
	command: 'pt' | 'sft' | 'rlhf';
	title: string;
	description?: string;
	memory?: [number, number][]; // [billion parameters, free GPU memory in MiB from which it fits (estimate)], ascending
	essentials: (string | { name: string; label?: string })[];
	defaults: Record<string, unknown>;
	version: number;
	formats: string[];
	artifact: string;
	available?: boolean;
	reason?: string | null; // why the worker image cannot run it
	method?: 'lora' | 'qlora' | 'full';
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
	model: string; // '@result' is what the `after` run produces
	after?: Id;
	datasets: Id[]; // the training datasets; every one must fit the recipe's command
	val_dataset?: Id; // evaluation: a dataset id (not a raw /data file); the backend sets split_dataset_ratio to 0
	overrides: Record<string, unknown>;
	lotse?: LotseBlock; // Lotse modules or another backend; left out for a plain MS-SWIFT run
}
export interface Plan {
	arguments: Record<string, unknown>;
	yaml: string;
	autobatch?: Autobatch | null;
	errors: string[];
	reference?: { kind: 'adapter' | 'base' | 'copy'; path?: string; text: string } | null;
	length?: {
		rows: number; max_length: number; longest: number; over: number; strategy?: string;
		action: 'dropped' | 'truncated' | 'split'; keep_all: number; limit?: number | null; advice?: string | null; estimated?: boolean; text: string;
	} | null;
	cost?: { steps?: number; tokens?: number; estimate_mib?: number; seconds?: number | null; text: string } | null;
	after?: { run: Id; status?: RunStatus; title?: string; result?: string } | null;
	early_stop?: { patience: number; text: string } | null;
	template?: { value: string | null; choices: string[]; needed: boolean; reason: string } | null;
	lotse?: { text: string } | null; // what Lotse adds to the step: work before and after training, extra passes
}
/** One side of the comparison of two training runs. */
export interface ComparedRun {
	id: Id; title?: string; recipe?: string; status: RunStatus; model?: string;
	datasets?: { id: Id; name: string }[]; created?: string; finished?: string | null;
	final?: { step?: number | null; train_loss?: number | null; token_acc?: number | null; eval?: Record<string, number> | null; best?: Best | null } | null;
	notes?: string | null;
	lotse?: RunLotse | null;
}
export interface Comparison {
	a: ComparedRun; b: ComparedRun;
	arguments: { name: string; a: unknown; b: unknown }[];
	same: { model: boolean; datasets: boolean; recipe: boolean };
}
export interface Gpus {
	mode: 'gpu' | 'cpu';
	gpus: { index: number; name: string; total_mib: number; free_mib: number; utilization?: number | null }[];
	running: number;
	queued: number;
	cpu?: number | null; // host CPU usage percentage
	memory_total_mib?: number | null;
	memory_used_percent?: number | null;
	error?: string | null;
}
export interface ExportInfo {
	checkpoint: string; // /runs/luntu/.../checkpoint-N
	name: string; // suggested free model name
	rule?: 'best' | 'last'; // how the offered checkpoint was chosen
}
export type ExportCheckReason = 'new' | 'replace' | 'kept' | 'other' | 'account';
export interface ExportCheck {
	name: string; // normalized lowercase name:tag
	exists: boolean;
	replaceable: boolean;
	reason: ExportCheckReason;
}
export interface ExportOptions {
	quantizations: string[];
	default: string;
	template: string | null;
}
export interface ExportChoice {
	quantization?: string;
	template?: string;
}

/** What Luntu shows while a backup restore pauses it (CTL-14). */
export interface Restoring { title: string | null; progress: string | null }
export interface RestoreStatus extends Restoring { restoring: boolean; result: null | 'done' | 'failed'; error: string | null }

export class ApiError extends Error {
	status: number;
	restoring: Restoring | null;
	constructor(message: string, status: number, restoring: Restoring | null = null) {
		super(message);
		this.status = status;
		this.restoring = restoring;
	}
}

export async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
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
	if (!res.ok) throw new ApiError(data?.error ?? `Request failed (${res.status})`, res.status, data?.restoring ?? null);
	return data as T;
}

export const get = <T>(p: string) => call<T>('GET', p);
export const post = <T>(p: string, b?: unknown) => call<T>('POST', p, b);
export const q = (id: Id) => encodeURIComponent(String(id));
const exportFields = (options?: ExportChoice) => {
	const quantization = options?.quantization?.trim() || 'Q8_0';
	const template = options?.template?.trim();
	return { quantization, ...(template ? { template } : {}) };
};

export const api = {
	
	restoreStatus: () => get<RestoreStatus>('restore-status'),
	settings: () => get<{ online: boolean; prepare: boolean; sources: boolean }>('settings'),
	gpus: () => get<Gpus>('gpus'),
	projects: () => get<Project[]>('projects'),
	project: (id: Id) => get<Project>(`projects/${q(id)}`),
	createProject: (name: string, description: string) =>
		post<Project>('projects', { name, description }),
	deleteProject: (id: Id) => call<unknown>('DELETE', `projects/${q(id)}`),
	models: () => get<Models>('models'),
	datasets: () => get<Dataset[]>('datasets'),
	dataset: (id: Id) => get<DatasetDetail>(`datasets/${q(id)}`),
	renameDataset: (id: Id, name: string) => post<Dataset>(`datasets/${q(id)}/rename`, { name }),
	renameResearchModel: (model: string, name: string) => post<ModelInfo>('models/rename', { model, name }),
	/** Puts own datasets into a named collection, or takes them out of theirs (null). */
	collectDatasets: (ids: Id[], collection: string | null) => post<{ collection: string | null }>('datasets/collection', { ids, collection }),
	deleteDataset: (id: Id) => call<{ deleted: Id }>('DELETE', `datasets/${q(id)}`),
	/** A Hugging Face download: the command guard deletes it as a whole and lists it in Activity; the answer is its command. */
	deleteDownload: (id: Id) => call<{ id: string; title: string; status: string }>('DELETE', `datasets/${q(id)}`),
	upload: (name: string, file: File, project?: Id) => {
		const f = new FormData();
		f.append('name', name);
		if (project !== undefined) f.append('project', String(project));
		f.append('file', file);
		return post<Upload>('datasets', f);
	},
	/** Uploads a JSONL dataset from a host path through the command guard. */
	uploadHost: (name: string, path: string, project?: Id) =>
		post<Upload>('datasets', { ...(name ? { name } : {}), path, ...(project === undefined ? {} : { project }) }),
	/** Copies a raw file directly in the dataset sources (id `sources:...`) into the account's datasets with its SHA-256. */
	importDataset: (id: Id, project?: Id, name?: string) =>
		post<Upload>('datasets/import', { id, ...(project === undefined ? {} : { project }), ...(name ? { name } : {}) }),
	sources: () => get<Source[]>('sources'),
	/** Uploads a .tar/.tar.gz/.tgz archive as an unprepared source folder. */
	uploadSource: (name: string, file: File) => {
		const f = new FormData();
		f.append('name', name);
		f.append('file', file);
		return post<Source>('sources', f);
	},
	/** Uploads an unprepared dataset archive from a host path through the command guard. */
	uploadSourceHost: (name: string, path: string) =>
		post<Source>('sources', { ...(name ? { name } : {}), path }),
	/** Deletes an uploaded source; datasets imported or prepared from it stay. */
	deleteSource: (name: string) => call<{ deleted: string }>('DELETE', `sources/${q(name)}`),
	/** Validates and concatenates the JSONL files of a source folder into one dataset. */
	importSource: (name: string, project?: Id) => post<Upload>(`sources/${q(name)}/import`, project === undefined ? {} : { project }),
	/** Queues a prepare job that turns the folder into a pt corpus; follow it as a run. */
	prepareSource: (name: string, project?: Id) => post<{ id: Id; dataset: Id }>(`sources/${q(name)}/prepare`, project === undefined ? {} : { project }),
	presets: (command?: string) => get<Preset[]>('presets' + (command ? `?command=${q(command)}` : '')),
	savePreset: (body: { command: string; name: string; overrides: Record<string, unknown>; lotse?: Preset['lotse'] }) => post<Preset>('presets', body), // without lotse a stored Lotse block stays
	deletePreset: (command: string, name: string) => call<{ deleted: string }>('DELETE', `presets?command=${q(command)}&name=${q(name)}`),
	/** Deletes the preset of every command of that name (the Presets page). */
	deletePresetAll: (name: string) => call<{ deleted: string }>('DELETE', `presets?name=${q(name)}`),
	generatePreset: (inputs: PresetInputs) => post<GeneratedPreset>('presets/generate', inputs),
	checkPreset: (body: { inputs: PresetInputs; commands: Partial<Record<PresetCommand, Record<string, unknown>>>; name?: string; description?: string }) =>
		post<{ checks: Partial<Record<PresetCommand, PresetCheck>>; errors: string[]; file: PresetFile }>('presets/check', body),
	/** Checks a preset file; `save` makes it the account's preset, `command` asks for the values of one command. */
	importPreset: (file: unknown, options: { save?: boolean; command?: string } = {}) =>
		post<ImportedPreset>('presets/import', { file, ...options }),
	presetFile: (name: string) => get<PresetFile>(`presets/file?name=${q(name)}`),
	recipes: () => get<Recipe[]>('recipes'),
	schema: (command: string) => get<Schema>(`schema/${q(command)}`),
	plan: (b: PlanBody) => post<Plan>('runs/plan', b),
	start: (b: PlanBody) => post<Run>('runs', b),
	runs: (project?: Id) => get<Run[]>('runs' + (project === undefined ? '' : `?project=${q(project)}`)),
	run: (id: Id) => get<Run>(`runs/${q(id)}`),
	cancel: (id: Id) => post<Run>(`runs/${q(id)}/cancel`),
	deleteRun: (id: Id) => call<{ deleted: Id }>('DELETE', `runs/${q(id)}`),
	resume: (id: Id) => post<Run>(`runs/${q(id)}/resume`, {}),
	saveNotes: (id: Id, notes: string) => call<Run>('PATCH', `runs/${q(id)}`, { notes }),
	compare: (a: Id, b: Id) => get<Comparison>(`runs/compare?a=${q(a)}&b=${q(b)}`),
	/** `after`: the earlier step that a step which never started waits for now. */
	repeat: (id: Id, after?: Id) => post<Run>(`runs/${q(id)}/repeat`, after ? { after } : {}),
	exportOptions: () => get<ExportOptions>('export/options'),
	exportInfo: (id: Id) => get<ExportInfo>(`runs/${q(id)}/export`),
	exportCheck: (id: Id, name: string) => post<ExportCheck>(`runs/${q(id)}/export/check`, { name }),
	startExport: (id: Id, name?: string, checkpoint?: string, options?: ExportChoice) =>
		post<Run>(`runs/${q(id)}/export`,
			{ ...(name ? { name } : {}), ...(checkpoint ? { checkpoint } : {}), ...exportFields(options) }),
	modelExportCheck: (model: string, name: string) => post<ExportCheck>('models/export/check', { model, name }),
	startModelExport: (model: string, name: string, options?: ExportChoice) =>
		post<Run>('models/export', { model, name, ...exportFields(options) }),
	promoteModel: (body: { run_id: Id; checkpoint: string; name: string }) => post<Run>('models/promote', body),
	deleteCheckpoint: (path: string) => post<{ deleted: string }>('checkpoints/delete', { path }),
	deleteOllamaModel: (name: string) => post<{ deleted: string }>('ollama/delete', { name }),
	renameOllamaModel: (name: string, newName: string) =>
		post<{ renamed: string; to: string }>('ollama/rename', { name, new: newName }),
	renameProject: (id: Id, name: string, description?: string) =>
		post<Project>(`projects/${q(id)}/rename`, description === undefined ? { name } : { name, description }),
	evaluateCheckpoint: (body: {
		run_id?: Id; checkpoint?: string; model?: string; base_model?: string; dataset_ids?: string[]; prompts?: string;
		models?: ('checkpoint' | 'model' | 'base')[]; limit?: number;
	}) => post<Run>('checkpoints/evaluate', body),
	/** Queues a job that creates a messages JSONL dataset from a text dataset with a teacher model. */
	generateDataset: (id: Id, body: { engine: 'ollama' | 'swift'; model: string; project?: Id; name?: string }) =>
		post<{ id: Id; dataset: Id }>(`datasets/${q(id)}/generate`, body),
	evaluations: () => get<EvaluationRun[]>('evaluations'),
	ollamaModels: () => get<{ models: OllamaModel[]; error: string | null }>('ollama/models'),
	download: (kind: 'model' | 'dataset', repository: string, revision?: string) =>
		post<{ id?: Id }>('downloads', { kind, repository, ...(revision ? { revision } : {}) }),
	hubModels: (kind: 'chat' | 'research', query: string) =>
		get<{ models: HubModel[] }>(`hub/models?kind=${kind}&q=${encodeURIComponent(query)}`),
	hubDatasets: (query: string) => get<{ datasets: HubDataset[] }>(`hub/datasets?q=${encodeURIComponent(query)}`),
	hubFiles: (kind: 'chat' | 'research', repository: string) =>
		get<HubFiles>(`hub/files?kind=${kind}&repository=${encodeURIComponent(repository)}`),
	eventsUrl: (id: Id) => `api/runs/${q(id)}/events`
};
