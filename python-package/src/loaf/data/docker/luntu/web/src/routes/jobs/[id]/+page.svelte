<script lang="ts">
	import { page } from '$app/state';
	import RunDetail from '../../../lib/RunDetail.svelte';

	const id = $derived(page.params.id as string);
</script>

<RunDetail runId={id} />
