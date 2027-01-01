<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { mayOpen } from './app.svelte';
	import {
		OFF_BAND, PHASES, STATISTICS, backendFit, backendLack, backendMethods, backendView, commandName, crossProblems, defaultBackend,
		explainLotse, fitReason, instrumentPhase, listed, paperLink, lotseOn, lotseView, methodName, paramProblem, phaseChoices, phasesOf,
		readsReference, RATING_TONE, scaleBrief, showExperimental, stageRuns, trainingBackends, valueOf,
		type LotseBackendView, type LotseChoice, type LotseManifest, type LotseModule, type LotseParam, type LotseScale
	} from './lotse.svelte';
	import { helping } from './help.svelte';
	import Icon from './Icon.svelte';
	import Modal from './Modal.svelte';
	// Width of the details sidebar on the right of the loop, in px; the dialog widens by it.
	const SIDE_WIDTH = 360;

	// The Lotse panel as a flow diagram of the training loop: reference text → before training → every step → after
	// training (→ across runs), built only from the manifest's slots and the modules' hooks, so admin plugins and modules of
	// other packages land in their place without a line here. Each module is a tile with a switch; a slot holds one module,
	// so its switches act as a radio group. Instruments sit on a line under the loop. A click on a tile opens its full view
	// in a sidebar on the right; the same tile, × or Escape closes it. Lotse's stage decides what is shown (ready;
	// experimental after the toggle or while chosen; planned never), the step's command and method what can be switched on.
	// Above the loop, *Trained by* chooses the backend that runs the loop: it greys the modules that it does not run, and
	// each stage says where it runs. A backend's name opens it in the same sidebar. Changes apply with Apply; Cancel keeps
	// the old.
	let { manifest, choice, command, method, title, references, suggestion = null, models, onapply, onclose }: {
		manifest: LotseManifest;
		choice: LotseChoice;
		command: string;
		method: string;
		title: string; // "step 4 · Fine-tuning (SFT, LoRA)"
		references: { id: string; name: string; why?: string }[]; // why: the reason it cannot be the reference text
		suggestion?: string | null; // the reference text of the nearest earlier step
		models: string[]; // paths of research models, offered for path settings
		onapply: (choice: LotseChoice) => void;
		onclose: () => void;
	} = $props();

	// The panel edits a copy of the choice taken when it opens; the manifest does not change while it is open.
	const opened = untrack(() => ({ manifest, start: $state.snapshot(choice) as LotseChoice }));
	const { start } = opened;
	const support = new Set(opened.manifest.modules.flatMap((m) => m.requires));
	const byId = new Map(opened.manifest.modules.map((m) => [m.id, m]));
	const key = (m: LotseModule, p: LotseParam) => `${m.id}.${p.name}`;
	let sel = $state<Record<string, string>>(Object.fromEntries(opened.manifest.slots.map((s) => [s.id, opened.manifest.modules.find((m) => m.slot === s.id && m.id in start.modules)?.id ?? ''])));
	let picked = $state<Record<string, boolean>>(Object.fromEntries(opened.manifest.modules.filter((m) => m.slot === null && !support.has(m.id)).map((m) => [m.id, m.id in start.modules])));
	let raw = $state<Record<string, string | boolean>>(Object.fromEntries(opened.manifest.modules.flatMap((m) => m.params.map((p) => {
		const v = valueOf(m, p, start);
		return [key(m, p), p.type === 'bool' ? !!v : v === null || v === undefined ? '' : String(v)];
	}))));
	let reference = $state<string | null>(start.reference);
	let failed = $state(false); // Apply was pressed while something is invalid
	// The training backend and the choices of phases other than the loop (only those that differ from the first are stored).
	const fallback = defaultBackend(opened.manifest);
	let backend = $state(start.backend || fallback);
	let phaseSel = $state<Record<string, string>>({ ...(start.phases ?? {}) });
	let suspended = $state<string[]>([]); // modules switched off by a change of the backend, switched on again by changing back
	// The training backends of the manifest, and the chosen one even when this Lotse no longer has it.
	const known = trainingBackends(opened.manifest);
	const startBackend = start.backend || fallback;
	const backends = known.some((b) => b.id === startBackend) ? known : [...known, backendView(startBackend, opened.manifest)];
	const backendNow = $derived(backendView(backend, manifest));

	const chosen = $derived([...Object.values(sel).filter(Boolean), ...Object.entries(picked).filter(([, on]) => on).map(([id]) => id)]);
	const needed = $derived(new Set(chosen.flatMap((id) => byId.get(id)?.requires ?? [])));
	const active = $derived(new Set([...chosen, ...needed]));
	const isChosen = (id: string) => start.modules[id] !== undefined || active.has(id);
	const shown = (m: LotseModule) => listed(m, isChosen);
	const reads = $derived([...active].some((id) => readsReference(byId.get(id)!)));
	const readers = $derived(chosen.filter((id) => readsReference(byId.get(id)!)).map((id) => byId.get(id)!.number));
	const experimentalCount = $derived(manifest.modules.filter((m) => m.stage === 'experimental').length);
	const nothingListed = $derived(!manifest.modules.some(shown));
	const on = $derived(lotseOn(manifest));

	function parse(p: LotseParam, value: string | boolean): unknown {
		if (p.type === 'bool') return !!value;
		const text = String(value).trim();
		if (p.type === 'choice' || p.type === 'path') return text;
		return text === '' ? p.default : Number(text);
	}
	const problems = $derived(Object.fromEntries(manifest.modules.filter((m) => active.has(m.id)).flatMap((m) =>
		m.params.map((p) => [key(m, p), paramProblem(p, parse(p, raw[key(m, p)]))]).filter(([, text]) => text))) as Record<string, string>);
	const result = $derived.by((): LotseChoice => {
		const modules: Record<string, Record<string, unknown>> = {};
		for (const id of active) {
			const m = byId.get(id)!;
			// Only what differs from the default is stored.
			modules[id] = Object.fromEntries(m.params.map((p) => [p.name, parse(p, raw[key(m, p)])]).filter(([name, v]) => v !== m.params.find((p) => p.name === name)!.default));
		}
		const phases = Object.fromEntries(Object.entries(phaseSel).filter(([id, value]) => manifest.phases?.find((p) => p.id === id)?.choices[0]?.id !== value));
		return { modules, reference: reads ? reference : null, ...(backend !== fallback ? { backend } : {}), ...(Object.keys(phases).length ? { phases } : {}) };
	});
	const cross = $derived(crossProblems(result, manifest, method));
	const chosenReference = $derived(references.find((d) => d.id === reference));
	const referenceProblem = $derived(!reads ? '' : !reference ? 'Choose the reference text.' : !chosenReference ? 'This dataset is no longer here: choose another one.' : chosenReference.why ? `It ${chosenReference.why}: choose another one.` : '');
	const invalid = $derived(Object.keys(problems).length > 0 || cross.length > 0 || !!referenceProblem);

	// Only the reference text of the nearest earlier step is suggested, never just the first dataset (rule 5).
	$effect(() => {
		if (reads && !reference && suggestion && references.some((d) => d.id === suggestion && !d.why)) reference = suggestion;
	});

	function apply() {
		if (invalid) return void (failed = true);
		onapply(result);
		onclose();
	}
	function plain() {
		for (const s of Object.keys(sel)) sel[s] = '';
		for (const i of Object.keys(picked)) picked[i] = false;
		backend = fallback;
		phaseSel = {};
		suspended = [];
		notice = '';
	}
	const names = (ids: string[]) => ids.map((id) => `${byId.get(id)!.number} ${byId.get(id)!.title}`).join(', ');
	/** Another backend switches off the chosen modules that it does not run and names them; the modules that an earlier
	 *  change switched off come back when the new backend runs them and their place is still free. */
	function chooseBackend(id: string) {
		if (id === backend) return;
		backend = id;
		const back: string[] = [];
		suspended = suspended.filter((mid) => {
			const m = byId.get(mid)!;
			if (backendLack(m, id, manifest) || fitReason(m, command, method)) return true;
			if (m.slot === null) picked[m.id] = true;
			else if (!sel[m.slot]) sel[m.slot] = m.id;
			else return false; // its place holds another module now
			back.push(mid);
			return false;
		});
		const off: string[] = [];
		for (const [slot, mid] of Object.entries(sel)) if (mid && backendLack(byId.get(mid)!, id, manifest)) { sel[slot] = ''; off.push(mid); }
		for (const [mid, on] of Object.entries(picked)) if (on && backendLack(byId.get(mid)!, id, manifest)) { picked[mid] = false; off.push(mid); }
		suspended = [...suspended, ...off];
		const title = backendView(id, manifest).title;
		notice = [off.length ? `Switched off for ${title}: ${names(off)}.` : '', back.length ? `Switched on again: ${names(back)}.` : ''].filter(Boolean).join(' ');
	}
	// A slot holds one module: switching one on switches the other off, and says so.
	let notice = $state('');
	function toggle(m: LotseModule, on: boolean) {
		notice = '';
		if (m.slot === null) return void (picked[m.id] = on);
		const before = sel[m.slot];
		if (on && before && before !== m.id) {
			const old = byId.get(before)!;
			notice = `Switched off ${old.number} ${old.title}: ${manifest.slots.find((s) => s.id === m.slot)?.title ?? m.slot} holds one module.`;
		}
		sel[m.slot] = on ? m.id : before === m.id ? '' : before;
	}
	const isOn = (m: LotseModule) => (m.slot === null ? active.has(m.id) : sel[m.slot] === m.id);

	// The full view of one tile or backend, in the sidebar. Focus goes to its heading and back to the tile or the backend's
	// name when it closes.
	let openId = $state<string | null>(null);
	let openBackendId = $state<string | null>(null);
	let panel: HTMLDivElement;
	const openModule = $derived(openId ? byId.get(openId) ?? null : null);
	const openBackend = $derived(openBackendId ? backends.find((b) => b.id === openBackendId) ?? backendView(openBackendId, manifest) : null);
	const sideOpen = $derived(!!openModule || !!openBackend);
	async function openTile(id: string) {
		if (openId === id) return closeSide();
		openId = id;
		openBackendId = null;
		await tick();
		panel.querySelector<HTMLElement>('#lotse-side-title')?.focus();
	}
	async function openBackendSide(id: string) {
		if (openBackendId === id) return closeSide();
		openBackendId = id;
		openId = null;
		await tick();
		panel.querySelector<HTMLElement>('#lotse-side-title')?.focus();
	}
	async function closeSide() {
		const id = openId;
		const bid = openBackendId;
		openId = null;
		openBackendId = null;
		await tick();
		const back = bid ? `[data-testid=lotse-backend-open][data-backend="${bid}"]` : `[data-testid=lotse-module][data-module="${id}"] .tile-open`;
		panel.querySelector<HTMLElement>(back)?.focus();
	}
	function keydown(e: KeyboardEvent) {
		// Escape closes the sidebar first; the dialog closes only on the next one.
		if (e.key === 'Escape' && (openId || openBackendId)) {
			e.preventDefault();
			e.stopPropagation();
			closeSide();
		}
	}
	function explain(title: string, text: string, el: Element) {
		helping.armed = false;
		helping.open = { id: 'step.advanced', topic: { title, text }, name: '', note: '', at: el.getBoundingClientRect() };
	}
	/** Why a module cannot be switched on: the training type first (another backend would not help), then the backend. */
	const why = (m: LotseModule) => {
		const lack = backendLack(m, backend, manifest);
		return fitReason(m, command, method) || (lack ? `not on ${backendNow.title}: ${lack}` : '');
	};
	const cap = (t: string) => t[0].toUpperCase() + t.slice(1);
	/** A source link's text: the arXiv id, else the host. */
	const sourceLabel = (url: string) => /arxiv\.org\/abs\/([\w.]+)/.exec(url)?.[1]?.replace(/^/, 'arXiv ') ?? url.replace(/^https?:\/\/([^/]+).*$/, '$1');
	// The modules that a backend is measured against: every listed one that can be chosen (not the automatic helpers).
	const countable = $derived(manifest.modules.filter((m) => shown(m) && !(m.slot === null && support.has(m.id))));
	const lacking = (b: LotseBackendView) => countable.filter((m) => backendLack(m, b.id, manifest));
	/** Why a backend cannot be chosen for this step, or ''. */
	const backendWhy = (b: LotseBackendView) => (b.state !== 'ready' ? b.reason : backendFit(b, command, method));
	/** The line under a backend's name: the reason when it cannot be chosen, else how many of the listed modules it runs. */
	const backendLine = (b: LotseBackendView) => {
		const no = backendWhy(b);
		if (no) return no;
		const n = countable.length - lacking(b).length;
		return n === countable.length ? 'Runs every module' : `Runs ${n} of ${countable.length} modules`;
	};
	/** Where a stage runs: the loop on the backend, everything else as Python in Lotse's launcher. */
	const where = (stage: string) => (stageRuns(stage, manifest) === 'backend' ? `on ${backendNow.title}` : 'in Python');

	// A slot shows while one of its modules is listed; Across runs only with a listed slot. Instruments go on the line
	// under the loop, automatic helpers in their phase; the reference statistics open the loop.
	const columns = $derived(PHASES.map((ph) => ({
		...ph,
		slots: manifest.slots.filter((s) => s.phase === ph.id && manifest.modules.some((m) => m.slot === s.id && shown(m))),
		support: manifest.modules.filter((m) => m.slot === null && support.has(m.id) && !readsReference(m) && instrumentPhase(m) === ph.id && active.has(m.id))
	})).filter((c) => c.slots.length || c.support.length));
	const instruments = $derived(manifest.modules.filter((m) => m.slot === null && !support.has(m.id) && shown(m)));
	const phaseTitle = (id: string) => PHASES.find((p) => p.id === id)?.title.toLowerCase() ?? id;
	const crossOf = (m: LotseModule) => cross.filter((c) => c.module === m.id);
	const count = $derived(chosen.length);
	const statistics = $derived(byId.get(STATISTICS));
	const showReference = $derived(!!statistics && (shown(statistics) || active.has(STATISTICS)));
	const autoFor = (m: LotseModule) => chosen.filter((id) => byId.get(id)?.requires.includes(m.id)).map((id) => byId.get(id)!.number);
	/** The tile's line under its title: why it does not fit, else what it does. */
	const sub = (m: LotseModule) => {
		const off = why(m);
		if (off) return cap(off);
		if (support.has(m.id) && m.slot === null) {
			const f = autoFor(m);
			const auto = f.length ? `auto, for ${f.length > 1 ? `${f.slice(0, -1).join(', ')} and ${f.at(-1)}` : f[0]}` : 'auto';
			if (m.id === STATISTICS && active.has(m.id)) return `${chosenReference ? `On ${chosenReference.name}` : 'Reference text: choose one'} · ${auto}`;
			return f.length ? cap(auto) : 'Added when a module needs it';
		}
		return m.summary;
	};
