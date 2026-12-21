<script lang="ts">
	import DatasetsPanel from '../../lib/DatasetsPanel.svelte';
</script>

<div class="page">
	<h1>Datasets</h1>
	<p class="muted">Download, upload, generate or manage datasets. Host folder files are imported into the Docker volume before training.</p>
	<DatasetsPanel />
</div>
