// Lotse (Loaf Optional Training Steering Extensions): training modules for MS-SWIFT, most of them to make a model forget
// less. Each one takes over one slot of the classical training loop. Everything about a module (slot, fit, readiness,
// parameters, help, pros and cons) comes from the manifest that ships with loaf; Luntu only applies its fit rules, which
// mirror Lotse's config.py.
import { ApiError, get, type Recipe } from './api';
import { helping } from './help.svelte';

export interface LotseParam {
	name: string;
	type: 'int' | 'float' | 'bool' | 'choice' | 'path';
	default: unknown;
	label: string;
	help: string;
	min?: number;
	max?: number;
	choices?: string[];
}
export interface LotseModule {
	id: string;
	number: string;
	slot: string | null; // null for the instruments (statistics, monitor)
	title: string;
	stage: 'ready' | 'experimental' | 'planned';
	summary: string;
	commands: string[];
	methods: string[];
	requires: string[]; // instrument ids
	hooks: string[];
	papers: string[]; // arXiv ids
	params: LotseParam[];
	source?: 'lotse' | 'plugin'; // plugin: provided by an admin of this server
	plugin?: string; // the plugin's file name
	pros?: string[]; // probable advantages, short
	cons?: string[]; // probable disadvantages, short
	reads_reference?: boolean; // reads the reference text (until Lotse says so: every module that requires the statistics)
	cost?: string; // short hint of the extra work, for the plan text
}
export interface LotseSlot { id: string; phase: string; title: string; classical: string }
export interface LotseManifest {
	format: number;
	lotse: string;
	commands: string[];
	methods: string[];
	slots: LotseSlot[];
	modules: LotseModule[];
	enabled?: boolean; // false: Lotse is off on this server (`[luntu] lotse = false`); choices are kept, steps with modules do not start
	metrics?: Record<string, { label?: string; unit?: string }>; // labels of the lotse_* metrics of the training log
	swift?: string; // the MS-SWIFT version that this Lotse release supports
}
/** The Lotse settings of a training step: only non-default parameter values are stored. Empty `modules` is a plain
 *  MS-SWIFT run. `reference` is the id of the research dataset that serves as reference text (like val_dataset). */
export interface LotseChoice {
	modules: Record<string, Record<string, unknown>>;
	reference: string | null;
}
export const noLotse = (): LotseChoice => ({ modules: {}, reference: null });

/** The instrument whose reference text needs a dataset. */
export const STATISTICS = 'statistics';

// The manifest is read once per page load. It ships with loaf and answers also while Lotse is off on the server
// (`enabled: false`); 404 means a loaf without Lotse: then Luntu shows nothing of it.
export const lotseState = $state({
	status: 'idle' as 'idle' | 'loading' | 'ready' | 'absent' | 'error',
	manifest: null as LotseManifest | null,
	error: ''
});
let asking: Promise<void> | null = null;
export function loadLotse(again = false): Promise<void> {
	if (asking && !again) return asking;
	if (lotseState.status === 'ready' && !again) return Promise.resolve();
	lotseState.status = 'loading';
	asking = get<LotseManifest>('lotse/manifest').then((m) => {
		if (!m || !Array.isArray(m.modules) || !Array.isArray(m.slots)) throw new Error('The Lotse manifest has an unknown shape.');
		Object.assign(lotseState, { status: 'ready', manifest: m, error: '' });
	}).catch((e) => {
		const absent = e instanceof ApiError && e.status === 404;
		Object.assign(lotseState, { status: absent ? 'absent' : 'error', manifest: null, error: absent ? '' : e instanceof Error ? e.message : String(e) });
	}).finally(() => (asking = null));
	return asking;
}

