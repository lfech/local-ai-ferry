<script lang="ts">
	import { TOPICS, type TopicId } from './help';
	import { explainTopic } from './help.svelte';

	// The small i beside a title or a field: a click explains it, and another click or Escape closes the explanation.
	// With `corner` it stands at the title of a field: beside the label in a .fld, never inside of it.
	let { topic, corner = false }: { topic: TopicId; corner?: boolean } = $props();
</script>

<button class="info" class:corner type="button" data-info={topic} aria-haspopup="dialog" aria-label="What is this? {TOPICS[topic].title}" title="What is this?"
	onclick={(e) => { e.preventDefault(); e.stopPropagation(); explainTopic(topic, e.currentTarget); }}><span aria-hidden="true">i</span></button>

<style>
	.info { flex: none; display: inline-grid; place-items: center; width: 22px; height: 22px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--muted); cursor: pointer; }
	.info span { width: 15px; height: 15px; border: 1.5px solid currentColor; border-radius: 50%; display: grid; place-items: center; font: italic 700 10px/1 Georgia, 'Times New Roman', serif; }
	.corner { position: absolute; top: -3px; right: -2px; }
	.info:hover { color: var(--accent); }
</style>
