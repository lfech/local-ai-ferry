<script lang="ts">
	let { size = 26 }: { size?: number } = $props();
</script>

<svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
	<defs>
		<linearGradient id="luntu-sky" x1="0" y1="0" x2="0" y2="1">
			<stop offset="0" stop-color="#16224f" />
			<stop offset="1" stop-color="#2a4a9c" />
		</linearGradient>
		<radialGradient id="luntu-sun" cx="0.4" cy="0.35" r="0.75">
			<stop offset="0" stop-color="#fff7d6" />
			<stop offset="1" stop-color="#ffd77c" />
		</radialGradient>
		<clipPath id="luntu-clip"><rect width="32" height="32" rx="8" /></clipPath>
	</defs>
	<g clip-path="url(#luntu-clip)">
		<rect width="32" height="32" fill="url(#luntu-sky)" />
		<circle cx="21" cy="11" r="6.8" fill="url(#luntu-sun)" />
		<circle cx="21" cy="11" r="3.1" fill="#fffdf0" opacity="0.55" />
		<path d="M0 19Q4 16 8 19T16 19T24 19T32 19V32H0Z" fill="#4f7ae0" />
		<path d="M0 25Q4 22 8 25T16 25T24 25T32 25V32H0Z" fill="#2c5fe6" />
		<path d="M0 29Q4 27 8 29T16 29T24 29T32 29V32H0Z" fill="#1f45b8" opacity="0.6" />
	</g>
	<rect x="0.5" y="0.5" width="31" height="31" rx="7.5" fill="none" stroke="#ffffff" stroke-opacity="0.16" />
</svg>