const COMMAND_NAMES: Record<string, string> = { pt: 'continued pre-training', sft: 'fine-tuning', rlhf: 'preference tuning' };
const METHOD_NAMES: Record<string, string> = { lora: 'LoRA', qlora: 'QLoRA', full: 'full training' };
export const commandName = (c: string) => COMMAND_NAMES[c] ?? c;
export const methodName = (m: string) => METHOD_NAMES[m] ?? m;
const either = (xs: string[]) => (xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} or ${xs.at(-1)}`);

/** lora, qlora or full from the step's settings, as Lotse's `method_of` reads the MS-SWIFT arguments. */
export const methodOf = (recipe: Recipe, overrides: Record<string, unknown>) => methodOfArgs({ ...recipe.defaults, ...overrides }, recipe.method);
/** The same for bare MS-SWIFT arguments, such as those of a preset. */
export function methodOfArgs(args: Record<string, unknown>, fallback = 'lora'): string {
	const tuner = String(args.tuner_type || args.train_type || fallback).toLowerCase();
	if (tuner === 'full') return 'full';
	const quant = String(args.quant_method ?? '').toLowerCase();
	return ['bnb', 'bitsandbytes', 'hqq', 'eetq'].includes(quant) || (args.quant_bits && String(args.quant_bits) !== '0') ? 'qlora' : 'lora';
}

/** Why the module cannot be chosen for this step, or ''. */
export function fitReason(m: LotseModule, command: string, method: string): string {
	if (!m.commands.includes(command)) return `only for ${either(m.commands.map(commandName))}`;
	if (!m.methods.includes(method)) return `needs ${either(m.methods.map(methodName))}`;
	return '';
}
export const offered = (m: LotseModule, command: string, method: string) => m.stage !== 'planned' && !fitReason(m, command, method);

/** Instruments that some module needs are only ever added automatically; the others (the monitor) can be chosen. */
export const supportIds = (manifest: LotseManifest) => new Set(manifest.modules.flatMap((m) => m.requires));
export const isSupport = (manifest: LotseManifest, m: LotseModule) => m.slot === null && supportIds(manifest).has(m.id);

/** Why a parameter value cannot be used, or '' (as Lotse's check_value). */
export function paramProblem(p: LotseParam, value: unknown): string {
	if (p.type === 'bool') return typeof value === 'boolean' ? '' : 'Choose on or off.';
	if (p.type === 'choice') return p.choices?.includes(String(value)) ? '' : `Choose one of ${(p.choices ?? []).join(', ')}.`;
	if (p.type === 'path') return typeof value === 'string' && (value === '' || value.startsWith('/')) ? '' : 'Enter an absolute path, such as /models/NAME.';
	if (typeof value !== 'number' || !Number.isFinite(value)) return 'Enter a number.';
	if (p.type === 'int' && !Number.isInteger(value)) return 'Enter a whole number.';
	if ((p.min !== undefined && value < p.min) || (p.max !== undefined && value > p.max)) return `Between ${p.min ?? '…'} and ${p.max ?? '…'}.`;
	return '';
}
export const valueOf = (m: LotseModule, p: LotseParam, choice: LotseChoice) =>
	choice.modules[m.id] && p.name in choice.modules[m.id] ? choice.modules[m.id][p.name] : p.default;

/** Problems that span a module's settings and the step (as Lotse's resolve). */
export function crossProblems(choice: LotseChoice, manifest: LotseManifest, method: string): { module: string; text: string }[] {
	const out: { module: string; text: string }[] = [];
	const byId = new Map(manifest.modules.map((m) => [m.id, m]));
	const pullback = byId.get('fisher-pullback');
	if (pullback && choice.modules[pullback.id] && method !== 'full' && choice.modules[pullback.id].form === 'diagonal')
		out.push({ module: pullback.id, text: 'The diagonal form changes every weight and needs full training; adapters use the kronecker form.' });
	const graft = byId.get('graft');
	if (graft && choice.modules[graft.id] && !choice.modules[graft.id].target)
		out.push({ module: graft.id, text: 'Choose the folder of the post-trained model to graft onto.' });
	return out;
}

/** Modules that read the reference text: the manifest says so, else every module that requires the statistics. */
export const readsReference = (m: LotseModule) => m.id === STATISTICS || (m.reads_reference ?? m.requires.includes(STATISTICS));
export const needsReference = (choice: LotseChoice, manifest: LotseManifest) =>
	manifest.modules.some((m) => m.id in (choice.modules ?? {}) && readsReference(m));

/**
 * The choice as it fits the step: modules that do not fit its command and method, and modules that this Lotse no
 * longer offers (unknown or planned), are taken out and named in `removed`, never silently; one module per slot; the
 * instruments that the rest need are added, those that nothing needs any more are taken out; the reference text is
 * kept while a module reads it.
 */
export function fitChoice(choice: LotseChoice, manifest: LotseManifest, command: string, method: string):
	{ choice: LotseChoice; removed: { id: string; title: string; reason: string }[] } {
	const byId = new Map(manifest.modules.map((m) => [m.id, m]));
	const support = supportIds(manifest);
	const removed: { id: string; title: string; reason: string }[] = [];
	const kept: Record<string, Record<string, unknown>> = {};
	const slots = new Set<string>();
	const gone = `no longer offered by Lotse ${manifest.lotse}`;
	for (const [id, settings] of Object.entries(choice.modules ?? {})) {
		const m = byId.get(id);
		if (!m || m.stage === 'planned') { removed.push({ id, title: m?.title ?? id, reason: gone }); continue; }
		if (m.slot === null && support.has(id)) continue; // added again below when still needed
		const unfit = fitReason(m, command, method);
		if (unfit) removed.push({ id, title: m.title, reason: unfit });
		else if (m.slot !== null && slots.has(m.slot)) removed.push({ id, title: m.title, reason: 'another module takes its slot' });
		else {
			if (m.slot !== null) slots.add(m.slot);
			kept[id] = settings ?? {};
		}
	}
	for (const id of Object.keys(kept)) for (const need of byId.get(id)?.requires ?? []) kept[need] ??= choice.modules?.[need] ?? {};
	const fitted = { modules: kept, reference: null as string | null };
	fitted.reference = needsReference(fitted, manifest) ? choice.reference ?? null : null;
	return { choice: fitted, removed };
}

/** A preset's block applied to a step (LTS-5): an own preset replaces the modules, a built-in one adds its modules
 *  (in the same slot the preset's module wins) and keeps the step's reference text unless it brings one. */
export function applyPresetBlock(current: LotseChoice, block: LotseChoice, builtin: boolean, manifest: LotseManifest): LotseChoice {
	if (!builtin) return { modules: structuredClone(block.modules ?? {}), reference: block.reference ?? current.reference ?? null };
	const byId = new Map(manifest.modules.map((m) => [m.id, m]));
	const taken = new Set(Object.keys(block.modules ?? {}).map((id) => byId.get(id)?.slot).filter(Boolean));
	const modules = Object.fromEntries(Object.entries(current.modules).filter(([id]) => !taken.has(byId.get(id)?.slot ?? null)));
	return { modules: { ...modules, ...structuredClone(block.modules ?? {}) }, reference: block.reference ?? current.reference ?? null };
}
/** A built-in preset is listed only while every module of its block is marked ready (LTS-5). */
export function presetListed(p: { builtin?: boolean; lotse?: LotseChoice | null }, manifest: LotseManifest | null): boolean {
	if (!p.builtin || !p.lotse || !Object.keys(p.lotse.modules ?? {}).length) return true;
	if (!manifest) return false;
	return Object.keys(p.lotse.modules).every((id) => manifest.modules.find((m) => m.id === id)?.stage === 'ready');
}
/** Listed in a panel: ready modules, experimental ones after the toggle or while chosen, planned ones never. */
export const listed = (m: LotseModule, chosen: (id: string) => boolean) =>
	m.stage === 'ready' || (m.stage === 'experimental' && (lotseView.experimental || chosen(m.id)));

/** The chosen modules in the order of the loop, then the chosen and the automatic instruments. */
export function chosenModules(choice: LotseChoice, manifest: LotseManifest) {
	const order = new Map(manifest.slots.map((s, i) => [s.id, i]));
	const support = supportIds(manifest);
	const all = manifest.modules.filter((m) => m.id in (choice.modules ?? {}));
	return {
		slots: all.filter((m) => m.slot !== null).sort((a, b) => (order.get(a.slot!) ?? 0) - (order.get(b.slot!) ?? 0)),
		chosen: all.filter((m) => m.slot === null && !support.has(m.id)),
		auto: all.filter((m) => m.slot === null && support.has(m.id))
	};
}

/** "Protected input directions · Fisher pull-back · Side-effect monitor": the modules that take slots and the chosen
 *  instruments in loop order; the automatic instruments are left out (the panel shows them). */
export function summaryText(choice: LotseChoice, manifest: LotseManifest): string {
	const c = chosenModules(choice, manifest);
	return [...c.slots, ...c.chosen].map((m) => m.title).join(' · ');
}
/** Marks of a choice: whether any chosen module is experimental, and whether any is an admin plugin. */
export function choiceMarks(choice: LotseChoice, manifest: LotseManifest) {
	const all = manifest.modules.filter((m) => m.id in (choice.modules ?? {}));
	return { experimental: all.some((m) => m.stage === 'experimental'), plugin: all.some((m) => m.source === 'plugin') };
}

export const PHASES = [
	{ id: 'before', title: 'Before training', short: 'Before' },
	{ id: 'step', title: 'Every step', short: 'Every step' },
	{ id: 'after', title: 'After training', short: 'After' },
	{ id: 'outer', title: 'Across runs', short: 'Across runs' }
];
/** Where an instrument stands in the loop: a callback watches every step, the others run before. */
export const instrumentPhase = (m: LotseModule) => (m.hooks.includes('callback') ? 'step' : m.hooks.includes('post') ? 'after' : 'before');
export const paperLink = (id: string) => (/^\d{4}\.\d{4,5}(v\d+)?$/.test(id) ? `https://arxiv.org/abs/${id}` : null);

