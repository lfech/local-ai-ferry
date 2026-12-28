<script lang="ts">
	// A handful of 24x24 stroke icons; no icon library.
	let { name, size = 16 }: { name: string; size?: number } = $props();
	const paths: Record<string, string> = {
		plus: 'M12 5v14M5 12h14',
		folder: 'M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
		data: 'M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3zm0 0v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3',
		model: 'M12 3l8 4.5v9L12 21l-8-4.5v-9zM12 12l8-4.5M12 12v9M12 12L4 7.5',
		run: 'M7 4l13 8-13 8z',
		alert: 'M12 4l9 16H3zM12 10v4M12 17v.5',
		check: 'M4 12l5 5L20 6',
		gear: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zm7.4-3a7.4 7.4 0 0 0-.1-1.3l2-1.6-2-3.4-2.4 1a7 7 0 0 0-2.2-1.3L14.300 3h-4l-.4 2.4A7 7 0 0 0 7.700 6.700l-2.400-1-2 3.400 2 1.600a7.400 7.400 0 0 0 0 2.600l-2 1.600 2 3.400 2.400-1a7 7 0 0 0 2.200 1.300l.4 2.400h4l.4-2.400a7 7 0 0 0 2.200-1.300l2.400 1 2-3.400-2-1.600c.1-.4.100-.9.100-1.300z',
		close: 'M6 6l12 12M18 6L6 18',
		copy: 'M9 9h10v11H9zM5 15V4h10',
		download: 'M12 4v11m-4-4l4 4 4-4M5 20h14',
		menu: 'M4 7h16M4 12h16M4 17h16',
		sidebar: 'M4 5h16v14H4zM10 5v14M7.5 9.5L6.5 12l1 2.5',
		user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0',
		chip: 'M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4',
		search: 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4',
		chart: 'M4 4v16h16M8 15l3-4 3 2 4-6',
		pencil: 'M4 20h4L19 9l-4-4L4 16zM14 6l4 4',
		trash: 'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6',
		repeat: 'M4 11a8 8 0 0 1 14-5l2 2M20 4v4h-4M20 13a8 8 0 0 1-14 5l-2-2M4 20v-4h4',
		grip: 'M8 6h2v2H8zM14 6h2v2h-2zM8 11h2v2H8zM14 11h2v2h-2zM8 16h2v2H8zM14 16h2v2h-2z',
		chevron: 'M9 6l6 6-6 6',
		external: 'M14 4h6v6M20 4l-9 9M18 14v5H5V6h5',
		eye: 'M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z',
		'eye-off': 'M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM4 4l16 16',
		lock: 'M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3',
		unlock: 'M6 11h12v9H6zM8 11V8a4 4 0 0 1 7.500-2',
		stop: 'M6 6l12 12M18 6L6 18'
	};
</script>

<svg
	data-icon={name}
	width={size}
	height={size}
	viewBox="0 0 24 24"
	fill="none"
	stroke="currentColor"
	stroke-width="1.8"
	stroke-linecap="round"
	stroke-linejoin="round"
	aria-hidden="true"><path d={paths[name]} fill={name === 'grip' ? 'currentColor' : 'none'} stroke={name === 'grip' ? 'none' : 'currentColor'} /></svg
>
