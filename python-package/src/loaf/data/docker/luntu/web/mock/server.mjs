// Development only: serves build/ and a fake /api from mock/fixtures.json on http://127.0.0.1:8787.
// Not part of the build and never shipped. Usage: npm run build && npm run mock  (MOCK_ONLINE=0 turns downloads off, MOCK_LOGIN=1 adds the gate sign-in stub)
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

function plan(b) {
	const r = fx.recipes.find((x) => x.id === b.recipe);
	const o = b.overrides ?? {};
	const errors = [];
	if (!r) errors.push('Unknown recipe.');
	for (const k of Object.keys(o)) if (schema.refused.includes(k)) errors.push(`Argument "${k}" is refused.`);
	const nproc = o.NPROC_PER_NODE ?? 1;
	const pd = o.per_device_train_batch_size ?? 4;
	const ga = o.gradient_accumulation_steps ?? 8;
	const args = { model: b.model, dataset: [String(b.dataset)], ...(r?.defaults ?? {}), per_device_train_batch_size: pd, gradient_accumulation_steps: ga, output_dir: '/out', ...o };
	delete args.NPROC_PER_NODE;
	const yaml = Object.entries(args).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join('\n') + '\n';
	return { arguments: args, yaml, errors, autobatch: { nproc, per_device_batch: pd, grad_accum: ga, global_batch: nproc * pd * ga, estimate_mib: 15800, reason: 'GPU 0 has 23.1 GiB free; a 4B model with LoRA at length 2048 needs about 15.4 GiB at batch 4, keeping the recipe global batch of 32.' } };
}

// A fake run: replays 40 steps, then ticks one step every 600 ms.
function events(req, res, id) {
	res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' });
	const run = fx.runs.find((r) => String(r.id) === id);
	const send = (ev, data) => res.write(`event: ${ev}\ndata: ${JSON.stringify(data)}\n\n`);
	const metric = (s) => ({ step: s * 5, epoch: +(s / 100).toFixed(2), loss: +(2.6 * Math.exp(-s / 38) + 1.2 + Math.sin(s) * 0.03).toFixed(4), lr: 1e-4 * (1 - s / 150), ...(s % 20 === 0 && s ? { eval: { eval_loss: +(2.7 * Math.exp(-s / 40) + 1.3).toFixed(4) } } : {}) });
	const logLine = (s) => `{'loss': ${metric(s).loss}, 'grad_norm': 0.9, 'learning_rate': ${metric(s).lr.toExponential(3)}, 'epoch': ${metric(s).epoch}, 'global_step/max_steps': '${s * 5}/${150 * 5}'}`;
	if (!run) return res.end();
	const done = run.status !== 'running';
	const n = done ? 150 : 40;
	send('status', { status: done ? 'running' : 'running', progress: 0 });
	send('log', ['[INFO:swift] swift version: 4.0.2', '[INFO:swift] Loading the model ...']);
	for (let s = 1; s <= n; s++) {
		send('log', [logLine(s)]);
		send('metric', metric(s));
	}
	if (done) {
		send('status', { status: run.status, progress: 1 });
		return res.end();
	}
	let s = n;
	const t = setInterval(() => {
		s++;
		send('log', [logLine(s)]);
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
			const pr = { id: fx.projects.length + 1, name: body.name, description: body.description, stage: 'data', next: 'Upload a dataset.' };
			fx.projects.push(pr);
			return json(res, pr, 201);
		}
		const withDetail = (pr) => ({ ...pr, datasets: fx.datasets.filter((d) => d.project === pr.id), runs: fx.runs.filter((r) => r.project === pr.id) });
		if (!b) return json(res, fx.projects.map(withDetail));
		const pr = fx.projects.find((x) => String(x.id) === b);
		return pr ? json(res, withDetail(pr)) : json(res, { error: 'No such project.' }, 404);
	}
	if (a === 'models') return json(res, { models: fx.models, checkpoints: fx.checkpoints });
	if (a === 'datasets') {
		if (m === 'POST') return json(res, { id: 'd9', rows: 1200, format: 'messages', errors: ['row 17: "messages" must be a list'], sample: [{ messages: [{ role: 'user', content: 'Hello' }, { role: 'assistant', content: 'Hi' }] }] });
		if (!b) return json(res, fx.datasets);
		const d = fx.datasets.find((x) => x.id === b);
		return json(res, { ...d, sample: [{ messages: [{ role: 'user', content: 'What is the minimum trace width?' }, { role: 'assistant', content: 'It depends on the current and the copper weight.' }] }] });
	}
	if (a === 'recipes') return json(res, fx.recipes);
	if (a === 'schema') return json(res, schema);
	if (a === 'downloads') return fx.online ? json(res, { id: 'r4' }, 202) : json(res, { error: 'Downloads are off.' }, 403);
	if (a === 'runs') {
		if (b === 'plan') return json(res, plan(body));
		if (m === 'POST' && !b) {
			// A started run is added and shows as running.
			const r = { id: 'r' + (fx.runs.length + 1), project: body.project, type: 'sft', recipe: body.recipe, title: fx.recipes.find((x) => x.id === body.recipe)?.title, model: body.model, dataset: body.dataset, status: 'running', progress: 0.05, attempts: 1, overrides: body.overrides, created: new Date().toISOString(), autobatch: plan(body).autobatch, checkpoints: [] };
			fx.runs.push(r);
			return json(res, r, 201);
		}
		if (!b) return json(res, url.searchParams.has('project') ? fx.runs.filter((r) => String(r.project) === url.searchParams.get('project')) : fx.runs);
		if (c === 'events') return events(req, res, b);
		if (c === 'export') return json(res, { command: 'loaf research export ui/luntu/anna/pcb-assistant/r1/checkpoint-300 --as pcb-assistant' });
		if (c === 'cancel') return json(res, {});
		const r = fx.runs.find((x) => String(x.id) === b);
		return r ? json(res, r) : json(res, { error: 'No such run.' }, 404);
	}
	json(res, { error: 'Not found.' }, 404);
}).listen(port, '127.0.0.1', () => console.log(`Luntu mock on http://127.0.0.1:${port}`));
