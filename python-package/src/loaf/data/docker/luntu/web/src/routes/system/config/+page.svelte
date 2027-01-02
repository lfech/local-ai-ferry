<script lang="ts">
	import { app, can, Loader, reloadOnCommand } from '../../../lib/app.svelte';
	import { runCommand } from '../../../lib/command.svelte';
	import SealBanner from '../../../lib/SealBanner.svelte';
	import PinBanner from '../../../lib/PinBanner.svelte';
	import Loading from '../../../lib/Loading.svelte';
	import SystemPage from '../../../lib/SystemPage.svelte';
	import { matches } from '../../../lib/util';
	import { system, type Config, type ConfigCheck, type Section, type Setting } from '../../../lib/system';

	let data = $state<Config | null>(null);
	let picked = $state('general');
	// Unsaved edits live apart from the loaded data and outside the page, so neither a reload nor a visit to another page
	// loses them.
	const edits = app.edits;
	let check = $state<ConfigCheck | null>(null);

	const loader = new Loader(() => system.config().then((d) => {
		data = d;
		// An edit that equals the server value is saved (or reverted): drop it.
		const server = new Map(d.sections.flatMap((s) => s.settings.map((x) => [x.key, x.value] as const)));
		for (const k of Object.keys(edits)) if (server.get(k) === edits[k]) delete edits[k];
	}), () => data !== null);
	reloadOnCommand(loader.run, 5000);
	const discard = () => { for (const k of Object.keys(edits)) delete edits[k]; };
	// Reloading or closing the tab does lose them: the browser asks first.
	const unsaved = (e: BeforeUnloadEvent) => { if (keys.length) e.preventDefault(); };

	const all = $derived(data?.sections.flatMap((s) => s.settings) ?? []);
	const keys = $derived(Object.keys(edits));
	const may = $derived(can('s.config'));
	const value = (s: Setting) => edits[s.key] ?? s.value;
	const dependsOn = (s: Setting) => (s.depends ? all.find((x) => x.key === s.depends) : null);
	const greyed = (s: Setting) => {
		const parent = dependsOn(s);
		return !!parent && value(parent) === 'false';
	};
	// A section of a service that is switched off, or of a chat tool whose parent is off, is greyed out.
	const off = (s: Section) => {
		const sw = s.switch ? all.find((x) => x.key === s.switch) : null;
		if (sw && value(sw) === 'false') return true;
		const webui = all.find((x) => x.key === 'openwebui.enabled');
		return ['terminal', 'mcpo', 'web-search'].includes(s.id) && !!webui && value(webui) === 'false';
	};
	const offReason = (s: Section) => {
		const sw = s.switch ? all.find((x) => x.key === s.switch) : null;
		return sw && value(sw) === 'false' ? 'Switch it on under General' : 'Chat (Open WebUI) is off';
	};
	const section = $derived(data?.sections.find((s) => s.id === picked && !off(s)) ?? data?.sections[0]);
	// A search looks through every section; a section that is off shows its hits with the reason.
	let query = $state('');
	const hits = $derived(query.trim() ? (data?.sections ?? []).map((s) => ({ ...s, section: s, settings: s.settings.filter((x) => matches(query, `${x.label} ${x.help} ${x.key} ${s.title}`)) })).filter((s) => s.settings.length) : []);
	const blocks = (s: Section) => {
		const out: { group: string; settings: Setting[] }[] = [];
		for (const row of s.settings) {
			const group = row.group ?? '';
			const last = out[out.length - 1];
			if (!last || last.group !== group) out.push({ group, settings: [row] });
			else last.settings.push(row);
		}
		return out;
	};
	const count = (s: Section) => s.settings.filter((x) => x.key in edits).length;
	const locked = $derived(!may || !!app.summary?.command);

	function edit(s: Setting, v: string) {
		if (v === s.value) delete edits[s.key];
		else edits[s.key] = v;
	}
	const shownDefault = (s: Setting) => (s.default === '' ? 'blank' : s.kind === 'switch' ? (s.default === 'true' ? 'on' : 'off') : s.default);
	function status(s: Setting): [string, string] | null {
		if (!('state' in s)) return null; // only the General rows tell what their service does
		if (s.key in edits) return [edits[s.key] === 'true' ? 'Starts when you apply' : 'Stops when you apply', 'accent'];
		if (greyed(s)) return ['Waiting for Chat (Open WebUI)', 'muted'];
		return s.state ? [s.state, s.tone ?? 'muted'] : null;
	}

	// What applying would do, checked on the server a moment after the last edit.
	let ticket = 0;
	$effect(() => {
		const changes = { ...edits };
		if (!Object.keys(changes).length) return void (check = null);
		const t = setTimeout(async () => {
			const mine = ++ticket;
			try {
				const r = await system.checkConfig(changes);
				if (mine === ticket) check = r;
			} catch { /* the bar then names the sections' own services */ }
		}, 250);
		return () => clearTimeout(t);
	});
	const hit = $derived(check?.recreates ?? [...new Set(data?.sections.filter((s) => count(s)).flatMap((s) => s.recreates) ?? [])]);
	const errors = $derived(check?.errors ?? {});
	const bad = $derived(Object.keys(errors).length > 0);
	// All settings in one file, and back: a loaded file only fills the unsaved changes, so it is checked like typed ones.
	let note = $state('');
	let picker = $state<HTMLInputElement | null>(null);
	async function download() {
		note = '';
		try {
			const file = await system.configFile();
			const url = URL.createObjectURL(new Blob([file.text], { type: 'text/plain' }));
			const a = document.createElement('a');
			a.href = url;
			a.download = file.name;
			a.click();
			URL.revokeObjectURL(url);
		} catch (e) { note = `The settings could not be exported: ${(e as Error).message}`; }
	}
	async function load(input: HTMLInputElement) {
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		if (file.size > 1024 * 1024) return void (note = `${file.name} is too large for a settings file.`);
		const known = new Map(all.map((s) => [s.key, s]));
		let part = '', changed = 0, same = 0, unknown = 0;
		for (const raw of (await file.text()).split(/\r?\n/)) {
			const line = raw.trim();
			const head = /^\[(.+)\]$/.exec(line);
			if (head) { part = head[1]; continue; }
			const at = line.indexOf('=');
			if (!line || line[0] === '#' || line[0] === ';' || at < 0) continue;
			const s = known.get(`${part}.${line.slice(0, at).trim()}`);
			const v = line.slice(at + 1).trim();
			if (!s) { unknown++; continue; }
			edit(s, v);
			if (v === s.value) same++;
			else changed++;
		}
		note = changed || same ? `${file.name}: ${changed} ${changed === 1 ? 'setting differs' : 'settings differ'}, ${same} are the same${unknown ? `, ${unknown} unknown here and left out` : ''}. ${changed ? 'Check the changes, then save them.' : ''}` : `${file.name} holds no setting that this page knows.`;
	}
	const send = (type: 'config.save' | 'config.apply') => runCommand({ type, changes: { ...edits } });
