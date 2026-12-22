// Development only: serves build/ and a fake /api from mock/fixtures.json on http://127.0.0.1:8787.
// Mirrors the routes and shapes of docker/luntu/luntu/app.py (ids are strings, errors are {error}). Not part of the build and never shipped. Usage: npm run build && npm run mock  (MOCK_ONLINE=0 turns downloads off, MOCK_LOGIN=1 adds the gate sign-in stub)
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createSystem } from './system.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(here, '..', 'build');
const load = () => JSON.parse(fs.readFileSync(path.join(here, 'fixtures.json'), 'utf8'));
let fx = load();
const port = Number(process.env.PORT ?? 8787);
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
		fx.ollama_models.push({ name: normalized, digest: '0'.repeat(64), size: 531067968,
			modified_at: new Date().toISOString(), family: 'qwen2', parameter_size: '0.5B', quantization_level: 'Q8_0' });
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
const defaultExportName = (run) => {
	const project = fx.projects.find((p) => String(p.id) === String(run?.project));
	const source = String(run?.model ?? '').split('/').filter(Boolean).pop() ?? '';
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
		[300, { status: 'running', progress: 0.08, phase: 'Preparing export' }],
		[1200, { status: 'running', progress: 0.35, phase: 'Converting to GGUF' }],
		[2100, { status: 'running', progress: 0.7, phase: 'Registering in Ollama' }],
		[3000, { status: 'running', progress: 0.92, phase: 'Saving export' }],
		[3600, { status: 'succeeded', progress: 1, phase: '', finished: new Date().toISOString() }]
	];
	for (const [ms, patch] of steps) later(() => {
		const current = fx.runs.find((item) => String(item.id) === String(run.id));
		if (!current) return;
		Object.assign(current, patch);
		if (patch.status === 'succeeded') recordExport(current.name, current);
	}, ms);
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

// The worker's path of a dataset, as app.py hands it to the job (below /datasets).
const workerPath = (d) => (d.source === 'samples' ? `/datasets/samples/${d.name}` : d.source === 'downloads' ? `/datasets/hub/${d.name}` : `/datasets/accounts/${d.id}/data.jsonl`);

