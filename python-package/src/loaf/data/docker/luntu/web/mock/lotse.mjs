// Lotse in the mock: the manifest that `python -m lotse manifest` writes (lotse-manifest.json), the check of a
// step's `lotse` block as Lotse's config.py resolves it, and the planned demo steps (lotse-demo.json).
// The manifest ships with loaf, so it answers also while Lotse is off on the server (`[luntu] lotse = false`), with
// `enabled: false`: MOCK_LOTSE=0 shows that state. MOCK_LOTSE=absent answers 404, as an older loaf without Lotse does.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (name) => JSON.parse(fs.readFileSync(path.join(here, name), 'utf8'));
export const manifest = read('lotse-manifest.json');
delete manifest._mock;
const simulation = read('lotse-backends.json');
const absent = () => process.env.MOCK_LOTSE === 'absent';
export const enabled = () => process.env.MOCK_LOTSE !== '0' && !absent();
const byId = new Map(manifest.modules.map((m) => [m.id, m]));
const NAMES = { pt: 'continued pre-training', sft: 'fine-tuning', rlhf: 'preference tuning', lora: 'LoRA', qlora: 'QLoRA', full: 'full training' };

// ---------------------------------------------------------------- training backends
// The states that the mock gives the backends: from MOCK_LOTSE_BACKENDS (trl=ready,lotse=missing), changed by
// POST api/mock/lotse-backends and restored by api/mock/reset. Without either, the truth of the vendored Lotse:
// MS-SWIFT ready, every other backend planned. The sentences mirror Luntu's lotse.backend_states.
const STATES = ['planned', 'off', 'host', 'missing', 'mismatch', 'ready'];
const fromEnv = () => Object.fromEntries(String(process.env.MOCK_LOTSE_BACKENDS ?? '').split(',').map((x) => x.split('=').map((y) => y.trim())).filter(([k, v]) => k && STATES.includes(v)));
let simulated = fromEnv();
export const resetBackends = () => void (simulated = fromEnv());
/** POST api/mock/lotse-backends {name: state}: [status, answer]. */
export function setBackends(body) {
	const wrong = Object.entries(body ?? {}).filter(([k, v]) => !manifest.backends?.[k] || !STATES.includes(v));
	if (wrong.length) return [400, { error: `unknown backend or state: ${wrong.map(([k, v]) => `${k}=${v}`).join(', ')}` }];
	simulated = { ...simulated, ...body };
	return [200, { backends: simulated }];
}
const firstVersion = (b) => Object.entries(b.versions ?? {})[0];
/** One state and one sentence per backend; the first row that applies wins (lotse-in-luntu.md, "States"). */
function backendState(id, b) {
	const state = id === manifest.default_backend ? simulated[id] ?? 'ready' : simulated[id] ?? (b.stage === 'planned' ? 'planned' : 'ready');
	const version = firstVersion(b);
	const reason = {
		planned: `${b.title}: Lotse ${manifest.lotse} does not have this backend yet.`,
		off: `${b.title} is off on this server; an administrator can switch it on under Research.`,
		host: `${b.title} needs an NVIDIA GPU.`,
		missing: b.image && b.image !== 'swift' ? `The ${b.title} image is not built yet.` : id === 'lotse' ? `There is no engine build in ${simulation.engine_dir}.` : `${b.title} is not installed in the worker image.`,
		mismatch: `The engine build belongs to Lotse ${simulation.engine_lotse}; this server has ${manifest.lotse}.`,
		ready: `Ready: ${b.title}${version ? ` ${version[1]}` : ''}`
	}[state];
	// A text generator that no module of this Lotse uses says so.
	const users = (manifest.phases ?? []).filter((p) => p.choices.some((c) => c.backend === id)).flatMap((p) => p.modules ?? []);
	return { state, reason: b.kind === 'generation' && !users.length ? `${reason} No current module uses it.` : reason };
}
/** The manifest's backends as the server sends them: a simulated backend takes the fields of a release that has it. */
export function backends() {
	return Object.fromEntries(Object.entries(manifest.backends ?? {}).map(([id, b]) => {
		const own = simulated[id] && simulated[id] !== 'planned' && b.stage === 'planned' ? { ...b, ...simulation.simulated[id], available: true } : b;
		return [id, { ...own, ...backendState(id, own) }];
	}));
}
const backendOf = (lotse) => lotse?.backend || manifest.default_backend || 'swift';
/** The step needs Lotse's launcher: modules, another backend or another phase choice. */
export const needsLotse = (lotse) => !!lotse && typeof lotse === 'object' && (Object.keys(lotse.modules ?? {}).length > 0 || backendOf(lotse) !== (manifest.default_backend || 'swift') || Object.keys(lotse.phases ?? {}).length > 0);

/** GET api/lotse/manifest; null for every other request. */
export function lotseRoute(m, a, b) {
	if (a !== 'lotse') return null;
	if (absent()) return [404, { error: 'not found' }];
	if (b === 'manifest' && m === 'GET') return [200, { ...manifest, enabled: enabled(), backends: backends() }];
	return [404, { error: 'not found' }];
}

