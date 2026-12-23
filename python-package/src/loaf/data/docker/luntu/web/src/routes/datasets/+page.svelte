<script lang="ts">
	import DatasetsPanel from '../../lib/DatasetsPanel.svelte';
	import Info from '../../lib/Info.svelte';
</script>

<div class="page">
	<div>
		<div class="row"><h1>Datasets</h1><Info topic="page.datasets" /></div>
		<p class="muted">What models learn from. Add data, turn files into datasets, and use them in every training.</p>
	</div>
	<DatasetsPanel />
</div>

<style>
	p { margin: 0; }
</style>