function plan(b) {
	const r = fx.recipes.find((x) => x.id === b.recipe);
	const o = b.overrides ?? {};
	const errors = [];
	if (!r) errors.push('Unknown recipe.');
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
	if (!fx.models.some((m) => m.path === b.model && m.readable) && !fx.checkpoints.some((c) => c.path === b.model)) errors.push(`model ${b.model} is not available: not listed`);
	for (const k of Object.keys(o)) if (schema.refused.includes(k)) errors.push(`${k} is refused`);
	const v = fx.datasets.find((x) => x.id === String(b.val_dataset));
	if (b.val_dataset && !v) errors.push('no such dataset');
	else if (v?.importable) errors.push(`import ${v.name} first`);
	else if (v && v.status !== 'ok') errors.push(`dataset ${v.name} has errors: ${v.errors[0]}`);
	const nproc = o.NPROC_PER_NODE ?? 1;
	const pd = o.per_device_train_batch_size ?? 4;
	const ga = o.gradient_accumulation_steps ?? 8;
	const { global_batch_size, ...defaults } = r?.defaults ?? {};
	const args = { model: b.model, dataset: chosen.map((d, i) => (d ? (d.importable ? `/datasets/accounts/dimportedcopy${i}/data.jsonl` : workerPath(d)) : String(ids[i]))), ...defaults, ...(v && !v.importable ? { val_dataset: [workerPath(v)], split_dataset_ratio: 0, eval_use_evalscope: true } : {}), per_device_train_batch_size: pd, gradient_accumulation_steps: ga, output_dir: '/out', ...o };
	delete args.NPROC_PER_NODE;
	delete args.global_batch_size;
	const yaml = Object.entries(args).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join('\n') + '\n';
	return { arguments: args, yaml, errors, autobatch: { nproc, per_device_batch: pd, grad_accum: ga, global_batch: nproc * pd * ga, estimate_mib: 15800, reason: 'GPU 0 has 23.1 GiB free; a 4B model with LoRA at length 2048 needs about 15.4 GiB at batch 4, keeping the recipe global batch of 32.' } };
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
		const phases = [['Preparing export', 0.08], ['Converting to GGUF', 0.35], ['Registering in Ollama', 0.7], ['Saving export', 0.92]];
		send('status', { status: 'running', progress: run.progress ?? 0.02, phase: run.phase ?? 'Preparing export' });
		let i = 0;
		const t = setInterval(() => {
			if (i < phases.length) {
				send('status', { status: 'running', progress: phases[i][1], phase: phases[i][0] });
				send('log', { lines: [`[${phases[i][0].toLowerCase()}]`] });
				i++;
			} else {
				send('status', { status: 'succeeded', progress: 1 });
				clearInterval(t);
				res.end();
			}
		}, 700);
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
	const done = run.status !== 'running';
	const n = done ? 150 : 40;
	send('status', { status: 'running', progress: 0 });
	send('log', { lines: ['[INFO:swift] swift version: 4.0.2', 'run sh: swift sft --model /models/' + 'Qwen3-4B-Instruct-2507-extra-long-folder-name/'.repeat(8) + 'weights --output_dir /runs/luntu/anna/pcb-assistant/r2', '[INFO:swift] Loading the model ...'] });
	for (let s = 1; s <= n; s++) {
		send('log', { lines: [logLine(s)] });
		send('metric', metric(s));
	}
	if (done) {
		send('status', { status: run.status, progress: 1 });
		return res.end();
	}
	let s = n;
	const t = setInterval(() => {
		s++;
		send('log', { lines: [logLine(s)] });
		send('metric', { ...metric(s), progress: Math.min(s / 150, 1) });
		if (s >= 150) { send('status', { status: 'succeeded', progress: 1 }); clearInterval(t); res.end(); }
	}, 600);
	req.on('close', () => clearInterval(t));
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
			res.writeHead(303, { 'Set-Cookie': 'mock=1; Path=/luntu', Location: '/luntu/' });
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
	if (a === 'mock' && b === 'reset') return (clearTimers(), (fx = load()), process.env.MOCK_ONLINE === '0' && (fx.online = false), system.reset(), json(res, {}));
	if (a === 'restore-status') return json(res, system.restoreStatus());
	const paused = system.paused();
	if (paused) return json(res, { error: 'Luntu is paused while an export is restored.', restoring: paused }, 503);
	if (system.isDown()) {
		res.writeHead(502, { 'Content-Type': 'text/html' });
		return res.end('<h1>502 Bad Gateway</h1>');
	}
	const me = act.account;
	const answer = system.handle(m, [a, b, c, d], url, body, me);
	if (answer) return json(res, answer[1], answer[0]);
	if (a === 'settings') return json(res, { online: fx.online, prepare: true, sources: true });
	if (a === 'export' && b === 'options' && m === 'GET') return json(res, { quantizations: EXPORT_QUANTIZATIONS, default: 'Q8_0', template: null });
	if (a === 'gpus') return json(res, { mode: 'gpu', gpus: [{ index: 0, name: 'NVIDIA RTX 4090', total_mib: 24564, free_mib: 7100, utilization: 93 }], running: 1, queued: 0, cpu: 14, memory_total_mib: 65536, memory_used_percent: 41.5 });
	if (a === 'projects') {
		if (m === 'POST') {
			if (fx.projects.some((x) => x.name === body.name)) return json(res, { error: 'you already have a training with this name' }, 400);
			const pr = { _owner: me.id, id: 'p' + (fx.projects.length + 1), name: body.name, description: body.description ?? '', stage: 'data', next: 'Upload a dataset (JSONL with messages, query and response, or text) to start.' };
			fx.projects.push(pr);
			return json(res, { ...pr, datasets: [], runs: [] }, 201);
		}
		const withDetail = (pr) => ({ ...pr, datasets: system.view(me, fx.datasets).filter((d) => d.project === pr.id), runs: system.view(me, fx.runs).filter((r) => r.project === pr.id).map((r) => ({ ...r, checkpoints: [] })) }); // runs of a project carry no checkpoints
		const mine = system.view(me, fx.projects);
		if (!b) return json(res, mine.map((pr) => ({ ...pr, datasets: [], runs: [] }))); // the list carries no details
		const pr = mine.find((x) => String(x.id) === b);
		return pr ? json(res, withDetail(pr)) : json(res, { error: 'no such training' }, 404);
	}
	if (a === 'ollama' && b === 'models' && !c && m === 'GET') {
		later(() => json(res, { models: fx.ollama_models ?? [], error: null }), 600);
		return;
	}
	if (a === 'projects' && b && c === 'rename' && m === 'POST') {
		const project = fx.projects.find((p) => String(p.id) === b);
		if (!project) return json(res, { error: 'no such training' }, 404);
		const name = String(body.name ?? '').trim();
		if (!name) return json(res, { error: 'a training needs a name of up to 80 characters' }, 400);
		if (fx.projects.some((p) => p.id !== project.id && p.name === name)) return json(res, { error: 'you already have a training with this name' }, 409);
		project.name = name;
		return json(res, { ...project, stage: project.stage ?? 'train', next: '', datasets: [], runs: [], hidden: { train: [], evaluate: [], release: [] } });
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
		const run = fx.runs.find((r) => String(r.id) === String(body.run_id));
		if (!run) return json(res, { error: 'no such training step' }, 404);
		const item = {
			id: nextRunId(), project: run.project ?? null, type: 'evaluate', recipe: null, title: 'Evaluate checkpoint',
			model: run.model, datasets: [], kind: 'evaluate', repository: null, status: 'succeeded',
			progress: 1, created: new Date().toISOString(), finished: new Date().toISOString(), error: null,
			arguments: { run_id: run.id, checkpoint: body.checkpoint, models: body.models ?? ['checkpoint', 'base'],
				dataset_name: body.dataset_id ? 'ferry-qa.jsonl' : 'prompts', limit: body.limit ?? null },
			result: {
				evaluated: new Date().toISOString(),
				dataset: { name: body.dataset_id ? 'ferry-qa.jsonl' : 'prompts', type: 'general_qa', limit: body.limit ?? null },
				models: {
					checkpoint: { ok: true, score: 0.42, scores: { 'BLEU-1': 0.42, 'Rouge-1-F': 0.5 }, samples: 5 },
					base: { ok: true, score: 0.31, scores: { 'BLEU-1': 0.31, 'Rouge-1-F': 0.41 }, samples: 5 }
				},
				difference: 0.11, checkpoint: body.checkpoint, base_model: run.model ?? null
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
		if (m === 'POST') {
			const n = { id: 'd' + (fx.datasets.length + 1), name: 'qa', project: null, rows: 1200, format: 'messages', readonly: false, importable: false, source: 'upload', valid: false, errors: ['row 17: "messages" must be a list'], missing: false, status: 'invalid' };
			fx.datasets.push(n);
			return json(res, { id: n.id, rows: 1200, format: 'messages', errors: n.errors, sample: [{ messages: [{ role: 'user', content: 'Hello' }, { role: 'assistant', content: 'Hi' }] }] }, 201);
		}
		if (!b) return json(res, system.view(me, fx.datasets));
		const d = fx.datasets.find((x) => x.id === b);
		if (!d) return json(res, { error: 'no such dataset' }, 404);
		return json(res, { ...d, ...(d.importable ? { rows: 12, format: 'messages' } : {}), ...(d.report ? { report: d.report } : {}), sample: [{ messages: [{ role: 'user', content: 'What is the minimum trace width?' }, { role: 'assistant', content: 'It depends on the current and the copper weight.' }] }] });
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
		if (m === 'GET') return json(res, (fx.presets ?? []).filter((x) => !command || x.command === command));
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
			const r = { id: nextRunId(), project: body.project, type: rec.command, recipe: body.recipe, title: rec.title, model: body.model, datasets: body.datasets.map((id) => ({ id, name: fx.datasets.find((x) => x.id === id)?.name ?? id })), status: 'running', progress: 0.05, last_loss: null, attempts: 1, created: new Date().toISOString(), finished: null, error: null, autobatch: pl.autobatch, checkpoints: [] };
			fx.runs.push(r);
			return json(res, r, 201);
		}
		if (!b) return json(res, system.view(me, url.searchParams.has('project') ? fx.runs.filter((r) => String(r.project) === url.searchParams.get('project')) : fx.runs));
		if (c === 'events') return events(req, res, b);
		if (c === 'export') {
			const r = fx.runs.find((x) => String(x.id) === b);
			if (!r) return json(res, { error: 'no such run' }, 404);
			if (m === 'GET' && !d) {
				const checkpoint = newestCheckpoint(r);
				if (!checkpoint) return json(res, { error: 'the run has no checkpoint yet' }, 404);
				return json(res, { checkpoint: checkpoint.path, name: defaultExportName(r) });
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
					: newestCheckpoint(r);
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
			const copy = { ...r, id: nextRunId(), status: 'queued', progress: 0, phase: '', finished: null, error: null, created: new Date().toISOString() };
			fx.runs.push(copy);
			return json(res, copy, 201);
		}
		if (c === 'cancel') {
			const r = fx.runs.find((x) => x.id === b);
			if (!r) return json(res, { error: 'no such run' }, 404);
			if (!['queued', 'running', 'retrying'].includes(r.status)) return json(res, { error: `the run is ${r.status}` }, 409);
			r.status = 'cancelled';
			return json(res, r);
		}
		const r = system.view(me, fx.runs).find((x) => String(x.id) === b);
		return r ? json(res, r) : json(res, { error: 'no such run' }, 404);
	}
	json(res, { error: 'Not found.' }, 404);
}).listen(port, '127.0.0.1', () => console.log(`Luntu mock on http://127.0.0.1:${port}`));