/** lora, qlora or full, as Lotse's method_of reads the resolved MS-SWIFT arguments. */
const methodOf = (args) => {
	const tuner = String(args.tuner_type || args.train_type || 'lora').toLowerCase();
	if (tuner === 'full') return 'full';
	const quant = String(args.quant_method ?? '').toLowerCase();
	return ['bnb', 'bitsandbytes', 'hqq', 'eetq'].includes(quant) || (args.quant_bits && String(args.quant_bits) !== '0') ? 'qlora' : 'lora';
};
function checkValue(p, v) {
	if (p.type === 'bool') return typeof v === 'boolean' ? null : `${p.name} must be true or false`;
	if (p.type === 'choice') return p.choices.includes(v) ? null : `${p.name} must be one of ${p.choices.join(', ')}`;
	if (p.type === 'path') return typeof v === 'string' && (v === '' || v.startsWith('/')) ? null : `${p.name} must be an absolute path`;
	if (typeof v !== 'number' || !Number.isFinite(v)) return `${p.name} must be a number`;
	if (p.type === 'int' && !Number.isInteger(v)) return `${p.name} must be a whole number`;
	if ((p.min !== undefined && v < p.min) || (p.max !== undefined && v > p.max)) return `${p.name} must lie between ${p.min} and ${p.max}`;
	return null;
}

/** The problems of a step's `lotse` block, as sentences (empty when it is absent or fits). */
export const OFF_ERROR = 'Lotse is off on this server, so this step cannot start with its modules. Choose Plain MS-SWIFT under Lotse, or ask an administrator to switch Lotse on.';
const readsReference = (m) => m.id === 'statistics' || (m.reads_reference ?? m.requires.includes('statistics'));

/** The problems of a step's `lotse` block, as sentences (empty when it is absent or fits). `own` holds the ids of the
 *  step's training and validation datasets, which cannot be its reference text. */
export function lotseProblems(lotse, command, args, datasets, own = []) {
	if (lotse === undefined || lotse === null) return [];
	if (typeof lotse !== 'object' || Array.isArray(lotse)) return ['lotse must be an object'];
	const chosen = lotse.modules ?? {};
	if (typeof chosen !== 'object' || Array.isArray(chosen)) return ['lotse.modules must be an object of module names and their settings'];
	if (!needsLotse(lotse)) return [];
	if (absent()) return ['this Luntu has no Lotse: remove the Lotse modules of this step'];
	if (!enabled()) return [OFF_ERROR]; // what runs is what is shown: no silent plain run
	const method = methodOf(args);
	const problems = [];
	// The backend: known, ready, and able to run the command, the method and every chosen module. Never another one.
	const id = backendOf(lotse);
	const all = backends();
	const backend = all[id];
	if (!backend) problems.push(`Lotse: there is no training backend ${id}; the backends are ${Object.keys(all).join(', ')}.`);
	else {
		if (backend.state !== 'ready') problems.push(backend.reason);
		if (backend.commands && !backend.commands.includes(command)) problems.push(`${backend.title} does not run ${NAMES[command]}.`);
		else if (backend.methods && !backend.methods.includes(method)) problems.push(`${backend.title} trains ${backend.methods.map((x) => NAMES[x]).join(' or ')} only.`);
		for (const mid of Object.keys(chosen)) {
			const lack = byId.get(mid)?.lacks?.[id];
			if (lack) problems.push(`Lotse: ${byId.get(mid).title}: not on ${backend.title}: ${lack}.`);
		}
	}
	for (const [phase, value] of Object.entries(lotse.phases ?? {})) {
		const p = manifest.phases?.find((x) => x.id === phase);
		const c = p?.choices.find((x) => x.id === value);
		if (!c) problems.push(`Lotse: ${p ? p.title : phase} has no choice ${value}.`);
		else if (c.backend && all[c.backend]?.state !== 'ready') problems.push(all[c.backend]?.reason ?? `Lotse: ${c.title} is not available.`);
	}
	const slots = {};
	const values = {};
	for (const [id, settings] of Object.entries(chosen)) {
		const m = byId.get(id);
		if (!m) { problems.push(`Lotse: no module is called ${id}`); continue; }
		if (m.stage === 'planned') { problems.push(`Lotse: ${m.title} is planned but not implemented yet`); continue; }
		if (!m.commands.includes(command)) problems.push(`Lotse: ${m.title} works only for ${m.commands.map((c) => NAMES[c]).join(' and ')}`);
		else if (!m.methods.includes(method)) problems.push(`Lotse: ${m.title} needs ${m.methods.map((x) => NAMES[x]).join(' or ')}`);
		const own = settings ?? {};
		for (const name of Object.keys(own)) if (!m.params.some((p) => p.name === name)) problems.push(`Lotse: ${id} has no setting ${name}`);
		values[id] = {};
		for (const p of m.params) {
			const v = p.name in own ? own[p.name] : p.default;
			const why = checkValue(p, v);
			if (why) problems.push(`Lotse: ${id}: ${why}`);
			values[id][p.name] = v;
		}
		if (m.slot !== null) {
			if (slots[m.slot]) problems.push(`Lotse: ${m.title} and ${byId.get(slots[m.slot]).title} both take the slot ${m.slot}; choose one`);
			slots[m.slot] = id;
		}
	}
	for (const id of Object.keys(values)) for (const need of byId.get(id).requires) values[need] ??= {};
	if (values['fisher-pullback']?.form === 'diagonal' && method !== 'full') problems.push('Lotse: fisher-pullback: the diagonal form changes every weight and needs full training; adapters use the kronecker form');
	if (values.graft && !values.graft.target) problems.push('Lotse: graft: target must name the folder of the post-trained model');
	if (Object.keys(values).some((id) => byId.get(id) && readsReference(byId.get(id)))) {
		const d = datasets.find((x) => x.id === String(lotse.reference));
		if (!lotse.reference) problems.push('The reference statistics need reference text: choose it under Lotse.');
		else if (!d || d.status !== 'ok' || d.importable) problems.push('Lotse: the reference text is no longer here: choose another one under Lotse.');
		else if (own.includes(d.id)) problems.push(`Lotse: ${d.name} trains or validates this step, so it cannot be its reference text.`);
	}
	return problems;
}

