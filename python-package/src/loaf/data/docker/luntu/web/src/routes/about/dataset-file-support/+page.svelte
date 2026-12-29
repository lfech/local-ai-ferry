<script lang="ts">
	import fileTypes from '../../../lib/file-types.json';

	// file-types.json lists what dataprep/route.py accepts; tests/test_package.py keeps both equal.
	type Types = { title: string; note?: string; types: string[] }[];
	const prepare: { title: string; note: string; groups: Types }[] = [
		{ title: 'Documents', note: 'Converted to Markdown by Docling, up to 200 MiB and 1000 pages each.', groups: fileTypes.documents },
		{ title: 'Text and code', note: 'Taken over as they are, up to 2 MiB each. Names such as Makefile, README and LICENSE work without an extension.', groups: fileTypes.text }
	];
	const formats = [
		{ name: 'Chat', keys: 'messages or conversations', use: ['SFT', 'PT', 'Evaluation'],
			row: '{"messages": [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello!"}]}' },
		{ name: 'Question and answer', keys: 'query and response', use: ['SFT', 'Evaluation'],
			row: '{"query": "What is loaf?", "response": "A ferry for local AI."}',
			note: 'Also accepted: prompt, input, instruction, question or problem with answer, output, solution or completion.' },
		{ name: 'Text', keys: 'text', use: ['PT'], row: '{"text": "Plain text for continued pre-training."}' },
		{ name: 'Text with label', keys: 'text and label, both text', use: ['Evaluation', 'PT'], row: '{"text": "What is the capital of France?", "label": "Paris"}',
			note: 'Common for small benchmarks. An evaluation asks the text and expects the label; pre-training reads only the text.' },
		{ name: 'Preference', keys: 'messages with rejected_response or rejected_messages', use: ['DPO', 'ORPO', 'SimPO', 'CPO'],
			row: '{"messages": [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello!"}], "rejected_response": "Go away."}' },
		{ name: 'KTO', keys: 'messages with a boolean label (true desirable, false undesirable)', use: ['KTO'],
			row: '{"messages": [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello!"}], "label": true}' }
	];
	const ways = [
		{ title: 'JSONL dataset', ends: ['.jsonl'], text: 'Ready for training. Each line is one JSON object, and all lines use the same format.', then: 'Use it in a training step' },
		{ title: 'Dataset archive', ends: ['.tar', '.tar.gz', '.tgz'], text: 'A folder of unprepared files. It may hold folders and regular files, no links, and up to 1 GiB unpacked.', then: 'Prepare it' },
		{ title: 'Source folder', ends: ['/sources'], text: 'A subfolder of the host folder for dataset sources. Luntu reads it and never changes it.', then: 'Prepare or import it' }
	];
</script>

<div class="page">
	<div>
		<h1>Dataset file support</h1>
		<p class="muted">What Luntu trains on directly, and what Prepare turns into a training text corpus.</p>
	</div>

	<div class="ways">
		{#each ways as w}
			<div class="card way">
				<h2>{w.title}</h2>
				<div class="chips">{#each w.ends as e}<span class="chip">{e}</span>{/each}</div>
				<p class="small">{w.text}</p>
				<p class="small muted">Next: {w.then}</p>
			</div>
		{/each}
	</div>

	<section class="stack" data-testid="support-formats">
		<h2>JSONL row formats</h2>
		<div class="formats">
			{#each formats as f}
				<div class="card format">
					<div class="row wrap"><h3>{f.name}</h3><span class="spacer"></span>{#each f.use as u}<span class="pill">{u}</span>{/each}</div>
					<div class="small muted">Fields: {f.keys}</div>
					<pre>{f.row}</pre>
					{#if f.note}<div class="small muted">{f.note}</div>{/if}
				</div>
			{/each}
		</div>
		<p class="small muted">SFT: instruction tuning. PT: continued pre-training. DPO, ORPO and SimPO: paired preference tuning. KTO: unpaired preference tuning.</p>
	</section>

	{#each prepare as p}
		<section class="stack" data-testid="support-files">
			<div><h2>{p.title} for Prepare</h2><p class="small muted">{p.note}</p></div>
			<div class="card groups">
				{#each p.groups as g}
					<div class="group">
						<div class="kind">{g.title}{#if g.note}<div class="small muted">{g.note}</div>{/if}</div>
						<div class="chips">{#each g.types as t}<span class="chip">.{t}</span>{/each}</div>
					</div>
				{/each}
			</div>
		</section>
	{/each}

	<section class="stack">
		<h2>Special cases</h2>
		<div class="card groups">
			<div class="group"><div class="kind">Rows taken over</div><div class="small">Files ending in .jsonl, .ndjson or .jsonlines inside a mixed source pass through when their rows have a non-empty <span class="mono">text</span> field.</div></div>
			<div class="group"><div class="kind">Left out</div><div class="small">Version control, dependency and build folders (such as .git, node_modules, vendor, build, dist, target and virtual environments), lock files and minified files.</div></div>
			<div class="group"><div class="kind">Not supported</div><div class="small">Archives inside a source, audio, video, fonts, binaries, links and unknown file types. The report of the Prepare job counts them.</div></div>
		</div>
	</section>
</div>

<style>
	p { margin: 4px 0 0; }
	.stack { display: grid; gap: 10px; }
	.ways { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }
	.way { display: grid; gap: 8px; align-content: start; grid-template-rows: auto auto 1fr auto; }
	.way p { margin: 0; }
	.formats { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(380px, 100%), 1fr)); gap: 12px; }
	.format { display: grid; gap: 8px; align-content: start; min-width: 0; }
	.format .row { gap: 6px; }
	h3 { font-size: 14px; }
	pre { margin: 0; padding: 10px 12px; border-radius: 8px; background: var(--bg-sunk); white-space: pre-wrap; overflow-wrap: anywhere; font-size: 12px; }
	.groups { padding: 0 16px; }
	.group { display: grid; grid-template-columns: 220px 1fr; gap: 6px 18px; padding: 11px 0; border-bottom: 1px solid var(--line); }
	.group:last-child { border-bottom: 0; }
	.kind { font-weight: 600; font-size: 13px; }
	.kind .small { font-weight: 400; }
	.chips { display: flex; flex-wrap: wrap; gap: 4px; align-content: start; }
	.chip { font-family: var(--mono); font-size: 11.5px; padding: 1px 7px; border-radius: 6px; background: var(--bg-sunk); border: 1px solid var(--line); }
	@media (max-width: 800px) { .group { grid-template-columns: 1fr; } }
</style>
