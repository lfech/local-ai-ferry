<script lang="ts">
	import Icon from '../../../lib/Icon.svelte';
	import { THIRD_PARTY } from '../../../lib/licenses';
	import license from '../../../lib/license.txt?raw';

	let query = $state('');
	const groups = $derived.by(() => {
		const q = query.trim().toLowerCase();
		return THIRD_PARTY.map((g) => ({ ...g, items: g.items.filter((c) => `${c.name} ${c.use} ${c.license}`.toLowerCase().includes(q)) }))
			.filter((g) => g.items.length);
	});
</script>

<div class="page">
	<div>
		<h1>Licenses</h1>
		<p class="muted">Luntu, the Loaf Unified Training UI, is part of Local AI Ferry, which is open source. The components it uses keep their own licenses.</p>
	</div>

	<section class="card stack" data-testid="license-own">
		<div class="row"><h2>Local AI Ferry</h2><span class="spacer"></span><span class="pill">BSD-3-Clause</span></div>
		<pre class="license">{license.trim()}</pre>
	</section>

	<section class="stack" data-testid="license-third-party">
		<div class="row wrap">
			<div class="grow"><h2>Third-party components</h2>
				<p class="muted small">An overview; the linked original terms apply. The links open the publisher's page and need a connection.</p></div>
			<input class="find" type="search" aria-label="Filter components" placeholder="Filter by name or license" bind:value={query} />
		</div>
		{#each groups as g (g.title)}
			<div class="card flush">
				<table class="mid">
					<caption>{g.title}{#if g.note}<span class="muted small">{g.note}</span>{/if}</caption>
					<thead class="sr"><tr><th>Component</th><th>Used for</th><th>License</th></tr></thead>
					<tbody>
						{#each g.items as c (c.name)}
							<tr data-testid="license-row">
								<th scope="row">{c.name}</th>
								<td class="muted">{c.use}{#if c.review}<div class="small review">{c.review}</div>{/if}</td>
								<td><a href={c.url} target="_blank" rel="noopener noreferrer" aria-label="{c.license}, license of {c.name}">{c.license} <Icon name="external" size={12} /></a></td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{:else}
			<p class="muted">No component matches.</p>
		{/each}
		<p class="small muted">The full inventory is <span class="mono">THIRD_PARTY_NOTICES.txt</span>, which ships with loaf; <span class="mono">loaf --license</span> prints it for the standalone executable. Read <span class="mono">docs/loaf/commercial-use.md</span> before you use or redistribute a deployment commercially.</p>
	</section>
</div>

<style>
	.stack { display: grid; gap: 12px; }
	p { margin: 4px 0 0; }
	.grow { flex: 1 1 320px; }
	.find { width: 240px; }
	.license { white-space: pre-wrap; font-size: 12px; line-height: 1.55; margin: 0; background: var(--bg-sunk); padding: 14px 16px; border-radius: 8px; max-height: 340px; overflow: auto; }
	caption { text-align: left; font-weight: 600; padding: 12px 14px 10px; border-bottom: 1px solid var(--line); }
	caption span { display: block; font-weight: 400; }
	table { table-layout: fixed; min-width: 560px; }
	th, td { padding-left: 14px; }
	tbody th { width: 32%; font-size: 14px; }
	td:last-child { width: 28%; }
	.review { color: var(--warn); }
</style>
