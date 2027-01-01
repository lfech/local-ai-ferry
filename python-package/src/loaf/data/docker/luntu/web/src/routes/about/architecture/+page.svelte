<script lang="ts">
	import MathsFlow from '../../../lib/MathsFlow.svelte';
	import data from '../../../lib/maths-flow.json';
	import { LEVELS, type Flow, type Level } from '../../../lib/maths-flow';
	import { hashQuery } from '../../../lib/util';

	// The JSON infers `pos` as number[], not a pair.
	const flow = data as unknown as Flow;
	const PATH = '#/about/architecture';
	// The state lives in the hash query, so that a link or a reload shows the same view:
	// #/about/architecture?z=maths&m=input-projection,curvature-init&open=step.loss
	const query = hashQuery();
	const nodes = new Set(flow.nodes.map((n) => n.id));
	const modules = new Set(flow.modules.map((m) => m.id));
	const listOf = (key: string, known: Set<string>) => (query.get(key) ?? '').split(',').filter((x) => known.has(x));
	const z = query.get('z');
	const start: Level = LEVELS.some((l) => l.id === z) ? (z as Level) : 'maths';
	let level = $state<Level>(start);
	let selected = $state(listOf('m', modules));
	let open = $state(query.has('open') || start !== 'details' ? listOf('open', nodes) : [...nodes]);

	$effect(() => {
		const q = new URLSearchParams();
		if (level !== 'maths') q.set('z', level);
		if (selected.length) q.set('m', selected.join(','));
		if (open.length && !(level === 'details' && open.length === nodes.size)) q.set('open', open.join(','));
		const text = q.toString().replace(/%2C/g, ',');
		const want = `${PATH}${text ? `?${text}` : ''}`;
		if (location.hash.startsWith(PATH) && location.hash !== want) history.replaceState(history.state, '', want);
	});
</script>

<div class="page wide">
	<div>
		<div class="row wrap head"><h1>Architecture</h1><span class="spacer"></span>
			<span class="small muted" title={flow.context}>Results as of {flow.as_of}</span></div>
		<p class="muted">The maths of one training with MS-SWIFT, step by step, and where each Lotse module changes it.</p>
	</div>
	<MathsFlow {flow} bind:level bind:selected bind:open />
</div>

<style>
	p { margin: 4px 0 0; }
	.head { align-items: baseline; row-gap: 2px; }
</style>
