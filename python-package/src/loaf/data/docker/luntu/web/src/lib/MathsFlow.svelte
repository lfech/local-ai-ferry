<script lang="ts">
	// The data flow of one training (About → Architecture): bands of phases, nodes on a grid of four columns, a drawer
	// under a node's row for its details, and chips that lay the Lotse modules over the flow. It imports nothing of the
	// app (no router, no API), so that it can also be built as one self-contained file.
	import Icon from './Icon.svelte';
	import {
		active, allChangesOf, announce, arrows, changesOf, combinationFor, LEVELS, nodesOf, stepNumber,
		type Band, type Flow, type FlowNode, type Level, type Status
	} from './maths-flow';

	let { flow, level = $bindable('maths'), selected = $bindable([]), open = $bindable([]) }: {
		flow: Flow; level?: Level; selected?: string[]; open?: string[];
	} = $props();

	const act = $derived(active(flow, selected));
	/** The Analogy level tells every step as a piece of software engineering instead of its formula. */
	const told = $derived(level === 'analogy');
	const byId = $derived(new Map(flow.nodes.map((n) => [n.id, n])));
	const moduleById = $derived(new Map(flow.modules.map((m) => [m.id, m])));
	const combos = $derived(combinationFor(flow, selected));
	const GROUPS: { status: Status; text: string }[] = [
		{ status: 'kept', text: 'Kept' }, { status: 'option', text: 'Option for 8B and larger' }, { status: 'untested', text: 'Not tested yet' }
	];
	const PILL: Record<Status, string> = { kept: 'verified', option: 'queued', untested: '' };
	// The pill of an evidence rating, as in the Lotse panel.
	const RATING: Record<string, string> = { strong: 'verified', medium: 'running', weak: 'queued', contradicted: 'failed', none: '' };
	// While a few drawers are open, the nodes they read from and feed get a dashed outline.
	const related = $derived.by(() => {
		const out = new Set<string>();
		if (level === 'details') return out;
		for (const id of open) {
			const n = byId.get(id);
			for (const e of [...(n?.inputs ?? []), ...(n?.outputs ?? [])]) {
				if (e.node && (!e.module || act.has(e.module)) && !open.includes(e.node)) out.add(e.node);
			}
		}
		return out;
	});
	let status = $state('');
	let target = $state('');
	let tableOpen = $state(true);
	let glossaryOpen = $state(false);
	let provenanceOpen = $state(false);

	const domId = (id: string) => id.replace(/[^a-z0-9_-]/gi, '-');
	const phaseOf = (id: string) => flow.phases.find((p) => p.id === id);
	/** The node row of a band row: line 1 holds the phase titles, then each row has its node line and four drawer lines. */
	const nodeLine = (row: number) => 2 + (row - 1) * (1 + flow.layout.columns);

	function setLevel(z: Level) {
		if (z === 'details') open = flow.nodes.map((n) => n.id);
		else if (level === 'details') open = [];
		level = z;
	}
	function toggleNode(id: string) {
		open = open.includes(id) ? open.filter((x) => x !== id) : [...open, id];
	}
	function closeNode(id: string) {
		open = open.filter((x) => x !== id);
		document.getElementById(`mf-h-${domId(id)}`)?.focus();
	}
	function toggleModule(id: string) {
		const on = !selected.includes(id);
		selected = on ? [...selected, id] : selected.filter((x) => x !== id);
		status = announce(flow, id, on, active(flow, selected));
	}
	function plain() {
		selected = [];
		status = 'No module: the plain training.';
	}
	/** Focuses a node and scrolls it into view; it keeps an accent outline until it loses focus. */
	function focusNode(id: string) {
		const el = document.getElementById(`mf-h-${domId(id)}`);
		if (!el) return;
		const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
		target = id;
		el.focus({ preventScroll: true });
		el.scrollIntoView({ block: 'nearest', behavior: still ? 'auto' : 'smooth' });
	}
	function onkeydown(e: KeyboardEvent) {
		if (e.key !== 'Escape') return;
		const drawer = (e.target as HTMLElement | null)?.closest?.('[data-mf-drawer]');
		const id = drawer?.getAttribute('data-mf-drawer');
		if (!id) return;
		e.preventDefault();
		e.stopPropagation();
		closeNode(id);
	}
	/** The node before in the DOM feeds this one (or it feeds that one): the narrow layout draws a ↓ between them. */
	function joinsPrevious(list: FlowNode[], n: FlowNode): boolean {
		const prev = list[list.indexOf(n) - 1];
		if (!prev) return false;
		const plainOr = (e: { node: string | null; module?: string }, id: string) => e.node === id && (!e.module || act.has(e.module));
		return prev.outputs.some((e) => plainOr(e, n.id)) || n.outputs.some((e) => plainOr(e, prev.id));
	}
	/** Columns a phase spans in its band: from its first node to its last, the last phase up to the end. */
	function span(band: Band, phase: string): string {
		const cols = flow.nodes.filter((n) => n.phase === phase).map((n) => n.pos[1]);
		const last = band.phases.at(-1) === phase;
		return `${Math.min(...cols)} / ${last ? -1 : Math.max(...cols) + 1}`;
	}
	const statusLabel = (s: Status) => flow.statuses[s]?.label ?? s;
	const chipLabel = (id: string) => {
		const m = moduleById.get(id);
		return m ? `${m.number} ${m.title}, ${statusLabel(m.status)}: ${told && m.analogy ? m.analogy : m.result}${m.scale ? ` Helps: ${m.scale.helps}.` : ''}` : id;
	};