/** One line on what Lotse adds to the step, for the plan text (rule 12): the manifest's cost hints, else by hooks. */
export function lotsePlanText(lotse) {
	const ids = Object.keys(lotse?.modules ?? {}).filter((id) => byId.has(id));
	if (!ids.length) return null;
	const mods = ids.map((id) => byId.get(id));
	const costs = mods.map((m) => m.cost).filter(Boolean);
	if (costs.length) return `Lotse: ${costs.join('; ')}.`;
	const parts = [];
	if (mods.some((m) => m.id === 'statistics')) parts.push('measures the reference statistics first (cached for this model and text)');
	const after = mods.filter((m) => m.hooks.includes('post') || m.slot === 'estimator');
	if (after.length) parts.push(`changes the result after training (${after.map((m) => m.title.toLowerCase()).join(', ')})`);
	const step = mods.filter((m) => !after.includes(m) && m.id !== 'statistics' && (m.hooks.includes('callback') || m.hooks.includes('optimizer') || m.hooks.includes('loss')));
	if (step.length) parts.push(`works in every step (${step.map((m) => m.title.toLowerCase()).join(', ')})`);
	return `Lotse ${parts.join(', ')}.`;
}
/** The modules of a block whose stage is not ready (a built-in preset is listed only without such modules). */
export const notReady = (block) => Object.keys(block?.modules ?? {}).filter((id) => byId.get(id)?.stage !== 'ready');
/** A preset file's block, checked against the manifest: [block without reference, problems]. */
export function fileBlock(block, command) {
	if (block === undefined || block === null) return [undefined, []];
	if (typeof block !== 'object' || typeof block.modules !== 'object') return [undefined, [`${command}: lotse must hold modules`]];
	const problems = [];
	for (const id of Object.keys(block.modules)) {
		const m = byId.get(id);
		if (!m || m.stage === 'planned') problems.push(`${command}: Lotse module ${id} is not offered by Lotse ${manifest.lotse}`);
		else if (!m.commands.includes(command)) problems.push(`${command}: Lotse module ${m.title} does not fit this training type`);
	}
	if ('reference' in block) problems.push(`${command}: a preset file carries no reference text`);
	// A backend that this Lotse does not know, or one that does not train, is refused; a planned one is kept and marked.
	const backend = block.backend && block.backend !== (manifest.default_backend || 'swift') ? block.backend : null;
	if (backend && (manifest.backends?.[backend]?.kind ?? null) !== 'training') problems.push(`${command}: Lotse ${manifest.lotse} has no training backend ${backend}`);
	const phases = block.phases && Object.keys(block.phases).length ? { phases: block.phases } : {};
	return [{ modules: block.modules, reference: null, ...(backend ? { backend } : {}), ...phases }, problems];
}

/** index.html with a script that plants the demo steps in this browser, for /luntu/?lotse-demo. */
export function demoPage(html) {
	const demo = read('lotse-demo.json');
	const script = `<script>try{${Object.entries(demo.drafts).map(([project, drafts]) => `localStorage.setItem(${JSON.stringify(`luntu-drafts-${project}`)},${JSON.stringify(JSON.stringify(drafts))});localStorage.setItem(${JSON.stringify(`luntu-stage-${project}`)},"train");`).join('')}}catch(e){}history.replaceState(null,'',location.pathname+(location.hash||${JSON.stringify(demo.open)}));</script>`;
	return html.replace('<head>', `<head>${script}`);
}