/** Lotse is switched on in this server's settings (a manifest without the field is from before the switch). */
export const lotseOn = (m: LotseManifest | null) => m?.enabled !== false;
/** The plan check's refusal while Lotse is off (offers.ts maps it to the Configuration offer). */
export const OFF_TEXT = 'Lotse is off on this server, so this step cannot start with its modules. Choose Plain MS-SWIFT under Lotse, or ask an administrator to switch Lotse on.';
export const OFF_BAND = 'Lotse is off on this server. You can choose modules and keep them in the step and in presets; a step starts with modules only after an administrator switches Lotse on.';

// Help texts of the Lotse line, panel and reference text, until help.ts gets the topics step.lotse, lotse.panel and
// lotse.reference (help.ts has pending changes of the author).
export const LOTSE_HELP = {
	'step.lotse': { title: 'Lotse', text: 'Lotse (Loaf Optional Training Steering Extensions) replaces single steps of the training loop with published methods, most of them to make the model forget less of what it knew. Change… opens the loop; only modules that fit the training type can be chosen.', points: ['Plain MS-SWIFT: no module, the step trains as usual.', 'experimental: Lotse has not marked the module ready yet.', 'off on this server: an administrator has not switched Lotse on; the step does not start with modules.'] },
	'lotse.panel': { title: 'The Lotse panel', text: 'The panel draws MS-SWIFT\'s training loop from left to right: reference text, before training, every step, after training. Each tile is a module at the place in the loop where it works; its switch turns it on or off. A place holds one module at most, so switching one on switches the other one off. Click a tile for everything about it.', points: ['Greyed tiles do not fit the training type; the reason stands on the tile.', 'Instruments run on the line under the loop and change nothing in training.', 'Show experimental modules shows the modules that Lotse has not marked ready; the choice is kept in this browser.'] },
	'lotse.reference': { title: 'Reference text', text: 'General text on which Lotse measures and limits forgetting: the model should keep handling it as before. Choose a dataset that this step does not train or validate on.' }
};
export type LotseTopic = keyof typeof LOTSE_HELP;

