// Showcase demo copy of web/mock/server.mjs: clean demo fixtures (fixtures-demo.json) and accelerated training/export.
// Demo changes are marked with "DEMO:". Development only: serves build/ and a fake /api on http://127.0.0.1:8787.
// Mirrors the routes and shapes of docker/luntu/luntu/app.py (ids are strings, errors are {error}). Not part of the build and never shipped. Usage: npm run build && npm run mock  (MOCK_ONLINE=0 turns downloads off, MOCK_LOGIN=1 adds the gate sign-in stub)
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createSystem } from './system.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(here, '..', 'build');
const load = () => JSON.parse(fs.readFileSync(path.join(here, 'fixtures-demo.json'), 'utf8'));
let fx = load();
const port = Number(process.env.PORT ?? 8787);
// DEMO: speeds up the training stream and export phases.
const DEMO_SPEED = Number(process.env.DEMO_SPEED ?? 1);
const timers = new Set();
const later = (fn, ms) => {
	const timer = setTimeout(() => {
		timers.delete(timer);
		fn();
	}, ms);
	timers.add(timer);
};
// Accounts, permissions and the System API of the control center (./system.mjs).
const system = createSystem(() => fx, later);
const clearTimers = () => {
	for (const timer of timers) clearTimeout(timer);
	timers.clear();
};
// Model names for the mock export checks: kept versions and models from another source block an export; names in
// `exported` can be replaced, and every completed mock export is added to that list.
const normalizeName = (raw) => {
	if (typeof raw !== 'string') return null;
	const name = raw.trim().toLowerCase();
	if (!/^[a-z0-9][a-z0-9._-]*(?::[a-z0-9][a-z0-9._-]*)?$/.test(name)) return null;
	return name.includes(':') ? name : `${name}:latest`;
};
const EXPORT_QUANTIZATIONS = ['Q8_0', 'Q6_K', 'Q5_K_M', 'Q4_K_M', 'F16'];
const EXPORT_TEMPLATE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
const exportFolder = (normalized) => {
	const [repository, tag] = normalized.split(':');
	return tag === 'latest' ? repository : `${repository}@${tag}`;
};
const exportOptions = (body) => {
	const raw = body.quantization;
	const quantization = raw === undefined || raw === null ? 'Q8_0' : raw;
	if (typeof quantization !== 'string' || !EXPORT_QUANTIZATIONS.includes(quantization)) {
		return { error: 'quantization must be one of ' + EXPORT_QUANTIZATIONS.join(', ') };
	}
	let template = body.template;
	if (template !== undefined && template !== null) {
		if (typeof template !== 'string') return { error: 'template must be an MS-SWIFT template name' };
		template = template.trim() || null;
		if (template && !EXPORT_TEMPLATE.test(template)) {
			return { error: 'template must be an MS-SWIFT template name of letters, digits, dots, hyphens and underscores' };
		}
	} else template = null;
	return { quantization, ...(template ? { template } : {}) };
};
const hasOllamaName = (kind, name) => (fx.ollama?.[kind] ?? []).some((candidate) => normalizeName(candidate) === name);
const recordExport = (name, run = {}) => {
	const normalized = normalizeName(name);
	if (!normalized) return;
	fx.ollama ??= { kept: [], other: [], exported: [] };
	fx.ollama.exported ??= [];
	if (!hasOllamaName('exported', normalized)) fx.ollama.exported.push(normalized);
	fx.ollama_models ??= [];
	if (!fx.ollama_models.some((m) => m.name === normalized)) {
		// DEMO: the export of a Qwen3-4B step is a 4B GGUF in the chosen quantization.
		fx.ollama_models.push({ name: normalized, digest: '5'.repeat(64), size: 2497000000,
			modified_at: new Date().toISOString(), family: 'qwen3', parameter_size: '4B', quantization_level: run.quantization ?? 'Q8_0' });
	}
	fx.system ??= {};
	fx.system.exports ??= [];
	const folder = exportFolder(normalized);
	const checkpoint = run.checkpoint ? (String(run.checkpoint).startsWith('/') ? run.checkpoint : `/runs/${run.checkpoint}`) : null;
	const row = {
		name: folder, chat: normalized, kept: false, served: true, checkpoint,
		quantization: run.quantization ?? 'Q8_0', template: run.template ?? null,
		gguf_sha256: 'f'.repeat(64), measurement: null
	};
	const existing = fx.system.exports.find((entry) => entry.name === folder);
	if (existing) Object.assign(existing, row);
	else fx.system.exports.push(row);
};
const forgetOllama = (name) => {
	if (fx.system?.exports) fx.system.exports = fx.system.exports.filter((entry) => entry.chat !== name);
	if (!fx.ollama) return;
	for (const kind of ['kept', 'other', 'exported']) fx.ollama[kind] = (fx.ollama[kind] ?? []).filter((x) => normalizeName(x) !== name);
};
const isStep = (r) => ['pt', 'sft', 'rlhf'].includes(r.type);
const ACTIVE = ['waiting', 'queued', 'running', 'retrying'];
// The steps that wait for this one follow its end: they start from its result, or are cancelled with it.
const stepEnded = (run) => {
	for (const next of fx.runs.filter((r) => r.status === 'waiting' && r.after?.run === run.id)) {
		next.waiting = null;
		if (run.status !== 'succeeded') {
			Object.assign(next, { status: 'cancelled', finished: new Date().toISOString(), error: `the previous step ${run.id} ${run.status === 'failed' ? 'failed' : 'was cancelled'}, so this step did not start` });
			stepEnded(next);
			continue;
		}
		const cp = resultCheckpoint(run);
		Object.assign(next, { status: 'running', progress: 0.05, model: cp?.path ?? next.model, after: { run: run.id, status: run.status },
			result: { run: run.id, checkpoint: cp?.path, step: cp?.step, rule: cp?.best ? 'best' : 'last', metric: 'eval_loss', metric_label: cp?.best ? 'eval loss' : null, value: cp?.eval?.loss ?? null } });
	}
};
// Ends a running step as the worker would: with two checkpoints, the first one the better.
const finishStep = (run, status = 'succeeded') => {
	Object.assign(run, { status, progress: status === 'succeeded' ? 1 : run.progress, finished: new Date().toISOString(), error: status === 'failed' ? 'CUDA out of memory' : null });
	if (status === 'succeeded') {
		// DEMO: the planned steps (PT 570, SFT 387, as the plan estimates); SFT's best checkpoint is not its last one.
		const project = fx.projects.find((p) => String(p.id) === String(run.project));
		const dir = `/runs/luntu/anna/${project?.name ?? run.project}/${run.id}`;
		const cps = run.type === 'sft' ? [
			{ path: `${dir}/checkpoint-200`, run_id: run.id, step: 200, train_loss: 0.94, epoch: 1.55, lr: 4e-5, token_acc: 0.83, eval: { loss: 0.71, token_acc: 0.82 }, eval_step: 200, evaluation_source: 'holdout 5% of training data', best: false, resumable: true },
			{ path: `${dir}/checkpoint-300`, run_id: run.id, step: 300, train_loss: 0.74, epoch: 2.33, lr: 2e-5, token_acc: 0.87, eval: { loss: 0.63, token_acc: 0.86 }, eval_step: 300, evaluation_source: 'holdout 5% of training data', best: true, resumable: true },
			{ path: `${dir}/checkpoint-387`, run_id: run.id, step: 387, train_loss: 0.66, epoch: 3, lr: 0, token_acc: 0.89, eval: { loss: 0.65, token_acc: 0.86 }, eval_step: 387, evaluation_source: 'holdout 5% of training data', best: false, resumable: true }
		] : [
			{ path: `${dir}/checkpoint-500`, run_id: run.id, step: 500, train_loss: 1.21, epoch: 0.88, lr: 1e-5, token_acc: 0.81, eval: { loss: 0.95, token_acc: 0.8 }, eval_step: 500, evaluation_source: 'holdout 2% of training data', best: false, resumable: true },
			{ path: `${dir}/checkpoint-570`, run_id: run.id, step: 570, train_loss: 1.18, epoch: 1, lr: 0, token_acc: 0.82, eval: { loss: 0.91, token_acc: 0.81 }, eval_step: 570, evaluation_source: 'holdout 2% of training data', best: true, resumable: true }
		];
		for (const cp of cps) if (!fx.checkpoints.some((c) => c.path === cp.path)) fx.checkpoints.push(cp);
		const best = cps.find((c) => c.best);
		run.best = { checkpoint: best.path, step: best.step, metric: 'eval_loss', metric_label: 'eval loss', value: best.eval.loss };
		run.last_loss = cps.at(-1).train_loss;
		run.checkpoints = cps;
		run.phase = '';
	}
	stepEnded(run);
};
// One run in detail also has its resolved settings; lists do not.
const inDetail = (r) => !isStep(r) ? r : { ...r, checkpoints: runCheckpoints(r), arguments: { ...(fx.recipes.find((q) => q.id === r.recipe)?.defaults ?? {}), ...(r.overrides ?? {}), global_batch_size: undefined,
	...(String(r.model).includes('checkpoint-') ? { adapters: ['/ckpt/checkpoint-300'] } : {}), val_dataset: ['/datasets/accounts/d2/val.jsonl'],
	per_device_train_batch_size: r.autobatch?.per_device_batch ?? 4, gradient_accumulation_steps: r.autobatch?.grad_accum ?? 8 } };
