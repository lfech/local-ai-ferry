// The content model of the Architecture page (About → Architecture): the maths of one training with MS-SWIFT, step by
// step, and where each Lotse module changes it. The data is maths-flow.json; these are its types and pure helpers, so
// that MathsFlow.svelte can be mounted without the router (the standalone build).

export type PhaseId = 'before' | 'step' | 'end' | 'after' | 'eval';
export type Level = 'flow' | 'analogy' | 'maths' | 'details';
export const LEVELS: { id: Level; text: string }[] = [
	{ id: 'flow', text: 'Flow' }, { id: 'analogy', text: 'Analogy' }, { id: 'maths', text: 'Maths' }, { id: 'details', text: 'Details' }
];

/** One end of a data edge. `node: null` lies outside the flow; `module`: the edge exists only with that module. */
export type Edge = { node: string | null; data: string; module?: string };
export type FlowNode = {
	id: string; phase: PhaseId; pos: [row: number, col: number]; title: string; formula: string; more?: string[];
	inputs: Edge[]; outputs: Edge[]; details: string; module?: string;
	/** The step told as a piece of software engineering, for engineers outside AI; `caveat` says where the picture ends. */
	analogy?: string; caveat?: string;
};
export type Change = { node: string; kind: 'maths' | 'adds' | 'result'; formula: string; text: string };
/** kept: passed Lotse's rounds; option: kept although unproven at the tested size; untested: not measured yet. */
export type Status = 'kept' | 'option' | 'untested';
export type FlowModule = {
	id: string; number: string; title: string; status: Status; status_note: string; requires: string[]; code: string;
	summary: string; changes: Change[]; result: string; sources: { label: string; url: string }[];
	analogy?: string; caveat?: string;
	/** For which model sizes it helps, as Lotse's manifest says: outside evidence, Lotse's own test, rating, paper. */
	scale?: { helps: string; tested: string; rating: string; source: string };
};
export type Loop = { from: string; to: string; pos: [number, number]; label: string; repeat: string };
export type Band = { id: string; phases: PhaseId[]; rows: number; loop?: Loop };
export type Combination = { modules: string[]; verdict: 'kept' | 'worse'; text: string; analogy?: string };
export type Flow = {
	version: 1; title: string; as_of: string; context: string; provenance: string;
	/** The whole training told as engineering, shown above the diagram at the Analogy level. */
	intro?: string;
	sources: { label: string; path: string }[];
	phases: { id: PhaseId; title: string; runs: string; analogy?: string }[];
	layout: { columns: number; bands: Band[] };
	nodes: FlowNode[]; modules: FlowModule[]; combinations: Combination[];
	statuses: Record<Status, { label: string; tone: 'ok' | 'warn' | 'muted' }>;
	glossary: { symbol: string; meaning: string }[];
};

/** How a module takes part: chosen, or switched on because a chosen module requires it. */
export type Activity = 'on' | 'auto';

/** The modules that act: the chosen ones and, transitively, what they require (as in the Lotse panel). */
export function active(flow: Flow, selected: string[]): Map<string, Activity> {
	const out = new Map<string, Activity>();
	const byId = new Map(flow.modules.map((m) => [m.id, m]));
	for (const id of selected) if (byId.has(id)) out.set(id, 'on');
	const todo = [...out.keys()];
	while (todo.length) {
		for (const r of byId.get(todo.pop()!)?.requires ?? []) {
			if (out.has(r) || !byId.has(r)) continue;
			out.set(r, 'auto');
			todo.push(r);
		}
	}
	return out;
}

export type NodeChange = { module: FlowModule; change: Change; activity?: Activity };

/** Every change of a node; with `act`, only those of acting modules, chosen ones first. */
export function changesOf(flow: Flow, node: string, act?: Map<string, Activity>): NodeChange[] {
	const all = flow.modules.flatMap((module) => module.changes.filter((c) => c.node === node)
		.map((change) => ({ module, change, activity: act?.get(module.id) })));
	if (!act) return all;
	const rank = (a?: Activity) => (a === 'on' ? 0 : a === 'auto' ? 1 : 2);
	return all.filter((c) => c.activity).sort((a, b) => rank(a.activity) - rank(b.activity));
}

