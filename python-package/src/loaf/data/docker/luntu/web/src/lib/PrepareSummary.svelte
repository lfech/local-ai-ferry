<script lang="ts">
	import type { PrepareReport } from './api';

	let { report }: { report: PrepareReport } = $props();
</script>

<div class="small" data-testid="prepare-report">
	<div>
		{report.files.total} files, {report.rows} rows, {report.characters} characters;
		skipped <strong>{report.skipped?.length ?? 0}</strong>
	</div>
	{#if report.skipped?.length}
		<details open>
			<summary>Skipped files ({report.skipped.length})</summary>
			<ul data-testid="prepare-skipped">
				{#each report.skipped as item (item.path)}
					<li><span class="mono">{item.path}</span>: {item.reason}</li>
				{/each}
			</ul>
		</details>
	{/if}
</div>

<style>
	ul { margin: 4px 0 0; padding-left: 18px; }
</style>
