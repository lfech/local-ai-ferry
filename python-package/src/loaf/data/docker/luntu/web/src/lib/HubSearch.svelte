<script lang="ts">
	import { onDestroy } from 'svelte';
	import { countText, hitSize, type HubHit } from './hub';

	// The repository field of a Hugging Face download with suggestions as you type: one search per pause in typing,
	// ↑/↓ and Enter choose, Escape closes. The page says what to search (`query`) and how (`search`); offline it is a plain field.
	let { value = $bindable(''), query, search, enabled, testid, placeholder, busy = $bindable(false), error = $bindable(''),
		oninput, onpick }: {
		value?: string;
		query: (value: string) => string;
		search: (text: string) => Promise<HubHit[]>;
		enabled: boolean;
		testid: string;
		placeholder: string;
		busy?: boolean;
		error?: string;
		oninput?: (value: string) => void;
		onpick?: (hit: HubHit) => void;
	} = $props();

	let hits = $state<HubHit[]>([]);
	let open = $state(false);
	let active = $state(-1);
	let timer: ReturnType<typeof setTimeout> | undefined;
	let seq = 0;
	const listId = $derived(`${testid}-suggestions`);
	onDestroy(() => clearTimeout(timer));

	/** Forget the suggestions and any search on its way. */
	export function reset() {
		clearTimeout(timer);
		seq++;
		hits = []; open = false; active = -1; busy = false; error = '';
	}

	/** Search again for the current text, for example after the page changed what `search` does. */
	export function refresh() {
		schedule(query(value));
	}

	function schedule(text: string) {
		clearTimeout(timer);
		const mine = ++seq;
		if (!enabled || text.length < 2) {
			hits = []; open = false; busy = false; error = '';
			return;
		}
		busy = true;
		// The previous suggestions stay until the new ones are there, and the list shows placeholders meanwhile.
		timer = setTimeout(async () => {
			try {
				const found = await search(text);
				if (mine !== seq) return;
				hits = found;
				active = -1;
				open = found.length > 0;
				error = '';
			} catch (x) {
				if (mine !== seq) return;
				hits = []; open = false;
				error = x instanceof Error ? x.message : String(x);
			} finally {
				if (mine === seq) busy = false;
			}
		}, 250);
	}

	function typed(event: Event) {
		value = (event.currentTarget as HTMLInputElement).value;
		error = '';
		oninput?.(value);
		schedule(query(value));
	}

	function pick(hit: HubHit) {
		reset();
		value = hit.id;
		onpick?.(hit);
	}

	function key(event: KeyboardEvent) {
		if (event.key === 'ArrowDown' && hits.length) {
			event.preventDefault();
			open = true;
			active = Math.min(hits.length - 1, active + 1);
		} else if (event.key === 'ArrowUp' && hits.length) {
			event.preventDefault();
			open = true;
			active = Math.max(0, active - 1);
		} else if (event.key === 'Enter' && open && active >= 0) {
			event.preventDefault();
			pick(hits[active]);
		} else if (event.key === 'Escape' && open) {
			event.preventDefault();
			open = false;
		}
	}
</script>

<div class="repo-box">
	<input data-testid={testid} {value} {placeholder} autocomplete="off" spellcheck="false" role="combobox" aria-autocomplete="list"
		aria-expanded={open} aria-controls={listId} aria-busy={busy}
		aria-activedescendant={open && active >= 0 ? `${listId}-${active}` : undefined}
		oninput={typed} onkeydown={key} onblur={() => (open = false)} onfocus={() => hits.length && (open = true)} />
	{#if open && hits.length}
		<ul class="suggestions" id={listId} role="listbox" data-testid={listId}>
			{#each hits as hit, index (hit.id)}
				{@const size = hitSize(hit)}
				<li role="option" id="{listId}-{index}" aria-selected={index === active}>
					<button type="button" class="suggestion" class:on={index === active} tabindex="-1"
						onmousedown={(event) => event.preventDefault()} onclick={() => pick(hit)}>
						<span class="mono name">{hit.id}</span>
						<span class="small muted facts">
							{#if size}<span data-testid="suggestion-size">{size}</span>{/if}
							{#if hit.downloads != null}<span>{countText(hit.downloads)} downloads</span>{/if}
						</span>
					</button>
				</li>
			{/each}
			{#if busy}<li class="wait" aria-hidden="true"><span class="skeleton" style="width:60%"></span></li>{/if}
		</ul>
	{:else if busy && value.trim().length >= 2}
		<!-- The first answer is on its way: placeholders in the shape of the list. -->
		<div class="suggestions skeleton-in" data-testid="{testid}-suggestions-loading" aria-hidden="true">
			{#each [62, 48, 55] as width, i (i)}
				<div class="wait"><span class="skeleton" style="width:{width}%"></span><span class="skeleton" style="width:22%"></span></div>
			{/each}
		</div>
	{/if}
</div>

<style>
	.repo-box { position: relative; }
	.repo-box input { width: 100%; }
	.suggestions {
		position: absolute; z-index: 20; left: 0; right: 0; top: calc(100% + 4px); margin: 0; padding: 4px;
		list-style: none; background: var(--bg-card); border: 1px solid var(--line); border-radius: 8px;
		box-shadow: var(--shadow); max-height: 280px; overflow-y: auto; display: grid; gap: 2px;
	}
	.suggestion {
		display: flex; justify-content: space-between; align-items: center; gap: 10px; width: 100%;
		border: 0; background: none; padding: 6px 8px; border-radius: 6px; text-align: left; cursor: pointer; color: inherit;
	}
	.suggestion:hover, .suggestion.on { background: var(--bg-hover); }
	.name { min-width: 0; overflow-wrap: anywhere; }
	.facts { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 4px 10px; white-space: nowrap; }
	.wait { display: flex; justify-content: space-between; gap: 10px; padding: 8px; }
</style>
