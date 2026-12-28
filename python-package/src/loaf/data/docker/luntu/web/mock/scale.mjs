// POST /api/mock/scale fills the fixtures as after a year of work: many trainings, steps, checkpoints, datasets, models,
// evaluations, exports and commands. It shows whether the lists of a page stay below its work and stay usable.
const day = (n, hour = 9) => new Date(Date.UTC(2026, 11, 18, hour) - n * 86400000).toISOString().replace('.000', '');
const TOPICS = ['pcb', 'vhdl', 'datasheet', 'support', 'legal', 'recipes', 'firmware', 'meeting'];
const digest = (n) => n.toString(16).padStart(8, '0').repeat(8);

export function scale(fx, sys) {
	const evaluations = (fx.evaluations ??= []);
	for (let i = 0; i < 44; i++) {
		const id = `ps${i}`;
		const name = `${TOPICS[i % TOPICS.length]}-assistant-${String(i + 1).padStart(2, '0')}`;
		fx.projects.push({ id, name, description: '', stage: ['data', 'train', 'evaluate', 'release'][i % 4], next: 'Continue.', created: day(i) });
		fx.datasets.push({ readonly: false, importable: false, valid: true, errors: [], missing: false, status: i % 11 === 5 ? 'invalid' : 'ok',
			id: `ds${i}`, name: `${name}-qa v${1 + (i % 3)}`, project: id, rows: 400 + i * 137, format: i % 3 ? 'messages' : 'text', source: i % 4 ? 'upload' : 'generate' });
		for (let s = 0; s < 3; s++) {
			const run = `rs${i}x${s}`;
			const failed = i % 7 === 3 && s === 2;
			const model = i % 2 ? '/models/Qwen3-4B' : '/models/qwen2.5-0.5b-instruct';
			// One step was scored again and again: 24 checkpoints, 40 evaluations.
			const busy = i === 2 && s === 2;
			const checkpoints = failed ? [] : Array.from({ length: busy ? 24 : 4 }, (_, k) => k + 1).map((n) => ({
				path: `/runs/luntu/anna/${name}/${run}/checkpoint-${n * 100}`, run_id: run, step: n * 100, epoch: n / 2, train_loss: busy ? 0.7 + 1.5 * Math.exp(-n / 7) : 2.2 - n * 0.2 - s * 0.05,
				lr: 5e-5, grad_norm: 1.4, token_acc: 0.6 + n * 0.05, eval: busy ? { loss: 1.2 + 0.004 * (n - 17) ** 2, token_acc: 0.8 - 0.001 * (n - 17) ** 2 } : { loss: 2.3 - n * 0.18, token_acc: 0.58 + n * 0.05 }, eval_step: n * 100, best: n === (busy ? 17 : 4), resumable: true
			}));
			fx.runs.push({ id: run, project: id, type: s ? 'sft' : 'pt', recipe: s ? 'sft-lora' : 'pt-lora', title: s ? 'Fine-tuning (SFT, LoRA)' : 'Continued pre-training (LoRA)',
				model, datasets: [{ id: `ds${i}`, name: `${name}-qa` }], status: failed ? 'failed' : 'succeeded', last_loss: 1.4 + s / 10, attempts: 1, created: day(i, 8 + s), autobatch: null,
				checkpoints: checkpoints.slice(-1), error: failed ? 'CUDA out of memory' : null, finished: day(i, 9 + s), progress: null, notes: '' });
			fx.checkpoints.push(...checkpoints);
			if (failed || s === 0) continue;
			const cp = checkpoints.at(-1).path;
			fx.runs.push({ id: `rx${i}x${s}`, project: id, type: 'export', kind: 'export', name: `${name}:v${s}`, checkpoint: cp.replace(/^\/runs\//, ''), title: `Export ${name}`,
				status: i % 9 === 4 ? 'failed' : 'succeeded', progress: 1, datasets: [], checkpoints: [], attempts: 1, created: day(i, 14 + s), finished: day(i, 15 + s), error: i % 9 === 4 ? 'llama-quantize ended with status 1' : null });
			evaluations.push({ id: `re${i}x${s}`, project: id, type: 'evaluate', model: cp, datasets: [{ id: `ds${i}`, name: `${name}-qa` }], status: 'succeeded', created: day(i, 17 + s), finished: day(i, 18 + s),
				arguments: { run_id: run, checkpoint: cp, dataset_name: `${name}-qa`, models: ['checkpoint', 'base'] },
				result: { evaluated: day(i, 18), dataset: { name: `${name}-qa`, type: 'general_qa', limit: 20 }, difference: i % 5 ? 0.12 : -0.04,
					models: { checkpoint: { ok: true, score: 0.52, scores: { 'Rouge-L-F': 0.52, 'bleu-1': 0.4 }, samples: 20 }, base: { ok: true, score: i % 5 ? 0.4 : 0.56, scores: { 'Rouge-L-F': i % 5 ? 0.4 : 0.56, 'bleu-1': 0.31 }, samples: 20 } } } });
			for (let k = 0; busy && k < 39; k++) {
				const [data, type, limit] = [[`${name}-qa`, 'general_qa', 20], ['vhdl-tasks', 'general_qa', 50], ['handbook-text', 'text', 100]][k % 3];
				const text = type === 'text';
				const n = 24 - Math.floor(k / 3) * 2 + (k % 2);
				const at = checkpoints[Math.max(0, Math.min(23, n - 1))];
				const score = +(text ? 1.5 + 0.004 * (n - 17) ** 2 : 0.61 - 0.002 * (n - 17) ** 2).toFixed(4);
				const base = text ? 1.92 : 0.4;
				const scores = (v) => (text ? { loss: v, perplexity: Math.exp(v) } : data === 'vhdl-tasks' ? { 'Rouge-L-F': v, vhdl_pass: v * 0.8, vhdl_samples: 50 } : { 'Rouge-L-F': v, 'bleu-1': v * 0.8 });
				const broken = k === 7;
				evaluations.push({ id: `rb${k}`, project: id, type: 'evaluate', model: at.path, datasets: [], status: broken ? 'failed' : 'succeeded', error: broken ? 'the evaluation worker ran out of memory' : null, created: day(i, 1 + (k % 20)), finished: day(i, 2 + (k % 20)),
					arguments: { run_id: run, checkpoint: at.path, dataset_name: data, limit, models: ['checkpoint', 'base'] },
					result: broken ? null : { evaluated: day(i, 18), dataset: { name: data, type, limit, sha256: digest(k % 3) }, difference: +(score - base).toFixed(4), base_model: model,
						models: { checkpoint: { ok: true, score, scores: scores(score), samples: limit }, base: { ok: true, score: base, scores: scores(base), samples: limit } } } });
			}
		}
		if (i % 2 === 0) {
			const model = `${name}:latest`;
			fx.ollama_models.push({ name: model, digest: digest(i + 7), size: 5.4e8 + i * 1e7, modified_at: day(i), family: 'qwen2', parameter_size: '494M', quantization_level: 'Q8_0' });
			sys.models.chat.push([model, `Published from ${name}`, 5.4e8 + i * 1e7, day(i), false]);
			sys.exports.push({ name, chat: model, kept: false, served: i % 8 !== 0, checkpoint: `/runs/luntu/anna/${name}/rs${i}x1/checkpoint-400`, quantization: 'Q8_0', template: null, gguf_sha256: digest(i), measurement: null });
		}
		if (i % 3 === 0) {
			fx.models.push({ name: `${name}-merged`, path: `/models/${name}-merged`, model_type: 'qwen2', size_bytes: 9.9e8, readable: true, error: null, export_name: `${name}-merged` });
			sys.models.research.push([`${name}-merged`, 'Created from a checkpoint', 9.9e8, day(i), false]);
		}
		sys.commands.push({ id: `cs${i}`, time: day(i, 7), account: i % 3 ? 'anna' : 'op', type: 'service.recreate', title: `Recreate Open WebUI (${i + 1})`, command: 'service.recreate openwebui',
			docker: ['docker compose up -d --force-recreate open-webui'], status: i % 13 === 6 ? 'failed' : 'done', result: i % 13 === 6 ? 'exit code 1' : 'done', progress: null, log: '', started: day(i, 7) });
	}
	sys.backups = Array.from({ length: 48 }, (_, i) => ({ name: `${day(i).slice(0, 10).replaceAll('-', '')}-1830_local-ai-ferry`, created: day(i, 18), namespace: 'loaf', launcher: i % 5 !== 2,
		ids: i % 4 ? ['config', 'chats', 'accounts', 'projects'] : ['config', 'image:ollama', 'image:open-webui', 'image:luntu', 'models', 'chats', 'accounts', 'projects'] }));
}
