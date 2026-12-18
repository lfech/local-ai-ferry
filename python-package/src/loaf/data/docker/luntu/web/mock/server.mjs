// Development only: serves build/ and a fake /api from mock/fixtures.json on http://127.0.0.1:8787.
// Mirrors the routes and shapes of docker/luntu/luntu/app.py (ids are strings, errors are {error}). Not part of the build and never shipped. Usage: npm run build && npm run mock  (MOCK_ONLINE=0 turns downloads off, MOCK_LOGIN=1 adds the gate sign-in stub)
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(here, '..', 'build');
const fx = JSON.parse(fs.readFileSync(path.join(here, 'fixtures.json'), 'utf8'));
const port = Number(process.env.PORT ?? 8787);
if (process.env.MOCK_ONLINE === '0') fx.online = false;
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
	const d = fx.datasets.find((x) => x.id === String(b.dataset));
	if (!d) errors.push('no such dataset');
	else if (d.status !== 'ok') errors.push(`dataset ${d.name} has errors: ${d.errors[0]}`);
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
	const args = { model: b.model, dataset: [d ? (d.importable ? '/datasets/accounts/dimportedcopy/data.jsonl' : workerPath(d)) : String(b.dataset)], ...defaults, ...(v && !v.importable ? { val_dataset: [workerPath(v)], split_dataset_ratio: 0, eval_use_evalscope: true } : {}), per_device_train_batch_size: pd, gradient_accumulation_steps: ga, output_dir: '/out', ...o };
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
	const metric = (s) => ({ step: s * 5, epoch: +(s / 100).toFixed(2), loss: +(2.6 * Math.exp(-s / 38) + 1.2 + Math.sin(s) * 0.03).toFixed(4), lr: 1e-4 * (1 - s / 150), ...(String(run?.id) === 'r2' ? { memory_gib: s >= 20 ? 25.5 : 12.0 } : {}), ...(s % 20 === 0 && s ? { eval: { loss: +(2.7 * Math.exp(-s / 40) + 1.3).toFixed(4) } } : {}) });
	const logLine = (s) => `{'loss': ${metric(s).loss}, 'grad_norm': 0.9, 'learning_rate': ${metric(s).lr.toExponential(3)}, 'epoch': ${metric(s).epoch}, 'global_step/max_steps': '${s * 5}/${150 * 5}'}`;
	if (!run) return res.end();
	const done = run.status !== 'running';
	const n = done ? 150 : 40;
	send('status', { status: 'running', progress: 0 });
	send('log', { lines: ['[INFO:swift] swift version: 4.0.2', '[INFO:swift] Loading the model ...'] });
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
	// Stand-in for the gate's sign-in (/loaf/login), only with MOCK_LOGIN=1: any account and password; a cookie marks the session.
	const signedIn = !process.env.MOCK_LOGIN || (req.headers.cookie ?? '').includes('mock=1');
	if (p === '/loaf/login') {
		if (req.method === 'POST') {
			for await (const _ of req);
			res.writeHead(303, { 'Set-Cookie': 'mock=1; Path=/', Location: '/' });
			return res.end();
		}
		res.writeHead(200, { 'Content-Type': 'text/html' });
		return res.end('<form method="post" action="/loaf/login"><label>Account <input name="account" required></label><label>Password <input type="password" name="password" required></label><button type="submit">Sign in</button></form>');
	}
	if (p === '/' && !signedIn) {
		res.writeHead(303, { Location: '/loaf/login' });
		return res.end();
	}
	if (!p.startsWith('/api/')) {
		let file = path.join(root, p === '/' ? 'index.html' : p);
		if (!file.startsWith(root) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(root, 'index.html');
		res.writeHead(200, { 'Content-Type': types[path.extname(file)] ?? 'application/octet-stream' });
		return fs.createReadStream(file).pipe(res);
	}
	const chunks = [];
	for await (const c of req) chunks.push(c);
	const raw = Buffer.concat(chunks).toString();
	const body = req.headers['content-type']?.includes('json') && raw ? JSON.parse(raw) : {};
	const [, , a, b, c] = p.split('/');
	const m = req.method;
	if (a === 'me') return json(res, { account: fx.account });
	if (a === 'settings') return json(res, { online: fx.online });
	if (a === 'gpus') return json(res, { mode: 'gpu', gpus: [{ index: 0, name: 'NVIDIA RTX 4090', total_mib: 24564, free_mib: 7100 }], running: 1, queued: 0 });
	if (a === 'projects') {
		if (m === 'POST') {
			if (fx.projects.some((x) => x.name === body.name)) return json(res, { error: 'you already have a project with this name' }, 400);
			const pr = { id: 'p' + (fx.projects.length + 1), name: body.name, description: body.description ?? '', stage: 'data', next: 'Upload a dataset (JSONL with messages, query and response, or text) to start.' };
			fx.projects.push(pr);
			return json(res, { ...pr, datasets: [], runs: [] }, 201);
		}
		const withDetail = (pr) => ({ ...pr, datasets: fx.datasets.filter((d) => d.project === pr.id), runs: fx.runs.filter((r) => r.project === pr.id).map((r) => ({ ...r, checkpoints: [] })) }); // runs of a project carry no checkpoints
		if (!b) return json(res, fx.projects.map((pr) => ({ ...pr, datasets: [], runs: [] }))); // the list carries no details
		const pr = fx.projects.find((x) => String(x.id) === b);
		return pr ? json(res, withDetail(pr)) : json(res, { error: 'no such project' }, 404);
	}
	if (a === 'models') return json(res, { models: fx.models, checkpoints: fx.checkpoints });
	if (a === 'datasets') {
		if (m === 'POST' && b === 'import') {
			// Copies a raw file of /data into the project: the copy is an account dataset (source "import").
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
		if (!b) return json(res, fx.datasets);
		const d = fx.datasets.find((x) => x.id === b);
		if (!d) return json(res, { error: 'no such dataset' }, 404);
		return json(res, { ...d, ...(d.importable ? { rows: 12, format: 'messages' } : {}), sample: [{ messages: [{ role: 'user', content: 'What is the minimum trace width?' }, { role: 'assistant', content: 'It depends on the current and the copper weight.' }] }] });
	}
	if (a === 'recipes') return json(res, fx.recipes);
	if (a === 'schema') return json(res, schema);
	if (a === 'downloads') return fx.online ? json(res, { id: 'r4' }, 201) : json(res, { error: 'Downloads are off.' }, 403);
	if (a === 'runs') {
		if (b === 'plan') return json(res, plan(body));
		if (m === 'POST' && !b) {
			// A started run is added and shows as running.
			const pl = plan(body);
			if (pl.errors.length) return json(res, { error: pl.errors.join('; '), errors: pl.errors }, 400);
			const rec = fx.recipes.find((x) => x.id === body.recipe);
			const r = { id: 'r' + (fx.runs.length + 1), project: body.project, type: rec.command, recipe: body.recipe, title: rec.title, model: body.model, dataset: String(body.dataset), status: 'running', progress: 0.05, last_loss: null, attempts: 1, created: new Date().toISOString(), finished: null, error: null, autobatch: pl.autobatch, checkpoints: [] };
			fx.runs.push(r);
			return json(res, r, 201);
		}
		if (!b) return json(res, url.searchParams.has('project') ? fx.runs.filter((r) => String(r.project) === url.searchParams.get('project')) : fx.runs);
		if (c === 'events') return events(req, res, b);
		if (c === 'export') return json(res, { command: 'loaf research export luntu/anna/p1/r1/checkpoint-300 --as pcb-assistant-pt-lora', checkpoint: '/runs/luntu/anna/p1/r1/checkpoint-300' });
		if (c === 'cancel') {
			const r = fx.runs.find((x) => x.id === b);
			if (!r) return json(res, { error: 'no such run' }, 404);
			if (!['queued', 'running', 'retrying'].includes(r.status)) return json(res, { error: `the run is ${r.status}` }, 409);
			r.status = 'cancelled';
			return json(res, r);
		}
		const r = fx.runs.find((x) => String(x.id) === b);
		return r ? json(res, r) : json(res, { error: 'no such run' }, 404);
	}
	json(res, { error: 'Not found.' }, 404);
}).listen(port, '127.0.0.1', () => console.log(`Luntu mock on http://127.0.0.1:${port}`));