</script>

{#snippet marks(m: LotseModule)}
	{#if m.stage === 'experimental'}<span class="pill stage">experimental</span>{/if}
	{#if m.source === 'plugin'}<span class="pill plugin" title={m.plugin ? `Plugin file ${m.plugin}` : 'Provided by an admin of this server'}>Admin plugin</span>{/if}
{/snippet}

{#snippet switcher(m: LotseModule, where: string)}
	{@const off = why(m)}
	{#if support.has(m.id) && m.slot === null}
		<label class="switch" title="Switched on automatically while a module needs it">
			<input type="checkbox" role="switch" checked={active.has(m.id)} disabled data-testid="lotse-switch-{m.id}{where}" />
			<span class="track" aria-hidden="true"></span><span class="sr">{m.title}: added automatically while a module needs it</span>
		</label>
	{:else}
		<label class="switch" title={off ? cap(off) : isOn(m) ? 'Switch off' : 'Switch on'}>
			<input type="checkbox" role="switch" checked={isOn(m)} disabled={!!off && !isOn(m)} data-testid="lotse-switch-{m.id}{where}"
				aria-describedby={off ? `why-${m.id}${where}` : undefined} onchange={(e) => toggle(m, e.currentTarget.checked)} />
			<span class="track" aria-hidden="true"></span><span class="sr">Use {m.number} {m.title}</span>
		</label>
	{/if}
{/snippet}

{#snippet tile(m: LotseModule)}
	{@const off = why(m)}
	<div class="tile" class:on={active.has(m.id)} class:off={!!off} class:open={openId === m.id} data-testid="lotse-module" data-module={m.id}>
		<button class="tile-open" type="button" aria-expanded={openId === m.id} aria-controls="lotse-side" data-testid="lotse-tile-open"
			aria-describedby="why-{m.id}" onclick={() => openTile(m.id)}>
			<span class="head"><span class="no">{m.number}</span> <span class="t">{m.title}</span></span>
			<span class="marks">{@render marks(m)}</span>
			{#if m.scale}{@render scaleLine(m.scale)}{/if}
			<span class="sub small" id="why-{m.id}">{sub(m)}</span>
		</button>
		{@render switcher(m, '')}
	</div>
{/snippet}

{#snippet scaleLine(sc: LotseScale)}
	{@const b = scaleBrief(sc)}
	<span class="scale" data-testid="lotse-scale" title="Helps: {sc.helps}. Lotse tested: {sc.tested}.">Helps: {b.helps} · {#if b.size}tested {b.size}{#if b.mark}
		<span class="mark" class:fails={b.mark === 'fails'} aria-hidden="true">{b.mark === 'passes' ? '✓' : '✗'}</span><span class="sr">, {b.mark}</span>{/if}{:else}not tested{/if}</span>
{/snippet}

{#snippet slotGroup(s: (typeof manifest.slots)[number])}
	<div class="slot" role="group" aria-labelledby="slot-{s.id}" data-testid="lotse-slot" data-slot={s.id}>
		<div class="slot-head"><span class="slot-title" id="slot-{s.id}">{s.title}</span>
			{#if !sel[s.id]}<span class="small muted classical">Classical: {s.classical}</span>{/if}</div>
		{#each manifest.modules.filter((m) => m.slot === s.id && shown(m)) as m (m.id)}{@render tile(m)}{/each}
	</div>
{/snippet}

{#snippet params(m: LotseModule)}
	{#if m.params.length}
		<div class="params" role="group" aria-label="Settings of {m.title}">
			{#each m.params as p (p.name)}
				{@const k = key(m, p)}
				{@const id = `lp-${m.id}-${p.name}`}
				<div class="param" class:changed={parse(p, raw[k]) !== p.default}>
					{#if p.type === 'bool'}
						<label class="check"><input type="checkbox" {id} checked={!!raw[k]} onchange={(e) => (raw[k] = e.currentTarget.checked)} /> <span>{p.label}</span></label>
					{:else}
						<label for={id}>{p.label}</label>
						{#if p.type === 'choice'}
							<select {id} value={String(raw[k])} onchange={(e) => (raw[k] = e.currentTarget.value)}>
								{#each p.choices ?? [] as c (c)}<option value={c}>{c}</option>{/each}
							</select>
						{:else if p.type === 'path'}
							<input {id} class="path" list="lotse-models" placeholder="/models/NAME" value={String(raw[k])} aria-invalid={!!problems[k] || crossOf(m).length > 0}
								aria-describedby="{id}-err" oninput={(e) => (raw[k] = e.currentTarget.value)} />
						{:else}
							<input {id} type="number" inputmode="decimal" min={p.min} max={p.max} step={p.type === 'int' ? 1 : 'any'} placeholder={String(p.default)}
								value={String(raw[k])} aria-invalid={!!problems[k]} aria-describedby="{id}-err" oninput={(e) => (raw[k] = e.currentTarget.value)} />
						{/if}
					{/if}
					<button class="info" type="button" aria-haspopup="dialog" aria-label="What is this? {p.label}" title={p.help}
						onclick={(e) => explain(`${p.label} (${m.title})`, `${p.help}${p.min !== undefined ? ` From ${p.min} to ${p.max}.` : ''} Default ${p.default === '' ? 'none' : String(p.default)}.`, e.currentTarget)}><span aria-hidden="true">i</span></button>
					{#if problems[k]}<span class="err small" id="{id}-err" role="alert">{problems[k]}</span>{/if}
				</div>
			{/each}
		</div>
	{/if}
	{#each crossOf(m) as c (c.text)}<p class="err small" role="alert">{c.text}</p>{/each}
{/snippet}

{#snippet referenceBox()}
	<div class="reference" data-testid="lotse-reference-box">
		<span class="ref-label"><label for="lotse-reference">Reference text</label> <button class="info" type="button" aria-haspopup="dialog" aria-label="What is this? Reference text" title="What is this?" onclick={(e) => explainLotse('lotse.reference', e.currentTarget)}><span aria-hidden="true">i</span></button></span>
		<select id="lotse-reference" data-testid="lotse-reference" aria-invalid={!!referenceProblem} aria-describedby="lotse-reference-note"
			value={reference ?? ''} onchange={(e) => (reference = e.currentTarget.value || null)}>
			<option value="" disabled>Choose a research dataset</option>
			{#each references as d (d.id)}<option value={d.id} disabled={!!d.why}>{d.name}{d.why ? ` (${d.why})` : ''}</option>{/each}
		</select>
		<span class="small" class:err={failed && !!referenceProblem} class:muted={!failed || !referenceProblem} id="lotse-reference-note">
			{#if !references.some((d) => !d.why)}No other research dataset is here yet: add one under Data.
			{:else if referenceProblem && (failed || reference)}{referenceProblem}
			{:else}General text whose handling the model keeps. Read by {readers.join(' and ') || 'the statistics'}.{/if}
		</span>
	</div>
{/snippet}

{#snippet side(m: LotseModule)}
	{@const off = why(m)}
	{@const slot = manifest.slots.find((s) => s.id === m.slot)}
	{@const auto = support.has(m.id) && m.slot === null}
	<aside class="side" id="lotse-side" aria-labelledby="lotse-side-title" data-testid="lotse-side" data-module={m.id}>
		<div class="side-head">
			<h3 id="lotse-side-title" tabindex="-1"><span class="no">{m.number}</span> {m.title}</h3>
			<button class="btn ghost icon-btn" type="button" aria-label="Close the details of {m.title}" data-testid="lotse-side-close" onclick={closeSide}><Icon name="close" /></button>
		</div>
		<div class="side-body">
			<p class="small muted place">{slot ? `${slot.title} · ${phaseTitle(slot.phase)}` : auto ? `Helper · ${phaseTitle(instrumentPhase(m))}` : `Instrument · ${phaseTitle(instrumentPhase(m))}`}
				{@render marks(m)}</p>
			<div class="side-switch">{@render switcher(m, '-side')}
				<span class="small">{auto ? sub(m) : isOn(m) ? 'On' : off ? 'Cannot be switched on' : slot ? `Off: ${slot.classical}` : 'Off'}</span></div>
			{#if off}<p class="why small" id="why-{m.id}-side">{cap(off)}</p>{/if}
			<p class="summary">{m.summary}</p>
			{#each phasesOf(m, manifest) as ph (ph.id)}
				{@const choices = phaseChoices(ph, manifest)}
				{@const value = phaseSel[ph.id] ?? ph.choices[0].id}
				<div class="phase-choice" data-testid="lotse-phase" data-phase={ph.id}>
					<label class="check"><span>{ph.title}: from</span>
						<select data-testid="lotse-phase-{ph.id}" value={value} aria-describedby="phase-{ph.id}-why" onchange={(e) => (phaseSel = { ...phaseSel, [ph.id]: e.currentTarget.value })}>
							{#each choices as c (c.id)}<option value={c.id} disabled={!!c.why && c.id !== value}>{c.title}{c.why ? ' (not available)' : ''}</option>{/each}
						</select></label>
					{#if choices.some((c) => c.why)}<span class="small muted" id="phase-{ph.id}-why">{choices.filter((c) => c.why).map((c) => c.why).join(' ')}</span>{/if}
				</div>
			{/each}
			{#if readsReference(m) && reads}{@render referenceBox()}{/if}
			{#if m.params.length}
				<h4>Settings</h4>
				{#if !active.has(m.id)}<p class="small muted">They apply once the module is on.</p>{/if}
				{@render params(m)}
			{/if}
			{#if m.pros?.length || m.cons?.length}
				<h4>Probable advantages and disadvantages</h4>
				<ul class="pc small">
					{#each m.pros ?? [] as t (t)}<li class="pro"><span aria-hidden="true">+</span><span class="sr">Advantage:</span> {t}</li>{/each}
					{#each m.cons ?? [] as t (t)}<li class="con"><span aria-hidden="true">−</span><span class="sr">Disadvantage:</span> {t}</li>{/each}
				</ul>
			{/if}
			{#if m.cost}<p class="small"><strong>Extra work:</strong> {m.cost}</p>{/if}
			{#if m.scale}
				<h4>Model size</h4>
				<dl class="scale-full small" data-testid="lotse-scale-full">
					<dt>Helps</dt><dd>{m.scale.helps}</dd>
					<dt>Lotse tested</dt><dd>{m.scale.tested}</dd>
					<dt>Evidence</dt><dd><span class="pill {RATING_TONE[m.scale.rating] ?? ''}" data-testid="lotse-scale-rating">{m.scale.rating === 'none' ? 'not rated' : m.scale.rating}</span>
						{#if m.scale.source}<a href={m.scale.source} target="_blank" rel="noopener noreferrer">{sourceLabel(m.scale.source)} <Icon name="external" size={12} /></a>{/if}</dd>
				</dl>
			{/if}
			{#if m.requires.length}<p class="small"><strong>Needs:</strong> {m.requires.map((id) => byId.get(id)?.title.toLowerCase() ?? id).join(', ')}, added automatically.</p>{/if}
			<p class="small muted">Fits {m.commands.map(commandName).join(', ')} with {m.methods.map(methodName).join(', ')}.</p>
			{#if m.papers.length}
				<h4>{m.papers.length === 1 ? 'Paper' : 'Papers'}</h4>
				<ul class="papers small">{#each m.papers as id (id)}{@const href = paperLink(id)}<li>{#if href}<a {href} target="_blank" rel="noopener noreferrer">arXiv {id}</a>{:else}{id}{/if}</li>{/each}</ul>
			{/if}
			{#if m.source === 'plugin'}<p class="small">Provided by an admin of this server{m.plugin ? ` as the file ${m.plugin}` : ''}.</p>{/if}
		</div>
	</aside>
{/snippet}

{#snippet backendSide(b: LotseBackendView)}
	{@const no = backendWhy(b)}
	{@const missing = lacking(b)}
	{@const methods = backendMethods(b)}
	<aside class="side" id="lotse-side" aria-labelledby="lotse-side-title" data-testid="lotse-side" data-backend={b.id}>
		<div class="side-head">
			<h3 id="lotse-side-title" tabindex="-1">{b.title}</h3>
			<button class="btn ghost icon-btn" type="button" aria-label="Close the details of {b.title}" data-testid="lotse-side-close" onclick={closeSide}><Icon name="close" /></button>
		</div>
		<div class="side-body">
			<p class="small muted place">Training backend{#if b.stage === 'experimental'}<span class="pill stage">experimental</span>{/if}</p>
			<p class="small" class:warn={b.state !== 'ready'} data-testid="lotse-backend-state">{b.state === 'ready' ? '' : '⚠ '}{b.reason}</p>
			{#if b.state === 'ready' && no}<p class="why small">{no}</p>{/if}
			{#if b.summary}<p class="summary">{b.summary}</p>{/if}
			{#if b.commands || methods}
				<p class="small">Trains {(b.commands ?? []).map(commandName).join(', ') || 'every type'}{methods ? ` with ${methods.map(methodName).join(', ')}` : ''}{Array.isArray(b.model_types) && b.model_types.length ? `; ${b.model_types.join(', ')} models only` : ''}.</p>
			{/if}
			{#if b.pros?.length || b.cons?.length}
				<h4>Probable advantages and disadvantages</h4>
				<ul class="pc small">
					{#each b.pros ?? [] as t (t)}<li class="pro"><span aria-hidden="true">+</span><span class="sr">Advantage:</span> {t}</li>{/each}
					{#each b.cons ?? [] as t (t)}<li class="con"><span aria-hidden="true">−</span><span class="sr">Disadvantage:</span> {t}</li>{/each}
				</ul>
			{/if}
			<p class="small" data-testid="lotse-backend-lacks">{#if missing.length}<strong>Does not run:</strong> {missing.map((m) => m.number).join(', ')}{:else}Runs every listed module.{/if}</p>
			{#if b.versions && Object.keys(b.versions).length}<p class="small muted">Versions: {Object.entries(b.versions).map(([k, v]) => `${k} ${v}`).join(', ')}</p>{/if}
			<p class="small muted">Before and after training, modules run as Python on every backend; this backend runs the loop of every step.</p>
		</div>
	</aside>
{/snippet}

{#snippet trainedBy()}
	<fieldset class="backends" data-testid="lotse-backends">
		<legend>Trained by <button class="info" type="button" aria-haspopup="dialog" aria-label="What is this? Trained by" title="What is this?" onclick={(e) => explainLotse('lotse.backends', e.currentTarget)}><span aria-hidden="true">i</span></button></legend>
		<div class="backend-list">
			{#each backends as b (b.id)}
				{@const no = backendWhy(b)}
				<div class="backend" class:chosen={backend === b.id} class:off={!!no} data-testid="lotse-backend" data-backend={b.id} data-state={b.state}>
					<input type="radio" name="lotse-backend" id="lb-{b.id}" value={b.id} checked={backend === b.id} disabled={!!no && backend !== b.id}
						aria-label={b.title} aria-describedby="lb-{b.id}-line" data-testid="lotse-backend-radio" onchange={() => chooseBackend(b.id)} />
					<span class="backend-text">
						<span class="backend-name"><button class="link name" type="button" data-testid="lotse-backend-open" data-backend={b.id} aria-expanded={openBackendId === b.id}
							aria-controls="lotse-side" aria-describedby="lb-{b.id}-line" onclick={() => openBackendSide(b.id)}>{b.title}</button>
							{#if b.stage === 'experimental'}<span class="pill stage">experimental</span>{/if}</span>
						<span class="small" class:muted={!no} class:warn={!!no} id="lb-{b.id}-line" data-testid="lotse-backend-line">{backendLine(b)}</span>
					</span>
				</div>
			{/each}
		</div>
	</fieldset>
{/snippet}

<!-- The details open beside the loop on the right; the dialog grows by their width, so the loop keeps its own. -->
<Modal label="Lotse modules of {title}" size={sideOpen ? 1180 + SIDE_WIDTH : 1180} {onclose}>
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div class="panel" data-help="step.advanced" data-testid="lotse-panel" bind:this={panel} onkeydown={keydown}>
		<header>
			<div class="row wrap top">
				<h2 class="grow">Lotse · {title}</h2>
				{#if experimentalCount}
					<label class="check small toggle"><input type="checkbox" data-testid="lotse-show-experimental" checked={lotseView.experimental}
						onchange={(e) => showExperimental(e.currentTarget.checked)} /> Show experimental modules ({experimentalCount})</label>
				{/if}
				<span class="pill" title="Version of Lotse{manifest.swift ? `, for MS-SWIFT ${manifest.swift}` : ''}">Lotse {manifest.lotse}</span>
				<button class="btn ghost icon-btn" type="button" aria-label="Close without changes" onclick={onclose}><Icon name="close" /></button>
			</div>
			<p class="small muted intro">MS-SWIFT's training loop from left to right; each tile is a module where it works. A place holds one module,
				so switching one on switches the other off. Greyed tiles do not fit {commandName(command)} with {methodName(method)}. Click a tile for everything about it.
				<button class="info" type="button" aria-haspopup="dialog" aria-label="What is this? The Lotse panel" title="What is this?" onclick={(e) => explainLotse('lotse.panel', e.currentTarget)}><span aria-hidden="true">i</span></button></p>
			{#if backends.length > 1}{@render trainedBy()}{/if}
		</header>
		{#if !on}
			<div class="offband small" role="status" data-testid="lotse-panel-off"><span>⚠ {OFF_BAND}</span>
				{#if mayOpen('config')}<a class="btn" href="#/system/config" onclick={onclose}>Open Configuration</a>{/if}</div>
		{/if}

		<div class="body" class:with-side={sideOpen} style:--side-width="{SIDE_WIDTH}px">
			<div class="diagram">
				{#if notice}<p class="notice small" role="status" data-testid="lotse-panel-notice">⚠ {notice}</p>{/if}
				{#if nothingListed}
					<div class="empty" data-testid="lotse-empty">
						<p>No module of Lotse {manifest.lotse} is marked ready yet.{#if experimentalCount} {experimentalCount} experimental modules can be tried:{/if}</p>
						{#if experimentalCount}<button class="btn" type="button" onclick={() => showExperimental(true)}>Show experimental modules</button>{/if}
					</div>
				{:else}
					<ol class="flow" aria-label="The training loop">
						{#if showReference && statistics}
							<li class="phase reference-stage" data-testid="lotse-stage" data-stage="reference">
								<h3>Reference text</h3><span class="where small muted" data-testid="lotse-stage-where">{where('reference')}</span>
								{@render tile(statistics)}
							</li>
						{/if}
						{#each columns as c (c.id)}
							<li class="phase" data-testid="lotse-stage" data-stage={c.id}>
								<h3>{c.title}</h3><span class="where small muted" data-testid="lotse-stage-where">{where(c.id)}</span>
								{#each c.support as m (m.id)}{@render tile(m)}{/each}
								{#each c.slots as s (s.id)}{@render slotGroup(s)}{/each}
							</li>
						{/each}
					</ol>
					{#if instruments.length}
						<div class="rail" data-testid="lotse-instruments" role="group" aria-labelledby="rail-title">
							<h3 id="rail-title">Instruments <span class="small muted">watch the loop, change nothing in training</span></h3>
							<div class="rail-tiles">
								{#each instruments as m (m.id)}
									<div class="instrument" data-testid="lotse-instrument" data-module={m.id} data-phase={instrumentPhase(m)}>
										<span class="small muted">{phaseTitle(instrumentPhase(m))}</span>{@render tile(m)}
									</div>
								{/each}
							</div>
						</div>
					{/if}
				{/if}
			</div>
			{#if openModule}{@render side(openModule)}{:else if openBackend}{@render backendSide(openBackend)}{/if}
			<datalist id="lotse-models">{#each models as path (path)}<option value={path}></option>{/each}</datalist>
		</div>

		<footer class="row wrap">
			<span class="small grow" role="status" aria-live="polite">
				{#if failed && invalid}<span class="err">Correct the marked settings first{referenceProblem ? ': the reference text is on the reference statistics tile' : ''}.</span>
				{:else if count}{count} module{count === 1 ? '' : 's'} chosen{needed.size ? `, ${[...needed].map((id) => `the ${byId.get(id)!.title.toLowerCase()}`).join(' and ')} added automatically` : ''}{backend !== fallback ? `, trained by ${backendNow.title}` : ''}.
				{:else if backend !== fallback}No module, trained by {backendNow.title}.
				{:else}<span class="muted">No module: plain MS-SWIFT.</span>{/if}
			</span>
			<button class="btn" type="button" data-testid="lotse-plain" disabled={!count && backend === fallback && !Object.keys(phaseSel).length} onclick={plain}>Plain MS-SWIFT</button>
			<button class="btn" type="button" onclick={onclose}>Cancel</button>
			<button class="btn primary" type="button" data-testid="lotse-apply" aria-disabled={invalid} onclick={apply}>Apply</button>
		</footer>
	</div>
</Modal>

<style>
	.panel { display: flex; flex-direction: column; max-height: calc(90vh - 2px); }
	header { padding: 14px 18px 8px; display: grid; gap: 4px; }
	.top { gap: 8px 12px; }
	.intro { margin: 0; max-width: 900px; }
	footer { padding: 12px 18px; gap: 8px 12px; border-top: 1px solid var(--line); align-items: center; }
	/* The sidebar on the left, the diagram on the right; each scrolls on its own. */
	.body { position: relative; flex: 1 1 auto; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr); }
	.body.with-side { grid-template-columns: minmax(0, 1fr) var(--side-width); }
	.diagram { overflow: auto; padding: 0 18px 14px; display: grid; gap: 12px; align-content: start; min-height: 0; }
	.with-side .diagram { padding-right: 14px; }
	.side { border-left: 1px solid var(--line); background: var(--bg-sunk); display: flex; flex-direction: column; min-height: 0; }
	.side-head { display: flex; align-items: flex-start; gap: 8px; padding: 10px 12px 6px 16px; border-bottom: 1px solid var(--line); }
	.side-head h3 { flex: 1; font-size: 15px; margin: 2px 0 0; }
	.side-head h3:focus { outline: none; }
	.side-body { overflow-y: auto; padding: 10px 16px 16px; display: grid; gap: 8px; align-content: start; }
	.side-body p { margin: 0; }
	.side-body h4 { margin: 4px 0 0; font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
	.side-switch { display: flex; align-items: center; gap: 8px; }
	.place { display: flex; flex-wrap: wrap; gap: 4px 6px; align-items: center; }
	.summary { font-size: 13px; }
	.papers { margin: 0; padding-left: 18px; }
	/* The loop: stages side by side with arrows between; under 900 px a list. */
	.flow { list-style: none; margin: 0; padding: 0; display: flex; gap: 22px; align-items: stretch; }
	.phase { position: relative; flex: 1 1 0; min-width: 180px; display: grid; gap: 8px; align-content: start; border: 1px solid var(--line); border-radius: 12px; padding: 10px; background: var(--bg-sunk); }
	.phase + .phase::before { content: '→'; position: absolute; left: -19px; top: 50%; transform: translateY(-50%); color: var(--muted); font-size: 16px; }
	.reference-stage { flex: 0 0 180px; }
	.phase h3, .rail h3 { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; margin: 0; }
	.rail h3 span { text-transform: none; letter-spacing: 0; font-weight: 400; }
	.slot { display: grid; gap: 6px; border: 1px dashed var(--line); border-radius: 10px; padding: 6px; }
	.slot-head { display: grid; gap: 1px; padding: 0 2px; }
	.slot-title { font-weight: 600; font-size: 13px; }
	.classical { font-size: 11px; }
	.tile { display: flex; align-items: flex-start; gap: 6px; border: 1px solid var(--line); border-radius: 9px; background: var(--bg-card); padding: 6px 8px; min-width: 0; }
	.tile.on { border-color: var(--accent); box-shadow: inset 3px 0 0 var(--accent); }
	.tile.open { outline: 2px solid var(--accent); outline-offset: 1px; background: color-mix(in srgb, var(--accent) 8%, var(--bg-card)); }
	.tile.off .tile-open { color: var(--muted); }
	.tile-open { flex: 1 1 auto; min-width: 0; display: grid; gap: 2px; text-align: left; background: none; border: 0; padding: 0; color: inherit; font: inherit; cursor: pointer; }
	.tile-open:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
	.head { display: flex; gap: 6px; align-items: baseline; font-size: 13px; min-width: 0; }
	.tile.on .t { font-weight: 600; }
	.marks { display: flex; flex-wrap: wrap; gap: 4px; }
	.marks:empty { display: none; }
	/* For which model sizes a module helps: one line on the tile, the full entry in the sidebar. */
	.scale { position: relative; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; min-width: 0; overflow: hidden; color: var(--muted); font-size: 11.5px; }
	.mark { color: var(--ok); font-weight: 700; }
	.mark.fails { color: var(--bad); }
	.scale-full { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 3px 10px; margin: 0; }
	.scale-full dt { color: var(--muted); }
	.scale-full dd { margin: 0; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; }
	.sub { color: var(--muted); display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; font-size: 11.5px; }
	.tile.off .sub { font-style: italic; }
	/* The switch is a real checkbox drawn as a track. */
	.switch { position: relative; flex: none; display: inline-flex; cursor: pointer; margin-top: 1px; }
	.switch input { position: absolute; inset: 0; opacity: 0; margin: 0; cursor: inherit; z-index: 1; }
	.track { width: 30px; height: 17px; border-radius: 9px; background: var(--line); position: relative; transition: background 0.15s; }
	.track::after { content: ''; position: absolute; top: 2px; left: 2px; width: 13px; height: 13px; border-radius: 50%; background: var(--bg-card); transition: transform 0.15s; }
	.switch input:checked + .track { background: var(--accent); }
	.switch input:checked + .track::after { transform: translateX(13px); }
	.switch input:disabled + .track { opacity: 0.5; }
	.switch input:disabled { cursor: not-allowed; }
	.switch input:focus-visible + .track { outline: 2px solid var(--accent); outline-offset: 2px; }
	/* Instruments: a thin line under the loop. */
	.rail { display: grid; gap: 6px; border-top: 2px dotted var(--line); padding-top: 8px; }
	.rail-tiles { display: flex; flex-wrap: wrap; gap: 8px; }
	.instrument { display: grid; gap: 2px; width: 240px; }
	.notice { margin: 0; color: var(--warn); }
	/* Trained by: one row of backends above the loop; under 900 px below each other. */
	.backends { border: 0; margin: 4px 0 0; padding: 0; min-width: 0; }
	.backends legend { padding: 0; font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; display: inline-flex; align-items: center; gap: 2px; }
	.backend-list { display: flex; flex-wrap: wrap; gap: 6px 22px; margin-top: 2px; }
	.backend { display: flex; align-items: flex-start; gap: 6px; min-width: 0; flex: 0 1 260px; }
	.backend input { margin: 3px 0 0; flex: none; }
	.backend-text { display: grid; gap: 1px; min-width: 0; }
	.backend-name { display: flex; flex-wrap: wrap; gap: 4px 6px; align-items: center; }
	.name { font-weight: 600; font-size: 13px; padding: 0; text-align: left; }
	.backend.chosen .name { color: var(--accent); }
	.backend.off .name { color: var(--muted); }
	.where { margin-top: -6px; font-size: 11.5px; }
	.warn { color: var(--warn); }
	.phase-choice { display: grid; gap: 2px; }
	.phase-choice select { width: auto; padding: 3px 6px; font-size: 12px; }
	.reference { display: grid; gap: 4px; border: 1px solid var(--line); border-radius: 8px; padding: 8px; background: var(--bg-card); }
	.ref-label { font-weight: 600; font-size: 13px; display: inline-flex; align-items: center; gap: 2px; }
	.no { display: inline-block; min-width: 30px; padding: 0 4px; border-radius: 5px; background: var(--bg-sunk); font: 600 11px/1.6 var(--mono); text-align: center; color: var(--muted); }
	.pill.stage { color: var(--warn); }
	.pill.plugin { color: var(--accent); }
	.why { color: var(--muted); font-style: italic; }
	.pc { margin: 0; padding: 0; list-style: none; display: grid; gap: 2px; color: var(--muted); }
	.pc li { display: flex; gap: 6px; }
	.pc .pro > span:first-child { color: var(--ok); font-weight: 700; }
	.pc .con > span:first-child { color: var(--warn); font-weight: 700; }
	.params { display: grid; gap: 6px; }
	.param { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 6px; font-size: 12px; color: var(--muted); }
	.param > label:first-child { flex: 1 1 140px; }
	.param.changed > label { color: var(--accent); }
	.param input[type='number'] { width: 92px; appearance: textfield; padding: 3px 6px; font-size: 12px; }
	.param input.path { width: 100%; padding: 3px 6px; font-size: 12px; }
	.param select { width: auto; padding: 3px 6px; font-size: 12px; }
	.param input[aria-invalid='true'], select[aria-invalid='true'] { border-color: var(--bad); }
	.param .err { flex-basis: 100%; }
	.check { display: inline-flex; gap: 6px; align-items: center; }
	.toggle { color: var(--muted); }
	.err { color: var(--bad); }
	p.err { margin: 0; }
	.offband { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; margin: 0 18px 12px; padding: 8px 12px; border-radius: 8px; background: var(--bg-sunk); color: var(--warn); }
	.offband span { flex: 1 1 320px; }
	.empty { display: grid; gap: 8px; justify-items: start; padding: 24px 4px; }
	.empty p { margin: 0; }
	/* Under 900 px the stages become a list and the sidebar a sheet over the diagram. */
	@media (max-width: 900px) {
		.flow { flex-direction: column; gap: 22px; }
		.phase, .reference-stage { flex: none; min-width: 0; }
		.phase + .phase::before { content: '↓'; left: 50%; top: -20px; transform: translateX(-50%); }
		.body.with-side { grid-template-columns: minmax(0, 1fr); }
		.side { position: absolute; inset: 0; z-index: 2; border-left: 0; box-shadow: var(--shadow); }
		.instrument { width: 100%; }
		.backend-list { flex-direction: column; }
		.backend { flex: none; }
	}
	/* The small i of lib/Info.svelte, for help that comes from the Lotse manifest. */
	.info { flex: none; display: inline-grid; place-items: center; width: 22px; height: 22px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--muted); cursor: pointer; vertical-align: middle; }
	.info span { width: 15px; height: 15px; border: 1.5px solid currentColor; border-radius: 50%; display: grid; place-items: center; font: italic 700 10px/1 Georgia, 'Times New Roman', serif; }
	.info:hover { color: var(--accent); }
	.btn.primary[aria-disabled='true'] { opacity: 0.6; }
</style>
