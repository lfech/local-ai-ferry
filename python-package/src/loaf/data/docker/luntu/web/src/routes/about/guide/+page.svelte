<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { can, mayOpen } from '../../../lib/app.svelte';
	import { GUIDE, isTopic, type Topic } from '../../../lib/help';
	import { helping } from '../../../lib/help.svelte';
	import { hashQuery, matches } from '../../../lib/util';

	// Every explanation of the Help tool in one place, in the order of the work, with the way from data to a chat model first.
	let query = $state('');
	let open = $state<string[]>([]);
	const FLOW = [
		{ title: 'Data', text: 'Add examples or documents.', href: '#/datasets' },
		{ title: 'Train', text: 'Choose a base model and start.', href: '#/trainings' },
		{ title: 'Evaluate', text: 'Compare the checkpoints.', href: '#/evaluation' },
		{ title: 'Release', text: 'Export the best one to Ollama.', href: '#/models' },
		{ title: 'Chat', text: 'Give people access in Open WebUI.', href: '' }
	];
	const TASKS: { want: string; how: string; href: string; link: string; page?: string }[] = [
		{ want: 'Chat with a ready model', how: 'Download a chat model, then open Chat in the sidebar.', href: '#/system/models', link: 'Models', page: 'models' },
		{ want: 'Teach a model how to answer', how: 'Upload questions with answers as JSONL and run a fine-tuning step.', href: '#/trainings', link: 'Trainings' },
		{ want: 'Teach a model the content of my documents', how: 'Upload them as an archive, prepare it, and run a continued pre-training step. Fine-tune afterwards, so that it answers questions. Training mainly teaches style and format; facts come from document search (a knowledge base, once available).', href: '#/datasets', link: 'Datasets' },
		{ want: 'Make examples from documents', how: 'Prepare the documents, then let a teacher model write questions and answers.', href: '#/datasets', link: 'Datasets' },
		{ want: 'See whether training helped', how: 'Compare the base model with the trained one on questions that it has not seen.', href: '#/evaluation', link: 'Evaluation' },
		{ want: 'Train on from an earlier result', how: 'Choose its checkpoint as the base model of a new step.', href: '#/checkpoints', link: 'Checkpoints' },
		{ want: 'Keep an older version of a chat model', how: 'Use Keep version before you export again under the same name.', href: '#/models', link: 'Publish to Chat' },
		{ want: 'Save everything or move to another computer', how: 'Create an export, copy its folder, and restore it there.', href: '#/system/backups', link: 'Exports / Backups', page: 'backups' }
	];
	const tasks = $derived(TASKS.filter((t) => (t.page ? mayOpen(t.page) : can('r.view') || can('r.all'))));

	const groups = $derived(GUIDE.map((g) => ({
		...g,
		topics: Object.entries(g.topics as Record<string, Topic>).filter(([, t]) => matches(query, [t.title, t.text, ...(t.points ?? [])].join(' ')))
	})).filter((g) => g.topics.length));
	const flip = (id: string) => (open = open.includes(id) ? open.filter((x) => x !== id) : [...open, id]);

	async function go(id: string | null) {
		if (!id) return;
		if (isTopic(id) && !open.includes(id)) open = [...open, id];
		await tick();
		document.getElementById(`guide-${id}`)?.scrollIntoView({ block: 'start' });
	}
	onMount(() => void go(hashQuery().get('topic')));
</script>

<svelte:window onhashchange={() => void go(hashQuery().get('topic'))} />

<div class="page" data-testid="guide">
	<div>
		<h1>Guide</h1>
		<p class="muted">What every part of Luntu is for. On any page, press <strong>?</strong> at the top right and click something to read about it there.</p>
	</div>
	<div><button class="btn primary" data-testid="guide-try" onclick={() => (helping.armed = true)}>Try the Help tool</button></div>

	<section class="stack">
		<h2>From data to a chat model</h2>
		<ol class="flow">
			{#each FLOW as step, i (step.title)}
				<li class="card">
					<span class="no" aria-hidden="true">{i + 1}</span>
					{#if step.href && (can('r.view') || can('r.all'))}<a href={step.href}><strong>{step.title}</strong></a>{:else}<strong>{step.title}</strong>{/if}
					<span class="small muted">{step.text}</span>
				</li>
			{/each}
		</ol>
	</section>

	{#if tasks.length}
		<section class="stack">
			<h2>What do you want to do?</h2>
			<div class="card flush">
				<table class="mid">
					<thead class="sr"><tr><th>Goal</th><th>How</th><th>Where</th></tr></thead>
					<tbody>
						{#each tasks as t (t.want)}
							<tr><th scope="row">{t.want}</th><td class="muted">{t.how}</td><td class="nowrap"><a href={t.href}>{t.link}</a></td></tr>
						{/each}
					</tbody>
				</table>
			</div>
		</section>
	{/if}

	<section class="stack">
		<div class="row wrap">
			<h2 class="grow">Everything explained</h2>
			<input class="find" type="search" bind:value={query} placeholder="Search the guide" aria-label="Search the guide" data-testid="guide-search" />
		</div>
		{#each groups as g (g.id)}
			<div class="stack">
				<h3>{g.title}</h3>
				<div class="card list">
					{#each g.topics as [id, topic] (id)}
						{@const shown = !!query.trim() || open.includes(id)}
						<article id="guide-{id}" data-testid="guide-topic" data-topic={id}>
							<h4><button class="head" type="button" aria-expanded={shown} onclick={() => flip(id)}><span class="chev" class:shown aria-hidden="true">›</span>{topic.title}</button></h4>
							{#if shown}
								<div class="text">
									<p>{topic.text}</p>
									{#if topic.points}<ul>{#each topic.points as point}<li>{point}</li>{/each}</ul>{/if}
									{#if topic.see && !topic.see.href.startsWith('#/about/guide')}<p><a href={topic.see.href}>{topic.see.text}</a></p>{/if}
								</div>
							{/if}
						</article>
					{/each}
				</div>
			</div>
		{:else}
			<p class="muted">Nothing in the guide matches the search.</p>
		{/each}
	</section>
</div>

<style>
	p, ul { margin: 0; }
	.stack { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; }
	.flow { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(128px, 1fr)); gap: 10px; }
	.flow li { display: grid; gap: 2px; align-content: start; padding: 10px 14px; }
	.no { font-size: 12px; font-weight: 700; color: var(--accent); }
	h3 { font-size: 13px; color: var(--muted); }
	h4 { margin: 0; font-size: 14px; font-weight: 600; }
	.find { width: 260px; }
	.list { padding: 4px 0; }
	article + article { border-top: 1px solid var(--line); }
	article { scroll-margin-top: 12px; }
	.head { width: 100%; display: flex; align-items: center; gap: 8px; border: 0; background: none; font: inherit; color: inherit; text-align: left; padding: 9px 16px; cursor: pointer; }
	.head:hover { background: var(--bg-hover); }
	.chev { color: var(--muted); font-size: 18px; line-height: 1; transition: transform 0.15s ease; }
	.chev.shown { transform: rotate(90deg); }
	.text { display: grid; gap: 8px; padding: 0 16px 12px 34px; max-width: 78ch; }
	.text ul { padding-left: 18px; display: grid; gap: 4px; }
	@media (prefers-reduced-motion: reduce) { .chev { transition: none; } }
</style>
