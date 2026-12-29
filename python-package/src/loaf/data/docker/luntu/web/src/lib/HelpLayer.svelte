<script lang="ts">
	import { page } from '$app/state';
	import { isTopic, TOPICS, type TopicId } from './help';
	import { explain, helping, target } from './help.svelte';
	import Icon from './Icon.svelte';

	// The Help tool: its button, the layer that catches the one click that explains, and the explanation.
	// The layer lies over the page, so that click reaches nothing else: it works on disabled buttons and selections too.
	const PAGES: Record<string, TopicId> = {
		'/': 'help.tool', '/trainings': 'page.trainings', '/trainings/[id]': 'page.training', '/datasets': 'page.datasets',
		'/checkpoints': 'page.checkpoints', '/presets': 'page.presets', '/jobs': 'page.jobs', '/jobs/[id]': 'page.job', '/compare': 'page.compare',
		'/evaluation': 'page.evaluation', '/models': 'page.publish'
	};
	const here = $derived.by((): TopicId => {
		const id = page.route.id ?? '/';
		const system = `page.${id.split('/')[2]}`;
		return PAGES[id] ?? (id.startsWith('/system/') && isTopic(system) ? system : 'page.about');
	});

	let mark = $state<{ top: number; left: number; width: number; height: number; text: string } | null>(null);
	let dragged = 0;

	/** The element below the layer. */
	const below = (x: number, y: number) => document.elementsFromPoint(x, y).find((el) => !el.closest('[data-help-layer]')) ?? document.body;
	function hover(e: PointerEvent) {
		if (e.pointerType === 'touch') {
			// One finger scrolls the page below, as it does without the layer.
			if (e.buttons) {
				dragged += Math.abs(e.movementY);
				scroll(e.clientX, e.clientY, -e.movementY);
			}
			return;
		}
		const t = target(below(e.clientX, e.clientY), here);
		const box = t.el.getBoundingClientRect();
		const top = Math.max(2, box.top - 3);
		const left = Math.max(2, box.left - 3);
		mark = {
			top, left, text: t.name || TOPICS[t.id].title,
			width: Math.min(innerWidth - 2, box.right + 3) - left, height: Math.min(innerHeight - 2, box.bottom + 3) - top
		};
	}
	function scroll(x: number, y: number, by: number) {
		let el: Element | null = below(x, y);
		while (el && !(el.scrollHeight > el.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(el).overflowY))) el = el.parentElement;
		el?.scrollBy({ top: by });
		mark = null;
	}
	function pick(e: MouseEvent) {
		if (dragged > 10) return void (dragged = 0);
		const el = below(e.clientX, e.clientY);
		if (el.closest('[data-help="help.tool"]')) helping.armed = false;
		else explain(el, here);
	}
	/** The layer goes into the topmost open dialog: everything outside of that one is out of reach for the browser. */
	function cover(node: HTMLElement) {
		mark = null;
		dragged = 0;
		[...document.querySelectorAll('dialog:modal')].at(-1)?.append(node);
		node.showPopover();
	}
	function key(e: KeyboardEvent) {
		if (helping.armed) {
			const done = e.key === 'Escape';
			if (!done && e.key !== 'Enter' && e.key !== ' ') return;
			e.preventDefault();
			e.stopImmediatePropagation();
			if (e.repeat) return;
			if (done) helping.armed = false;
			else explain(document.activeElement ?? document.body, here);
		} else if (!helping.open && !e.ctrlKey && !e.metaKey && !e.altKey
			&& (e.key === 'F1' || (e.key === '?' && !(e.target as Element).closest?.('input, select, textarea, [contenteditable]')))) {
			e.preventDefault();
			helping.armed = true;
		}
	}
	$effect(() => {
		document.documentElement.toggleAttribute('data-explaining', helping.armed);
	});

	/** Opens the explanation below its element, or above it, or where there is room. */
	function place(node: HTMLDialogElement) {
		node.showModal();
		node.querySelector<HTMLElement>('[data-focus]')?.focus();
		const at = helping.open!.at;
		const { width, height } = node.getBoundingClientRect();
		const top = at.bottom + 8 + height <= innerHeight - 8 ? at.bottom + 8 : at.top - 8 - height >= 8 ? at.top - 8 - height : innerHeight - height - 8;
		node.style.top = `${Math.max(8, top)}px`;
		node.style.left = `${Math.max(8, Math.min(at.left, innerWidth - width - 8))}px`;
	}
	let box = $state<HTMLDialogElement>();
	const shut = () => box?.close();
	function again() {
		shut();
		helping.open = null;
		helping.armed = true;
	}
</script>