/** Every change of a node, the acting modules first: what the node's drawer lists. */
export function allChangesOf(flow: Flow, node: string, act: Map<string, Activity>): NodeChange[] {
	const rank = (a?: Activity) => (a === 'on' ? 0 : a === 'auto' ? 1 : 2);
	return changesOf(flow, node).map((c) => ({ ...c, activity: act.get(c.module.id) }))
		.sort((a, b) => rank(a.activity) - rank(b.activity));
}

export function nodesOf(flow: Flow, band: Band): FlowNode[] {
	return flow.nodes.filter((n) => band.phases.includes(n.phase));
}

/** Whether `from` feeds `to`, through an edge of the plain flow or of an acting module. */
function feeds(from: FlowNode, to: string, act: Map<string, Activity>): boolean {
	return from.outputs.some((e) => e.node === to && (!e.module || act.has(e.module)));
}

export type Arrows = { right?: '→' | '←'; above?: '↓' | '↑' };

/** The arrows of a band, per node id (and 'loop' for the loop cell): drawn only where an edge joins two neighbours.
 *  `right` sits in the gap to the right of the node, `above` in the gap above it. */
export function arrows(flow: Flow, band: Band, act: Map<string, Activity> = new Map()): Record<string, Arrows> {
	const list = nodesOf(flow, band);
	const at = (r: number, c: number) => list.find((n) => n.pos[0] === r && n.pos[1] === c);
	const out: Record<string, Arrows> = {};
	for (const n of list) {
		const [r, c] = n.pos;
		const right = at(r, c + 1);
		const a: Arrows = {};
		if (right && feeds(n, right.id, act)) a.right = '→';
		else if (right && feeds(right, n.id, act)) a.right = '←';
		const up = at(r - 1, c);
		if (up && feeds(up, n.id, act)) a.above = '↓';
		else if (up && feeds(n, up.id, act)) a.above = '↑';
		if (a.right || a.above) out[n.id] = a;
	}
	const loop = band.loop;
	if (loop) {
		const [r, c] = loop.pos;
		const a: Arrows = {};
		if (at(r - 1, c)?.id === loop.to) a.above = '↑';
		const right = at(r, c + 1);
		if (right?.id === loop.from) a.right = '←';
		out.loop = a;
	}
	return out;
}

/** The tested combinations that the chosen modules hold. */
export function combinationFor(flow: Flow, selected: string[]): Combination[] {
	return flow.combinations.filter((c) => c.modules.every((m) => selected.includes(m)));
}

/** A node's place in its phase, for "step 3 of 7". */
export function stepNumber(flow: Flow, node: FlowNode): { n: number; of: number } {
	const phase = flow.nodes.filter((x) => x.phase === node.phase);
	return { n: phase.indexOf(node) + 1, of: phase.length };
}

/** What the live region says after a module was switched. */
export function announce(flow: Flow, id: string, on: boolean, act: Map<string, Activity>): string {
	const m = flow.modules.find((x) => x.id === id);
	if (!m) return '';
	if (!on) return `${m.number} ${m.title} is off.`;
	const title = (n: string) => flow.nodes.find((x) => x.id === n)?.title ?? n;
	const changed = m.changes.filter((c) => c.kind !== 'result').map((c) => title(c.node));
	const results = m.changes.filter((c) => c.kind === 'result').length;
	const parts = [changed.length ? `changes ${list(changed)}` : '',
		results ? `has results on ${results} evaluation step${results === 1 ? '' : 's'}` : ''].filter(Boolean);
	const helpers = m.requires.filter((r) => act.get(r) === 'auto')
		.map((r) => flow.modules.find((x) => x.id === r)).map((r) => `${r?.number} ${r?.title}`);
	return `${m.number} ${m.title} ${parts.join(', and ') || 'is on'}.${helpers.length ? ` ${list(helpers)} ${helpers.length === 1 ? 'is' : 'are'} on with it.` : ''}`;
}

function list(items: string[]): string {
	return items.length < 2 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`;
}
