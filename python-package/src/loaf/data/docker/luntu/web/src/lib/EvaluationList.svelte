<script lang="ts">
	import { ACTIVE, type EvaluationRun, type Run } from './api';
	import { deleteRun } from './actions';
	import { can } from './app.svelte';
	import { argument, grouped, signed, verdict, type Outcome } from './evaluations';
	import { List } from './list.svelte';
	import { num } from './util';
	import EvaluationScores from './EvaluationScores.svelte';
	import Icon from './Icon.svelte';
	import ListSearch from './ListSearch.svelte';
	import Owner from './Owner.svelte';
	import Pager from './Pager.svelte';

	// Evaluations ranked per dataset: one line each with its score beside that of the base model; a line unfolds all values.
	// However many there are, each dataset shows its best ones first and the others on request. `from` names what a
	// checkpoint belongs to, where the list holds those of several training steps.
	let { evals, models = false, from, ondeleted }: {
		evals: EvaluationRun[]; models?: boolean; from?: (ev: EvaluationRun) => { text: string; href: string } | null; ondeleted: () => unknown;
	} = $props();
	const FEW = 5;
	const found = new List(() => evals, (ev) => `${argument(ev, 'model')} ${argument(ev, 'base_model')} ${argument(ev, 'checkpoint')} ${argument(ev, 'dataset_name')} ${from?.(ev)?.text ?? ''} ${ev.owner?.name ?? ''} ${ev.status} ${ev.id}`, 8);
	const groups = $derived(grouped(found.found));
	const pages = new List(() => groups, (g) => g.name, 4);
	let whole = $state<string[]>([]); // groups that show all their lines
	let open = $state<string[]>([]); // evaluations that show all their values
	const flip = (list: string[], id: string) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
	const share = (value: number, top: number) => Math.max(0, Math.min(100, (value / top) * 100));
	const said = (o: Outcome, loss: boolean) => `${loss ? 'mean loss' : 'score'} ${num(o.score)}${o.base !== null ? `, base model ${num(o.base)}` : ''}`;
	const remove = async (ev: EvaluationRun) => {
		if (await deleteRun(ev as unknown as Run)) await ondeleted();
	};
</script>