<!-- Capture: a dialog below must not take the Escape that ends the help. -->
<svelte:window onkeydowncapture={key} onhashchange={() => { helping.armed = false; helping.open = null; }} />

<button class="btn tool" class:on={helping.armed} type="button" aria-pressed={helping.armed} aria-label="Help: explain what I click next"
	title="Press it, then click anything to read what it is for (key ? or F1)" data-help="help.tool" data-testid="help-tool" onclick={() => (helping.armed = !helping.armed)}>?</button>

{#if helping.armed}
	<div class="catch" popover="manual" data-help-layer data-testid="help-layer" use:cover onpointermove={hover} onpointerdown={() => (dragged = 0)}
		onclick={pick} onwheel={(e) => scroll(e.clientX, e.clientY, e.deltaY)} role="presentation">
		{#if mark}
			<div class="mark" style="top: {mark.top}px; left: {mark.left}px; width: {mark.width}px; height: {mark.height}px"></div>
			<span class="tag" style="left: {Math.min(mark.left, innerWidth - 240)}px; top: {mark.top > 26 ? mark.top - 24 : mark.top + mark.height + 4}px">{mark.text}</span>
		{/if}
		<div class="bar card" role="status">Click anything to read what it is for. Nothing is started or changed.<kbd>Esc</kbd> ends.</div>
	</div>
{/if}

{#if helping.open}
	{@const x = helping.open}
	{#key x}
		<dialog class="card" bind:this={box} use:place aria-label="Help: {x.name || x.topic.title}" data-testid="help-box" data-topic={x.id}
			onclose={() => { if (helping.open === x) helping.open = null; }} onmousedown={(e) => e.target === box && shut()}>
			<div class="body">
				<div class="row">
					<h2 class="grow">{x.name || x.topic.title}</h2>
					<button class="btn ghost icon-btn" type="button" aria-label="Close help" onclick={shut}><Icon name="close" /></button>
				</div>
				{#if x.note}<p>{x.note}</p>{/if}
				{#if x.name}<h3>{x.topic.title}</h3>{/if}
				<p>{x.topic.text}</p>
				{#if x.topic.points}<ul>{#each x.topic.points as point}<li>{point}</li>{/each}</ul>{/if}
				{#if x.topic.see}<p><a href={x.topic.see.href} onclick={shut}>{x.topic.see.text}</a></p>{/if}
				<div class="foot">
					<button class="btn" type="button" data-focus data-testid="help-again" onclick={again}>Explain something else</button>
					<a class="small" href="#/about/guide?topic={x.id}" onclick={shut}>Open the guide</a>
				</div>
			</div>
		</dialog>
	{/key}
{/if}

<style>
	/* Beside the page, where no page has content: narrow windows keep a bar free for it and the menu button. */
	.tool { position: absolute; top: 8px; right: 20px; z-index: 6; width: 32px; height: 32px; padding: 0; justify-content: center; border-radius: 50%; font-weight: 700; color: var(--muted); }
	.tool:hover { color: var(--accent); }
	.tool.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); }
	.catch { position: fixed; inset: 0; width: 100vw; height: 100vh; max-width: none; max-height: none; margin: 0; padding: 0; border: 0; background: rgb(0 0 0 / 0.05); cursor: help; touch-action: none; overflow: hidden; }
	.mark { position: fixed; border: 2px solid var(--accent); border-radius: 8px; background: color-mix(in srgb, var(--accent) 10%, transparent); pointer-events: none; }
	.tag { position: fixed; max-width: 230px; padding: 2px 8px; border-radius: 6px; background: var(--accent); color: var(--accent-ink); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; pointer-events: none; }
	.bar { position: fixed; bottom: 18px; left: 50%; transform: translateX(-50%); width: max-content; max-width: 94vw; padding: 10px 16px; box-shadow: var(--shadow); pointer-events: none; }
	kbd { margin: 0 5px 0 10px; padding: 1px 6px; border: 1px solid var(--line); border-radius: 5px; background: var(--bg-sunk); font: 12px var(--mono); }
	dialog { position: fixed; margin: 0; padding: 0; width: min(400px, calc(100vw - 16px)); max-height: calc(100vh - 16px); overflow-y: auto; color: var(--text); box-shadow: var(--shadow); }
	dialog::backdrop { background: transparent; }
	.body { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; padding: 12px 16px 14px; }
	h2 { overflow-wrap: anywhere; }
	h3 { font-size: 12px; color: var(--muted); border-top: 1px solid var(--line); padding-top: 8px; }
	p, ul { margin: 0; }
	ul { padding-left: 18px; display: grid; gap: 4px; }
	.foot { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-top: 4px; }
</style>
