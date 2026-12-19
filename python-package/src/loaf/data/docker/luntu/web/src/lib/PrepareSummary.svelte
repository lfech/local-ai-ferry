<script lang="ts">
	import type { GenerateReport, PrepareReport } from './api';

	let { report }: { report: PrepareReport | GenerateReport } = $props();
	const prepare = $derived('files' in report ? report : null);
	const generate = $derived('engine' in report ? report : null);
</script>

<div class="small" data-testid="prepare-report">
	{#if prepare}
		<div>
			{prepare.files.total} files, {prepare.rows} rows, {prepare.characters} characters;
			skipped <strong>{prepare.skipped?.length ?? 0}</strong>
		</div>
		{#if prepare.skipped?.length}
			<details open>
				<summary>Skipped files ({prepare.skipped.length})</summary>
				<ul data-testid="prepare-skipped">
					{#each prepare.skipped as item (item.path)}
						<li><span class="mono">{item.path}</span>: {item.reason}</li>
					{/each}
				</ul>
			</details>
		{/if}
	{:else if generate}
		<div>
			generated {generate.rows} rows; skipped <strong>{generate.skipped}</strong>
			· {generate.engine} teacher <span class="mono">{generate.model}</span>
		</div>
		{#if generate.errors?.length}
			<details>
				<summary>Skipped rows ({generate.errors.length})</summary>
				<ul data-testid="generate-skipped">
					{#each generate.errors as item (item.line)}
						<li>line {item.line}: {item.reason}</li>
					{/each}
				</ul>
			</details>
		{/if}
	{/if}
</div>

<style>
	ul { margin: 4px 0 0; padding-left: 18px; }
</style>
