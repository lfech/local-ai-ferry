import { sveltekit } from '@sveltejs/kit/vite';
import adapter from '@sveltejs/adapter-static';
import { defineConfig } from 'vite';

// SvelteKit 3 is configured here, not in svelte.config.js.
// Static single-page build: the hash router makes index.html the only page, so there is no
// server-side fallback logic and any static file server (or desktop shell) can host it.
export default defineConfig({
	plugins: [
		sveltekit({
			adapter: adapter(),
			router: { type: 'hash' },
			paths: { base: '/luntu' }
		})
	],
	// Development only: `npm run mock` serves fixtures on 8787, `npm run dev` proxies /api to it.
	server: { proxy: { '/api': 'http://127.0.0.1:8787' } }
});