</script>

<svelte:window {onkeydown} />

<div class="mf" data-testid="maths-flow">
	<div class="tools">
		<div class="bar">
		<div class="seg level" role="group" aria-label="Detail level" data-testid="mf-level">
			{#each LEVELS as l (l.id)}
				<button type="button" class:on={level === l.id} aria-pressed={level === l.id} data-level={l.id} onclick={() => setLevel(l.id)}>{l.text}</button>
			{/each}
		</div>
		<div class="chips" role="group" aria-label="Lotse modules over the flow" data-testid="mf-chips">
			<button type="button" class="btn ghost plain" aria-pressed={selected.length === 0} data-testid="mf-plain" onclick={plain}>Plain</button>
			{#each GROUPS as g (g.status)}
				{@const ms = flow.modules.filter((m) => m.status === g.status)}
				{#if ms.length}
					<span class="group"><span class="lbl">{g.text}</span>
						{#each ms as m (m.id)}
							{@const a = act.get(m.id)}
							<button type="button" class="chip" class:on={a === 'on'} class:auto={a === 'auto'} aria-pressed={a === 'on'}
								aria-label={`${chipLabel(m.id)}${a === 'auto' ? ' On because a chosen module requires it.' : ''}`}
								title={chipLabel(m.id)} data-testid="mf-chip" data-module={m.id} onclick={() => toggleModule(m.id)}>
								<span class="num">{m.number}</span><span class="short">{m.title}</span>{#if a === 'auto'}<span class="tag">auto</span>{/if}
							</button>
						{/each}
					</span>
				{/if}
			{/each}
		</div>
		</div>
		<p class="sr" aria-live="polite" data-testid="mf-status">{status}</p>
		{#each combos as c (c.modules.join('+'))}
			<p class="notice" class:worse={c.verdict === 'worse'} data-testid="mf-combination" data-verdict={c.verdict}>
				<strong>Tested together, C2: {c.modules.map((m) => moduleById.get(m)?.number).join(' + ')} {c.verdict === 'kept' ? 'kept' : 'worse than alone'}.</strong> {told && c.analogy ? c.analogy : c.text}
			</p>
		{/each}
	</div>

	{#if told && flow.intro}<p class="intro" data-testid="mf-intro">{flow.intro}</p>{/if}
	<section class="diagram" class:flow-level={level === 'flow'} aria-label="Data flow of one training" data-testid="mf-diagram">
		{#each flow.layout.bands as band, bi (band.id)}
			{@const list = nodesOf(flow, band)}
			{@const arr = arrows(flow, band, act)}
			{#if bi}<div class="between" aria-hidden="true">↓</div>{/if}
			<section class="band" aria-labelledby={band.phases.map((p) => `mf-p-${p}`).join(' ')} data-testid="mf-band" data-band={band.id}>
				{#each band.phases as p (p)}
					{@const ph = phaseOf(p)}
					<div class="ph" class:told={told && !!ph?.analogy} style:--mf-cols={span(band, p)}>
						<h3 id="mf-p-{p}">{ph?.title ?? p}</h3>
						<span class="small muted runs" title={ph?.runs}>{ph?.runs}</span>
						{#if told && ph?.analogy}<p class="ph-analogy" data-testid="mf-phase-analogy">{ph.analogy}</p>{/if}
					</div>
					{#each list.filter((n) => n.phase === p) as n (n.id)}
						{@render node(n, arr[n.id] ?? {}, joinsPrevious(list, n))}
					{/each}
				{/each}
				{#if band.loop}
					{@const lp = band.loop}
					<div class="loop" class:lower={lp.pos[0] > 1} style:--mf-row={nodeLine(lp.pos[0])} style:--mf-col={lp.pos[1]} data-testid="mf-loop">
						{#if arr.loop?.above}<span class="arr above" aria-hidden="true">{arr.loop.above}</span>{/if}
						{#if arr.loop?.right}<span class="arr right" aria-hidden="true">{arr.loop.right}</span>{/if}
						<span class="ring" aria-hidden="true">↻</span>
						<span><span class="wide-only">{lp.label}</span><span class="narrow-only">back to {byId.get(lp.to)?.title}</span>, {lp.repeat}</span>
					</div>
				{/if}
			</section>
		{/each}
	</section>

	<section class="part" data-testid="mf-modules">
		<h2><button class="fold-btn" type="button" aria-expanded={tableOpen} aria-controls="mf-table" onclick={() => (tableOpen = !tableOpen)}>
			<span class="chev" class:open={tableOpen}><Icon name="chevron" /></span>Modules and their results</button></h2>
		<div class="part-body" id="mf-table" hidden={!tableOpen}>
			<div class="card flush">
				<table>
					<thead><tr><th>Module</th><th>Changes</th><th>Result</th><th>Source</th><th><span class="sr">Show in flow</span></th></tr></thead>
					<tbody>
						{#each flow.modules as m (m.id)}
							{@const a = act.get(m.id)}
							<tr data-testid="mf-row" data-module={m.id}>
								<th scope="row"><span class="no">{m.number}</span> {m.title}
									<div><span class="pill {PILL[m.status]}" title={m.status_note}>{statusLabel(m.status)}</span></div>
									<div class="small muted note">{m.status_note}</div>
									{#if told && m.analogy}<div class="row-analogy" data-testid="mf-row-analogy">{m.analogy}{#if m.caveat}<span class="cav">{m.caveat}</span>{/if}</div>{/if}</th>
								<td><div class="changes">
									{#each [...new Set(m.changes.filter((c) => c.kind !== 'result').map((c) => c.node))] as id (id)}
										<button type="button" class="link" onclick={() => focusNode(id)}>{byId.get(id)?.title}</button>
									{/each}
									{#if m.changes.some((c) => c.kind === 'result')}<span class="small muted">results on the evaluation</span>{/if}
								</div></td>
								<td class="small">{m.result}
									{#if m.scale}<div class="scale" data-testid="mf-scale"><span class="muted">Model size:</span> helps {m.scale.helps}; Lotse tested {m.scale.tested}
										<span class="pill {RATING[m.scale.rating] ?? ''}">{m.scale.rating === 'none' ? 'not rated' : m.scale.rating}</span>
										{#if m.scale.source}<a href={m.scale.source} target="_blank" rel="noopener noreferrer" aria-label="Source of the size range of {m.number}">source <Icon name="external" size={11} /></a>{/if}</div>{/if}</td>
								<td class="small"><div class="sources">
									{#each m.sources as s (s.url)}<a href={s.url} target="_blank" rel="noopener noreferrer">{s.label} <Icon name="external" size={12} /></a>{/each}
								</div></td>
								<td><button type="button" class="btn show" aria-pressed={a === 'on'} aria-label="Show {m.number} in the flow" onclick={() => toggleModule(m.id)}>{a === 'on' ? 'Shown' : 'Show in flow'}</button></td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
			<h3 class="sub">Tested together</h3>
			<ul class="combos">
				{#each flow.combinations as c (c.modules.join('+'))}
					<li><span class="pill {c.verdict === 'kept' ? 'verified' : 'queued'}">{c.verdict === 'kept' ? 'kept' : 'worse'}</span>
						<strong>{c.modules.map((x) => moduleById.get(x)?.number).join(' + ')}</strong> <span class="muted">{told && c.analogy ? c.analogy : c.text}</span></li>
				{/each}
			</ul>
		</div>
	</section>

	<section class="part">
		<h2><button class="fold-btn" type="button" aria-expanded={glossaryOpen} aria-controls="mf-glossary" data-testid="mf-glossary-fold" onclick={() => (glossaryOpen = !glossaryOpen)}>
			<span class="chev" class:open={glossaryOpen}><Icon name="chevron" /></span>Glossary</button></h2>
		<dl class="glossary" id="mf-glossary" hidden={!glossaryOpen}>
			{#each flow.glossary as g (g.symbol)}<dt class="mono">{g.symbol}</dt><dd>{g.meaning}</dd>{/each}
		</dl>
	</section>
	<section class="part">
		<h2><button class="fold-btn" type="button" aria-expanded={provenanceOpen} aria-controls="mf-provenance" onclick={() => (provenanceOpen = !provenanceOpen)}>
			<span class="chev" class:open={provenanceOpen}><Icon name="chevron" /></span>Where the numbers come from</button></h2>
		<div class="part-body" id="mf-provenance" hidden={!provenanceOpen}>
			<p>{flow.context}</p>
			<p class="muted">{flow.provenance}</p>
			<ul class="sources-list">
				{#each flow.sources as s (s.path)}<li>{s.label}: <span class="mono">{s.path}</span></li>{/each}
			</ul>
		</div>
	</section>
</div>

{#snippet node(n: FlowNode, arr: { right?: string; above?: string }, joins: boolean)}
	{@const ch = changesOf(flow, n.id, act)}
	{@const changed = ch.some((c) => c.change.kind !== 'result')}
	{@const step = stepNumber(flow, n)}
	{@const isOpen = open.includes(n.id)}
	{@const only = n.module && !act.has(n.module) ? moduleById.get(n.module) : undefined}
	<div role="group" class="node" class:on={changed} class:only={!!n.module} class:dormant={!!only} class:open={isOpen}
		class:related={related.has(n.id)} class:target={target === n.id} class:joins class:lower={n.pos[0] > 1}
		style:--mf-row={nodeLine(n.pos[0])} style:--mf-col={n.pos[1]} aria-labelledby="mf-t-{domId(n.id)}"
		data-testid="mf-node" data-node={n.id} data-changed={changed || undefined}>
		{#if arr.right}<span class="arr right" aria-hidden="true">{arr.right}</span>{/if}
		{#if arr.above}<span class="arr above" aria-hidden="true">{arr.above}</span>{/if}
		<span class="arr narrow" aria-hidden="true">↓</span>
		<button type="button" class="head" id="mf-h-{domId(n.id)}" aria-expanded={isOpen} aria-controls="mf-d-{domId(n.id)}"
			onclick={() => toggleNode(n.id)} onblur={() => target === n.id && (target = '')}>
			<span class="top">
				<span class="t" id="mf-t-{domId(n.id)}">{n.title}</span>
				<span class="sr">, {phaseOf(n.phase)?.title}, step {step.n} of {step.of}</span>
				{#each ch as c (c.module.id + c.change.kind + c.change.formula)}
					{#if c === ch.find((x) => x.module.id === c.module.id)}<span class="no on" title={c.module.title}>{c.module.number}</span>{/if}
				{/each}
				<span class="chev" class:open={isOpen} aria-hidden="true"><Icon name="chevron" size={14} /></span>
			</span>
			{#if only}<span class="only-line small">{only.number} · only with modules</span>{/if}
			{#if told && n.analogy}
				<span class="an" title={n.analogy}>{n.analogy}</span>
				{#each ch as c (c.module.id + c.change.kind + c.change.formula)}
					{#if c.change.kind === 'result'}
						<span class="cf mono res" title="{c.module.number}: {c.change.formula}"><span class="no on">{c.module.number}</span> {c.change.formula}</span>
					{:else if c === ch.find((x) => x.module.id === c.module.id && x.change.kind !== 'result')}
						<span class="ca" data-testid="mf-module-analogy" title="{c.module.number}: {c.module.analogy ?? c.change.text}"><span class="no on">{c.module.number}</span> {c.module.analogy ?? c.change.text}</span>
						{#if c.module.caveat}<span class="cav clamp">{c.module.caveat}</span>{/if}
					{/if}
				{/each}
			{:else if level !== 'flow'}
				<span class="f mono" class:was={changed} title={n.formula}>{n.formula}</span>
				{#each ch as c (c.module.id + c.change.kind + c.change.formula)}
					<span class="cf mono" class:res={c.change.kind === 'result'} title="{c.module.number}: {c.change.formula}"><span class="no on">{c.module.number}</span> {c.change.formula}</span>
				{/each}
			{/if}
		</button>
	</div>
	{#if isOpen}{@render drawer(n, step)}{/if}
{/snippet}

{#snippet drawer(n: FlowNode, step: { n: number; of: number })}
	{@const all = allChangesOf(flow, n.id, act)}
	<div class="drawer" id="mf-d-{domId(n.id)}" role="region" aria-labelledby="mf-dt-{domId(n.id)}" data-mf-drawer={n.id}
		style:--mf-row={nodeLine(n.pos[0]) + n.pos[1]} style:--mf-col={n.pos[1]} data-testid="mf-drawer" data-node={n.id}>
		<span class="caret" aria-hidden="true"></span>
		<div class="d-head">
			<h4 id="mf-dt-{domId(n.id)}">{n.title}</h4>
			<span class="small muted">{phaseOf(n.phase)?.title} · {step.n} of {step.of}</span>
			<span class="spacer"></span>
			<button type="button" class="btn ghost icon-btn" aria-label="Close the details of {n.title}" title="Close (Escape)" onclick={() => closeNode(n.id)}><Icon name="close" size={14} /></button>
		</div>
		<div class="d-body">
			<div class="d-main">
				{#if n.analogy}<p class="analogy" data-testid="mf-drawer-analogy"><span class="an-label">In engineering terms</span> {n.analogy}{#if n.caveat}<span class="cav">{n.caveat}</span>{/if}</p>{/if}
				<p class="mono formula">{n.formula}</p>
				{#each n.more ?? [] as f (f)}<p class="mono formula more">{f}</p>{/each}
				<p>{n.details}</p>
				{#if n.module}<p class="small muted">Only with {moduleById.get(n.module)?.number} {moduleById.get(n.module)?.title}.</p>{/if}
				{@render edges('Reads', '←', n.inputs)}
				{@render edges('Feeds', '→', n.outputs)}
			</div>
			<div class="d-mods">
				<h5>How modules change it</h5>
				{#each all as c (c.module.id + c.change.kind + c.change.formula)}
					<div class="mod" class:on={!!c.activity} data-testid="mf-drawer-change" data-module={c.module.id}>
						<div class="mod-head"><span class="no" class:on={!!c.activity}>{c.module.number}</span> <strong>{c.module.title}</strong>
							<span class="pill {PILL[c.module.status]}">{statusLabel(c.module.status)}</span>
							{#if c.activity === 'auto'}<span class="tag">auto</span>{/if}</div>
						{#if c.module.analogy && (told || level === 'details')}<p class="small analogy-line">{c.module.analogy}{#if c.module.caveat}<span class="cav">{c.module.caveat}</span>{/if}</p>{/if}
						<p class="mono formula">{c.change.formula}</p>
						<p class="small">{c.change.text}</p>
						{#if c.change.kind !== 'result'}<p class="small muted">Result: {c.module.result}</p>{/if}
						{#if c.module.sources.length}
							<p class="small muted">Source: {#each c.module.sources as s, i (s.url)}{#if i}{', '}{/if}<a href={s.url} target="_blank" rel="noopener noreferrer">{s.label} <Icon name="external" size={11} /></a>{/each}</p>
						{/if}
					</div>
				{:else}
					<p class="small muted">No module changes this step.</p>
				{/each}
			</div>
		</div>
	</div>
{/snippet}

{#snippet edges(word: string, sign: string, list: FlowNode['inputs'])}
	{#if list.length}
		<div class="edges"><span class="ew">{word} {sign}</span>
			<ul>
				{#each list as e, i (i)}
					{@const m = e.module ? moduleById.get(e.module) : undefined}
					<li class:dim={!!e.module && !act.has(e.module)}>
						{#if e.node}<button type="button" class="link" data-testid="mf-goto" data-node={e.node} onclick={() => focusNode(e.node!)}>{byId.get(e.node)?.title}</button>: {e.data}
						{:else}<span class="muted">outside the flow</span>: {e.data}{/if}
						{#if m}<span class="small muted"> (with {m.number})</span>{/if}
					</li>
				{/each}
			</ul>
		</div>
	{/if}
{/snippet}

<style>
	.mf { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }
	.tools { display: grid; gap: 8px; }
	.bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 18px; }
	.level button { flex: none; }
	.chips { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; container-type: inline-size; flex: 1 1 420px; min-width: 0; }
	.group { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 3px; }
	.lbl { font-size: 12px; color: var(--muted); margin-right: 2px; }
	.plain { padding: 2px 6px; font-size: 13px; }
	.plain[aria-pressed='true'] { color: var(--text); text-decoration: underline; text-underline-offset: 3px; }
	.chip { display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--line); border-radius: 7px; background: var(--bg-card); padding: 2px 6px; cursor: pointer; font-size: 13px; }
	.chip:hover { background: var(--bg-hover); }
	.chip .num { font: 600 12px/1.4 var(--mono); }
	.chip .short { display: none; color: var(--muted); }
	.chip.on { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); }
	.chip.on .short { color: inherit; }
	.chip.auto { border-color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent); }
	.tag { font-size: 11px; padding: 0 5px; border-radius: 5px; color: var(--accent); background: color-mix(in srgb, var(--accent) 12%, var(--bg-card)); }
	@container (min-width: 1400px) { .chip .short { display: inline; } }
	.notice { margin: 0; padding: 6px 10px; border-radius: 8px; border-left: 3px solid var(--ok); background: color-mix(in srgb, var(--ok) 8%, var(--bg-card)); font-size: 13px; }
	.notice strong { color: var(--ok); }
	.notice.worse { border-left-color: var(--warn); background: color-mix(in srgb, var(--warn) 8%, var(--bg-card)); }
	.notice.worse strong { color: var(--warn); }

	/* The diagram: bands of phases from top to bottom, a grid of four columns in each. */
	.diagram { container-type: inline-size; display: grid; gap: 0; }
	.between { text-align: center; color: var(--muted); font-size: 15px; line-height: 16px; }
	.band { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); column-gap: 22px; row-gap: 0; align-items: stretch;
		border: 1px solid var(--line); border-radius: 12px; padding: 8px 10px 10px; background: var(--bg-sunk); }
	.ph { grid-row: 1; grid-column: var(--mf-cols); display: flex; align-items: baseline; gap: 0 8px; margin-bottom: 6px; min-width: 0; }
	.ph h3 { flex: none; }
	.runs { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.ph h3 { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; margin: 0; }
	.node { position: relative; grid-row: var(--mf-row); grid-column: var(--mf-col); min-width: 0; display: grid;
		border: 1px solid var(--line); border-radius: 9px; background: var(--bg-card); }
	.lower { margin-top: 22px; }
	.node.on { border-color: var(--accent); box-shadow: inset 3px 0 0 var(--accent); }
	.node.only { border-style: dashed; }
	.node.dormant { background: transparent; }
	.node.dormant .t { color: var(--muted); }
	.node.related { outline: 1px dashed var(--accent); outline-offset: 2px; }
	.node.open { background: color-mix(in srgb, var(--accent) 8%, var(--bg-card)); }
	.node.target { outline: 2px solid var(--accent); outline-offset: 2px; }
	.head { display: grid; gap: 3px; align-content: start; width: 100%; min-width: 0; text-align: left; background: none; border: 0; border-radius: 9px; padding: 6px 9px 7px; color: inherit; font: inherit; cursor: pointer; }
	.head:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
	.top { display: flex; align-items: flex-start; gap: 5px; min-width: 0; }
	.t { flex: 1 1 auto; min-width: 0; font-size: 13px; font-weight: 600; line-height: 1.3; }
	.chev { flex: none; display: flex; color: var(--muted); margin-top: 1px; transition: transform 0.18s ease; }
	.chev.open { transform: rotate(90deg); }
	.f, .cf { font-size: 12px; line-height: 1.4; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; overflow-wrap: anywhere; }
	.f.was { color: var(--muted); }
	/* The Analogy level: plain text instead of formulas, the modules' analogies in accent, caveats muted. */
	.an, .ca { font-size: 12.5px; line-height: 1.4; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }
	.an { -webkit-line-clamp: 5; line-clamp: 5; }
	.ca { color: var(--accent); }
	.ca .no { min-width: 0; margin-right: 2px; line-height: 1.4; }
	.cav { display: block; color: var(--muted); font-size: 12px; font-style: italic; margin-top: 2px; }
	.cav.clamp { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; margin-top: 0; }
	.intro { margin: 0; padding: 10px 14px; border-radius: 10px; background: color-mix(in srgb, var(--accent) 8%, var(--bg-card)); border: 1px solid var(--line); line-height: 1.5; }
	.ph.told { flex-wrap: wrap; }
	.ph-analogy { flex-basis: 100%; margin: 2px 0 0; font-size: 12.5px; line-height: 1.4; color: var(--text); }
	.analogy { margin: 0; padding: 8px 10px; border-radius: 8px; background: color-mix(in srgb, var(--accent) 8%, var(--bg-card)); line-height: 1.5; }
	.an-label { display: block; font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; font-weight: 600; }
	.analogy-line { color: var(--text); }
	.scale { margin-top: 4px; }
	.scale .pill { margin: 0 4px; }
	.row-analogy { font-size: 12.5px; font-weight: 400; margin-top: 4px; max-width: 34ch; }
	.cf { color: var(--accent); }
	.cf.res { color: var(--text); }
	.only-line { color: var(--muted); }
	.no { display: inline-block; flex: none; min-width: 30px; padding: 0 4px; border-radius: 5px; background: var(--bg-sunk); font: 600 11px/1.6 var(--mono); text-align: center; color: var(--muted); }
	.no.on { background: color-mix(in srgb, var(--accent) 14%, var(--bg-card)); color: var(--accent); }
	.cf .no { min-width: 0; margin-right: 2px; line-height: 1.4; }
	.arr { position: absolute; color: var(--muted); font-size: 15px; line-height: 1; pointer-events: none; }
	.arr.right { right: -11px; top: 50%; transform: translate(50%, -50%); }
	.arr.above { top: -11px; left: 50%; transform: translate(-50%, -50%); }
	.arr.narrow { display: none; }
	.loop { position: relative; grid-row: var(--mf-row); grid-column: var(--mf-col); display: flex; align-items: center; justify-content: center; gap: 6px; color: var(--muted); font-size: 13px; text-align: center; }
	.ring { font-size: 18px; color: var(--accent); }
	.narrow-only { display: none; }
	.flow-level .head { padding: 6px 9px; }

	/* A drawer lies under its node's row, across the band, with a caret at its node. */
	.drawer { position: relative; grid-row: var(--mf-row); grid-column: 1 / -1; margin-top: 10px; display: grid; gap: 8px;
		border: 1px solid var(--accent); border-radius: 10px; background: var(--bg-card); padding: 10px 14px 12px; }
	.caret { position: absolute; top: -7px; left: calc((var(--mf-col) - 0.5) / 4 * 100%); width: 12px; height: 12px; transform: translateX(-50%) rotate(45deg);
		background: var(--bg-card); border-left: 1px solid var(--accent); border-top: 1px solid var(--accent); }
	.d-head { display: flex; align-items: baseline; gap: 10px; }
	.d-head h4 { margin: 0; font-size: 14px; }
	.d-body { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr); gap: 12px 22px; }
	.d-main, .d-mods { display: grid; gap: 6px; align-content: start; min-width: 0; }
	.d-main p, .d-mods p { margin: 0; }
	.formula { overflow-wrap: anywhere; }
	.formula.more { color: var(--muted); }
	h5 { margin: 0; font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; font-weight: 600; }
	.mod { display: grid; gap: 3px; padding: 6px 8px; border-radius: 8px; border: 1px solid var(--line); }
	.mod.on { border-color: var(--accent); box-shadow: inset 3px 0 0 var(--accent); }
	.mod.on .formula { color: var(--accent); }
	.mod-head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
	.edges { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 2px 8px; font-size: 13px; }
	.ew { color: var(--muted); white-space: nowrap; }
	.edges ul { margin: 0; padding: 0; list-style: none; display: grid; gap: 2px; }
	.edges li.dim { color: var(--muted); }

	/* One column under 720 px of content width: each node with its drawer under it, in flow order. */
	@container (max-width: 720px) {
		.band { grid-template-columns: minmax(0, 1fr); }
		.ph, .node, .loop, .drawer { grid-row: auto; grid-column: auto; }
		.ph { margin-top: 6px; flex-wrap: wrap; }
		.runs { white-space: normal; }
		.lower { margin-top: 0; }
		.node.joins { margin-top: 22px; }
		.arr.right, .arr.above { display: none; }
		.node.joins .arr.narrow { display: block; top: -11px; left: 50%; transform: translate(-50%, -50%); }
		.loop { justify-content: flex-start; margin-top: 8px; }
		.wide-only { display: none; }
		.narrow-only { display: inline; }
		.caret { left: 24px; }
		.d-body { grid-template-columns: minmax(0, 1fr); }
	}

	/* Below the diagram: the modules, the glossary and the provenance, folded like lib/Section.svelte. */
	.part { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
	.part h2 { font-size: 15px; }
	.part-body { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; }
	.part-body p { margin: 0; }
	.fold-btn { display: inline-flex; align-items: center; gap: 6px; border: 0; background: none; padding: 2px 4px 2px 0; border-radius: 6px; font: inherit; color: inherit; cursor: pointer; text-align: left; }
	.fold-btn .chev { margin-top: 0; }
	th .no { margin-right: 4px; }
	th .pill { margin-top: 4px; }
	th .note { font-weight: 400; margin-top: 2px; }
	.changes { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; font-size: 13px; }
	.sources { display: grid; gap: 2px; }
	.show { padding: 3px 9px; font-size: 12px; }
	.show[aria-pressed='true'] { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); }
	.sub { font-size: 13px; margin: 4px 0 0; }
	.combos { margin: 0; padding: 0; list-style: none; display: grid; gap: 6px; font-size: 13px; }
	.combos .pill { margin-right: 6px; }
	.glossary { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 4px 14px; margin: 0; }
	.glossary dd { margin: 0; }
	.sources-list { margin: 0; padding-left: 18px; display: grid; gap: 2px; font-size: 13px; }
	@media (prefers-reduced-motion: reduce) { .chev { transition: none; } }
</style>