</script>

<svelte:window onbeforeunload={unsaved} />

{#snippet settingRow(s: Setting)}
	{@const v = value(s)}
	{@const st = status(s)}
	{@const grey = greyed(s)}
	<div class="row-set" class:greyed={grey} data-key={s.key} data-note={s.help}>
		<div class="what">
			<div class="label">{s.label}</div>
			<div class="muted small">{s.help}</div>
			{#if st}<div class="small tone-{st[1]}">{st[0]}</div>{/if}
		</div>
		<div class="how">
			{#if s.kind === 'switch' || (s.kind === 'choice' && (s.choices?.length ?? 0) <= 4)}
				{@const opts = s.kind === 'switch' ? ['true', 'false'] : (s.choices ?? [])}
				<div class="seg" role="group" aria-label={s.label}>
					{#each opts as o}<button aria-pressed={v === o} class:on={v === o} disabled={!may || grey} onclick={() => edit(s, o)}>{s.kind === 'switch' ? (o === 'true' ? 'On' : 'Off') : o}</button>{/each}
				</div>
			{:else if s.kind === 'choice'}
				<select aria-label={s.label} value={v} disabled={!may || grey} onchange={(e) => edit(s, e.currentTarget.value)}>
					{#each s.choices ?? [] as o}<option value={o}>{o}</option>{/each}
				</select>
			{:else}
				<input aria-label={s.label} value={v} disabled={!may || grey} inputmode={s.kind === 'number' ? 'numeric' : undefined} autocomplete="off"
					onchange={(e) => edit(s, e.currentTarget.value)} />
			{/if}
			{#if errors[s.key]}<div class="small error" role="alert">{errors[s.key]}</div>{/if}
			{#if v !== s.default && may}
				<button class="link small" data-testid="default-{s.key}" onclick={() => edit(s, s.default)}>Back to the default, {shownDefault(s)}</button>
			{/if}
		</div>
	</div>
{/snippet}

<SystemPage id="config" title="Configuration"
	note={may ? "Every setting lives here. loaf's shipped defaults filled this database on the first start." : 'You can look at every setting. Changing one needs the permission Change configuration.'}>
	{#snippet actions()}
		<button class="btn" data-testid="config-export" disabled={!data} onclick={download}>Export settings</button>
		{#if may}
			<button class="btn" data-testid="config-load" disabled={!data || locked} onclick={() => picker?.click()}>Load a settings file</button>
			<input type="file" accept=".ini,text/plain" hidden bind:this={picker} data-testid="config-file" onchange={(e) => load(e.currentTarget)} />
		{/if}
	{/snippet}
	<SealBanner />
	<PinBanner review />
	{#if note}<p class="card small" role="status" data-testid="config-note">{note}</p>{/if}
	{#if data && section}
		<input class="find" type="search" bind:value={query} placeholder="Search {all.length} settings" aria-label="Search settings" autocomplete="off" spellcheck="false" data-testid="config-search" data-help="list.search" />
		{#if query.trim()}
			<div class="blocks" data-testid="config-hits">
				{#each hits as h (h.id)}
					<section class="group">
						<h3 class="group-title">{#if off(h.section)}{h.title}: {offReason(h.section)}{:else}<button class="link" type="button" onclick={() => { picked = h.id; query = ''; }}>{h.title}</button>{/if}</h3>
						<div class="card flush rows" inert={off(h.section)}>{#each h.settings as s (s.key)}{@render settingRow(s)}{/each}</div>
					</section>
				{:else}<p class="muted">No setting matches the search.</p>{/each}
			</div>
		{:else}
		<div class="layout">
			<div class="nav" role="group" aria-label="Sections">
				{#each data.sections as s (s.id)}
					<button class="item" class:on={section.id === s.id} data-testid="section-{s.id}" disabled={off(s)} title={off(s) ? offReason(s) : ''}
						aria-current={section.id === s.id ? 'true' : undefined} onclick={() => (picked = s.id)}>
						<span class="grow">{s.title}</span>{#if count(s)}<span class="small count">{count(s)}</span>{/if}
					</button>
				{/each}
			</div>
			<div class="main">
				<div><h2>{section.title}</h2><p class="muted small">{section.help}</p></div>
				{#if section.id === 'general'}
					<div class="blocks" data-testid="settings">
						{#each blocks(section) as block (block.group)}
							<section class="group">
								{#if block.group}<h3 class="group-title" data-testid="config-group-{block.group.toLowerCase()}">{block.group}</h3>{/if}
								<div class="card flush rows">
									{#each block.settings as s (s.key)}{@render settingRow(s)}{/each}
								</div>
							</section>
						{/each}
					</div>
				{:else}
					<div class="card flush rows" data-testid="settings">
						{#each section.settings as s (s.key)}{@render settingRow(s)}{/each}
					</div>
				{/if}
			</div>
		</div>
		{/if}
		{#if keys.length}
			<div class="bar card" data-testid="edit-bar">
				<div class="what">
					<strong>{keys.length === 1 ? '1 change' : `${keys.length} changes`}</strong>
					<div class="muted small">{hit.length ? `Applying recreates: ${hit.join(', ')}.` : 'Nothing has to restart.'}{check?.builds.length ? ` It builds: ${check.builds.join(', ')}.` : ''}</div>
				</div>
				<button class="btn" data-testid="discard" onclick={discard}>Discard</button>
				<button class="btn" data-testid="save-later" disabled={locked || bad} onclick={() => send('config.save')}>Save for later</button>
				<button class="btn primary" data-testid="save-apply" disabled={locked || bad} onclick={() => send('config.apply')}>Save and apply</button>
			</div>
		{:else if data.pending.length && may}
			<div class="bar card pending" data-testid="pending-bar">
				<div class="what"><strong>Saved, not applied yet</strong><div class="muted small">{data.pending.length === 1 ? '1 setting waits' : `${data.pending.length} settings wait`} for the next apply.</div></div>
				<button class="btn primary" data-testid="apply-saved" disabled={locked} onclick={() => runCommand({ type: 'config.apply', changes: {} })}>Apply what is saved</button>
			</div>
		{/if}
	{:else}<Loading {loader} skeleton={{ kind: 'cards', rows: 3, lines: 2 }} />{/if}
</SystemPage>

<style>
	.find { max-width: 340px; }
	.layout { display: flex; flex-wrap: wrap; gap: 24px; align-items: flex-start; }
	.nav { flex: 1 0 170px; max-width: 200px; display: grid; gap: 1px; }
	.item { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 8px; background: none; border: 0; text-align: left; cursor: pointer; }
	.item:hover:not(:disabled) { background: var(--bg-hover); }
	.item.on { background: var(--bg-hover); font-weight: 600; }
	.item:disabled { opacity: 0.55; cursor: not-allowed; }
	.grow { flex: 1; }
	.count { color: var(--accent); }
	.main { flex: 99 1 420px; min-width: 0; display: grid; gap: 12px; }
	.main p { margin: 2px 0 0; }
	.blocks { display: grid; gap: 14px; }
	.group { display: grid; gap: 6px; }
	.row-set { display: flex; flex-wrap: wrap; gap: 8px 20px; align-items: center; padding: 11px 16px; border-bottom: 1px solid var(--line); }
	.row-set:last-child { border-bottom: 0; }
	.row-set.greyed { opacity: 0.5; }
	.group-title { margin: 0; padding: 0 4px; font-size: 12px; font-weight: 700; letter-spacing: 0.04em; color: var(--muted); }
	.what { flex: 1 1 260px; }
	.label { font-weight: 600; }
	.how { flex: 0 1 250px; display: grid; gap: 3px; }
	.bar { position: sticky; bottom: calc(12px + var(--notes, 0px)); display: flex; flex-wrap: wrap; gap: 10px; align-items: center; border-color: var(--accent); }
	.bar.pending { border-color: var(--line); }
	.bar .what { flex: 1 1 260px; }
	@media (prefers-reduced-motion: no-preference) { .row-set { transition: opacity 0.2s; } }
</style>