<div class="list">
	<ListSearch list={found} noun="evaluations" />
	{#if found.query && !groups.length}<p class="muted small">Nothing matches the search.</p>{/if}
	{#each pages.shown as g (g.key)}
		{@const all = whole.includes(g.key)}
		<section class="card flush" data-testid="evaluation-group" aria-label="Evaluations on {g.name}">
			<div class="head">
				<strong>{g.name}</strong>{#if g.version}<span class="small muted" title="SHA-256 {g.version}">data <span class="mono">{g.version.slice(0, 6)}</span></span>{/if}
				<span class="small muted">{g.outcomes.length} evaluation{g.outcomes.length === 1 ? '' : 's'}{g.limit ? ` · up to ${g.limit} rows` : ''} · {g.loss ? 'mean loss, lower is better' : 'score, higher is better'}</span>
				<span class="spacer"></span>
				{#if g.outcomes.some((o) => o.base !== null)}<span class="small muted legend"><i></i> base model</span>{/if}
			</div>
			<table class="mid">
				<colgroup><col /><col class="c-score" /><col class="c-diff" /><col class="c-act" /></colgroup>
				<thead class="sr"><tr><th>{models ? 'Models' : 'Checkpoint'}</th><th>{g.loss ? 'Mean loss' : 'Score'}</th><th>Against the base model</th><th>Actions</th></tr></thead>
				<tbody>
					{#each all ? g.outcomes : g.outcomes.slice(0, FEW) as o (o.ev.id)}
						{@const id = String(o.ev.id)}
						{@const origin = from?.(o.ev)}
						<tr data-testid="evaluation-result">
							<td class="name">
								<button class="more" type="button" disabled={!o.ev.result} aria-expanded={open.includes(id)} data-testid="evaluation-more" title={argument(o.ev, 'checkpoint') || argument(o.ev, 'model')} onclick={() => (open = flip(open, id))}>
									<span class="chev" class:open={open.includes(id)} class:none={!o.ev.result}><Icon name="chevron" size={14} /></span><span>{o.name}</span>
								</button>
								{#if o === g.best && g.outcomes.filter((x) => x.score !== null).length > 1}<span class="pill succeeded" data-testid="evaluation-best" title="The best result on this dataset">best</span>{/if}
								{#if o.ev.status !== 'succeeded'}<span class="pill {o.ev.status}">{o.ev.status}</span>{/if}
								{#if models && argument(o.ev, 'base_model')}<div class="sub small muted">vs {argument(o.ev, 'base_model').split('/').pop()}{#if o.ev.owner}{' '}<Owner item={o.ev} />{/if}</div>{/if}
								{#if origin}<div class="sub small"><a href={origin.href}>{origin.text}</a></div>{/if}
							</td>
							{#if o.score !== null}
								<td class="score"><div class="measure" title={said(o, g.loss)}>
									<span class="value">{num(o.score)}</span>
									<span class="track" role="img" aria-label={said(o, g.loss)}><i class="bar" style="width:{share(o.score, g.top)}%"></i>{#if o.base !== null}<i class="tick" style="left:{share(o.base, g.top)}%"></i>{/if}</span>
								</div></td>
								<td class="diff nowrap" data-testid="evaluation-difference">{#if o.difference !== null}{signed(o.difference)} <span class="tone-{o.better === null ? 'muted' : o.better ? 'ok' : 'warn'}">{verdict(o)}</span>{/if}</td>
							{:else}
								<td colspan="2" class="small">{#if o.ev.error}<span class="error">{o.ev.error}</span>{:else if ACTIVE.includes(o.ev.status)}<span class="muted">{o.ev.phase ?? 'Waiting'}</span>{:else}<span class="muted">No score{Object.values(o.ev.result?.models ?? {}).find((r) => r.error) ? ': open the line for the reason' : ''}</span>{/if}</td>
							{/if}
							<td class="act">{#if ['succeeded', 'failed', 'cancelled'].includes(o.ev.status) && !o.ev.read_only && can('r.run')}
								<button class="btn ghost icon-btn danger" title="Delete evaluation" aria-label="Delete evaluation {o.ev.id}" data-testid="evaluation-delete" onclick={() => remove(o.ev)}><Icon name="trash" /></button>
							{/if}</td>
						</tr>
						{#if open.includes(id) && o.ev.result}<tr><td colspan="4" class="detail"><EvaluationScores ev={o.ev} /></td></tr>{/if}
					{/each}
				</tbody>
			</table>
			{#if g.outcomes.length > FEW}<button class="link small rest" type="button" data-testid="evaluation-rest" aria-expanded={all} onclick={() => (whole = flip(whole, g.key))}>{all ? `Show the first ${FEW} only` : `Show all ${g.outcomes.length}`}</button>{/if}
		</section>
	{/each}
	<Pager list={pages} noun="datasets" testid="evaluation-groups-pages" />
</div>

<style>
	.list { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; }
	p { margin: 0; }
	.head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 10px; padding: 8px 14px; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
	table { table-layout: fixed; }
	td { padding: 6px 8px; }
	.c-score { width: 230px; }
	.c-diff { width: 130px; }
	.c-act { width: 46px; }
	.name { padding-left: 14px; }
	.act { text-align: right; }
	.more { display: inline-flex; vertical-align: middle; align-items: center; gap: 6px; max-width: 100%; border: 0; background: none; padding: 2px 0; font: inherit; color: inherit; text-align: left; cursor: pointer; overflow-wrap: anywhere; }
	.more:disabled { cursor: default; }
	.more:hover:not(:disabled) { color: var(--accent); }
	.chev { display: flex; flex: none; color: var(--muted); transition: transform 0.15s; }
	.chev.open { transform: rotate(90deg); }
	.none { visibility: hidden; }
	.sub { padding-left: 20px; overflow-wrap: anywhere; }
	.measure { display: flex; align-items: center; gap: 10px; }
	.value { flex: none; width: 48px; font-weight: 600; font-variant-numeric: tabular-nums; }
	.track { position: relative; flex: 1; min-width: 40px; height: 8px; border-radius: 0 4px 4px 0; background: color-mix(in srgb, var(--accent) 14%, transparent); }
	.bar { position: absolute; inset: 0 auto 0 0; border-radius: 0 4px 4px 0; background: var(--accent); }
	.tick, .legend i { width: 2px; background: var(--text); box-shadow: 0 0 0 1.5px var(--bg-card); }
	.tick { position: absolute; top: -4px; bottom: -4px; margin-left: -1px; }
	.legend { display: inline-flex; align-items: center; gap: 6px; }
	.legend i { height: 14px; }
	.diff { font-variant-numeric: tabular-nums; }
	.detail { padding: 8px 14px 12px 34px; background: var(--bg-sunk); }
	.rest { padding: 8px 14px 10px 34px; }
	@media (max-width: 640px) { .c-score { width: 56px; } .c-diff { width: 106px; } .c-act { width: 38px; } td { padding: 6px 4px; } .name { padding-left: 8px; } .track, .legend { display: none; } .detail { padding: 8px; overflow-x: auto; } }
	@media (prefers-reduced-motion: reduce) { .chev { transition: none; } }
</style>
