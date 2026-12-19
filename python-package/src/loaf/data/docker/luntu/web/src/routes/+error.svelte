<script lang="ts">
	import '../app.css';
	import { page } from '$app/state';

	const status = $derived(Number(page.status) || 500);
	const copy = $derived.by(() => {
		if (status === 404) return {
			title: '404 — Wrong pier',
			lead: 'This page slipped between the waves. The ferry does not stop here.',
			hint: 'Check the address or head back to the dock.'
		};
		if (status === 403) return {
			title: '403 — Ticket inspected',
			lead: 'That route is kept behind the captain’s curtain.',
			hint: 'Go back and try another door.'
		};
		if (status === 502 || status === 503) return {
			title: `${status} — The mainland is not answering`,
			lead: 'The dockmaster took a coffee break and the backend is still reeling in the gangway.',
			hint: 'Give it a moment and ring the bell again.'
		};
		return {
			title: `${status} — Something wobbled the boat`,
			lead: 'An unexpected wave hit this page. Nobody fell overboard.',
			hint: 'Head back to the dock and try that trip again.'
		};
	});
</script>

<svelte:head><title>{status} · Luntu</title></svelte:head>

<div class="oops">
	<div class="card oops-card">
		<div class="motif" aria-hidden="true">
			<svg viewBox="0 0 360 120" role="presentation">
				<defs>
					<linearGradient id="oops-sky" x1="0" y1="0" x2="0" y2="1">
						<stop offset="0" stop-color="var(--accent)" stop-opacity="0.22" />
						<stop offset="1" stop-color="var(--warn)" stop-opacity="0.18" />
					</linearGradient>
				</defs>
				<rect width="360" height="120" rx="12" fill="url(#oops-sky)" />
				<circle cx="292" cy="34" r="17" fill="var(--warn)" opacity="0.75" />
				<path d="M0 86 Q30 76 60 86 T120 86 T180 86 T240 86 T300 86 T360 86 V120 H0Z" fill="var(--accent)" opacity="0.28" />
				<path d="M0 100 Q35 90 70 100 T140 100 T210 100 T280 100 T350 100 V120 H0Z" fill="var(--accent)" opacity="0.45" />
				<path d="M128 74 H232 L216 94 H144Z" fill="var(--text)" opacity="0.82" />
				<rect x="156" y="60" width="48" height="14" rx="3" fill="var(--text)" opacity="0.82" />
				<rect x="196" y="48" width="10" height="14" rx="2" fill="var(--bad)" opacity="0.85" />
			</svg>
		</div>
		<div class="small muted" data-testid="error-status">HTTP {status}</div>
		<h1 data-testid="error-title">{copy.title}</h1>
		<p class="lead">{copy.lead}</p>
		<p class="muted">{copy.hint}</p>
		{#if page.error?.message && page.error.message !== 'Not Found'}
			<div class="detail mono">{page.error.message}</div>
		{/if}
		<div class="row wrap actions">
			<a class="btn primary" href="#/" data-testid="error-home">Back to the dock</a>
			<button class="btn" onclick={() => location.reload()}>Ring the bell again</button>
		</div>
	</div>
</div>

<style>
	.oops { min-height: 100%; display: grid; place-items: center; padding: 32px 20px; }
	.oops-card { width: min(560px, 100%); display: grid; gap: 10px; padding: 22px 24px; border-top: 5px solid var(--accent); box-shadow: var(--shadow); }
	.motif svg { display: block; width: 100%; height: auto; border-radius: 12px; }
	h1 { font-size: 24px; margin: 2px 0 0; color: var(--text); }
	.lead { margin: 0; font-size: 15px; }
	.detail { padding: 8px 10px; border: 1px dashed var(--line); border-radius: 8px; background: var(--bg-sunk); color: var(--muted); overflow-wrap: anywhere; }
	.actions { margin-top: 6px; }
</style>