// The worker takes a queued step after a moment.
const begin = (r, progress) => setTimeout(() => { if (r.status === 'queued') Object.assign(r, { status: 'running', progress }); }, 250); // DEMO: 250 ms
const nextRunId = () => {
	let n = fx.runs.length + 1;
	while (fx.runs.some((r) => String(r.id) === `r${n}`)) n++;
	return `r${n}`;
};
const runCheckpoints = (run) => {
	const all = [...(run?.checkpoints ?? []), ...fx.checkpoints.filter((c) => String(c.run_id) === String(run?.id))];
	return [...new Map(all.filter((c) => c?.path).map((c) => [c.path, c])).values()];
};
const newestCheckpoint = (run) => {
	const found = runCheckpoints(run);
	return found.length ? found.reduce((best, next) => ((next.step ?? 0) > (best.step ?? 0) ? next : best)) : null;
};
const resultCheckpoint = (run) => runCheckpoints(run).find((c) => c.best) ?? newestCheckpoint(run);
const BUILTIN = [
	['DoRA', { use_dora: true }, 'Weight-decomposed LoRA: often a little better than LoRA at the same rank, somewhat slower.'],
	['rsLoRA', { use_rslora: true }, 'Rank-stabilized scaling (alpha / sqrt(rank)): keeps higher ranks stable.'],
	['NEFTune', { neftune_noise_alpha: 5 }, 'Noisy embeddings during fine-tuning (alpha 5): can improve chat answers on small datasets.']];