// Experimental modules are shown only on request; the choice is kept per browser.
const SHOW_KEY = 'luntu-lotse-experimental';
const readShow = () => { try { return localStorage.getItem(SHOW_KEY) === '1'; } catch { return false; } };
export const lotseView = $state({ experimental: typeof localStorage === 'undefined' ? false : readShow() });
export function showExperimental(on: boolean) {
	lotseView.experimental = on;
	try { localStorage.setItem(SHOW_KEY, on ? '1' : '0'); } catch { /* private mode: for this page only */ }
}

/** Opens the help popover for a Lotse topic, beside the element (as the small i of Info.svelte does). */
export function explainLotse(topic: LotseTopic, el: Element) {
	helping.armed = false;
	helping.open = { id: 'step.advanced', topic: LOTSE_HELP[topic], name: '', note: '', at: el.getBoundingClientRect() };
}
/** The popover of a module: summary, all pros and cons, the cost, the papers and, for a plugin, its file. */
export function explainModule(m: LotseModule, el: Element) {
	const papers = m.papers.map((p) => (paperLink(p) ? `arXiv ${p}` : p));
	const first = m.papers.map(paperLink).find(Boolean);
	helping.armed = false;
	helping.open = {
		id: 'step.advanced', name: '', note: '', at: el.getBoundingClientRect(),
		topic: {
			title: `${m.number} ${m.title}`, text: m.summary,
			points: [...(m.pros ?? []).map((t) => `+ ${t}`), ...(m.cons ?? []).map((t) => `− ${t}`),
				...(m.cost ? [`Cost: ${m.cost}`] : []), ...(papers.length ? [`${papers.length === 1 ? 'Paper' : 'Papers'}: ${papers.join(', ')}`] : []),
				...(m.source === 'plugin' ? [`Provided by an admin of this server${m.plugin ? ` as ${m.plugin}` : ''}.`] : [])],
			...(first ? { see: { href: first, text: `Read ${papers[0]}` } } : {})
		}
	};
}
/** The label of a lotse_* metric: the manifest's, else the key without its prefix. */
export const metricLabel = (key: string, manifest: LotseManifest | null) =>
	manifest?.metrics?.[key]?.label ?? key.replace(/^lotse_/, '').replace(/_/g, ' ');