const builtins = (command) => BUILTIN.filter(([name]) => name !== 'NEFTune' || command === 'sft').map(([name, overrides, description]) => ({ name, command, builtin: true, overrides, description }));
const defaultExportName = (run) => {
	const project = fx.projects.find((p) => String(p.id) === String(run?.project));
	// DEMO: as app.py, the source is the base model named by the checkpoint's args.json: follow a chain of steps to it.
	let base = run;
	for (let i = 0; i < 8 && String(base?.model ?? '').startsWith('/runs/'); i++) base = fx.runs.find((r) => runCheckpoints(r).some((c) => c.path === base.model)) ?? null;
	const source = String(base?.model ?? '').split('/').filter(Boolean).pop() ?? '';
	const raw = [source, project?.name ?? run?.project ?? ''].filter(Boolean).join('-').toLowerCase();
	return raw.replace(/[^a-z0-9._-]+/g, '-').replace(/^[-.]+|[-.]+$/g, '') || 'luntu-model';
};
const exportCheckResult = (raw, me) => {
	const name = normalizeName(raw);
	if (!name) return { error: 'Enter a valid model name (letters, digits, dots, hyphens and underscores, with an optional :tag).' };
	if (hasOllamaName('kept', name)) return { name, exists: true, replaceable: false, reason: 'kept' };
	if (hasOllamaName('other', name)) return { name, exists: true, replaceable: false, reason: 'other' };
	const existing = (fx.system?.exports ?? []).find((entry) => entry.chat === name);
	if (existing && hasOllamaName('exported', name)) {
		const owner = String(existing.checkpoint ?? '').match(/luntu\/([^/]+)\//)?.[1];
		if (owner && owner !== (me?.name ?? me?.id) && !can(me, 'x.users')) return { name, exists: true, replaceable: false, reason: 'account', owner };
		return { name, exists: true, replaceable: true, reason: 'replace' };
	}
	if (hasOllamaName('exported', name)) return { name, exists: true, replaceable: true, reason: 'replace' };
	return { name, exists: false, replaceable: false, reason: 'new' };
};
const scheduleExport = (run) => {
	const steps = [
		[260, { status: 'running', progress: 0.08, phase: 'Preparing export' }],
		[850, { status: 'running', progress: 0.36, phase: 'Converting to GGUF' }],
		[1500, { status: 'running', progress: 0.72, phase: 'Registering in Ollama' }],
		[2100, { status: 'running', progress: 0.92, phase: 'Saving export' }],
		[2700, { status: 'succeeded', progress: 1, phase: '', finished: new Date().toISOString() }]
	];
	for (const [ms, patch] of steps) later(() => {
		const current = fx.runs.find((item) => String(item.id) === String(run.id));
		if (!current) return;
		Object.assign(current, patch);
		if (patch.status === 'succeeded') recordExport(current.name, current);
	}, ms / DEMO_SPEED);
};
const schedulePromote = (run) => {
	const steps = [
		[300, { status: 'running', progress: 0.08, phase: 'Preparing research model' }],
		[1200, { status: 'running', progress: 0.35, phase: 'Merging into a research model' }],
		[2300, { status: 'running', progress: 0.9, phase: 'Saving research model' }],
		[2800, { status: 'succeeded', progress: 1, phase: '', finished: new Date().toISOString() }]
	];
	for (const [ms, patch] of steps) later(() => {
		const current = fx.runs.find((item) => String(item.id) === String(run.id));
		if (!current) return;
		Object.assign(current, patch);
		if (patch.status === 'succeeded' && !fx.models.some((m) => m.path === `/models/${run.name}`)) {
			fx.models.push({ name: run.name, path: `/models/${run.name}`, model_type: 'qwen3', size_bytes: 531067968, readable: true, error: null, export_name: run.name });
		}
	}, ms);
};
if (process.env.MOCK_ONLINE === '0') fx.online = false;
system.reset();
const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json' };
const json = (res, data, status = 200) => {
	res.writeHead(status, { 'Content-Type': 'application/json' });
	res.end(JSON.stringify(data));
};

const GROUPS = {
	Model: ['model', 'model_type', 'torch_dtype', 'attn_impl', 'max_length:int:2048'],
	Training: ['num_train_epochs:float:3', 'learning_rate:float:0.0001', 'per_device_train_batch_size:int:1', 'gradient_accumulation_steps:int:16', 'warmup_ratio:float:0.05', 'weight_decay:float:0.1', 'lr_scheduler_type:str:cosine', 'seed:int:42'],
	LoRA: ['tuner_type:str:lora', 'lora_rank:int:8', 'lora_alpha:int:32', 'lora_dropout:float:0.05', 'target_modules:List[str]:["all-linear"]', 'use_rslora:bool:false'],
	Evaluation: ['eval_steps:int:100', 'eval_strategy:str:steps', 'split_dataset_ratio:float:0.01'],
	Saving: ['save_steps:int:100', 'save_total_limit:int:2', 'logging_steps:int:5', 'output_dir', 'push_to_hub:bool:false'],
	Advanced: ['gradient_checkpointing:bool:true', 'deepspeed:str', 'packing:bool:false', 'external_plugins:List[str]']
};
const schema = {
	swift_version: '4.0.2',
	refused: ['external_plugins', 'custom_register_path', 'trust_remote_plugins', 'push_to_hub', 'hub_token', 'use_hf'],
	groups: Object.entries(GROUPS).map(([name, fields]) => ({
		name,
		fields: fields.map((f) => {
			const [n, t = 'str', d] = f.split(/:(?![^\[]*\])/);
			return { name: n, type: t, default: d === undefined ? null : (() => { try { return JSON.parse(d); } catch { return d; } })(), choices: n === 'tuner_type' ? ['lora', 'full', 'adalora'] : null, help: `Mock help text for ${n}. MS-SWIFT documents the real meaning of this argument.` };
		})
	}))
};

// DEMO: sample rows of the PCB datasets.
const demoSample = (d) => d.format === 'text'
	? [{ text: 'Keep analog and digital ground returns separated beneath the ADC; join them at one star point.' }, { text: 'Route 3.3 V logic at least 3x the trace width away from high-speed clock lines.' }]
	: [{ messages: [{ role: 'user', content: 'What is the minimum copper clearance for a 3.3 V signal?' }, { role: 'assistant', content: 'For a standard 4-layer board with 1 oz copper, keep at least 6 mil (0.15 mm) between a 3.3 V signal and adjacent copper.' }] },
		{ messages: [{ role: 'user', content: 'Should I use a solid ground plane?' }, { role: 'assistant', content: 'Yes. A continuous ground plane on layer 2 gives every signal a short return path and lowers EMI.' }] }];
// The worker's path of a dataset, as app.py hands it to the job (below /datasets).
const workerPath = (d) => (d.source === 'samples' ? `/datasets/samples/${d.name}` : d.source === 'downloads' ? `/datasets/hub/${d.name}` : `/datasets/accounts/${d.id}/data.jsonl`);

function plan(b) {
	const r = fx.recipes.find((x) => x.id === b.recipe);
	const o = b.overrides ?? {};
	const errors = [];
	if (!r) errors.push('Unknown recipe.');
	if (r?.available === false) errors.push(r.reason);
	const before = b.after ? fx.runs.find((x) => x.id === String(b.after)) : null;
	if (b.after && !(before && isStep(before) && String(before.project) === String(b.project) && [...ACTIVE, 'succeeded'].includes(before.status))) errors.push('after must be a training step of the same training');
	if (b.model === '@result' && !b.after) errors.push('@result needs after');
	const ids = Array.isArray(b.datasets) ? b.datasets : [];
	const chosen = ids.map((id) => fx.datasets.find((x) => x.id === String(id)));
	const accepts = Array.isArray(r?.formats) ? r.formats : r?.command === 'pt' ? ['text', 'messages'] : r?.command === 'rlhf' ? ['preference'] : ['messages', 'query-response'];
	if (!ids.length || ids.length > 16 || new Set(ids).size !== ids.length) errors.push('datasets must list 1 to 16 different dataset ids');
	chosen.forEach((d, i) => {
		if (!d) errors.push('no such dataset');
		else if (d.status !== 'ok') errors.push(`dataset ${d.name} has errors: ${d.errors[0]}`);
		else if (d.format && !accepts.includes(d.format)) errors.push(`dataset ${d.name}: ${r.command} training needs ${accepts.join(' or ')} rows, this dataset has ${d.format}`);
	});
	if (b.val_dataset && ids.includes(String(b.val_dataset))) errors.push('the validation dataset must not be one of the training datasets');
	if (b.model !== '@result' && !fx.models.some((m) => m.path === b.model && m.readable) && !fx.checkpoints.some((c) => c.path === b.model)) errors.push(`model ${b.model} is not available: not listed`);
	for (const k of Object.keys(o)) if (schema.refused.includes(k)) errors.push(`${k} is refused`);
	const v = fx.datasets.find((x) => x.id === String(b.val_dataset));
	if (b.val_dataset && !v) errors.push('no such dataset');
	else if (v?.importable) errors.push(`import ${v.name} first`);
	else if (v && v.status !== 'ok') errors.push(`dataset ${v.name} has errors: ${v.errors[0]}`);
	// The model qwen2.5-0.5b-instruct fits several chat templates, as the real one does.
	const tpl = ['qwen2_5', 'qwen', 'chatml'];
	const ambiguous = String(b.model).includes('qwen2.5-0.5b') && r?.command !== 'pt';
	const chosenTemplate = o.template ?? null;
	const template = !chosenTemplate && ambiguous
		? { value: null, choices: tpl, needed: true, reason: `Choose a chat template: MS-SWIFT cannot tell which one this model uses. Several equal the model's own one: ${tpl.join(', ')}.` }
		: { value: chosenTemplate ?? 'qwen3', choices: ambiguous ? tpl : [chosenTemplate ?? 'qwen3'], needed: false, reason: chosenTemplate ? `You chose the chat template ${chosenTemplate}.` : 'Chat template qwen3, as MS-SWIFT assigns it to this model.' };
	if (template.needed) errors.push(template.reason);
	const evaluates = !!v || Number(o.split_dataset_ratio ?? r?.defaults?.split_dataset_ratio ?? 0) > 0;
	if (o.early_stop_interval && !evaluates) errors.push('early stopping needs an evaluation: hold out a share of the data or choose a validation dataset');
	const known = chosen.filter(Boolean);
	const rows = known.reduce((n, d) => n + (d.rows ?? 0), 0);
	const maxLength = Number(o.max_length ?? r?.defaults?.max_length ?? 2048);
	const longest = 1400; // DEMO: every PCB row fits
	const over = r?.command !== 'pt' && longest > maxLength ? Math.ceil(rows * 0.031) : 0;
	const epochs = Number(o.num_train_epochs ?? r?.defaults?.num_train_epochs ?? 1);
	const steps = Math.max(1, Math.ceil((rows * epochs) / 32));
	const fromAdapter = b.model === '@result' || String(b.model).startsWith('/runs/');
	const extra = {
		template,
		length: known.length ? { rows, max_length: maxLength, longest, over, strategy: r?.command === 'pt' ? 'split' : 'delete', action: r?.command === 'pt' ? 'split' : 'dropped', keep_all: Math.max(maxLength, longest), limit: 40960, advice: over ? `Max length ${longest} would keep all of them whole.` : null, estimated: true,
			text: over ? `About ${over} of ${rows} rows are longer than ${maxLength} tokens and will be left out of training. Max length ${longest} would keep all of them whole.` : `All ${rows} rows fit into ${maxLength} tokens.` } : null,
		cost: known.length ? { rows, train_rows: rows, samples: rows, epochs, steps, tokens: rows * 420 * epochs, estimate_mib: 15800, seconds: null, speed: null, // DEMO: no earlier run to time from
			text: `${steps} steps, about ${((rows * 420 * epochs) / 1e6).toFixed(2)} M tokens, about 15.4 GiB per GPU.` } : null,
		reference: /^(dpo|kto)/.test(b.recipe) ? (/full/.test(b.recipe) ? { kind: 'copy', path: b.model, text: 'Reference: a frozen copy of the start model, which needs memory of its own.' }
			: fromAdapter ? { kind: 'adapter', path: '/ckpt/@result', text: 'Reference: the LoRA adapter of the previous step (the model before this step).' }
			: { kind: 'base', path: b.model, text: 'Reference: the base model that this step starts from.' }) : null,
		...(before ? { after: { run: before.id, status: before.status, title: before.title, result: 'best checkpoint when the step evaluates, else the last one' } } : {}),
		early_stop: o.early_stop_interval && evaluates ? { patience: o.early_stop_interval, text: `Training stops after ${o.early_stop_interval} evaluations without a better eval loss.` } : null
	};
	const nproc = o.NPROC_PER_NODE ?? 1;
	const pd = o.per_device_train_batch_size ?? 4;
	const ga = o.gradient_accumulation_steps ?? 8;
	const { global_batch_size, ...defaults } = r?.defaults ?? {};
	const args = { model: b.model, dataset: chosen.map((d, i) => (d ? (d.importable ? `/datasets/accounts/dimportedcopy${i}/data.jsonl` : workerPath(d)) : String(ids[i]))), ...defaults, ...(v && !v.importable ? { val_dataset: [workerPath(v)], split_dataset_ratio: 0, eval_use_evalscope: true } : {}), per_device_train_batch_size: pd, gradient_accumulation_steps: ga, output_dir: '/out', ...o };
	delete args.NPROC_PER_NODE;
	delete args.global_batch_size;
	const yaml = Object.entries(args).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join('\n') + '\n';
	return { arguments: args, yaml, errors, ...extra, autobatch: { fits: true, min_global: 1, nproc, per_device_batch: pd, grad_accum: ga, global_batch: nproc * pd * ga, estimate_mib: 15800, reason: 'GPU 0 has 23.1 GiB free; a 4B model with LoRA at length 2048 needs about 15.4 GiB at batch 4, keeping the recipe global batch of 32.' } };
}

// A fake run: replays 40 steps, then ticks one step every 600 ms.
function events(req, res, id) {
	res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' });
	const run = fx.runs.find((r) => String(r.id) === id);
	const send = (ev, data) => res.write(`event: ${ev}\ndata: ${JSON.stringify(data)}\n\n`);
	// r2 exceeds its 24 GiB card after step 20, as WSL does when the driver falls back to system memory.
	const metric = (s) => ({ step: s * 5, max_steps: 750, epoch: +(s / 100).toFixed(2), grad_norm: +(1.4 * Math.exp(-s / 60) + 0.5 + Math.cos(s * 1.3) * 0.08).toFixed(3), token_acc: +(0.82 - 0.4 * Math.exp(-s / 30) + Math.sin(s) * 0.01).toFixed(4), speed: +(0.16 + Math.sin(s / 7) * 0.01).toFixed(4), ...(String(run?.id) === 'r2' ? {} : { memory_gib: 14.2 + Math.min(s, 10) * 0.05 }), loss: +(2.6 * Math.exp(-s / 38) + 1.2 + Math.sin(s) * 0.03).toFixed(4), lr: 1e-4 * (1 - s / 150), ...(String(run?.id) === 'r2' ? { memory_gib: s >= 20 ? 25.5 : 12.0 } : {}), ...(s % 20 === 0 && s ? { eval: { token_acc: +(0.8 - 0.4 * Math.exp(-s / 30)).toFixed(4), loss: +(2.7 * Math.exp(-s / 40) + 1.3).toFixed(4) } } : {}) });
	const logLine = (s) => `{'loss': ${metric(s).loss}, 'grad_norm': 0.9, 'learning_rate': ${metric(s).lr.toExponential(3)}, 'epoch': ${metric(s).epoch}, 'global_step/max_steps': '${s * 5}/${150 * 5}', 'train_speed(s/it)': ${(1 / metric(s).speed).toFixed(3)}}`;
	if (!run) return res.end();
	if (run.type === 'export') {
		send('log', { lines: [`exporting ${run.checkpoint ?? ''} as ${run.name ?? ''}`] });
		const done = ['succeeded', 'failed', 'cancelled'].includes(run.status);
		if (done) {
			send('status', { status: run.status, progress: run.progress ?? 1 });
			return res.end();
		}
		// DEMO: follow the run's own phases (scheduleExport) instead of a fixed timer.
		let seen = '';
		send('log', { lines: [`quantization: ${run.quantization ?? 'Q8_0'}`] });
		const t = setInterval(() => {
			const cur = fx.runs.find((item) => String(item.id) === id);
			if (!cur) { clearInterval(t); return res.end(); }
			send('status', { status: cur.status, progress: cur.progress ?? 0, phase: cur.phase ?? '' });
			if (cur.phase && cur.phase !== seen) {
				seen = cur.phase;
				send('log', { lines: [`[${cur.phase.toLowerCase()}]`] });
			}
			if (!ACTIVE.includes(cur.status)) {
				if (cur.status === 'succeeded') send('log', { lines: ['export complete: ' + (cur.name ?? ''), 'model is available in Open WebUI'] });
				clearInterval(t); res.end();
			}
		}, 150);
		return void req.on('close', () => clearInterval(t));
	}
	if (run.type === 'prepare') {
		// A prepare job: its progress lines become status events with a phase; the log does not show them.
		const phases = [['Collecting files', 0.02], ['Scanning for secrets', 0.1], ['Converting documents', 0.55], ['Cleaning', 0.9], ['Writing the corpus', 1]];
		send('status', { status: 'running', progress: run.progress ?? 0.1, phase: run.phase ?? 'Scanning for secrets' });
		send('log', { lines: ['collected 626 entries of neorv32', 'gitleaks: 2 finding(s), 2 file(s) dropped', 'docling: docs/manual.pdf: 41210 characters'] });
		let i = 2;
		const t = setInterval(() => {
			i = Math.min(i + 1, phases.length - 1);
			send('status', { status: 'running', progress: phases[i][1], phase: phases[i][0] });
		}, 1500);
		return void req.on('close', () => clearInterval(t));
	}
	if (run.status === 'queued' || run.status === 'waiting') { // DEMO: a waiting step too
		const was = run.status;
		send('status', { status: was });
		const t = setInterval(() => { if (run.status !== was) { clearInterval(t); res.end(); } }, 200); // the page connects again
		return void req.on('close', () => clearInterval(t));
	}
	// DEMO: a live step streams all of its steps in a few seconds and then finishes; a finished one replays at once.
	const sft = run.type === 'sft';
	const total = sft ? 72 : 62;
	const maxSteps = sft ? 387 : 570; // DEMO: as the plan estimates
	const stepSize = maxSteps / total;
	const metricAt = (i) => {
		const p = Math.min(1, i / total);
		const loss = sft
			? +(2.15 * Math.exp(-3.2 * p) + 0.66 + Math.sin(i * 0.85) * 0.012).toFixed(4)
			: +(2.85 * Math.exp(-2.7 * p) + 1.05 + Math.sin(i * 0.7) * 0.018).toFixed(4);
		const token_acc = +(0.5 + 0.36 * (1 - Math.exp(-3.2 * p)) + Math.sin(i) * 0.003).toFixed(4);
		const lr = +(8e-5 * (0.5 + 0.5 * Math.cos(Math.PI * p))).toPrecision(3);
		const m = { step: Math.round(i * stepSize), max_steps: maxSteps, progress: p, epoch: +(p * (sft ? 3 : 1)).toFixed(2), loss,
			grad_norm: +(1.2 * Math.exp(-2 * p) + 0.44 + Math.cos(i * 1.1) * 0.035).toFixed(3),
			token_acc, lr: Number(lr), speed: +(0.16 + Math.sin(i / 8) * 0.01).toFixed(4), memory_gib: sft ? 15.2 : 14.3 };
		if (i > 0 && i < total && i % 18 === 0) m.eval = { loss: sft ? +(1.15 * Math.exp(-2.8 * p) + 0.56).toFixed(4) : +(1.55 * Math.exp(-2.3 * p) + 0.86).toFixed(4), token_acc: +(token_acc - 0.02).toFixed(4) };
		return m;
	};
	const line = (m) => `{'loss': ${m.loss}, 'grad_norm': ${m.grad_norm}, 'learning_rate': ${m.lr.toExponential(2)}, 'epoch': ${m.epoch}, 'global_step/max_steps': '${m.step}/${m.max_steps}', 'train_speed(s/it)': ${(1 / m.speed).toFixed(3)}}`;
	const header = ['[INFO:swift] swift version: 4.0.2', `[INFO:swift] model: ${run.model ?? ''}`,
		`[INFO:swift] dataset: ${(run.datasets ?? []).map((d) => d.name).join(', ')}`, '[INFO:swift] Loading the model ...'];
	send('log', { lines: header });
	send('status', { status: 'running', progress: 0 });
	if (!ACTIVE.includes(run.status)) {
		for (let i = 1; i <= total; i++) { const m = metricAt(i); m.progress = 1; send('log', { lines: [line(m)] }); send('metric', m); }
		send('status', { status: run.status, progress: 1 });
		return res.end();
	}
	let i = 0;
	const interval = Math.max(18, Math.round((sft ? 3800 : 3500) / DEMO_SPEED / total));
	const t = setInterval(() => {
		i++;
		const cur = fx.runs.find((r) => String(r.id) === id);
		if (!cur) { clearInterval(t); return res.end(); }
		const m = metricAt(Math.min(i, total));
		send('log', { lines: [line(m)] });
		send('metric', m);
		if (i >= total) {
			clearInterval(t);
			finishStep(cur, 'succeeded');
			send('log', { lines: ['[INFO:swift] Training complete. Saving checkpoints ...', `[INFO:swift] best checkpoint: step ${cur.best?.step}, eval_loss ${cur.best?.value}`] });
			send('status', { status: 'succeeded', progress: 1 });
			res.end();
		}
	}, interval);
	req.on('close', () => clearInterval(t));
}

// As control.research_permission and acting() of app.py: the permission of a change, and the account that it is made for.
// Returns a refusal, or null; what a change makes then belongs to that account.
function research(m, path, [a, b, c], body, me, res) {
	const has = (id) => me.permissions.includes(id);
	const check = path.endsWith('/export/check');
	const reads = m === 'GET' || path === '/api/runs/plan' || check;
	if ((!reads || check) && ['runs', 'projects', 'datasets', 'checkpoints', 'models', 'evaluations', 'sources'].includes(a) && c !== 'cancel' && c !== 'mock-finish') {
		const needed = path.startsWith('/api/models/export') || (a === 'runs' && c === 'export') ? 'r.publish' : path === '/api/models/rename' ? 'm.edit'
			: a === 'projects' || (a === 'datasets' && (c === 'rename' || m === 'DELETE')) ? 'r.view' : 'r.run';
		if (!has(needed)) return [403, { error: `This account lacks the permission "${needed}".` }];
	}
	const by = (list, id) => (list ?? []).find((x) => String(x.id) === String(id));
	const item = a === 'projects' && b ? by(fx.projects, b)
		: a === 'runs' && b && !['plan', 'compare'].includes(b) ? by(fx.runs, b)
		: a === 'runs' && b !== 'compare' ? by(fx.projects, body.project)
		: a === 'datasets' && b ? by(fx.datasets, b)
		: a === 'checkpoints' && b === 'delete' ? fx.checkpoints.find((x) => x.path === body.path)
		: a === 'checkpoints' || (a === 'models' && b === 'promote') ? by(fx.runs, body.run_id) : null;
	const owner = item?._owner ?? (item && !String(item.id ?? '').includes(':') ? 'a-anna' : me.id);
	const foreign = owner !== me.id;
	if (c === 'mock-finish') return null;
	if (foreign && !(has('r.all') && (reads || has('r.all.write')))) return [404, { error: { projects: 'no such training', datasets: 'no such dataset' }[a] ?? 'no such run' }];
	// A dataset or training of another account than the owner is unknown to a job of that owner.
	const used = a === 'runs' && !b ? body.datasets ?? [] : [body.dataset_id].filter(Boolean);
	const strange = used.map((id) => by(fx.datasets, id)).find((d) => d && !d.readonly && !d.importable && (d._owner ?? 'a-anna') !== owner);
	if (!reads && strange) return [404, { error: `no such dataset ${strange.id}` }];
	if (reads) return null;
	const lists = () => [...fx.runs, ...fx.datasets, ...fx.projects, ...(fx.evaluations ?? [])];
	const before = new Set(lists());
	res.once('finish', () => {
		if (owner !== 'a-anna') for (const made of lists()) if (!before.has(made)) made._owner = owner;
		if (foreign && res.statusCode < 400) system.audit('research.on-behalf', me.id, { id: owner, action: `${m} ${path}`, item: b && c ? b : item?.id ?? null });
	});
	return null;
}

http.createServer(async (req, res) => {
	const url = new URL(req.url, 'http://x');
	const p = url.pathname;
	// The app and its gate cookie live below /luntu, as they do behind the gate.
	if (p === '/' || p === '/luntu') {
		res.writeHead(303, { Location: '/luntu/' });
		return res.end();
	}
	// Stand-in for the gate's sign-in (/luntu/login), only with MOCK_LOGIN=1: any account and password; a cookie marks the session.
	const signedIn = !process.env.MOCK_LOGIN || (req.headers.cookie ?? '').includes('mock=1');
	if (p === '/luntu/login') {
		if (req.method === 'POST') {
			for await (const _ of req);
			res.writeHead(303, { 'Set-Cookie': 'mock=1; Path=/luntu', Location: '/luntu/?signed-in' });
			return res.end();
		}
		res.writeHead(200, { 'Content-Type': 'text/html' });
		return res.end('<form method="post" action="/luntu/login"><label>Account <input name="account" required></label><label>Password <input type="password" name="password" required></label><button type="submit">Sign in</button></form>');
	}
	if (!p.startsWith('/luntu/')) {
		res.writeHead(404, { 'Content-Type': 'text/plain' });
		return res.end('not found');
	}
	// ?as=NAME acts as another account from now on (a cookie keeps it), for the browser walk.
	const act = system.actor(req, url);
	if (act.cookie) res.setHeader('Set-Cookie', act.cookie);
	if (!signedIn) {
		res.writeHead(303, { Location: '/luntu/login' });
		return res.end();
	}
	const inner = p.slice('/luntu'.length);
	if (!inner.startsWith('/api/')) {
		const relative = inner === '/' ? 'index.html' : inner.slice(1);
		let file = path.join(root, relative);
		if (!file.startsWith(root) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(root, 'index.html');
		res.writeHead(200, { 'Content-Type': types[path.extname(file)] ?? 'application/octet-stream' });
		return fs.createReadStream(file).pipe(res);
	}
	const chunks = [];
	for await (const c of req) chunks.push(c);
	const raw = Buffer.concat(chunks).toString();
	const body = req.headers['content-type']?.includes('json') && raw ? JSON.parse(raw) : {};
	const [, , a, b, c, d] = inner.split('/');
	const m = req.method;
	// The browser walk starts each pass from the fixtures again.
	if (a === 'mock' && b === 'restored') return (system.restored(), json(res, {}));
	if (a === 'mock' && b === 'reset') return (clearTimers(), (fx = load()), process.env.MOCK_ONLINE === '0' && (fx.online = false), system.reset(), json(res, {}));
	if (a === 'restore-status') return json(res, system.restoreStatus());
	const paused = system.paused();
	if (paused) return json(res, { error: 'Luntu is paused while an export is restored.', restoring: paused }, 503);
	if (system.isDown()) {
		res.writeHead(502, { 'Content-Type': 'text/html' });
		return res.end('<h1>502 Bad Gateway</h1>');
	}
	const me = act.account;
	if (act.ended) return json(res, {}, 401);
	const answer = system.handle(m, [a, b, c, d], url, body, me);
	if (answer) return json(res, answer[1], answer[0]);
	const refusal = research(m, inner, [a, b, c], body, me, res);
	if (refusal) return json(res, refusal[1], refusal[0]);
	if (a === 'settings') return json(res, { online: fx.online, prepare: true, sources: true });
	if (a === 'export' && b === 'options' && m === 'GET') return json(res, { quantizations: EXPORT_QUANTIZATIONS, default: 'Q8_0', template: null });
	if (a === 'gpus') return json(res, { mode: 'gpu', gpus: [{ index: 0, name: 'NVIDIA RTX 4090', total_mib: 24564, ...(fx.runs.some((x) => x.status === 'running' && isStep(x)) ? { free_mib: 8300, utilization: 93 } : { free_mib: 23650, utilization: 1 }) }], running: fx.runs.filter((x) => x.status === 'running' && isStep(x)).length /* DEMO: idle until a step runs */, queued: fx.runs.filter((x) => ['queued', 'waiting'].includes(x.status)).length, cpu: 14, memory_total_mib: 65536, memory_used_percent: 41.5 });
	const withDetail = (pr) => ({ ...pr, datasets: system.view(me, fx.datasets.filter((d) => d.project === pr.id)), runs: system.view(me, fx.runs.filter((r) => r.project === pr.id)).map((r) => ({ ...r, checkpoints: [] })) }); // runs of a project carry no checkpoints
	if (a === 'projects' && b && c === 'rename' && m === 'POST') {
		const project = fx.projects.find((p) => String(p.id) === b);
		if (!project) return json(res, { error: 'no such training' }, 404);
		const name = String(body.name ?? '').trim();
		if (!name) return json(res, { error: 'a training needs a name of up to 80 characters' }, 400);
		if (fx.projects.some((p) => p.id !== project.id && p.name === name)) return json(res, { error: 'you already have a training with this name' }, 409);
		project.name = name;
		return json(res, { ...withDetail(system.view(me, [project])[0]), stage: project.stage ?? 'train', next: '', hidden: { train: [], evaluate: [], release: [] } });
	}
	if (a === 'projects' && b && m === 'DELETE') {
		fx.projects = fx.projects.filter((x) => String(x.id) !== b);
		return json(res, { deleted: b });
	}
	if (a === 'projects') {
		if (m === 'POST' && !b) {
			if (fx.projects.some((x) => x.name === body.name)) return json(res, { error: 'you already have a training with this name' }, 400);
			const pr = { _owner: me.id, id: 'p' + (fx.projects.length + 1), name: body.name, description: body.description ?? '', stage: 'data', next: 'Upload a dataset (JSONL with messages, query and response, or text) to start.' };
			fx.projects.push(pr);
			return json(res, { ...pr, datasets: [], runs: [] }, 201);
		}
		const mine = system.view(me, fx.projects);
		if (!b) return json(res, mine.map((pr) => ({ ...pr, datasets: [], runs: [] }))); // the list carries no details
		const pr = mine.find((x) => String(x.id) === b);
		return pr ? json(res, withDetail(pr)) : json(res, { error: 'no such training' }, 404);
	}
	if (a === 'ollama' && b === 'models' && !c && m === 'GET') {
		later(() => json(res, { models: fx.ollama_models ?? [], error: null }), 600);
		return;
	}
	if (a === 'evaluations' && !b && m === 'GET') return json(res, system.view(me, fx.evaluations ?? []));
	if (a === 'checkpoints' && b === 'delete' && m === 'POST') {
		const path = typeof body.path === 'string' ? body.path : '';
		const found = (fx.checkpoints ?? []).some((c) => c.path === path)
			|| fx.runs.some((r) => (r.checkpoints ?? []).some((c) => c.path === path));
		if (!found) return json(res, { error: 'no such checkpoint' }, 404);
		fx.checkpoints = (fx.checkpoints ?? []).filter((c) => c.path !== path);
		for (const r of fx.runs) if (r.checkpoints) r.checkpoints = r.checkpoints.filter((c) => c.path !== path);
		return json(res, { deleted: path });
	}
	if (a === 'checkpoints' && b === 'evaluate' && m === 'POST') {
		const run = body.run_id === undefined ? null : fx.runs.find((r) => String(r.id) === String(body.run_id));
		if (body.run_id !== undefined && !run) return json(res, { error: 'no such training step' }, 404);
		if (!run && (!body.model || !body.base_model)) return json(res, { error: 'a model evaluation needs a model and a base model' }, 400);
		if (!body.dataset_id && !String(body.prompts ?? '').trim()) return json(res, { error: 'choose a dataset or enter prompts' }, 400);
		const data = fx.datasets.find((d) => d.id === body.dataset_id);
		// A text dataset is scored by its loss, where lower is better; every other one by its answers.
		const type = data?.format === 'text' ? 'text' : 'general_qa';
		const first = type === 'text' ? { ok: true, score: 1.62, scores: { loss: 1.62 }, samples: 5 } : { ok: true, score: 0.42, scores: { 'BLEU-1': 0.42, 'Rouge-1-F': 0.5 }, samples: 5 };
		const second = type === 'text' ? { ok: true, score: 1.94, scores: { loss: 1.94 }, samples: 5 } : { ok: true, score: 0.31, scores: { 'BLEU-1': 0.31, 'Rouge-1-F': 0.41 }, samples: 5 };
		const name = data?.name ?? 'prompts';
		const item = {
			id: nextRunId(), project: run?.project ?? null, type: 'evaluate', recipe: null, title: run ? 'Evaluate checkpoint' : 'Evaluate model',
			model: run ? run.model : body.model, datasets: [], kind: 'evaluate', repository: null, status: 'succeeded',
			progress: 1, created: new Date().toISOString(), finished: new Date().toISOString(), error: null,
			arguments: { ...(run ? { run_id: run.id, checkpoint: body.checkpoint } : { model: body.model, base_model: body.base_model }),
				models: body.models ?? ['checkpoint', 'base'], dataset_name: name, limit: body.limit ?? null },
			result: {
				evaluated: new Date().toISOString(), dataset: { name, type, limit: body.limit ?? null },
				models: { [run ? 'checkpoint' : 'model']: first, base: second },
				difference: +(first.score - second.score).toFixed(4), checkpoint: body.checkpoint ?? null, base_model: run?.model ?? body.base_model
			}
		};
		fx.evaluations ??= [];
		fx.evaluations.push(item);
		fx.runs.push(item);
		return json(res, item, 201);
	}
	if (a === 'models') {
		if (b === 'promote' && m === 'POST') {
			const run = fx.runs.find((r) => String(r.id) === String(body.run_id));
			if (!run) return json(res, { error: 'no such training step' }, 404);
			const checkpoint = [...(fx.checkpoints ?? []), ...(run.checkpoints ?? [])].find((c) => c.path === body.checkpoint && String(c.run_id ?? run.id) === String(run.id));
			if (!checkpoint) return json(res, { error: "checkpoint is not one of this training step's checkpoints" }, 404);
			const name = String(body.name ?? '').trim().toLowerCase();
			if (!/^[a-z0-9][a-z0-9._-]{0,63}$/.test(name) || name === 'hub') {
				return json(res, { error: 'the research model name must use lowercase letters, digits, dots, hyphens and underscores (up to 64 characters)' }, 400);
			}
			if (fx.models.some((x) => x.path === `/models/${name}`)) return json(res, { error: `research model ${name} already exists: choose another name` }, 409);
			const item = {
				id: nextRunId(), project: run.project ?? null, type: 'promote', recipe: null, title: `Create model ${name}`,
				model: `/models/${name}`, name, checkpoint: checkpoint.path.replace(/^\/runs\//, ''), kind: 'promote', repository: null,
				status: 'queued', progress: 0, datasets: [], checkpoints: [], attempts: 1,
				created: new Date().toISOString(), finished: null, error: null
			};
			fx.runs.push(item);
			schedulePromote(item);
			return json(res, item, 201);
		}
		if (b === 'export' && c === 'check' && m === 'POST') {
			const model = fx.models.find((x) => x.path === body.model);
			if (!model) return json(res, { error: 'no such research model' }, 404);
			const raw = body.name || model.export_name || model.name;
			const result = exportCheckResult(raw, me);
			if (result.error) return json(res, { error: result.error }, 400);
			return json(res, { model: model.path, ...result });
		}
		if (b === 'export' && !c && m === 'POST') {
			const model = fx.models.find((x) => x.path === body.model);
			if (!model) return json(res, { error: 'no such research model' }, 404);
			const result = exportCheckResult(body.name || model.export_name || model.name, me);
			if (result.error) return json(res, { error: result.error }, 400);
			if (body.template !== undefined && body.template !== null && String(body.template).trim() !== '') {
				return json(res, { error: 'A research model export converts the model directly; the MS-SWIFT template only applies to training checkpoints.' }, 400);
			}
			const options = exportOptions(body);
			if (options.error) return json(res, { error: options.error }, 400);
			if (result.reason === 'kept') return json(res, { error: `${result.name} is a kept version and cannot be replaced: choose another name.` }, 409);
			if (result.reason === 'account') return json(res, { error: `${result.name} belongs to another research account: choose another name.` }, 409);
			if (result.reason === 'other') return json(res, { error: `Ollama already has ${result.name} from another source: choose another name.` }, 409);
			const item = { id: nextRunId(), project: null, type: 'export', name: result.name, kind: 'export',
				title: `Export ${result.name}`, model: model.path, status: 'queued', progress: 0, datasets: [],
				checkpoints: [], attempts: 1, created: new Date().toISOString(), finished: null, error: null,
				quantization: options.quantization, ...(options.template ? { template: options.template } : {}) };
			fx.runs.push(item);
			scheduleExport(item);
			return json(res, item, 201);
		}
		return json(res, { models: fx.models, checkpoints: system.view(me, fx.checkpoints), ollama: fx.ollama_models ?? [], ollama_error: null });
	}
	if (a === 'ollama' && b === 'delete' && m === 'POST') {
		const name = normalizeName(body.name);
		const found = (fx.ollama_models ?? []).find((x) => x.name === name);
		if (!found) return json(res, { error: `Ollama has no model ${name}` }, 502);
		fx.ollama_models = fx.ollama_models.filter((x) => x.name !== name);
		forgetOllama(name);
		return json(res, { deleted: name });
	}
	if (a === 'ollama' && b === 'rename' && m === 'POST') {
		const from = normalizeName(body.name), to = normalizeName(body.new);
		const found = (fx.ollama_models ?? []).find((x) => x.name === from);
		if (!found) return json(res, { error: `Ollama has no model ${from}` }, 502);
		if ((fx.ollama_models ?? []).some((x) => x.name === to)) return json(res, { error: `${to} already exists in Ollama; choose another name` }, 502);
		found.name = to;
		return json(res, { renamed: from, to });
	}
	if (a === 'datasets') {
		if (m === 'POST' && b === 'import') {
			// Copies a raw file of /sources into the project: the copy is an account dataset (source "import").
			const src = fx.datasets.find((x) => x.id === body.id && x.importable);
			if (!src) return json(res, { error: 'only files of the raw sources can be imported' }, 400);
			const n = { ...src, id: 'dimp' + (fx.datasets.length + 1), project: body.project ?? null, rows: 12, format: 'messages', readonly: false, importable: false, source: 'import' };
			fx.datasets.push(n);
			return json(res, { id: n.id, rows: 12, format: 'messages', errors: [], sample: [] }, 201);
		}
		const own = b && fx.datasets.find((x) => x.id === b && !x.readonly && !x.importable);
		if (own && c === 'rename') return (own.name = body.name), json(res, own);
		if (own && m === 'DELETE') return (fx.datasets = fx.datasets.filter((x) => x !== own)), json(res, { deleted: b });
		if (c === 'generate' && m === 'POST') {
			const run = { id: nextRunId(), project: body.project ?? null, type: 'generate', kind: 'generate', title: `Generate messages from ${b}`, model: body.model, status: 'queued', progress: null, datasets: [], checkpoints: [], attempts: 1, created: new Date().toISOString(), finished: null, error: null };
			fx.runs.push(run);
			begin(run, 0.1);
			return json(res, { id: run.id, dataset: 'dgen' }, 201);
		}
		if (m === 'POST') {
			// DEMO: a host path upload becomes a valid dataset named after the file: a text corpus or messages.
			const hostPath = String(body.path ?? 'upload.jsonl');
			const stem = hostPath.split(/[\\/]/).pop().replace(/\.(jsonl?|json)$/i, '');
			const finalName = String(body.name || stem || 'dataset').trim().replace(/\s+/g, '-');
			const isText = /corpus|pt|text/i.test(finalName + ' ' + hostPath);
			const n = { id: 'd' + (fx.datasets.length + 1), name: finalName, project: body.project ?? null, rows: isText ? 18240 : 4120, format: isText ? 'text' : 'messages', readonly: false, importable: false, source: 'upload', valid: true, errors: [], missing: false, status: 'ok', created: new Date().toISOString() };
			fx.datasets.push(n);
			return json(res, { id: n.id, rows: n.rows, format: n.format, errors: [], sample: demoSample(n) }, 201);
		}
		if (!b) return json(res, system.view(me, fx.datasets));
		const d = fx.datasets.find((x) => x.id === b);
		if (!d) return json(res, { error: 'no such dataset' }, 404);
		return json(res, { ...d, ...(d.importable ? { rows: 12, format: 'messages' } : {}), ...(d.report ? { report: d.report } : {}), sample: demoSample(d) }); // DEMO: PCB sample rows
	}
	if (a === 'sources') {
		const s = fx.sources.find((x) => x.name === b);
		if (!b && m === 'POST') {
			// An uploaded archive becomes an unprepared source in the datasets volume.
			const file = /filename="([^"]*)"/.exec(raw)?.[1] ?? '';
			const name = /name="name"\r\n\r\n([^\r]*)/.exec(raw)?.[1];
			if (!/\.(tar\.gz|tgz|tar)$/i.test(file)) return json(res, { error: 'upload a .tar, .tar.gz or .tgz archive of a dataset source' }, 400);
			if (fx.sources.some((x) => x.name === name)) return json(res, { error: 'a dataset source with this name exists already' }, 409);
			const added = { name, files: 2, size: 2048, types: { pdf: 1, md: 1 }, truncated: false, mode: 'prepare', storage: 'Docker volume', prepared: null };
			fx.sources.push(added);
			return json(res, added, 201);
		}
		if (!b) return json(res, fx.sources);
		if (!s) return json(res, { error: 'no such dataset source' }, 404);
		if (!c && m === 'DELETE') {
			if (s.storage !== 'Docker volume') return json(res, { error: 'only uploaded sources can be deleted; a host folder belongs to the owner' }, 403);
			fx.sources = fx.sources.filter((x) => x !== s);
			return json(res, { deleted: s.name });
		}
		if (c === 'import' && s.mode === 'import') {
			const n = { id: 'dsrc' + (fx.datasets.length + 1), name: s.name, project: body.project ?? null, rows: 40, format: 'messages', readonly: false, importable: false, source: 'import', valid: true, errors: [], missing: false, status: 'ok' };
			fx.datasets.push(n);
			return json(res, { id: n.id, rows: 40, format: 'messages', errors: [], sample: [] }, 201);
		}
		if (c === 'prepare' && s.mode === 'prepare') {
			s.prepared = { run: 'r9', status: 'running', progress: 0.47, phase: 'Converting documents' };
			fx.runs.push({ id: 'r9', project: null, type: 'prepare', title: `Prepare ${s.name}`, repository: s.name, status: 'running', progress: 0.47, phase: 'Converting documents', failed: 2, failed_percent: 10.5, failed_total_percent: 5.0, datasets: [], checkpoints: [], attempts: 1, created: new Date().toISOString() });
			return json(res, { id: 'r9', dataset: 'dprep1' }, 201);
		}
		return json(res, { error: c === 'import' ? 'this source holds other files than JSONL: prepare it instead' : 'this source holds only JSONL files: import it instead' }, 400);
	}
	if (a === 'recipes') return json(res, fx.recipes);
	if (a === 'presets') {
		const [command, name] = [url.searchParams.get('command'), url.searchParams.get('name')];
		const others = (c, n) => (fx.presets ?? []).filter((x) => x.command !== c || x.name !== n);
		if (m === 'GET') return json(res, [...(command ? builtins(command) : []), ...(fx.presets ?? []).filter((x) => !command || x.command === command)]);
		if (BUILTIN.some(([n]) => n === (m === 'DELETE' ? name : body.name))) return json(res, { error: 'Built-in presets cannot be changed' }, 409);
		if (m === 'DELETE') return (fx.presets = others(command, name)), json(res, { deleted: name });
		const preset = { command: body.command, name: body.name, overrides: body.overrides, created: new Date().toISOString() };
		return (fx.presets = [...others(body.command, body.name), preset]), json(res, preset, 201);
	}
	if (a === 'schema') return json(res, schema);
	if (a === 'downloads') return fx.online ? json(res, { id: 'r4' }, 201) : json(res, { error: 'Downloads are off.' }, 403);
	if (a === 'runs') {
		if (b === 'plan') return json(res, plan(body));
		if (m === 'POST' && !b) {
			// A started run is added and shows as running.
			const pl = plan(body);
			if (pl.errors.length) return json(res, { error: pl.errors.join('; '), errors: pl.errors }, 400);
			const rec = fx.recipes.find((x) => x.id === body.recipe);
			const r = { id: nextRunId(), project: body.project, type: rec.command, recipe: body.recipe, title: rec.title, model: body.model, datasets: body.datasets.map((id) => ({ id, name: fx.datasets.find((x) => x.id === id)?.name ?? id })), overrides: body.overrides ?? {}, notes: '', status: 'queued', progress: null, last_loss: null, attempts: 1, created: new Date().toISOString(), finished: null, error: null, autobatch: pl.autobatch, checkpoints: [] };
			if (body.after) {
				const before = fx.runs.find((x) => x.id === String(body.after));
				Object.assign(r, { after: { run: before.id, status: before.status }, origin: { kind: 'after', run: before.id } });
				if (before.status !== 'succeeded') Object.assign(r, { status: 'waiting', progress: null, waiting: `Starts when step ${before.id} succeeds.` });
			}
			fx.runs.push(r);
			begin(r, 0.05);
			if (body.after && r.status !== 'waiting') (r.status = 'waiting'), stepEnded(fx.runs.find((x) => x.id === String(body.after)));
			return json(res, inDetail(r), 201);
		}
		if (b === 'compare') {
			const visible = system.view(me, fx.runs);
			const [x, y] = ['a', 'b'].map((k) => visible.find((r) => String(r.id) === url.searchParams.get(k)));
			if (!x || !y) return json(res, { error: 'no such run' }, 404);
			if (!isStep(x) || !isStep(y)) return json(res, { error: 'only training steps can be compared' }, 400);
			const side = (r) => {
				const cp = newestCheckpoint(r);
				return { id: r.id, title: r.title, recipe: r.recipe, status: r.status, model: r.model, datasets: r.datasets, created: r.created, finished: r.finished, notes: r.notes ?? '',
					final: { step: cp?.step ?? null, train_loss: r.last_loss ?? cp?.train_loss ?? null, token_acc: cp?.token_acc ?? null, eval: cp?.eval ?? {}, best: r.best ?? null } };
			};
			const settings = (r) => ({ ...(fx.recipes.find((q) => q.id === r.recipe)?.defaults ?? {}), ...(r.overrides ?? {}) });
			const [p1, p2] = [settings(x), settings(y)];
			const names = [...new Set([...Object.keys(p1), ...Object.keys(p2)])].filter((n) => JSON.stringify(p1[n]) !== JSON.stringify(p2[n]));
			const ids = (r) => (r.datasets ?? []).map((d) => d.id).join(',');
			return json(res, { a: side(x), b: side(y), arguments: names.map((n) => ({ name: n, a: p1[n] ?? null, b: p2[n] ?? null })),
				same: { model: x.model === y.model, datasets: ids(x) === ids(y), recipe: x.recipe === y.recipe } });
		}
		if (m === 'PATCH' && b && !c) {
			if (!fx.runs.some((r) => String(r.id) === b)) return json(res, { error: 'no such run' }, 404);
			if (typeof body.notes !== 'string' || body.notes.length > 4000) return json(res, { error: 'notes must be text of up to 4000 characters' }, 400);
			if (body.notes.includes('mock-fail')) return json(res, { error: 'the notes were not saved' }, 500);
			const stored = fx.runs.find((r) => String(r.id) === b);
			stored.notes = body.notes;
			return json(res, inDetail(stored));
		}
		// The browser walk ends a running step itself: POST api/runs/ID/mock-finish {status}.
		if (c === 'mock-finish') {
			const run = fx.runs.find((r) => String(r.id) === b);
			finishStep(run, body.status);
			return json(res, run);
		}
		if (c === 'resume' && m === 'POST') {
			const run = fx.runs.find((r) => String(r.id) === b);
			if (!run) return json(res, { error: 'no such run' }, 404);
			if (!isStep(run) || !['failed', 'cancelled'].includes(run.status)) return json(res, { error: 'only a failed or cancelled training step can be resumed' }, 409);
			const from = runCheckpoints(run).filter((x) => x.resumable).at(-1);
			if (!from) return json(res, { error: 'the run has no checkpoint with optimizer state to resume from; repeat it instead' }, 409);
			const copy = { ...run, id: nextRunId(), status: 'queued', progress: null, error: null, finished: null, checkpoints: [], notes: '', best: null, created: new Date().toISOString(), origin: { kind: 'resume', run: run.id, checkpoint: from.path, step: from.step } };
			fx.runs.push(copy);
			begin(copy, 0.4);
			return json(res, inDetail(copy), 201);
		}
		if (!b) return json(res, system.view(me, url.searchParams.has('project') ? fx.runs.filter((r) => String(r.project) === url.searchParams.get('project')) : fx.runs).map((r) => ({ ...r, checkpoints: [] })));
		if (c === 'events') return events(req, res, b);
		if (c === 'export') {
			const r = fx.runs.find((x) => String(x.id) === b);
			if (!r) return json(res, { error: 'no such run' }, 404);
			if (m === 'GET' && !d) {
				const checkpoint = resultCheckpoint(r);
				if (!checkpoint) return json(res, { error: 'the run has no checkpoint yet' }, 404);
				return json(res, { checkpoint: checkpoint.path, name: defaultExportName(r), rule: checkpoint.best ? 'best' : 'last' });
			}
			if (m === 'POST' && d === 'check') {
				const result = exportCheckResult(body.name, me);
				if (result.error) return json(res, { error: result.error }, 400);
				return json(res, result);
			}
			if (m === 'POST' && !d) {
				const available = runCheckpoints(r);
				const checkpoint = body.checkpoint
					? available.find((c) => c.path === body.checkpoint)
					: resultCheckpoint(r);
				if (!checkpoint) return json(res, { error: body.checkpoint ? 'checkpoint is not one of this run\'s checkpoints' : 'the run has no checkpoint yet' }, 404);
				const result = exportCheckResult(body.name ?? defaultExportName(r), me);
				if (result.error) return json(res, { error: result.error }, 400);
				const options = exportOptions(body);
				if (options.error) return json(res, { error: options.error }, 400);
				if (result.reason === 'kept') return json(res, { error: `${result.name} is a kept version, which no export replaces. Choose another name.` }, 409);
				if (result.reason === 'account') return json(res, { error: `${result.name} belongs to another research account: choose another name.` }, 409);
				if (result.reason === 'other') return json(res, { error: `Ollama already has ${result.name}, which is not the model of an earlier export. Choose another name.` }, 409);
				const item = {
					id: nextRunId(), project: r.project ?? null, type: 'export', name: result.name,
					checkpoint: checkpoint.path.replace(/^\/runs\//, ''), kind: 'export', title: `Export ${result.name}`,
					status: 'queued', progress: 0, datasets: [], checkpoints: [], attempts: 1,
					created: new Date().toISOString(), finished: null, error: null,
					quantization: options.quantization, ...(options.template ? { template: options.template } : {})
				};
				fx.runs.push(item);
				scheduleExport(item);
				return json(res, item, 201);
			}
			return json(res, { error: 'Not found.' }, 404);
		}
		if (c === 'repeat' && m === 'POST') {
			const r = fx.runs.find((x) => String(x.id) === b);
			if (!r) return json(res, { error: 'no such run' }, 404);
			if (!['succeeded', 'failed', 'cancelled'].includes(r.status)) return json(res, { error: 'only a finished, failed or cancelled step can be repeated' }, 409);
			const parked = isStep(r) && r.after && !r.result && r.model === '@result';
			if (parked) {
				const after = fx.runs.find((x) => String(x.id) === String(body.after ?? r.after.run));
				if (!after || !(ACTIVE.includes(after.status) || after.status === 'succeeded')) return json(res, { error: `the step ${body.after ?? r.after.run} that this one waited for ${after?.status ?? 'is gone'}: repeat that step and pass the new run as after` }, 409);
				const again = { ...r, id: nextRunId(), status: 'waiting', progress: null, finished: null, error: null, created: new Date().toISOString(),
					after: { run: after.id, status: after.status }, origin: { kind: 'after', run: after.id }, waiting: `Starts when step ${after.id} succeeds.` };
				fx.runs.push(again);
				if (after.status === 'succeeded') stepEnded(after);
				return json(res, again, 201);
			}
			if (body.after !== undefined) return json(res, { error: 'only a step that never started can wait for another one; repeat it without after' }, 400);
			const copy = { ...r, id: nextRunId(), status: 'queued', progress: 0, phase: '', finished: null, error: null, created: new Date().toISOString(), ...(isStep(r) ? { checkpoints: [], best: null, notes: '', origin: { kind: 'repeat', run: r.id, job: r.id } } : {}) };
			fx.runs.push(copy);
			return json(res, inDetail(copy), 201);
		}
		if (c === 'cancel') {
			const r = fx.runs.find((x) => x.id === b);
			if (!r) return json(res, { error: 'no such run' }, 404);
			const needed = { download: 'm.download', export: 'r.publish' }[r.type] ?? 'r.run';
			if (!me.permissions.includes(needed)) return json(res, { error: `This account lacks the permission "${needed}".` }, 403);
			if (!ACTIVE.includes(r.status)) return json(res, { error: `the run is ${r.status}` }, 409);
			r.status = 'cancelled';
			r.finished = new Date().toISOString();
			stepEnded(r);
			return json(res, inDetail(r));
		}
		if (m === 'DELETE' && fx.runs.some((x) => String(x.id) === b && x.status === 'waiting')) return json(res, { error: 'cancel the waiting step first' }, 409);
		if (m === 'DELETE') {
			fx.runs = fx.runs.filter((x) => String(x.id) !== b);
			fx.evaluations = (fx.evaluations ?? []).filter((x) => String(x.id) !== b);
			return json(res, { deleted: b });
		}
		const r = system.view(me, fx.runs).find((x) => String(x.id) === b);
		return r ? json(res, inDetail(r)) : json(res, { error: 'no such run' }, 404);
	}
	json(res, { error: 'Not found.' }, 404);
}).listen(port, '127.0.0.1', () => console.log(`Luntu mock on http://127.0.0.1:${port}`));