/** What a run with Lotse modules ran, for its card, detail, comparison and confirmations; null without modules. */
export function runLotse(r: { lotse?: { modules: Record<string, Record<string, unknown>>; reference: string | null; version?: string; reference_name?: string | null } | null }, manifest = lotseState.manifest) {
	const ids = Object.keys(r.lotse?.modules ?? {});
	if (!ids.length) return null;
	const byId = new Map((manifest?.modules ?? []).map((m) => [m.id, m]));
	const support = manifest ? supportIds(manifest) : new Set<string>();
	const shown = ids.filter((id) => !support.has(id) || byId.get(id)?.slot !== null);
	const titles = shown.map((id) => byId.get(id)?.title ?? id);
	return {
		count: shown.length, titles, text: titles.join(' · '), reference: r.lotse!.reference_name ?? r.lotse!.reference ?? null,
		version: r.lotse!.version ?? null,
		/** Set when the installed Lotse differs from the one that ran it. */
		versionNote: manifest && r.lotse!.version && r.lotse!.version !== manifest.lotse
			? `Lotse ${r.lotse!.version} ran it; ${manifest.lotse} is installed: the modules may train differently.` : ''
	};
}
/** Per slot, the module and its settings that a run chose ("classical" without), for the comparison. */
export function slotRows(block: { modules: Record<string, Record<string, unknown>> } | null | undefined, manifest: LotseManifest) {
	const rows: Record<string, string> = {};
	for (const s of manifest.slots) {
		const id = Object.keys(block?.modules ?? {}).find((x) => manifest.modules.find((m) => m.id === x)?.slot === s.id);
		const m = manifest.modules.find((x) => x.id === id);
		const values = Object.values(block?.modules?.[id ?? ''] ?? {});
		rows[s.title] = m ? `${m.title}${values.length ? ` (${values.join(', ')})` : ''}` : 'classical';
	}
	for (const m of manifest.modules.filter((x) => x.slot === null && !supportIds(manifest).has(x.id))) rows[m.title] = block?.modules?.[m.id] ? 'on' : 'off';
	return rows;
}
